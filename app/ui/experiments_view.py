"""The Experiments page: what the user is trying out, what they noted, how it ended and what they kept from it.

Three views in one page: `list` with its tabs, `detail` (one experiment) and `chain` (one question). A detail is made of parts that are drawn again only when
what they show changed, so a note being typed, the cursor, the focus and the reading position stay where they are. The page sends intents and shows
plain text. The one request that can leave this computer is shown word for word first."""
import tkinter as tk
from tkinter import ttk

from app import clock, personal_repo
from app import experiment_rules as rules
from app import experiment_summary as summaries
from app.ui.pages import page_header
from app.ui.patterns_view import form_dialog
from app.ui.remote_preview import _dialog, _page, _run, box_height, note_panel, show_destination, text_box
from app.ui.widgets import ScrollPage, WrapLabel, clear, flow_buttons

TABS = (("active", "Active"), ("suggested", "Suggested"), ("completed", "Completed"), ("discoveries", "Discoveries"))
SHOWN = {"done": "Finished and abandoned", "finished": "Finished", "abandoned": "Abandoned", "archived": "Archived"}
SUMMARY = {"saved": "summary saved", "running": "summary being written", "draft": "summary waiting for you", "unknown": "summary may have been received", "failed": "summary not written", "": "no summary"}
STATUS = {"running": "The sub-agent is writing the summary. You can leave this page.", "cancelled": "Stopped before anything was sent.",
          "failed": "No usable answer came back. Your reflection is unchanged.", "unknown": "The provider may have received the request, but no answer was kept. It isn't sent again unless you ask.",
          "stale": "An entry changed or the experiment was reopened while this was written, so the answer isn't used."}
SEND_NOTE = ("Nothing has been sent yet. The sub-agent gets only the text below, once, as a new conversation with no tools and no web search. It holds your own words, names and "
             "details included. Take out what you don't want to share. A record of the call can stay with the provider and its app on this computer.")
DONE = ("finished", "abandoned")


def short(text, n=110):
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1] + "…"


def distinct(options):
    """A list picks by its label, so two of the same name get a number."""
    seen, out = {}, {}
    for key, label in options.items():
        seen[label] = seen.get(label, 0) + 1
        out[key] = label if seen[label] == 1 else f"{label} ({seen[label]})"
    return out


def plan_dialog(app, title, found, save, about="", reason=False):
    """The one editor for every plan. `found`: {"plan", "measures", "title"}. `save(plan, measures, title, values)` may raise; the dialog stays open then."""
    p, measures = found["plan"], found.get("measures") or []
    fields = [("question", "What do you want to find out?", "text", p.get("question") or "", None), ("activity", "What will you try? Something small and safe that you can stop at any time.", "text", p.get("activity") or "", None),
              ("prediction", "What do you expect? (optional)", "text", p.get("prediction") or "", None), ("format", "Kind", "choice", p.get("format") or "one", rules.FORMATS),
              ("cue", "When, or in which situation? (optional)", "entry", p.get("cue") or "", None), ("target", "How often? (optional, you can stop earlier)", "entry", rules.number(p["target"]) if p.get("target") else "", None),
              ("partly_counts", "Does a partly tried occasion count toward it?", "choice", int(bool(p.get("partly_counts"))), {0: "No, it is shown separately", 1: "Yes"}),
              ("measures", "What to note each time (optional). " + rules.MEASURE_HELP, "text", rules.measure_lines(measures), None),
              ("belief", "What do you believe about it now? (optional)", "text", p.get("belief") or "", None), ("effort", "Effort (optional)", "entry", p.get("effort") or "", None),
              ("comparison", "If you compare two ways, name them and what should stay the same (optional)", "text", p.get("comparison") or "", None),
              ("stopping", "When would you stop? (optional)", "entry", p.get("stopping") or "", None), ("title", "Short name (optional)", "entry", found.get("title") or "", None)]
    if reason:
        fields.append(("reason", "What changed? (optional) Earlier entries keep the plan they were made under.", "entry", "", None))

    def submit(v):
        plan = {**{k: p.get(k) for k in ("alternatives", "prediction_by", "observed", "unit")}, **{k: v[k] for k in ("question", "activity", "prediction", "format", "cue", "target", "partly_counts", "belief", "effort",
                                                                                                                "comparison", "stopping")}}
        save(plan, rules.read_measures(v["measures"], measures), v["title"], v)
    form_dialog(app, title, fields, submit, about)


def start_dialog(app, found, origin="user", done=None):
    """A new experiment from anywhere. Saving the plan accepts it unless the user keeps it as a draft."""
    session_only = app.ctl.current.persistence == "session_only"
    out = {}

    def save(plan, measures, title, v):
        if "eid" not in out:
            out["eid"] = app.ctl.create_experiment(plan, measures, title, origin, found.get("sources") or (), session_only)
        app.ctl.accept_experiment(out["eid"], app.ctl.experiment(out["eid"])["version"])
    plan_dialog(app, "New experiment", found, save, "Saving adds the plan to Active with zero attempts. It starts no timer and no reminder, and nothing is sent." + (
        " This chat is session-only, so the experiment stays in memory until you choose “Save to this device”." if session_only else ""))
    if "eid" in out:
        app.announce("Added to Experiments")
        if done:
            done(out["eid"])


def attempt_dialog(app, x, entry=None, text="", status="tried", save=None):
    """One occasion. `entry`: the one to correct. Its values are asked by the plan it was made under."""
    rev = entry["plan_rev"] if entry else x["plan_rev"]
    measures = [m for m in x["measures"] if m["rev"] == rev]
    raw = app.ctl._raw_values(entry) if entry else {}
    e = entry or {"status": status, "date": clock.today().isoformat(), "outcome": text, "effort": "", "circumstances": "", "condition": "", "prediction": "", "prediction_when": "before", "amount": None}
    fields = [("status", "What happened?", "choice", e["status"], rules.ATTEMPTS), ("date", "Day (2026-05-31, 2026-05, 2026 or empty)", "entry", e["date"], None),
              ("outcome", "In your words", "text", e["outcome"], None)]
    asked = {}
    for n, m in enumerate(measures):
        for point in m["points"]:
            key, value = f"v{n}{point}", raw.get((m["key"], point))
            asked[key] = (m["key"], point)
            ends = f" ({rules.number(m['low'])}{' ' + m['low_label'] if m['low_label'] else ''} to {rules.number(m['high'])}{' ' + m['high_label'] if m['high_label'] else ''})" if m["type"] == "scale" else f" ({m['unit']})" if m["unit"] else ""
            label = m["label"] + (f", {point}" if len(m["points"]) > 1 else "") + ends
            if m["type"] == "yesno":
                fields.append((key, label, "choice", {True: "yes", False: "no"}.get(value, ""), {"": "I don't know", "yes": "Yes", "no": "No"}))
            elif m["type"] == "choice":
                fields.append((key, label, "choice", value or "", {"": "I don't know", **{c: c for c in m["choices"]}}))
            else:
                fields.append((key, label + ". Empty means unknown.", "entry", "" if value is None else rules.number(value) if isinstance(value, float) else str(value), None))
    if x["plan"]["unit"] != "attempts":
        fields.append(("amount", f"How many {x['plan']['unit']}? (optional)", "entry", "" if e["amount"] is None else rules.number(e["amount"]), None))
    if x["plan"]["comparison"] or e["condition"]:
        fields.append(("condition", "Which way did you do it?", "entry", e["condition"], None))
    fields += [("prediction", "What did you expect this time? (optional)", "entry", e["prediction"], None),
               ("prediction_when", "When did you expect that?", "choice", e["prediction_when"] or "before", {"before": "Before I started", "later": "I remember it now"}),
               ("effort", "How much effort did it take? (optional)", "entry", e["effort"], None), ("circumstances", "Anything else that played a part? (optional)", "text", e["circumstances"], None)]
    others = {a["id"]: f"Maybe the same as {personal_repo.date_label(a['date'])} · {short(a['outcome'] or rules.ATTEMPTS[a['status']], 50)}" for a in x["attempts"] if entry is None or a["id"] != entry["id"]}
    if entry is None and others:
        fields.append(("maybe", "Is this an occasion of its own?", "choice", "", distinct({"": "Yes, it hasn't been noted yet", **others})))
    about = f"This entry follows version {rev} of the plan." if len(x["plans"]) > 1 else ""

    def submit(v):
        data = {**v, "values": {k: v[i] for i, k in asked.items()}}
        save(data)
    form_dialog(app, "Correct this occasion" if entry else "What happened", fields, submit, about)


