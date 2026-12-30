"""Fictional, in-memory v2 workflow previews. This module has no controller."""
from dataclasses import dataclass
from functools import partial
import tkinter as tk
from tkinter import ttk

from app.ui.theme import Theme
from app.ui.widgets import ScrollPage, WrapLabel, clear


@dataclass
class Visit:
    destination: str
    origin: str
    revision: int
    draft: str = ""
    view: str = ""
    result: str = ""


EXAMPLES = {
    "My Mind": ("Study habits", "A shorter start helped on two evenings. One evening had a deadline.",
                "Why do you remember this?", "Two entries dated Tuesday and Friday. Scope: evening study."),
    "People": ("Jordan", "Two notes use this name. One describes a study partner and one a coworker.",
               "Review namesakes", "Keep the two references separate until there is identifying evidence."),
    "Prediction Journal": ("Five-minute start", "I expect to open the editor on three of five evenings.",
                           "Compare with outcome", "Two starts recorded. Two evenings still have no report."),
    "Growth & version history": ("October and November", "Earlier starts persisted. The weekend change was reversed.",
                                 "Inspect revisions", "November removed the weekend target after one trial."),
    "Agent Inspector": ("A fictional reply", "Main agent • Standard • no tools • one permitted source.",
                        "Inspect purpose and source", "The selected Study note informed one reply. No records changed."),
    "Dot": ("Message for Dot", "Could you find a 20-minute slot Friday afternoon for a study review?",
            "Review message", "Fictional recipient: Dot • Friday afternoon • local time • Not sent yet."),
    "Notion": ("Daily stuff, Weekly stuff, Long Term stuff", "Three fictional views • read-only preview.",
               "Preview mapped fields", "Title and status are selected. One item appears in two views."),
    "Schedule Maxing": ("Disconnected", "Workload and freshness appear only after an approved connection.",
                        "Inspect fictional workload", "Tuesday • one open slot • example snapshot at 09:00."),
    "Personal Model": ("Correction", "An evening start helped once. The note infers a general preference.",
                       "Correct interpretation", "Limit to Tuesday's example and preserve the earlier revision."),
    "Goals and plans": ("Practice twice", "One of two milestones is confirmed.",
                        "Review a change", "Proposed milestone wording: open the practice sheet on Friday."),
}


