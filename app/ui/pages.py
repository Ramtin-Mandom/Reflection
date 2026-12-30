"""Settings, and the header shared by centre pages (planning pages are in planning_pages.py)."""
import tkinter as tk
from datetime import date
from functools import partial
from tkinter import filedialog, messagebox, ttk

from app import APP_VERSION, approaches, clock
from app.ui.agents_section import AgentsSection
from app.ui.widgets import ScrollPage, WrapLabel, clear

def page_header(page, title):
    t = page.theme
    head = t.frame(page.frame)
    head.pack(fill="x", padx=t.s(16), pady=(t.s(10), t.s(6)))
    bar = t.frame(head)
    bar.pack(fill="x")
    ttk.Button(bar, text="← Back", style="Link.TButton",
               command=page.app.back_to_conversation).pack(side="left")
    def back_to_compact():
        page.app.back_to_compact()

    back = ttk.Button(bar, text="Back to Compact", style="Link.TButton", command=back_to_compact)
    restore = ttk.Button(bar, text="Exit full-screen", style="Link.TButton", command=page.app.toggle_fullscreen)
    page.restore_window = restore
    def map_header(_event):
        if page.app.compact_origin is page.app.ctl.current:
            back.pack(side="right")
        else:
            back.pack_forget()
        if page.app.mode == "fullscreen":
            restore.pack(side="right")
        else:
            restore.pack_forget()

    head.bind("<Map>", map_header)
    page.heading = ttk.Label(head, text=title, style="Title.TLabel", takefocus=True)
    page.heading.pack(side="top", anchor="w", pady=(t.s(4), 0))
    t.frame(page.frame, "border", height=1).pack(fill="x")
    return head


