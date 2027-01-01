"""For You, the desktop view of reminders and their linked plans."""
import tkinter as tk
from datetime import date
from tkinter import messagebox, ttk

from app import clock
from app.ui.pages import page_header
from app.ui.patterns_view import form_dialog
from app.ui.widgets import ScrollPage, WrapLabel, clear, flow_buttons


VIEWS = ("Today", "Upcoming", "Goals and plans", "Weekly review", "Recently resolved", "Settings")


def reminder_dialog(app, *, question="", day="", done=None):
    links = {"": "No milestone"}
    for goal, milestones in app.ctl.reminder_sources():
        links["goal:" + goal["id"]] = f"{goal['text']} · separate question ({len(links)})"
        for milestone in milestones:
            if milestone["status"] == "open":
                links[milestone["id"]] = f"{goal['text']} · {milestone['title']} ({len(links)})"
    fields = [
        ("question", "Question", "text", question, None),
        ("day", "Reminder date (YYYY-MM-DD)", "entry", day or clock.today().isoformat(), None),
        ("source", "Link to a goal or ask about a milestone’s completion", "choice", "", links),
    ]
    if app.ctl.current.persistence == "session_only":
        fields.append(("storage", "Keep reminder", "choice", "temporary",
                       {"temporary": "In this temporary chat", "device": "Save on this device"}))
    saved = []

    def save(values):
        source = values["source"]
        goal = source.startswith("goal:")
        saved.append(app.ctl.add_followup(values["question"], values["day"], "" if goal else source,
                                          goal_id=source[5:] if goal else "",
                                          device=values.get("storage") == "device"))

    form_dialog(app, "Add reminder", fields, save)
    if saved and done:
        done()


