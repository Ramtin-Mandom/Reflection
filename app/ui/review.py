"""Session summary: from End session to the saved record, and the way back into the session.

After End session this page shows exactly what the sub-agent would read; nothing is sent before the user agrees. While
the jobs run it can be stopped. When one fails, what the others found is kept and the failed one can be tried again. If
new entries resemble earlier ones, a second request is reviewed too, because it holds earlier entries. Then everything
is saved at once (`app/session_commit.py`) and shown here with Undo and Continue session. A session-only chat asks
before anything is written to this device. Closing or writing the summary oneself works at every point.
"""
import time
import tkinter as tk
from tkinter import ttk

from app import agents, mental_repo, personal_repo, providers, reorganize, safety, session_flow, validation
from app.ui.help_card import HelpPanel
from app.ui.pages import page_header
from app.ui.remote_preview import box_height, note_panel, show_destination, show_helper_log, text_box
from app.ui.widgets import ScrollPage, WrapLabel, clear, flow_buttons

REASONS = {"unavailable": "its app isn't available, so nothing was sent", "unknown": "no answer arrived in time",
           "malformed": "its answer couldn't be read", "tool_use": "it tried to use a tool, which isn't allowed",
           "model_mismatch": "another model answered",
           "rejected": "it made suggestions, but none of them passed the checks against your words and your contexts"}
LOG_TITLES = (("topics", "What it was about"), ("insights", "What you noticed"), ("strategies", "What you tried"),
              ("questions", "Still open"))
FIRST_NOTE = ("Nothing has been sent yet. The sub-agent gets only the text below, as new conversations with no tools and "
              "no web search. Its answers are checked against your own words before anything is saved. A record of the "
              "calls can stay with the provider and its app on this computer.")
MORE_NOTE = ("The first answers are back. Some new entries resemble earlier ones, or a context could get a new short "
             "overview. The text below holds earlier entries too, so it needs your permission again. If you skip it, "
             "the new entries are saved on their own.")


def _sentence(text):
    return text[0].upper() + text[1:]