class SettingsPage:
    CATEGORIES = ("Appearance & window", "Sessions", "Privacy & storage", "AI agents",
                  "Dictation", "Elder & voice", "Connections", "Help & shortcuts")

    def __init__(self, parent, app):
        self.app, self.ctl, self.theme = app, app.ctl, app.theme
        t = self.theme
        self.frame = t.frame(parent)
        page_header(self, "Settings")
        self.category = tk.StringVar(value="AI agents")
        self.selector = ttk.Menubutton(self.frame, textvariable=self.category, style="Menubutton.TMenubutton")
        menu = t.menu(self.selector)
        self.selector.configure(menu=menu)
        content = t.frame(self.frame)
        content.pack(fill="both", expand=True)
        self.categories = t.frame(content, "panel")
        for category in self.CATEGORIES:
            menu.add_radiobutton(label=category, value=category, variable=self.category, command=self.refresh)
            ttk.Radiobutton(self.categories, text=category, value=category, variable=self.category,
                            style="Panel.TRadiobutton", command=self.refresh).pack(
                fill="x", padx=t.s(12), pady=t.s(4), anchor="w")
        self.scroll = ScrollPage(content, t, max_width=t.s(760))
        self.scroll.outer.pack(side="left", fill="both", expand=True)
        self.frame.bind("<Configure>", self._layout_categories)
        self.body = self.scroll.body
        self.dot_message = ""          # the last Send to Dot setup problem, shown under the form
        self.phone_message = ""        # the last Phone access problem, shown under its form
        self.agents = None             # the AI agents section, once shown

    def _layout_categories(self, event):
        wide = event.width >= self.theme.s(690) and self.theme.text_scale <= 130
        if wide and not self.categories.winfo_manager():
            self.selector.pack_forget()
            self.categories.pack(side="left", fill="y", before=self.scroll.outer)
        elif not wide and not self.selector.winfo_manager():
            self.categories.pack_forget()
            self.selector.pack(anchor="w", padx=self.theme.s(24), pady=(self.theme.s(12), 0),
                               before=self.categories.master)

    def _section(self, title, icon=None):
        t = self.theme
        head = t.frame(self.body)
        head.pack(fill="x", padx=t.s(24), pady=(t.s(20), t.s(6)))
        lbl = ttk.Label(head, text=title, style="Heading.TLabel", compound="left")
        if icon:
            t.use_image(lbl, icon)
        lbl.pack(anchor="w")
        box = t.frame(self.body)
        box.pack(fill="x", padx=t.s(24))
        return box

    def refresh(self, category=None):
        if category in self.CATEGORIES:
            self.category.set(category)
        clear(self.body)
        self.agents = None
        chosen = self.category.get()
        if chosen == "Appearance & window":
            self._appearance_section()
        elif chosen == "Sessions":
            self._sessions_section()
        elif chosen == "Privacy & storage":
            self._privacy_section()
        elif chosen == "AI agents":
            self.agents = AgentsSection(self._section("AI agents"), self.app)
        elif chosen == "Dictation":
            self._dictation_section()
        elif chosen == "Elder & voice":
            self._elder_section()
        elif chosen == "Connections":
            self._connections_section()
        else:
            self._help_section()

    def _appearance_section(self):
        t, ctl = self.theme, self.ctl
        box = self._section("Appearance")
        theme_var = tk.StringVar(value=ctl.pref("theme"))
        row = t.frame(box)
        row.pack(fill="x")
        for value, label in (("light", "Light"), ("dark", "Dark"), ("system", "Follow system")):
            ttk.Radiobutton(row, text=label, value=value, variable=theme_var,
                            command=lambda: self.app.set_theme(theme_var.get())).pack(side="left",
                                                                                       padx=(0, t.s(12)))
        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(8), 0))
        ttk.Label(row, text="Text size").pack(side="left")
        sizes = {"90%": 90, "100%": 100, "115%": 115, "130%": 130, "150%": 150, "175%": 175, "200%": 200}
        size = ttk.Combobox(row, values=list(sizes), state="readonly", width=6, font=t.fonts["label"])
        size.set(f"{ctl.pref('text_scale')}%")
        size.pack(side="left", padx=(t.s(8), 0))
        size.bind("<<ComboboxSelected>>", lambda e: self.app.set_text_scale(sizes[size.get()]))

        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(8), 0))
        ttk.Label(row, text="Motion").pack(side="left")
        motion = ttk.Combobox(row, values=("System", "Reduced", "Full"), state="readonly", width=9)
        motion.set(ctl.pref("motion") or "System")
        motion.pack(side="left", padx=t.s(8))
        motion.bind("<<ComboboxSelected>>", lambda e: self.app.set_motion(motion.get()))
        auto = tk.BooleanVar(value=self.app.automatic_compact)
        ttk.Checkbutton(box, text="Automatic Compact on resize", variable=auto,
                        command=lambda: self.app.set_automatic_compact(auto.get())).pack(
            anchor="w", pady=(t.s(8), 0))
        for panel in ("sessions", "progress"):
            shown = tk.BooleanVar(value=not self.app.prefs_hidden[panel])
            ttk.Checkbutton(box, text=f"Show {panel.title()}", variable=shown,
                            command=lambda n=panel, v=shown: self.app.set_panel_visibility(n, v.get())).pack(anchor="w")
        WrapLabel(box, text="F11 toggles Full-screen. In Window, choose Compact or Standard.").pack(
            fill="x", pady=t.s(8))
        ttk.Button(box, text="Open Compact", command=partial(self.app.set_mode, "compact")).pack(anchor="w")

    def _privacy_section(self):
        t, ctl = self.theme, self.ctl
        box = self._section("Privacy & storage", "privacy")
        WrapLabel(box, text="Writing, check-ins, contexts, goals and Help stay on this computer. AI replies come from "
                            "the agents you choose under AI agents: you review what each session shares first, and "
                            "it goes with your words as you wrote them. When you ask for something to be passed to "
                            "Dot and Send to Dot is set up, the message is sent to your Slack DM with Dot when you "
                            "click it. "
                            "Dictation stays on this computer. Saved chats, contexts and goals are stored in your "
                            "private app folder: "
                            f"{ctl.data_dir}. Device encryption (BitLocker) is recommended.",
                  style="Muted.TLabel").pack(fill="x")
        storage = tk.StringVar(value=ctl.pref("storage_default"))
        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(8), 0))
        ttk.Label(row, text="New sessions:").pack(side="left")
        for value, label in (("saved", "Saved on device"), ("session_only", "Session only")):
            ttk.Radiobutton(row, text=label, value=value, variable=storage,
                            command=lambda: ctl.set_pref("storage_default", storage.get())).pack(
                side="left", padx=(t.s(8), 0))
        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(10), 0))
        ttk.Button(row, text="Export JSON…", command=lambda: self._export("json")).pack(side="left")
        ttk.Button(row, text="Export Markdown…", command=lambda: self._export("md")).pack(side="left",
                                                                                         padx=(t.s(8), 0))
        ttk.Button(row, text="Back up…", command=self._backup).pack(side="left", padx=(t.s(8), 0))
        ttk.Button(row, text="Restore…", command=self._restore).pack(side="left", padx=(t.s(8), 0))
        WrapLabel(box, text="To delete a chat, right-click it in the session list. You'll see the summaries, "
                            "memories and progress that depend on it first.", style="Muted.TLabel").pack(
            fill="x", pady=(t.s(8), 0))

        mems = ctl.memories()
        if mems:
            ttk.Label(box, text=f"Memory from earlier versions ({len(mems)})", style="Heading.TLabel").pack(
                anchor="w", pady=(t.s(12), 0))
            WrapLabel(box, text="Items approved in the old item-by-item review. They're no longer used in "
                                "replies, where only your contexts and goals count. Delete them here, or keep "
                                "them in your exports.", style="Muted.TLabel").pack(fill="x")
        for m in mems:
            row = t.frame(box)
            row.pack(fill="x", pady=(t.s(4), 0))
            kind = m["kind"].replace("_", " ").capitalize()
            origin = {"user_entry": "written by you", "user_statement": "your statement",
                      "model_inference": "model suggestion you approved"}[m["origin"]]
            WrapLabel(row, text=f"{kind}: {m['text']}  ({origin})").pack(side="left", fill="x", expand=True)
            ttk.Button(row, text="Delete", style="Link.TButton",
                       command=lambda mid=m["id"]: self._delete_memory(mid)).pack(side="right")

    def _connections_section(self):
        self._dot_section()
        self._phone_section()
        box = self._section("Schedule Maxing", "schedule-connection")
        WrapLabel(box, text="Disconnected", style="Muted.TLabel").pack(fill="x")

    def _elder_section(self):
        t = self.theme
        box = self._section("Elder & voice")
        shown = tk.BooleanVar(value=self.ctl.pref("elder_visible") != "0")
        def visibility():
            self.ctl.set_pref("elder_visible", "1" if shown.get() else "0")
            self.app.conversation.update_header_buttons(*self.app.modes)

        ttk.Checkbutton(box, text="Show Elder in Standard", variable=shown, command=visibility).pack(anchor="w")
        speech = tk.BooleanVar(value=self.ctl.pref("elder_speech") == "1")

        def speech_changed():
            self.ctl.set_pref("elder_speech", "1" if speech.get() else "0")
            if not speech.get():
                self.app.stop_speaking()
            self.app.conversation.render_transcript()

        ttk.Checkbutton(box, text="Enable Read aloud on replies", variable=speech, command=speech_changed).pack(anchor="w")
        muted = tk.BooleanVar(value=self.ctl.pref("elder_muted") == "1")
        ttk.Checkbutton(box, text="Mute Elder", variable=muted, command=self.app.toggle_mute).pack(anchor="w",
                                                                                                  pady=t.s(8))
        ttk.Label(box, text="Output volume").pack(anchor="w")
        volume = ttk.Combobox(box, values=[f"{i}%" for i in range(0, 101, 10)], state="readonly", width=8)
        volume.set(f"{self.ctl.pref('elder_volume') or '80'}%")
        volume.pack(anchor="w", pady=(0, t.s(8)))
        volume.bind("<<ComboboxSelected>>", lambda e: self.ctl.set_pref("elder_volume", volume.get().rstrip("%")))
        WrapLabel(box, text="Elder uses Microsoft David Desktop on this PC. Spoken phrases appear as captions.",
                  style="Muted.TLabel").pack(fill="x")
        ttk.Button(box, text="Play voice sample", command=self.app.read_aloud).pack(anchor="w", pady=t.s(8))
        self.voice_status = WrapLabel(box, style="Muted.TLabel")
        self.voice_status.pack(fill="x")
        self.voice_stop = ttk.Button(box, text="Stop speaking", command=self.app.stop_speaking)
        ttk.Button(box, text="Open Companion view", command=self.app.show_companion).pack(anchor="w")

    def show_speech_status(self, text, active):
        if not hasattr(self, "voice_status") or not self.voice_status.winfo_exists():
            return
        self.voice_status.configure(text=text)
        if active:
            self.voice_stop.pack(anchor="w")
        else:
            self.voice_stop.pack_forget()

    def _help_section(self):
        t = self.theme
        box = self._section("Help & shortcuts")
        for line in ("F6 / Shift+F6 · Cycle visible regions", "F11 · Full-screen",
                     "Ctrl+N · New session", "Ctrl+L · Focus writing", "Enter or Ctrl+Enter · Composer action",
                     "Shift+Enter · New line", "Escape · Close the active sheet or drawer"):
            WrapLabel(box, text=line).pack(fill="x", pady=t.s(3))

        def help_now():
            self.app.show_page("conversation", remember=False)
            self.app.conversation.show_help()

        ttk.Button(box, text="Open Help", command=help_now).pack(anchor="w", pady=t.s(8))
        ttk.Button(box, text="My plan for hard moments", command=lambda: self.app.show_page("mental")).pack(anchor="w")
        ttk.Label(box, text=f"Version {APP_VERSION}", style="Muted.TLabel").pack(anchor="w", pady=t.s(12))

    def _sessions_section(self):
        t, ctl = self.theme, self.ctl
        box = self._section("Sessions")
        row = t.frame(box)
        row.pack(fill="x")
        ttk.Label(row, text="Default reflection approach").pack(side="left")
        by_label = {a.label: a for a in approaches.APPROACHES}
        pick = ttk.Combobox(row, values=list(by_label), state="readonly", width=28, font=t.fonts["label"])
        pick.set(approaches.resolve(ctl.default_approach()).label)
        pick.pack(side="left", padx=(t.s(8), 0))
        about = WrapLabel(box, style="Muted.TLabel")
        about.pack(fill="x", pady=(t.s(6), 0))

        def describe():
            a = by_label[pick.get()]
            about.configure(text=f"{a.term}. {a.description}")

        def chosen(_event):
            a = by_label[pick.get()]
            ctl.set_default_approach(a.id)
            describe()
            self.app.conversation.refresh(keep_input=True)
            self.app.announce(f"New sessions will start with {a.label}")

        pick.bind("<<ComboboxSelected>>", chosen)
        describe()
        WrapLabel(box, text="Guided reflection approaches shape the kind of questions you're asked. They are not "
                            "therapy, and any exercise stays optional. The default applies to new sessions; to "
                            "change one session, use Session options → Reflection approach.",
                  style="Muted.TLabel").pack(fill="x", pady=(t.s(4), 0))

    def _dictation_section(self):
        t, ctl = self.theme, self.ctl
        box = self._section("Dictation")
        WrapLabel(box, style="Muted.TLabel", text=(
            "Click Dictate next to the message box, speak, then click Stop. The words are added to your draft at "
            "the cursor; nothing is sent until you press Send. Speech is recognised on this computer, audio stays "
            "in memory and is discarded right after, and nothing is logged.")).pack(fill="x")
        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(8), 0))
        ttk.Label(row, text="Microphone").pack(side="left")
        names = ctl.mic_devices()
        choice = ctl.mic_choice()
        values = ["System default"] + names + ([choice] if choice and choice not in names else [])
        pick = ttk.Combobox(row, values=values, state="readonly", width=40, font=t.fonts["label"])
        pick.set(choice or "System default")
        pick.pack(side="left", padx=(t.s(8), 0))

        def chosen(_e):
            value = pick.get()
            ctl.set_mic("" if value == "System default" else value)
            self.app.announce(f"Microphone: {value}")
            self.refresh()

        pick.bind("<<ComboboxSelected>>", chosen)
        ttk.Button(row, text="Refresh list", style="Link.TButton", command=self.refresh).pack(side="left",
                                                                                             padx=(t.s(8), 0))
        problem = ctl.mic_problem()
        if problem:
            WrapLabel(box, text=problem, style="TLabel").pack(fill="x", pady=(t.s(4), 0))
        st = ctl.speech_status()
        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(8), 0))
        if not st["engine"]:
            text = "The speech recognizer isn't included in this copy of the app, so dictation is unavailable."
        elif st["installed"]:
            text = f"Speech model: Whisper {st['model']}, installed. Works offline."
        elif ctl.speech_install is not None:
            text = f"Downloading the Whisper {st['model']} speech model (about {st['size_mb']} MB)…"
        else:
            text = (f"Speech model: not installed. Dictation needs a one-time download of the Whisper {st['model']} "
                    f"model, about {st['size_mb']} MB, from Hugging Face. After that it works offline.")
        WrapLabel(row, text=text, style="Muted.TLabel").pack(side="left", fill="x", expand=True)
        if st["engine"] and not st["installed"] and ctl.speech_install is None:
            ttk.Button(box, text=f"Download speech model ({st['size_mb']} MB)", command=self._install_speech).pack(
                anchor="w", pady=(t.s(6), 0))
        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(8), 0))
        ttk.Label(row, text="Run on").pack(side="left")
        device = tk.StringVar(value=ctl.pref("dictation_device") or "cpu")
        for value, label in (("cpu", "CPU (recommended while the local chat model uses the GPU)"),
                             ("cuda", "GPU (needs NVIDIA CUDA libraries)")):
            ttk.Radiobutton(row, text=label, value=value, variable=device,
                            command=lambda: ctl.set_pref("dictation_device", device.get())).pack(
                side="left", padx=(t.s(8), 0))
        if st.get("notice"):
            WrapLabel(box, text=st["notice"], style="Muted.TLabel").pack(fill="x")
        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(8), 0))
        ttk.Label(row, text="Language").pack(side="left")
        langs = {"Detect automatically": "", "English": "en", "Persian (Farsi)": "fa", "French": "fr",
                 "German": "de", "Spanish": "es"}
        lang = ttk.Combobox(row, values=list(langs), state="readonly", width=22, font=t.fonts["label"])
        lang.set(next((k for k, v in langs.items() if v == ctl.pref("dictation_language")), "Detect automatically"))
        lang.pack(side="left", padx=(t.s(8), 0))
        lang.bind("<<ComboboxSelected>>", lambda e: ctl.set_pref("dictation_language", langs[lang.get()]))

    def _install_speech(self):
        try:
            self.ctl.install_speech_model()
        except RuntimeError as e:
            self.app.announce(str(e))
            return
        self.app.announce("Downloading the speech model. You can keep using the app.")
        self.app.pump()
        self.refresh()

    def _dot_section(self):
        t, ctl = self.theme, self.ctl
        from app import slack_dot
        box = self._section("Send to Dot")
        WrapLabel(box, style="Muted.TLabel", text=(
            "Optional. Ask for something in a chat (“put a study block on my calendar for Sunday”, "
            "“send this to Dot: …”): the main agent writes the message for Dot next to its answer, and a card "
            "shows the exact text. Click Send to Dot and the app posts it, as you, to your Slack DM with Dot; the "
            "card then says whether Slack confirmed it. A request made on the phone is posted right away. Never "
            "the conversation, contexts, goals or notes. Outbound only: Reflection doesn't read "
            "Slack. It needs a Slack user token (xoxp-…) from your own Slack app with the user scopes chat:write, "
            "im:write and users:read; the token is kept in Windows Credential Manager. See the README for the "
            "five setup steps.")).pack(fill="x")
        dest = ctl.dot_destination()
        if dest is not None:
            mode = "Automatic sending" if dest.mode == "auto" else \
                "Manual handoff only (the token can't post: add the chat:write user scope)"
            WrapLabel(box, style="TLabel", text=(
                f"Verified: {dest.dot_name} ({dest.dot_id}) in {dest.team_name} ({dest.team_id}). Your DM: "
                f"{dest.channel_id}. Sending as {dest.user_name} ({dest.user_id}). {mode}.")).pack(
                fill="x", pady=(t.s(6), 0))
        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(8), 0))
        ttk.Label(row, text="User OAuth Token").pack(side="left")
        token = ttk.Entry(row, show="•", width=40, font=t.fonts["label"])
        token.pack(side="left", padx=(t.s(8), 0))
        if dest is not None and ctl.dot_has_token():
            ttk.Label(row, text="(saved; paste a new one to replace it)", style="Muted.TLabel").pack(
                side="left", padx=(t.s(6), 0))
        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(6), 0))
        ttk.Label(row, text="Dot's name or member ID").pack(side="left")
        who = ttk.Entry(row, width=28, font=t.fonts["label"])
        who.insert(0, dest.dot_id if dest else slack_dot.DOT_NAME)
        who.pack(side="left", padx=(t.s(8), 0))
        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(8), 0))

        def check():
            try:
                ctl.setup_dot(token.get(), who.get())
            except ValueError as e:
                self.dot_message = str(e)
                self.refresh()
                return
            token.delete(0, "end")
            self.dot_message = ""
            self.app.announce("Checking with Slack…")
            self.app.pump()

        ttk.Button(row, text="Check and save", style="Accent.TButton", command=check).pack(side="left")
        if dest is not None:
            ttk.Button(row, text="Open DM in Slack", style="Link.TButton",
                       command=lambda: self._open_dot()).pack(side="left", padx=(t.s(8), 0))
            ttk.Button(row, text="Remove", style="Link.TButton",
                       command=lambda: (ctl.forget_dot(), self.refresh())).pack(side="left", padx=(t.s(8), 0))
        if self.dot_message:
            WrapLabel(box, text=self.dot_message, style="TLabel").pack(fill="x", pady=(t.s(6), 0))

    def _phone_section(self):
        from app.phone_server import lan_addresses
        t, app = self.theme, self.app
        box = self._section("Phone access")
        WrapLabel(box, style="Muted.TLabel", text=(
            "Optional. Start the phone server to use your saved sessions from the Reflection phone app: open a "
            "session by name, keep talking and End session there. Everything stays on this computer; the phone "
            "only shows what it fetched and forgets it when the app closes. The phone must log in with the "
            "username and password below. Session-only chats aren't shown. Replies come from the "
            "main agent, and you review each request on the phone; without one, talk on this computer.")).pack(fill="x")
        WrapLabel(box, style="Muted.TLabel", text=(
            "The connection isn't encrypted: use it on your own Wi-Fi, or from elsewhere through an encrypted "
            "private network such as Tailscale. Don't forward the port on your router. Windows may ask whether "
            "to allow Reflection on private networks the first time; allow it.")).pack(fill="x", pady=(t.s(4), 0))
        account = app.phone_account()
        name = account.username()
        rows = []
        for label, show, value in (("Username", "", name or ""), ("Password", "•", ""), ("Repeat password", "•", "")):
            row = t.frame(box)
            row.pack(fill="x", pady=(t.s(6), 0))
            ttk.Label(row, text=label, width=16).pack(side="left")
            entry = ttk.Entry(row, show=show, width=32, font=t.fonts["label"])
            entry.insert(0, value)
            entry.pack(side="left", padx=(t.s(8), 0))
            rows.append(entry)
        user_e, pw_e, pw2_e = rows

        def save():
            if pw_e.get() != pw2_e.get():
                self.phone_message = "The two passwords don't match."
            else:
                try:
                    account.set(user_e.get(), pw_e.get())
                except (ValueError, OSError) as e:
                    self.phone_message = str(e)
                else:
                    self.phone_message = ""
                    if app.phone is not None:
                        app.phone.tokens.revoke_all()        # phones log in again with the new password
                    app.announce("Phone account saved")
            self.refresh()

        def remove():
            if messagebox.askyesno("Phone access", "Remove the phone account? The phone server stops and phones "
                                                   "can't log in until you create a new one.", parent=self.frame):
                app.stop_phone_server()
                account.clear()
                self.phone_message = ""
                self.refresh()

        def toggle():
            if app.phone is not None:
                app.stop_phone_server()
                app.announce("Phone server stopped")
            else:
                try:
                    app.start_phone_server()
                except ValueError as e:
                    self.phone_message = str(e)
                except OSError as e:
                    self.phone_message = f"The phone server couldn't start: {e.strerror or e}"
                else:
                    self.phone_message = ""
                    app.announce("Phone server running")
            self.refresh()

        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(8), 0))
        ttk.Button(row, text="Change account" if name else "Create account", command=save).pack(side="left")
        if name:
            ttk.Button(row, text="Remove account", style="Link.TButton", command=remove).pack(side="left",
                                                                                             padx=(t.s(8), 0))
        row = t.frame(box)
        row.pack(fill="x", pady=(t.s(12), 0))
        running = app.phone is not None
        btn = ttk.Button(row, text="Stop phone server" if running else "Start phone server",
                         style="Accent.TButton", command=toggle)
        btn.pack(side="left")
        if not name:
            btn.state(["disabled"])
        if running:
            urls = [f"http://{a}:{app.phone.port}" for a in lan_addresses()] or \
                   [f"http://<this computer's address>:{app.phone.port}"]
            text = ("Running. In the phone app, enter this address: " + "  or  ".join(urls) +
                    ". Stopping the server logs every phone out.")
        else:
            text = "Stopped." if name else "Create the account first."
        WrapLabel(row, text=text, style="TLabel" if running else "Muted.TLabel").pack(
            side="left", fill="x", expand=True, padx=(t.s(10), 0))
        if self.phone_message:
            WrapLabel(box, text=self.phone_message, style="TLabel").pack(fill="x", pady=(t.s(6), 0))

    def _open_dot(self):
        try:
            self.ctl.open_dot_conversation()
        except (ValueError, OSError) as e:
            self.app.announce(f"Slack couldn't be opened: {e}")

    def _export(self, fmt):
        ext = ".json" if fmt == "json" else ".md"
        if not messagebox.askokcancel("Export", "The export contains your private reflections, goals and "
                                                "approved memory in readable form. Keep it somewhere private.",
                                      parent=self.frame):
            return
        path = filedialog.asksaveasfilename(parent=self.frame, defaultextension=ext,
                                            initialfile=f"reflection-export{ext}",
                                            filetypes=[("Export", f"*{ext}")])
        if path:
            self.ctl.export(path, fmt)
            self.app.announce(f"Exported to {path}")

    def _backup(self):
        path = filedialog.asksaveasfilename(parent=self.frame, defaultextension=".db",
                                            initialfile=f"reflection-backup-{clock.today().isoformat()}.db",
                                            filetypes=[("Backup", "*.db")])
        if path:
            self.ctl.backup(path)
            self.app.announce(f"Backup saved to {path}")

    def _restore(self):
        path = filedialog.askopenfilename(parent=self.frame, filetypes=[("Backup", "*.db")])
        if not path:
            return
        staged, problems = self.ctl.stage_restore(path)
        if problems:
            messagebox.showerror("Restore", "This backup can't be restored:\n\n" + "\n".join(problems),
                                 parent=self.frame)
            return
        if messagebox.askyesno("Restore", "The backup passed its checks. Replace all saved chats, goals and "
                                          "memory on this device with it? Current saved data will be lost.",
                               parent=self.frame):
            self.ctl.apply_restore(staged)
            self.app.after_restore()
        else:
            import os
            os.remove(staged)

    def _delete_memory(self, mid):
        if messagebox.askyesno("Delete memory", "Delete this approved memory? It will no longer be offered as "
                                                "context.", parent=self.frame):
            self.ctl.delete_memory(mid)
            self.app.refresh_progress()
            self.refresh()
