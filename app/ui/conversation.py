"""The conversation page: header, transcript, help card and composer."""
import re
import sqlite3
from datetime import datetime, timedelta
from time import monotonic
import tkinter as tk
from tkinter import ttk

from app import approaches, clock, providers, safety, yapping
from app.domain import Depth, Feeling
from app.ui import remote_preview
from app.ui.experiments_view import attach_dialog, offer_buttons, start_dialog
from app.ui.for_you import reminder_dialog
from app import second_take
from app.experiment_rules import clear_answer
from app.ui.second_take_view import followup as practice_followup
from app.ui.help_card import HelpPanel
from app.ui.layout import composer_lines
from app.ui.widgets import ScrollPage, Tooltip, WrapLabel, clear, flow_buttons

MAX_COLUMN = 720
STORAGE_LABELS = {"saved": "Saved on device", "session_only": "Session only"}
MODE_LABELS = {"formal": "Formal", "yapping": "Yapping"}
WRITING_ONLY = "Writing only"


class ConversationPage:
    def __init__(self, parent, app):
        self.app = app
        self.ctl = app.ctl
        t = self.theme = app.theme
        self.frame = t.frame(parent)
        self._draft_job = None
        self._segments = {}
        self._view_owner = None
        self._next_segment = 0
        self.session_views = {}
        self._follow = True
        self._source_turn = None
        self._activity_job = None
        self._activity_start = None
        self._tight_compact = False
        self._own_blank = None         # the blank session this window opened, until the user picks how it replies
        self._startup_followup = None

        # ---------------------------------------------------------------- header
        self.header = t.frame(self.frame)
        self.header.pack(fill="x", padx=t.s(16), pady=(t.s(10), t.s(6)))
        self.header.columnconfigure(2, weight=1)
        self.sessions_btn = ttk.Button(self.header, text="Sessions", style="Link.TButton", width=0,
                                       command=lambda: app.toggle_panel("sessions", self.sessions_btn))
        self.mark_btn = ttk.Button(self.header, text="Companion view", compound="image", style="Link.TButton", width=0,
                                   command=app.show_companion)
        self.mark_btn.configure(image=app.elder_portrait(40))
        Tooltip(self.mark_btn)
        self.title_lbl = WrapLabel(self.header, style="Title.TLabel", width=1)
        self.title_lbl.grid(row=0, column=2, sticky="ew", padx=t.s(4))
        Tooltip(self.title_lbl)
        self.header_meta = t.frame(self.header)
        self.header_meta.grid(row=1, column=0, columnspan=7, sticky="ew")
        self.storage_lbl = WrapLabel(self.header_meta, style="Muted.TLabel")
        self.storage_lbl.pack(side="left", fill="x", expand=True, padx=t.s(4))
        self.compact_route = ttk.Menubutton(self.header_meta, style="Menubutton.TMenubutton", width=0)
        self.progress_btn = ttk.Button(self.header_meta, text="Progress", style="Link.TButton", width=0,
                                       command=lambda: app.toggle_panel("progress", self.progress_btn))
        self.options_btn = ttk.Menubutton(self.header, text="Options", style="Menubutton.TMenubutton", width=0)
        self.options_menu = t.menu(self.options_btn)
        self.options_menu.configure(postcommand=self._build_options_menu)
        self.options_btn.configure(menu=self.options_menu)
        self.options_btn.grid(row=0, column=5, sticky="e", padx=(t.s(8), 0))
        self.end_btn = ttk.Button(self.header, text="End session", width=0, command=self.end_session)
        self.restore_btn = ttk.Button(self.header_meta, text="Exit full-screen", style="Link.TButton",
                                      command=app.toggle_fullscreen)
        self.resume_btn = ttk.Button(self.header, style="Link.TButton", command=app.resume_standard)
        self.depth_var = tk.StringVar(value=Depth.STANDARD.value)
        self.approach_var = tk.StringVar(value=approaches.DEFAULT_ID)
        self.approach_menu = t.menu(self.options_menu)
        self.window_menu = t.menu(self.options_menu)
        self.quick_menu = t.menu(self.options_menu)
        self.feeling_var = tk.StringVar(value="")
        sep = t.frame(self.frame, "border", height=1)
        sep.pack(fill="x")

        # ---------------------------------------------------------------- composer (packed first: anchored)
        self.bottom = t.frame(self.frame)
        self.bottom.pack(side="bottom", fill="x")
        t.frame(self.bottom, "border", height=1).pack(fill="x")
        self.composer_col = t.frame(self.bottom)
        self.composer_col.pack(fill="x", pady=(t.s(8), t.s(10)))

        self.ended_bar = t.frame(self.composer_col, "panel")
        self.ended_lbl = WrapLabel(self.ended_bar, style="Panel.TLabel", text="")
        self.ended_lbl.pack(fill="x", padx=t.s(12), pady=t.s(8))
        self.continue_btn = ttk.Button(self.ended_bar, text="Continue session", style="Accent.TButton",
                                       command=self.continue_session, width=0)
        self.summary_btn = ttk.Button(self.ended_bar, text="Open session summary", style="Panel.Link.TButton",
                                      width=0,
                                      command=lambda: app.show_page("summary"))
        ttk.Button(self.ended_bar, text="Help", style="Panel.Link.TButton", width=0, command=self.toggle_help).pack(
            anchor="w", padx=t.s(12))

        self.storage_var = tk.StringVar(value="saved")
        self.mode_var = tk.StringVar(value="formal")
        self.style_var = tk.StringVar(value=yapping.DEFAULT_STYLE)
        self.storage_row = t.frame(self.composer_col)
        self.setup_lbl = WrapLabel(self.storage_row, style="Muted.TLabel")
        self.setup_lbl.pack(fill="x")

        self.ctx_row = t.frame(self.composer_col)
        self.ctx_row.pack(fill="x")
        self.ctx_btn = ttk.Menubutton(self.ctx_row, text="Context (0)", style="Menubutton.TMenubutton", width=0)
        self.ctx_menu = t.menu(self.ctx_btn)
        self.ctx_menu.configure(postcommand=self._fill_context_menu)
        self.ctx_btn.configure(menu=self.ctx_menu)
        self.ctx_btn.pack(side="left")
        self._menu_vars = []
        self.route_var = tk.StringVar(value="local")
        self.route_btn = ttk.Menubutton(self.ctx_row, text=WRITING_ONLY, style="Menubutton.TMenubutton", width=0)
        self.route_menu = t.menu(self.route_btn)
        self.route_menu.configure(postcommand=self._fill_route_menu)
        self.route_btn.configure(menu=self.route_menu)
        self.compact_route.configure(menu=self.route_menu)
        self.route_btn.pack(side="right")

        # Dictation bar: shown only while recording or transcribing, above the input it writes into.
        self.dictation_bar = t.frame(self.composer_col, "panel")
        self.dictation_lbl = WrapLabel(self.dictation_bar, style="Panel.TLabel")
        ttk.Button(self.dictation_bar, text="Cancel", style="Panel.Link.TButton",
                   command=self.cancel_dictation, width=0).pack(side="right", padx=t.s(6))
        self.dictation_lbl.pack(side="left", fill="x", expand=True, padx=t.s(8), pady=t.s(6))
        self._dictation_job = None
        self._dictation_id = None
        self.feeling_shelf = t.frame(self.composer_col)

        self.input = tk.Text(self.composer_col, height=2, wrap="word", undo=True, relief="flat",
                             highlightthickness=1, bd=0, padx=t.s(10), pady=t.s(8), font=t.fonts["body"])
        t.paint(self.input, bg="background", fg="text", insertbackground="text", highlightbackground="border",
                highlightcolor="focus", selectbackground="accent", selectforeground="background")
        self.input.pack(fill="x", pady=(t.s(6), t.s(6)))
        self.input_placeholder = ttk.Label(self.input, text="Write a message…", style="Muted.TLabel")
        self.input_placeholder.bind("<Button-1>", lambda event: self.input.focus_set())
        self.input.bind("<FocusIn>", lambda event: self.input_placeholder.place_forget())
        self.input.bind("<FocusOut>", lambda event: self._placeholder())
        self.input.bind("<<Modified>>", self._on_modified)
        # Enter sends; Shift+Enter or Ctrl+Shift+Enter starts a new line (the more specific binding wins).
        for key in ("<Return>", "<KP_Enter>", "<Control-Return>", "<Control-KP_Enter>"):
            self.input.bind(key, self._enter_send)
        for key in ("<Shift-Return>", "<Shift-KP_Enter>", "<Control-Shift-Return>", "<Control-Shift-KP_Enter>"):
            self.input.bind(key, self._new_line)
        self.input.bind("<Tab>", self._focus_next)
        self.input.bind("<Shift-Tab>", self._focus_prev)

        actions = self.actions = t.frame(self.composer_col)
        actions.pack(fill="x")
        self.feeling_btn = ttk.Menubutton(self.composer_col, style="Menubutton.TMenubutton", compound="left", width=0)
        self.feeling_menu = t.menu(self.feeling_btn)
        self.feeling_btn.configure(menu=self.feeling_menu)
        self.feeling_btn.pack(in_=actions, side="left")
        self._build_feeling_menu()
        self.help_btn = ttk.Button(actions, text="Help", style="Link.TButton", width=0, command=self.toggle_help)
        self.send_btn = ttk.Button(actions, text="Send", style="Accent.TButton", compound="left", width=0,
                                   command=self.send_or_stop)
        t.use_image(self.send_btn, "send-onaccent")
        self.writing_btn = ttk.Menubutton(actions, text="More writing actions", compound="image",
                                         style="Menubutton.TMenubutton", width=0)
        t.use_image(self.writing_btn, "new-session")
        self.writing_menu = t.menu(self.writing_btn)
        self.writing_btn.configure(menu=self.writing_menu)
        self.writing_menu.add_command(label="Write without a reply", command=self.write_journal)
        self.writing_menu.add_command(label="Check in", command=app.quick_check_in)
        self.writing_menu.add_command(label="Record progress", command=app.quick_progress)
        self.writing_menu.add_separator()
        self.writing_menu.add_command(label="Start an experiment…", command=self.start_experiment)
        self.writing_menu.add_command(label="Practice this…", command=self.practice_this)
        self.writing_menu.add_command(label="Attach to an experiment…", command=self.attach_to_experiment)
        Tooltip(self.writing_btn, "More writing actions")
        # An icon-only button; its text stays the accessible name and shows as a tooltip.
        self.mic_btn = ttk.Button(actions, text="Dictate", compound="image", width=0, command=self.toggle_dictation)
        t.use_image(self.mic_btn, "mic")
        self._position_actions()
        Tooltip(self.mic_btn)
        self.status_row = t.frame(self.composer_col)
        self.status_row.pack(fill="x", pady=(t.s(6), 0))
        self.results_row = t.frame(self.composer_col)
        self.status_lbl = WrapLabel(self.status_row, style="Muted.TLabel")
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.activity = tk.Canvas(self.status_row, width=t.s(24), height=t.s(12), highlightthickness=0, bd=0)
        t.paint(self.activity, bg="background")
        self.activity_dot = self.activity.create_oval(0, 0, 0, 0, fill=t.c["accent"], outline="")
        self.activity_line = self.activity.create_line(0, t.s(6), t.s(24), t.s(6), fill=t.c["border"])
        self.activity.tag_raise(self.activity_dot)
        self.speech_row = t.frame(self.composer_col, "panel")
        self.caption_lbl = WrapLabel(self.speech_row, style="Panel.TLabel")
        self.caption_lbl.pack(side="left", fill="x", expand=True, padx=t.s(6))
        self.stop_voice_btn = ttk.Button(self.speech_row, text="Stop speaking", style="Panel.Link.TButton",
                                         command=app.stop_speaking)

        # ---------------------------------------------------------------- transcript
        self.middle = t.frame(self.frame)
        self.middle.pack(side="top", fill="both", expand=True)
        self.text = tk.Text(self.middle, wrap="word", relief="flat", bd=0, highlightthickness=0, cursor="arrow",
                            padx=t.s(24), pady=t.s(12), font=t.fonts["body"], spacing2=t.s(4), takefocus=True)
        t.paint(self.text, bg="background", fg="text", selectbackground="accent", selectforeground="background",
                inactiveselectbackground="paper")
        self.scroll = ttk.Scrollbar(self.middle, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=self._on_text_scroll)
        self.scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.bind("<Configure>", self._on_text_resize)
        self.text.bind("<Key>", self._readonly_key)
        self.jump_btn = ttk.Button(self.middle, text="Jump to latest ↓", command=self.jump_latest)
        self._style_text()
        t.on_change(self._style_text)

        self.help_scroll = ScrollPage(self.middle, t, role="panel")
        self.help_panel = HelpPanel(self.help_scroll.body, app, on_close=self.hide_help)
        self.help_card = self.help_panel.frame
        self.help_card.pack(fill="x")
        self._help_opener = None

        self.welcome = None
        self.bottom.bind("<Configure>", self._center_composer)
        self.middle.bind("<Configure>", lambda event: self._place_help() if self.help_open() else None)
        self.header.bind("<Configure>", lambda event: self._layout_header(event.width / t.px))
        self.frame.bind("<Unmap>", lambda event: self.stop_activity())
        self.frame.bind("<Destroy>", lambda event: self.stop_activity())

    # ================================================================ building blocks
    def _style_text(self):
        t, f, c = self.theme, self.theme.fonts, self.theme.c
        self.text.tag_configure("speaker", font=f["speaker"], foreground=c["muted"], spacing1=t.s(24),
                                spacing3=t.s(4))
        self.text.tag_configure("you", background=c["panel"], lmargin1=t.s(12), lmargin2=t.s(12),
                                rmargin=t.s(12), spacing1=t.s(8), spacing3=t.s(8), font=f["body"])
        self.text.tag_configure("reply", font=f["body"], foreground=c["text"])
        self.text.tag_configure("journal", font=f["body"], foreground=c["text"], lmargin1=t.s(12),
                                lmargin2=t.s(12))
        self.text.tag_configure("status", font=f["meta"], foreground=c["muted"], spacing1=t.s(4))
        self.text.tag_configure("intro", font=f["label"], foreground=c["muted"], justify="center")
        self.text.tag_configure("intro_title", font=f["title"], foreground=c["text"], justify="center",
                                spacing1=t.s(8), spacing3=t.s(8))
        self.text.tag_configure("center", justify="center")
        self.text.tag_configure("source", background=c["paper"])
        self.text.tag_raise("source")
        self.text.tag_raise("sel")

    def _build_options_menu(self):
        m = self.options_menu
        m.delete(0, "end")
        m.add_command(label="For You", command=lambda: self.app.show_page("for_you", view="Today"))
        m.add_separator()
        m.add_command(label="Depth", state="disabled")
        for d in Depth:
            m.add_radiobutton(label=d.label, value=d.value, variable=self.depth_var,
                              command=lambda: self._settings_changed(depth=Depth(self.depth_var.get())))
        m.add_separator()
        yap = self.ctl.current.mode == "yapping"
        if yap:
            m.add_command(label="Yapping style · for your next message", state="disabled")
            for s in yapping.STYLES:
                m.add_radiobutton(label=s.label, accelerator=s.description, value=s.id, variable=self.style_var,
                                  command=lambda: self._settings_changed(style=self.style_var.get()))
            m.add_command(label="Web search available for AI replies" if self.ctl.current.route == "remote"
                          else "Web search unavailable in Writing only", state="disabled")
        else:
            current = approaches.resolve(self.approach_var.get())
            m.add_cascade(label=f"Reflection approach: {current.label}", menu=self.approach_menu)
            am = self.approach_menu
            am.delete(0, "end")
            am.add_command(label="Guided reflection approaches · for your next message", state="disabled")
            for a in approaches.APPROACHES:
                am.add_radiobutton(label=a.label, accelerator=a.term, value=a.id, variable=self.approach_var,
                                   command=lambda: self._settings_changed(approach=self.approach_var.get()))
        if self.ctl.current.id is None:
            m.add_separator()
            for value, label in MODE_LABELS.items():
                m.add_radiobutton(label=label, value=value, variable=self.mode_var, command=self._mode_changed)
            m.add_separator()
            for value, label in STORAGE_LABELS.items():
                m.add_radiobutton(label=label, value=value, variable=self.storage_var, command=self._storage_changed)
        if not self.end_btn.winfo_manager():
            m.add_separator()
            m.add_command(label="Close session" if yap else "End session", command=self.end_session)
        m.add_separator()
        if self.app.mode == "compact":
            m.add_command(label="Open Standard", command=self.app.resume_standard)
            self.quick_menu.delete(0, "end")
            self.app.populate_quick_preferences(self.quick_menu)
            m.add_cascade(label="Quick preferences", menu=self.quick_menu)
            if self._tight_compact:
                m.add_cascade(label=self._route_label(), menu=self.route_menu)
                m.add_cascade(label=self.ctx_btn.cget("text"), menu=self.ctx_menu)
                if not yap:
                    m.add_cascade(label=self.feeling_btn.cget("text"), menu=self.feeling_menu)
        else:
            self.window_menu.delete(0, "end")
            self.app.populate_window_menu(self.window_menu)
            m.add_cascade(label="Window", menu=self.window_menu)
            if self.app.compact_origin is self.ctl.current:
                m.add_command(label="Back to Compact", command=self.app.back_to_compact)
            m.add_command(label="Settings", command=lambda: self.app.show_page("settings"))

    def _build_feeling_menu(self):
        m = self.feeling_menu
        m.delete(0, "end")
        for f in Feeling:
            m.add_radiobutton(label=f.label, value=f.value, variable=self.feeling_var, compound="left",
                              image=self.theme.image(f.value),
                              command=lambda: self._settings_changed(feeling=Feeling(self.feeling_var.get())))

    def _fill_context_menu(self):
        m = self.ctx_menu
        m.delete(0, "end")
        self._menu_vars = []
        m.add_command(label="Contexts for this session", state="disabled")
        selected = set(self.ctl.current.context_ids)
        for c in self.ctl.contexts():
            var = tk.BooleanVar(value=c["id"] in selected)
            self._menu_vars.append(var)
            m.add_checkbutton(label=c["name"], variable=var,
                              command=lambda cid=c["id"], v=var: self._toggle_context(cid, v.get()))
        if self.app.mode != "compact":
            m.add_command(label="New context…", command=self._new_context)
        m.add_command(label="Manage contexts…", command=lambda: self.app.show_page("contexts"))
        if self.ctl.current.mode == "yapping":
            return
        m.add_separator()
        goals = self.ctl.goals_in_view()
        m.add_command(label="Goals in context: " + (", ".join(g["text"] for g in goals[:3]) or "none")
                      + (f" and {len(goals) - 3} more" if len(goals) > 3 else ""), state="disabled")
        if self.ctl.current.route != "remote":
            return
        m.add_separator()
        m.add_command(label="Background for each message", state="disabled")
        self._match_var = tk.StringVar(value=self.ctl.helper_mode())
        reason = self.ctl.role_block_reason("sub")
        ready = self.ctl.tree_ready()
        for value, label in (("directory", "Automatic: found among all your contexts"),
                             ("auto", "Matching ones among the selected"), ("sections", "Every selected context"), ("none", "None")):
            off = value in ("auto", "directory") and reason or value == "directory" and not ready
            m.add_radiobutton(label=label, value=value, variable=self._match_var, state="disabled" if off else "normal",
                              command=lambda v=value: self._set_matching(v))
        if self.ctl.automatic():
            if self.ctl.current.settings.depth.value == "deep":
                broad = tk.BooleanVar(value=self.ctl.broad_recall())
                self._menu_vars.append(broad)
                m.add_checkbutton(label="Look further back and in more contexts (you still review it)", variable=broad,
                                  command=lambda: self._set_broad(broad.get()))
            tree = self.ctl.tree()
            for cid in [i for i in self.ctl.excluded_here() if i in tree]:
                m.add_command(label=f"Use “{tree[cid].name}” again in this session", command=lambda i=cid: self._use_again(i))
        if self.ctl.pref("mental_share") == "1":
            var = tk.BooleanVar(value=self.ctl.current.share_mental)
            self._menu_vars.append(var)
            m.add_checkbutton(label="Include recent check-ins in the next message", variable=var,
                              command=lambda: setattr(self.ctl.current, "share_mental", var.get()))

    def _set_matching(self, mode):
        try:
            self.ctl.set_helper_mode(mode)
        except ValueError as e:
            self.app.announce(str(e))
            return
        self.refresh_context_count()
        self.app.announce({"directory": "The app finds fitting contexts. The sub-agent sees names and descriptions, which you review first.",
                           "auto": "The sub-agent finds matching contexts. You review what it reads first.",
                           "sections": "Every selected context can be used in this session.",
                           "none": "Messages go without background in this session."}[mode])

    def _set_broad(self, on):
        try:
            self.ctl.set_broad_recall(on)
        except ValueError as e:
            self.app.announce(str(e))
            return
        self.app.announce("Up to four contexts and longer excerpts can be used for a message now. It takes longer, and more is sent."
                          if on else "Background is short again: two contexts at most.")

    def _use_again(self, cid):
        self.ctl.exclude_here(cid, False)
        self.app.announce("This context can be found again in this session.")

    def _toggle_context(self, cid, on):
        (self.ctl.select_context if on else self.ctl.unselect_context)(cid)
        self.refresh_context_count()
        self.app.refresh_progress()
        name = (self.ctl.context(cid) or {}).get("name", "Context")
        self.app.announce(f"{name} {'added to' if on else 'removed from'} this session")

    def _new_context(self):
        from tkinter import simpledialog
        name = simpledialog.askstring("New context", "Name (for example Study, Work, Family):", parent=self.frame)
        if not name:
            return
        try:
            cid = self.ctl.create_context(name, select=True)
        except ValueError as e:
            self.app.announce(str(e))
            return
        self.refresh_context_count()
        self.app.refresh_progress()
        self.app.announce("Context created and added. Describe it under Manage contexts.")
        self.app.show_page("contexts", select=cid)

    # ---------------------------------------------------------------- processing mode
    def _agent_name(self):
        spec = providers.spec(self.ctl.session_provider_id())
        return spec.label if spec else "the main agent"

    def _route_label(self):
        if self.ctl.current.route != "remote":
            return WRITING_ONLY
        return "AI replies" if self.app.mode == "compact" else f"AI replies · {self._agent_name()}"

    def own_blank_session(self):
        """The window just opened a new session: it starts with AI replies when a main agent is ready. Sessions
        started from the phone and existing sessions keep their own choice."""
        self._own_blank = self.ctl.current
        self.use_ai_by_default()

    def use_ai_by_default(self):
        cur = self.ctl.current
        if cur is self._own_blank and cur.id is None:
            cur.route = "local" if self.ctl.remote_block_reason() else "remote"
            if not self.ctl.turns():
                self.render_transcript()
        self.refresh_context_count()

    def _fill_route_menu(self):
        m = self.route_menu
        m.delete(0, "end")
        self.route_var.set(self.ctl.current.route)
        m.add_radiobutton(label="Writing only: nothing is sent and nothing replies", value="local",
                          variable=self.route_var, command=lambda: self._set_route("local"))
        dest = self.ctl.destination()
        reason = self.ctl.remote_block_reason()
        label = ("AI replies from " + providers.describe(providers.spec(dest["provider"]), dest["effort"])
                 if dest else "AI replies")
        m.add_radiobutton(label=label, value="remote", variable=self.route_var, command=lambda: self._set_route("remote"),
                          state="disabled" if reason else "normal")
        if reason:
            m.add_command(label=reason if len(reason) < 110 else reason[:107] + "…", state="disabled")
        m.add_separator()
        last = self.ctl.last_outbound()
        m.add_command(label="Show what was sent last…", state="normal" if last else "disabled",
                      command=lambda: remote_preview.show_sent(self.app, self.ctl.last_outbound()))
        m.add_command(label="What the sub-agent received…", state="normal" if self.ctl.helper_log() else "disabled",
                      command=lambda: remote_preview.show_helper_log(self.app))
        m.add_command(label="AI agents settings…", command=lambda: self.app.show_page("settings", category="AI agents"))

    def _set_route(self, route):
        try:
            self.ctl.set_route(route)
        except ValueError as e:
            self.route_var.set(self.ctl.current.route)
            self.app.announce(str(e))
            return
        self._own_blank = None
        self.route_btn.configure(text=self._route_label())
        self.compact_route.configure(text=self._route_label())
        if not self.ctl.turns():
            self.render_transcript()
        self.app.announce("AI replies: you'll review the request before anything is sent"
                          if route == "remote" else "Writing only: nothing leaves this computer")

    # ================================================================ refresh
    def refresh(self, keep_input=False):
        """Rebuilds the page for the controller's current session."""
        if self.ctl.dictation_state() is None and self._dictation_id is not None:
            self._dictation_id = None
        self._show_dictation()
        ctl, cur = self.ctl, self.ctl.current
        s = ctl.session()
        self.title_lbl.configure(text=s["title"] if s else "New session")
        self._update_storage_label(s)
        self.storage_var.set(cur.persistence)
        self.mode_var.set(cur.mode)
        yap = cur.mode == "yapping"
        self.style_var.set(cur.settings.style or yapping.DEFAULT_STYLE)
        self.depth_var.set(cur.settings.depth.value)
        self.approach_var.set(cur.settings.approach)
        self.feeling_var.set(cur.settings.feeling.value if cur.settings.feeling else "")
        self._update_feeling_button()
        self._build_options_menu()
        ended = bool(s and s["state"] in ("ended", "reviewed"))
        if ended:
            self.ctx_row.pack_forget()
            self.input.pack_forget()
            self.actions.pack_forget()
            self.feeling_shelf.pack_forget()
            self.storage_row.pack_forget()
            self.ended_bar.pack(fill="x", before=self.status_row)
            if s["state"] == "reviewed" and yap:
                self.ended_lbl.configure(text="This yapping session is closed. Nothing was written to your "
                                              "contexts or goals. Continue it to keep talking.")
                self.summary_btn.pack_forget()
                self.continue_btn.pack(anchor="w", padx=self.theme.s(12), pady=self.theme.s(6))
            elif s["state"] == "reviewed":
                self.summary_btn.pack(anchor="w", padx=self.theme.s(12))
                self.ended_lbl.configure(text="This session is saved. Continue it to keep talking; what was "
                                              "saved stays saved.")
                self.continue_btn.pack(anchor="w", padx=self.theme.s(12), pady=self.theme.s(6))
            else:
                self.ended_lbl.configure(text="This session has ended and is being saved. The transcript is "
                                              "read-only until then.")
                self.continue_btn.pack_forget()
                self.summary_btn.pack(anchor="w", padx=self.theme.s(12))
        else:
            self.ended_bar.pack_forget()
            self.ctx_row.pack(fill="x", before=self.status_row)
            if cur.id is None:
                self.setup_lbl.configure(text=self._setup_text())
                self.storage_row.pack(fill="x", before=self.ctx_row)
            else:
                self.storage_row.pack_forget()
            self.input.pack(fill="x", pady=(self.theme.s(6), self.theme.s(6)), after=self.ctx_row)
            if self._tight_compact:
                self.ctx_row.pack_forget()
            self.actions.pack(fill="x", after=self.input)
            self._position_feeling()
        self.end_btn.configure(text="Close session" if yap else "End session",
                               state="normal" if s and s["state"] == "open" else "disabled")
        self.frame.after_idle(self._build_options_menu)   # the mode decides between approaches and styles
        if not keep_input:
            self._set_input(s["draft_text"] if s and not ended else "")
        self.show_results()
        self.render_transcript()
        self.refresh_context_count()
        self.refresh_status()

    def _update_feeling_button(self):
        f = self.ctl.current.settings.feeling
        if f is None:
            self.feeling_btn.configure(text="Feeling", image="")
        else:
            self.feeling_btn.configure(text=f"Feeling · {f.label}", image=self.theme.image(f.value))

    def refresh_context_count(self):
        n = len(self.ctl.selected_contexts())
        auto = self.ctl.current.route == "remote" and self.ctl.automatic()
        self.ctx_btn.configure(text=f"Context (auto{f' + {n}' if n else ''})" if auto else f"Context ({n})")
        self.route_btn.configure(text=self._route_label())
        self.compact_route.configure(text=self._route_label())

    def refresh_status(self):
        pending = self.ctl.pending if self.ctl.pending is not None and self.ctl.pending[0] == self.ctl.current.id else None
        preparing = self.ctl.preparing
        if pending or preparing:
            self.send_btn.configure(text="Stop", style="TButton")
            self.theme.use_image(self.send_btn, "stop")
            token = preparing or pending[2]
            stopping = token is not None and token.cancelled
            if stopping:
                text = "Stopping…"
            elif preparing:
                text = "Finding what this message needs…"
            elif self.ctl.turns() and self.ctl.turns()[-1]["route"] == "remote":
                text = f"Waiting for {self._agent_name()}…"
            else:
                text = "Preparing reply…"
            self.status_lbl.configure(text=text)
            if stopping or not self.app.allow_motion() or self.help_open():
                self.stop_activity()
            elif self._activity_job is None:
                self._activity_start = monotonic()
                self._activity_job = self.frame.after(250, self._show_activity)
        else:
            self.stop_activity()
            self.send_btn.configure(text="Send", style="Accent.TButton")
            self.theme.use_image(self.send_btn, "send-onaccent")
            self.status_lbl.configure(text="")
        busy_elsewhere = self.ctl.pending is not None and not pending and not preparing
        self.send_btn.state(["disabled"] if busy_elsewhere else ["!disabled"])
        self.app.refresh_companion()

    def _show_activity(self):
        if not self.frame.winfo_ismapped():
            self.stop_activity()
            return
        t = self.theme
        if not self.activity.winfo_manager():
            self.activity.pack(side="right", padx=(t.s(8), 0))
        phase = ((monotonic() - self._activity_start) % 1.4) / 1.4
        x = t.s(3 + 18 * (1 - abs(2 * phase - 1)))
        self.activity.coords(self.activity_dot, x - t.s(2), t.s(4), x + t.s(2), t.s(8))
        self.activity.itemconfigure(self.activity_dot, fill=t.c["accent"])
        self.activity.itemconfigure(self.activity_line, fill=t.c["border"])
        self._activity_job = self.frame.after(75, self._show_activity)

    def stop_activity(self):
        if self._activity_job is not None:
            self.frame.after_cancel(self._activity_job)
            self._activity_job = None
        if self.activity.winfo_exists():
            self.activity.pack_forget()

    def _update_storage_label(self, session=None):
        cur = self.ctl.current
        storage = STORAGE_LABELS[cur.persistence]
        if session and session["state"] == "draft":
            storage += " · Draft"
        if cur.mode == "yapping":
            storage += f" · Yapping: {yapping.resolve(cur.settings.style).label}"
        elif cur.id is None:
            storage += f" · {MODE_LABELS[cur.mode]}"
        self.storage_lbl.configure(text=storage)

    def _position_feeling(self):
        if self.ctl.current.mode == "yapping" or not self.actions.winfo_manager() or self._tight_compact:
            self.feeling_btn.pack_forget()
            self.feeling_shelf.pack_forget()
            return
        target = self.actions
        if self.app.mode == "compact":
            target = self.feeling_shelf if self.theme.text_scale >= 175 else self.ctx_row
        if target is self.feeling_shelf:
            self.feeling_shelf.pack(fill="x", before=self.ctx_row)
        else:
            self.feeling_shelf.pack_forget()
        if self.feeling_btn.winfo_manager() and self.feeling_btn.pack_info()["in"] is target:
            return
        self.feeling_btn.pack_forget()
        if target is self.ctx_row:
            self.feeling_btn.pack(in_=target, side="left", before=self.ctx_btn, padx=(0, self.theme.s(6)))
        else:
            self.feeling_btn.pack(in_=target, side="left")

    def _position_actions(self):
        self.send_btn.pack(side="right")
        if self.app.mode == "compact":
            self.help_btn.pack(side="left", padx=(0, self.theme.s(6)))
        else:
            self.help_btn.pack(side="right", padx=(0, self.theme.s(8)))
        self.mic_btn.pack(side="right", padx=(0, self.theme.s(6)))
        self.writing_btn.pack(side="right", padx=(0, self.theme.s(6)))

    def _layout_header(self, width):
        compact = self.app.mode == "compact"
        sessions, progress = self.app.modes
        if sessions != "docked":
            self.sessions_btn.grid(row=0, column=0, sticky="w")
        else:
            self.sessions_btn.grid_remove()
        if not compact and width >= 580 and self.ctl.pref("elder_visible") != "0":
            self.mark_btn.grid(row=0, column=1, sticky="w")
        else:
            self.mark_btn.grid_remove()
        if not compact and progress != "docked":
            self.progress_btn.pack(side="right", before=self.storage_lbl)
        else:
            self.progress_btn.pack_forget()
        if not compact and width >= 500 and self.app.root.winfo_width() / self.theme.px >= 800:
            self.end_btn.grid(row=0, column=6, sticky="e", padx=(self.theme.s(8), 0))
        else:
            self.end_btn.grid_remove()
        if self.app.mode == "fullscreen":
            self.restore_btn.pack(side="right", before=self.storage_lbl)
        else:
            self.restore_btn.pack_forget()

    def update_header_buttons(self, sessions_mode, progress_mode):
        compact = self.app.mode == "compact"
        focus = self.frame.focus_get()
        self.sessions_btn.configure(text="Chats" if compact else "Sessions")
        self.options_btn.configure(text="More" if compact else "Options")
        self._position_actions()
        self._position_feeling()
        if compact:
            self.route_btn.pack_forget()
            if self.theme.text_scale >= 175:
                self.title_lbl.grid_configure(row=1, column=0, columnspan=7)
                self.header_meta.grid_configure(row=2)
                self.storage_lbl.pack(side="top", fill="x")
                self.compact_route.pack(side="top", anchor="w", pady=(self.theme.s(4), 0))
            else:
                self.title_lbl.grid_configure(row=0, column=2, columnspan=1)
                self.header_meta.grid_configure(row=1)
                self.storage_lbl.pack(side="left", fill="x", expand=True)
                self.compact_route.pack(side="right", before=self.storage_lbl, pady=(self.theme.s(4), 0))
            if self._tight_compact:
                self.compact_route.pack_forget()
            self.compact_route.configure(text=self._route_label())
        else:
            self.title_lbl.grid_configure(row=0, column=2, columnspan=1)
            self.header_meta.grid_configure(row=1)
            self.storage_lbl.pack(side="left", fill="x", expand=True)
            self.compact_route.pack_forget()
            self.route_btn.pack(side="right")
            self.route_btn.configure(text=self._route_label())
        self.resume_btn.grid_remove()
        if compact and self.app.suspended_page:
            label = self.app.resume_label()
            self.resume_btn.configure(text=f"Resume {label} in Standard")
            self.resume_btn.grid(row=3, column=0, columnspan=7, sticky="w")
        self._layout_header(self.header.winfo_width() / self.theme.px)
        if focus in (self.mark_btn, self.sessions_btn, self.progress_btn, self.end_btn,
                     self.restore_btn, self.resume_btn, self.route_btn, self.compact_route) and not focus.winfo_manager():
            self.options_btn.focus_set()
        self._resize_input()

    def set_short_workspace(self, height):
        tight = self.app.mode == "compact" and self.theme.text_scale >= 150 and height < self.theme.s(610)
        if tight == self._tight_compact:
            return
        self._tight_compact = tight
        if self.input.winfo_manager():
            if tight:
                self.ctx_row.pack_forget()
            else:
                self.ctx_row.pack(fill="x", before=self.input)
        self.update_header_buttons(*self.app.modes)

    def show_speech(self, text, active):
        if not text:
            self.speech_row.pack_forget()
            return
        self.caption_lbl.configure(text=text)
        if active:
            self.stop_voice_btn.pack(side="right")
        else:
            self.stop_voice_btn.pack_forget()
        self.speech_row.pack(fill="x", before=self.status_row)

    # ================================================================ transcript
    def render_transcript(self):
        """Reconcile independent message, delivery and card ranges on one Text surface."""
        turns = self.ctl.turns()
        owner = self.ctl.current.id
        pending = self.ctl.pending
        pending_tid = pending[1] if pending and pending[0] == owner else None
        cards = {}
        read_aloud = self.ctl.pref("elder_speech") == "1"
        for proposal in self._visible_proposals():
            cards.setdefault(proposal["turn_id"], []).append(proposal)
        ideas = {}
        for o in self.ctl.experiment_cards():
            ideas.setdefault(o["turn_id"], []).append(o)
        practice = {c["turn"]: c for c in self.ctl.practice_offers_here()
                    if self.app.page_name == "conversation" and not self.help_open() and self.ctl.display_practice_offer(c)}
        desired = {}
        if not turns:
            cur = self.ctl.current
            desired["welcome", ""] = (cur.mode, cur.settings.style, self._route_label(), self.theme.mode)
        for turn in turns:
            tid = turn["id"]
            remote = turn["route"] == "remote"
            desired["turn", tid] = turn["role"], turn["text"], remote, turn.get("created_utc")
            if turn["role"] == "assistant" and read_aloud:
                desired["voice", tid] = turn["text"]
            if turn["role"] == "user":
                state = "pending" if tid == pending_tid else turn["delivery"]
                if remote or state in ("pending", "unanswered", "stopped"):
                    desired["delivery", tid] = state, remote, turn["remote_state"]
            for proposal in cards.get(tid, ()):
                desired["card", proposal["id"]] = proposal, self.ctl.describe_proposal(proposal)
            for o in ideas.get(tid, ()):
                eid = o["experiment_id"] if o["state"] == "accepted" and o["experiment_id"] and self.ctl.experiment(o["experiment_id"]) else ""
                desired["experiment", o["id"]] = o["state"], eid, o
            if tid in practice:
                card = practice[tid]
                desired["practice", card["id"]] = card["scene"].objective,
        self._patch_transcript(desired, owner)

    def _visible_proposals(self):
        return (p for p in self.ctl.chat_proposals(statuses=("pending", "accepted"))
                if p["status"] == "pending" or p["kind"] == "dot_message")

    def refresh_card(self, pid):
        key = ("card", pid)
        if key not in self._segments:
            self.render_transcript()
            return
        desired = {key: segment[0] for key, segment in self._segments.items()}
        proposal = next((p for p in self._visible_proposals() if p["id"] == pid), None)
        if proposal is None:
            desired.pop(key)
        else:
            desired[key] = proposal, self.ctl.describe_proposal(proposal)
        self._patch_transcript(desired, self.ctl.current.id)

    def _patch_transcript(self, desired, owner):
        txt = self.text
        reset = self._view_owner != owner
        old = self._segments
        removed = {key for key, segment in old.items()
                   if reset or key not in desired or desired[key] != segment[0]}
        inserted = desired.keys() - old.keys()
        if removed or inserted:
            follow = self._follow or self._at_bottom() or reset
            was_focused = self.frame.focus_get()
            anchor = self._capture_view() if not follow else None
            if anchor:
                txt.mark_set("reading-anchor", anchor[0])
                txt.mark_gravity("reading-anchor", "right")
            txt.configure(state="normal")
            for key in removed:
                _, start, end, widgets = old.pop(key)
                txt.delete(start, end)
                txt.mark_unset(start, end)
                for widget in widgets:
                    if widget.winfo_exists():
                        widget.destroy()
            before = "end-1c"
            for key, data in reversed(desired.items()):
                if key not in old:
                    self._insert_segment(key, data, before)
                before = old[key][1]
            self._segments = {key: old[key] for key in desired}
            self._view_owner = owner
            txt.configure(state="disabled")
            if anchor:
                self._restore_view((txt.index("reading-anchor"), anchor[1]))
                txt.mark_unset("reading-anchor")
            if follow:
                self.jump_latest()
            elif inserted:
                self.jump_btn.place(relx=1, rely=1, x=-self.theme.s(24), y=-self.theme.s(12), anchor="se")
            if was_focused and not was_focused.winfo_exists():
                txt.focus_set()
        elif self._follow:
            self.jump_latest()
        if self._source_turn:
            self._highlight_source()
        self._follow = False

    def _insert_segment(self, key, data, before):
        txt = self.text
        position = txt.index(before)
        txt.mark_set("write-segment", position)
        txt.mark_gravity("write-segment", "right")
        self._segment_controls = []
        kind, identity = key
        if kind == "turn":
            role, body, remote, created = data
            speaker, tag = {"user": ("You", "you"), "assistant": ("Reflection", "reply"),
                            "journal": ("Journal", "journal")}[role]
            if role == "assistant" and not remote:
                speaker += " · local model"
            if created:
                try:
                    speaker += "   " + datetime.fromisoformat(created).astimezone().strftime("%H:%M")
                except ValueError:
                    pass
            txt.insert("write-segment", speaker + "\n", "speaker")
            txt.insert("write-segment", body + "\n", (tag, f"t-{identity}"))
        elif kind == "delivery":
            self._render_delivery(identity, *data)
        elif kind == "voice":
            self._turn_button("Read aloud", lambda: self.app.read_aloud(data))
            txt.insert("write-segment", "\n")
        elif kind == "card":
            self._proposal_card(*data)
        elif kind == "experiment":
            self._experiment_card(*data)
        elif kind == "practice":
            txt.insert("write-segment", f"Would you like to practice? {data[0]}\n", "status")
            self._turn_button("Open Second Take", lambda: self.app.show_page("second_take", invitation=identity))
            self._turn_button("Not now", lambda: self._practice_decision(identity, "dismissed"))
            self._turn_button("Never suggest this topic", lambda: self._practice_decision(identity, "never"))
            txt.insert("write-segment", "\n")
        else:
            self._render_welcome()
        self._next_segment += 1
        start, end = f"range-start-{self._next_segment}", f"range-end-{self._next_segment}"
        txt.mark_set(start, position)
        txt.mark_gravity(start, "right")
        txt.mark_set(end, "write-segment")
        txt.mark_gravity(end, "left")
        txt.mark_unset("write-segment")
        self._segments[key] = data, start, end, self._segment_controls

    @property
    def _turn_buttons(self):
        return [widget for _, _, _, widgets in self._segments.values() for widget in widgets]

    def _render_delivery(self, tid, state, remote, remote_state):
        txt = self.text
        if state == "pending":
            txt.insert("write-segment", "Preparing reply…\n", "status")
        elif state in ("unanswered", "stopped"):
            unknown = remote and remote_state == "unknown"
            label = "Reply unavailable" if state == "unanswered" else "Stopped"
            if unknown:
                label += " · the provider may have received it"
            txt.insert("write-segment", label + "\n", "status")
            if remote:
                self._turn_button("Retry", lambda: self.retry(tid))
            if not unknown:
                self._turn_button("Edit message", lambda: self.edit_failed(tid))
            txt.insert("write-segment", "\n", "status")
        if remote:
            self._turn_button("What was sent", lambda: remote_preview.show_sent(self.app, self.ctl.outbound_for(tid)))
            uses = [r.split(":", 1)[1].split("@")[0] for r in (self.ctl.outbound_for(tid) or {}).get("refs", ()) if r.startswith("experiment:")]
            eid = next(filter(None, map(self.ctl.experiment_of_use, uses)), None)
            if eid:
                self._turn_button("View experiment", lambda: self.app.show_page("experiments", select=eid))
            txt.insert("write-segment", "\n", "status")

    def _highlight_source(self):
        self.text.tag_remove("source", "1.0", "end")
        ranges = self.text.tag_ranges(f"t-{self._source_turn}")
        if ranges:
            self.text.tag_add("source", ranges[0], ranges[1])
            self.text.see(ranges[0])

    def _capture_view(self):
        index = self.text.index("@0,0")
        line = self.text.dlineinfo(index)
        return index, line[1] if line else 0

    def capture_reflow(self):
        if not self.text.winfo_ismapped():
            return None
        return ("end", 0) if self._at_bottom() else self._capture_view()

    def restore_reflow(self, view):
        if view is not None:
            if view[0] == "end":
                self.jump_latest()
            else:
                self._restore_view(view)

    def _restore_view(self, view):
        index, y = view
        self.text.yview(index)
        line = self.text.dlineinfo(index)
        if line and line[1] != y:
            try:
                self.text.yview_scroll(line[1] - y, "pixels")
            except tk.TclError:
                pass

    def remember_session_view(self):
        if self.ctl.current.id:
            position = self.input.index("insert")
            selection = tuple(map(str, self.input.tag_ranges("sel")))
            self.session_views[self.ctl.current.id] = position, selection, self._capture_view()

    def restore_session_view(self):
        view = self.session_views.get(self.ctl.current.id)
        if view:
            position, selection, reading = view
            self.input.mark_set("insert", position)
            if selection:
                self.input.tag_add("sel", *selection)
            self._restore_view(reading)

    def _render_welcome(self):
        txt = self.text
        txt.insert("write-segment", "\n")
        start = txt.index("write-segment")
        txt.image_create("write-segment", image=self.theme.image("welcome-chat"))
        txt.tag_add("center", start, "write-segment")
        if self.ctl.current.mode == "yapping":
            txt.insert("write-segment", "\nWhat shall we talk about?\n", "intro_title")
            style = yapping.resolve(self.ctl.current.settings.style)
            where = (f"Your messages go to {self._agent_name()}; you review the first one."
                     if self.ctl.current.route == "remote" else self._writing_only_text())
            txt.insert("write-segment", "Yapping: pick any educational, political or historical topic and talk it through "
                              f"for fun. Style: {style.label}. {style.description} Change it under Session "
                              f"options. Add a context if you want background. {where} Closing the session "
                              "writes nothing to your contexts or goals.\n", "intro")
            return
        txt.insert("write-segment", "\nHow are you feeling?\n", "intro_title")
        if self.ctl.current.route == "remote":
            intro = ("Choose a feeling below and write whatever is on your mind. You review what is shared, then it "
                     f"goes to {self._agent_name()} as you wrote it. Ask for something to go to Dot or to change a "
                     "goal, and the answer brings that too.")
        else:
            intro = "Write whatever is on your mind. " + self._writing_only_text()
        txt.insert("write-segment", intro + "\n", "intro")

    def _writing_only_text(self):
        reason = self.ctl.remote_block_reason()
        return "Nothing leaves this computer and nothing replies. " + (
            f"For AI replies: {reason}" if reason else "Turn on AI replies with the menu above the message box.")

    def _proposal_card(self, p, info):
        """A suggestion from the reply, embedded in the transcript with its own decision buttons."""
        t = self.theme
        width = max(t.s(240), min(self.text.winfo_width() - 2 * int(self.text.cget("padx")) - t.s(8), t.s(700)))
        card = t.frame(self.text, "panel", highlightthickness=1, width=width)
        t.paint(card, highlightbackground="border")
        pid, kind = p["id"], p["kind"]
        requested = p["payload"].get("reason") == "You asked for this."
        prefix = {"notice": "", "choose": ""}.get(kind, "Your request · " if requested else "Suggestion · ")
        ttk.Label(card, text=prefix + info["title"], style="Panel.Heading.TLabel",
                  wraplength=width - t.s(24)).pack(anchor="w", padx=t.s(12), pady=(t.s(8), t.s(2)))
        if info["detail"]:
            ttk.Label(card, text=info["detail"], style="Panel.TLabel", wraplength=width - t.s(24),
                      justify="left").pack(anchor="w", padx=t.s(12))
        if p["payload"].get("reason") and not requested:
            ttk.Label(card, text="Why: " + p["payload"]["reason"], style="Panel.Muted.TLabel",
                      wraplength=width - t.s(24), justify="left").pack(anchor="w", padx=t.s(12))
        row = t.frame(card, "panel")
        if kind == "dot_message":
            self._dot_status(card, p, width)
        row.pack(fill="x", padx=t.s(12), pady=t.s(8))
        if kind == "dot_message":
            self._dot_buttons(row, p)
        elif kind in ("notice", "choose", "goal_status", "goal_complete", "goal_delete"):
            self._request_buttons(row, p, info)
        elif kind == "context_update":
            add = ttk.Button(row, text="Add to context", style="Accent.TButton", command=lambda: self._accept(pid))
            add.pack(side="left")
            if info["stale"]:
                add.state(["disabled"])
        elif kind == "goal_new":
            ttk.Button(row, text="Accept", style="Accent.TButton", command=lambda: self._accept(pid)).pack(side="left")
            ttk.Button(row, text="Adjust…", command=lambda: self._adjust_goal(p)).pack(side="left", padx=(t.s(6), 0))
        elif kind == "goal_update":
            accept = ttk.Button(row, text="Accept change", style="Accent.TButton", command=lambda: self._accept(pid))
            accept.pack(side="left")
            adjust = ttk.Button(row, text="Adjust…", command=lambda: self._adjust_goal_change(p))
            adjust.pack(side="left", padx=(t.s(6), 0))
            if info["stale"]:
                accept.state(["disabled"])
                if self.ctl.goal(p["payload"]["goal_id"]) is None or \
                        self.ctl.goal(p["payload"]["goal_id"])["status"] == "completed":
                    adjust.state(["disabled"])
        elif kind == "milestone_status":
            label = "Confirm" if p["payload"]["status"] == "met" else "Mark not done"
            confirm = ttk.Button(row, text=label, style="Accent.TButton", command=lambda: self._accept(pid))
            confirm.pack(side="left")
            if info["stale"]:
                confirm.state(["disabled"])
        else:
            ttk.Button(row, text="Save note", style="Accent.TButton", command=lambda: self._accept(pid)).pack(side="left")
            ttk.Button(row, text="Edit…", command=lambda: self._edit_note(p)).pack(side="left", padx=(t.s(6), 0))
        if kind not in ("notice", "choose", "dot_message"):
            dismiss = "Not yet" if kind == "milestone_status" and p["payload"]["status"] == "met" else (
                "Cancel" if requested else "Dismiss")
            ttk.Button(row, text=dismiss, command=lambda: self._dismiss(pid)).pack(side="left", padx=(t.s(6), 0))
        buttons = row.winfo_children()
        if buttons:
            for widget in buttons:
                widget.pack_forget()
                if isinstance(widget, ttk.Button):
                    widget.configure(width=0)
            flow_buttons(row, buttons, t.s(6))
        self.text.window_create("write-segment", window=card, padx=0, pady=t.s(4))
        self.text.insert("write-segment", "\n")
        self._segment_controls.append(card)

    def _request_buttons(self, row, p, info):
        """Buttons for cards made from the user's own requests: a notice or a goal action. (A "choose" card is
        from an earlier version, which asked which goal was meant; it can only be closed now.)"""
        pid, kind = p["id"], p["kind"]
        if kind in ("notice", "choose"):
            ttk.Button(row, text="OK", command=lambda: self._acknowledge(pid)).pack(side="left")
            return
        if kind == "goal_delete":
            label, command = "Delete goal…", lambda: self._confirm_delete(p, info)
        elif kind == "goal_complete":
            label, command = "Complete goal", lambda: self._accept(pid)
        else:
            label = {"active": "Resume goal", "paused": "Pause goal", "closed": "Close goal"}[p["payload"]["status"]]
            command = lambda: self._accept(pid)            # noqa: E731
        button = ttk.Button(row, text=label, style="Accent.TButton", command=command)
        button.pack(side="left")
        if info["stale"]:
            button.state(["disabled"])

    # ---------------------------------------------------------------- messages for Dot
    DOT_STATUS = {
        "sending": "Sending to Dot…",
        "sent": "✓ Sent to Dot. Slack confirmed it.",
        "unknown": "Delivery unknown: Slack didn't confirm. Check your DM with Dot before sending it again.",
        "handoff": "Slack doesn't allow sending automatically here. Copy the text and paste it in your DM with "
                   "Dot.",
        "not_sent": "Not sent.",
    }

    def _dot_status(self, card, p, width):
        t = self.theme
        state = self.ctl.dot_card_state(p)
        lines = []
        if state:
            lines.append(self.DOT_STATUS[state] + (f" {p['payload']['message']}" if state == "not_sent"
                                                   and p["payload"].get("message") else ""))
        elif self.ctl.dot_destination() is None:
            lines.append("Not sent: Send to Dot isn't set up yet. Set it up in Settings, then send it from here.")
        else:
            lines.append("Not sent yet. Send to Dot posts exactly this text.")
        if p["payload"].get("from_request"):
            lines.append("The answer didn't include a message for Dot, so your own words are used.")
        for line in lines:
            ttk.Label(card, text=line, style="Panel.Muted.TLabel", wraplength=width - t.s(24),
                      justify="left").pack(anchor="w", padx=t.s(12), pady=(t.s(4), 0))

    def _dot_buttons(self, row, p):
        t, pid = self.theme, p["id"]
        state = self.ctl.dot_card_state(p)
        if state == "sending":
            return
        if state in ("sent", "unknown", "handoff"):
            if state == "handoff":
                ttk.Button(row, text="Copy and open Slack", style="Accent.TButton",
                           command=lambda: self._dot_handoff(p)).pack(side="left")
            else:
                ttk.Button(row, text="Open in Slack", command=self._open_dot).pack(side="left")
            if state == "unknown":
                ttk.Button(row, text="Send again…", command=lambda: self._send_dot(pid, again=True)).pack(
                    side="left", padx=(t.s(6), 0))
            return
        if self.ctl.dot_destination() is None:
            ttk.Button(row, text="Set up Send to Dot", style="Accent.TButton",
                       command=lambda: self.app.show_page("settings", category="Connections")).pack(side="left")
        else:
            ttk.Button(row, text="Try again" if state == "not_sent" else "Send to Dot", style="Accent.TButton",
                       command=lambda: self._send_dot(pid)).pack(side="left")
        ttk.Button(row, text="Edit…", command=lambda: self._edit_dot(p)).pack(side="left", padx=(t.s(6), 0))
        ttk.Button(row, text="Dismiss", command=lambda: self._dismiss(pid)).pack(side="left", padx=(t.s(6), 0))

    def _send_dot(self, pid, again=False):
        from tkinter import messagebox
        if again and not messagebox.askyesno(
                "Send again?", "Slack didn't confirm the first send, so it may already be in your DM with Dot. "
                "Check Slack first. Send it again anyway?", parent=self.frame):
            return
        try:
            outcome = self.ctl.send_dot_card(pid, again=again)
        except (ValueError, RuntimeError) as e:
            self.app.announce(str(e))
            return
        self.app.announce("Sending to Dot…" if outcome == "sending" else "Copy the text and paste it in Slack")
        self.refresh_card(pid)

    def _edit_dot(self, p):
        from tkinter import simpledialog
        text = simpledialog.askstring("Message for Dot", "Exactly this text will be sent to Dot:",
                                      initialvalue=p["payload"]["text"], parent=self.frame)
        if text is None:
            return
        try:
            self.ctl.edit_dot_card(p["id"], text)
        except ValueError as e:
            self.app.announce(str(e))
            return
        self.render_transcript()

    def _dot_handoff(self, p):
        self.frame.clipboard_clear()
        self.frame.clipboard_append(p["payload"]["text"])
        self._open_dot()
        self.app.announce("The text is on the clipboard. Paste it in your DM with Dot and send it there.")

    def _open_dot(self):
        try:
            self.ctl.open_dot_conversation()
        except (ValueError, OSError) as e:
            self.app.announce(f"Slack couldn't be opened: {e}")

    def _confirm_delete(self, p, info):
        from tkinter import messagebox
        if messagebox.askyesno("Delete goal", f"{info['title']}?\n\n{info['detail']}", parent=self.frame):
            self._accept(p["id"])

    def _acknowledge(self, pid):
        self.ctl.acknowledge(pid)
        self.refresh_card(pid)

    def _accept(self, pid, payload=None):
        try:
            result = self.ctl.accept_proposal(pid, payload)
        except ValueError as e:
            self.app.announce(str(e))
            return
        self.app.announce("Saved")
        self.app.refresh_progress()
        self.render_transcript()
        if result.get("goal_ready"):
            self.app.get_page("goals").offer_completion(result["goal_ready"])

    def _dismiss(self, pid):
        try:
            self.ctl.dismiss_proposal(pid)
        except (ValueError, RuntimeError, sqlite3.Error) as error:
            self.app.announce(f"Could not dismiss the suggestion. {error}")
            return
        self.app.announce("Suggestion dismissed")
        self.refresh_card(pid)

    def _edit_note(self, p):
        from tkinter import simpledialog
        text = simpledialog.askstring("Note", "Note:", initialvalue=p["payload"]["text"], parent=self.frame)
        if text and text.strip():
            self._accept(p["id"], {**p["payload"], "text": text.strip()})

    def _adjust_goal(self, p):
        from app.ui.goal_dialog import adjust_goal
        payload = adjust_goal(self.app, p["payload"])
        if payload is not None:
            self._accept(p["id"], payload)

    def _adjust_goal_change(self, p):
        from app.ui.goal_dialog import adjust_goal_change
        payload = adjust_goal_change(self.app, p["payload"])
        if payload is not None:
            self._accept(p["id"], payload)

    def _experiment_card(self, state, eid, o):
        """Something to try, or a look at the patterns. It is a card of its own kind, so the phone and the chat's other suggestions never see it."""
        txt, t = self.text, self.theme
        if state != "shown":
            txt.insert("write-segment", {"accepted": "Added to Experiments", "saved": "Kept under Experiments → Suggested", "expired": "This suggestion is no longer open",
                                         "dismissed": "Suggestion closed"}.get(state, "You turned this suggestion down") + "\n", "status")
            if eid:
                self._turn_button("Open", lambda: self.app.show_page("experiments", select=eid))
                txt.insert("write-segment", "\n", "status")
            return
        width = max(t.s(240), min(txt.winfo_width() - 2 * int(txt.cget("padx")) - t.s(8), t.s(700)))
        card = t.frame(txt, "panel", highlightthickness=1, width=width)
        t.paint(card, highlightbackground="border")
        p, visit = o["payload"], o["source_kind"] == "visit"
        plan = p.get("plan") or {}
        rows = [("Look at your patterns", "Panel.Heading.TLabel"), (p.get("question", ""), "Panel.TLabel"), ("This opens the page. Nothing is sent until you start something there.", "Panel.Muted.TLabel")] if visit else [
            ("Experiment · " + plan["question"], "Panel.Heading.TLabel"), (f"To try: {plan['activity']}" if plan.get("activity") else "What to try is still open.", "Panel.TLabel"),
            (f"Expected: {plan['prediction']}" if plan.get("prediction") else "", "Panel.TLabel"), (f"Why: {p['why']}" if p.get("why") else "", "Panel.Muted.TLabel")]
        for n, (text, style) in enumerate(r for r in rows if r[0]):
            ttk.Label(card, text=text, style=style, wraplength=width - t.s(24), justify="left").pack(anchor="w", padx=t.s(12), pady=(t.s(8), t.s(2)) if n == 0 else 0)
        row = t.frame(card, "panel")
        row.pack(fill="x", padx=t.s(12), pady=t.s(8))
        if visit:
            actions = [("Open Patterns", lambda: self._visit_patterns(o), "Accent.TButton"), ("Not now", lambda: self.ctl.decide_offer(o["id"], "dismissed"))]
        else:
            actions = offer_buttons(self.app, o, lambda _eid: None)
            actions.insert(2 if len(actions) > 4 else 1, ("Discuss", lambda: self._discuss(plan)))
        flow_buttons(row, [ttk.Button(row, text=label, command=command, style=style[0] if style else "TButton", width=0) for label, command, *style in actions], t.s(6))
        txt.window_create("write-segment", window=card, padx=0, pady=t.s(4))
        txt.insert("write-segment", "\n")
        self._segment_controls.append(card)

    def _discuss(self, plan):
        """Puts a start into an empty composer. The user writes and sends it."""
        if not self.input.get("1.0", "end-1c").strip():
            self._set_input(f"About trying “{plan.get('activity') or plan['question']}”: ")
        self.input.mark_set("insert", "end-1c")
        self.focus_composer()

    def _visit_patterns(self, o):
        self.ctl.decide_offer(o["id"], "dismissed")
        self.app.show_page("patterns", view="list", question=o["payload"].get("question", ""))

    def start_experiment(self):
        text = self._selected_text()
        start_dialog(self.app, self.ctl.experiment_prefill("chat", "", text), "chat", lambda eid: None)

    def attach_to_experiment(self):
        """The selection in the transcript, else the last message, else the draft. The user sees and edits it before it is saved."""
        turns = [x for x in self.ctl.turns() if x["role"] != "assistant"]
        text, last = self._selected_text(), turns[-1] if turns else None
        source = next((x for x in reversed(turns) if text and " ".join(text.split()) in " ".join(x["text"].split())), None)
        if not text and last:
            text, source = last["text"], last
        attach_dialog(self.app, source["id"] if source else None, text or self.input.get("1.0", "end-1c").strip())

    def _selected_text(self):
        try:
            return self.text.get("sel.first", "sel.last").strip()
        except tk.TclError:
            return ""

    def show_results(self):
        """What a page brought back waits here for one message, and can be taken out."""
        clear(self.results_row)
        results, t = self.ctl.results_here(), self.theme
        practice = self.ctl.practice_results_here()
        if not results and not practice:
            self.results_row.pack_forget()
            return
        for item in practice:
            row = t.frame(self.results_row)
            row.pack(fill="x")
            def remove(note=item):
                self.ctl.remove_practice_result(note)
                self.show_results()
            ttk.Button(row, text="Remove", style="Link.TButton", command=remove).pack(side="right")
            if not item.consumed:
                if item.token:
                    ttk.Button(row, text="Stop", command=lambda n=item: self._stop_practice_followup(n)).pack(side="right")
                else:
                    ttk.Button(row, text="Ask with takeaway", command=lambda n=item: practice_followup(self.app, n)).pack(side="right")
            if self.ctl.current.mode == "formal":
                ttk.Button(row, text="Try in real life…", style="Link.TButton",
                           command=lambda: start_dialog(self.app, {"plan": {}}, "user")).pack(side="right")
            WrapLabel(row, text=f"Second Take · Practice only\n{item.text}" +
                      (f"\nYou · {item.question}\nReflection · {item.answer}" if item.consumed else "") +
                      (f"\n{item.error}" if item.error else "")).pack(fill="x", expand=True)
        for r in results:
            row = t.frame(self.results_row)
            row.pack(fill="x")
            ttk.Button(row, text="Remove", style="Link.TButton", command=lambda i=r.id: (self.ctl.drop_result(i), self.show_results())).pack(side="right")
            WrapLabel(row, text=f"With your next message: {r.title}. {r.text}"[:220], style="Muted.TLabel").pack(side="left", fill="x", expand=True)
        self.results_row.pack(fill="x", before=self.status_row, pady=(t.s(6), 0))

    def _stop_practice_followup(self, note):
        self.ctl._cancel_practice_work(note)
        note.error = "Stopped. The provider may already have received the question."
        self.show_results()

    def practice_this(self):
        text = self.input.get("sel.first", "sel.last") if self.input.tag_ranges("sel") else ""
        scene = second_take.Scene(situation=text[:800]) if text else None
        self.app.show_page("second_take", scene=scene, from_chat=self.ctl.current.mode == "formal")

    def _practice_decision(self, identity, decision):
        try:
            self.ctl.decide_practice_offer(identity, decision)
        except ValueError as exc:
            self.app.announce(str(exc))
        self.render_transcript()

    def consume_practice_command(self):
        self._set_input("")
        self.input.edit_modified(True)
        self.flush_draft()

    def _turn_button(self, label, command):
        b = ttk.Button(self.text, text=label, style="Link.TButton", command=command, cursor="hand2")
        self.text.window_create("write-segment", window=b, align="center")
        self._segment_controls.append(b)

    def _at_bottom(self):
        return self.text.yview()[1] >= 0.999

    def _on_text_scroll(self, first, last):
        self.scroll.set(first, last)
        if float(last) >= 0.999:
            self.jump_btn.place_forget()

    def jump_latest(self):
        self.text.see("end")
        self.jump_btn.place_forget()

    def follow_next(self):
        self._follow = True

    def show_source(self, turn_id):
        self._source_turn = turn_id
        self._highlight_source()

    def clear_source(self):
        if self._source_turn:
            self._source_turn = None
            self.text.tag_remove("source", "1.0", "end")

    def _on_text_resize(self, event):
        gutter = 16 if event.width < self.theme.s(580) else 24
        side = max(self.theme.s(gutter), (event.width - self.theme.s(MAX_COLUMN)) // 2)
        if int(self.text.cget("padx")) != side:
            follow, view = self._at_bottom(), self._capture_view()
            self.text.configure(padx=side)
            if follow:
                self.text.see("end")
            else:
                self._restore_view(view)
        width = max(self.theme.s(240), min(event.width - 2 * side - self.theme.s(8), self.theme.s(700)))
        for (kind, _), (_, _, _, widgets) in self._segments.items():
            if kind == "card" and widgets:
                card = widgets[0]
                if int(card.cget("width")) != width:
                    card.configure(width=width)
                    for child in card.winfo_children():
                        if isinstance(child, ttk.Label):
                            child.configure(wraplength=width - self.theme.s(24))

    def _center_composer(self, event):
        gutter = 16 if event.width < self.theme.s(580) else 24
        side = max(self.theme.s(gutter), (event.width - self.theme.s(MAX_COLUMN)) // 2)
        self.composer_col.pack_configure(padx=side)
        self._resize_input()

    def _readonly_key(self, event):
        if event.state & 0x4 and event.keysym.lower() in ("c", "a"):
            return None
        if event.keysym in ("Up", "Down", "Prior", "Next", "Home", "End", "Left", "Right", "Tab"):
            return None
        return "break"

    # ================================================================ composer
    def _set_input(self, text):
        self.input.delete("1.0", "end")
        if text:
            self.input.insert("1.0", text)
        self.input.edit_modified(False)
        self._placeholder()
        self._resize_input()

    def _placeholder(self):
        if self.frame.focus_get() is self.input or self.input.compare("end-1c", ">", "1.0"):
            self.input_placeholder.place_forget()
        else:
            self.input_placeholder.place(x=self.theme.s(10), y=self.theme.s(8))

    def _on_modified(self, _event):
        if not self.input.edit_modified():
            return
        self.input.edit_modified(False)
        self._placeholder()
        self._resize_input()
        if self._draft_job:
            self.frame.after_cancel(self._draft_job)
        self._draft_job = self.frame.after(600, self._save_draft)

    def _save_draft(self):
        self._draft_job = None
        s = self.ctl.session()
        if s and s["state"] in ("ended", "reviewed"):
            return
        before = self.ctl.current.id
        changed = self.ctl.set_draft(self.input.get("1.0", "end-1c"), desktop_edit=True)
        if changed:
            self.app.sessions.refresh()
        if before != self.ctl.current.id:
            self.refresh(keep_input=True)

    def flush_draft(self):
        if self._draft_job:
            self.frame.after_cancel(self._draft_job)
        if self._draft_job or self.input.edit_modified():
            self.input.edit_modified(False)
            self._save_draft()

    def _resize_input(self):
        try:
            lines = self.input.count("1.0", "end", "displaylines")[0]
        except (tk.TclError, TypeError):
            lines = int(self.input.index("end-1c").split(".")[0])
        avail = max(1, self.frame.winfo_height() - self.header.winfo_height())
        want = composer_lines(lines, avail, self.theme.line_px(), 4 if self.app.mode == "compact" else 6)
        if int(self.input.cget("height")) != want:
            self.input.configure(height=want)

    # ================================================================ dictation
    def toggle_dictation(self):
        state = self.ctl.dictation_state()
        if state == "recording":
            self.stop_dictation()
        elif state is None:
            self.start_dictation()

    def start_dictation(self):
        if self.app.defer_capture_until_silent():
            return
        from app.dictation import DictationError
        try:
            self._dictation_id = self.ctl.start_dictation()
        except DictationError as e:
            self.app.announce(str(e))
            if "Settings" in str(e):
                self.app.show_page("settings")
            return
        except RuntimeError as e:
            self.app.announce(str(e))
            return
        self.app.announce("Recording. Click Stop when you're done; nothing is sent.")
        self._show_dictation()

    def stop_dictation(self):
        if self.ctl.dictation_state() != "recording":
            return
        # The transcript goes where the cursor is now; the mark moves with edits made while transcribing.
        self.input.mark_set("dictation", "insert")
        self.input.mark_gravity("dictation", "left")
        self.ctl.stop_dictation()
        self._show_dictation()
        self.app.pump()

    def cancel_dictation(self):
        self.ctl.cancel_dictation()
        self._dictation_id = None
        self._show_dictation()
        self.app.announce("Dictation cancelled. Your draft is unchanged.")

    def _show_dictation(self):
        if self._dictation_job:
            self.frame.after_cancel(self._dictation_job)
            self._dictation_job = None
        state = self.ctl.dictation_state()
        self.app.refresh_companion()
        if state is None:
            self.dictation_bar.pack_forget()
            self.mic_btn.configure(text="Dictate")
            self.theme.use_image(self.mic_btn, "mic")
            self.mic_btn.state(["!disabled"])
            return
        if not self.dictation_bar.winfo_manager() and self.input.winfo_manager():
            self.dictation_bar.pack(fill="x", before=self.input, pady=(self.theme.s(6), 0))
        if state == "recording":
            secs = int(self.ctl.dictation_elapsed())
            self.dictation_lbl.configure(text=f"● Recording {secs // 60}:{secs % 60:02d}")
            self.mic_btn.configure(text="Stop dictation")
            self.theme.use_image(self.mic_btn, "stop")
            self.mic_btn.state(["!disabled"])
            if self.ctl.dictation_full():
                self.app.announce("The recording reached five minutes and stopped.")
                self.stop_dictation()
                return
            self._dictation_job = self.frame.after(250, self._show_dictation)
        else:
            self.dictation_lbl.configure(text="Transcribing on this computer… you can keep editing")
            self.mic_btn.configure(text="Transcribing…")
            self.theme.use_image(self.mic_btn, "mic")
            self.mic_btn.state(["disabled"])

    def on_dictation_done(self, event):
        """Inserts the transcript at the saved cursor position, keeping everything else in the draft."""
        if event.data.get("id") != self._dictation_id:
            return
        self._dictation_id = None
        self._show_dictation()
        text = event.data.get("text", "").strip()
        if not text:
            self.app.announce("No speech was recognised. Your draft is unchanged.")
            return
        at = "dictation" if "dictation" in self.input.mark_names() else "insert"
        before = self.input.get(f"{at} -1c", at)
        after = self.input.get(at, f"{at} +1c")
        if before and not before.isspace():
            text = " " + text
        if after and not after.isspace() and after not in ".,;:!?)":
            text = text + " "
        self.input.insert(at, text)
        self.input.mark_set("insert", f"{at} + {len(text)}c")
        self.input.see("insert")
        self.input.focus_set()
        self.app.announce("Dictation added to your draft. Edit it, then press Send when you're ready.")

    def on_dictation_failed(self, event):
        if event.data.get("id") != self._dictation_id:
            return
        self._dictation_id = None
        self._show_dictation()
        self.app.announce(event.data.get("message", "Dictation failed. Your draft is unchanged."))

    def _enter_send(self, _event):
        """Enter sends. While a reply is being prepared it does nothing, so a stray Enter never stops it
        (the Stop button does that)."""
        if self.ctl.preparing is not None or (self.ctl.pending is not None and
                                              self.ctl.pending[0] == self.ctl.current.id):
            self.app.announce("A reply is being prepared. Press Stop to cancel it.")
        else:
            self.send_or_stop()
        return "break"

    def _new_line(self, _event):
        if self.input.tag_ranges("sel"):
            self.input.delete("sel.first", "sel.last")
        self.input.insert("insert", "\n")
        self.input.see("insert")
        return "break"

    def _focus_next(self, _event):
        self.input.tk_focusNext().focus_set()
        return "break"

    def _focus_prev(self, _event):
        self.input.tk_focusPrev().focus_set()
        return "break"

    def focus_composer(self):
        if self.input.winfo_ismapped():
            self.input.focus_set()

    def _mode_changed(self):
        try:
            self.ctl.set_mode(self.mode_var.get())
        except ValueError:
            self.mode_var.set(self.ctl.current.mode)
            return
        self.use_ai_by_default()
        self.refresh(keep_input=True)
        if self.ctl.current.mode == "yapping":
            self.app.announce("Yapping: talk about any topic for fun. Nothing is written to your contexts or "
                              "goals when you close it.")
        else:
            self.app.announce("Formal: a reflection session, saved to your contexts and goals when it ends.")

    def _storage_changed(self):
        try:
            self.ctl.set_persistence(self.storage_var.get())
        except ValueError:
            self.storage_var.set(self.ctl.current.persistence)
        self.use_ai_by_default()       # some agents can't be used for session-only chats
        self.refresh(keep_input=True)

    def _settings_changed(self, **changes):
        self.ctl.set_settings(**changes)
        self._update_feeling_button()
        if self.ctl.current.id is None:
            self._update_storage_label()
            self.setup_lbl.configure(text=self._setup_text())
        if "approach" in changes or "style" in changes:
            self.frame.after_idle(self._build_options_menu)   # not while its own menu entry is running
            if "style" in changes:
                self.frame.after_idle(lambda: self.refresh(keep_input=True))
        if "feeling" in changes:
            self.focus_composer()
            self.app.announce(f"Feeling set to {changes['feeling'].label}")
        elif "approach" in changes:
            label = approaches.resolve(changes["approach"]).label
            self.app.announce(f"Reflection approach set to {label} for your next message")
        elif "style" in changes:
            self.app.announce(f"Yapping style set to {yapping.resolve(changes['style']).label} for your next "
                              "message")
        else:
            self.app.announce("Session options updated for the next reply")

    def _setup_text(self):
        s = self.ctl.current.settings
        if self.ctl.current.mode == "yapping":
            return f"{s.depth.label} · {yapping.resolve(s.style).label}"
        return f"{s.depth.label} · {approaches.resolve(s.approach).label}"

    # ================================================================ intents
    def send_or_stop(self):
        if self.ctl.preparing is not None or (self.ctl.pending is not None and
                                              self.ctl.pending[0] == self.ctl.current.id):
            self.ctl.stop()
            self.refresh_status()
            return
        text = self.input.get("1.0", "end-1c")
        if not text.strip():
            self.app.announce("Write a message first")
            return
        self.hide_startup_followup()
        if safety.danger_cue(text):    # before any question, check or call
            self.show_help()
        elif self.ctl.current.mode == "formal" and self._followup_command(text):
            return
        elif self._answered_practice(text):
            return
        elif self.ctl.current.mode == "formal" and (objective := second_take.direct(text)) and not safety.medical_request(text):
            self.app.show_page("second_take", from_chat=True, consume_acceptance=True,
                               scene=second_take.Scene(situation=objective, objective=objective))
            return
        elif self._answered_card(text):
            return
        if self.ctl.current.route != "remote":
            self._ask_for_replies(text)
            return
        if self.ctl.current.settings.feeling is None and self.ctl.current.mode != "yapping":
            self.app.announce("Choose how you're feeling before the first reply. You can also write without "
                              "a reply.")
            self.feeling_btn.focus_set()
            return
        try:
            self.ctl.prepare_remote(text)
        except (ValueError, RuntimeError) as e:
            self.app.announce(str(e))
            return
        self.refresh_status()
        self.app.pump()

    def _followup_command(self, text):
        if text.strip().casefold() in ("open for you", "show my reminders"):
            self.consume_practice_command()
            self.app.show_page("for_you", view="Today")
            return True
        match = re.fullmatch(
            r"(?:ask|remind) me (?:on )?(\d{4}-\d{2}-\d{2}|today|tomorrow|"
            r"monday|tuesday|wednesday|thursday|friday|saturday|sunday) (?:to |whether |if )(.+)",
                             text.strip(), re.IGNORECASE)
        if match:
            when = match[1].lower()
            today = clock.today()
            weekdays = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
            if when in weekdays:
                when = (today + timedelta(days=(weekdays.index(when) - today.weekday()) % 7)).isoformat()
            elif when in ("today", "tomorrow"):
                when = (today + timedelta(days=when == "tomorrow")).isoformat()
            def saved():
                self.consume_practice_command()
                self.app.announce("Reminder saved")
            reminder_dialog(self.app, question=match[2], day=when, done=saved)
            return True
        return False

    def hide_startup_followup(self):
        if self._startup_followup is not None:
            bookmark = self.capture_reflow()
            self._startup_followup.destroy()
            self._startup_followup = None
            self._restore_followup_view(bookmark)

    def _restore_followup_view(self, bookmark):
        owner = self.ctl.current
        self.frame.after_idle(lambda: self.restore_reflow(bookmark)
                              if self.ctl.current is owner and self.app.page_name == "conversation" else None)

    def show_startup_followup(self):
        row = self.ctl.startup_followup()
        if row:
            self.show_followup(row, "What's on today")

    def show_followup(self, row, title):
        self.hide_startup_followup()
        bookmark = self.capture_reflow()
        t = self.theme
        box = self._startup_followup = t.frame(self.bottom, "panel")
        box.pack(fill="x", before=self.composer_col)
        WrapLabel(box, text=title, style="Panel.TLabel").pack(anchor="w", padx=t.s(10))
        question = "One follow-up is available." if self.ctl.pref("proactive_private") == "1" else row["question"]
        WrapLabel(box, text=question, style="Panel.TLabel").pack(anchor="w", padx=t.s(10))
        holder = t.frame(box, "panel")
        holder.pack(fill="x", padx=t.s(8))

        def open_page(action=None):
            self.hide_startup_followup()
            self.app.show_page("for_you", view="Today", focused=row["id"])
            if action:
                getattr(self.app.get_page("for_you"), action)(row)

        def dismiss():
            try:
                self.ctl.change_followup(row, "dismiss")
            except ValueError as error:
                self.app.announce(str(error))
            self.hide_startup_followup()

        actions = (("Open For You", open_page), ("Talk about it", lambda: open_page("talk")),
                   ("Done", lambda: open_page("done")), ("Later", lambda: open_page("later")),
                   ("Dismiss", dismiss),
                   ("Start my own chat" if title == "What's on today" else "Keep chatting", self.hide_startup_followup))
        flow_buttons(holder, [ttk.Button(holder, text=text, command=fn) for text, fn in actions], gap=t.s(5))
        self._restore_followup_view(bookmark)

    def _answered_practice(self, text):
        answer = clear_answer(text)
        cards = [c for c in self.ctl.practice_offers_here() if c["shown"]]
        if not cards or not answer or self.ctl.current.mode != "formal":
            return False
        if text.strip().lower().startswith(("add it", "yes, add it", "yes add it", "accept")):
            return False
        turns = self.ctl.turns()
        other = any(o["state"] == "shown" and o["turn_id"] == turns[-1]["id"] for o in self.ctl.experiment_cards())
        if len(cards) != 1 or other or "?" in turns[-1]["text"] or any(
                p["status"] == "pending" for p in self._visible_proposals()):
            self.app.announce("Choose the invitation or proposal you meant.")
            return True
        card = cards[0]
        if answer == "yes":
            self.app.show_page("second_take", invitation=card["id"], consume_acceptance=True)
        else:
            self._practice_decision(card["id"], "rejected")
            self.consume_practice_command()
        return True

    def _answered_card(self, text):
        """A plain yes or no to the one open experiment card. It is kept as a journal entry and not sent."""
        try:
            answer = self.ctl.take_offer_answer(text)
        except ValueError as e:
            self.app.announce(str(e))
            return False
        if answer is None:
            return False
        self._set_input("")
        self.follow_next()
        self.refresh(keep_input=True)
        self.app.announce("Added to Experiments. Your answer was not sent." if answer["answer"] == "yes" else "It won't come up again. Your answer was not sent.")
        return True

    def _ask_for_replies(self, text):
        """Send in a writing-only session: nothing is sent unless the user turns AI replies on here."""
        if self.help_open() and safety.danger_cue(text):
            self.app.announce("Help is open. Nothing was sent: this session is for writing only.")
            return                     # no question in front of the help card
        reason = self.ctl.remote_block_reason()
        if reason:
            choice = self.app.choose("Writing only", f"{reason}\n\nNothing was sent. Your message is still in the "
                                     "composer.", ["Write without a reply", "Open Settings", "Keep editing"])
        else:
            choice = self.app.choose("Writing only", "This session is for writing only, so nothing was sent. Turn on AI "
                                     f"replies from {self._agent_name()}? You review the request first. It can include "
                                     "what was written here before.",
                                     ["Turn on AI replies", "Write without a reply", "Keep editing"])
        if choice == "Turn on AI replies":
            self._set_route("remote")
            self.focus_composer()
        elif choice == "Write without a reply":
            self.write_journal()
        elif choice == "Open Settings":
            self.app.show_page("settings")
        else:
            self.focus_composer()

    def _after_send(self, result):
        self._set_input("")
        self.follow_next()
        self._source_turn = None
        self.refresh(keep_input=True)
        self.app.sessions.refresh()
        self.app.pump()
        if result["danger"]:
            self.show_help()
        if result.get("removed"):
            self.app.refresh_progress()
            self.app.announce("Sent. The contexts you removed stay out of this session.")
        elif result.get("notice"):
            self.app.announce(result["notice"])

    # ---------------------------------------------------------------- reviews before anything is sent
    def on_helper_review(self):
        helper = self.ctl.prepared_helper()
        if helper is None or helper.session_key is not self.ctl.current:
            return
        self.refresh_status()
        answer = remote_preview.review_helper(self.app, helper)
        if self.ctl.prepared_helper() is not helper:
            return                     # the session or the message changed meanwhile
        try:
            if answer in ("session", "once"):
                self.ctl.approve_helper(answer)
            else:
                self.ctl.decline_helper(answer)
        except (ValueError, RuntimeError) as e:
            self.ctl.decline_helper()
            self.app.announce(str(e))
            return
        self.refresh_status()
        self.app.pump()
        if answer is None:
            self.focus_composer()
            self.app.announce("Nothing was sent. Your message is still in the composer.")

    def on_remote_review(self):
        prepared = self.ctl.prepared
        if prepared is None or prepared.session_key is not self.ctl.current:
            return
        self.refresh_status()
        approved = remote_preview.review(self.app, prepared)
        if self.ctl.prepared is not prepared:
            return
        if approved is None:
            self.ctl.decline_remote()
            self._offer_alternatives("The main agent received nothing. Your message is still in the composer.")
            return
        result = self.ctl.approve_remote(approved)
        if result.get("rebuilt"):                    # the new request comes for review right after this
            self.app.announce("Nothing was sent: a context changed since this was prepared. Please review it again.")
            return
        self._after_send(result)

    def on_remote_failed(self, message):
        self.refresh_status()
        self._offer_alternatives(f"{message} Your message is still in the composer.")

    def _offer_alternatives(self, message):
        if self.help_open():
            self.app.announce(message)     # no question in front of the help card
            return
        choice = self.app.choose("Not sent", message, ["Keep editing", "Write without a reply"])
        if choice == "Write without a reply":
            self.write_journal()
        else:
            self.focus_composer()

    def write_journal(self):
        text = self.input.get("1.0", "end-1c")
        if not text.strip():
            self.app.announce("Write something first")
            return
        self.ctl.write_journal(text)
        self._set_input("")
        self.follow_next()
        self.refresh(keep_input=True)
        self.app.sessions.refresh()
        if safety.danger_cue(text):
            self.show_help()
        self.app.announce("Saved without a reply")

    def retry(self, turn_id):
        try:
            self.ctl.retry(turn_id)
        except (ValueError, RuntimeError) as e:
            self.app.announce(str(e))
            return
        self.follow_next()
        self.refresh(keep_input=True)
        self.app.pump()

    def edit_failed(self, turn_id):
        text = self.ctl.edit_failed(turn_id)
        current = self.input.get("1.0", "end-1c").strip()
        self._set_input(text + ("\n\n" + current if current else ""))
        self.refresh(keep_input=True)
        self.focus_composer()

    def continue_session(self):
        s = self.ctl.session()
        if not s or s["state"] != "reviewed":
            return
        self.ctl.continue_session(s["id"])
        self.app.after_return_to_chat()
        self.app.announce("Session continued. Write when you're ready.")
        self.focus_composer()

    def end_session(self):
        s = self.ctl.session()
        if not s or s["state"] != "open":
            return
        if self.ctl.pending is not None:
            choice = self.app.choose("Reply in progress", "Wait for the reply or stop it before ending the session.",
                                     ["Wait", "Stop reply"])
            if choice == "Stop reply" and self.ctl.pending and self.ctl.pending[0] == self.ctl.current.id:
                self.ctl.stop()
                self.refresh_status()
            return
        draft = self.input.get("1.0", "end-1c")
        final = ""
        if draft.strip():
            choice = self.app.choose("Unsent text",
                                     "You have text that hasn't been sent. What should happen to it?",
                                     ["Save as final journal entry", "Return to draft"])
            if choice != "Save as final journal entry":
                self.focus_composer()
                return
            final = draft
        self.ctl.end_session(final)
        self._set_input("")
        self.refresh()
        self.app.sessions.refresh()
        if self.ctl.current.mode == "yapping":
            self.app.announce("Yapping session closed. Nothing was written to your contexts or goals.")
            return
        self.app.open_end_review()
        self.app.pump()

    # ================================================================ help card
    def help_open(self):
        return bool(self.help_scroll.outer.winfo_manager())

    def toggle_help(self):
        if self.help_open():
            self.hide_help()
        else:
            self.show_help(opener=self.help_btn)

    def show_help(self, opener=None):
        self.app.stop_speaking()
        self.stop_activity()
        if self.help_open():
            return
        self.help_panel.fill()
        self._help_opener = opener or self.frame.focus_get()
        self._place_help()
        self.help_scroll.to_top()
        self.help_scroll.outer.lift()
        self.app.announce("Help card opened")

    def _place_help(self):
        t = self.theme
        width = max(1, min(self.middle.winfo_width() - t.s(24), t.s(560)))
        height = max(1, min(self.middle.winfo_height() - t.s(8),
                            max(self.help_card.winfo_reqheight(), t.s(230))))
        self.help_scroll.outer.place(relx=0.5, rely=1, y=-t.s(4), anchor="s", width=width, height=height)

    def hide_help(self):
        self.help_scroll.outer.place_forget()
        if self._help_opener is not None:
            try:
                self._help_opener.focus_set()
            except tk.TclError:
                pass
