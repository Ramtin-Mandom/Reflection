"""The Patterns page: what the user found out about themself, one finding in detail, the review after a session and an investigation.

Four views in one page: `list`, `detail` (one pattern), `review` (`Controller.pattern_run`) and `investigate` (`Controller.investigation`). The
page shows what the controller holds and sends intents. Every request is shown word for word before it leaves this computer."""
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from app import pattern_extract as px
from app import pattern_rules as rules
from app import personal_repo
from app.second_take import Scene, MODES
from app.ui.help_card import HelpPanel
from app.ui.pages import page_header
from app.ui.remote_preview import box_height, note_panel, show_destination, text_box
from app.ui.widgets import ScrollPage, WrapLabel, clear

SEND_NOTE = ("Nothing has been sent yet. The sub-agent gets only the text below, as new conversations with no tools and no web search. It holds your "
             "own notes, names and details included. A record of the calls can stay with the provider and its app on this computer.")
IMPORTANCE = ("not said", "not important", "a little", "somewhat", "important", "central to me")
WANTS = {"": "just know about it", "change": "change it", "reinforce": "keep or strengthen it", "both": "both"}
VERDICTS = {"none": "not decided yet", "agree": "you agree", "partly": "you partly agree", "disagree": "you disagree", "rejected": "refused"}
HAPPENED = {"yes": "it happened", "no": "it didn't happen", "unknown": "not known"}
INPUTS = {"magnitude": "size of the effect", "importance": "importance to you", "goal": "an active goal", "recurrence": "how often", "applicability": "still current",
          "opportunity": "something to try"}
STATE_ACTIONS = {"dormant": ("It hasn't come up in the last ten occasions.", "Mark it as dormant"), "changing": ("The last five occasions look different from the five before.", "Mark it as changing"),
                 "reconsider": ("It came up again.", "Look at it again"), "supported": ("There are enough occasions now to take it seriously.", "Mark it as supported")}
FAILED = {"unknown": "sent, but no answer arrived. It may have been received", "failed": "no usable answer", "stale": "a note in it changed, so the answer isn't used", "waiting": "not sent"}


def lines(text):
    return [x.strip() for x in text.replace(";", "\n").splitlines() if x.strip()]


def plural(n, one, many=None):
    return f"{n} {one if n == 1 else many or one + 's'}"


def score_text(found):
    if found["score"] is None:
        return "no score yet. Not known: " + ", ".join(INPUTS[k] for k in found["missing"])
    known = ", ".join(f"{INPUTS[k]} {round(v, 1):g}/4" for k, v in found["values"].items() if v is not None)
    return f"{found['score']}/100 from {known}" + (f". Not known: {', '.join(INPUTS[k] for k in found['missing'])}" if found["missing"] else "")


def form_dialog(app, title, fields, save, about=""):
    """`fields`: [(key, label, kind, value, options)]; kind: entry, text, choice (options: {value: label}) or checks (options: [(id, label)], value: the ticked
    IDs). `save(values)` may raise; the dialog then stays open with the reason."""
    t = app.theme
    win = tk.Toplevel(app.root)
    win.title(title)
    win.transient(app.root)
    t.paint(win, bg="background")
    win.geometry(f"{t.s(600)}x{min(t.s(620), max(app.root.winfo_height() - t.s(60), t.s(420)))}+{app.root.winfo_rootx() + t.s(60)}+{app.root.winfo_rooty() + t.s(40)}")
    buttons = t.frame(win)
    buttons.pack(side="bottom", fill="x", padx=t.s(20), pady=t.s(12))
    problem = WrapLabel(win, text="")
    problem.pack(side="bottom", fill="x", padx=t.s(20))
    page = ScrollPage(win, t)
    page.outer.pack(fill="both", expand=True)
    body = t.frame(page.body)
    body.pack(fill="both", expand=True, padx=t.s(20), pady=t.s(12))
    ttk.Label(body, text=title, style="Title.TLabel").pack(anchor="w")
    if about:
        WrapLabel(body, text=about, style="Muted.TLabel").pack(fill="x")
    read, first = {}, None
    for key, label, kind, value, options in fields:
        WrapLabel(body, text=label, style="Muted.TLabel").pack(fill="x", pady=(t.s(8), 0))
        if kind == "text":
            w = text_box(t, body, value, box_height(value))
            read[key] = lambda w=w: w.get("1.0", "end-1c")
        elif kind == "entry":
            w = ttk.Entry(body, font=t.fonts["label"])
            w.insert(0, value)
            read[key] = w.get
        elif kind == "choice":
            w = ttk.Combobox(body, values=list(options.values()), state="readonly", font=t.fonts["label"])
            w.set(options[value])
            read[key] = lambda w=w, o=options: next(k for k, v in o.items() if v == w.get())
        else:
            w = t.frame(body)
            ticks = {}
            for i, text in options:
                ticks[i] = tk.BooleanVar(value=i in value)
                row = t.frame(w)
                row.pack(fill="x")
                ttk.Checkbutton(row, variable=ticks[i]).pack(side="left", anchor="n")
                WrapLabel(row, text=text).pack(side="left", fill="x", expand=True)
            read[key] = lambda ticks=ticks: [i for i, v in ticks.items() if v.get()]
        w.pack(fill="x")
        first = first or w

    def submit():
        try:
            save({k: get() for k, get in read.items()})
        except (ValueError, personal_repo.Conflict) as e:
            problem.configure(text=f"Not saved: {e}")
            return
        win.destroy()
    ttk.Button(buttons, text="Save", style="Accent.TButton", command=submit).pack(side="left")
    ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="left", padx=(t.s(8), 0))
    win.bind("<Escape>", lambda e: win.destroy())
    win.grab_set()
    (first or win).focus_set()
    app.root.wait_window(win)


