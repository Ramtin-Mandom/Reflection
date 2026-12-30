"""Small desktop forms that share the full workspaces' controller intents."""
from functools import partial
import sqlite3
import tkinter as tk
from tkinter import ttk

from app import clock, mental_repo
from app.ui.widgets import ScrollPage, WrapLabel


def _form(app, title, button, save):
    t = app.theme
    sheet = app.show_sheet(title)
    footer = t.frame(sheet, "panel")
    footer.pack(side="bottom", fill="x", padx=t.s(16), pady=t.s(12))
    message = WrapLabel(footer, style="Panel.Muted.TLabel")
    message.pack(fill="x", pady=(0, t.s(6)))
    ttk.Button(footer, text=button, style="Accent.TButton", command=lambda: save(message)).pack(anchor="e")
    scroll = ScrollPage(sheet, t, role="panel", max_width=t.s(520))
    scroll.outer.pack(fill="both", expand=True, padx=t.s(16))
    return scroll.body


def _words(app, parent, label):
    t = app.theme
    ttk.Label(parent, text=label, style="Panel.TLabel").pack(anchor="w", pady=(t.s(12), t.s(4)))
    field = tk.Text(parent, height=3, wrap="word", font=t.fonts["body"], highlightthickness=1, bd=0)
    t.paint(field, bg="background", fg="text", insertbackground="text", highlightbackground="border",
            highlightcolor="focus", selectbackground="accent", selectforeground="background")
    field.pack(fill="x")
    field.bind("<Tab>", lambda e: (field.tk_focusNext().focus_set(), "break")[1])
    field.bind("<Shift-Tab>", lambda e: (field.tk_focusPrev().focus_set(), "break")[1])
    return field


def check_in(app):
    ctl, t = app.ctl, app.theme
    feelings = {}

    def fields():
        now = clock.now()
        return {"day": now.date().isoformat(), "time": now.strftime("%H:%M"),
                "emotions": [(name, None) for name, var in feelings.items() if var.get()],
                "words": words.get("1.0", "end-1c")}

    def save(message):
        values = fields()
        danger = ctl.check_in_danger(values)
        try:
            ctl.add_check_in(**values)
        except ValueError as error:
            message.configure(text=str(error))
            if danger:
                ttk.Button(body, text="Open Help in Mental State",
                           command=lambda: app.show_page("mental", quick=values, open_help=True)).pack(anchor="w")
            return
        app.close_sheet()
        if danger:
            app.conversation.show_help()
        app.announce("Check-in saved on this computer")

    body = _form(app, "Check in", "Save check-in", save)
    words = _words(app, body, "Words (optional)")

    def advanced():
        values = fields()
        if app.mode == "compact":
            app.open_in_standard("mental", quick=values)
        else:
            app.show_page("mental", quick=values)

    label = "Open Mental State in Standard" if app.mode == "compact" else "Open Mental State"
    ttk.Button(body, text=label, style="Panel.Link.TButton", command=advanced).pack(
        anchor="w", pady=(t.s(8), t.s(12)))
    grid = t.frame(body, "panel")
    grid.pack(fill="x", before=body.winfo_children()[0])
    for index, name in enumerate(mental_repo.EMOTIONS):
        feelings[name] = tk.BooleanVar(master=grid)
        ttk.Checkbutton(grid, text=name, variable=feelings[name], style="Panel.TCheckbutton").grid(
            row=index // 2, column=index % 2, sticky="w", padx=(0, t.s(8)), pady=t.s(2))


def record_progress(app):
    ctl, t = app.ctl, app.theme
    goals = ctl.goals(include_closed=False)
    if not goals:
        sheet = app.show_sheet("Record progress")
        WrapLabel(sheet, text="Choose a goal before adding a note.", style="Panel.TLabel").pack(
            fill="x", padx=t.s(16))
        command = partial(app.open_in_standard if app.mode == "compact" else app.show_page, "goals")
        ttk.Button(sheet, text="Open Goals", style="Accent.TButton", command=command).pack(
            anchor="w", padx=t.s(16), pady=t.s(12))
        return
    titles = [f"{i + 1}. {g['text']}" for i, g in enumerate(goals)]
    in_view = ctl.goals_in_view()
    chosen = in_view[0]["id"] if in_view else None
    index = next((i for i, goal in enumerate(goals) if goal["id"] == chosen), 0)

    def save(message):
        i = target.current()
        if i < 0:
            message.configure(text="Choose a goal.")
            return
        if not ctl.goal(goals[i]["id"]):
            message.configure(text="This goal is no longer available. Choose another goal.")
            return
        try:
            ctl.record_progress(goals[i]["id"], "progress", words.get("1.0", "end-1c"), clock.today().isoformat())
        except ValueError as error:
            message.configure(text=str(error))
            return
        except sqlite3.Error:
            message.configure(text="Progress could not be saved. Try again.")
            return
        app.close_sheet()
        app.refresh_progress()
        app.announce("Progress saved")

    body = _form(app, "Record progress", "Save to this device" if ctl.current.persistence == "session_only"
                 else "Save progress", save)
    WrapLabel(body, text="This note is saved to the selected goal.", style="Panel.Muted.TLabel").pack(fill="x")
    ttk.Label(body, text="Goal", style="Panel.TLabel").pack(anchor="w", pady=(t.s(8), t.s(4)))
    target = ttk.Combobox(body, values=titles, state="readonly", width=1)
    target.current(index)
    target.pack(fill="x")
    words = _words(app, body, "Progress note")
    words.focus_set()
