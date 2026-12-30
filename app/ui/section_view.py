"""The two views of a context: "Summary & recent" and "Full history". `ContextsPage` places it in the open context.

Both views stay built while the context is open, so switching between them keeps unsaved text."""
import tkinter as tk
from datetime import date, timedelta
from tkinter import messagebox, simpledialog, ttk

from app import clock, entity_repo, events, personal_repo
from app.ui.widgets import WrapLabel, clear

RECENT_DAYS, RECENT_COUNT = 30, 3
STATUS = {"tentative": "not confirmed", "disputed": "you disagreed", "archived": "archived"}
STANCE = {"contradict": "speaks against an earlier entry", "clarify": "update to an earlier entry"}


class SectionView:
    def __init__(self, parent, app, context, tab="summary", on_tab=None):
        self.app, self.ctl, self.theme, self.context, self.on_tab = app, app.ctl, app.theme, context, on_tab
        self.person, self.period = None, ""     # what the full history is narrowed to
        t = self.theme
        tabs = t.frame(parent, "panel")
        tabs.pack(fill="x", pady=(t.s(8), t.s(4)))
        self.tab = tk.StringVar(value=tab)
        for value, label in (("summary", "Summary & recent"), ("history", "Full history")):
            ttk.Radiobutton(tabs, text=label, value=value, variable=self.tab, style="Panel.TRadiobutton",
                            command=self._switch).pack(side="left", padx=(0, t.s(14)))
        holder = t.frame(parent, "panel")
        holder.pack(fill="x")
        self.summary, self.history = t.frame(holder, "panel"), t.frame(holder, "panel")
        view = self.ctl.section_overview(context["id"])
        by = ". Written by the sub-agent from dated entries; what you change here becomes yours" \
            if view and view["origin"] != "user_entry" else ""
        WrapLabel(self.summary, text=f"Overview (short; this is what an agent sees first){by}",
                  style="Panel.Muted.TLabel").pack(fill="x")
        self.saved_overview = view["overview"] if view else ""
        self.overview = tk.Text(self.summary, height=4, wrap="word", relief="flat", highlightthickness=1, bd=0,
                                padx=t.s(8), pady=t.s(6), font=t.fonts["body"], undo=True)
        t.paint(self.overview, bg="background", fg="text", insertbackground="text", highlightbackground="border",
                highlightcolor="focus", selectbackground="accent", selectforeground="background")
        self.overview.insert("1.0", self.saved_overview)
        self.overview.pack(fill="x")
        self.stale = t.frame(self.summary, "panel")
        self.stale.pack(fill="x")
        self.recent = t.frame(self.summary, "panel")
        self.recent.pack(fill="x", pady=(t.s(6), 0))
        self.refresh_entries()
        self._switch()

    def _switch(self):
        shown, hidden = (self.summary, self.history) if self.tab.get() == "summary" else (self.history, self.summary)
        hidden.pack_forget()
        shown.pack(fill="x")
        if self.on_tab:
            self.on_tab(self.tab.get())

    def save_overview(self):
        """Raises ValueError when it is too long. Called by the page's Save."""
        text = self.overview.get("1.0", "end-1c").strip()
        if text != self.saved_overview:
            self.ctl.set_section_overview(self.context["id"], text)
            self.saved_overview = text

    # ================================================================ entries
    def refresh_entries(self):
        t, cid = self.theme, self.context["id"]
        entries = self.ctl.section_history(cid)
        clear(self.stale)
        self.stale.configure(height=1)
        view = self.ctl.section_overview(cid)
        if view and view["stale"]:
            ttk.Button(self.stale, text="It's still right", style="Panel.Link.TButton", command=self._still_right).pack(
                side="right")
            WrapLabel(self.stale, text="Something here changed after this overview was written, so dated entries are "
                                       "used instead of it.", style="Panel.Muted.TLabel").pack(side="left", fill="x",
                                                                                                expand=True)
        clear(self.recent)
        since = (clock.today() - timedelta(days=RECENT_DAYS)).isoformat()
        recent = [e for e in entries if len(e.order) == 10 and e.order >= since
                  and e.status not in ("archived", "disputed")][-RECENT_COUNT:]
        ttk.Label(self.recent, text=f"Recent changes (last {RECENT_DAYS} days)", style="Panel.Muted.TLabel").pack(
            anchor="w")
        for e in reversed(recent):
            WrapLabel(self.recent, text=f"{personal_repo.date_label(e.date)} · {e.text}", style="Panel.TLabel").pack(
                fill="x")
        if not recent:
            ttk.Label(self.recent, text="None", style="Panel.TLabel").pack(anchor="w")

        clear(self.history)
        head = t.frame(self.history, "panel")
        head.pack(fill="x")
        ttk.Button(head, text="Add an entry…", command=self._add).pack(side="right")
        dated = sum(1 for e in entries if e.date)
        WrapLabel(head, style="Panel.Muted.TLabel", text=(
            f"{len(entries)} entr{'y' if len(entries) == 1 else 'ies'}, oldest first; {len(entries) - dated} without a "
            "date. Everything is kept, corrections and exceptions too.")).pack(side="left", fill="x", expand=True)
        items = self.ctl.section_items(cid)
        if items:
            ttk.Label(self.history, text="Entries about the same thing", style="Panel.Muted.TLabel").pack(
                anchor="w", pady=(t.s(8), 0))
        for item in items:
            self._item(item)
        self._filters()
        self.entries = t.frame(self.history, "panel")
        self.entries.pack(fill="x")
        self._show_entries(entries)

    def _filters(self):
        """Narrows the history to a person or a period. Only what is shown changes."""
        t = self.theme
        row = t.frame(self.history, "panel")
        row.pack(fill="x", pady=(t.s(8), 0))
        people = {None: "Everybody"}
        for k in self.ctl.people():
            p = k["person"]
            people[p.id] = f"{p.name} ({p.known_as})" if p.known_as else p.name
        if self.person not in people:
            self.person = None
        if len(people) > 1:
            button = ttk.Menubutton(row, text=people[self.person], style="Menubutton.TMenubutton")
            menu = t.menu(button)
            button.configure(menu=menu)
            for i, name in people.items():
                menu.add_command(label=name, command=lambda i=i, name=name: (button.configure(text=name), self._filter(person=i)))
            button.pack(side="left", padx=(0, t.s(12)))
        ttk.Label(row, text="Period", style="Panel.Muted.TLabel").pack(side="left")
        when = ttk.Entry(row, width=10, font=t.fonts["label"])
        when.insert(0, self.period)
        when.pack(side="left", padx=(t.s(8), t.s(8)))
        when.bind("<Return>", lambda e: self._filter(period=when.get()))
        ttk.Button(row, text="Show", command=lambda: self._filter(period=when.get())).pack(side="left")
        ttk.Label(row, text="2026 or 2026-05; empty for all", style="Panel.Muted.TLabel").pack(side="left", padx=(t.s(8), 0))

    def _filter(self, **changes):
        try:
            personal_repo.clean_date(changes.get("period", ""))
        except ValueError as e:
            self.app.announce(str(e))
            return
        self.person, self.period = changes.get("person", self.person), changes.get("period", self.period).strip()
        self._show_entries(self.ctl.section_history(self.context["id"]))

    def _show_entries(self, entries):
        clear(self.entries)
        self.entries.configure(height=1)
        if self.person:
            notes = self.ctl.notes_of_person(self.person)
            entries = [e for e in entries if e.id in notes]
        undated = [e for e in entries if not e.date]
        if self.period:
            entries = [e for e in entries if e.date and events.one_day(e.date, self.period)]
        for e in entries:
            self._entry(e)
        if not entries:
            ttk.Label(self.entries, text="No entry fits.", style="Panel.TLabel").pack(anchor="w", pady=(self.theme.s(8), 0))
        if self.period and undated:
            ttk.Label(self.entries, text="Without a date, so they may belong here", style="Panel.Muted.TLabel").pack(anchor="w", pady=(self.theme.s(12), 0))
            for e in undated:
                self._entry(e)

    def _item(self, item):
        t = self.theme
        row = t.frame(self.history, "panel")
        row.pack(fill="x")
        button = ttk.Menubutton(row, text="Change", style="Menubutton.TMenubutton")
        menu = t.menu(button)
        button.configure(menu=menu)
        button.pack(side="right", anchor="n")
        menu.add_command(label="Rename…", command=lambda: self._rename_item(item))
        for status, label in (("confirmed", "Confirm"), ("disputed", "Disagree"), ("archived", "Archive")):
            if item["status"] != status:
                menu.add_command(label=label, command=lambda s=status: self._change_item(item, status=s))
        menu.add_separator()
        menu.add_command(label="Delete the group…", command=lambda: self._delete_item(item))
        notes = [f"{item['count']} entr{'y' if item['count'] == 1 else 'ies'}", STATUS.get(item["status"], "")]
        if item["related"]:
            notes.append("connected with " + ", ".join(f"“{x}”" for x in item["related"]))
        WrapLabel(row, text=" · ".join(x for x in (item["title"], *notes) if x), style="Panel.TLabel").pack(
            side="left", fill="x", expand=True)

    def _change_item(self, item, **changes):
        try:
            self.ctl.update_item(item["id"], item["version"], **changes)
        except (ValueError, personal_repo.Conflict) as e:
            self.app.announce(f"Not saved: {e}")
        self.refresh_entries()

    def _rename_item(self, item):
        title = simpledialog.askstring("Rename", "What are these entries about?", initialvalue=item["title"],
                                       parent=self.history)
        if title and title.strip():
            self._change_item(item, title=title)

    def _delete_item(self, item):
        if messagebox.askyesno("Delete the group", f"Delete “{item['title']}”? Its entries stay in the history.",
                               parent=self.history):
            self.ctl.delete_item(item["id"])
            self.refresh_entries()

    def _entry(self, e):
        t = self.theme
        row = t.frame(self.entries, "panel")
        row.pack(fill="x", pady=(t.s(8), 0))
        head = t.frame(row, "panel")
        head.pack(fill="x")
        notes = [personal_repo.date_label(e.date)] + [x for x in (STATUS.get(e.status), STANCE.get(e.stance)) if x]
        if e.over:
            notes.append(f"no longer so{', as told on' if e.over_told else ' since'} {personal_repo.date_label(e.over)}")
        if e.corrected:
            notes.append("corrected")
        if e.origin == "model_inference":
            notes.append("suggested by an agent")
        if e.source == "context":
            notes.append("from the background text")
        ttk.Label(head, text=" · ".join(notes), style="Panel.Muted.TLabel").pack(side="left")
        if e.source == "observation":
            button = ttk.Menubutton(head, text="Change", style="Menubutton.TMenubutton")
            menu = t.menu(button)
            button.configure(menu=menu)
            button.pack(side="right")
            menu.add_command(label="Correct…", command=lambda: self._correct(e))
            menu.add_command(label="It has changed since…", command=lambda: self._changed(e))
            menu.add_separator()
            if e.status != "confirmed":
                menu.add_command(label="Confirm", command=lambda: self._status(e, "confirmed"))
            if e.status != "disputed":
                menu.add_command(label="Disagree", command=lambda: self._status(e, "disputed"))
            if e.status != "archived":
                menu.add_command(label="Archive", command=lambda: self._status(e, "archived"))
            menu.add_command(label="What changed…", command=lambda: story_dialog(self.app, e.id))
            if e.session_id:
                menu.add_command(label="Open the conversation", command=lambda: self.app.open_session(e.session_id))
            menu.add_separator()
            menu.add_command(label="Delete…", command=lambda: self._delete(e))
        WrapLabel(row, text=e.text, style="Panel.TLabel").pack(fill="x")

    def _still_right(self):
        text = self.overview.get("1.0", "end-1c").strip()
        try:
            self.ctl.set_section_overview(self.context["id"], text)
        except ValueError as e:
            self.app.announce(str(e))
            return
        self.saved_overview = text
        self.refresh_entries()

    def _status(self, e, status):
        self.ctl.set_observation_status(e.id, status)
        self.refresh_entries()

    def _add(self):
        def save(text, day, contexts):
            self.ctl.add_observation(contexts, text, day)
        entry_dialog(self.app, "Add an entry", save, chosen=[self.context["id"]])
        self.refresh_entries()

    def _correct(self, e):
        o = self.ctl.observation(e.id)

        def save(text, day, contexts):
            self.ctl.correct_observation(e.id, text, day, contexts, o["version"])
        entry_dialog(self.app, "Correct this entry", save, o["text"], o["event_date"] or "", o["context_ids"],
                     "Use this when the entry was wrong. The earlier wording stays under What changed.")
        self.refresh_entries()

    def _changed(self, e):
        def save(text, day, _contexts):
            self.ctl.add_observation_change(e.id, text, day)
        entry_dialog(self.app, "It has changed since", save, day=clock.today().isoformat(), about=(
            f"The earlier entry stays true for its time: “{e.text[:200]}”. Write what is true now and since when."))
        self.refresh_entries()

    def _delete(self, e):
        if messagebox.askyesno("Delete entry", f"Delete “{e.text[:200]}” and its earlier versions, in every context it "
                               "belongs to? This can't be undone. Archive keeps it without using it.",
                               parent=self.history):
            self.ctl.delete_observation(e.id)
            self.refresh_entries()