class ExperimentsPage:
    def __init__(self, parent, app):
        self.app, self.ctl, self.theme = app, app.ctl, app.theme
        t = self.theme
        self.frame = t.frame(parent)
        page_header(self, "Experiments")
        self.scroll = ScrollPage(self.frame, t, max_width=t.s(820))
        self.scroll.outer.pack(fill="both", expand=True)
        self.body = self.scroll.body
        self.view, self.tab, self.selected, self.shown = "list", "active", None, "done"
        self.grouped, self.query = tk.BooleanVar(value=False), tk.StringVar()
        self.parts, self.seen, self.notes = {}, {}, {}
        self.dictating = self.box = None
        self.query.trace_add("write", lambda *_: self.view == "list" and self._rows())

    # ------------------------------------------------------------------ which view
    def refresh(self, view=None, select=None, tab=None, chain=None):
        self._keep_text()
        clear(self.body)
        self.parts, self.seen, self.box = {}, {}, None
        if select:
            self.selected, view = select, "detail"
        if chain:
            self.selected, view = chain, "chain"
        self.view, self.tab = view or self.view, tab or self.tab
        if self.view == "detail" and self.ctl.experiment(self.selected) is None or self.view == "chain" and self.ctl.chain(self.selected) is None:
            self.view = "list"
        if self.view != "list":
            self._buttons(self.body, ("← All experiments", lambda: self._go("list"), "Link.TButton"), top=8)
        {"list": self._list, "detail": self._detail, "chain": self._chain}[self.view]()
        self.theme.frame(self.body, height=self.theme.s(24)).pack()

    def _go(self, view=None, **kw):
        self._stop_dictation()
        self.refresh(view, **kw)
        self.scroll.to_top()
        self.heading.focus_set()

    def on_changed(self, data):
        """Something was stored. Only what shows it is drawn again."""
        if self.app.page_name != "experiments":
            return
        if self.view == "detail" and self.ctl.experiment(self.selected):
            self._update()
        elif self.view == "list" and "rows" in self.parts:
            self._tabs()
            self._rows()
        else:
            self._keep_place(self.refresh)

    # ------------------------------------------------------------------ building blocks
    def _heading(self, parent, text, top=16):
        t = self.theme
        WrapLabel(parent, text=text, style="Heading.TLabel").pack(fill="x", padx=t.s(24), pady=(t.s(top), t.s(2)))

    def _para(self, parent, text, style="TLabel", pad=24):
        label = WrapLabel(parent, text=text, style=style)
        label.pack(fill="x", padx=self.theme.s(pad))
        return label

    def _buttons(self, parent, *buttons, top=8, pad=24):
        t = self.theme
        row = t.frame(parent)
        row.pack(fill="x", padx=t.s(pad), pady=(t.s(top), 0))
        widgets = [ttk.Button(row, text=label, command=command, style=style[0] if style else "TButton", width=0) for label, command, *style in buttons]
        flow_buttons(row, widgets, t.s(8))
        return widgets

    def _card(self, parent):
        t = self.theme
        card = t.frame(parent, highlightthickness=1)
        t.paint(card, highlightbackground="border")
        card.pack(fill="x", padx=t.s(24), pady=t.s(4))
        inner = t.frame(card)
        inner.pack(fill="x", padx=t.s(12), pady=t.s(8))
        return inner

    def _do(self, action, message=""):
        try:
            out = action()
        except (ValueError, RuntimeError, personal_repo.Conflict) as e:
            self.app.announce(str(e))
            return None
        if message:
            self.app.announce(message)
        self.app.pump()
        return True if out is None else out

    def _keep_place(self, draw):
        """Draws, then puts the part that was at the top of the window back there."""
        canvas = self.scroll.canvas
        y = canvas.canvasy(0)
        anchor = next((f for f in self.parts.values() if f.winfo_exists() and f.winfo_y() + f.winfo_height() > y), None)
        offset = y - anchor.winfo_y() if anchor else y
        draw()
        self.body.update_idletasks()
        self.scroll._on_body(None)
        at = (anchor.winfo_y() if anchor and anchor.winfo_exists() else 0) + offset
        canvas.yview_moveto(max(at, 0) / max(self.body.winfo_reqheight(), 1))

    # ------------------------------------------------------------------ the list
    def _list(self):
        t = self.theme
        self._para(self.body, "Try something small, note what happened and decide yourself what it means. You can stop at any time. Everything stays on this computer unless you send it.", "Muted.TLabel")
        self._buttons(self.body, ("New experiment…", self._new, "Accent.TButton"))
        self.parts["tabs"] = t.frame(self.body)
        self.parts["tabs"].pack(fill="x", pady=(t.s(8), 0))
        find = t.frame(self.body)
        find.pack(fill="x", padx=t.s(24), pady=(t.s(8), 0))
        ttk.Label(find, text="Search").pack(side="left")
        ttk.Entry(find, textvariable=self.query, font=t.fonts["label"], width=24).pack(side="left", padx=(t.s(8), t.s(12)))
        ttk.Checkbutton(find, text="Group by question", variable=self.grouped, command=self._rows).pack(side="left")
        self.parts["rows"] = t.frame(self.body)
        self.parts["rows"].pack(fill="x")
        self._tabs()
        self._rows()

    def _tabs(self):
        clear(self.parts["tabs"])
        n = {"active": sum(e["state"] not in DONE and not e["archived_utc"] for e in self.ctl.experiments()), "suggested": len(self.ctl.suggested_experiments())}
        self._buttons(self.parts["tabs"], *((label + (f" ({n[key]})" if n.get(key) else ""), lambda k=key: self._go(tab=k), "Accent.TButton" if key == self.tab else "TButton") for key, label in TABS), top=0)

    def _rows(self):
        box = self.parts.get("rows")
        if box is None or not box.winfo_exists():
            return
        clear(box)
        if self.tab == "suggested":
            self._suggested(box)
        elif self.tab == "discoveries":
            self._discoveries(box)
        else:
            self._experiments(box)

    def _experiments(self, box):
        every = self.ctl.search_experiments(self.query.get())
        if self.tab == "completed":
            pick = ttk.Combobox(box, values=list(SHOWN.values()), state="readonly", width=24, font=self.theme.fonts["label"])
            pick.set(SHOWN[self.shown])
            pick.pack(anchor="w", padx=self.theme.s(24), pady=(self.theme.s(8), 0))

            def choose(_e):
                self.shown = next(k for k, v in SHOWN.items() if v == pick.get())
                self._rows()
            pick.bind("<<ComboboxSelected>>", choose)
            rows = [e for e in every if (bool(e["archived_utc"]) if self.shown == "archived" else e["state"] in (DONE if self.shown == "done" else (self.shown,)) and not e["archived_utc"])]
        else:
            rows = [e for e in every if e["state"] not in DONE and not e["archived_utc"]]
        if not rows:
            self._para(box, "Nothing matches." if self.query.get().strip() else "Nothing here yet. A question you're curious about is enough to start." if self.tab == "active" else "Nothing here.", "Muted.TLabel")
            return
        if not self.grouped.get():
            for e in rows:
                self._row(box, e)
            return
        ids = {e["id"] for e in rows}
        for c in self.ctl.chains():
            members = [e for e in c["members"] if e["id"] in ids]
            if members:
                self._chain_row(box, c)
                for e in members:
                    self._row(box, e)
        alone = [e for e in rows if not e["chain_id"]]
        if alone:
            self._heading(box, "On their own")
            for e in alone:
                self._row(box, e)

    def _chain_row(self, box, c):
        self._buttons(box, (short(c["question"], 80), lambda: self._go(chain=c["id"]), "Link.TButton"), top=12)
        text = " · ".join([rules.plural(len(c["members"]), "experiment"), f"{c['active']} active", f"{c['open']} not finished", rules.CHAIN_STATES[c["status"]].lower()])
        self._para(box, text + (f" · {short(c['understanding'], 90)}" if c["understanding"] and c["current"] else " · what you made of it needs another look" if c["understanding"] else ""), "Muted.TLabel")

    def _row(self, box, e):
        t, card = self.theme, self._card(box)
        head = t.frame(card)
        head.pack(fill="x")
        marks = [rules.STATES[e["state"]], "only until you close the app" if e["temporary"] else "", "reflection begun" if e["reflecting"] else "", SUMMARY[e["summary"]] if e["state"] in DONE else ""]
        ttk.Label(head, text=" · ".join(m for m in marks if m), style="Muted.TLabel").pack(side="right")
        ttk.Button(head, text=short(e["title"], 60), style="Link.TButton", command=lambda: self._go(select=e["id"])).pack(side="left")
        self._para(card, short(e["activity"]), pad=0)
        self._para(card, e["progress_text"], "Muted.TLabel", 0)
        if e["fraction"] is not None and e["state"] not in DONE:
            ttk.Progressbar(card, maximum=1.0, value=e["fraction"]).pack(fill="x", pady=(t.s(4), 0))
        if e["last_note"]:
            self._para(card, f"Last note: {short(e['last_note'])}", "Muted.TLabel", 0)

    def _new(self, found=None, origin="user"):
        start_dialog(self.app, found or {"plan": {}, "measures": []}, origin, lambda eid: self._go(select=eid))

    # ------------------------------------------------------------------ suggested
    def _suggested(self, box):
        if self.ctl.pref("experiment_offers") != "1":
            self._para(box, "Suggestions that come up by themselves are off. You can allow them occasionally in Settings → AI agents.", "Muted.TLabel")
        offers = self.ctl.suggested_experiments()
        if not offers:
            self._para(box, "Nothing is waiting here.", "Muted.TLabel")
        for o in offers:
            card, p = self._card(box), o["payload"]["plan"]
            self._para(card, p["question"], "Heading.TLabel", 0)
            self._para(card, p["activity"] or "The activity is still open.", pad=0)
            for text in ((f"Why: {o['payload']['why']}" if o["payload"].get("why") else ""), f"Effort: {p['effort']}" if p.get("effort") else "", f"Open until {personal_repo.date_label(o['expires_utc'][:10])}" if o["state"] == "shown" else "You kept this for later."):
                if text:
                    self._para(card, text, "Muted.TLabel", 0)
            self._buttons(card, *offer_buttons(self.app, o, lambda eid: self._go(select=eid)), pad=0)

    # ------------------------------------------------------------------ discoveries
    def _discoveries(self, box):
        rows, topic = self.ctl.discoveries(), None
        words = self.query.get().casefold().split()
        rows = [d for d in rows if all(w in f"{d['text']} {d['topic']} {d['scope']}".casefold() for w in words)]
        if not rows:
            self._para(box, "What you keep from a finished experiment comes here, in your words.", "Muted.TLabel")
        for d in rows:
            if d["topic"] != topic:
                topic = d["topic"]
                self._heading(box, topic or "Without a topic")
            self._discovery(box, d)

    def _discovery(self, box, d):
        card, did, use = self._card(box), d["id"], d["use"]
        self._para(card, d["text"], pad=0)
        when = " to ".join(personal_repo.date_label(x) for x in dict.fromkeys((d["date_from"], d["date_to"])) if x)
        for text in (f"Applies to: {d['scope']}" if d["scope"] else "", f"You believed before: {d['belief']}" if d["belief"] else "", f"Still open: {d['uncertainty']}" if d["uncertainty"] else "", when,
                     {"disputed": "You disagree with it now.", "retired": "Retired."}.get(d["status"], ""), "" if d["current"] else "Something it rests on changed. It is used nowhere until you review it.",
                     "Used in chats when it fits." if use and use["status"] == "active" else ""):
            if text:
                self._para(card, text, "Muted.TLabel", 0)
        for x in d["links"]:
            self._buttons(card, (("Supported by: " if x["role"] == "support" else "Speaks against it: ") + short(x["title"], 60), lambda i=x["experiment_id"]: self._go(select=i), "Link.TButton"), top=2, pad=0)
        buttons = [("Edit…", lambda: self._edit_discovery(d))]
        if d["status"] == "kept":
            buttons.append(("Disagree", lambda: self._do(lambda: self.ctl.change_discovery(did, d["rev"], kind="change", status="disputed"), "Marked. It is no longer used anywhere")))
            if use and use["status"] == "active":
                buttons.append(("Remove from chats", lambda: self._do(lambda: self.ctl.stop_in_chats("discovery", did), "No longer used in chats")))
            elif d["current"]:
                buttons.append(("Use in chats…", lambda: self._allow("discovery", did)))
            if d["current"] and not d["observation_id"]:
                buttons.append(("Save to a section…", lambda: self._to_history(d)))
            buttons.append(("Retire", lambda: self._do(lambda: self.ctl.change_discovery(did, d["rev"], kind="change", status="retired"), "Retired")))
        else:
            buttons.append(("Keep it again", lambda: self._do(lambda: self.ctl.change_discovery(did, d["rev"], kind="change", status="kept"), "Kept again")))
        buttons += [("History", lambda: self._history_of(d)), ("Delete…", lambda: self._confirm("Delete this discovery?", "Its history and its use in chats go too. The experiment stays.", "Delete",
                                                                                                      lambda: self.ctl.delete_discovery(did)))]
        self._buttons(card, *buttons, pad=0)

    def _discovery_fields(self, d, eids):
        rows = {e["id"]: e for e in self.ctl.experiments() if not e["temporary"]}
        related = [e for i, e in rows.items() if i in eids or e["chain_id"] and e["chain_id"] in {rows[x]["chain_id"] for x in eids if x in rows}]
        have = {x["experiment_id"]: x["role"] for x in d.get("links", ())} or dict.fromkeys(eids, "support")
        names = [(e["id"], e["title"]) for e in related]
        return [("text", "What you found out, in your words", "text", d.get("text", ""), None), ("scope", "Where does it apply? (optional)", "entry", d.get("scope", ""), None),
                ("belief", "What did you believe before? (optional)", "text", d.get("belief", ""), None), ("uncertainty", "What is still open? (optional)", "text", d.get("uncertainty", ""), None),
                ("topic", "Topic (optional)", "entry", d.get("topic", ""), None), ("date_from", "From (optional)", "entry", d.get("date_from", ""), None), ("date_to", "To (optional)", "entry", d.get("date_to", ""), None),
                ("support", "It rests on", "checks", [i for i, r in have.items() if r == "support"], names), ("contrary", "This speaks against it", "checks", [i for i, r in have.items() if r == "contrary"], names)]

    @staticmethod
    def _links(v):
        return [(i, "", "support") for i in v["support"]] + [(i, "", "contrary") for i in v["contrary"] if i not in v["support"]]

    def _keep_discovery(self, x):
        days = sorted(a["date"] for a in rules.happened(x["attempts"]) if a["date"])
        said = next((s["text"] for s in reversed(x["turns"]) if s["speaker"] == "user"), "")
        found = {"text": said, "date_from": days[0] if days else "", "date_to": days[-1] if days else "", "belief": x["plan"]["belief"]}
        form_dialog(self.app, "Keep as a discovery", self._discovery_fields(found, [x["id"]]), lambda v: self.ctl.keep_discovery(v, self._links(v)),
                    "A discovery is your reading of what happened. Keep only what you still think is true. It stays private: using it in a chat is a separate choice.")
        self.app.announce("Discoveries has what you kept.")

    def _edit_discovery(self, d):
        fields = [("kind", "Why do you change it?", "choice", "correction", {"correction": "It was wrong or badly put", "change": "It was right then, and has changed since"})]
        form_dialog(self.app, "Edit the discovery", fields + self._discovery_fields(d, [x["experiment_id"] for x in d["links"]]),
                    lambda v: self.ctl.change_discovery(d["id"], d["rev"], v, v["kind"], links=self._links(v)), "Its use in chats ends with a change. You can allow the new wording afterwards.")

    def _history_of(self, d):
        rows = [f"{h['created_utc'][:10]} · {({'kept': 'kept', 'correction': 'corrected', 'change': 'changed since'})[h['kind']]} · {h['data']['text']}" for h in self.ctl.discovery_history(d["id"])]
        self.app.choose("History of this discovery", "\n\n".join(rows), ["Close"])

    def _sections(self):
        return [(c["id"], label) for c, label, _ in self.ctl.pattern_contexts()]

    def _allow(self, kind, item_id, chosen=()):
        """The user sees and may shorten exactly what an agent would read."""
        try:
            text = self.ctl.excerpt_text(kind, item_id)
        except (ValueError, personal_repo.Conflict) as e:
            self.app.announce(str(e))
            return
        fields = [("text", "What the main agent would read, word for word", "text", text, None), ("contexts", "In conversations about", "checks", list(chosen), self._sections())]
        form_dialog(self.app, "Use this in chats", fields, lambda v: self.ctl.use_in_chats(kind, item_id, v["text"], v["contexts"]),
                    "At most one such text is added when it fits your message. You see it in the request before it is sent and can take it out. If an entry behind it changes, it is withdrawn." + (
                        "" if self.ctl.pref("experiment_chat") == "1" else " Results in chats are still turned off in Settings → AI agents, so nothing happens until you turn them on there."))

    def _to_history(self, d):
        form_dialog(self.app, "Save to a section", [("contexts", "Which sections does it belong to?", "checks", [], self._sections())], lambda v: self.ctl.save_discovery_to_history(d["id"], d["rev"], v["contexts"]),
                    "It becomes a longer-lived note there, with its limits, its dates and the experiment it comes from. It doesn't count as something that happened.")

    # ------------------------------------------------------------------ one experiment
    PARTS = ("head", "note", "entries", "reflect", "result", "plan", "place", "more")

    def _detail(self):
        for name in self.PARTS:
            self.parts[name] = self.theme.frame(self.body)
            self.parts[name].pack(fill="x")
        self._update(first=True)

    def _update(self, first=False):
        """Draws the parts whose contents changed. The note being typed is a part of its own, which only opening or closing the experiment changes."""
        x = self.ctl.experiment(self.selected)
        f = x["finish"]
        shows = {"head": [x[k] for k in ("title", "state", "version", "progress_text", "findings", "temporary", "archived_utc")] + [bool(f), self.ctl.visit is not None],
                 "note": [x["state"]], "entries": [x["attempts"], x["notes"], x["reported"], x["state"]],
                 "reflect": [f and f["id"], x["state"], [(s["id"], s["version"]) for s in x["turns"]]], "result": [x["summaries"], x["saved_holds"], x["use"], x["state"], x["running"]],
                 "plan": [x["plans"], x["state"]], "place": [x["path"], x["chain"], x["children"], x["links"], x["temporary"]], "more": [x["state"], x["archived_utc"], x["temporary"], x["sources"]]}

        def draw():
            order = ("head", "reflect", "result", "entries", "note", "plan", "place", "more") if x["state"] in DONE else self.PARTS
            if self.seen.get("order") != order:                             # once it ended, what the user made of it comes first
                for before, name in zip(order, order[1:]):
                    self.parts[name].pack(fill="x", after=self.parts[before])
                self.seen["order"] = order
            for name in self.PARTS:
                now = repr(shows[name])
                if self.seen.get(name) == now:
                    continue
                box = self.parts[name]
                focused = self._focus_in(box)
                self._keep_text()
                clear(box)
                box.configure(height=1)
                getattr(self, f"_part_{name}")(box, x)
                self.seen[name] = now
                if focused and not first:
                    self._focus_again(box, focused)
        draw() if first else self._keep_place(draw)

    def _focus_in(self, box):
        try:
            w = self.frame.focus_get()
        except KeyError:                                                    # a menu or the list of a combobox
            return None
        return str(w.cget("text")) if isinstance(w, ttk.Button) and str(w).startswith(str(box) + ".") else None

    def _focus_again(self, box, label):
        """A button that was drawn again keeps the focus; when it is gone the title takes it."""
        todo = [box]
        while todo:
            w = todo.pop()
            if isinstance(w, ttk.Button) and w.cget("text") == label:
                w.focus_set()
                return
            todo += w.winfo_children()
        self.heading.focus_set()

    def _part_head(self, box, x):
        eid, v, state = x["id"], x["version"], x["state"]
        WrapLabel(box, text=x["title"], style="Title.TLabel").pack(fill="x", padx=self.theme.s(24), pady=(self.theme.s(8), 0))
        self._para(box, rules.STATES[state] + (f" on {personal_repo.date_label(x['finished_utc'][:10])}" if x["finished_utc"] and state in DONE else "") + (" · archived" if x["archived_utc"] else ""), "Muted.TLabel")
        if x["temporary"]:
            self._para(box, "This is kept in memory only and is gone when you close the app.", "Muted.TLabel")
            self._buttons(box, ("Save to this device", lambda: self._do(lambda: self.ctl.keep_experiment(eid), "Saved to this device, without a link to the chat")), top=4)
        if x["plan"]["question"] != x["title"]:
            self._para(box, x["plan"]["question"])
        self._para(box, f"To try: {x['plan']['activity']}")
        if state != "draft":
            self._heading(box, x["progress_text"] + ".", 10)
            if x["fraction"] is not None and state not in DONE:
                ttk.Progressbar(box, maximum=1.0, value=x["fraction"]).pack(fill="x", padx=self.theme.s(24), pady=self.theme.s(4))
            for text in x["findings"]:
                self._para(box, text)
        if state == "draft":
            self._buttons(box, ("Accept", lambda: self._do(lambda: self.ctl.accept_experiment(eid, v), "Accepted. It starts when you try it"), "Accent.TButton"), ("Edit…", lambda: self._edit_plan(x)))
        elif state in DONE:
            self._buttons(box, ("Reopen", lambda: self._confirm("Reopen this experiment?", "It goes back to Active. The way it ended stays in its history, and its result is used nowhere until you approve one again.", "Reopen",
                                                                lambda: self.ctl.reopen_experiment(eid))))
        else:
            begun = x["finish"] is not None
            self._buttons(box, ("Record what happened…", lambda: self._record(), "Accent.TButton"),
                          ("Go on with the reflection" if begun else "Finish experiment", self._finish), ("Pause", lambda: self._do(lambda: self.ctl.pause_experiment(eid, v), "Paused")) if state == "active" else
                          ("Resume", lambda: self._do(lambda: self.ctl.pause_experiment(eid, v, False), "Active again")))
        if self.ctl.visit is not None and state != "draft":
            self._buttons(box, ("Bring this to the chat…", lambda: self._bring_back(x)), top=4)

    def _part_note(self, box, x):
        if x["state"] not in ("active", "paused"):
            self.box = None
            return
        t = self.theme
        self._heading(box, "Add a note")
        text = text_box(t, box, self.notes.get(x["id"], ""), 3)
        text.pack(fill="x", padx=t.s(24))
        text.experiment, text.dictated = x["id"], False
        self.box = text
        self._buttons(box, ("Save note", self._save_note), ("Dictate", lambda: self._dictate(text)), ("Report progress…", self._report))
        self._para(box, "A note alone doesn't count as an attempt.", "Muted.TLabel")

    def _part_entries(self, box, x):
        if x["state"] == "draft":
            return
        self._heading(box, f"What happened ({len(x['attempts'])})")
        if not x["attempts"]:
            self._para(box, "Nothing yet. The plan alone counts as nothing.", "Muted.TLabel")
        for a in reversed(x["attempts"]):
            self._attempt(box, x, a)
        if x["reported"]:
            self._heading(box, "What you reported about the whole")
        for r in x["reported"]:
            text = {"attempts": lambda r: rules.plural(r["amount"], "attempt"), "fraction": lambda r: f"{rules.number(r['amount'])} of {rules.number(r['total'])}", "minutes": lambda r: rules.plural(r["amount"], "minute"),
                    "text": lambda r: r["text"]}[r["kind"]](r)
            card = self._card(box)
            self._para(card, " · ".join(p for p in (text, r["text"] if r["kind"] != "text" else "", r["period"], f"told on {personal_repo.date_label(r['created_utc'][:10])}") if p), pad=0)
            self._buttons(card, ("Delete", lambda i=r["id"]: self._do(lambda: self.ctl.delete_report(i), "Deleted"), "Link.TButton"), top=2, pad=0)
        if x["notes"]:
            self._heading(box, "Notes")
        for n in reversed(x["notes"]):
            card = self._card(box)
            self._note(card, n)

    def _note(self, card, n, inside=False):
        self._para(card, ("Note: " if inside else "") + n["text"] + (f" ({personal_repo.date_label(n['event_date'])})" if n["event_date"] else ""), "Muted.TLabel" if inside else "TLabel", 0)
        self._buttons(card, ("Edit note…", lambda: form_dialog(self.app, "Edit the note", [("text", "Note", "text", n["text"], None)], lambda v: self.ctl.edit_experiment_note(n["id"], n["version"], v["text"])), "Link.TButton"),
                      ("Delete note", lambda: self._confirm("Delete this note?", "Its earlier wordings go too.", "Delete", lambda: self.ctl.delete_experiment_note(n["id"])), "Link.TButton"), top=0, pad=0)

    def _attempt(self, box, x, a):
        card, aid = self._card(box), a["id"]
        head = [personal_repo.date_label(a["date"]), rules.ATTEMPTS[a["status"]], a["condition"], f"{rules.number(a['amount'])} {x['plan']['unit']}" if a["amount"] is not None else "", f"plan {a['plan_rev']}" if len(x["plans"]) > 1 else "",
                {"dictated": "dictated", "chat": "from a chat"}.get(a["entry"], ""), "corrected" if a["version"] > 1 else ""]
        self._para(card, " · ".join(h for h in head if h), "Heading.TLabel", 0)
        values = []
        for m in (m for m in x["measures"] if m["rev"] == a["plan_rev"]):
            shown = []
            for p in m["points"]:
                v = a["values"].get((m["id"], p))
                shown.append("unknown" if v is None or v["unknown"] else v["text"] if v["number"] is None else ("yes" if v["number"] else "no") if m["type"] == "yesno" else rules.number(v["number"]))
            values.append(f"{m['label']}: {' → '.join(shown)}")
        if values:
            self._para(card, " · ".join(values), pad=0)
        for text in (a["outcome"], f"Effort: {a['effort']}" if a["effort"] else "", f"{'Expected before' if a['prediction_when'] == 'before' else 'Remembered as expected'}: {a['prediction']}" if a["prediction"] else "", a["circumstances"]):
            if text:
                self._para(card, text, pad=0)
        for n in a["notes"]:
            self._note(card, n, True)
        if a["maybe_same_as"]:
            self._para(card, "This may be told twice, so it doesn't count yet.", pad=0)
            self._buttons(card, ("It is the same occasion", lambda: self._do(lambda: self.ctl.join_attempts(a["maybe_same_as"], aid), "Joined. It counts once")),
                          ("It is another one", lambda: self._do(lambda: self.ctl.keep_attempts_apart(aid), "Counted as its own occasion")), pad=0)
        more = [("Correct…", lambda: self._correct(x, a), "Link.TButton")]
        if x["state"] in ("active", "paused"):
            more.append(("Add a note to it…", lambda: form_dialog(self.app, "Add a note", [("text", "Note", "text", "", None)], lambda v: self.ctl.add_experiment_note(x["id"], v["text"], aid)), "Link.TButton"))
        if not x["temporary"] and a["status"] in ("tried", "partly") and not a["maybe_same_as"] and not any(s["kind"] == "observation" for s in a["sources"]):
            more.append(("Use for a pattern…", lambda: self._publish(x, a), "Link.TButton"))
        more.append(("Delete…", lambda: self._confirm("Delete this occasion?", "Its values and notes go too. Texts and conclusions that rest on it are withdrawn.", "Delete", lambda: self.ctl.delete_attempt(aid)), "Link.TButton"))
        self._buttons(card, *more, top=2, pad=0)

    def _part_reflect(self, box, x):
        f, eid = x["finish"], x["id"]
        if f is None:
            return
        t = self.theme
        self._heading(box, "Your thoughts at the end")
        for s in x["turns"]:
            self._para(box, s["text"], "Muted.TLabel" if s["speaker"] == "app" else "TLabel")
            if s["speaker"] == "user":
                self._buttons(box, ("Correct…", lambda s=s: form_dialog(self.app, "Correct your answer", [("text", "Your answer", "text", s["text"], None)], lambda v: self.ctl.edit_reflection(eid, s["id"], v["text"])), "Link.TButton"), top=0)
        if f["closed_utc"]:
            if not x["turns"]:
                self._para(box, "You finished without writing anything here.", "Muted.TLabel")
            if f["reason"]:
                self._para(box, f"Reason: {f['reason']}", "Muted.TLabel")
            return
        question = self.ctl.reflection_question(eid)
        if question:
            self._para(box, question)
        text = text_box(t, box, f["draft"], 4)
        if question:
            text.pack(fill="x", padx=t.s(24), pady=(t.s(4), 0))
            self._buttons(box, ("Add this answer", lambda: self._answer(eid, text)), ("Dictate", lambda: self._dictate(text)), top=4)
        text.reflection, text.dictated = eid, False
        self.reflection = text
        self._buttons(box, ("Finish and summarize…", lambda: self._close(eid, text, True), "Accent.TButton"), ("Finish without a summary", lambda: self._close(eid, text)),
                      ("Not finished yet", self._later), ("Abandon…", lambda: self._abandon(eid, text)))
        self._para(box, "Finishing is saved on this computer. A summary is optional, and you see the request before anything is sent.", "Muted.TLabel")

    def _part_result(self, box, x):
        if x["state"] not in DONE:
            return
        t, eid, saved = self.theme, x["id"], x["saved"]
        self._heading(box, "Summary")
        if saved:
            self._para(box, saved["text"])
            if not x["saved_holds"]:
                self._para(box, "An entry changed after you saved this, so it is used nowhere. Correct it or write it again.", "Heading.TLabel")
            use = x["use"]
            self._buttons(box, ("Correct…", lambda: form_dialog(self.app, "Correct the summary", [("text", "Summary", "text", saved["text"], None)], lambda v: self.ctl.save_experiment_summary(eid, saved["id"], v["text"], saved["version"]),
                                                                 "Any use of the earlier wording ends.")),
                          ("Undo save", lambda: self._do(lambda: self.ctl.undo_experiment_summary(eid, saved["id"]), "The summary is no longer saved. Your reflection stays")),
                          *([] if x["temporary"] else [("Remove from chats", lambda: self._do(lambda: self.ctl.stop_in_chats("summary", saved["id"]), "No longer used in chats"))] if use and use["status"] == "active" else
                            [("Use in chats…", lambda: self._allow("summary", saved["id"], [s["source_id"] for s in x["sources"] if s["kind"] == "context"]))] if x["saved_holds"] else []))
        last = next((s for s in reversed(x["summaries"]) if s["status"] != "withdrawn"), None)
        if last and last["status"] == "draft":
            self._draft(box, x, last)
        elif last and last["status"] in STATUS:
            self._para(box, STATUS[last["status"]], "Muted.TLabel")
            if last["status"] == "running":
                self._buttons(box, ("Stop", lambda: self.ctl.stop_experiment_summary(eid)))
                return
        if not saved:
            self._para(box, "There is no saved summary. You can leave it like that.", "Muted.TLabel")
        self._buttons(box, ("Summarize with the sub-agent…", lambda: self._summarize(eid)), ("Write my own…", lambda: form_dialog(self.app, "Write your own summary", [("text", "What do you want to remember?", "text", "", None)],
                                                                                                                             lambda v: self.ctl.write_experiment_summary(eid, v["text"]))),
                      *([] if x["temporary"] else [("Keep as a discovery…", lambda: self._keep_discovery(x))]))
        t.frame(box, height=1).pack()

    def _draft(self, box, x, s):
        """The answer beside what it says it rests on. It is worth nothing until the user saves it."""
        t, names = self.theme, {"question": "the question", "counts": "the counts"}
        names.update({f"attempt:{a['id']}": f"{personal_repo.date_label(a['date'])}: {short(a['outcome'] or rules.ATTEMPTS[a['status']], 70)}" for a in x["attempts"]})
        names.update({f"note:{n['id']}": f"note: {short(n['text'], 70)}" for n in (*x["notes"], *(n for a in x["attempts"] for n in a["notes"]))})
        names.update({f"turn:{r['id']}": f"you at the end: {short(r['text'], 70)}" for r in x["turns"]})
        self._para(box, "A draft from the sub-agent. Check it against your own entries and change what doesn't fit.", "Muted.TLabel")
        text = text_box(t, box, s["text"], box_height(s["text"], 14))
        text.pack(fill="x", padx=t.s(24), pady=(t.s(4), 0))
        r = s["result"]
        if r:
            self._para(box, summaries.coverage_text(s["coverage"]), "Muted.TLabel")
            for c in (r["account"], *r["reactions"], *([r["prediction"]] if r["prediction"] else []), *r["limits"]):
                self._para(box, f"“{short(c['text'], 60)}” rests on " + "; ".join(names.get(k, f"plan {k[5:]}" if k.startswith("plan:") else "a deleted entry") for k in c["sources"]), "Muted.TLabel")
        self._buttons(box, ("Save summary", lambda: self._do(lambda: self.ctl.save_experiment_summary(x["id"], s["id"], text.get("1.0", "end-1c")), "Summary saved"), "Accent.TButton"))

    def _part_plan(self, box, x):
        t, p = self.theme, x["plan"]
        inner = t.frame(box)

        def fill():
            clear(inner)
            for q in reversed(x["plans"]):
                if len(x["plans"]) > 1:
                    self._heading(inner, f"Version {q['rev']}" + (" (now)" if q["rev"] == x["plan_rev"] else "") + (f": {q['reason']}" if q["reason"] else ""), 8)
                rows = [("Question", q["question"]), ("Activity", q["activity"]), ("When", q["cue"]), ("Expected", q["prediction"]), ("Believed before", q["belief"]), ("Kind", rules.FORMATS[q["format"]]),
                        ("Intended", f"{rules.number(q['target'])} {q['unit']}" + (", partly tried counts" if q["partly_counts"] else "") if q["target"] else ""), ("Effort", q["effort"]), ("Comparison", q["comparison"]),
                        ("Stop when", q["stopping"]), ("To note", "; ".join(rules.measure_lines([m for m in x["measures"] if m["rev"] == q["rev"]]).splitlines()))]
                for label, value in rows:
                    if value:
                        self._para(inner, f"{label}: {value}")
        self._fold(box, "The plan", f"prediction, what to note{' and earlier versions' if len(x['plans']) > 1 else ''}", inner, fill)
        if x["state"] in ("active", "paused"):
            self._buttons(box, ("Change the plan…", lambda: self._edit_plan(x)), top=4)
        elif x["state"] == "draft" and p["prediction"]:
            self._para(box, f"Expected: {p['prediction']}", "Muted.TLabel")

    def _fold(self, box, title, what, inner, fill):
        t = self.theme
        head = t.frame(box)
        head.pack(fill="x", padx=t.s(24), pady=(t.s(16), 0))
        ttk.Label(head, text=title, style="Heading.TLabel").pack(side="left")
        button = ttk.Button(head, text=f"Show {what}", style="Link.TButton")
        button.pack(side="left", padx=(t.s(8), 0))

        def toggle():
            if inner.winfo_manager():
                inner.pack_forget()
                button.configure(text=f"Show {what}")
            else:
                fill()
                inner.pack(fill="x", after=head)
                button.configure(text="Hide")
        button.configure(command=toggle)

    def _part_place(self, box, x):
        if x["temporary"]:
            return
        if x["path"]:
            self._heading(box, "Where it comes from")
            for p in x["path"]:
                self._buttons(box, (f"{short(p['title'], 70)} · {rules.STATES[p['state']]}", lambda i=p["id"]: self._go(select=i), "Link.TButton"), top=0)
        for k in x["links"]:
            if k["kind"] == "predecessor" and k["to_id"] == x["id"]:
                for text in (rules.BRANCHES[k["how"]], f"Changed: {k['changed']}" if k["changed"] else "", f"Because: {k['reason']}" if k["reason"] else "", f"Still open then: {k['uncertainty']}" if k["uncertainty"] else ""):
                    if text:
                        self._para(box, text, "Muted.TLabel")
        if x["children"]:
            self._heading(box, "What followed")
            for c in x["children"]:
                self._buttons(box, (f"{short(c['title'], 70)} · {rules.STATES[c['state']]}", lambda i=c["id"]: self._go(select=i), "Link.TButton"), top=0)
        related = [(k["id"], k["to_id"] if k["from_id"] == x["id"] else k["from_id"], k["to_title"] if k["from_id"] == x["id"] else k["from_title"]) for k in x["links"] if k["kind"] == "related"]
        if related:
            self._heading(box, "Related")
            for link, i, title in related:
                self._buttons(box, (short(title, 60), lambda i=i: self._go(select=i), "Link.TButton"), ("Remove the link", lambda k=link: self._do(lambda: self.ctl.unrelate_experiments(x["id"], k)), "Link.TButton"), top=0)
        if x["chain"]:
            self._heading(box, "The question behind it")
            self._buttons(box, (short(x["chain"]["question"], 80), lambda: self._go(chain=x["chain_id"]), "Link.TButton"), top=0)

    def _part_more(self, box, x):
        eid = x["id"]
        linked = [f"{ {'context': 'Section', 'goal': 'Goal', 'pattern': 'Pattern'}.get(s['kind'], 'From') }: {s['name']}" for s in x["sources"]]
        if linked:
            self._heading(box, "Linked to")
            for text in linked:
                self._para(box, text, "Muted.TLabel")
        self._heading(box, "More")
        buttons = [("Sections…", lambda: form_dialog(self.app, "Sections", [("contexts", "What is it about? A chat in which one of these is closed won't use its result.", "checks",
                                                                            [s["source_id"] for s in x["sources"] if s["kind"] == "context"], self._sections())], lambda v: self.ctl.set_experiment_contexts(eid, v["contexts"])))]
        if not x["temporary"] and x["state"] != "draft":
            buttons.append(("Follow it up…", lambda: self._branch(x)))
        if not x["temporary"]:
            buttons += [("Compare…", lambda: self._compare(x)), ("Organize…", lambda: self._organize(x)),
                        ("Take out of the archive", lambda: self._do(lambda: self.ctl.archive_experiment(eid, False), "Back in the lists")) if x["archived_utc"] else ("Archive…", lambda: self._archive(x))]
        self._buttons(box, *buttons, ("Delete the experiment…", lambda: self._delete(x)))

    # ------------------------------------------------------------------ what the buttons do
    def _confirm(self, title, message, label, action):
        if self.app.choose(title, message, [label, "Cancel"]) == label:
            return self._do(action)
        return None

    def _keep_text(self):
        """What is typed but not saved: the note stays with its experiment here, the reflection on this computer."""
        if self.box is not None and self.box.winfo_exists():
            self.notes[self.box.experiment] = self.box.get("1.0", "end-1c")
        r = getattr(self, "reflection", None)
        if r is not None and r.winfo_exists() and self.ctl.experiment(r.reflection):
            self.ctl.keep_reflection_draft(r.reflection, r.get("1.0", "end-1c"))

    def _save_note(self):
        box = self.box
        if self._do(lambda: self.ctl.add_experiment_note(box.experiment, box.get("1.0", "end-1c"), entry="dictated" if box.dictated else "typed"), "Note saved"):
            box.delete("1.0", "end")
            box.dictated = False
            self.notes.pop(box.experiment, None)

    def _record(self):
        x = self.ctl.experiment(self.selected)
        attempt_dialog(self.app, x, save=lambda data: self.ctl.record_attempt(x["id"], data, x["plan_rev"]))

    def _correct(self, x, a):
        attempt_dialog(self.app, x, a, save=lambda data: self.ctl.edit_attempt(a["id"], a["version"], data))

    def _report(self):
        kinds = {"attempts": "Attempts so far", "fraction": "So much of so much", "minutes": "Minutes", "text": "In words"}
        form_dialog(self.app, "Report progress", [("kind", "What do you want to report?", "choice", "attempts", kinds), ("amount", "Number", "entry", "", None), ("total", "Of how many (only for “So much of so much”)", "entry", "", None),
                                                  ("text", "In your words", "text", "", None), ("period", "For which time? (optional)", "entry", "", None)], lambda v: self.ctl.report_progress(self.selected, **v),
                    "This is a total from memory. It is shown beside the occasions you documented and never added to them.")

    def _edit_plan(self, x):
        found = {"plan": x["plan"], "measures": [m for m in x["measures"] if m["rev"] == x["plan_rev"]], "title": x["title"]}
        if x["state"] == "draft":
            plan_dialog(self.app, "Edit the plan", found, lambda plan, m, title, v: self.ctl.save_experiment_draft(x["id"], x["version"], plan, m, title))
        else:
            plan_dialog(self.app, "Change the plan", found, lambda plan, m, title, v: self.ctl.revise_experiment(x["id"], x["version"], plan, m, v["reason"], title), reason=True)

    def _finish(self):
        self._do(lambda: self.ctl.begin_reflection(self.selected))
        self.body.update_idletasks()
        r = getattr(self, "reflection", None)
        if r is not None and r.winfo_exists():
            self.scroll._on_body(None)
            self.scroll.canvas.yview_moveto(max(self.parts["reflect"].winfo_y() - self.theme.s(8), 0) / max(self.body.winfo_reqheight(), 1))
            r.focus_set()

    def _answer(self, eid, box):
        text = box.get("1.0", "end-1c")
        if self._do(lambda: self._store_answer(eid, text), "Added"):
            self.body.update_idletasks()

    def _store_answer(self, eid, text):
        self.reflection = None                                              # the draft was used
        try:
            self.ctl.answer_reflection(eid, text)
        except Exception:
            self.reflection = next((w for w in self.parts["reflect"].winfo_children() if isinstance(w, tk.Text)), None)
            raise

    def _close(self, eid, box, summarize=False, outcome="finished", reason=""):
        text = box.get("1.0", "end-1c") if box.winfo_exists() else ""
        if text.strip() and not self._do(lambda: self._store_answer(eid, text)):
            return
        if self._do(lambda: self.ctl.finish_experiment(eid, outcome, reason), "Finished" if outcome == "finished" else "Abandoned") and summarize:
            self._summarize(eid, "Finished. ")

    def _abandon(self, eid, box):
        form_dialog(self.app, "Abandon this experiment", [("reason", "Why? (optional)", "entry", "", None)], lambda v: self._close(eid, box, False, "abandoned", v["reason"]), "Your entries stay. You can reopen it later.")

    def _later(self):
        self._keep_text()
        self.app.announce("What you wrote is kept. The experiment stays open.")
        self.scroll.to_top()

    def _summarize(self, eid, done=""):
        try:
            self.ctl.prepare_experiment_summary(eid)
        except (ValueError, personal_repo.Conflict) as e:
            self.app.announce(f"{done}{e}")
            return
        if review_summary(self.app):
            self._do(self.ctl.approve_experiment_summary, "Sent. The draft comes here when it is ready")
        else:
            self.ctl.decline_experiment_summary()
            self.app.announce("Nothing was sent. The experiment stays finished; you can write your own summary or leave it.")

    def _publish(self, x, a):
        found = self.ctl.proposed_observation(a["id"])
        patterns = distinct({"": "Only a note for now", **{p["id"]: short(p["title"], 60) for p in self.ctl.patterns() if p["lifecycle"] != "retired"}})
        form_dialog(self.app, "Use this occasion for a pattern", [("text", "The exact note that would be saved in your sections", "text", found["text"], None),
                                                                  ("contexts", "Sections it belongs to", "checks", [s["source_id"] for s in x["sources"] if s["kind"] == "context"], self._sections()),
                                                                  ("pattern", "Add it to a pattern as one occasion", "choice", "", patterns),
                                                                  ("occurred", "Did the pattern happen on that occasion?", "choice", "yes", {"yes": "It happened", "no": "It didn't happen", "unknown": "I don't know"})],
                    lambda v: self._published(a, v), "It counts as one occasion, whatever else tells of it. If you correct the entry later, the note is set aside until you look at it again.")

    def _published(self, a, v):
        if not v["contexts"]:
            raise ValueError("Choose at least one section")
        self.ctl.publish_attempt(a["id"], a["version"], v["text"], v["contexts"], v["pattern"], v["occurred"])

    def _bring_back(self, x):
        text = x["saved"]["text"] if x["saved"] and x["saved_holds"] else " ".join([x["progress_text"] + ".", *x["findings"]])
        out = {}
        form_dialog(self.app, "Bring this to the chat", [("text", "What the main agent would read with your next message", "text", f"My experiment “{x['title']}”: {text}", None)], out.update,
                    "It waits in the chat you came from, for one message. You can take it out there, and you see it again in the request.")
        if out.get("text", "").strip():
            self.app.finish_visit(x["title"], out["text"], self.ctl.experiment_checks(x["id"]))

    # ------------------------------------------------------------------ related experiments
    def _branch(self, x):
        out = {}
        form_dialog(self.app, "Follow it up", [("how", "What do you want to do?", "choice", "factor", rules.BRANCHES), ("changed", "What will be different? (optional)", "entry", "", None),
                                               ("reason", "Why? (optional)", "text", "", None), ("uncertainty", "What did the last one leave open? (optional)", "text", "", None)], out.update,
                    "It becomes a draft under the same question, with attempts of its own. Several at once are possible, but then it is harder to tell what made a difference.")
        if not out:
            return
        found = {"plan": x["plan"], "measures": [m for m in x["measures"] if m["rev"] == x["plan_rev"]], "title": short(out["changed"], 80)}
        made = []
        plan_dialog(self.app, rules.BRANCHES[out["how"]], found, lambda plan, m, title, v: made.append(self.ctl.branch_experiment(x["id"], plan, m, out["how"], title, out["changed"], out["reason"], out["uncertainty"])))
        if made:
            self._go(select=made[0])

    def _others(self, x, outside=()):
        return distinct({e["id"]: short(e["title"], 70) for e in self.ctl.experiments() if e["id"] != x["id"] and e["id"] not in outside and not e["temporary"]})

    def _compare(self, x):
        others, out = self._others(x), {}
        if not others:
            self.app.announce("There is no other experiment to compare with.")
            return
        form_dialog(self.app, "Compare", [("other", "With which one?", "choice", x["parent_id"] if x["parent_id"] in others else next(iter(others)), others)], out.update)
        if out:
            compare_dialog(self.app, self.ctl.compare_experiments(x["id"], out["other"]))

    def _organize(self, x):
        eid, before = x["id"], self.ctl.branch_versions(x["id"])
        names = {e["id"]: e["title"] for e in self.ctl.experiments()}
        below = [names[i] for i in before if i != eid]
        what = f"“{x['title']}”" + (f" with {rules.plural(len(below), 'experiment')} below it: " + ", ".join(f"“{n}”" for n in below) if below else "") + " moves. Entries and results stay as they are."
        options = ["Put it under another one…", "Give it a question of its own…", *(["Make it stand at the top"] if x["parent_id"] else []), "Put it under an existing question…", "Mark as related…"]
        choice = self.app.choose("Organize", what, [*options, "Cancel"])
        moved = []
        if choice == options[0]:
            others = {i: n for i, n in self._others(x, before).items() if self.ctl.experiment(i)["chain_id"]}
            self._pick("Put it under another one", others, "None of the others has a question yet.", lambda i: moved.append(self.ctl.move_experiment(eid, i, before)))
        elif choice == options[1]:
            form_dialog(self.app, "A question of its own", [("question", "The question behind it", "text", x["plan"]["question"], None)], lambda v: moved.append(self.ctl.group_experiment(eid, question=v["question"], expected=before)))
        elif choice == "Make it stand at the top":
            moved.append(self._do(lambda: self.ctl.detach_experiment(eid, before)))
        elif choice == "Put it under an existing question…":
            self._pick("Put it under an existing question", {c["id"]: short(c["question"], 70) for c in self.ctl.chains() if c["id"] != x["chain_id"]}, "There is no other question yet.",
                       lambda i: moved.append(self.ctl.group_experiment(eid, i, expected=before)))
        elif choice == "Mark as related…":
            self._pick("Mark as related", self._others(x), "There is no other experiment.", lambda i: self.ctl.relate_experiments(eid, i))
        if moved and moved[0]:
            self.app.announce("Moved. You can undo it under the question.")

    def _pick(self, title, options, none, action):
        if not options:
            self.app.announce(none)
            return
        form_dialog(self.app, title, [("id", "Which one?", "choice", next(iter(options)), distinct(options))], lambda v: action(v["id"]))

    def _archive(self, x):
        before = self.ctl.branch_versions(x["id"])
        self._confirm("Archive?", f"{rules.plural(len(before), 'experiment')} will leave the lists. Nothing is closed or deleted, and you find it under Completed → Archived.", "Archive",
                      lambda: self.ctl.archive_experiment(x["id"], True, before))

    def _delete(self, x):
        n = len(x["children"])
        message = "The plan, every entry, the reflection and the summary are deleted for good. A pattern, a goal or a chat it came from stays."
        options = ["Delete", "Cancel"]
        if n:
            message += f" {rules.plural(n, 'experiment')} that followed from it will be kept. Where should {'it' if n == 1 else 'they'} go?"
            options = ["Delete, let them stand alone", *(["Delete, put them one step up"] if x["parent_id"] else []), "Cancel"]
        choice = self.app.choose("Delete this experiment?", message, options)
        if choice and choice != "Cancel":
            self.notes.pop(x["id"], None)
            if self._do(lambda: self.ctl.delete_experiment(x["id"], choice.endswith("one step up")), "Deleted"):
                self._go("list")

    # ------------------------------------------------------------------ one question
    def _chain(self):
        t, c = self.theme, self.ctl.chain(self.selected)
        WrapLabel(self.body, text=c["question"], style="Title.TLabel").pack(fill="x", padx=t.s(24), pady=(t.s(8), 0))
        self._para(self.body, f"{rules.CHAIN_STATES[c['status']]} · {rules.plural(len(c['members']), 'experiment')}, {c['active']} active", "Muted.TLabel")
        if c["understanding"]:
            self._heading(self.body, "What you make of it")
            self._para(self.body, c["understanding"])
            if not c["current"]:
                self._para(self.body, "Something it rests on changed since. Look at it again.", "Heading.TLabel")
        if c["unresolved"]:
            self._para(self.body, f"Still open: {c['unresolved']}")
        self._heading(self.body, "The experiments")
        tree = ttk.Treeview(self.body, columns=("state", "changed"), show="tree headings", selectmode="browse", height=min(max(len(c["members"]), 3), 12))
        for column, text, width in (("#0", "Experiment", 380), ("state", "State", 150), ("changed", "Last change", 110)):
            tree.heading(column, text=text, anchor="w")
            tree.column(column, width=t.s(width), stretch=column == "#0", anchor="w")
        by = {e["id"]: e for e in c["members"]}
        for i in [i for e in c["members"] if e["parent_id"] not in by for i in rules.branch({k: v["parent_id"] for k, v in by.items()}, e["id"])]:
            e = by[i]
            below = sum(v["parent_id"] == i for v in by.values())
            tree.insert(e["parent_id"] if e["parent_id"] in by else "", "end", iid=i, text=e["title"] + (f"  ({below})" if below else ""), open=True,
                        values=(rules.STATES[e["state"]] + (" · archived" if e["archived_utc"] else ""), personal_repo.date_label(e["updated_utc"][:10])))
        tree.pack(fill="x", padx=t.s(24))
        self.tree = tree

        def open_(_e=None):
            if tree.selection():
                self._go(select=tree.selection()[0])
        tree.bind("<Return>", open_)
        tree.bind("<Double-1>", open_)
        tree.selection_set(next(iter(by))) if by else None
        move = self.ctl.last_move()
        self._buttons(self.body, ("Open", open_, "Accent.TButton"), ("Update what you make of it…", lambda: self._understand(c)), ("Join with another question…", lambda: self._merge(c)),
                      *([(f"Undo the last change of place", lambda: self._do(lambda: self.ctl.undo_move(move["id"]), "Undone"))] if move else []))

    def _understand(self, c):
        names = [(e["id"], e["title"]) for e in c["members"]]
        have = dict(map(tuple, c["support"]))
        form_dialog(self.app, "What you make of it", [("question", "The question", "text", c["question"], None), ("understanding", "What do you think now?", "text", c["understanding"], None),
                                                      ("unresolved", "What is still open? (optional)", "text", c["unresolved"], None), ("status", "How does it stand?", "choice", c["status"], rules.CHAIN_STATES),
                                                      ("support", "Supported by", "checks", [i for i, r in have.items() if r == "support"], names), ("contrary", "Challenged by", "checks", [i for i, r in have.items() if r == "contrary"], names)],
                    lambda v: self.ctl.set_chain(c["id"], c["rev"], question=v["question"], understanding=v["understanding"], unresolved=v["unresolved"], status=v["status"],
                                                 support=[[i, r] for i, _, r in self._links(v)]), "This is your view over several experiments. It adds no occasion anywhere.")

    def _merge(self, c):
        self._pick("Join with another question", {o["id"]: short(o["question"], 70) for o in self.ctl.chains() if o["id"] != c["id"]}, "There is no other question yet.", lambda i: self.ctl.merge_chains(c["id"], i))

    # ------------------------------------------------------------------ dictation
    def _dictate(self, box):
        state = self.ctl.dictation_state()
        if self.dictating and state == "recording":
            self.ctl.stop_dictation()
            self.app.announce("Transcribing on this computer. You can keep editing.")
            self.app.pump()
            return
        if state is not None:
            self.app.announce("Dictation is already running.")
            return
        from app.dictation import DictationError
        try:
            self.dictating = (self.ctl.start_dictation(), box)
        except (DictationError, RuntimeError) as e:
            self.app.announce(str(e))
            return
        self.app.announce("Recording. Press Dictate again when you're done; nothing is sent.")

    def _stop_dictation(self):
        if self.dictating:
            self.dictating = None
            self.ctl.cancel_dictation()

    def on_dictation(self, event):
        """Returns whether the result was meant for this page. One for a box that is gone is thrown away."""
        if not self.dictating or event.data.get("id") != self.dictating[0]:
            return False
        box, self.dictating = self.dictating[1], None
        text = event.data.get("text", "").strip()
        if event.kind == "dictation_failed" or not text or not box.winfo_exists():
            self.app.announce(event.data.get("message") or "No speech was recognised. Your text is unchanged.")
            return True
        before = box.get("insert -1c", "insert")
        box.insert("insert", (" " if before and not before.isspace() else "") + text)
        box.dictated = True
        self.app.announce("Dictation added. Read it through, then save it.")
        return True