class PatternsPage:
    def __init__(self, parent, app):
        self.app, self.ctl, self.theme = app, app.ctl, app.theme
        t = self.theme
        self.frame = t.frame(parent)
        page_header(self, "Patterns")
        self.scroll = ScrollPage(self.frame, t, max_width=t.s(760))
        self.scroll.outer.pack(fill="both", expand=True)
        self.body = self.scroll.body
        self.view, self.selected = "list", None
        self.open_cases, self.progress = set(), None
        self.urgent = False
        self.practice_note = None

    # ------------------------------------------------------------------ which view
    def refresh(self, view=None, select=None, commit=None, question=""):
        """`view`: list, detail, review or investigate. `commit`: prepare the review that follows this End session."""
        clear(self.body)
        self.practice_note = None
        self.progress, self.asked = None, question
        if commit:
            view = "review"
            try:
                self.ctl.prepare_pattern_review(commit)
            except ValueError as e:
                self.app.announce(str(e))
        if select:
            self.selected, view = select, "detail"
        self.view = view or self.view
        if self.view == "review" and self.ctl.pattern_run is None or self.view == "investigate" and self.ctl.investigation is None \
                or self.view == "detail" and (not self.selected or self.ctl.pattern(self.selected) is None):
            self.view = "list"
        if self.urgent:
            panel = HelpPanel(self.body, self.app)
            panel.frame.pack(fill="x", padx=self.theme.s(24), pady=(self.theme.s(12), 0))
        if self.view != "list":
            self._buttons(("← All patterns", lambda: self._go("list"), "Link.TButton"), top=8)
        {"list": self._list, "detail": self._detail, "review": self._review, "investigate": self._investigate}[self.view]()
        self.theme.frame(self.body, height=self.theme.s(24)).pack()

    def _go(self, view, **kw):
        self.urgent = False
        self.refresh(view, **kw)
        self.scroll.to_top()

    def on_progress(self):
        """A request was answered. While others are running only the progress line changes."""
        run, inv = self.ctl.pattern_run, self.ctl.investigation
        shown = self.app.page_name == "patterns" and self.view in ("review", "investigate")
        if shown and self.progress is not None and self.progress.winfo_exists() and run and run.state == "running" and self.view == "review":
            self.progress.configure(text=self._progress_text(run))
        elif shown:
            self.refresh()
        if run and run.state in ("challenge", "incomplete", "differences") and not (shown and self.view == "review"):
            self.app.announce("The pattern review is waiting for you under Patterns.")
        elif inv and inv.state not in ("running", "scope") and not (shown and self.view == "investigate"):
            self.app.announce("Your investigation is waiting for you under Patterns.")

    # ------------------------------------------------------------------ building blocks
    def _heading(self, text, top=16):
        t = self.theme
        WrapLabel(self.body, text=text, style="Heading.TLabel").pack(fill="x", padx=t.s(24), pady=(t.s(top), t.s(2)))

    def _para(self, text, style="TLabel", parent=None, pad=24):
        label = WrapLabel(parent or self.body, text=text, style=style)
        label.pack(fill="x", padx=self.theme.s(pad))
        return label

    def _buttons(self, *buttons, top=8, parent=None, pad=24):
        """Rows of at most three, so that nothing is cut off in a narrow window."""
        t = self.theme
        for n in range(0, len(buttons), 3):
            row = t.frame(parent or self.body)
            row.pack(fill="x", padx=t.s(pad), pady=(t.s(top if n == 0 else 4), 0))
            for i, (label, command, *style) in enumerate(buttons[n:n + 3]):
                ttk.Button(row, text=label, command=command, style=style[0] if style else "TButton").pack(side="left", padx=(t.s(8) if i else 0, 0))

    def _card(self):
        t = self.theme
        card = t.frame(self.body, highlightthickness=1)
        t.paint(card, highlightbackground="border")
        card.pack(fill="x", padx=t.s(24), pady=t.s(4))
        inner = t.frame(card)
        inner.pack(fill="x", padx=t.s(12), pady=t.s(8))
        return inner

    def _do(self, action, message="", keep=True):
        """Runs one intent and shows the result. `keep`: stay where the page is scrolled to."""
        at = self.scroll.canvas.yview()[0]
        try:
            action()
        except (ValueError, RuntimeError, personal_repo.Conflict) as e:
            self.app.announce(str(e))
            if str(e).startswith("This sounds urgent"):
                self.urgent = True
                self._refresh_keeping_text()
            return False
        if message:
            self.app.announce(message)
        self.app.pump()
        self.refresh()
        self.scroll.canvas.after_idle(self.scroll.canvas.yview_moveto, at if keep else 0)
        return True

    def _refresh_keeping_text(self):
        """Help goes on top. What the user wrote stays where it is."""
        panel = HelpPanel(self.body, self.app)
        first = self.body.winfo_children()[0]
        panel.frame.pack(fill="x", padx=self.theme.s(24), pady=(self.theme.s(12), 0), **({"before": first} if first is not panel.frame else {}))
        self.scroll.to_top()

    def _names(self):
        return {c["id"]: label for c, label, _ in self.ctl.pattern_contexts()}

    def _context_ticks(self, chosen, parent=None):
        """A tick for each context; returns a function giving the chosen IDs."""
        t, ticks = self.theme, {}
        for c, label, _ in self.ctl.pattern_contexts():
            ticks[c["id"]] = tk.BooleanVar(value=c["id"] in chosen)
            ttk.Checkbutton(parent or self.body, text=label, variable=ticks[c["id"]]).pack(anchor="w", padx=t.s(24))
        return lambda: [i for i, v in ticks.items() if v.get()]

    def _request(self, batch, title):
        t = self.theme
        self._heading(title)
        text_box(t, self.body, batch.text, box_height(batch.text, 14), editable=False).pack(fill="x", padx=t.s(24), pady=(t.s(2), 0))
        self._instructions(batch.purpose)

    def _instructions(self, purpose):
        """The fixed instructions are part of the request too; they are folded because they never change."""
        t = self.theme
        box = text_box(t, self.body, px.SYSTEMS[purpose], 10, editable=False)

        def show():
            button.pack_forget()
            box.pack(fill="x", padx=t.s(24), after=anchor)
        anchor = t.frame(self.body)
        anchor.pack(fill="x", padx=t.s(24))
        button = ttk.Button(anchor, text="Show the instructions sent with it", style="Link.TButton", command=show)
        button.pack(anchor="w")

    # ------------------------------------------------------------------ the list
    def _list(self):
        ctl = self.ctl
        self._para("Things that keep happening in your life, with the occasions they rest on, what they give you and what they cost you. You decide what is true. Nothing here goes into a "
                   "chat unless you allow it for that pattern.", "Muted.TLabel")
        if ctl.pref("pattern_investigate") == "1":
            self._start_form(self.asked)
        else:
            self._para("To look into a question with the sub-agent, turn on investigations in Settings → AI agents.", "Muted.TLabel")
        run = ctl.pattern_run
        if run and run.state != "done":
            self._heading("Pattern review")
            self._para("It is running." if run.state == "running" else "It is waiting for you.")
            self._buttons(("Open the review", lambda: self._go("review")))
        for r in ctl.unfinished_pattern_runs()[:3]:
            card = self._card()
            self._para(f"The pattern review from {r['created_utc'][:10]} isn't finished: {r['done'] or 0} of {plural(r['total'], 'request')} answered. It goes on where it stopped.", parent=card, pad=0)
            self._buttons(("Go on", lambda i=r["commit_id"]: self._go("review", commit=i)), parent=card, pad=0)
        rows = ctl.patterns()
        by = {"explore": [], "mine": [], "progress": [], "retired": []}
        for p in rows:
            by["retired" if p["lifecycle"] == "retired" or p["verdict"] in ("disagree", "rejected") else "progress" if p["lifecycle"] == "investigating" else "explore"
               if p["lifecycle"] == "candidate" else "mine"].append(p)
        best = lambda p: (-max((s["score"] or 0 for k, s in p["queues"].items() if k != "investigate"), default=0), -(p["importance"] or 0), p["id"])  # noqa: E731
        inv = ctl.investigation
        for key, title, none in (("explore", "Worth exploring", "Nothing is waiting here."), ("mine", "My discoveries", "Nothing yet. A finding comes here once it rests on enough occasions."),
                                 ("progress", "In progress", ""), ("retired", "Retired", "")):
            if not by[key] and not none and not (key == "progress" and inv):
                continue
            self._heading(title)
            if key == "progress" and inv:
                card = self._card()
                self._para(f"Your question: {inv.question}", parent=card, pad=0)
                self._buttons(("Go on", lambda: self._go("investigate")), parent=card, pad=0)
            for p in sorted(by[key], key=best):
                self._row(p)
            if not by[key] and none:
                self._para(none, "Muted.TLabel")
        self._buttons(("Write one down yourself…", self._write_down), top=16)
        refused = ctl.refused_patterns()
        if refused:
            self._para(f"{plural(refused, 'refused finding')} won't be suggested again. Only marks of the words are kept, not the wording.", "Muted.TLabel")
            self._buttons(("Allow them again", lambda: self._do(ctl.allow_refused_patterns, "They can come up again"), "Link.TButton"), top=0)

    def _row(self, p):
        t, card = self.theme, self._card()
        head = t.frame(card)
        head.pack(fill="x")
        ttk.Button(head, text=p["title"], style="Link.TButton", command=lambda: self._go("detail", select=p["id"])).pack(side="left")
        marks = [rules.LIFECYCLES[p["lifecycle"]], "used in chats" if p["use_chat"] else "", "muted" if p["muted"] else "",
                 "nothing recent" if p["standing"] == "unknown" and p["lifecycle"] != "retired" else ""]
        ttk.Label(head, text=" · ".join(m for m in marks if m), style="Muted.TLabel").pack(side="right")
        self._para(p["claim"], parent=card, pad=0)
        found, q = p["counts"], p["queues"]
        told = f"{found['occurred']} of {plural(found['opportunities'], 'occasion')}"
        extra = [f"to change: {q['change']['score']}/100" if q.get("change") and q["change"]["score"] is not None else "",
                 f"to keep: {q['reinforce']['score']}/100" if q.get("reinforce") and q["reinforce"]["score"] is not None else "", q.get("investigate", "")]
        self._para(" · ".join(x for x in (told, *extra) if x), "Muted.TLabel", card, 0)

    def _start_form(self, question=""):
        t = self.theme
        self._heading("Start an investigation")
        self._para("Ask about yourself, for example “What tends to help when I'm stuck?”. You see every request before it is sent, and nothing is saved until you decide.", "Muted.TLabel")
        box = text_box(t, self.body, question, 2)
        box.pack(fill="x", padx=t.s(24), pady=(t.s(4), 0))
        self.question = box
        where = t.frame(self.body)
        where.pack(fill="x", pady=(t.s(4), 0))
        picked = {"get": lambda: []}

        def choose():
            clear(where)
            picked["get"] = self._context_ticks([], where)
        ttk.Button(where, text="Only look in certain contexts", style="Link.TButton", command=choose).pack(anchor="w", padx=t.s(24))
        row = t.frame(self.body)
        row.pack(fill="x", padx=t.s(24), pady=(t.s(4), 0))
        ttk.Label(row, text="Since").pack(side="left")
        since = ttk.Entry(row, width=12, font=t.fonts["label"])
        since.pack(side="left", padx=(t.s(8), t.s(8)))
        ttk.Label(row, text="2026 or 2026-05; empty for everything", style="Muted.TLabel").pack(side="left")
        self._buttons(("Start", lambda: self._start(box.get("1.0", "end-1c"), picked["get"](), since.get()), "Accent.TButton"))

    def _start(self, question, contexts, since=""):
        if self.ctl.investigation and not messagebox.askyesno("Start again", "Another investigation is still open. Leave it and start this one?", parent=self.frame):
            return
        def start():
            self.ctl.start_investigation(question, contexts, since)
            self.view = "investigate"
        self._do(start, keep=False)

    def _write_down(self):
        notes = self._recent_notes()
        if not notes:
            self.app.announce("There are no notes yet that a pattern could rest on.")
            return

        def save(v):
            contexts = sorted({c for i in v["notes"] for c in self.ctl.observation(i)["context_ids"]})
            pid = self.ctl.add_pattern(v["title"], v["claim"], contexts, v["notes"], v["kind"])
            self.selected, self.view = pid, "detail"
        form_dialog(self.app, "Write down a pattern", [("title", "A short name", "entry", "", None), ("claim", "What keeps happening, and when", "text", "", None),
                    ("kind", "What it is about", "choice", "behavior", rules.KINDS), ("notes", "Notes that tell of it happening. One occasion counts once.", "checks", [], notes)], save)
        self.refresh()

    def _recent_notes(self, skip=()):
        return [(o["id"], f"{personal_repo.date_label(o['event_date'] or '')} · {o['text']}") for o in self.ctl.pattern_notes(skip)]

    # ------------------------------------------------------------------ one pattern
    def _detail(self):
        p = self.ctl.pattern(self.selected)
        spec, found, pid = p["spec"], p["counts"], p["id"]
        names = self._names()
        self._heading(spec["title"], 8)
        self._para(" · ".join([rules.KINDS[spec["kind"]], rules.LIFECYCLES[p["lifecycle"]], VERDICTS[p["verdict"]], *(["muted"] if p["muted"] else [])]), "Muted.TLabel")
        self._para(spec["claim"])
        for line in rules.evidence_text(found) or ["No occasion is settled yet."]:
            self._para(line)
        self._para({"insufficient": "There is too little to say anything.", "single observation": "It rests on a single occasion so far.",
                    "repeated": "It came up repeatedly.", "mixed": "The same thing turned out differently on different occasions."}[p["describe"]], "Muted.TLabel")
        if found["unresolved"]:
            self._para(f"{plural(found['unresolved'], 'occasion')} changed or isn't settled. Look at it below; until then none of this is used in a chat.")
        if p["standing"] == "unknown":
            self._para("Nothing recent tells whether this still holds.", "Muted.TLabel")
        where = [names[c["id"]] for c in spec["contexts"] if c["relation"] == "include" and c["id"] in names]
        self._para("Applies to: " + (", ".join(where) or "no context"), "Muted.TLabel")
        for label, key in (("One occasion is", "unit"), ("It counts when", "rule"), ("What you want", "aim")):
            if spec[key]:
                self._para(f"{label}: {spec[key]}", "Muted.TLabel")
        self._decision(p)
        for title, key in (("What it gives you", "benefits"), ("What it costs you", "costs")):
            if p[key]:
                self._heading(title)
            for e in p[key]:
                size = f", usually {rules.MAGNITUDES[round(e['typical'])]}" if e["typical"] is not None else ", size not said"
                self._para(f"• {rules.DIMENSIONS.get(e['dimension'], e['dimension'])} ({rules.HORIZONS[e['horizon']]}): on {e['count']} of {e['of']}{size}" + ("; at least once major" if e["major"] else "")
                           + (f"; not known for {e['missing']}" if e["missing"] else ""))
        parts = [c for c in spec["components"] if c["text"]]
        if parts:
            self._heading("How it goes")
            for c in parts:
                self._para(f"{c['kind'].capitalize()}: {c['text']}")
        if spec["tries"]:
            self._heading("Things to try")
            for x in spec["tries"]:
                self._para(f"• {x['strategy']}" + (f" (you expect: {x['prediction']})" if x["prediction"] else ""))
                self._buttons(("Try it as an experiment…", lambda s=x["strategy"]: self._try(pid, s), "Link.TButton"), top=0)
        self._occasions(p)
        self._over_time(p)
        self._priority(p)
        self._chats(p)
        self._related(p)
        self._heading("Change it")
        buttons = [("Edit the wording…", lambda: self._edit(p)), ("Add an occasion…", lambda: self._add_case(p)), ("Something to try…", lambda: self._add_try(p))]
        if self.ctl.pref("pattern_investigate") == "1":
            buttons.append(("Look into it further", lambda: self._start(f"What is behind this, and when does it not happen: {spec['title']}?", [c["id"] for c in spec["contexts"] if c["id"] in names])))
        buttons.append(("Allow it again", lambda: self._set(pid, muted=0)) if p["muted"] else ("Mute it", lambda: self._set(pid, muted=1)))
        if p["lifecycle"] == "retired":
            buttons.append(("Take it up again", lambda: self._set(pid, lifecycle="investigating")))
        else:
            buttons += [("Pause it", lambda: self._set(pid, lifecycle="dormant")), ("Retire it", lambda: self._set(pid, lifecycle="retired"))]
        if self.ctl.visit is not None:
            buttons.append(("Bring this to the chat…", lambda: self._bring_back(p)))
        if p["verdict"] in ("agree", "partly"):
            buttons.append(("Practice this", lambda: self._practice_pattern(pid)))
        self._buttons(*buttons, ("Delete…", lambda: self._delete(p)))

    def _practice_pattern(self, pid):
        source = self.ctl._practice_source(f"pattern:{pid}")
        if source is None:
            self.app.announce("This pattern has no current permitted excerpt for practice.")
            return
        self.app.show_page("second_take", from_pattern=True, source=source,
                           scene=Scene(mode=MODES[3], objective="Try one behavior from this pattern."))

    def show_practice_note(self, text):
        self.clear_practice_note()
        panel = self.practice_note = self.theme.frame(self.body, "panel")
        first = self.body.winfo_children()[0]
        panel.pack(fill="x", padx=self.theme.s(24), pady=self.theme.s(8),
                   **({"before": first} if first is not panel else {}))
        ttk.Button(panel, text="Remove", command=self.clear_practice_note).pack(side="right")
        WrapLabel(panel, text=f"Second Take · Practice only\n{text}", style="Panel.TLabel").pack(fill="x")

    def clear_practice_note(self):
        if self.practice_note is not None:
            self.practice_note.destroy()
            self.practice_note = None

    def _try(self, pid, strategy):
        from app.ui.experiments_view import start_dialog
        start_dialog(self.app, self.ctl.experiment_prefill("pattern", pid, strategy), "pattern", lambda eid: self.app.show_page("experiments", select=eid))

    def _bring_back(self, p):
        out = {}
        form_dialog(self.app, "Bring this to the chat", [("text", "What the main agent would read with your next message", "text", p["spec"]["claim"], None)], out.update,
                    "It waits in the chat you came from, for one message. You can take it out there, and you see it again in the request.")
        if out.get("text", "").strip():
            self.app.finish_visit(p["spec"]["title"], out["text"], {"pattern": p["id"], "rev": p["current_rev"]})

    def _set(self, pid, **changes):
        self._do(lambda: self.ctl.set_pattern(pid, **changes), "Saved")

    def _decision(self, p):
        pid = p["id"]
        if p["suggest"]:
            why, label = STATE_ACTIONS[p["suggest"]]
            to = "investigating" if p["suggest"] == "reconsider" else p["suggest"]
            self._heading("For you to decide")
            self._para(why)
            self._buttons((label, lambda: self._set(pid, lifecycle=to)))
        if p["split"]:
            names = self._names()
            good, bad, what = p["split"]
            self._para(f"In “{names.get(good, 'one context')}” this does you good and in “{names.get(bad, 'another')}” it costs you ({rules.DIMENSIONS.get(what, what)}). They may need different answers.")
            self._buttons(("Make two of it", lambda: self._split(p, good, bad)))
        if p["verdict"] in ("none", "partly") and p["lifecycle"] != "retired":
            self._para("Does this fit you?", "Heading.TLabel")
            self._buttons(("Yes", lambda: self._decide(pid, "agree"), "Accent.TButton"), ("Partly", lambda: self._decide(pid, "partly")), ("No", lambda: self._decide(pid, "disagree")))

    def _decide(self, pid, decision):
        self._do(lambda: self.ctl.decide_pattern(pid, decision), "Saved" if decision != "disagree" else "It is out of every chat and won't be suggested again")

    def _split(self, p, good, bad):
        cases, names = p["spec"]["cases"], self._names()
        keys = {c: [x["key"] for x in cases if any(c in e["context_ids"] for e in x["evidence"])] for c in (good, bad)}

        def split():
            parts = [{"title": f"{p['spec']['title']} ({names.get(c, '')})"[:80], "claim": p["spec"]["claim"], "keys": keys[c], "contexts": [c]} for c in (good, bad)]
            self.ctl.split_pattern(p["id"], parts)
            self.view = "list"
        self._do(split, "There are two patterns now. The old one is retired", keep=False)

    def _occasions(self, p):
        spec = p["spec"]
        self._heading(f"The occasions ({len(spec['cases'])})")
        t = self.theme
        for c in reversed(spec["cases"]):
            v, open_ = rules.valid_case(c), c["key"] in self.open_cases
            card = self._card()
            first = c["label"] or next((e["text"] for e in c["evidence"]), "")
            state = "changed since, please look again" if v.get("open") else HAPPENED[c["occurred"]] + (" (not settled)" if c["status"] == "tentative" else "")
            row = t.frame(card)
            row.pack(fill="x")
            ttk.Button(row, text="▾" if open_ else "▸", width=2, style="Link.TButton", command=lambda k=c["key"]: self._fold(k)).pack(side="left", anchor="n")
            WrapLabel(row, text=f"{personal_repo.date_label(c['date'])} · {state} · {first if len(first) < 90 else first[:90] + '…'}").pack(side="left", fill="x", expand=True)
            if not open_:
                continue
            for e in c["evidence"]:
                self._para(f"You wrote ({personal_repo.date_label(e['date'])}): {e['text']}", parent=card, pad=0)
            for i in c["impacts"]:
                size = "" if i["magnitude"] is None else f", {rules.MAGNITUDES[i['magnitude']]}"
                how = {"disputed": " (your notes disagree)", "together": " (told together, not as a cause)", "uncertain": " (not sure it belongs to it)"}.get(i["attribution"], "")
                self._para(f"→ {rules.DIMENSIONS.get(i['dimension'], i['dimension'])} ({rules.HORIZONS[i['horizon']]}): {i['outcome'] or i['direction']}{size}{how}", "Muted.TLabel", card, 0)
            pid, rev, key = p["id"], p["current_rev"], c["key"]
            self._buttons(("It happened", lambda k=key: self._case(pid, rev, k, occurred="yes")), ("It didn't happen", lambda k=key: self._case(pid, rev, k, occurred="no")),
                          ("I don't know", lambda k=key: self._case(pid, rev, k, occurred="unknown")), ("What came of it…", lambda c=c: self._impact(p, c)),
                          ("Doesn't belong here", lambda k=key: self._case(pid, rev, k, remove=True)), parent=card, pad=0)

    def _fold(self, key):
        self.open_cases ^= {key}
        self._do(lambda: None)

    def _case(self, pid, rev, key, **kw):
        self._do(lambda: self.ctl.set_case(pid, rev, key, **kw), "Saved. Its text for chats needs your approval again" if self.ctl.pattern(pid)["use_chat"] else "Saved")

    def _impact(self, p, c):
        """Adds one consequence of an occasion, next to those it has."""
        have = [(i["dimension"], i["direction"], i["magnitude"], i["outcome"], i["horizon"]) for i in c["impacts"]]
        sizes = {"": "not said", **{str(n): m for n, m in enumerate(rules.MAGNITUDES)}}

        def save(v):
            kept = [x for x in have if (x[0], x[4]) != (v["dimension"], v["horizon"])] if v["replace"] else have
            new = (v["dimension"], v["direction"], int(v["size"]) if v["size"] else None, v["outcome"], v["horizon"])
            self.ctl.set_case(p["id"], p["current_rev"], c["key"], occurred=c["occurred"], impacts=[*kept, new])
        form_dialog(self.app, "What came of it", [
            ("dimension", "What it is about", "choice", "activation", rules.DIMENSIONS), ("direction", "Did it do you good?", "choice", "helpful", {
                "helpful": "it did me good", "harmful": "it cost me something", "negligible": "it made no difference"}),
            ("size", "How much?", "choice", "", sizes), ("horizon", "When?", "choice", "immediate", rules.HORIZONS), ("outcome", "In a few words", "entry", "", None),
            ("replace", "", "checks", ["yes"], [("yes", "Replace what is noted for the same thing and time")])], save)
        self._do(lambda: None)

    def _over_time(self, p):
        found = p["trend"]
        self._heading("Over time")
        if found["behavior"]:
            word = {"less": "less often", "more": "more often", "same": "about as often"}
            self._para(f"On the last five known occasions it happened {found['rates'][1]} times, on the five before {found['rates'][0]} times: {word[found['behavior']]}. "
                       f"({found['from'][0]} to {found['to'][0]}, then {found['from'][1]} to {found['to'][1]})")
            for key, name in (("costs", "What it costs you"), ("benefits", "What it gives you")):
                if found[key]:
                    self._para(f"{name} is {'about the same' if found[key] == 'same' else found[key] + ' than before'}.")
        else:
            self._para(f"{found['known']} of the {found['needed']} dated occasions needed to compare two periods. A time without occasions says nothing about whether it changed.", "Muted.TLabel")
        for s in p["snapshots"][-4:]:
            d = s["data"]
            scores = [f"to {name} {d[k]['score']}/100" for k, name in (("change", "change"), ("reinforce", "keep")) if d[k]["score"] is not None]
            self._para(" · ".join([s["created_utc"][:10], f"{d['occurred']} of {d['opportunities']}", *scores]), "Muted.TLabel")

    def _priority(self, p):
        t, pid = self.theme, p["id"]
        self._heading("What it means to you")
        for label, options, now, write in (
                ("Importance", IMPORTANCE, 0 if p["importance"] is None else p["importance"] + 1, lambda n: self._set(pid, importance=n - 1 if n else None)),
                ("I want to", tuple(WANTS.values()), list(WANTS).index(p["wants"]), lambda n: self._set(pid, wants=list(WANTS)[n]))):
            row = t.frame(self.body)
            row.pack(fill="x", padx=t.s(24), pady=(t.s(4), 0))
            ttk.Label(row, text=label, width=12).pack(side="left")
            pick = ttk.Combobox(row, values=options, state="readonly", width=24, font=t.fonts["label"])
            pick.current(now)
            pick.pack(side="left")
            pick.bind("<<ComboboxSelected>>", lambda e, pick=pick, write=write: write(pick.current()))
        for key, name in (("change", "To change"), ("reinforce", "To keep or strengthen")):
            if key in p["queues"]:
                self._para(f"{name}: {score_text(p['queues'][key])}.", "Muted.TLabel")
        self._para("A score only orders this page. It isn't a probability, and it never brings a pattern into a chat.", "Muted.TLabel")
        self._buttons((f"Ask again after {p['review_days']} days without news…", lambda: self._interval(p), "Link.TButton"), top=0)

    def _interval(self, p):
        days = simpledialog.askinteger("How long does it stay current?", "After how many days without a new occasion is it no longer sure to hold?", initialvalue=p["review_days"], parent=self.frame)
        if days:
            self._set(p["id"], review_days=days)

    def _chats(self, p):
        t, pid = self.theme, p["id"]
        self._heading("In a chat")
        if self.ctl.pref("pattern_chat") != "1":
            self._para("Patterns are turned off for chats in Settings → AI agents, so none is used.", "Muted.TLabel")
        if p["card"]:
            self._para("The main agent may read exactly this when your message fits. It is shown in the request, where you can remove it.", "Muted.TLabel")
            text_box(t, self.body, p["card"]["text"], box_height(p["card"]["text"]), editable=False).pack(fill="x", padx=t.s(24), pady=(t.s(2), 0))
            self._para(f"Until {p['card']['valid_until']}, unless something new is told.", "Muted.TLabel")
            self._buttons(("Stop using it in chats", lambda: self._do(lambda: self.ctl.stop_pattern_in_chats(pid), "No longer used in chats")))
            return
        if p["verdict"] not in ("agree", "partly") or p["lifecycle"] not in ("supported", "active", "changing"):
            self._para("It can be used in a chat once you agreed with it and it rests on enough settled occasions.", "Muted.TLabel")
            return
        try:
            text = self.ctl.pattern_card_text(pid)
        except ValueError as e:
            self._para(str(e), "Muted.TLabel")
            return
        self._para("This is what the main agent would read. You can put it in your own words. It is added only to a message that fits.", "Muted.TLabel")
        self.card_box = box = text_box(t, self.body, text, box_height(text))
        box.pack(fill="x", padx=t.s(24), pady=(t.s(2), 0))
        if not p["spec"]["cues"]["groups"]:
            self._para("It has no words that show when it fits, so it comes only when you ask for it by name. Add some under Edit the wording.", "Muted.TLabel")
        self._buttons(("Use this in chats", lambda: self._do(lambda: self.ctl.use_pattern_in_chats(pid, box.get("1.0", "end-1c")), "It can be used in chats now")))

    def _related(self, p):
        others = [x for x in self.ctl.patterns() if x["id"] != p["id"] and x["lifecycle"] != "retired"]
        if p["relations"]:
            self._heading("Together with others")
        for x in p["relations"]:
            other = x["to_title"] if x["from_pattern"] == p["id"] else x["from_title"]
            self._para(f"“{other}” came up on the same occasions. That doesn't make one the cause of the other.")
            if x["status"] == "proposed":
                self._buttons(("Keep this", lambda i=x["id"]: self._do(lambda: self.ctl.answer_pattern_relation(i, True))), ("No", lambda i=x["id"]: self._do(lambda: self.ctl.answer_pattern_relation(i, False))))
        for x in p["lineage"]:
            other = x["to_title"] if x["from_pattern"] == p["id"] else x["from_title"]
            self._para(f"{'Split' if x['operation'] == 'split' else 'Put together'}: “{other}”", "Muted.TLabel")
        if others and p["lifecycle"] != "retired":
            t = self.theme
            button = ttk.Menubutton(self.body, text="It is the same as…", style="Menubutton.TMenubutton")
            menu = t.menu(button)
            button.configure(menu=menu)
            button.pack(anchor="w", padx=t.s(24), pady=(t.s(8), 0))
            for x in others:
                menu.add_command(label=x["title"], command=lambda x=x: self._merge(p, x))

    def _merge(self, p, x):
        if not messagebox.askyesno("Same pattern", f"Put “{x['title']}” into “{p['spec']['title']}”? An occasion both know counts once. Where they disagree, it is open again. "
                                   f"You said: {VERDICTS[p['verdict']]} here, and {VERDICTS[x['verdict']]} there. “{x['title']}” is retired.", parent=self.frame):
            return
        self._do(lambda: self.ctl.merge_patterns(p["id"], x["id"]), "Put together")

    def _edit(self, p):
        spec, names = p["spec"], self._names()
        groups = [*spec["cues"]["groups"], [], []]

        def save(v):
            cues = {"groups": [g for g in (lines(v["one"]), lines(v["two"]), *spec["cues"]["groups"][2:]) if g], "exclude": lines(v["never"])}
            self.ctl.change_pattern(p["id"], p["current_rev"], title=v["title"], claim=v["claim"], aim=v["aim"], unit=v["unit"], rule=v["rule"], kind=v["kind"], cues=cues, contexts=v["contexts"])
        form_dialog(self.app, "Edit the wording", [
            ("title", "A short name", "entry", spec["title"], None), ("claim", "What keeps happening, and when", "text", spec["claim"], None), ("kind", "What it is about", "choice", spec["kind"], rules.KINDS),
            ("aim", "What you want", "entry", spec["aim"], None), ("unit", "What is one occasion?", "entry", spec["unit"], None), ("rule", "When does an occasion count, even if it doesn't happen?", "entry", spec["rule"], None),
            ("one", "It fits a message that says one of these about you, one per line", "text", "\n".join(groups[0]), None), ("two", "… and also one of these", "text", "\n".join(groups[1]), None),
            ("never", "It never fits a message with one of these", "text", "\n".join(spec["cues"]["exclude"]), None),
            ("contexts", "Where it applies", "checks", [c["id"] for c in spec["contexts"] if c["relation"] == "include"], list(names.items()))], save,
            "The earlier wording stays in its history. If it is used in chats, its text needs your approval again.")
        self._do(lambda: None)

    def _add_case(self, p):
        notes = self._recent_notes({e["id"] for c in p["spec"]["cases"] for e in c["evidence"]})
        if not notes:
            self.app.announce("There is no other note.")
            return

        def save(v):
            if not v["note"]:
                raise ValueError("choose a note")
            for i in v["note"]:
                self.ctl.add_case(p["id"], self.ctl.pattern(p["id"])["current_rev"], i, v["occurred"])
        form_dialog(self.app, "Add an occasion", [("occurred", "What happened there?", "choice", "yes", HAPPENED), ("note", "The note that tells of it", "checks", [], notes)], save,
                    "Occasions where it did not happen matter just as much.")
        self._do(lambda: None)

    def _add_try(self, p):
        form_dialog(self.app, "Something to try", [("strategy", "What do you want to try?", "entry", "", None), ("prediction", "What do you expect?", "entry", "", None)],
                    lambda v: self.ctl.add_try(p["id"], p["current_rev"], v["strategy"], v["prediction"]), "It is only a plan. How it went comes from what you tell later. It sets no reminder.")
        self._do(lambda: None)

    def _delete(self, p):
        choice = self.app.choose("Delete pattern", f"Delete “{p['spec']['title']}” with its history and everything counted for it? This can't be undone.\n\n"
                                 f"The {plural(sum(len(c['evidence']) for c in p['spec']['cases']), 'note')} it rests on stay in your contexts.", ["Delete it", "Delete and never suggest it again", "Cancel"])
        if choice in ("Delete it", "Delete and never suggest it again"):
            self.view = "list"
            self._do(lambda: self.ctl.delete_pattern(p["id"], choice != "Delete it"), "Pattern deleted", keep=False)

    # ------------------------------------------------------------------ the review after a session
    def _progress_text(self, run):
        every = [*run.batches, *run.challenges]
        return f"{sum(b.state == 'done' for b in every)} of {plural(len(every), 'request')} answered."

    def _coverage(self, run):
        c = run.coverage
        out = [f"{plural(c['events'], 'occasion')} in your contexts, {c['new_events']} not looked at before."]
        if c["patterns"]:
            out.append(f"{c['checked']} of {plural(c['patterns'], 'pattern')} checked, {c['waiting']} need another look.")
        if c["pages"]:
            out.append(f"{c['pages_done']} of {plural(c['pages'], 'page')} of occasions read by the sub-agent.")
        if c["failed"]:
            out.append(f"{plural(c['failed'], 'request')} without a usable answer. What was in them isn't covered.")
        if c.get("partial"):
            out.append(f"Some details in {plural(c['partial'], 'answer')} could not be verified. Findings may be missing or incomplete.")
        if c["deferred"]:
            out.append(f"{plural(c['deferred'], 'more request')} didn't fit into this round. They come with the next review.")
        if c.get("too_few"):
            out.append(f"{plural(c['too_few'], 'possible finding')} left out, because too few occasions tell of it.")
        if c.get("refuted"):
            out.append(f"{plural(c['refuted'], 'finding')} left out after the second reading.")
        return out

    def _review(self):
        run, t = self.ctl.pattern_run, self.theme
        self._heading("Pattern review", 8)
        self._para("Your session is saved. This is separate, and you can leave it at any point.", "Muted.TLabel")
        for line in self._coverage(run):
            self._para(line)
        if run.coverage.get("blocked_reason"):
            self._para(f"Only this computer looked at it: {run.coverage['blocked_reason']}", "Muted.TLabel")
        if run.state == "running":
            self.progress = self._para(self._progress_text(run), "Heading.TLabel")
            self._para("You can go on writing; a chat goes first.", "Muted.TLabel")
            self._buttons(("Stop", lambda: self._do(self.ctl.stop_pattern_review)))
        elif run.state in ("review", "challenge"):
            self._review_requests(run)
        elif run.state == "incomplete":
            self._heading("It isn't finished")
            for b in run.waiting:
                self._para(f"• {px.PURPOSES[b.purpose].capitalize()}: {FAILED[b.state]}")
            if any(b.state == "unknown" for b in run.waiting):
                self._para("Where no answer arrived, trying again may send the same text a second time.", "Muted.TLabel")
            again = ("Prepare it again", lambda: self._do(lambda: self.ctl.prepare_pattern_review(run.commit_id, run.excluded)), "Accent.TButton") if any(b.state == "stale" for b in run.waiting) else \
                (f"Try {plural(len(run.waiting), 'request')} again", lambda: self._do(self.ctl.approve_pattern_review), "Accent.TButton")
            self._buttons(again, ("Go on without them", lambda: self._do(self.ctl.finish_pattern_review_early)), ("Later", self._leave_review))
        elif run.state == "differences":
            self._differences(run)
        else:
            self._heading("Done")
            saved = run.coverage.get("saved", 0)
            self._para(f"{plural(saved, 'change')} saved." if saved else "Nothing needs your decision.")
            for title in run.skipped:
                self._para(f"Not saved, because a note it rests on changed meanwhile: {title}")
            self._para("Undo what was added on the session's summary page takes this back too, except what you change from now on.", "Muted.TLabel")
            self._buttons(("All patterns", self._leave_review))
        t.frame(self.body, height=t.s(8)).pack()

    def _review_requests(self, run):
        t = self.theme
        if run.state == "review":
            self._heading("Contexts in this review")
            get = self._context_ticks([i for _, i in self._review_contexts(run)])

            def again():
                keep = set(get())
                self._do(lambda: self.ctl.prepare_pattern_review(run.commit_id, [c["id"] for c, _, on in self.ctl.pattern_contexts() if on and c["id"] not in keep]))
            self._para("Leaving one out also leaves out every note that is in it as well. Only contexts for automatic use can take part.", "Muted.TLabel")
            self._buttons(("Use these contexts", again), top=4)
        else:
            self._heading("A second reading")
            self._para("The first answers are back. Before anything is suggested to you, another conversation looks for what speaks against it. It isn't told what the first one concluded about effects and causes.")
        note_panel(t, self.body, SEND_NOTE)
        show_destination(t, self.body, run.destination)
        self._buttons((f"Send {plural(len(run.waiting), 'request')}", lambda: self._do(self.ctl.approve_pattern_review, keep=False), "Accent.TButton"),
                      *([("Go on without it", lambda: self._do(self.ctl.finish_pattern_review_early))] if run.state == "challenge" else []), ("Not now", self._leave_review))
        if run.state == "review":
            self._para("If something is found, a second reading follows, and you see that request first too.", "Muted.TLabel")
        for n, b in enumerate(run.waiting, 1):
            self._request(b, f"{n}. {px.PURPOSES[b.purpose][0].upper() + px.PURPOSES[b.purpose][1:]}")

    def _review_contexts(self, run):
        return [(label, c["id"]) for c, label, _ in self.ctl.pattern_contexts() if c["id"] in run.contexts]

    def _leave_review(self):
        self.ctl.drop_pattern_review()
        self._go("list")

    def _differences(self, run):
        names = self._names()
        self._heading("For you to decide")
        for c in run.changes:
            card = self._card()
            what = {"new": "New", "update": "Something new about", "state": "A change of state", "relation": "Two that come together"}[c.kind]
            self._para(f"{what}: {c.title}", "Heading.TLabel", card, 0)
            if c.kind == "state":
                self._para(STATE_ACTIONS[c.value][0], parent=card, pad=0)
            if c.kind == "relation":
                self._para(f"{c.why} That doesn't make one the cause of the other.", parent=card, pad=0)
            if c.kind in ("new", "update"):
                old = self.ctl.pattern(c.pattern) if c.pattern else None
                if old and old["spec"]["claim"] != c.spec["claim"]:
                    self._para(f"Until now: {old['spec']['claim']}", "Muted.TLabel", card, 0)
                self._para(c.spec["claim"], parent=card, pad=0)
                if old:
                    self._para("Until now: " + " ".join(rules.evidence_text(old["counts"])), "Muted.TLabel", card, 0)
                for line in rules.evidence_text(rules.counts(c.spec)):
                    self._para(line, parent=card, pad=0)
                self._para("In: " + ", ".join(names[x["id"]] for x in c.spec["contexts"] if x["id"] in names), "Muted.TLabel", card, 0)
                have = {x["key"] for x in old["spec"]["cases"]} if old else set()
                for x in c.spec["cases"]:
                    if x["key"] not in have:
                        for e in x["evidence"]:
                            self._para(f"• {personal_repo.date_label(e['date'])} · {HAPPENED[x['occurred']]} · {e['text']}", parent=card, pad=0)
                for n in c.notes:
                    self._para(n, "Muted.TLabel", card, 0)
                if c.card:
                    self._para(f"In a chat the main agent would then read: {c.card}", "Muted.TLabel", card, 0)
            options = {"new": {"explore": "Keep it to look at", "agree": "It fits me", "leave": "Leave it", "reject": "No, and don't suggest it again"},
                       "update": {"accept": "Take it over", "leave": "Leave it as it is"}}.get(c.kind, {"accept": "Yes", "leave": "No"})
            var = tk.StringVar(value=c.choice)
            for value, label in options.items():
                ttk.Radiobutton(card, text=label, value=value, variable=var, command=lambda c=c, var=var: self.ctl.choose_change(c.id, var.get())).pack(anchor="w")
            if c.kind in ("new", "update"):
                self._buttons(("Change the wording…", lambda c=c: self._reword(c), "Link.TButton"), parent=card, pad=0, top=0)
        self._buttons(("Save to this device", self._publish, "Accent.TButton"), ("Save, and leave the rest", lambda: self._publish(True)), ("Later", self._leave_review))

    def _reword(self, c):
        names = self._names()

        def save(v):
            if not v["title"].strip() or not v["claim"].strip():
                raise ValueError("both need some text")
            if not v["contexts"]:
                raise ValueError("choose at least one context")
            narrower = v["contexts"] if set(v["contexts"]) != {x["id"] for x in c.spec["contexts"]} else None
            self.ctl.choose_change(c.id, c.choice or ("explore" if c.kind == "new" else "accept"), v["title"], v["claim"], narrower)
        form_dialog(self.app, "Change the wording", [("title", "A short name", "entry", c.spec["title"], None), ("claim", "What keeps happening, and when", "text", c.spec["claim"], None),
                    ("contexts", "Where it applies. Without one, the occasions told only there no longer count.", "checks", [x["id"] for x in c.spec["contexts"]],
                     [(x["id"], names[x["id"]]) for x in c.spec["contexts"] if x["id"] in names])], save)
        self._do(lambda: None)

    def _publish(self, leave_rest=False):
        self._do(lambda: self.ctl.publish_pattern_review(leave_rest), "Saved to this device", keep=False)

    # ------------------------------------------------------------------ an investigation
    def _investigate(self):
        inv = self.ctl.investigation
        self._heading(inv.question, 8)
        if inv.state != "running":
            self._buttons(("Practice this", lambda: self.app.show_page("second_take", from_pattern=True,
                           scene=Scene(mode=MODES[3], objective=inv.question)), "Link.TButton"), top=0)
        self._para("Nothing of this is saved until you decide.", "Muted.TLabel")
        if inv.partial_answers:
            self._para("Some details from the sub-agent could not be verified. This investigation may be incomplete.")
        if inv.batch and inv.batch.state not in ("done", "waiting") and inv.state != "running":
            self._para(f"The last request: {FAILED[inv.batch.state]}." + (" Sending it again may send the same text a second time." if inv.batch.state == "unknown" else ""))
        {"scope": self._step, "reconstruct": self._step, "challenge": self._step, "conclude": self._step, "running": self._waiting, "evidence": self._scope, "table": self._table,
         "question": self._question, "decide": self._outcome, "too_little": self._too_little}[inv.state](inv)
        if inv.state != "decide":
            self._buttons(("Discard this investigation", self._discard, "Link.TButton"), top=16)

    def _discard(self):
        self.view = "list"
        self._do(lambda: self.ctl.decide_investigation("discard"), "Discarded", keep=False)

    def _waiting(self, inv):
        self._para("Waiting for the sub-agent…", "Heading.TLabel")
        self._buttons(("Stop", lambda: self._do(self.ctl.stop_investigation)))

    def _step(self, inv):
        what = {"scope": "First: make the question precise. The request holds only the names and descriptions of your contexts.",
                "reconstruct": f"Next: compare {plural(len(inv.events), 'occasion')}." + (f" {inv.left_out} more didn't fit and are left out." if inv.left_out else ""),
                "challenge": "Next: another conversation looks for what speaks against it. It isn't told the explanations so far.",
                "conclude": "Last: go over the finding again with your answer."}[inv.state]
        self._para(what)
        left = {"scope": "Two more follow, then up to one after your answer.", "reconstruct": "One more follows, then up to one after your answer."}.get(inv.state, "")
        self._para(f"{plural(inv.calls, 'request')} sent so far. {left}".strip(), "Muted.TLabel")
        note_panel(self.theme, self.body, SEND_NOTE)
        show_destination(self.theme, self.body, inv.destination)
        buttons = [("Send this request", lambda: self._do(self.ctl.approve_investigation_step, keep=False), "Accent.TButton")]
        if inv.state == "reconstruct" and inv.left_out and not inv.more:
            buttons.append(("Include more (a longer request)", lambda: self._do(lambda: self.ctl.investigate_in(more=True))))
        self._buttons(*buttons)
        self._request(inv.batch, "What will be sent")

    def _scope(self, inv):
        t = self.theme
        self._heading("What exactly are you asking?")
        if inv.scope.get("premise"):
            self._para(f"To check first: {inv.scope['premise']}")
        if inv.scope.get("exception"):
            self._para(f"What would speak against it: {inv.scope['exception']}")
        boxes = {}
        for key, label in (("unit", "One occasion is"), ("rule", "It counts when, even if it doesn't happen")):
            self._para(label, "Muted.TLabel")
            boxes[key] = ttk.Entry(self.body, font=t.fonts["label"])
            boxes[key].insert(0, inv.scope.get(key, ""))
            boxes[key].pack(fill="x", padx=t.s(24))
        self._heading("Where to look")
        self._para("At most ten contexts. The ticked ones were suggested from their names and descriptions.", "Muted.TLabel")
        get = self._context_ticks(inv.scope.get("sections", []))
        self._buttons(("Show me the next request", lambda: self._do(lambda: self.ctl.investigate_in(get(), boxes["unit"].get(), boxes["rule"].get()), keep=False), "Accent.TButton"))

    def _finding(self, inv):
        self._para(inv.spec["claim"])
        for line in rules.evidence_text(rules.counts(inv.spec)):
            self._para(line)
        if inv.alternatives:
            self._heading("Other explanations")
            for x in inv.alternatives:
                self._para(f"• {x}")
        if inv.exceptions:
            self._heading("What doesn't fit")
            for x in inv.exceptions:
                self._para(f"• {x['text']}")

    def _table(self, inv):
        self._heading("The occasions side by side")
        self._para("Correct what is wrong before a conclusion is drawn.", "Muted.TLabel")
        for c in inv.spec["cases"]:
            card = self._card()
            for e in c["evidence"]:
                self._para(f"{personal_repo.date_label(e['date'])} · {e['text']}", parent=card, pad=0)
            effects = [f"{rules.DIMENSIONS.get(i['dimension'], i['dimension'])}: {i['outcome'] or i['direction']}" for i in c["impacts"]]
            self._para(" · ".join([HAPPENED[c["occurred"]], *effects]), "Muted.TLabel", card, 0)
            key = c["key"]
            self._buttons(*[(label, lambda k=key, v=v: self._do(lambda: self.ctl.set_investigated_case(k, v))) for v, label in
                            (("yes", "It happened"), ("no", "It didn't happen"), ("unknown", "I don't know")) if v != c["occurred"]],
                          ("Can't be compared", lambda k=key: self._do(lambda: self.ctl.set_investigated_case(k, remove=True))), parent=card, pad=0, top=4)
        self._heading("What it looks like so far")
        self._finding(inv)
        self._buttons(("Look for what speaks against it", lambda: self._do(self.ctl.challenge_investigation, keep=False), "Accent.TButton"))

    def _question(self, inv):
        t = self.theme
        self._finding(inv)
        self._heading("One question")
        self._para(inv.asked)
        self.answer = box = text_box(t, self.body, "", 4)
        box.pack(fill="x", padx=t.s(24), pady=(t.s(4), 0))
        names, occasions = self._names(), {c["key"]: f"{personal_repo.date_label(c['date'])} · {(c['evidence'][0]['text'] if c['evidence'] else c['label'])[:60]}" for c in inv.spec["cases"]}
        keep = tk.BooleanVar(value=False)
        ttk.Checkbutton(self.body, text="Also save my answer as a note", variable=keep).pack(anchor="w", padx=t.s(24), pady=(t.s(4), 0))
        self._para("Only a saved note can change what is counted. Otherwise your answer just helps with the wording.", "Muted.TLabel")
        picks = []
        for label, options in (("In", list(names.values())), ("It is about", ["no occasion in particular", *occasions.values()])):
            row = t.frame(self.body)
            row.pack(fill="x", padx=t.s(24), pady=(t.s(4), 0))
            ttk.Label(row, text=label, width=12).pack(side="left")
            pick = ttk.Combobox(row, values=options, state="readonly", font=t.fonts["label"])
            used = [names[c["id"]] for c in inv.spec["contexts"] if c["id"] in names]
            pick.current(options.index(used[0]) if label == "In" and used else 0)
            pick.pack(side="left", fill="x", expand=True)
            picks.append(pick)

        def answer():
            where = list(names)[picks[0].current()] if keep.get() else None
            about = ["", *occasions][picks[1].current()]
            self._do(lambda: self.ctl.answer_investigation(box.get("1.0", "end-1c"), where, about), keep=False)
        self._buttons(("Go on with my answer", answer, "Accent.TButton"), ("Go on without an answer", lambda: self._do(self.ctl.skip_investigation_question)))

    def _outcome(self, inv):
        for key, label in (("strongest", "Best supported"), ("exception", "What doesn't fit"), ("remaining", "Still uncertain"), ("changed", "What your answer changed")):
            if inv.result.get(key):
                self._para(f"{label}: {inv.result[key]}")
        if not inv.result and inv.unknown:
            self._para(f"Still open: {inv.unknown}")
        self._heading("The finding")
        self._finding(inv)
        if inv.verdict in ("unclear", "reject"):
            self._para("The second reading wasn't convinced by it.")
        self._heading("Does this fit you?")
        self._buttons(("Agree", lambda: self._end(inv, "agree"), "Accent.TButton"), ("Partly", lambda: self._end(inv, "partly")), ("Disagree", lambda: self._end(inv, "disagree")),
                      ("Narrow it…", lambda: self._narrow(inv)), ("Explore further", lambda: self._end(inv, "explore")), ("Discard", self._discard))
        self._para("Agree, Partly and Narrow save it to this device. Using it in a chat is a separate choice.", "Muted.TLabel")

    def _end(self, inv, decision, **kw):
        def end():
            pid = self.ctl.decide_investigation(decision, **kw)
            if pid:
                self.selected, self.view = pid, "detail"
        self._do(end, {"agree": "Saved", "partly": "Saved", "narrow": "Saved", "disagree": "It won't be suggested again"}.get(decision, ""), keep=False)

    def _narrow(self, inv):
        names, chosen = self._names(), {}
        form_dialog(self.app, "Narrow it", [("claim", "What holds, and under which circumstances", "text", inv.spec["claim"], None),
                    ("contexts", "Where it applies", "checks", [c["id"] for c in inv.spec["contexts"]], [(c["id"], names[c["id"]]) for c in inv.spec["contexts"] if c["id"] in names])],
                    lambda v: chosen.update(v))
        if chosen:
            self._end(inv, "narrow", claim=chosen["claim"].strip() or None, contexts=chosen["contexts"] or None)

    def _too_little(self, inv):
        self._heading("There isn't enough to say")
        self._para(inv.unknown)
        self._para("That is a result too: nothing is concluded from it.", "Muted.TLabel")
        self._buttons(("Look somewhere else", lambda: self._do(lambda: self.ctl.decide_investigation("explore"), keep=False)))
