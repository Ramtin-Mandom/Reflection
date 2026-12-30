"""Settling what only the user can know, on the Contexts page: who is who, whether two notes tell of one occasion, and where a note
without a context belongs. Everything happens on this computer, and the last decision can be undone."""
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from app import entity_repo, personal_repo
from app.ui.section_view import entry_dialog
from app.ui.widgets import WrapLabel, clear

SHOWN = 8           # mentions of one name shown at once


def count(n, one, many=None):
    return f"{n} {one if n == 1 else many or one + 's'}"


def note_line(m):
    return f"{personal_repo.date_label(m['event_date'] or '')} · {m['text']}"


class PeopleCard:
    """One card, folded until the user opens it. `page` keeps `people_open` and the last operation (`last_decision`)."""

    def __init__(self, page):
        self.page, self.ctl, self.theme, self.app = page, page.ctl, page.theme, page.app
        t = self.theme
        self.frame = page._card("panel")
        self.inner = t.frame(self.frame, "panel")
        self.inner.pack(fill="x", padx=t.s(12), pady=t.s(8))
        self.refresh()

    def refresh(self):
        t, waiting, known = self.theme, self.ctl.waiting(), self.ctl.people()
        clear(self.inner)
        links = self.ctl.links()
        open_ = sum(len(v) for v in waiting.values()) + sum(x["status"] != "active" for x in links)
        head = t.frame(self.inner, "panel")
        head.pack(fill="x")
        label = "Who is who, and open questions" + (f" ({open_})" if open_ else "")
        ttk.Button(head, text=("▾ " if self.page.people_open else "▸ ") + label, style="Panel.Link.TButton", command=self._fold).pack(side="left")
        if self.page.last_decision:
            ttk.Button(head, text="Undo the last decision", style="Panel.Link.TButton", command=self._undo).pack(side="right")
        if not self.page.people_open:
            return
        if not open_ and not known and not links:
            self._para("Nothing to settle. When your notes name people, you say here who they are, so that two people with the same "
                       "name are never mixed up.", "Panel.Muted.TLabel")
        for group in waiting["people"]:
            self._group(group)
        for match in waiting["occasions"]:
            self._occasion(match)
        for note in waiting["unfiled"]:
            self._unfiled(note)
        self.extra(waiting)
        if known:
            self._title("People you told apart")
        for k in known:
            self._person(k, known)

    def extra(self, waiting):
        """Connections between contexts: those to decide about, then those in use."""
        links = self.ctl.links()
        for x in links:
            if x["status"] != "active":
                self._link(x)
        used = [x for x in links if x["status"] == "active"]
        if used:
            self._title("Connected contexts")
            if not self.ctl.links_on():
                self._para("Connections are turned off in Settings, so these are not used.", "Panel.Muted.TLabel")
        for x in used:
            t = self.theme
            row = t.frame(self.inner, "panel")
            row.pack(fill="x", pady=(t.s(6), 0))
            button = ttk.Menubutton(row, text="Change", style="Menubutton.TMenubutton")
            menu = t.menu(button)
            button.configure(menu=menu)
            button.pack(side="right", anchor="n")
            menu.add_command(label="Why this context?", command=lambda x=x: messagebox.showinfo("Why this context?", self._why(x), parent=self.page.frame))
            menu.add_command(label="Only in this situation…", command=lambda x=x: self._scope(x))
            menu.add_command(label="Stop using it", command=lambda x=x: self._do(lambda: self.ctl.decide_link(x["id"], "declined"), "No longer used"))
            menu.add_command(label="Don't connect these again", command=lambda x=x: self._block(x))
            WrapLabel(row, text=f"{x['a']} and {x['b']}, when it is about: {x['scope']}", style="Panel.TLabel").pack(side="left", fill="x", expand=True)

    @staticmethod
    def _why(x):
        line = lambda n: f"• {personal_repo.date_label(n[2] or '')} · {n[1]}"  # noqa: E731
        return "\n".join([f"{x['a']} is also looked at from {x['b']}, and the other way round, when your message is about: {x['scope']}", "",
                          "You said:", *(line(n) for n in x["support"]), *(["", "It was otherwise:", *(line(n) for n in x["contrary"])] if x["contrary"] else [])])

    def _link(self, x):
        again = x["reviewed_utc"]
        self._title(f"Do {x['a']} and {x['b']} belong together?")
        self._para(("You connected them before. What it rests on changed, so it isn't used until you decide again. " if again else
                    "The sub-agent found this in your notes. It is used only if you agree. ") + f"When it is about: {x['scope']}", "Panel.Muted.TLabel")
        for _, text, day in x["support"]:
            self._para(f"{personal_repo.date_label(day or '')} · {text}")
        for _, text, day in x["contrary"]:
            self._para(f"But: {personal_repo.date_label(day or '')} · {text}")
        self._buttons(("Connect them", lambda: self._do(lambda: self.ctl.decide_link(x["id"], "active"), "Connected")),
                      ("Only in this situation…", lambda: self._scope(x)),
                      ("No", lambda: self._do(lambda: self.ctl.decide_link(x["id"], "declined"), "Not connected")),
                      ("Don't connect these again", lambda: self._block(x)), ("Decide later", self._fold))

    def _scope(self, x):
        text = simpledialog.askstring("Only in this situation", "When do the two belong together? A few concrete words:", initialvalue=x["scope"],
                                      parent=self.page.frame)
        if text and text.strip():
            self._do(lambda: self.ctl.decide_link(x["id"], "active", text), "Connected for that situation")

    def _block(self, x):
        self._do(lambda: self.ctl.decide_link(x["id"], "blocked"), f"{x['a']} and {x['b']} won't be connected again")

    def _fold(self):
        self.page.people_open = not self.page.people_open
        self.refresh()

    # ------------------------------------------------------------------ building blocks
    def _title(self, text):
        ttk.Label(self.inner, text=text, style="Panel.Heading.TLabel").pack(anchor="w", pady=(self.theme.s(12), self.theme.s(2)))

    def _para(self, text, style="Panel.TLabel"):
        WrapLabel(self.inner, text=text, style=style).pack(fill="x")

    def _buttons(self, *buttons):
        t = self.theme
        row = t.frame(self.inner, "panel")
        row.pack(fill="x", pady=(t.s(4), 0))
        for i, (label, command) in enumerate(buttons):
            ttk.Button(row, text=label, command=command).pack(side="left", padx=(t.s(8) if i else 0, 0))
        return row

    def _checks(self, mentions, on=True):
        out = []
        for m in mentions[:SHOWN]:
            var = tk.BooleanVar(value=on)
            role = f" ({m['role']})" if m["role"] else ""
            row = self.theme.frame(self.inner, "panel")
            row.pack(fill="x")
            ttk.Checkbutton(row, variable=var, style="Panel.TCheckbutton").pack(side="left", anchor="n")
            WrapLabel(row, text=f"{m['name']}{role} · {note_line(m)}", style="Panel.TLabel").pack(side="left", fill="x", expand=True)
            out.append((m["id"], var))
        if len(mentions) > SHOWN:
            self._para(f"… and {len(mentions) - SHOWN} more. They are shown once these are settled.", "Panel.Muted.TLabel")
        return out

    def _do(self, action, message):
        """Runs one decision, remembers it for Undo and shows the result."""
        try:
            self.page.last_decision = action()
        except (ValueError, personal_repo.Conflict) as e:
            self.app.announce(f"Not saved: {e}")
            return
        self.app.announce(message)
        self.page.after_decision()

    def _undo(self):
        out = self.ctl.undo_decision(self.page.last_decision)
        self.page.last_decision = None
        self.app.announce("Undone." + (" What you changed since stays." if out["kept"] else ""))
        self.page.after_decision()

    # ------------------------------------------------------------------ the questions
    def _group(self, group):
        self._title(f"Who is “{group['name']}”?")
        checks = self._checks(group["mentions"])

        def picked():
            return [i for i, v in checks if v.get()]

        def same(entity_id=None, name=None):
            if not picked():
                self.app.announce("Tick the notes this is about first.")
                return
            self._do(lambda: self.ctl.same_person(picked(), entity_id, name), "Saved")
        suggested = {m["suggested_id"] for m in group["mentions"]}
        for p in group["candidates"]:
            why = " · suggested by the sub-agent" if p.id in suggested else ""
            detail = f" ({p.known_as})" if p.known_as else ""
            self._para(f"You know {p.name}{detail} already: {count(len(p.notes), 'note')}{why}", "Panel.Muted.TLabel")
            self._buttons((f"Same person as {p.name}{detail}", lambda i=p.id: same(i)))
        self._buttons(("Different person" if group["candidates"] else "These are one person", lambda: same(None, group["name"])),
                      ("Decide later", self._fold))
        if not group["candidates"] and len(group["mentions"]) > 1:
            self._para("If they are several people, tick only the notes about one of them and save; the others stay here.", "Panel.Muted.TLabel")

    def _occasion(self, match):
        self._title("Is this the same occasion?")
        self._para(note_line(match["note"]))
        for o in match["others"][:3]:
            self._para(f"and: {note_line(o)}")
        oid = match["note"]["id"]
        self._buttons(("Same occasion", lambda: self._do(lambda: self.ctl.same_occasion(oid, True), "Saved")),
                      ("Different occasions", lambda: self._do(lambda: self.ctl.same_occasion(oid, False), "Saved")), ("Decide later", self._fold))

    def _unfiled(self, note):
        self._title("Where does this belong?")
        self._para(note_line(note))
        self._para("It is kept but used nowhere until you file it.", "Panel.Muted.TLabel")

        def file():
            def save(text, day, contexts):
                if not contexts:
                    raise ValueError("choose at least one context")
                self.ctl.correct_observation(note["id"], text, day, contexts, note["version"])
                self.page.after_decision()
            entry_dialog(self.app, "File this entry", save, note["text"], note["event_date"] or "", [])

        def delete():
            if messagebox.askyesno("Delete entry", f"Delete “{note['text'][:200]}”? This can't be undone.", parent=self.page.frame):
                self.ctl.delete_observation(note["id"])
                self.page.after_decision()
        self._buttons(("File it…", file), ("Delete…", delete), ("Decide later", self._fold))

    # ------------------------------------------------------------------ the people
    def _person(self, k, known):
        t, p = self.theme, k["person"]
        row = t.frame(self.inner, "panel")
        row.pack(fill="x", pady=(t.s(6), 0))
        button = ttk.Menubutton(row, text="Change", style="Menubutton.TMenubutton")
        menu = t.menu(button)
        button.configure(menu=menu)
        button.pack(side="right", anchor="n")
        menu.add_command(label="Rename…", command=lambda: self._rename(p))
        if len(k["mentions"]) > 1:
            menu.add_command(label="Some notes are about somebody else…", command=lambda: self._split(k))
        for other in known:
            if other["person"].id != p.id:
                q = other["person"]
                menu.add_command(label=f"Same person as {q.name}{f' ({q.known_as})' if q.known_as else ''}…", command=lambda o=other: self._merge(k, o))
        menu.add_command(label="I may have mixed them up", command=lambda: self._do(
            lambda: self.ctl.unsure_about([m["id"] for m in k["mentions"]]), f"{p.name} is an open question again"))
        others = sorted(p.names - {p.name})
        facts = [x for x in (p.known_as, f"also {', '.join(others)}" if others else "", count(len(k["mentions"]), "note")) if x]
        facts += [entity_repo.period_label(x) for x in k["periods"] if x["status"] == "confirmed"]
        WrapLabel(row, text=" · ".join((p.name, *facts)), style="Panel.TLabel").pack(side="left", fill="x", expand=True)

    def _rename(self, p):
        name = simpledialog.askstring("Rename", "What do you call them?", initialvalue=p.name, parent=self.page.frame)
        if name and name.strip():
            self._do(lambda: self.ctl.rename_person(p.id, name), "Renamed")

    def _merge(self, a, b):
        p, q = a["person"], b["person"]
        if messagebox.askyesno("Same person", f"Put {p.name} ({p.known_as or 'no role noted'}) and {q.name} ({q.known_as or 'no role noted'}) together? "
                               f"{count(len(a['mentions']) + len(b['mentions']), 'note')} and {count(len(a['periods']) + len(b['periods']), 'period')} "
                               "will then belong to one person. The notes themselves don't change, and you can undo it.", parent=self.page.frame):
            self._do(lambda: self.ctl.merge_people(p.id, q.id), "Put together")

    def _split(self, k):
        """Shows the notes of one person; the ticked ones become somebody else."""
        clear(self.inner)
        self._title(f"Which notes are about another {k['person'].name}?")
        checks = self._checks(k["mentions"], on=False)
        self._para("Only the ticked notes move. What people were to you at what time follows its notes.", "Panel.Muted.TLabel")
        self._buttons(("They are somebody else", lambda: self._do(
            lambda: self.ctl.split_person(k["person"].id, [i for i, v in checks if v.get()]), "Told apart")), ("Cancel", self.refresh))