# ---------------------------------------------------------------------- a card, on the page and in a chat

def offer_buttons(app, o, opened):
    """The decisions about one suggestion. `opened(ID)` runs once it became an experiment."""
    ctl, oid = app.ctl, o["id"]

    def run(action, message):
        try:
            out = action()
        except (ValueError, personal_repo.Conflict) as e:
            app.announce(str(e))
            return
        app.announce(message)
        if isinstance(out, str):
            opened(out)

    def edit():
        done = []
        plan_dialog(app, "Edit the plan", o["payload"], lambda plan, m, title, v: done.append(ctl.accept_offer(oid, {**o["payload"], "plan": plan, "measures": m, "title": title})),
                    "Saving accepts the plan with zero attempts. Nothing is sent, and it starts no reminder.")
        if done:
            app.announce("Added to Experiments")
            opened(done[0])
    out = [("Accept", lambda: run(lambda: ctl.accept_offer(oid), "Added to Experiments"), "Accent.TButton")] if o["payload"]["plan"].get("activity") else []
    out.append(("Edit…", edit))
    if o["state"] == "shown":
        out.append(("Save for later", lambda: run(lambda: ctl.decide_offer(oid, "saved"), "Kept under Experiments → Suggested")))
    return out + [("Reject", lambda: run(lambda: ctl.decide_offer(oid, "rejected"), "It won't come up again")), ("Never suggest this", lambda: run(lambda: ctl.decide_offer(oid, "never"), "This topic won't be suggested again"))]


