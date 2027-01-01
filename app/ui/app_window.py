"""Main window: three columns, responsive drawers, centre pages and the event pump."""
import tkinter as tk
from functools import partial
from tkinter import messagebox, ttk

from app import APP_NAME
from app.paths import asset
from app.phone_api import PhoneApi
from app.phone_auth import PhoneAccount
from app.phone_server import DEFAULT_PORT, Bridge, PhoneServer
from app.ui.conversation import ConversationPage
from app.ui.experiments_view import ExperimentsPage
from app.ui.for_you import ForYouPage
from app.ui.layout import drawer_width, panel_modes, resize_destination
from app.ui.mental_page import MentalStatePage
from app.ui.pages import SettingsPage
from app.ui.planning_pages import AchievementsPage, ContextsPage, GoalsPage, ProgressPage
from app.ui.patterns_view import PatternsPage
from app.ui import quick_tasks
from app.ui import elder_voice
from app.ui.panels import PROGRESS_WIDTH, SESSIONS_WIDTH, ProgressPanel, SessionsPanel
from app.ui.review import ReviewPage
from app.ui.second_take_view import SecondTakePage
from app.ui.theme import Theme
from app.ui.widgets import ScrollPage, WrapLabel, flow_buttons
from app.ui.window_modes import NativeResize, place_client, system_animation_enabled, work_area

PUMP_MS = 50
PHONE_POLL_MS = 100
VISITS = ("patterns", "experiments", "for_you")
STANDARD_SIZE = (1200, 760)
COMPACT_SIZE = (408, 720)
PAGE_LABELS = {"goals": "Goals", "progress": "Progress", "settings": "Settings", "summary": "Session summary",
               "contexts": "Contexts", "patterns": "Patterns", "experiments": "Experiments", "achievements": "Achievements", "mental": "Mental State",
               "second_take": "Practice", "for_you": "For You"}


class WorkspacePages(dict):
    def __init__(self, parent, app, factories):
        super().__init__()
        self.parent, self.app, self.factories = parent, app, factories

    def __missing__(self, name):
        page = self[name] = self.factories[name](self.parent, self.app)
        return page