class DesignPreviews:
    def __init__(self, root):
        self.root = root
        self.theme = t = Theme(root)
        self.origins = {"Monday evening": 1, "Tuesday morning": 1}
        self.active_origin = "Monday evening"
        self.visits = []
        self.handoffs = {}
        self.invitation = "open"
        self.rows = ["Tuesday · Tried a five-minute start."]
        self.follow_up = "open"
        self.drafts = {}
        self.variant = tk.StringVar(value="Populated")
        self.notice = tk.StringVar()
        self.field = None
        root.title("Reflection · Design previews")
        root.geometry("1000x720")
        t.paint(root, bg="background")
        header = t.frame(root, "panel")
        header.pack(fill="x")
        ttk.Label(header, text="Design previews · fictional data", style="Panel.Title.TLabel").pack(
            side="left", padx=t.s(16), pady=t.s(12))
        picker = ttk.Menubutton(header, text="Choose scenario", style="Menubutton.TMenubutton")
        picker.pack(side="right", padx=t.s(16))
        menu = t.menu(picker)
        picker.configure(menu=menu)
        for destination in ("Life Experiments", "Second Take", "For You", "Patterns", *EXAMPLES):
            menu.add_command(label=destination, command=partial(self.enter, destination))
        fixture = t.menu(menu)
        for origin in self.origins:
            fixture.add_command(label=f"Show {origin}", command=partial(self._switch_origin, origin))
        fixture.add_separator()
        fixture.add_command(label="Change the originating revision", command=partial(self._change_origin, False))
        fixture.add_command(label="Delete the originating example", command=partial(self._change_origin, True))
        menu.add_cascade(label="Fictional chat state", menu=fixture)
        states = ttk.Combobox(header, textvariable=self.variant, state="readonly", width=11,
                              values=("Populated", "Empty", "Pending", "Denied", "Stale", "Offline", "Partial"))
        states.pack(side="right")
        states.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.status = WrapLabel(root, textvariable=self.notice, style="Muted.TLabel")
        self.status.pack(side="bottom", fill="x", padx=t.s(24), pady=t.s(12))
        self.scroll = ScrollPage(root, t, max_width=t.s(720))
        self.scroll.outer.pack(fill="both", expand=True, padx=t.s(24))
        self.body = self.scroll.body
        root.bind("<Escape>", lambda e: self.leave())
        self.refresh()

    @property
    def visit(self):
        return self.visits[-1] if self.visits else None

    def _save_field(self):
        if self.field is not None:
            text = self.field.get("1.0", "end-1c")
            if self.visit:
                self.visit.draft = text
            else:
                self.drafts[self.active_origin] = text
            self.field = None

    def enter(self, destination):
        self._save_field()
        origin = self.visit.origin if self.visit else self.active_origin
        revision = self.visit.revision if self.visit else self.origins.get(origin, 0)
        self.visits.append(Visit(destination, origin, revision))
        self.notice.set("")
        self.refresh()
        self.scroll.to_top()

    def _switch_origin(self, origin):
        self._save_field()
        self.active_origin = origin
        self.notice.set(f"Active chat · {origin}")
        self.refresh()

    def _change_origin(self, delete):
        origin = self.visit.origin if self.visit else self.active_origin
        if delete:
            self.origins.pop(origin, None)
            self.handoffs.pop(origin, None)
        elif origin in self.origins:
            self.origins[origin] += 1
        self.notice.set("Origin deleted" if delete else "Origin revision changed")

    def leave(self, deliver=False):
        if not self.visit:
            return
        self._save_field()
        visit = self.visits.pop()
        self.notice.set("Returned without a result")
        if deliver and visit.result:
            if self.origins.get(visit.origin) != visit.revision:
                self.notice.set("The originating chat is missing or changed. No result was added.")
            elif self.visit:
                self.visit.result = visit.result
                self.notice.set("Result returned to the parent visit")
            else:
                self.handoffs[visit.origin] = visit.result
                self.notice.set(f"One removable result added to {visit.origin}")
        self.refresh()
        self.scroll.to_top()

    def _title(self, text):
        ttk.Label(self.body, text=text, style="Title.TLabel").pack(anchor="w", pady=(self.theme.s(12), self.theme.s(4)))

    def _para(self, text):
        WrapLabel(self.body, text=text).pack(fill="x", pady=(0, self.theme.s(6)))

    def _action(self, label, command, primary=False):
        ttk.Button(self.body, text=label, command=command, style="Accent.TButton" if primary else "Link.TButton").pack(
            anchor="w", pady=(0, self.theme.s(4)))

    def _edit(self, label, value):
        self._para(label)
        self.field = tk.Text(self.body, height=3, wrap="word", font=self.theme.fonts["body"], highlightthickness=1)
        self.theme.paint(self.field, bg="background", fg="text", insertbackground="text",
                         highlightbackground="border", highlightcolor="focus")
        self.field.insert("1.0", value)
        self.field.pack(fill="x", pady=(0, self.theme.s(8)))

    def refresh(self):
        self._save_field()
        clear(self.body)
        if not self.visit:
            self._chat()
            return
        self._action("← Back", self.leave)
        name = self.visit.destination
        self._title(name)
        state = self.variant.get()
        if state != "Populated":
            messages = {"Empty": "There are no example records here yet.", "Pending": "The example is awaiting review.",
                        "Denied": "The example permission was declined.", "Stale": "The source revision has changed.",
                        "Offline": "The fictional service is offline.", "Partial": "One example is ready. One is missing."}
            self._para(messages[state])
            if state != "Partial":
                self._action("Show populated example", self._populate, True)
                return
        if name == "Life Experiments":
            self._experiment()
        elif name == "Second Take":
            self._practice()
        elif name == "For You":
            self._followup()
        elif name == "Patterns":
            self._para("A shorter start may help on quiet evenings. Three examples, one exception.")
            self._action("Open Second Take", partial(self.enter, "Second Take"), True)
            self._action("Open Life Experiments", partial(self.enter, "Life Experiments"))
        else:
            title, description, action, result = EXAMPLES[name]
            self._para(f"{title}\n{description}")
            self._action(action, partial(self._result, result), True)
        if self.visit.result:
            self._para(self.visit.result)
            self._action("Return with result", partial(self.leave, True), True)
        self._action("Return without result", self.leave)

    def _populate(self):
        self.variant.set("Populated")
        self.refresh()

    def _result(self, text):
        self.visit.result = text
        self.refresh()

    def _chat(self):
        self._title(self.active_origin)
        if self.active_origin not in self.origins:
            self._para("This fictional chat was deleted.")
            return
        self._para("You · I opened the practice sheet for five minutes.")
        self._edit("Draft", self.drafts.get(self.active_origin, "I want to see what helped me start."))
        if self.invitation == "open":
            self._para("Would you like to compare five-minute starts in a small experiment?")
            self._action("Accept experiment", self._accept, True)
            self._action("Dismiss invitation", self._dismiss)
        elif self.invitation == "accepted":
            self._action("Added to Experiments · Open", partial(self.enter, "Life Experiments"), True)
        if self.active_origin in self.handoffs:
            self._para(f"Result · {self.handoffs[self.active_origin]}")
            self._action("Remove result", self._remove_handoff)
        self._action("Open Patterns", partial(self.enter, "Patterns"))

    def _accept(self):
        if self.invitation == "open":
            self.invitation = "accepted"
            self.refresh()

    def _dismiss(self):
        self.invitation = "dismissed"
        self.refresh()

    def _remove_handoff(self):
        self.handoffs.pop(self.active_origin, None)
        self.refresh()

    def _experiment(self):
        self._para("What helps me get started? · Five-minute starts")
        covered = min(5, len(self.rows))
        self._para(f"{covered} of 5 attempts recorded")
        for row in self.rows:
            self._para(row)
        if self.visit.view == "finish":
            self._edit("What did you notice? (optional)", self.visit.draft)
            self._action("Finish without a summary", self._finish_experiment, True)
            self._action("Keep experimenting", partial(self._view, ""), False)
        elif self.visit.view != "completed":
            self._action("Record a fictional attempt", self._record, True)
            self._action("Finish experiment…", partial(self._view, "finish"))

    def _record(self):
        if len(self.rows) < 5:
            self.rows.append(f"Attempt {len(self.rows) + 1} · Opened the practice sheet.")
        self.refresh()

    def _finish_experiment(self):
        self._save_field()
        self.visit.view = "completed"
        self._result(f"Experiment finished after {len(self.rows)} of 5 attempts. {self.visit.draft}".strip())

    def _view(self, value):
        self.visit.view = value
        self.refresh()

    def _practice(self):
        self._para("Simulation · Agree on a smaller first delivery")
        if self.visit.view == "mirror":
            self._para("Simulated self · Two fictional excerpts support a preference for short starts.")
            self._edit("That doesn't sound like me", self.visit.draft)
            self._action("Resume with correction", partial(self._view, "playing"), True)
            self._action("Restart", partial(self._view, ""))
        else:
            self._para("Supervisor · Simulated: Which part could wait until Friday?")
            self._edit("Your response", self.visit.draft)
            self._action("Pause" if self.visit.view != "paused" else "Resume",
                         partial(self._view, "paused" if self.visit.view != "paused" else "playing"))
            self._action("Talk to a version of me", partial(self._view, "mirror"))
            self._action("Finish practice", partial(self._result, "One thing to carry forward: name the first delivery."),
                         True)

    def _followup(self):
        if self.follow_up == "open":
            self._para("You planned to test the narrow layout yesterday. How did it go?")
            self._action("Review Done", partial(self._view, "done"), True)
            self._action("Later", partial(self._resolve, "Deferred until Friday"))
            self._action("Dismiss", partial(self._resolve, "Dismissed"))
            if self.visit.view == "done":
                self._para("Confirm checkmark on the narrow-layout milestone.")
                self._action("Confirm checkmark", partial(self._resolve, "Milestone confirmed"), True)
        else:
            self._para("Recently resolved · " + self.follow_up)
            self._action("Undo", partial(self._resolve, "open"))

    def _resolve(self, value):
        self.follow_up = value
        self.visit.view = ""
        self.refresh()
