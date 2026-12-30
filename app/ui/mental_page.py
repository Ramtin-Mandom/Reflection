"""Mental State: quick check-ins and their timeline. Everything on this page is local and works offline."""
import tkinter as tk
from datetime import date, timedelta
from tkinter import filedialog, messagebox, ttk

from app import clock, mental_repo
from app.ui.help_card import HelpPanel
from app.ui.planning_pages import _Page
from app.ui.widgets import WrapLabel, clear

COLUMNS = 4                      # feelings per row
WINDOWS = (("day", "Day"), ("week", "Week"), ("month", "Month"), ("custom", "Custom"))
SAFETY_WHEN = (("", "Not sure"), ("now", "Now"), ("past", "In the past"))
SAFETY_ABOUT = (("me", "Me"), ("someone_else", "Someone else"))
ABOUT = ("Write down how you feel whenever you like. Opposite feelings on one day can both be true; each entry stays as "
         "you wrote it, and a day without one simply stays blank. Entries are kept on this computer. Nobody monitors "
         "them, and the app can't reliably tell when something is an emergency.")


class MentalStatePage(_Page):
    title = "Mental State"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        t = self.theme
        self.window = "week"
        self.anchor = clock.today().isoformat()
        self.custom = None                    # (start, end) once the user asked for a range
        self.editing = None                   # the entry open in the form
        pad = {"padx": t.s(24)}
        top = t.frame(self.body)
        top.pack(fill="x", pady=(t.s(12), 0), **pad)
        ttk.Button(top, text="Help", style="Link.TButton", command=self.toggle_help).pack(side="right", anchor="n")
        WrapLabel(top, text=ABOUT, style="Muted.TLabel").pack(side="left", fill="x", expand=True)
        self.help_slot = t.frame(self.body)
        self.help_slot.pack(fill="x", **pad)
        self.help = HelpPanel(self.help_slot, app, on_close=self.hide_help)
        self._build_form(pad)
        self._build_timeline(pad)
        self._build_support(pad)
        self._build_privacy(pad)

    # ================================================================ help
    def toggle_help(self):
        (self.hide_help if self.help.frame.winfo_manager() else self.show_help)()

    def show_help(self):
        self.help.fill()
        self.help.frame.pack(fill="x", pady=(t := self.theme.s(10), t))
        self.scroll.to_top()

    def hide_help(self):
        self.help.frame.pack_forget()
        self.help_slot.configure(height=1)    # an emptied frame keeps its old height otherwise

    # ================================================================ the check-in form
    def _build_form(self, pad):
        t = self.theme
        card = t.frame(self.body, "panel")
        card.pack(fill="x", pady=(t.s(12), t.s(8)), **pad)
        form = t.frame(card, "panel")
        form.pack(fill="x", padx=t.s(14), pady=t.s(12))
        self.form_title = ttk.Label(form, style="Panel.Heading.TLabel")
        self.form_title.pack(anchor="w")
        self.feelings = {}
        self.grid = t.frame(form, "panel")
        self.grid.pack(fill="x", pady=(t.s(6), 0))
        for i, name in enumerate(mental_repo.EMOTIONS):
            var = tk.BooleanVar()
            ttk.Checkbutton(self.grid, text=name, variable=var, style="Panel.TCheckbutton",
                            command=self._show_intensity).grid(row=i // COLUMNS, column=i % COLUMNS, sticky="w",
                                                               padx=(0, t.s(10)), pady=t.s(1))
            self.feelings[name] = var
        row = t.frame(form, "panel")
        row.pack(fill="x", pady=(t.s(6), 0))
        ttk.Label(row, text="Another feeling", style="Panel.Muted.TLabel").pack(side="left")
        self.other = ttk.Entry(row, width=20, font=t.fonts["label"])
        self.other.pack(side="left", padx=(t.s(8), 0))
        self.other.bind("<FocusOut>", lambda e: self._show_intensity())
        self.intensity_box = t.frame(form, "panel")
        self.intensity_box.pack(fill="x")
        self.intensity = {}                   # feeling -> StringVar, only for the chosen ones
        ttk.Label(form, text="In your words (optional)", style="Panel.Muted.TLabel").pack(anchor="w",
                                                                                          pady=(t.s(8), 0))
        self.words = self._text(form, "", height=3)
        self.words.pack(fill="x")
        row = t.frame(form, "panel")
        row.pack(fill="x", pady=(t.s(8), 0))
        self.day, self.time, self.end_day = (self._entry(row, label, width) for label, width in (
            ("Date", 11), ("Time (optional)", 6), ("Until (optional)", 11)))
        self.more_btn = ttk.Button(form, text="Add more detail", style="Panel.Link.TButton", command=self.toggle_more)
        self.more_btn.pack(anchor="w", pady=(t.s(4), 0))
        self.more = t.frame(form, "panel")
        self._build_more()
        self.actions = t.frame(form, "panel")
        self.actions.pack(fill="x", pady=(t.s(8), 0))
        self.save_btn = ttk.Button(self.actions, text="Save check-in", style="Accent.TButton", command=self.save)
        self.save_btn.pack(side="left")
        self.cancel_btn = ttk.Button(self.actions, text="Cancel", command=self._finish_form)
        self.form_message = WrapLabel(self.actions, style="Panel.TLabel")
        self.form_message.pack(side="right", fill="x", expand=True, padx=(t.s(12), 0))
        self._quick_active = False
        self._parked_forms = []
        self.reset_form()

    def _entry(self, row, label, width):
        t = self.theme
        ttk.Label(row, text=label, style="Panel.Muted.TLabel").pack(side="left")
        e = ttk.Entry(row, width=width, font=t.fonts["label"])
        e.pack(side="left", padx=(t.s(6), t.s(12)))
        return e

    def _build_more(self):
        t, more = self.theme, self.more
        row = t.frame(more, "panel")
        row.pack(fill="x")
        self.ratings = {}
        for name in mental_repo.RATINGS:
            ttk.Label(row, text=name.capitalize(), style="Panel.Muted.TLabel").pack(side="left")
            self.ratings[name] = self._scale(row)
        ttk.Label(row, text="1 is low, 5 is high", style="Panel.Muted.TLabel").pack(side="left")
        self.support = self._line(more, "Support I'd like")
        self.links = {kind: self._line(more, label) for kind, label in mental_repo.LINK_KINDS}
        ttk.Label(more, text="A safety concern, only if you want it on record", style="Panel.Heading.TLabel").pack(
            anchor="w", pady=(t.s(10), 0))
        WrapLabel(more, style="Panel.Muted.TLabel", text=(
            "Kept with this entry on this computer. It is never shared with an agent and no score is made from it."
        )).pack(fill="x")
        self.safety = ttk.Entry(more, font=t.fonts["label"])
        self.safety.pack(fill="x", pady=(t.s(2), 0))
        self.safety_when, self.safety_about = tk.StringVar(value=""), tk.StringVar(value="me")
        for var, label, options in ((self.safety_when, "When", SAFETY_WHEN), (self.safety_about, "About", SAFETY_ABOUT)):
            row = t.frame(more, "panel")
            row.pack(fill="x", pady=(t.s(2), 0))
            ttk.Label(row, text=label, style="Panel.Muted.TLabel", width=8).pack(side="left")
            for value, text in options:
                ttk.Radiobutton(row, text=text, value=value, variable=var, style="Panel.TRadiobutton").pack(
                    side="left", padx=(0, t.s(10)))

    def _scale(self, row, var=None):
        t = self.theme
        var = var or tk.StringVar()
        ttk.Combobox(row, values=["", "1", "2", "3", "4", "5"], width=2, state="readonly", textvariable=var,
                     font=t.fonts["label"]).pack(side="left", padx=(t.s(6), t.s(12)))
        return var

    def _line(self, parent, label):
        t = self.theme
        ttk.Label(parent, text=label, style="Panel.Muted.TLabel").pack(anchor="w", pady=(t.s(6), 0))
        e = ttk.Entry(parent, font=t.fonts["label"])
        e.pack(fill="x")
        return e

    def toggle_more(self, show=None):
        show = not self.more.winfo_manager() if show is None else show
        if show:
            self.more.pack(fill="x", before=self.actions, pady=(self.theme.s(4), 0))
        else:
            self.more.pack_forget()
        self.more_btn.configure(text="Less detail" if show else "Add more detail")

    def _chosen(self):
        names = [n for n, v in self.feelings.items() if v.get()]
        other = self.other.get().strip()
        return names + ([other] if other and other.lower() not in {n.lower() for n in names} else [])

    def _show_intensity(self):
        """An optional strength for each chosen feeling. Not choosing one leaves it unknown."""
        t = self.theme
        self.intensity = {n: self.intensity.get(n) or tk.StringVar() for n in self._chosen()}
        clear(self.intensity_box)
        self.intensity_box.configure(height=1)
        if not self.intensity:
            return
        ttk.Label(self.intensity_box, text="How strong, 1 to 5 (optional)", style="Panel.Muted.TLabel").pack(
            anchor="w", pady=(t.s(6), 0))
        grid = t.frame(self.intensity_box, "panel")
        grid.pack(fill="x")
        for i, (name, var) in enumerate(self.intensity.items()):
            cell = t.frame(grid, "panel")
            cell.grid(row=i // COLUMNS, column=i % COLUMNS, sticky="w", pady=t.s(1))
            ttk.Label(cell, text=name, style="Panel.TLabel").pack(side="left")
            self._scale(cell, var)

    def fields(self):
        self._show_intensity()
        undated = self.editing and self.editing["day"] is None and not self.day.get().strip()       # still not known
        return {"day": mental_repo.UNKNOWN if undated else self.day.get(), "time": self.time.get(), "end_day": self.end_day.get().strip(),
                "emotions": [(n, v.get()) for n, v in self.intensity.items()],
                "words": self.words.get("1.0", "end-1c"), **{r: v.get() for r, v in self.ratings.items()},
                "support": self.support.get(), "links": [(k, e.get()) for k, e in self.links.items()],
                "safety_text": self.safety.get(), "safety_when": self.safety_when.get() or "unclear",
                "safety_about": self.safety_about.get()}

    def _blank(self):
        f = self.fields()
        return not (self.editing or f["emotions"] or f["words"].strip() or f["support"].strip() or f["safety_text"].strip()
                    or f["end_day"] or any(f[r] for r in mental_repo.RATINGS) or any(x.strip() for _, x in f["links"]))

    def reset_form(self, entry=None):
        """Clears the form for a new check-in, or fills it with an entry to edit."""
        now = clock.now()
        e = entry or {"day": now.date().isoformat(), "time": now.strftime("%H:%M"), "end_day": "", "emotions": [],
                      "words": "", "support": "", "links": [], "safety_text": "", "safety_when": "",
                      "safety_about": "me", **{r: None for r in mental_repo.RATINGS}}
        self.editing = entry
        felt = dict(e["emotions"])
        for name, var in self.feelings.items():
            var.set(name in felt)
        links = {}
        for kind, text in e["links"]:
            links[kind] = f"{links[kind]}; {text}" if kind in links else text
        others = [n for n in felt if n not in self.feelings]
        for widget, value in ((self.other, others[0] if others else ""), (self.day, e["day"]), (self.time, e["time"]),
                              (self.end_day, e["end_day"]), (self.support, e["support"]),
                              (self.safety, e["safety_text"]), *((w, links.get(k)) for k, w in self.links.items())):
            widget.delete(0, "end")
            widget.insert(0, value or "")
        self.words.delete("1.0", "end")
        self.words.insert("1.0", e["words"])
        for r, var in self.ratings.items():
            var.set(e[r] or "")
        self.safety_when.set("" if e["safety_when"] == "unclear" else e["safety_when"])
        self.safety_about.set(e["safety_about"] or "me")
        self.intensity = {n: tk.StringVar(value=i or "") for n, i in felt.items()}
        self._show_intensity()
        self.toggle_more(bool(entry and (e["support"] or e["links"] or e["safety_text"]
                                         or any(e[r] for r in mental_repo.RATINGS))))
        self.form_title.configure(text="Edit this entry" if entry else "How are you feeling?")
        self.save_btn.configure(text="Save changes" if entry else "Save check-in")
        if entry:
            self.cancel_btn.pack(side="left", padx=(self.theme.s(8), 0))
        else:
            self.cancel_btn.pack_forget()
        self.form_message.configure(text="")

    def save(self):
        fields = self.fields()
        if self.ctl.check_in_danger(fields):      # first, whether or not the entry can be saved
            self.show_help()
        try:
            if self.editing:
                self.ctl.update_check_in(self.editing["id"], expected_version=self.editing["version"], **fields)
            else:
                self.ctl.add_check_in(**fields)
        except (ValueError, mental_repo.Conflict) as e:
            self.form_message.configure(text=f"Not saved: {e}")
            return
        said = "Changes saved" if self.editing else "Saved on this computer"
        self._finish_form()
        self.form_message.configure(text=said)
        self.show_timeline()

    def _finish_form(self):
        if self._quick_active and self._parked_forms:
            editing, saved, expanded, was_quick = self._parked_forms.pop()
            self.reset_form(saved)
            self.editing = editing
            self._quick_active = was_quick
            self.toggle_more(expanded)
            self.form_title.configure(text="Edit this entry" if editing else "How are you feeling?")
            self.save_btn.configure(text="Save changes" if editing else "Save check-in")
            if not editing and not was_quick:
                self.cancel_btn.pack_forget()
        else:
            self._quick_active = False
            self.reset_form()

    def _open_quick_form(self, quick):
        if not self._blank():
            fields = self.fields()
            if fields["day"] == mental_repo.UNKNOWN:
                fields["day"] = None
            self._parked_forms.append((self.editing, fields, bool(self.more.winfo_manager()), self._quick_active))
        self.reset_form()
        self._quick_active = True
        for entry, key in ((self.day, "day"), (self.time, "time")):
            entry.delete(0, "end")
            entry.insert(0, quick[key])
        for name, _ in quick["emotions"]:
            if name in self.feelings:
                self.feelings[name].set(True)
        self.words.insert("1.0", quick["words"])
        self._show_intensity()
        self.cancel_btn.pack(side="left", padx=(self.theme.s(8), 0))

    # ================================================================ the timeline
    def _build_timeline(self, pad):
        t = self.theme
        ttk.Label(self.body, text="Timeline", style="Heading.TLabel").pack(anchor="w", pady=(t.s(12), t.s(4)), **pad)
        row = t.frame(self.body)
        row.pack(fill="x", **pad)
        self.window_var = tk.StringVar(value=self.window)
        for value, label in WINDOWS:
            ttk.Radiobutton(row, text=label, value=value, variable=self.window_var, command=self._window_changed).pack(
                side="left", padx=(0, t.s(10)))
        self.next_btn = ttk.Button(row, text="Later →", style="Link.TButton", command=lambda: self._move(1))
        self.next_btn.pack(side="right")
        self.prev_btn = ttk.Button(row, text="← Earlier", style="Link.TButton", command=lambda: self._move(-1))
        self.prev_btn.pack(side="right")
        self.custom_row = t.frame(self.body)
        ttk.Label(self.custom_row, text="From", style="Muted.TLabel").pack(side="left")
        self.start = ttk.Entry(self.custom_row, width=11, font=t.fonts["label"])
        self.start.pack(side="left", padx=(t.s(6), t.s(12)))
        ttk.Label(self.custom_row, text="to", style="Muted.TLabel").pack(side="left")
        self.end = ttk.Entry(self.custom_row, width=11, font=t.fonts["label"])
        self.end.pack(side="left", padx=(t.s(6), t.s(12)))
        ttk.Button(self.custom_row, text="Show", command=self._custom_range).pack(side="left")
        for e in (self.start, self.end):
            e.bind("<Return>", lambda _e: self._custom_range())
        self.range_lbl = WrapLabel(self.body, style="Muted.TLabel")
        self.range_lbl.pack(fill="x", pady=(t.s(6), 0), **pad)
        self.list = t.frame(self.body)
        self.list.pack(fill="x", **pad)
        self.undated = t.frame(self.body)
        self.undated.pack(fill="x", **pad)

    def _range(self):
        """The days shown. Days that haven't happened yet are left out."""
        today = clock.today().isoformat()
        start, end = self.custom if self.window == "custom" else mental_repo.window(self.window, self.anchor)
        return start, max(start, min(end, today))

    def _window_changed(self):
        start, end = self._range()
        self.window = self.window_var.get()
        if self.window == "custom":
            self.custom = (start, end)
            for e, value in ((self.start, start), (self.end, end)):
                e.delete(0, "end")
                e.insert(0, value)
            self.custom_row.pack(fill="x", padx=self.theme.s(24), pady=(self.theme.s(6), 0), before=self.range_lbl)
        else:
            self.custom_row.pack_forget()
        self.show_timeline()

    def _custom_range(self):
        old, self.custom = self.custom, (self.start.get().strip(), self.end.get().strip())
        try:
            self.ctl.mental_timeline(*self.custom)
        except ValueError as e:
            self.custom = old
            self.range_lbl.configure(text=str(e))
            return
        self.show_timeline()

    def _move(self, step):
        start, end = mental_repo.window(self.window, self.anchor)
        day = date.fromisoformat(end) + timedelta(days=1) if step > 0 else date.fromisoformat(start) - timedelta(days=1)
        self.anchor = min(day, clock.today()).isoformat()
        self.show_timeline()

    def show_timeline(self):
        t = self.theme
        start, end = self._range()
        days = self.ctl.mental_timeline(start, end)
        n = mental_repo.counts(days)
        span = mental_repo.day_text(start) + (f" to {mental_repo.day_text(end)}" if end != start else "")
        self.range_lbl.configure(text=(
            f"{span}. {n['entries']} entr{'y' if n['entries'] == 1 else 'ies'} on {n['days']} of {n['of']} "
            f"day{'s' if n['of'] != 1 else ''}. A day without an entry is unknown."))
        custom, today = self.window == "custom", clock.today().isoformat()
        self.prev_btn.state(["disabled" if custom else "!disabled"])
        self.next_btn.state(["disabled" if custom or end >= today else "!disabled"])
        clear(self.list)
        self.list.configure(height=1)
        blank = []
        for day, found in [*days, (None, None)]:
            if day and not found:
                blank.append(day)
                continue
            if blank:                             # one quiet line for a run of days with nothing written
                text = mental_repo.day_text(blank[0]) + (f" to {mental_repo.day_text(blank[-1])}" if blank[1:] else "")
                ttk.Label(self.list, text=f"{text} · no entry", style="Muted.TLabel").pack(anchor="w", pady=t.s(4))
                blank = []
            if day:
                ttk.Label(self.list, text=mental_repo.day_text(day), style="Heading.TLabel").pack(
                    anchor="w", pady=(t.s(8), 0))
                for e in found:
                    self._entry_card(e)

        self._show_undated()

    def _show_undated(self):
        """Below the timeline, whatever period it shows: these belong to none until they get a date."""
        clear(self.undated)
        self.undated.configure(height=1)
        found = self.ctl.undated_check_ins()
        if not found:
            return
        ttk.Label(self.undated, text="Without a date", style="Heading.TLabel").pack(anchor="w", pady=(self.theme.s(16), 0))
        WrapLabel(self.undated, style="Muted.TLabel", text=(
            "You wrote about these feelings without saying when. They count for no day and are never shared. Edit an entry to "
            "add its date.")).pack(fill="x")
        for e in found:
            self._entry_card(e, self.undated)

    def _entry_card(self, e, parent=None):
        t = self.theme
        card = t.frame(parent or self.list, highlightthickness=1)
        t.paint(card, highlightbackground="border")
        card.pack(fill="x", pady=t.s(3))
        head = t.frame(card)
        head.pack(fill="x", padx=t.s(10), pady=(t.s(4), 0))
        when = mental_repo.when_text(e) if e["end_day"] or not e["day"] else mental_repo.time_text(e) or "No time given"
        notes = [when, {"session_feeling": "chosen for a session", "conversation": "from a session"}.get(e["source"], ""),
                 "" if e["status"] == "confirmed" else "not confirmed"]
        ttk.Label(head, text=" · ".join(x for x in notes if x), style="Muted.TLabel").pack(side="left")
        ttk.Button(head, text="Delete", style="Link.TButton", command=lambda: self._delete(e)).pack(side="right")
        ttk.Button(head, text="Edit", style="Link.TButton", command=lambda: self._edit(e["id"])).pack(side="right")
        if e["status"] != "confirmed":
            ttk.Button(head, text="Confirm", style="Link.TButton", command=lambda: self._confirm(e)).pack(side="right")
        lines = mental_repo.describe(e)
        if e["safety_text"]:
            when = {"now": "now", "past": "in the past"}.get(e["safety_when"], "time not clear")
            who = "someone else" if e["safety_about"] == "someone_else" else "me"
            lines.append(f"Safety concern ({when}, about {who}; never shared): {e['safety_text']}")
        for line in lines:
            WrapLabel(card, text=line).pack(fill="x", padx=t.s(10))
        t.frame(card, height=t.s(8)).pack()

    def _confirm(self, e):
        self.ctl.confirm_check_in(e["id"])
        self.show_timeline()

    def _edit(self, entry_id):
        entry = self.ctl.check_in(entry_id)
        if entry is None:
            self.show_timeline()
            return
        if not self._blank() and not messagebox.askyesno(
                "Unsaved check-in", "The form above has something you haven't saved. Replace it?", parent=self.frame):
            return
        self.reset_form(entry)
        self.scroll.to_top()
        self.words.focus_set()

    def _delete(self, e):
        if not messagebox.askyesno("Delete entry", f"Delete {'the entry from ' + mental_repo.when_text(e) if e['day'] else 'this entry without a date'}? This can't be "
                                   "undone. Exports and earlier backups are not affected.", parent=self.frame):
            return
        self.ctl.delete_check_in(e["id"])
        if self.editing and self.editing["id"] == e["id"]:
            self.reset_form()
        self.show_timeline()

    # ================================================================ support notes, sharing and export
    def _build_support(self, pad):
        t = self.theme
        ttk.Label(self.body, text="My plan for hard moments", style="Heading.TLabel").pack(anchor="w",
                                                                                         pady=(t.s(20), 0), **pad)
        WrapLabel(self.body, style="Muted.TLabel", text=(
            "Shown with Help, also offline. The app never contacts anyone and never sends this anywhere.")).pack(
            fill="x", **pad)
        plan = self.shown_plan = self.ctl.support_plan()
        self.plan = {}
        for key, label in (("steps", "What helps me"), ("contacts", "People I can reach, with their numbers")):
            ttk.Label(self.body, text=label, style="Muted.TLabel").pack(anchor="w", pady=(t.s(6), 0), **pad)
            self.plan[key] = self._text(self.body, plan[key], height=3)
            self.plan[key].pack(fill="x", **pad)
        row = t.frame(self.body)
        row.pack(fill="x", pady=(t.s(8), 0), **pad)
        ttk.Button(row, text="Save plan", command=self._save_plan).pack(side="left")
        self.plan_message = ttk.Label(row, style="Muted.TLabel")
        self.plan_message.pack(side="left", padx=(t.s(10), 0))

    def _save_plan(self):
        self.ctl.set_support_plan(*(self.plan[k].get("1.0", "end-1c") for k in ("steps", "contacts")))
        self.shown_plan = self.ctl.support_plan()
        self.plan_message.configure(text="Saved. It shows when you open Help.")

    def _build_privacy(self, pad):
        t = self.theme
        ttk.Label(self.body, text="From your sessions", style="Heading.TLabel").pack(anchor="w", pady=(t.s(20), 0),
                                                                                   **pad)
        self.record = tk.BooleanVar(value=self.ctl.pref("mental_record") == "1")
        ttk.Checkbutton(self.body, text="Add the feeling I choose for a session when I end it", variable=self.record,
                        command=lambda: self.ctl.set_pref("mental_record", "1" if self.record.get() else "0")).pack(
            anchor="w", pady=(t.s(4), 0), **pad)
        self.helper = tk.BooleanVar(value=self.ctl.pref("mental_helper") == "1")
        ttk.Checkbutton(self.body, text="Offer to look for feelings I wrote about", variable=self.helper,
                        command=lambda: self.ctl.set_pref("mental_helper", "1" if self.helper.get() else "0")).pack(
            anchor="w", **pad)
        WrapLabel(self.body, style="Muted.TLabel", text=(
            "Both are off by default. For the second, End session also offers the sub-agent your messages that mention "
            "a feeling; you see them first and can leave that out. Only what you said about yourself is added, and "
            "anything unclear waits here for you to confirm. Entries on this page are never sent for it.")).pack(
            fill="x", **pad)
        ttk.Label(self.body, text="Sharing and export", style="Heading.TLabel").pack(anchor="w", pady=(t.s(20), 0),
                                                                                   **pad)
        self.share = tk.BooleanVar(value=self.ctl.pref("mental_share") == "1")
        ttk.Checkbutton(self.body, text="Let me share recent check-ins with the main agent", variable=self.share,
                        command=lambda: self.ctl.set_pref("mental_share", "1" if self.share.get() else "0")).pack(
            anchor="w", pady=(t.s(4), 0), **pad)
        WrapLabel(self.body, style="Muted.TLabel", text=(
            "Off by default. When on, up to three entries from the last seven days are offered if you ask about your "
            "mental state, or if you tick them in the Context menu. You review them every time. The sub-agent and Dot "
            "never get them, and safety concerns are always left out. What you write in a chat is separate and "
            "stays part of that chat.")).pack(fill="x", **pad)
        ttk.Button(self.body, text="Export Mental State…", command=self._export).pack(
            anchor="w", pady=(t.s(10), t.s(24)), **pad)

    def _export(self):
        if not messagebox.askokcancel("Export Mental State", "The file holds every entry in plain text, safety concerns "
                                      "included, and anyone who can open it can read it. Ordinary exports leave this "
                                      "timeline out; backups include it.", parent=self.frame):
            return
        path = filedialog.asksaveasfilename(parent=self.frame, defaultextension=".json",
                                            initialfile=f"mental-state-{clock.today().isoformat()}.json",
                                            filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            self.ctl.export_mental_state(path)
        except OSError as e:
            messagebox.showerror("Export failed", str(e), parent=self.frame)

    def refresh(self, quick=None, open_help=False):
        """Called when the page opens. A form with something in it is kept."""
        if self._blank():
            self.reset_form()
        if quick is not None:
            self._open_quick_form(quick)
        if open_help:
            self.show_help()
        plan = self.ctl.support_plan()
        for key, box in self.plan.items():        # a restored backup may hold another plan; unsaved edits stay
            if plan[key] != self.shown_plan[key] and box.get("1.0", "end-1c").strip() == self.shown_plan[key]:
                box.delete("1.0", "end")
                box.insert("1.0", plan[key])
        self.shown_plan = plan
        for var, key in ((self.share, "mental_share"), (self.record, "mental_record"), (self.helper, "mental_helper")):
            var.set(self.ctl.pref(key) == "1")
        self.show_timeline()