class AppWindow:
    phone_host = "0.0.0.0"        # the phone server listens on every network address of this computer
    def __init__(self, root, controller):
        self.root = root
        self.ctl = controller
        controller.listener = self.on_event
        root.title(APP_NAME)
        try:
            root.iconbitmap(default=asset("app.ico"))
        except tk.TclError:
            pass
        self.theme = Theme(root, controller.pref("theme"), int(controller.pref("text_scale")))
        t = self.theme
        root.configure(bg=t.c["background"])
        t.paint(root, bg="background")
        self.mode = "standard"
        self.automatic_compact = controller.pref("automatic_compact") != "0"
        self.last_standard = tuple(t.s(value) for value in STANDARD_SIZE)
        self.fullscreen_geometry = None
        self.fullscreen_state = None
        self.suspended_page = None
        self.compact_origin = None
        self.sheet = None
        self.sheet_opener = None
        self._client_size = None
        self._resize_cue = None
        self._cue_state = None
        self._resize_view = None
        self._resume_review = False
        self._page_history = []
        self._opened_pages = set()
        self._portraits = {}
        self.companion = None
        self._companion_motion = False
        self.voice_token = None
        self.voice_owner = None
        self.voice_generation = 0
        self._voice_jobs = set()
        self._capture_after_voice = None
        area = work_area(root)
        self._set_minimum(area)
        width, _ = place_client(root, *self.last_standard, area, scale=t.px)
        self.prefs_hidden = {"sessions": controller.pref("sessions_hidden") == "1",
                             "progress": controller.pref("progress_hidden") == "1"}
        self.modes = (None, None)
        self.open_drawer = None
        self.drawer_opener = None
        self._pump_job = None
        self._layout_job = None
        self.page_name = "conversation"
        self.phone = None              # the phone access server while it runs
        self._phone_job = None

        root.grid_propagate(False)   # the window size is the user's; never let docking changes resize it
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)
        self.sessions = SessionsPanel(root, self)
        self.progress_panel = ProgressPanel(root, self)
        self.left_border = t.frame(root, "border", width=1)
        self.right_border = t.frame(root, "border", width=1)
        self.center = t.frame(root)
        self.center.grid(row=0, column=1, sticky="nsew")
        self.conversation = ConversationPage(self.center, self)
        self.pages = WorkspacePages(self.center, self, {
            "goals": GoalsPage, "progress": ProgressPage, "settings": SettingsPage, "summary": ReviewPage,
            "contexts": ContextsPage, "patterns": PatternsPage, "experiments": ExperimentsPage, "achievements": AchievementsPage,
            "mental": MentalStatePage, "second_take": SecondTakePage, "for_you": ForYouPage,
        })
        self.pages["conversation"] = self.conversation
        self._practice_bookmark = None
        self.resize = NativeResize(root, self._preview_resize, self._finish_native_resize)
        root.after_idle(self.resize.install)
        root.bind("<Configure>", self._root_resized)
        self._bind_keys()
        root.protocol("WM_DELETE_WINDOW", self.close)

        self.show_page("conversation")
        self.sessions.refresh()
        self.progress_panel.refresh()
        self.conversation.own_blank_session()
        self.conversation.refresh()
        self.apply_layout(width)
        if self.mode == "standard" and width >= t.s(600):
            self.conversation.show_startup_followup()
        if self.ctl.profile("main").provider or self.ctl.profile("sub").provider:
            self.ctl.check_providers()    # only when an agent was chosen; starts each client once
        self.pump()
        root.after(50, self.conversation.feeling_btn.focus_set)

    # ================================================================ layout
    def _root_resized(self, event):
        # Grid relayout is unreliable if slaves are removed inside the master's own <Configure>
        # handler, so the docking change runs once at idle time.
        if event.widget is not self.root or (event.width, event.height) == self._client_size:
            return
        self._client_size = event.width, event.height
        if self._layout_job is None:
            self._layout_job = self.root.after_idle(self._layout_idle)

    def _layout_idle(self):
        self._layout_job = None
        width = self.root.winfo_width()
        if self.resize.start is None:
            self.apply_layout(width)
            self.conversation.set_short_workspace(self.root.winfo_height())

    def apply_layout(self, width):
        logical = int(width / self.theme.px)
        modes = ("sheet", "hidden") if self.mode == "compact" else panel_modes(
            logical, self.prefs_hidden["sessions"], self.prefs_hidden["progress"])
        if modes == self.modes:
            return
        self.close_drawer()
        self.modes = modes
        s_mode, p_mode = modes
        if s_mode == "docked":
            self.sessions.frame.grid(row=0, column=0, sticky="ns")
            self.left_border.grid(row=0, column=0, sticky="nse")
        else:
            self.sessions.frame.grid_remove()
            self.left_border.grid_remove()
        if p_mode == "docked":
            self.progress_panel.frame.grid(row=0, column=2, sticky="ns")
            self.right_border.grid(row=0, column=2, sticky="nsw")
        else:
            self.progress_panel.frame.grid_remove()
            self.right_border.grid_remove()
        self.sessions.hide_btn.configure(text="Hide" if s_mode == "docked" else "Back", compound="left")
        self.progress_panel.hide_btn.configure(text="Hide" if p_mode == "docked" else "Close")
        self.conversation.update_header_buttons(s_mode, p_mode)

    def toggle_panel(self, name, opener=None):
        if self.mode == "compact":
            if name == "sessions":
                self.show_drawer(name, opener)
            return
        mode = self.modes[0 if name == "sessions" else 1]
        if mode == "hidden":
            self.prefs_hidden[name] = False
            self.ctl.set_pref(f"{name}_hidden", "0")
            self.modes = (None, None)
            self.apply_layout(self.root.winfo_width())
        elif mode == "drawer":
            if self.open_drawer == name:
                self.close_drawer()
            else:
                self.show_drawer(name, opener)

    def hide_panel(self, name):
        if self.open_drawer == name:
            self.close_drawer()
            return
        self.prefs_hidden[name] = True
        self.ctl.set_pref(f"{name}_hidden", "1")
        self.modes = (None, None)
        self.apply_layout(self.root.winfo_width())

    def show_drawer(self, name, opener=None):
        self.close_drawer()
        panel = self.sessions if name == "sessions" else self.progress_panel
        pref = self.theme.s(SESSIONS_WIDTH if name == "sessions" else PROGRESS_WIDTH)
        width = drawer_width(pref, self.root.winfo_width(), self.theme.s(32))
        if self.mode == "compact":
            self.close_sheet()
            self.sessions.set_compact(True)
            panel.frame.place(in_=self.root, x=0, y=0, relwidth=1, relheight=1, width=0)
        elif name == "sessions":
            panel.frame.place(in_=self.root, x=0, y=0, relheight=1, width=width)
        else:
            panel.frame.place(in_=self.root, relx=1.0, y=0, relheight=1, width=width, anchor="ne")
        panel.frame.lift()
        self.open_drawer = name
        self.drawer_opener = opener
        target = panel.tree if name == "sessions" else panel.hide_btn
        target.focus_set()

    def close_drawer(self):
        if not self.open_drawer:
            return
        panel = self.sessions if self.open_drawer == "sessions" else self.progress_panel
        panel.frame.place_forget()
        if self.open_drawer == "sessions":
            self.sessions.set_compact(False)
        self.open_drawer = None
        if self.drawer_opener is not None:
            try:
                self.drawer_opener.focus_set()
            except tk.TclError:
                pass
        self.drawer_opener = None

    # ================================================================ pages
    def get_page(self, name):
        return self.pages[name]

    def show_page(self, name, *, refresh=True, remember=True, **kw):
        if self.mode == "compact" and name != "conversation":
            self.offer_standard(name, **kw)
            return
        self.close_drawer()
        self.close_sheet()
        if name == "second_take" and name != self.page_name:
            try:
                if not remember and self._practice_bookmark and self.ctl.practice:
                    self.ctl._practice()
                else:
                    self._enter_practice(**kw)
            except ValueError as exc:
                self.announce(str(exc))
                return
            kw = {}
        elif self.page_name == "second_take" and name != "second_take":
            if self.suspended_page == "second_take" or self._practice_bookmark is None:
                self.ctl.suspend_practice()
            else:
                self.ctl.leave_practice()
                self._practice_bookmark = None
                self.pages["second_take"].discard_widgets()
        if name != self.page_name:
            self._capture_after_voice = None
            self.stop_speaking()
            if self.page_name == "patterns" and name != "second_take":
                self.pages["patterns"].clear_practice_note()
        if self.page_name == "conversation" and name != "conversation":
            self.conversation.hide_startup_followup()
            self.conversation.flush_draft()
            self.hide_companion()
        if self.page_name != name:
            if remember:
                self._page_history.append(self.page_name)
                if name in VISITS and (name == "for_you" or self.page_name == "conversation" or self.ctl.visit is not None):
                    self.ctl.begin_visit(name)
            self.pages[self.page_name].frame.place_forget()
        page = self.get_page(name)
        page.frame.place(in_=self.center, x=0, y=0, relwidth=1, relheight=1, width=0, height=0)
        self.page_name = name
        if name != "conversation" and (refresh or name not in self._opened_pages):
            page.refresh(**kw)
            if name not in self._opened_pages and hasattr(page, "scroll") and not kw:
                page.scroll.to_top()
            self._opened_pages.add(name)
        if name == "conversation":
            while self.ctl.visit is not None and self.suspended_page != "second_take":
                self.ctl.end_visit()
            self.conversation.focus_composer()
        elif hasattr(page, "heading"):
            page.heading.focus_set()

    def _enter_practice(self, scene=None, from_chat=False, from_pattern=False, invitation=None,
                        consume_acceptance=False, source=None):
        if invitation:
            scene = self.ctl.decide_practice_offer(invitation, "accept")
            from_chat = True
        parent = "patterns" if from_pattern else None
        if self.ctl.practice is None:
            p = self.ctl.open_practice(scene, from_chat=from_chat, parent=parent)
            if parent:
                p.parent_key = self.ctl.investigation
            if source:
                try:
                    self.ctl.set_practice_sources([source])
                except ValueError:
                    self.ctl.leave_practice()
                    raise
        else:
            if scene or invitation:
                raise ValueError("Resume or leave the current practice first.")
            if self.ctl.practice.origin and not self.ctl._same_practice_origin(self.ctl.practice.origin):
                if self.choose("Practice is paused", "Open the original chat to resume, or discard the paused scene.",
                               ["Keep paused", "Discard and start new"]) != "Discard and start new":
                    raise ValueError("Practice remains paused in its original chat.")
                self.ctl.leave_practice()
                self.pages["second_take"].discard_widgets()
                self.ctl.open_practice()
            self.ctl._practice()
        conv = self.conversation
        if consume_acceptance:
            conv.consume_practice_command()
        self.ctl.cancel_dictation()
        view = conv.capture_reflow() if self.page_name == "conversation" else None
        if view and view[0] != "end":
            conv.text.mark_set("practice-return", view[0])
            conv.text.mark_gravity("practice-return", "right")
            view = ("practice-return", view[1])
        self._practice_bookmark = (self.page_name, self.ctl.current, self.root.focus_get(), view)

    def finish_practice_page(self, text=""):
        page, origin, focus, view = self._practice_bookmark or ("conversation", self.ctl.current, None, None)
        self.ctl.return_practice(text)
        self.pages["second_take"].discard_widgets()
        self._practice_bookmark = None
        self._go_back()
        if page == "patterns" and text and self.page_name == "patterns":
            self.pages["patterns"].show_practice_note(text)
        if self.ctl.current is origin:
            if page == "conversation":
                self.conversation.show_results()
                self.conversation.restore_reflow(view)
            if focus is not None and focus.winfo_exists() and focus.winfo_ismapped():
                focus.focus_set()
        self.conversation.text.mark_unset("practice-return")

    def finish_visit(self, title, text, checks):
        """Goes back with one approved text for the next message of the conversation the visit started in."""
        self.ctl.end_visit(title, text, checks)
        self._go_back()

    def back_to_conversation(self):
        if self.page_name == "second_take" and self.ctl.practice:
            self.finish_practice_page()
            return
        if self.ctl.visit is not None and self.ctl.visit.page == self.page_name:
            self.ctl.end_visit()                   # without a result
        self._go_back()

    def _go_back(self):
        origin = self._page_history.pop() if self._page_history else "conversation"
        if origin == "conversation":
            self.conversation.clear_source()
        self.show_page(origin, refresh=False, remember=False)

    def _set_minimum(self, area):
        l, t, r, b = area
        self.root.minsize(min(self.theme.s(360), max(1, r - l - self.theme.s(16))),
                          min(self.theme.s(520), max(1, b - t - self.theme.s(44))))

    def _preview_resize(self, width, fixed_right):
        if width is None:
            view, self._resize_view = self._resize_view, None
            if view:
                current = self.ctl.current
                self.root.after_idle(lambda: self.conversation.restore_reflow(view)
                                     if self.ctl.current is current else None)
        elif self._resize_view is None and self.page_name == "conversation":
            self._resize_view = self.conversation.capture_reflow()
            start = self.resize.start_client
            if start and self.mode == "standard" and start[0] >= self.theme.s(760):
                self.last_standard = start
        target = None if width is None else resize_destination(
            self.mode, width / self.theme.px, self.automatic_compact)
        if target in (None, self.mode):
            if self._cue_state:
                self._resize_cue.place_forget()
            self._cue_state = None
            return
        if self._cue_state == (target, fixed_right):
            return
        self._cue_state = target, fixed_right
        if self._resize_cue is None:
            self._resize_cue = ttk.Label(self.root, style="Panel.Heading.TLabel", padding=self.theme.s(8))
        self._resize_cue.configure(text=f"{target.title()} on release")
        self._resize_cue.place(relx=1 if fixed_right else 0, y=self.theme.s(8),
                               anchor="ne" if fixed_right else "nw")
        self._resize_cue.lift()

    def _finish_native_resize(self, rect, chrome, fixed_right):
        if rect is None:
            self._layout_idle()
            return
        if self.mode == "fullscreen" or self.root.state() != "normal":
            return
        width = rect[2] - rect[0] - chrome
        mode = resize_destination(self.mode, width / self.theme.px, self.automatic_compact)
        if mode != self.mode:
            self.set_mode(mode, rect=rect, fixed_right=fixed_right, width=width)
        elif mode == "compact":
            self._settle_window(mode, rect, fixed_right, width, same_mode=True)
        else:
            if width >= self.theme.s(760):
                self.last_standard = width, self.root.winfo_height()
            self.apply_layout(width)

    def set_automatic_compact(self, enabled):
        self.automatic_compact = enabled
        self.ctl.set_pref("automatic_compact", "1" if enabled else "0")

    def _settle_window(self, mode, rect, fixed_right, width, same_mode=False):
        t = self.theme
        area = work_area(self.root, rect)
        self._set_minimum(area)
        if mode == "compact":
            if same_mode:
                size = max(t.s(360), min(width, t.s(480))), self.root.winfo_height()
            else:
                size = tuple(t.s(value) for value in COMPACT_SIZE)
        else:
            w, h = self.last_standard
            size = max(w, width or 0), h
        return place_client(self.root, *size, area, anchor=rect, fixed_right=fixed_right, scale=t.px)

    def set_mode(self, mode, *, rect=None, fixed_right=False, width=None, resume=True):
        if mode == self.mode:
            return
        if self.mode == "fullscreen":
            self.toggle_fullscreen()
            if mode == "standard":
                return
        old = self.mode
        reflow = self.conversation.capture_reflow()
        if old == "standard" and rect is None and self.root.state() == "normal" and (
                self.root.winfo_width() >= self.theme.s(760)):
            self.last_standard = self.root.winfo_width(), self.root.winfo_height()
        self.mode = mode
        if self.root.state() == "zoomed":
            self.root.state("normal")
        if mode == "compact" and self.page_name != "conversation":
            self.suspended_page = self.page_name
            self.show_page("conversation", remember=False)
        if mode == "compact":
            self.hide_companion()
        self.close_drawer()
        new_width, _ = self._settle_window(mode, rect, fixed_right, width)
        self.modes = (None, None)
        self.apply_layout(new_width)
        if reflow is not None:
            self.root.after_idle(self.conversation.restore_reflow, reflow)
        if mode == "standard" and resume and self.suspended_page:
            visit, self.suspended_page = self.suspended_page, None
            self.show_page(visit, refresh=self._resume_review, remember=False)
            self._resume_review = False

    def toggle_fullscreen(self):
        if self.mode == "compact":
            self.set_mode("standard")
        if self.mode == "fullscreen":
            self.root.attributes("-fullscreen", False)
            self.root.geometry(self.fullscreen_geometry)
            self.root.state(self.fullscreen_state)
            self.mode = "standard"
        else:
            self.fullscreen_geometry = self.root.geometry()
            self.fullscreen_state = self.root.state()
            self.mode = "fullscreen"
            self.root.attributes("-fullscreen", True)
        self.conversation.update_header_buttons(*self.modes)
        restore = getattr(self.pages[self.page_name], "restore_window", None)
        if restore is not None:
            if self.mode == "fullscreen":
                restore.pack(side="right")
            else:
                restore.pack_forget()

    def populate_window_menu(self, menu):
        menu.add_command(label="Compact", command=partial(self.set_mode, "compact"),
                         state="disabled" if self.mode == "compact" else "normal")
        menu.add_command(label="Standard", command=partial(self.set_mode, "standard"),
                         state="disabled" if self.mode == "standard" else "normal")
        menu.add_command(label="Exit full-screen" if self.mode == "fullscreen" else "Full-screen",
                         accelerator="F11", command=self.toggle_fullscreen)
        for panel in ("sessions", "progress"):
            hidden = self.prefs_hidden[panel]
            menu.add_command(label=f"{'Show' if hidden else 'Hide'} {panel.title()}",
                             command=partial(self.set_panel_visibility, panel, hidden))

    def set_panel_visibility(self, panel, visible):
        self.prefs_hidden[panel] = not visible
        self.ctl.set_pref(f"{panel}_hidden", "0" if visible else "1")
        self.modes = (None, None)
        self.apply_layout(self.root.winfo_width())

    def show_sheet(self, title, opener=None):
        self.close_drawer()
        self.close_sheet()
        t = self.theme
        self.sheet = t.frame(self.center, "panel", highlightthickness=1)
        t.paint(self.sheet, highlightbackground="border")
        capture = self.page_name == "conversation" and (
            self.ctl.dictation_state() is not None or self.voice_token is not None or
            self.ctl.pending is not None or self.ctl.preparing is not None)
        host = self.conversation.middle if capture else self.center
        self.sheet.place(in_=host, relwidth=1, relheight=1)
        self.sheet_opener = opener or self.root.focus_get()
        self.sheet.lift()
        back = ttk.Button(self.sheet, text="← Back", style="Panel.Link.TButton", command=self.close_sheet)
        back.pack(anchor="w", padx=t.s(16), pady=(t.s(8), 0))
        ttk.Label(self.sheet, text=title, style="Panel.Title.TLabel").pack(anchor="w", padx=t.s(16),
                                                                           pady=(0, t.s(12)))
        back.focus_set()
        return self.sheet

    def close_sheet(self):
        if self.sheet is not None:
            self.sheet.destroy()
            self.sheet = None
            if self.sheet_opener and self.sheet_opener.winfo_exists() and self.sheet_opener.winfo_ismapped():
                self.sheet_opener.focus_set()
            self.sheet_opener = None

    def offer_standard(self, name, **kw):
        label = PAGE_LABELS.get(name, name.title())
        sheet = self.show_sheet(label)
        WrapLabel(sheet, text=f"Open {label} in the Standard workspace.", style="Panel.TLabel").pack(
            fill="x", padx=self.theme.s(16))
        ttk.Button(sheet, text="Stay here", command=self.close_sheet).pack(
            side="bottom", anchor="e", padx=self.theme.s(16), pady=self.theme.s(8))
        ttk.Button(sheet, text=f"Open {label} in Standard", style="Accent.TButton",
                   command=partial(self.open_in_standard, name, **kw)).pack(
            side="bottom", anchor="e", padx=self.theme.s(16))

    def open_in_standard(self, name, **kw):
        self.close_sheet()
        self.compact_origin = self.ctl.current
        self.suspended_page = None
        self._resume_review = False
        self.set_mode("standard", resume=False)
        self.show_page(name, **kw)

    def back_to_compact(self):
        if self.compact_origin is self.ctl.current:
            self.set_mode("compact")
        self.compact_origin = None

    def resume_label(self):
        return "review" if self.suspended_page == "summary" else PAGE_LABELS[self.suspended_page]

    def resume_standard(self):
        self.compact_origin = self.ctl.current
        self.set_mode("standard")

    def populate_quick_preferences(self, menu):
        mute = self.ctl.pref("elder_muted") == "1"
        menu.add_command(label="Unmute Elder" if mute else "Mute Elder", command=self.toggle_mute)
        for submenu in menu.winfo_children():
            submenu.destroy()
        motion, size = self.theme.menu(menu), self.theme.menu(menu)
        for mode in ("System", "Reduced", "Full"):
            mark = "✓ " if (self.ctl.pref("motion") or "System") == mode else ""
            motion.add_command(label=mark + mode, command=partial(self.set_motion, mode))
        for pct in (90, 100, 115, 130, 150, 175, 200):
            mark = "✓ " if self.theme.text_scale == pct else ""
            size.add_command(label=f"{mark}{pct}%", command=partial(self.set_text_scale, pct))
        menu.add_cascade(label="Motion", menu=motion)
        menu.add_cascade(label="Text size", menu=size)
        menu.add_command(label="Settings…", command=lambda: self.offer_standard("settings"))
        menu.add_command(label="Companion view in Standard", command=self.show_companion)

    def quick_check_in(self):
        quick_tasks.check_in(self)

    def quick_progress(self):
        quick_tasks.record_progress(self)

    def set_motion(self, value):
        self.ctl.set_pref("motion", value)
        self._companion_motion = self.allow_motion()
        if not self._companion_motion:
            self.conversation.stop_activity()
            if self.companion is not None:
                self._elder_level(0)
        elif self.ctl.pending or self.ctl.preparing:
            self.conversation.refresh_status()

    def allow_motion(self):
        motion = self.ctl.pref("motion") or "System"
        return motion == "Full" or (motion == "System" and system_animation_enabled())

    def elder_portrait(self, size):
        if size not in self._portraits:
            source = 80 if size == 40 else 400
            image = tk.PhotoImage(master=self.root, file=asset(f"elder-{source}.png"))
            self._portraits[size] = image.subsample(source // size)
        return self._portraits[size]

    def show_companion(self):
        self.stop_speaking()
        if self.mode == "compact":
            self.resume_standard()
        if self.page_name != "conversation":
            self.show_page("conversation")
        if self.companion is not None:
            self.hide_companion()
            return
        t, conv = self.theme, self.conversation
        self.companion = t.frame(conv.frame, "panel")
        self.companion.pack(fill="x", before=conv.middle, pady=(0, t.s(4)))
        self._companion_motion = self.allow_motion()
        portrait = tk.Canvas(self.companion, width=200, height=200, borderwidth=0, highlightthickness=0)
        portrait.create_image(0, 0, anchor="nw", image=self.elder_portrait(200))
        self._elder_indicator = portrait.create_line(100, 131, 100, 131, fill="#84DFDB", width=2, state="hidden")
        self._elder_canvas = portrait
        portrait.pack(side="left", padx=t.s(16), pady=t.s(8))
        details = t.frame(self.companion, "panel")
        details.pack(side="left", fill="both", expand=True, pady=t.s(12))
        ttk.Label(details, text="Companion view", style="Panel.Title.TLabel").pack(anchor="w")
        self.companion_status = WrapLabel(details, style="Panel.Muted.TLabel")
        self.companion_status.pack(fill="x")
        self.companion_mute = ttk.Button(details, style="Panel.Link.TButton", command=self.toggle_mute)
        self.companion_mute.pack(anchor="w")
        ttk.Button(details, text="Back to chat", style="Panel.Link.TButton", command=self.hide_companion).pack(anchor="w")
        self.refresh_companion()

    def refresh_companion(self):
        if self.companion is not None:
            muted = self.ctl.pref("elder_muted") == "1"
            capture = self.ctl.dictation_state()
            self.companion_status.configure(text={"recording": "Recording", "transcribing": "Transcribing locally"}.get(
                capture, self.conversation.status_lbl.cget("text") or "Ready"))
            self.companion_mute.configure(text="Unmute" if muted else "Mute")
            if self.voice_token is None:
                self._elder_level(0)

    def _elder_level(self, level):
        if self.companion is None:
            return
        if not self._companion_motion or level <= 0:
            self._elder_canvas.itemconfigure(self._elder_indicator, state="hidden")
            return
        edge = 26 * level
        self._elder_canvas.coords(self._elder_indicator, 100 - edge, 131, 100 + edge, 131)
        self._elder_canvas.itemconfigure(self._elder_indicator, state="normal")

    def toggle_mute(self):
        muted = self.ctl.pref("elder_muted") == "1"
        self.ctl.set_pref("elder_muted", "0" if muted else "1")
        if not muted:
            self.stop_speaking()
        self.refresh_companion()

    def hide_companion(self):
        if self.companion is not None:
            self.stop_speaking()
            self.companion.destroy()
            self.companion = None

    def read_aloud(self, text=None):
        sample = text is None
        if not sample and self.ctl.pref("elder_speech") != "1":
            return
        if self.ctl.pref("elder_muted") == "1":
            self._speech_status("Elder is muted")
            return
        if self.ctl.dictation_state() is not None:
            self._speech_status("Finish dictation before playing speech")
            return
        self.stop_speaking()
        generation = self.voice_generation
        self.voice_owner = self.ctl.current
        try:
            volume = int(self.ctl.pref("elder_volume") or "80") / 100
        except ValueError:
            volume = 0.8
        volume = min(1, max(0, volume))
        track_level = self.companion is not None and self._companion_motion

        def current():
            return generation == self.voice_generation and self.voice_owner is self.ctl.current

        def show(text):
            if current():
                self._speech_status(f"Elder · {text}", active=True)

        def run(token):
            def level_changed(value):
                self.ctl.jobs.post(show_level, value)

            elder_voice.play(text if text is not None else elder_voice.SAMPLE_TEXT, token,
                             lambda phrase: self.ctl.jobs.post(show, phrase), volume,
                             level_changed if track_level else None)

        def show_level(value):
            if current():
                self._elder_level(value)

        def done():
            self._voice_jobs.discard(generation)
            if current():
                self.stop_speaking()
            owner = self._capture_after_voice
            if not self._voice_jobs and owner is not None:
                self._capture_after_voice = None
                if owner is self.ctl.current and self.page_name == "conversation" and not self.conversation.help_open():
                    self.conversation.start_dictation()

        def failed(_error):
            active = current()
            done()
            if active:
                self._speech_status("Local voice unavailable. Check Microsoft David Desktop and your output device.")

        self.voice_token = self.ctl.jobs.submit(run, done, failed, on_cancel=done, lane="voice")
        self._voice_jobs.add(generation)
        self._speech_status("Preparing voice…", active=True)
        self.pump()

    def _speech_status(self, text, active=False):
        self.conversation.show_speech(text, active)
        page = self.pages.get("settings")
        if page is not None and page.category.get() == "Elder & voice":
            page.show_speech_status(text, active)
        if self.companion is not None and text:
            self.companion_status.configure(text=text)

    def stop_speaking(self):
        if self.voice_token is None:
            return
        self.voice_token.cancel()
        self.voice_token = self.voice_owner = None
        self.voice_generation += 1
        self._speech_status("")
        self.refresh_companion()

    def defer_capture_until_silent(self):
        if not self._voice_jobs:
            return False
        self._capture_after_voice = self.ctl.current
        self.stop_speaking()
        self.announce("Stopping Elder before recording…")
        return True

    # ================================================================ intents from panels
    def new_session(self):
        self.conversation.hide_startup_followup()
        self.conversation.flush_draft()
        self.conversation.remember_session_view()
        self._clear_visit()
        self.ctl.new_session()
        self.conversation.own_blank_session()
        self.conversation.refresh()
        self.sessions.refresh()
        self.show_page("conversation")
        self.conversation.feeling_btn.focus_set()

    def open_session(self, sid):
        self.conversation.hide_startup_followup()
        if sid == self.ctl.current.id and self.page_name == "conversation":
            self.close_drawer()
            return
        self.conversation.flush_draft()
        self.conversation.remember_session_view()
        self._clear_visit()
        self.ctl.open_session(sid)
        self.conversation.follow_next()
        self.conversation._source_turn = None
        self.conversation.refresh()
        self.sessions.refresh(reveal=True)
        s = self.ctl.session()
        if s and s["state"] == "ended" and self.mode == "compact":
            self.suspended_page = "summary"
            self._resume_review = True
            self.conversation.update_header_buttons(*self.modes)
        self.show_page("summary" if s and s["state"] == "ended" and self.mode != "compact" else "conversation",
                       remember=False)
        self.conversation.restore_session_view()

    def _clear_visit(self):
        self._capture_after_voice = None
        self.stop_speaking()
        self.suspended_page = self.compact_origin = None
        self._resume_review = False
        self._page_history.clear()
        self._practice_bookmark = None
        self.conversation.text.mark_unset("practice-return")
        while self.ctl.visit is not None:
            self.ctl.end_visit()
        self.conversation.update_header_buttons(*self.modes)

    def open_end_review(self):
        if self.mode == "compact":
            self.suspended_page = "summary"
            self._resume_review = True
            self.conversation.update_header_buttons(*self.modes)
            self.offer_standard("summary")
        else:
            self.show_page("summary")

    def view_source(self, turn_id):
        self.conversation.show_source(turn_id)
        self.show_page("conversation")
        self.announce("Showing the source. Use Back to conversation… or Session summary to return.")

    def delete_session_dialog(self, sid):
        info = self.ctl.deletion_preview(sid)
        if info is None:
            return
        lines = [f"Delete “{info['title']}”?", "", f"• {info['turns']} turns"]
        if info["has_summary"]:
            lines.append("• its saved summary")
        if info["drafts"]:
            lines.append(f"• {info['drafts']} review draft(s)")
        if info["derived_only"]:
            lines.append(f"• {len(info['derived_only'])} approved item(s) that only came from this chat:")
            lines += [f"    – {d['text']}" for d in info["derived_only"][:6]]
        if info["shared"]:
            lines.append(f"• {len(info['shared'])} item(s) also supported by other chats keep those sources")
        if info["mental"]:
            lines.append(f"• {info['mental']} Mental State entr{'y' if info['mental'] == 1 else 'ies'} taken from this "
                         "chat. Check-ins you made yourself stay.")
        lines += ["", "This cannot be undone. Exports and earlier backups are not affected."]
        buttons = ["Delete chat and derived items", "Cancel"]
        if info["derived_only"] or info["mental"]:
            buttons.insert(1, "Delete chat, keep items")
        choice = self.choose("Delete chat", "\n".join(lines), buttons)
        if choice in ("Delete chat and derived items", "Delete chat, keep items"):
            shown = self.ctl.current.id == sid
            self.ctl.delete_session(sid, keep_derived=choice == "Delete chat, keep items")
            self.conversation.session_views.pop(sid, None)
            if shown:
                self.conversation.own_blank_session()
            self.after_restore()
            self.announce("Chat deleted")

    # ================================================================ settings
    def set_theme(self, pref):
        self.ctl.set_pref("theme", pref)
        focus = self.root.focus_get()
        self.theme.set_preference(preference=pref)
        self.root.configure(bg=self.theme.c["background"])
        self.conversation._build_feeling_menu()
        self.conversation.refresh(keep_input=True)
        self.progress_panel.refresh()
        self.sessions.refresh()
        if focus:
            try:
                focus.focus_set()
            except tk.TclError:
                pass

    def set_text_scale(self, scale):
        reflow = self.conversation.capture_reflow()
        self.ctl.set_pref("text_scale", scale)
        self.theme.set_preference(text_scale=scale)
        self.conversation.refresh(keep_input=True)
        self.conversation.set_short_workspace(self.root.winfo_height())
        self.conversation.update_header_buttons(*self.modes)
        if reflow is not None:
            self.root.after_idle(self.conversation.restore_reflow, reflow)

    def check_providers(self):
        self.ctl.provider_status = {}
        self.ctl.check_providers()
        self.pump()
        self._refresh_agents()

    def agents_changed(self):
        """An agent was chosen or changed in Settings."""
        self.conversation.use_ai_by_default()
        if not self.ctl.provider_status:
            self.ctl.check_providers()
            self.pump()

    def _refresh_agents(self):
        if self.page_name == "settings" and self.pages["settings"].agents is not None:
            self.pages["settings"].agents.refresh()

    # ================================================================ refresh hooks
    def refresh_progress(self):
        self.progress_panel.refresh()
        self.conversation.refresh_context_count()

    def after_review(self):
        self.progress_panel.refresh()
        self.sessions.refresh()
        self.conversation.refresh(keep_input=True)
        if self.page_name == "summary":
            self.pages["summary"].refresh()

    def after_return_to_chat(self):
        self.sessions.refresh()
        self.conversation.refresh()
        self.show_page("conversation")

    def after_restore(self):
        self.sessions.refresh()
        self.progress_panel.refresh()
        self.conversation.refresh()
        self.show_page("conversation")

    # ================================================================ background results
    def pump(self):
        if self._pump_job is not None:
            return
        self._pump_job = self.root.after(PUMP_MS, self._drain)

    def _drain(self):
        self._pump_job = None
        if self.ctl.jobs.drain():
            self.pump()

    def on_event(self, event):
        conv = self.conversation
        if event.kind == "practice_changed":
            self._on_side_event(event)
            return
        if self.phone is not None:
            self.phone.api.on_event(event)
            self.phone.bridge.changed()       # wakes phones waiting for a reply or summary
        if self._on_side_event(event):
            return
        if event.kind == "danger":                # before any question, check or call
            if self.page_name == "second_take" and self.ctl.practice:
                self.finish_practice_page()
            conv.show_help()
            return
        if event.kind == "providers_checked":
            self._refresh_agents()
            conv.use_ai_by_default()
            return
        if event.kind == "agent_tested":
            settings = self.pages.get("settings")
            if settings is not None and settings.agents is not None:
                settings.agents.on_tested(event.data)
            return
        if event.kind == "helper_review":
            self.stop_speaking()
            conv.stop_activity()
            self.root.after_idle(conv.on_helper_review)
            return
        if event.kind in ("remote_review", "remote_failed", "remote_sent") and event.data.get("origin") == "phone":
            # The phone reviews its own requests and shows its own errors; here the window just keeps up.
            if event.session_id == self.ctl.current.id:
                conv.refresh(keep_input=True)
            self.sessions.refresh()
            self.pump()
            return
        if event.kind == "remote_review":
            if event.session_id == (self.ctl.current.id or ""):
                self.stop_speaking()
                conv.stop_activity()
                self.root.after_idle(conv.on_remote_review)
            return
        if event.kind == "remote_failed":
            conv.on_remote_failed(event.data.get("message", ""))
            return
        if event.kind == "remote_sent":
            conv._after_send(event.data)
            return
        if event.kind == "remote_blocked":
            self.announce("This session's conversation with the agent can't be continued. You can still write here, "
                          "or start a new session for AI replies.")
            conv.refresh_context_count()
        if event.kind in ("session_review", "review_ready", "review_failed"):
            self.get_page("summary").on_review_event(event)
            if event.session_id == self.ctl.current.id and self.page_name == "summary":
                self.pages["summary"].refresh()
            if event.kind == "review_ready" and event.data.get("committed"):
                self.after_review()
                rec = (self.ctl.last_commit(event.session_id) or {}).get("record", {})
                n = len(rec.get("observations", []))
                self.announce(f"Session saved: {n} new entr{'ies' if n != 1 else 'y'} in your contexts"
                              f" and {len(rec.get('notes', []))} goal note(s)")
            elif event.kind == "review_ready":
                self.announce("Summary ready. Choose whether to save it to this device.")
            elif event.kind == "session_review":
                self.sessions.refresh()
                self.announce("The session is waiting for your review under Session summary. Nothing was sent.")
            else:
                self.announce("Stopped" if event.data.get("code") == "stopped" else
                              "The session isn't saved yet. See Session summary.")
            return
        if event.session_id == self.ctl.current.id:
            conv.render_transcript()
        conv.refresh_status()
        self.sessions.refresh()
        if event.kind == "reply":
            n = event.data.get("proposals", 0)
            self.announce("Reply ready" + (f" with {n} suggestion{'s' if n != 1 else ''} to review" if n else ""))
            self.progress_panel.refresh()
            if (event.data.get("origin") == "pc" and not n and self.page_name == "conversation"
                    and self.mode == "standard" and not conv.help_open()
                    and self.center.winfo_width() >= self.theme.s(460)):
                row = self.ctl.reply_followup(event.session_id, event.data["turn_id"])
                if row:
                    conv.show_followup(row, "Follow-up")
        elif event.kind == "reply_failed":
            msg = event.data.get("message")
            self.announce("Reply unavailable" + (f" ({msg})" if msg and event.data.get("code") != "malformed" else "")
                          + ". Retry or edit the message.")
        elif event.kind == "reply_stopped":
            self.announce("Stopped")

    def _on_side_event(self, event):
        """Send to Dot and dictation events. Returns True when handled."""
        kind = event.kind
        if kind == "pattern_progress":
            if "patterns" in self.pages:
                self.pages["patterns"].on_progress()
            return True
        if kind == "experiment_changed":
            if event.data.get("offer") or event.session_id == self.ctl.current.id:
                self.conversation.render_transcript()
            if "experiments" in self.pages:
                self.pages["experiments"].on_changed(event.data)
            return True
        if kind == "visit_result":
            self.conversation.show_results()
            return True
        if kind == "dot_result":
            self.announce({"sent": "Sent to Dot", "unknown": "Delivery to Dot unknown: check Slack",
                           "handoff": "Send to Dot needs a manual handoff",
                           }.get(event.data["state"], "The message to Dot wasn't sent"))
            if event.session_id == self.ctl.current.id:
                self.conversation.refresh_card(event.data["proposal_id"])
            return True
        if kind == "dot_setup":
            self.get_page("settings").dot_message = ("" if event.data["ok"] else event.data["message"])
            self.announce("Send to Dot is set up" if event.data["ok"] else "Send to Dot isn't set up")
            if self.page_name == "settings":
                self.pages["settings"].refresh()
            return True
        if kind == "practice_changed":
            if self.page_name == "second_take":
                if self.ctl.practice is None:
                    self.pages["second_take"].discard_widgets()
                    self._practice_bookmark = None
                    self._go_back()
                else:
                    self.pages["second_take"].on_changed()
            elif self.page_name == "conversation":
                self.conversation.show_results()
            return True
        if kind in ("dictation_done", "dictation_failed"):
            if "second_take" in self.pages and self.pages["second_take"].on_dictation(event):
                return True
            if "experiments" in self.pages and self.pages["experiments"].on_dictation(event):
                return True
            (self.conversation.on_dictation_done if kind == "dictation_done"
             else self.conversation.on_dictation_failed)(event)
            return True
        if kind in ("speech_installed", "speech_install_failed"):
            self.announce("Speech model installed. Dictation works offline now." if kind == "speech_installed"
                          else event.data.get("message", "The speech model wasn't installed."))
            if self.page_name == "settings":
                self.pages["settings"].refresh()
            return True
        return False

    def announce(self, text):
        """One accessible status message without moving focus."""
        self.conversation.status_lbl.configure(text=text)

    # ================================================================ dialogs
    def choose(self, title, message, buttons):
        """Small modal dialog with named buttons. Returns the chosen label or None."""
        t = self.theme
        win = tk.Toplevel(self.root)
        win.title(title)
        win.transient(self.root)
        t.paint(win, bg="background")
        result = {"value": None}
        row = t.frame(win)
        row.pack(side="bottom", fill="x", padx=t.s(20), pady=(0, t.s(16)))
        scroll = ScrollPage(win, t)
        scroll.outer.pack(fill="both", expand=True, padx=t.s(20), pady=(t.s(16), t.s(8)))
        WrapLabel(scroll.body, text=message, justify="left").pack(fill="x")
        focus = self.root.focus_get()
        actions = []
        for i, label in enumerate(buttons):
            b = ttk.Button(row, text=label, style="Accent.TButton" if i == 0 else "TButton", width=0,
                           command=lambda v=label: (result.update(value=v), win.destroy()))
            actions.append(b)
        flow_buttons(row, actions, t.s(8))
        win.bind("<Escape>", lambda e: win.destroy())
        win.update_idletasks()
        width = min(t.s(680), max(t.s(360), self.root.winfo_width()))
        lines = len(message) // 54 + message.count("\n")
        height = min(t.s(640), max(t.s(260), t.s(210) + lines * t.line_px()))
        place_client(win, width, height, work_area(self.root), scale=t.px)
        win.grab_set()
        actions[0].focus_set()
        self.root.wait_window(win)
        if focus and focus.winfo_exists() and focus.winfo_ismapped():
            focus.focus_set()
        return result["value"]

    # ================================================================ keyboard
    def _bind_keys(self):
        r = self.root
        r.bind("<Control-n>", lambda e: self.new_session())
        r.bind("<Control-N>", lambda e: self.new_session())
        r.bind("<Control-l>", lambda e: (self.show_page("conversation"), self.conversation.focus_composer()))
        r.bind("<F6>", lambda e: self._cycle_region(1))
        r.bind("<Shift-F6>", lambda e: self._cycle_region(-1))
        r.bind("<F11>", lambda e: self.toggle_fullscreen())
        r.bind("<Escape>", self._escape, add="+")

    def _escape(self, _event):
        if self.sheet is not None:
            self.close_sheet()
        elif self.conversation.help_open():
            self.conversation.hide_help()
        elif self.open_drawer:
            self.close_drawer()
        elif self.voice_token is not None:
            self.stop_speaking()
        elif self.mode == "fullscreen":
            self.toggle_fullscreen()
        else:
            return
        return "break"

    def _cycle_region(self, step):
        if self.sheet is not None:
            target = self.sheet.tk_focusNext() if step > 0 else self.root.focus_get().tk_focusPrev()
            if target is None or not str(target).startswith(str(self.sheet) + "."):
                target = self.sheet.tk_focusNext()
            target.focus_set()
            return "break"
        regions = []
        if self.sessions.frame.winfo_ismapped():
            regions.append(self.sessions.tree)
        page = self.pages[self.page_name]
        if self.page_name == "conversation":
            regions += [self.conversation.options_btn, self.conversation.text, self.conversation.input]
        else:
            regions.append(getattr(page, "heading", page.frame))
        if self.progress_panel.frame.winfo_ismapped():
            regions.append(self.progress_panel.hide_btn)
        regions = [w for w in regions if w.winfo_ismapped()]
        if not regions:
            return "break"
        focus = self.root.focus_get()
        idx = next((i for i, w in enumerate(regions) if focus is w or
                    (focus is not None and str(focus).startswith(str(w) + "."))), -1 if step > 0 else 0)
        target = regions[(idx + step) % len(regions)]
        if target is page.frame:
            target = target.tk_focusNext() or target
        target.focus_set()
        return "break"

    # ================================================================ phone access
    def phone_account(self):
        return PhoneAccount(self.ctl.secrets)

    def start_phone_server(self):
        """Starts the server phones log in to. Raises ValueError without an account, OSError when the port is
        taken."""
        if self.phone is not None:
            return
        account = self.phone_account()
        if not account.username():
            raise ValueError("Create the phone account first.")
        port = int(self.ctl.pref("phone_port") or DEFAULT_PORT)
        api = PhoneApi(self.ctl, before_switch=self.conversation.flush_draft,
                       settings_changed=self._phone_settings_changed)
        server = PhoneServer(api, Bridge(), account, host=self.phone_host, port=port)
        server.start()
        self.phone = server
        self._phone_poll()

    def stop_phone_server(self):
        server, self.phone = self.phone, None
        if self._phone_job is not None:
            self.root.after_cancel(self._phone_job)
            self._phone_job = None
        if server is not None:
            server.stop()

    def _phone_settings_changed(self):
        """The phone changed the default approach or the model: show it here, and check a new model."""
        self.pump()
        self.conversation.refresh_status()
        if self.page_name == "settings":
            self.pages["settings"].refresh()

    def _phone_poll(self):
        """Runs phone requests on this (the UI) thread while the server is on, then shows what they changed."""
        self._phone_job = None
        server = self.phone
        if server is None:
            return
        before = self.ctl.current.id
        if server.bridge.drain():
            self.pump()
            conv = self.conversation
            if self.ctl.current.id != before:          # the phone moved to another session
                self._clear_visit()
                conv.follow_next()
                conv._source_turn = None
                conv.refresh()
                if self.page_name == "summary":
                    self.show_page("conversation")
            else:
                conv.refresh(keep_input=True)          # new turns, or the session ended or continued
            self.sessions.refresh()
            self.progress_panel.refresh()               # a milestone ticked or a commit undone
            if self.page_name in ("goals", "contexts", "achievements"):
                self.pages[self.page_name].refresh()   # a goal, note or context added or changed on the phone
        self._phone_job = self.root.after(PHONE_POLL_MS, self._phone_poll)

    # ================================================================ closing
    def close(self):
        self.conversation.flush_draft()
        if self.ctl.has_unsaved_session_only():
            choice = self.choose("Session-only chats", "Session-only chats, their drafts and experiments live only in "
                                                       "memory and will be lost when the app closes.",
                                 ["Keep open", "Close and discard"])
            if choice != "Close and discard":
                return
        if self.ctl.pending is not None or self.ctl.preparing is not None:
            if not messagebox.askyesno("Reply in progress", "A reply is still being prepared. Stop it and "
                                                            "close? Your message stays saved.", parent=self.root):
                return
        self.stop_phone_server()
        self.stop_speaking()
        self.resize.close()
        self.ctl.shutdown()
        self.root.destroy()