# ---------------------------------------------------------------------- dialogs

def review_summary(app):
    """Shows the prepared request, entry by entry. Taking one out works everything out again. Returns whether it may be sent."""
    t, ctl, ok = app.theme, app.ctl, {}
    win = _dialog(app, "Let the sub-agent read this?")
    body, buttons, help_btn = _page(app, win, "Let the sub-agent read this?", False)
    show_destination(t, body, ctl.experiment_prepared.destination)
    note_panel(t, body, SEND_NOTE)
    inner = t.frame(body)
    inner.pack(fill="x")

    def draw():
        clear(inner)
        request = ctl.experiment_prepared.request
        WrapLabel(inner, text=summaries.coverage_text(request.coverage), style="Muted.TLabel").pack(fill="x", padx=t.s(20))
        rows = ([("counts", "Counts, worked out on this computer from what is left below", request.counts, True)] if request.counts else []) + [(e.key, e.title, e.text, e.removable) for e in request.entries]
        for key, title, text, removable in rows:
            head = t.frame(inner)
            head.pack(fill="x", padx=t.s(20), pady=(t.s(8), 0))
            if removable:
                ttk.Button(head, text="Take out", style="Link.TButton", command=lambda k=key: take_out(k)).pack(side="right")
            ttk.Label(head, text=title, style="Heading.TLabel").pack(side="left")
            text_box(t, inner, text, box_height(text, 8), editable=False).pack(fill="x", padx=t.s(20), pady=(t.s(2), 0))
        ttk.Label(inner, text="App instructions sent with it", style="Heading.TLabel").pack(anchor="w", padx=t.s(20), pady=(t.s(14), 0))
        text_box(t, inner, summaries.SYSTEM, 8, editable=False).pack(fill="x", padx=t.s(20), pady=(t.s(2), t.s(16)))

    def take_out(key):
        try:
            ctl.without_experiment_entry(key)
        except (ValueError, personal_repo.Conflict) as e:
            app.announce(str(e))
            win.destroy()
            return
        draw()

    def approve():
        ok["yes"] = True
        win.destroy()
    draw()
    send = ttk.Button(buttons, text="Send this once", style="Accent.TButton", command=approve, width=0)
    cancel = ttk.Button(buttons, text="Don't send", command=win.destroy, width=0)
    flow_buttons(buttons, (send, cancel, help_btn), t.s(8))
    _run(app, win, cancel)
    return bool(ok) and ctl.experiment_prepared is not None


