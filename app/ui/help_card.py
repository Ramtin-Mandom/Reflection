"""The immediate-help text, together with what the user wrote for hard moments. Works with no provider and no network,
and is shared by the conversation, the Mental State page and the review dialogs."""
import tkinter as tk
from tkinter import ttk

from app import safety
from app.ui.widgets import WrapLabel, clear

PLAN_LINES = 5       # the user's own notes scroll beyond this, so the card always fits the window


class HelpPanel:
    """A bordered panel. `fill()` rebuilds it, so it always shows the current support notes."""

    def __init__(self, parent, app, on_close=None):
        self.app, self.on_close = app, on_close
        t = self.theme = app.theme
        self.frame = t.frame(parent, "panel", highlightthickness=2)
        t.paint(self.frame, highlightbackground="accent", highlightcolor="accent")
        self.fill()

    def fill(self):
        t, f = self.theme, self.frame
        clear(f)
        ttk.Label(f, text=safety.HELP_TITLE, style="Panel.Heading.TLabel").pack(
            anchor="w", padx=t.s(16), pady=(t.s(14), t.s(6)))
        WrapLabel(f, text=safety.HELP_TEXT, style="Panel.TLabel").pack(fill="x", padx=t.s(16))
        plan = self.app.ctl.support_plan()
        for key, title in (("steps", "What helps me"), ("contacts", "People I can reach")):
            if not plan[key]:
                continue
            ttk.Label(f, text=title, style="Panel.Heading.TLabel").pack(anchor="w", padx=t.s(16),
                                                                       pady=(t.s(10), t.s(2)))
            lines = plan[key].count("\n") + 1 + len(plan[key]) // 60
            box = tk.Text(f, height=min(lines, PLAN_LINES), wrap="word", relief="flat", bd=0, highlightthickness=0,
                          font=t.fonts["body"], cursor="arrow")
            t.paint(box, bg="panel", fg="text")
            box.insert("1.0", plan[key])
            box.configure(state="disabled")
            box.pack(fill="x", padx=t.s(16))
        if self.on_close:
            ttk.Button(f, text="Close help", command=self.on_close).pack(anchor="e", padx=t.s(16), pady=t.s(12))
        else:
            t.frame(f, "panel", height=t.s(12)).pack()