class ReviewPage:
    def __init__(self, parent, app):
        self.app, self.ctl, self.theme = app, app.ctl, app.theme
        t = self.theme
        self.frame = t.frame(parent)
        page_header(self, "Session summary")
        self.scroll = ScrollPage(self.frame, t, max_width=t.s(760))
        self.scroll.outer.pack(fill="both", expand=True)
        self.body = self.scroll.body
        self.failed = {}          # session id -> (code, message) for the current revision
        self.writing = {}         # session id -> the summary the user is writing themself
        self.sid = None
        self.moves = []           # for each part of a proposed split: [(note ID, BooleanVar)]
        self.choice = {}          # purpose -> BooleanVar on the review now shown

    # ------------------------------------------------------------------ state machine
    def refresh(self):
        clear(self.body)
        s = self.ctl.session()
        self.sid = s["id"] if s else None
        if s and s.get("mode") == "yapping":
            return self._para("This is a yapping session. Closing it writes nothing: no summary and no changes "
                              "to your contexts or goals.", "Muted.TLabel")
        if s is None or s["state"] in ("draft", "open"):
            return self._show_open(s)
        if s["state"] == "reviewed":
            return self._show_committed(s)
        if self.sid in self.writing:
            return self._show_write_myself()
        pending = self.ctl.pending_commit(self.sid)
        if pending is not None:
            return self._show_session_only(pending)
        p = self.ctl.processing_for(self.sid)
        if self.sid in self.failed and not (p and p.state == "partial"):
            return self._show_failed(*self.failed[self.sid])
        if p is None or p.state in ("stopped", "blocked"):
            return self._show_failed("not_ready", "")
        return {"review": self._show_review, "review_more": self._show_review, "running": self._show_running,
                "partial": self._show_partial, "organize": self._show_organize, "organized": self._show_plan, "unsaved": lambda _: self._show_failed("failed", "")}[p.state](p)

    def _pad(self):
        return {"padx": self.theme.s(24)}

    def _heading(self, text, top=16):
        ttk.Label(self.body, text=text, style="Heading.TLabel").pack(
            anchor="w", pady=(self.theme.s(top), self.theme.s(4)), **self._pad())

    def _para(self, text, style="TLabel"):
        WrapLabel(self.body, text=text, style=style).pack(fill="x", pady=(0, self.theme.s(4)), **self._pad())

    def _buttons(self, *buttons, top=12):
        """One row: (label, command, style) from the left."""
        t = self.theme
        row = t.frame(self.body)
        row.pack(fill="x", pady=(t.s(top), 0), **self._pad())
        widgets = [ttk.Button(row, text=label, style=style, command=command, width=0)
                   for label, command, style in buttons]
        flow_buttons(row, widgets, t.s(8))
        return row

    def _ways_out(self):
        self._buttons(("Write summary myself", self._write_myself, "TButton"),
                      ("End without a summary", self._close_without, "TButton"),
                      ("Return to chat", self._return_to_chat, "Link.TButton"), top=8)
        self.theme.frame(self.body, height=self.theme.s(24)).pack()

    def _show_open(self, s):
        self._para("Ending the session saves it like a commit: a summary, dated entries in the history of your contexts, "
                   "and notes for your goals. First you see exactly what the sub-agent would read. There's nothing to "
                   "approve item by item, and you can undo it or continue the session afterwards.", "Muted.TLabel")
        if s and s["state"] == "open":
            self._buttons(("End session", self.app.conversation.end_session, "Accent.TButton"), top=8)

    # ------------------------------------------------------------------ the two reviews
    def _show_review(self, p):
        t, first = self.theme, p.state == "review"
        if first and any(safety.danger_cue(x["text"]) for x in p.frozen.turns if x["role"] != "assistant"):
            HelpPanel(self.body, self.app).frame.pack(fill="x", pady=(t.s(14), 0), **self._pad())
        self._heading("Let the sub-agent read this session?" if first else "Compare with earlier entries?", top=20)
        show_destination(t, self.body, p.destination)
        note_panel(t, self.body, FIRST_NOTE if first else MORE_NOTE)
        if first and p.frozen.omitted:
            n = p.frozen.omitted
            self._para(f"This session is long: its first {n} message{'s are' if n != 1 else ' is'} left out, and the "
                       "saved record will say so.")
        if first and (not p.frozen.contexts or p.proposed):
            self._offer_sections(p)
        self.choice = {}
        for job in p.jobs if first else p.more:
            var = self.choice[job.purpose] = tk.BooleanVar(value=True)
            ttk.Checkbutton(self.body, text=_sentence(agents.PURPOSES[job.purpose]), variable=var).pack(
                anchor="w", pady=(t.s(12), t.s(2)), **self._pad())
            text_box(t, self.body, job.text, box_height(job.text, 12), editable=False).pack(fill="x", **self._pad())
            ttk.Label(self.body, text="App instructions", style="Muted.TLabel").pack(anchor="w", pady=(t.s(4), 0),
                                                                                    **self._pad())
            text_box(t, self.body, job.system, 3, editable=False).pack(fill="x", **self._pad())
        self.compare = tk.BooleanVar(value=True)
        if first and any(j.purpose == "observations" for j in p.jobs):
            ttk.Checkbutton(self.body, variable=self.compare, text=(
                "Then compare new entries with earlier ones (you review that text first)")).pack(
                anchor="w", pady=(t.s(14), 0), **self._pad())
        if first:
            self._buttons(("Send and save the results", self._approve, "Accent.TButton"))
        else:
            self._buttons(("Send", self._approve_more, "Accent.TButton"),
                          ("Skip and save", lambda: self._approve_more(()), "TButton"))
        self._ways_out()

    def _offer_sections(self, p):
        """No context was selected in this session: none is used unless the user picks some here. Those the app chose during the
        session are proposed, and can be changed before anything is sent."""
        t, contexts, used = self.theme, self.ctl.contexts(), {c["id"] for c in p.frozen.contexts}
        if used:
            self._para("New entries may go into the contexts this session used. Change them here if you like; the text below then changes too:")
        else:
            self._para("No context is selected in this session, so nothing is added to your contexts or goals. The summary "
                       "is still written." + (" To add dated entries as well, choose where they may go:" if contexts else ""))
        if not contexts:
            return
        picked = {c["id"]: tk.BooleanVar(value=c["id"] in used) for c in contexts}
        for c in contexts:
            ttk.Checkbutton(self.body, text=c["name"], variable=picked[c["id"]]).pack(anchor="w", **self._pad())

        def use():
            ids = [i for i, v in picked.items() if v.get()]
            if not ids and not used:
                self.app.announce("Choose at least one context first.")
                return
            self._act(lambda: self.ctl.choose_sections(self.sid, ids))
        self._buttons(("Use these contexts", use, "TButton"), top=4)

    def _chosen(self):
        return {k for k, v in self.choice.items() if v.get()}

    def _approve(self):
        self._act(lambda: self.ctl.approve_processing(self.sid, self._chosen(), self.compare.get()))

    def _approve_more(self, purposes=None):
        self._act(lambda: self.ctl.approve_more(self.sid, self._chosen() if purposes is None else purposes))

    def _show_running(self, p):
        self._heading("Working on the summary…", top=20)
        self._para(f"{providers.describe(providers.spec(p.destination['provider']), p.destination['effort'])} is "
                   "reading what you approved. Its answers are checked and saved as soon as they're ready. You can keep "
                   "using the app; the transcript stays readable in the conversation.", "Muted.TLabel")
        self.early = self.theme.frame(self.body)
        self.early.pack(fill="x", **self._pad())
        wait = max(0.0, (session_flow.PATIENCE if p.branch is None else min(session_flow.PATIENCE, reorganize.SECONDS)) - (time.monotonic() - p.since))
        self.body.after(int(wait * 1000) + 50, lambda: self._offer_early(p, p.token))
        self._buttons(("Stop", self._stop, "TButton"), ("Stop and write it myself", self._write_myself, "TButton"),
                      ("Return to chat", self._return_to_chat, "Link.TButton"))

    def _offer_early(self, p, token):
        """After a while: go on with the answers that are there. Asked again until there is one."""
        if p.token is None or p.token is not token or self.ctl.processing_for(p.sid) is not p or self.sid != p.sid or not self.early.winfo_exists():
            return
        if not p.arrived and not p.more and p.branch is None:
            self.body.after(1000, lambda: self._offer_early(p, token))
            return
        missing = [agents.PURPOSES[k] for k in sorted(p.sent - p.arrived.keys())]
        WrapLabel(self.early, text=f"This takes longer than usual. Still waiting to {'; '.join(missing)}. You can save what is there; the rest is then "
                                   "left out, and nothing more is sent.").pack(fill="x", pady=(self.theme.s(8), self.theme.s(4)))
        ttk.Button(self.early, text="Save what is there", command=lambda: self._act(lambda: self.ctl.finish_early(self.sid))).pack(anchor="w")

    # ------------------------------------------------------------------ the organization of one large context
    def _show_organize(self, p):
        b, t = p.branch, self.theme
        self._heading(f"Look at how “{b.name}” is organized?", top=20)
        self._para({"asked": "You asked for this.", "topic": f"“{b.topic}” came up in several sessions, so it may deserve a place of its own.",
                    "overlap": "Two contexts inside it hold many of the same notes, so they may belong together."}.get(
            b.why, "It has grown so large that fitting notes get harder to find.") + " Everything from this session is ready and can be saved without it.")
        if p.branch_failed:
            self._para(f"The sub-agent gave no answer: {REASONS.get(p.branch_failed, 'something went wrong')}. You can send the same text again, or save now.")
        note_panel(t, self.body, "Nothing of this has been sent yet. If you agree, the sub-agent reads the text below in one new conversation and may "
                                 "propose how to divide it. You see its proposal before anything changes, and no note is reworded or deleted.")
        show_destination(t, self.body, p.destination)
        hidden = sum(len(n) for n in b.notes.values()) - sum(b.shown.values())
        if hidden:
            self._para(f"{hidden} more notes don't fit and aren't sent. They stay where they are.", "Muted.TLabel")
        text_box(t, self.body, b.text, box_height(b.text, 14), editable=False).pack(fill="x", pady=(t.s(8), 0), **self._pad())
        ttk.Label(self.body, text="App instructions", style="Muted.TLabel").pack(anchor="w", pady=(t.s(4), 0), **self._pad())
        text_box(t, self.body, reorganize.SYSTEM, 3, editable=False).pack(fill="x", **self._pad())
        self._buttons(("Try again" if p.branch_failed else "Review organization", lambda: self._act(lambda: self.ctl.organize(self.sid)), "Accent.TButton"),
                      ("Keep current structure and save", lambda: self._act(lambda: self.ctl.keep_structure(self.sid)), "TButton"))
        self._ways_out()

    def _show_plan(self, p):
        plan, t = p.plan, self.theme
        b, names = plan.branch, {c["id"]: c["name"] for c in self.ctl.contexts()}
        effects = self.ctl.structure_effects(plan)
        self.moves = []
        if plan.kind == "merge":
            self._heading(f"Put “{names[plan.close]}” into “{names[plan.keep]}”?", top=20)
            self._para(plan.reason)
            self._para(f"“{names[plan.keep]}” then holds the notes of both. Goals of “{names[plan.close]}” move along, and you can undo it.", "Muted.TLabel")
            for n in b.notes[plan.close]:
                self._para(f"• {personal_repo.date_label(n.date)} · {n.text}")
        else:
            self._heading(f"A proposal for “{b.name}”", top=20)
            self._para(plan.reason)
            for name, (before, after) in plan.sizes().items():
                self._para(f"{name}: about {after:,} tokens" + (f" (now {before:,})" if before != after else ""), "Muted.TLabel")
            for c in plan.children:
                self._heading(c.name + ("" if c.context_id else " (new)"))
                self._para(c.about, "Muted.TLabel")
                if c.overview:
                    self._para(f"Overview: {c.overview}", "Muted.TLabel")
                rows = []
                for n in c.notes:
                    var = tk.BooleanVar(value=True)
                    row = t.frame(self.body)
                    row.pack(fill="x", **self._pad())
                    ttk.Checkbutton(row, variable=var).pack(side="left", anchor="n")
                    also = "  (stays in its other contexts too)" if n.id in effects["shared"] else ""
                    WrapLabel(row, text=f"{personal_repo.date_label(n.date)} · {n.text}{also}").pack(side="left", fill="x", expand=True)
                    rows.append((n.id, var))
                self.moves.append(rows)
            moved = {n.id for c in plan.children for n in c.notes}
            left = [n for n in b.notes[b.context_id] if n.id not in moved]
            self._heading(f"Stays in {b.name}")
            self._para(f"Its own text, its goals and {len(left)} {'note' if len(left) == 1 else 'notes'}. A note you untick stays here too.", "Muted.TLabel")
            for n in left[:12]:
                self._para(f"• {personal_repo.date_label(n.date)} · {n.text}")
            if len(left) > 12:
                self._para(f"… and {len(left) - 12} more", "Muted.TLabel")
        for x in effects["links"]:
            self._para(f"The connection between {x['a']} and {x['b']} (“{x['scope']}”) rests on notes that move. It pauses, and is offered to you again "
                       "for the new place if the moved notes still show it.", "Muted.TLabel")
        self._para("Words, dates, versions and other contexts of the notes stay as they are.", "Muted.TLabel")
        self._buttons(("Apply and save", self._accept_plan, "Accent.TButton"),
                      ("Keep current structure and save", lambda: self._act(lambda: self.ctl.keep_structure(self.sid)), "TButton"))
        self._ways_out()

    def _accept_plan(self):
        keep = [{i for i, v in rows if v.get()} for rows in self.moves] or None
        self._act(lambda: self.ctl.accept_organization(self.sid, keep))

    def _show_partial(self, p):
        self._heading("Not everything worked", top=20)
        for purpose, code in p.failed.items():
            self._para(f"It couldn't {agents.PURPOSES[purpose]}: {REASONS.get(code, 'something went wrong')}.")
            if code == "rejected":
                for note in validation.notes({purpose: p.draft.checks[purpose].to_json()}):
                    self._para(note, "Muted.TLabel")
        kept = [agents.PURPOSES[k] for k in p.results]
        self._para((f"This worked and is kept: {'; '.join(kept)}. " if kept else "") + "Nothing was saved yet.",
                   "Muted.TLabel")
        retry = ("Try again", lambda: self._act(lambda: self.ctl.retry_processing(self.sid)), "Accent.TButton")
        finish = ("Save without it", lambda: self._act(lambda: self.ctl.finish_processing(self.sid)), "TButton")
        self._buttons(*((retry, finish) if kept else (retry,)))
        self._para("Trying again sends the same text you approved, only for what failed.", "Muted.TLabel")
        self._ways_out()

    def _show_failed(self, code, message):
        no_agent = code == "no_agent"
        self._heading({"no_agent": "No sub-agent to write the summary", "stopped": "Stopped",
                       "not_ready": "This session has ended but isn't saved yet"}.get(
            code, "The session couldn't be saved"), top=20)
        self._para(message or "Nothing was saved yet.", "TLabel" if message else "Muted.TLabel")
        if no_agent:
            self._para("Nothing was sent. You can write the summary yourself, or prepare it once a sub-agent is set up.",
                       "Muted.TLabel")
        p = self.ctl.processing_for(self.sid)
        if p and p.state == "unsaved":                  # the answers are here; only saving them failed
            prepare = ("Save again", lambda: self._act(lambda: self.ctl.save_processing(self.sid)), "Accent.TButton")
        else:
            prepare = ("Prepare the summary" if code in ("not_ready", "stopped") else "Try again", self._prepare,
                       "TButton" if no_agent else "Accent.TButton")
        settings = ("Open Settings", lambda: self.app.show_page("settings"), "Accent.TButton")
        self._buttons(*((settings, prepare) if no_agent else (prepare,)))
        self._ways_out()

    # ------------------------------------------------------------------ the user's own summary
    def _show_write_myself(self):
        t = self.theme
        self._heading("Your summary", top=20)
        self._para("It's saved as this session's summary. Your contexts and goals change only by what an agent's "
                   "answers already added to this session, if you let one read it.", "Muted.TLabel")
        box = text_box(t, self.body, self.writing[self.sid], 10)
        box.pack(fill="x", pady=t.s(6), **self._pad())
        box.bind("<KeyRelease>", lambda e, sid=self.sid: self.writing.update({sid: box.get("1.0", "end-1c")}))
        box.focus_set()

        def save():
            text = box.get("1.0", "end-1c").strip()
            if not text:
                self.app.announce("Write the summary first, or choose End without a summary.")
                return
            self.writing[self.sid] = text
            if self._done(lambda: self.ctl.write_summary_myself(self.sid, text), "Summary saved"):
                self.writing.pop(self.sid, None)
                self.app.after_review()

        self._buttons(("Save summary", save, "Accent.TButton"),
                      ("Cancel", lambda: (self.writing.pop(self.sid, None), self.refresh()), "TButton"), top=4)

    # ------------------------------------------------------------------ a session-only chat asks before saving
    def _show_session_only(self, draft):
        t = self.theme
        self._heading("Save this session-only chat to this device?", top=20)
        self._para("This chat isn't kept on this device, but your contexts, goals and Mental State are. Saving adds "
                   "what's below to them; the summary itself stays only until you close the app.", "Muted.TLabel")
        self._draft_preview(draft)
        row = self._buttons(
            ("Save to this device", lambda: self._done(lambda: self.ctl.save_pending_commit(self.sid), "Saved")
             and self.app.after_review(), "Accent.TButton"), ("Don't save", self._close_without, "TButton"), top=16)
        ttk.Button(row, text="Return to chat", style="Link.TButton", command=self._return_to_chat).pack(side="right")
        t.frame(self.body, height=t.s(24)).pack()

    def _draft_preview(self, draft):
        names = {c["id"]: c["name"] for c in self.ctl.contexts()}
        if draft.summary:
            self._heading("Summary")
            for para in draft.summary.split("\n\n"):
                self._para(para)
        if draft.observations:
            self._heading("For your contexts")
            for o in draft.observations:
                where = ", ".join(names[c] for c in o["context_ids"] if c in names)
                self._para(f"{where} · {self._entry_line(o['text'], o['date'], o['status'])}")
        for v in draft.overviews:
            self._para(f"Overview of {names.get(v['context_id'], 'a deleted context')}: {v['text']}")
        if draft.feelings:
            self._heading("For Mental State")
            for e in draft.feelings:
                f = e["fields"]
                self._para(" · ".join(x for x in (mental_repo.when_text(f), ", ".join(f["emotions"]),
                                                  f.get("words"), f.get("safety_text")) if x))
        if draft.goals:
            self._heading("Goals")
            for g in draft.goals:
                met = f" (milestones to mark met: {len(g['met'])})" if g["met"] else ""
                self._para(f"{g['name']}: {g['note'] or 'progress'}{met}")
        for note in validation.notes({k: c.to_json() for k, c in draft.checks.items()}):
            self._para(note, "Muted.TLabel")

    @staticmethod
    def _entry_line(text, day, status):
        return (f"{personal_repo.date_label(day or '')} · {text}"
                + ("  (a reading by the agent, not confirmed)" if status == "tentative" else ""))

    # ------------------------------------------------------------------ what was saved
    def _show_committed(self, s):
        t = self.theme
        tk.Label(self.body, image=t.image("session-complete"), bd=0).pack(pady=(t.s(20), t.s(8)))
        t.paint(self.body.winfo_children()[-1], bg="background")
        ttk.Label(self.body, text=s["title"], style="Heading.TLabel").pack(anchor="w", **self._pad())
        commit = self.ctl.last_commit(s["id"])
        rec = commit["record"] if commit else {}
        found = self.ctl.commit_details(s["id"]) or {"sections": [], "notes": [], "feelings": [], "log": {}}
        if s["summary"]:
            for para in s["summary"].split("\n\n"):
                self._para(para)
        else:
            self._para("Ended without a summary.", "Muted.TLabel")
        for key, title in LOG_TITLES:
            if found["log"].get(key):
                self._heading(title)
                for point in found["log"][key]:
                    self._para(f"• {point}")
        if found["sections"]:
            self._heading("In your contexts")
            for section in found["sections"]:
                for e in section["entries"]:
                    self._para(f"{section['name']} · {self._entry_line(e['text'], e['event_date'], e['status'])}")
        if found.get("corrected"):
            self._heading("Corrected in your contexts")
            for e in found["corrected"]:
                what = "no longer used, because you took it back" if e["how"] == "retract" else "the earlier wording stays under What changed"
                self._para(f"{', '.join(e['names'])} · {self._entry_line(e['text'], e['event_date'], 'confirmed')}  ({what})")
        if found["feelings"]:
            self._heading("In Mental State")
            for e in found["feelings"]:
                note = "  (not confirmed)" if e["status"] == "tentative" else ""
                self._para(f"{mental_repo.when_text(e)} · {mental_repo.feelings_text(e) or 'A safety note'}{note}")
        if found["notes"] or rec.get("milestones"):
            self._heading("Goals")
            for n in found["notes"]:
                self._para(f"{n['goal']}: {n['text']}")
            for m in rec.get("milestones", []):
                self._para(f"✓ Milestone met: {m['title']} ({m['goal']})")
        for q in self._quiet_notes(commit, rec):
            self._para(q, "Muted.TLabel")
        self._para("You can continue this session at any time; the next End session covers only what comes "
                   "after this point." + (" The Claude or Codex conversation is kept, so it picks up where it left "
                                          "off." if s.get("provider_conversation") else ""), "Muted.TLabel")
        offer = self.ctl.pattern_review_open(s["id"])
        if offer:
            self._heading("Pattern review")
            self._para("The session is saved. If you like, look now for what keeps happening across your notes. It is checked on this computer first, and you see "
                       "everything before it is sent.")
            self._buttons(("Prepare the pattern review", lambda: self.app.show_page("patterns", commit=offer), "TButton"), top=4)
        buttons = [("Continue session", self._continue, "Accent.TButton")]
        changed = any(rec.get(k) for k in ("contexts", "observations", "evidence", "corrected", "feelings", "notes", "milestones",
                                           "overviews", "links")) or (rec.get("structure") or {}).get("kind") in ("split", "merge")
        if commit and changed and not commit["undone_utc"]:
            buttons.append(("Undo what was added", self._undo, "TButton"))
        if found["sections"]:
            buttons.append(("Open contexts", lambda: self.app.show_page("contexts"), "Link.TButton"))
        if found["feelings"]:
            buttons.append(("Open Mental State", lambda: self.app.show_page("mental"), "Link.TButton"))
        self._buttons(*buttons)
        if self.ctl.helper_log(s["id"]):
            self._buttons(("What the sub-agent received", lambda: show_helper_log(self.app), "Link.TButton"), top=4)
        t.frame(self.body, height=t.s(24)).pack()

    @staticmethod
    def _quiet_notes(commit, rec):
        """What was left out, not done or undone."""
        def count(n, one, many):
            return f"{n} {one if n == 1 else many}"
        out = []
        if rec.get("observations"):
            out.append(f"Saved {count(len(rec['observations']), 'observation', 'observations')}.")
        if rec.get("replaced"):
            out.append(count(len(rec["replaced"]), "earlier entry is", "earlier entries are") + " kept as how it was then.")
        again = len(rec.get("evidence", [])) - sum(c["type"] == "observation" for c in rec.get("corrected", []))
        if again > 0:
            out.append(count(again, "entry was", "entries were")
                       + " already there; this session was added as another source.")
        if rec.get("held"):
            out.append(count(len(rec["held"]), "correction waits", "corrections wait") + " for you, because the entry changed meanwhile. "
                       "It is under Contexts, in the open questions, and is used nowhere until then.")
        if rec.get("reopened"):
            out.append(f"Who is meant is open again for {count(rec['reopened'], 'note', 'notes')}, because you may have mixed people up.")
        for key, one, many in (("mentions", "name", "names"), ("occasions", "occasion told again", "occasions told again")):
            if rec.get(key):
                out.append(f"{count(rec[key], one, many)} to settle: see the open questions under Contexts.")
        if rec.get("links"):
            out.append(f"{count(rec['links'], 'possible connection', 'possible connections')} between contexts to look at: see the open questions under Contexts.")
        if s := rec.get("structure"):
            out.append({"split": f"“{s['name']}” was divided: {count(s.get('moved', 0), 'note', 'notes')} moved.",
                        "merge": f"Two contexts inside “{s['name']}” were put together: {count(s.get('moved', 0), 'note', 'notes')} moved.",
                        "changed": f"“{s['name']}” stays as it is, because something in it changed after you looked at the proposal.",
                        "keep": f"The sub-agent suggests keeping “{s['name']}” as it is.",
                        "refused": f"“{s['name']}” stays as it is. The proposal wasn't used: {s.get('why')}.",
                        "declined": f"“{s['name']}” stays as it is."}[s["kind"]])
        if rec.get("deferred"):
            out.append(count(rec["deferred"], "context keeps its", "contexts keep their") + " earlier overview for now; its dated entries are "
                       "used instead, and the overview can be renewed after a later session.")
        out += validation.notes(rec.get("checks", {}))
        if rec.get("left_out") and "checks" not in rec:     # a commit of an earlier version
            out.append("Left out: " + count(rec["left_out"], "suggestion", "suggestions") + " that couldn't be traced to "
                       "your own words, or that you had disagreed with before.")
        if rec.get("omitted_turns"):
            out.append(f"The first {count(rec['omitted_turns'], 'message', 'messages')} didn't fit and "
                       "weren't read by the sub-agent.")
        jobs = rec.get("jobs", {})
        for state, text in (("failed", "Didn't work"), ("skipped", "Skipped")):
            names = [agents.PURPOSES[k] for k, v in jobs.items() if v == state and k in agents.PURPOSES]
            if names:
                out.append(f"{text}: {'; '.join(names)}.")
        if rec.get("unconfirmed"):
            out.append(count(len(rec["unconfirmed"]), "suggestion", "suggestions") + " from the chat you didn't confirm "
                       + ("was" if len(rec["unconfirmed"]) == 1 else "were") + " left out.")
        out += [f"Not saved: {x}." for x in rec.get("skipped", [])]
        if commit and commit["undone_utc"]:
            out.append("What this session had added was undone.")
        return out

    # ------------------------------------------------------------------ actions
    def _done(self, action, message):
        """Runs an action that saves. Returns True when it worked."""
        try:
            action()
        except Exception as e:  # noqa: BLE001 - a disk error or a changed session: nothing was written
            self.app.announce(f"Not saved: {e}")
            self.refresh()
            return False
        self.failed.pop(self.sid, None)
        self.app.announce(message)
        return True

    def _act(self, action):
        self.failed.pop(self.sid, None)
        try:
            action()
        except (ValueError, RuntimeError) as e:
            self.app.announce(str(e))
            return
        self.app.pump()
        if self.ctl.processing_for(self.sid):          # else it was saved, and the event already refreshed the page
            self.refresh()
            self.scroll.to_top()

    def _prepare(self):
        self._act(lambda: self.ctl.start_draft(self.sid, self.ctl.session(self.sid)["revision"]))

    def _stop(self):
        p = self.ctl.processing_for(self.sid)
        if p and p.token:
            p.token.cancel()
            self.app.pump()

    def _write_myself(self):
        self._stop()
        self.writing.setdefault(self.sid, "")
        self.refresh()

    def _close_without(self):
        if self._done(lambda: self.ctl.close_without_summary(self.sid), "Session ended without a summary"):
            self.writing.pop(self.sid, None)
            self.app.after_review()

    def _undo(self):
        try:
            out = self.ctl.undo_commit(self.sid)
        except ValueError as e:
            self.app.announce(str(e))
            return
        msg = "Undone."
        if out["kept"]:
            msg += f" Changed since, so some entries stay in: {', '.join(out['kept'])}."
        self.app.announce(msg)
        self.app.after_review()

    def _continue(self):
        try:
            self.ctl.continue_session(self.sid)
        except ValueError as e:
            self.app.announce(str(e))
            return
        self.app.announce("Session continued. Write when you're ready.")
        self.app.after_return_to_chat()
        self.app.conversation.focus_composer()

    def _return_to_chat(self):
        self.failed.pop(self.sid, None)
        self.writing.pop(self.sid, None)
        self.ctl.return_to_chat(self.sid)
        self.app.after_return_to_chat()

    # ------------------------------------------------------------------ controller events
    def on_review_event(self, event):
        if event.kind == "review_failed" and event.data.get("code") != "partial":
            self.failed[event.session_id] = (event.data.get("code", "failed"), event.data.get("message", ""))
        else:
            self.failed.pop(event.session_id, None)