def compare_dialog(app, c):
    t = app.theme
    win = _dialog(app, "Compare")
    close = ttk.Button(win, text="Close", command=win.destroy)
    close.pack(side="bottom", anchor="e", padx=t.s(20), pady=t.s(12))
    page = ScrollPage(win, t)
    page.outer.pack(fill="both", expand=True)
    body = t.frame(page.body)
    body.pack(fill="both", expand=True, padx=t.s(20), pady=t.s(12))
    for n, side in enumerate(("left", "right")):
        x = c[side]
        cell = t.frame(body)
        cell.grid(row=0, column=n, sticky="new", padx=(0, t.s(16)) if n == 0 else 0)
        body.columnconfigure(n, weight=1, uniform="side")
        for text, style in ((x["title"], "Heading.TLabel"), (rules.STATES[x["state"]], "Muted.TLabel"), (f"To try: {x['plan']['activity']}", "TLabel"), (x["progress_text"] + ".", "TLabel"), *((f, "TLabel") for f in x["findings"]),
                            *((f"Your summary: {x['saved']['text']}", "TLabel") for _ in [0] if x["saved"])):
            WrapLabel(cell, text=text, style=style).pack(fill="x", pady=(0, t.s(4)))
    rest = t.frame(body)
    rest.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(t.s(12), 0))
    lines = [f"{name}: {a}  →  {b}" for name, a, b in c["changed"]] or ["The two plans are the same in what is compared here."]
    lines += [f"Changed on purpose: {k['changed']}" for k in c["links"] if k["changed"]]
    lines.append("Comparable, because noted on the same scale: " + ", ".join(c["same"]) if c["same"] else "Nothing was noted on the same scale in both, so the numbers can't be compared.")
    if c["not_comparable"]:
        lines.append("Only in one, or on another scale: " + ", ".join(c["not_comparable"]))
    lines.append("Days, tasks and order differ too. This doesn't show what caused a difference.")
    for text in lines:
        WrapLabel(rest, text=text).pack(fill="x")
    _run(app, win, close)