KINDS = {"correction": "This was wrong, and was corrected", "change": "This changed later", "status": "Only how it counts changed", "told": "Written down"}


def story_lines(ctl, observation_id):
    """[(heading, text)] of what happened to an entry, newest first, and what belongs to it. "It happened" and "changed on" stay apart."""
    def say(x):
        return f"{personal_repo.date_label(x['event_date'] or '')} · {x['text']}" + (f"  ({STATUS[x['status']]})" if x["status"] in STATUS else "")
    out = []
    for r in ctl.what_changed(observation_id):
        day = personal_repo.date_label(clock.local(r["recorded"]).date().isoformat())
        by = " in an End session" if r["commit"] else " by the app" if r["actor"] == "app" else " by you" if r["kind"] != "told" else ""
        text = say(r["after"]) if r["before"] is None else f"Before: {say(r['before'])}\nAfter: {say(r['after'])}"
        out.append((f"{KINDS.get(r['kind'], 'Changed')} on {day}{by}", text))
    story = ctl.note_story(observation_id)
    if story["people"]:
        out.append(("Who is in it", "\n".join(m["name"] + (f", {m['role']}" if m["role"] else "") + ("" if m["status"] == "confirmed" else "  (not settled)")
                                             for m in story["people"])))
    if story["periods"]:
        out.append(("How long something held", "\n".join(f"{p['subject']}, {entity_repo.period_label(p)}" + (
            "" if p["status"] == "confirmed" else "  (no longer used: its source changed)") for p in story["periods"])))
    if story["occasion"]:
        out.append(("The same occasion", "\n".join(say(o) for o in story["occasion"])))
    return out