class ForYouPage:
    def __init__(self, parent, app):
        self.app, self.ctl, self.theme = app, app.ctl, app.theme
        t = self.theme
        self.frame = t.frame(parent)
        page_header(self, "For You")
        bar = t.frame(self.frame)
        bar.pack(fill="x", padx=t.s(16), pady=t.s(8))
        self.view = tk.StringVar(value="Today")
        picker = ttk.Combobox(bar, state="readonly", textvariable=self.view, values=VIEWS, width=20)
        picker.pack(side="left")
        picker.bind("<<ComboboxSelected>>", lambda _event: self.refresh())
        ttk.Button(bar, text="Add reminder", command=lambda: reminder_dialog(app, done=self.refresh)).pack(
            side="right")
        self.scroll = ScrollPage(self.frame, t)
        self.scroll.outer.pack(fill="both", expand=True)
        self.body = self.scroll.body
        self.rendered = None
        self.focused = ""
        self.week = None
        self.rows = {}

    def refresh(self, view=None, focused=None):
        if view:
            self.view.set(view)
        if focused is not None:
            self.focused = focused
        view = self.view.get()
        if view in ("Settings", "Goals and plans", "Weekly review") or self.rendered != view:
            clear(self.body)
            self.rows = {}
            self.empty = None
        self.rendered = view
        if view == "Settings":
            self.settings()
            return
        if view == "Goals and plans":
            for goal, milestones in self.ctl.reminder_sources():
                self.label(self.body, goal["text"], "Title.TLabel")
                for m in milestones:
                    self.label(self.body, ("✓ " if m["status"] == "met" else "○ ") + m["title"])
                notes = self.ctl.progress(goal["id"], limit=1)
                if notes:
                    self.label(self.body, notes[0]["note"], "Muted.TLabel")
                gid = goal["id"]
                self.button_row(self.body, [
                    ("Open goal", lambda gid=gid: self.app.show_page("goals", select=gid)),
                    ("Set check-in date…", lambda gid=gid: self.schedule_goal(gid)),
                ])
            return
        if view == "Weekly review":
            ttk.Button(self.body, text="Choose week", command=self.choose_week).pack(anchor="w")
            first = self.week or clock.today()
            self.label(self.body, f"Week of {date.fromordinal(first.toordinal() - first.weekday()):%d %b %Y}")
        rows = self.ctl.followups(view, self.week)
        if self.focused and view == "Today":
            rows.sort(key=lambda row: row["id"] != self.focused)
        live = {row["id"] for row in rows}
        for identity in self.rows.keys() - live:
            self.rows.pop(identity)[0].destroy()
        if not rows:
            if self.empty is None:
                self.empty = self.label(self.body, "No follow-ups here.", "Muted.TLabel")
            return
        if self.empty is not None:
            self.empty.destroy()
            self.empty = None
        previous = None
        for row in rows:
            found = self.rows.get(row["id"])
            if not found or found[1] != row:
                if found:
                    found[0].destroy()
                found = self.rows[row["id"]] = (self.card(row, view), row)
            box = found[0]
            if previous:
                box.pack(fill="x", after=previous, padx=self.theme.s(16), pady=self.theme.s(6))
            elif self.body.pack_slaves() and view != "Weekly review":
                box.pack(fill="x", before=self.body.pack_slaves()[0], padx=self.theme.s(16), pady=self.theme.s(6))
            else:
                box.pack(fill="x", padx=self.theme.s(16), pady=self.theme.s(6))
            previous = box

    def label(self, parent, text, style="TLabel"):
        label = WrapLabel(parent, text=text, style=style)
        label.pack(fill="x", anchor="w", pady=self.theme.s(3))
        return label

    def card(self, row, view):
        t = self.theme
        box = t.frame(self.body)
        self.label(box, row["question"], "Title.TLabel")
        if view == "Weekly review":
            status = self.ctl.followup_week_status(row)
            self.label(box, f"Planned {row['planned_day']} · {status}", "Muted.TLabel")
        else:
            self.label(box, f"{row['due_day']}  ·  {row['milestone'] or row['goal'] or 'Reminder'}", "Muted.TLabel")
        actions = []
        if row["goal_id"]:
            actions.append(("Open goal", lambda: self.app.show_page("goals", select=row["goal_id"])))
        if row["status"] == "open":
            actions.extend([
                ("Talk about it", lambda: self.talk(row)),
                ("Done", lambda: self.done(row)),
                ("Later", lambda: self.later(row)),
                ("Dismiss", lambda: self.apply(row, "dismiss")),
                ("Never ask about this", lambda: self.apply(row, "exclude")),
                ("Ask Dot…", self.dot),
            ])
            if row["goal_id"]:
                actions.append(("Link a progress note", lambda: self.link_note(row)))
            if row["origin"] == "automatic":
                actions.append(("Feedback…", lambda: self.feedback(row)))
        elif row["state"] in ("dismissed", "resolved"):
            actions.append(("Restore", lambda: self.apply(row, "restore")))
        if actions:
            self.button_row(box, actions)
        return box

    def button_row(self, parent, actions):
        holder = self.theme.frame(parent)
        holder.pack(fill="x")
        buttons = [ttk.Button(holder, text=name, command=fn) for name, fn in actions]
        flow_buttons(holder, buttons, gap=self.theme.s(5))

    def apply(self, row, action, **fields):
        try:
            self.ctl.change_followup(row, action, **fields)
        except ValueError as error:
            self.app.announce(str(error))
        self.refresh()

    def done(self, row):
        if row["milestone"]:
            criteria = f"\n\n{row['criteria']}" if row["criteria"] else ""
            if messagebox.askyesno("Confirm milestone", f"Mark “{row['milestone']}” complete?{criteria}",
                                   parent=self.app.root):
                self.apply(row, "met")
        else:
            self.apply(row, "resolve")

    def later(self, row):
        form_dialog(self.app, "Later", [("day", "New reminder date (YYYY-MM-DD)", "entry", row["due_day"], None)],
                    lambda v: self.ctl.change_followup(row, "later", day=v["day"]))
        self.refresh()

    def link_note(self, row):
        notes = {n["id"]: f"{n['entry_date']} · {n['note']} ({i})"
                 for i, n in enumerate(self.ctl.progress(row["goal_id"], limit=20), 1)
                 if n["origin"] != "model_inference"}
        if not notes:
            self.app.announce("Add an approved progress note in Goals first.")
            return
        form_dialog(self.app, "Use a progress note to answer this question",
                    [("note", "Approved note", "choice", next(iter(notes)), notes)],
                    lambda v: self.ctl.change_followup(row, "evidence", evidence_id=v["note"]))
        self.refresh()

    def talk(self, row):
        if self.ctl.current.mode != "formal":
            self.app.announce("Open a formal conversation to talk about this follow-up.")
            return
        form_dialog(self.app, "Talk about it",
                    [("report", "What would you like to bring to the conversation?", "text", "", None)],
                    lambda v: self._return_report(row, v["report"]), row["question"])

    def _return_report(self, row, text):
        if not text.strip():
            raise ValueError("Write a report, revised plan or deferral to bring back.")
        self.app.finish_visit(row["question"], text, {})

    def dot(self):
        created = []
        form_dialog(self.app, "Prepare a message for Dot", [
            ("task", "Task to schedule", "text", "", None),
            ("day", "Local date (YYYY-MM-DD)", "entry", clock.today().isoformat(), None),
            ("timing", "Time, duration and constraints", "entry", "", None),
        ], lambda v: created.append(self.ctl.prepare_followup_dot(v["task"], v["day"], v["timing"])),
            "You’ll review the draft in the conversation.")
        if created:
            self.app.conversation.refresh(keep_input=True)
            self.app.back_to_conversation()

    def choose_week(self):
        def save(values):
            self.week = date.fromisoformat(values["week"])
        form_dialog(self.app, "Choose week",
                    [("week", "A date in that week (YYYY-MM-DD)", "entry",
                      (self.week or clock.today()).isoformat(), None)], save)
        self.refresh()

    def schedule_goal(self, gid):
        form_dialog(self.app, "Set a goal check-in date",
                    [("day", "Check-in date (YYYY-MM-DD)", "entry",
                      self.ctl.goal_followup_day(gid) or clock.today().isoformat(), None)],
                    lambda v: self.ctl.schedule_goal_followup(gid, v["day"]),
                    "This date allows automatic follow-ups for this goal when enabled in For You settings.")

    def feedback(self, row):
        form_dialog(self.app, "Follow-up feedback",
                    [("rating", "How was this question?", "choice", "useful",
                      {"useful": "Useful", "timing": "Bad timing", "answered": "Already answered",
                       "never": "Don't ask again"})],
                    lambda values: self.ctl.proactive_feedback(values["rating"], row))
        self.refresh()

    def settings(self):
        def field(key, label, options):
            current = self.ctl.pref(key)
            var = tk.StringVar(value=options.get(current, next(iter(options.values()))))
            self.label(self.body, label)
            picker = ttk.Combobox(self.body, textvariable=var, values=list(options.values()), state="readonly")
            picker.pack(anchor="w")
            picker.bind("<<ComboboxSelected>>", lambda _event: self.ctl.set_pref(
                key, next(k for k, v in options.items() if v == var.get())))
        field("proactive_level", "Accountability", {"off": "Off", "low": "Low", "high": "High"})
        field("proactive_startup", "What's on today at startup", {"0": "Hide", "1": "Show"})
        field("proactive_automatic", "Follow up on active goals with a date", {"0": "Off", "1": "On"})
        field("proactive_private", "Startup question privacy", {"0": "Show question", "1": "Hide question text"})
        field("proactive_style", "Question style", {"gentle": "Gentle", "balanced": "Balanced",
                                                  "direct": "Direct", "analytical": "Analytical"})
        ttk.Button(self.body, text="Choose goals for automatic follow-ups…", command=self.choose_topics).pack(anchor="w")
        ttk.Button(self.body, text="Quiet hours…", command=self.quiet_hours).pack(anchor="w")
        ttk.Button(self.body, text="Open Settings", command=lambda: self.app.show_page("settings")).pack(anchor="w")

    def choose_topics(self):
        choices = [(g["id"], g["text"]) for g, _ in self.ctl.reminder_sources()]
        if not choices:
            self.app.announce("Open a saved chat with active goals to choose topics.")
            return
        form_dialog(self.app, "Goals for automatic follow-ups",
                    [("topics", "Allow follow-ups for these goals", "checks",
                      self.ctl.automatic_goal_topics(), choices)],
                    lambda v: self.ctl.set_automatic_goal_topics(v["topics"]))

    def quiet_hours(self):
        def save(values):
            hours = values["hours"].strip()
            start, separator, end = hours.partition("-")
            if hours and (not separator or not all(x.isascii() and x.isdigit() and len(x) <= 2 and int(x) < 24
                                                    for x in (start, end))):
                raise ValueError("Enter two local hours from 0 to 23, such as 22-8.")
            self.ctl.set_pref("quiet_hours", hours)
        form_dialog(self.app, "Quiet hours",
                    [("hours", "Local hours (for example, 22-8). Leave blank to clear.", "entry",
                      self.ctl.pref("quiet_hours"), None)], save)