def attach_dialog(app, turn, text):
    """From a message to an experiment: which one, the exact text, the day, and whether it is a note or something that happened."""
    ctl, out = app.ctl, {}
    rows = [e for e in ctl.experiments() if e["state"] in ("active", "paused")]
    if not rows:
        app.announce("There is no active experiment to attach this to.")
        return
    eid = rows[0]["id"]
    if len(rows) > 1:
        form_dialog(app, "Attach to an experiment", [("id", "Which one?", "choice", eid, distinct({e["id"]: short(e["title"], 70) for e in rows}))], out.update)
        if not out:
            return
        eid = out["id"]
    x = ctl.experiment(eid)
    occasions = {a["id"]: f"A note about {personal_repo.date_label(a['date'])} · {short(a['outcome'] or rules.ATTEMPTS[a['status']], 50)}" for a in reversed(x["attempts"])}
    options = {"note": "A note. It doesn't count as an attempt", **{f"attempt:{k}": f"A new occasion: {rules.ATTEMPTS[k].lower()}" for k in ("tried", "partly", "skipped", "no_opportunity")}, **{f"about:{k}": v for k, v in occasions.items()}}
    maybe = {"": "It is a new one, or this isn't about an occasion", **{k: f"Maybe the same as {v[13:]}" for k, v in occasions.items()}}
    session_only = ctl.session() and ctl.session()["persistence"] == "session_only"
    about = f"Goes to “{x['title']}”." + (" This chat is session-only, but the experiment is saved on this device: this text will be saved there, without a link to the chat." if session_only and not x["temporary"] else "")

    def save(v):
        how, _, which = v["how"].partition(":")
        ctl.attach_to_experiment(eid, ctl.current.id, turn, v["text"], "attempt" if how == "attempt" else "note", which if how == "attempt" else "tried", v["date"], which if how == "about" else None, v["maybe"] if how == "attempt" else "")
        out["done"] = True
    form_dialog(app, "Attach to an experiment", [("text", "The text that is saved", "text", text, None), ("how", "What is it?", "choice", "note", distinct(options)), ("maybe", "Was this occasion noted already?", "choice", "", distinct(maybe)),
                                                 ("date", "Day (optional)", "entry", clock.today().isoformat(), None)], save, about)
    if out.get("done"):
        app.announce(f"Attached to “{short(x['title'], 50)}”")
