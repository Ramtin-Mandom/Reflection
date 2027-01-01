"""The two side panels: session history (left) and progress (right)."""
from datetime import date
from tkinter import simpledialog, ttk

from app import clock
from app.timefmt import entry_line
from app.ui.widgets import ScrollPage, WrapLabel

SESSIONS_WIDTH = 224
PROGRESS_WIDTH = 232


class SessionsPanel:
    def __init__(self, parent, app):
        self.app = app
        self.ctl = app.ctl
        t = self.theme = app.theme
        self.frame = t.frame(parent, "panel", width=t.s(SESSIONS_WIDTH))
        self.frame.pack_propagate(False)
        top = t.frame(self.frame, "panel")
        top.pack(fill="x", padx=t.s(8), pady=(t.s(10), t.s(6)))
        self.new_btn = ttk.Button(top, text="New session", style="Panel.Link.TButton", compound="left",
                                  command=app.new_session)
        t.use_image(self.new_btn, "new-session")
        self.new_btn.pack(side="left", fill="x", expand=True)
        self.hide_btn = ttk.Button(top, style="Panel.Link.TButton", command=lambda: app.hide_panel("sessions"))
        t.use_image(self.hide_btn, "sidebar-toggle")
        self.hide_btn.pack(side="right")
        self.explore_btn = ttk.Menubutton(self.frame, text="Explore", style="Menubutton.TMenubutton")
        explore = t.menu(self.explore_btn)
        self.explore_btn.configure(menu=explore)
        for group, destinations in (
            ("Reflect", (("Mental State", "mental"), ("Contexts", "contexts"), ("Patterns", "patterns"), ("Practice", "second_take"))),
            ("Plan", (("For You", "for_you"), ("Goals", "goals"), ("Experiments", "experiments"), ("Progress", "progress"), ("Achievements", "achievements"))),
            ("Review", (("Session summary", "summary"),)),
        ):
            explore.add_command(label=group, state="disabled")
            for label, page in destinations:
                explore.add_command(label=label, command=lambda p=page: app.show_page(p))
            if group != "Review":
                explore.add_separator()
        self.explore_btn.pack(fill="x", padx=t.s(8), pady=(0, t.s(8)))
        bottom = t.frame(self.frame, "panel")
        self.bottom = bottom
        bottom.pack(side="bottom", fill="x", padx=t.s(8), pady=t.s(8))
        t.frame(self.frame, "border", height=1).pack(side="bottom", fill="x")
        self.settings_btn = ttk.Button(bottom, text="Settings", style="Panel.Link.TButton", compound="left",
                                       command=lambda: app.show_page("settings"))
        t.use_image(self.settings_btn, "settings")
        self.settings_btn.pack(fill="x")
        self.more_btn = ttk.Button(bottom, text="Session actions…", style="Panel.Link.TButton",
                                   command=lambda: self._context_menu(None))
        self.more_btn.pack(fill="x")
        listing = t.frame(self.frame, "panel")
        listing.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(listing, show="tree", selectmode="browse", takefocus=True)
        scroll = ttk.Scrollbar(listing, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True, padx=(t.s(4), 0))
        self.tree.column("#0", width=t.s(SESSIONS_WIDTH - 16))
        self.tree.bind("<ButtonRelease-1>", self._click)
        self.tree.bind("<Return>", lambda e: self._open_focused())
        self.tree.bind("<Button-3>", self._context_menu)
        self.tree.bind("<Shift-F10>", lambda e: self._context_menu(None))
        self._style_rows()
        t.on_change(self._style_rows)
        self.menu = t.menu(self.tree)
        self.menu.add_command(label="Rename…", command=self._rename)
        self.menu.add_command(label="Delete chat…", command=self._delete)
        self._menu_id = None
        self._rows = {}
        self._current = None

    def set_compact(self, compact):
        if compact:
            self.explore_btn.pack_forget()
            self.bottom.pack_forget()
            self.hide_btn.configure(text="Back")
        elif not self.bottom.winfo_manager():
            self.explore_btn.pack(fill="x", padx=self.theme.s(8), pady=(0, self.theme.s(8)),
                                  after=self.new_btn.master)
            self.bottom.pack(side="bottom", fill="x", padx=self.theme.s(8), pady=self.theme.s(8),
                             before=self.tree.master)

    def _style_rows(self):
        f, c = self.theme.fonts, self.theme.c
        self.tree.tag_configure("current", font=f["label_bold"], background=c["background"])
        self.tree.tag_configure("other", font=f["label"], background=c["panel"])
        self.tree.tag_configure("empty", font=f["meta"], foreground=c["muted"], background=c["panel"])

    def refresh(self, reveal=False):
        current = self.ctl.current.id
        rows = self.ctl.list_sessions()
        values = {}
        if not rows:
            values["__empty__"] = ("  No sessions yet", ("empty",))
        for s in rows:
            label = s["title"]
            extras = []
            if s["state"] == "draft":
                extras.append("Draft")
            if s.get("mode") == "yapping":
                extras.append("Yapping")
            if s["persistence"] == "session_only":
                extras.append("Session only")
            if s["state"] == "ended":
                extras.append("Not finished")          # End session waits for the user or is running
            if extras:
                label += "  ·  " + ", ".join(extras)
            mark = "✓ " if s["id"] == current else "   "
            values[s["id"]] = (mark + label, ("current" if s["id"] == current else "other",))
        if values != self._rows or tuple(values) != tuple(self._rows):
            old_order = self.tree.get_children()
            offset = round(self.tree.yview()[0] * len(old_order))
            anchor = old_order[offset] if offset < len(old_order) else None
            for iid in self._rows.keys() - values.keys():
                self.tree.delete(iid)
            for iid, (label, tags) in values.items():
                if iid not in self._rows:
                    self.tree.insert("", "end", iid=iid, text=label, tags=tags)
                elif (label, tags) != self._rows[iid]:
                    self.tree.item(iid, text=label, tags=tags)
            if tuple(values) != self.tree.get_children():
                self.tree.set_children("", *values)
            if anchor in values:
                self.tree.yview_moveto(self.tree.index(anchor) / len(values))
            self._rows = values
        if current in values and (current != self._current or reveal):
            self.tree.selection_set(current)
            self.tree.focus(current)
            if reveal:
                self.tree.see(current)
        self._current = current

    def _click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid and iid != "__empty__":
            self.app.open_session(iid)

    def _open_focused(self):
        iid = self.tree.focus()
        if iid and iid != "__empty__":
            self.app.open_session(iid)

    def _context_menu(self, event):
        iid = self.tree.identify_row(event.y) if event else (self.tree.focus() or self._current)
        if not iid or iid == "__empty__":
            return
        self._menu_id = iid
        if event:
            self.menu.tk_popup(event.x_root, event.y_root)
        else:
            bbox = self.tree.bbox(iid)
            x = self.tree.winfo_rootx() + (bbox[0] if bbox else 0) + 20
            y = self.tree.winfo_rooty() + (bbox[1] if bbox else 0) + 20
            self.menu.tk_popup(x, y)

    def _rename(self):
        sid = self._menu_id
        s = self.ctl.session(sid)
        if not s:
            return
        title = simpledialog.askstring("Rename session", "New title:", initialvalue=s["title"],
                                       parent=self.frame)
        if title and title.strip():
            self.ctl.rename(sid, title)
            self.refresh()
            if sid == self.ctl.current.id:
                self.app.conversation.refresh(keep_input=True)

    def _delete(self):
        if self.app.mode != "compact":
            self.app.delete_session_dialog(self._menu_id)
            return
        sid = self._menu_id
        sheet = self.app.show_sheet("Delete chat")

        def open_review():
            self.app.close_sheet()
            self.app.set_mode("standard", resume=False)
            self.app.delete_session_dialog(sid)

        ttk.Button(sheet, text="Review deletion in Standard", style="Accent.TButton", command=open_review).pack(
            anchor="w", padx=self.theme.s(16))