def story_dialog(app, observation_id):
    """What changed in an entry, only on this computer: earlier wordings are never sent to an agent."""
    t = app.theme
    win = tk.Toplevel(app.root)
    win.title("What changed")
    win.transient(app.root)
    t.paint(win, bg="background")
    body = t.frame(win)
    body.pack(fill="both", expand=True, padx=t.s(20), pady=t.s(16))
    ttk.Label(body, text="What changed", style="Title.TLabel").pack(anchor="w")
    for heading, text in story_lines(app.ctl, observation_id):
        ttk.Label(body, text=heading, style="Muted.TLabel").pack(anchor="w", pady=(t.s(10), 0))
        ttk.Label(body, text=text, wraplength=t.s(520), justify="left").pack(anchor="w")
    ttk.Label(body, text="Earlier wordings are shown only here. No agent gets them.", style="Muted.TLabel").pack(anchor="w", pady=(t.s(12), 0))
    ttk.Button(body, text="Close", command=win.destroy).pack(anchor="w", pady=(t.s(10), 0))
    win.bind("<Escape>", lambda e: win.destroy())
    win.update_idletasks()
    win.geometry(f"+{app.root.winfo_rootx() + t.s(60)}+{app.root.winfo_rooty() + t.s(60)}")
    win.focus_set()