class ProgressPanel:
    def __init__(self, parent, app):
        self.app = app
        self.ctl = app.ctl
        t = self.theme = app.theme
        self.frame = t.frame(parent, "panel", width=t.s(PROGRESS_WIDTH))
        self.frame.pack_propagate(False)
        head = t.frame(self.frame, "panel")
        head.pack(fill="x", padx=t.s(14), pady=(t.s(12), t.s(4)))
        ttk.Label(head, text="Progress", style="Panel.Heading.TLabel").pack(side="left")
        self.hide_btn = ttk.Button(head, text="Hide", style="Panel.Link.TButton",
                                   command=lambda: app.hide_panel("progress"))
        self.hide_btn.pack(side="right")
        links = t.frame(self.frame, "panel")
        links.pack(side="bottom", fill="x", padx=t.s(8), pady=t.s(10))
        t.frame(self.frame, "border", height=1).pack(side="bottom", fill="x")
        for label, icon, page in (("Goals", "goals", "goals"), ("Record progress", "progress", None),
                                  ("Session summary", "summary", "summary")):
            b = ttk.Button(links, text=label, style="Panel.Link.TButton", compound="left",
                           command=(lambda p=page: app.show_page(p)) if page else app.quick_progress)
            t.use_image(b, icon)
            b.pack(fill="x")
        self.scroll = ScrollPage(self.frame, t, role="panel")
        self.scroll.outer.pack(fill="both", expand=True, padx=t.s(14))
        self.body = self.scroll.body
        self.context_section = self._section("In this session")
        self.goal_section = self._section("Active goal")
        self.goal_button = ttk.Button(self.goal_section, text="Open goal", style="Panel.Link.TButton", width=0)
        self.goal_count = WrapLabel(self.goal_section, style="Panel.Muted.TLabel")
        self.goal_count.pack(fill="x")
        self.goal_button.pack(anchor="w")
        self.note_section = self._section("Latest note")
        self.empty = ttk.Button(self.body, text="Choose a goal", style="Panel.Link.TButton",
                                command=lambda: app.show_page("goals"))
        self.error = t.frame(self.body, "panel")
        self.error_text = WrapLabel(self.error, text="Progress unavailable", style="Panel.Muted.TLabel")
        self.error_text.pack(fill="x")
        ttk.Button(self.error, text="Retry", command=self.refresh).pack(anchor="w")
        self.last_read = None
        self._contents = None

    def refresh(self):
        t = self.theme
        try:
            goals = self.ctl.goals_in_view()
            goal = goals[0] if goals else None
            entries = self.ctl.progress(goal["id"], limit=1) if goal else []
            contexts = self.ctl.selected_contexts()
            count = self.ctl.goal_progress(goal["id"])["label"] if goal else ""
        except Exception:  # a read error gets its own panel, distinct from an empty result
            self.error_text.configure(text=f"Progress unavailable · last read {self.last_read}"
                                      if self.last_read else "Progress unavailable")
            self.error.pack(fill="x", pady=t.s(8))
            return
        self.error.pack_forget()
        self.last_read = clock.now().strftime("%H:%M")
        note = ""
        if entries:
            entry = entries[0]
            text = ("Setback: " if entry["kind"] == "setback" else "") + entry["note"]
            note = entry_line(date.fromisoformat(entry["entry_date"]), text, clock.today())
        names = ", ".join(c["name"] for c in contexts)
        contents = names, goal, count, note
        if contents == self._contents:
            return
        self._contents = contents
        self.context_section.label.configure(text=names)
        self.note_section.label.configure(text=note)
        if goal:
            self.goal_section.label.configure(text=goal["text"])
            self.goal_button.configure(command=lambda: self.app.show_page("goals", select=goal["id"]))
            self.goal_count.configure(text=count)
        for widget, show in ((self.context_section, names), (self.goal_section, goal),
                             (self.note_section, note), (self.empty, not goal)):
            if show:
                widget.pack(fill="x", pady=(t.s(8), 0))
            else:
                widget.pack_forget()

    def _section(self, title):
        t = self.theme
        row = t.frame(self.body, "panel")
        ttk.Label(row, text=title, style="Panel.Muted.TLabel").pack(anchor="w")
        row.label = WrapLabel(row, style="Panel.TLabel")
        row.label.pack(fill="x")
        return row