def entry_dialog(app, title, save, text="", day="", chosen=None, about=""):
    """Text, date and contexts of one entry. `save(text, day, context_ids)` may raise; the dialog then stays open with
    the reason. `chosen` None leaves the contexts out."""
    t = app.theme
    win = tk.Toplevel(app.root)
    win.title(title)
    win.transient(app.root)
    t.paint(win, bg="background")
    body = t.frame(win)
    body.pack(fill="both", expand=True, padx=t.s(20), pady=t.s(16))
    ttk.Label(body, text=title, style="Title.TLabel").pack(anchor="w")
    if about:
        ttk.Label(body, text=about, style="Muted.TLabel", wraplength=t.s(480), justify="left").pack(anchor="w")
    box = tk.Text(body, height=5, width=56, wrap="word", relief="flat", highlightthickness=1, bd=0, padx=t.s(8),
                  pady=t.s(6), font=t.fonts["body"], undo=True)
    t.paint(box, bg="background", fg="text", insertbackground="text", highlightbackground="border",
            highlightcolor="focus", selectbackground="accent", selectforeground="background")
    box.insert("1.0", text)
    box.pack(fill="x", pady=(t.s(8), 0))
    row = t.frame(body)
    row.pack(fill="x", pady=(t.s(8), 0))
    ttk.Label(row, text="When it happened").pack(side="left")
    when = ttk.Entry(row, width=12, font=t.fonts["label"])
    when.insert(0, day)
    when.pack(side="left", padx=(t.s(8), t.s(8)))
    ttk.Label(row, text="2026, 2026-05 or 2026-05-31; empty if unknown", style="Muted.TLabel").pack(side="left")
    checks = {}
    if chosen is not None:
        grid = t.frame(body)
        grid.pack(fill="x", pady=(t.s(8), 0))
        for i, c in enumerate(app.ctl.contexts()):
            checks[c["id"]] = tk.BooleanVar(value=c["id"] in chosen)
            ttk.Checkbutton(grid, text=c["name"], variable=checks[c["id"]]).grid(row=i // 3, column=i % 3, sticky="w",
                                                                              padx=(0, t.s(12)))
    problem = ttk.Label(body, wraplength=t.s(480), justify="left")
    problem.pack(anchor="w", pady=(t.s(6), 0))
    buttons = t.frame(body)
    buttons.pack(fill="x", pady=(t.s(8), 0))

    def submit():
        try:
            save(box.get("1.0", "end-1c"), when.get(), [c for c, v in checks.items() if v.get()])
        except (ValueError, personal_repo.Conflict) as e:
            problem.configure(text=f"Not saved: {e}")
            return
        win.destroy()

    ttk.Button(buttons, text="Save", style="Accent.TButton", command=submit).pack(side="left")
    ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="left", padx=(t.s(8), 0))
    win.bind("<Escape>", lambda e: win.destroy())
    win.update_idletasks()
    win.geometry(f"+{app.root.winfo_rootx() + t.s(60)}+{app.root.winfo_rooty() + t.s(60)}")
    win.grab_set()
    box.focus_set()
    app.root.wait_window(win)
