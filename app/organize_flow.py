"""Controller part: a look at the organization of one large context, as an optional last step of End session.

Everything else of the session is ready by then, so the user can always save without it. When a context qualifies
(`app/reorganize.py`), the page says why and shows the exact text; one call follows only if the user sends it. The checked proposal is
shown whole, and what the user accepts is written with the rest of the session, in the same commit and with the same Undo. Saving
first closes this run: nothing is prepared or sent later by itself.
"""
from app import links_repo, recall, reorganize, safety
from app import eligible as eligible_mod
from app import validation as v
from app.agents import HelperJob

WHY_NOT = {"no_children": "it named no notes to move", "too_small": "a new part would have too few occasions of its own",
           "too_deep": "the context is as deep in the tree as such a split may go", "same_scope": "two parts would be about the same",
           "mostly_shared": "most notes would belong to several parts", "only_renamed": "it would only have given everything a new name",
           "no_better_search": "your notes would not be easier to find", "partial": "it had not seen all of it",
           "permissions": "the two may not be used in the same way", "own_text": "one of them holds text or a place you set yourself",
           v.LIMIT: "it named too many new parts"}


class OrganizeMixin:
    def ask_organize(self, context_id, on=True):
        """"Look at this context's organization": a mark for the next End session, which asks before anything is sent."""
        reorganize.ask(self.store, context_id, on)

    def organize_asked(self, context_id):
        return context_id in reorganize.asked(self.store)

    def _find_branch(self, p):
        """The context whose organization is worth a look now, with the exact request, or None."""
        d = p.draft
        if p.branch_closed or not p.destination or self.role_block_reason("sub", persistence=self.session(p.sid)["persistence"]):
            return None
        wanted = reorganize.asked(self.store)
        elig = eligible_mod.resolve(self.store, [*(c["id"] for c in p.frozen.contexts), *wanted], self._closed_here(p.sid))
        touched = [c for o in d.observations if o.get("action") not in ("same", "ignore") for c in o["context_ids"]]
        ids = [i for i in dict.fromkeys([*wanted, *touched]) if i in elig.allowed]
        # What this very session corrects, replaces or takes back stays where it is.
        skip = elig.notes | {o["with"]["id"] for o in d.observations if o.get("with") and o.get("action") in ("correct", "retract", "supersede")}
        found = reorganize.due(self.store, ids, skip, d.observations)
        return reorganize.request(self.store, found, skip, d.observations) if found else None

    def _organizing(self, sid, *states):
        p = self.processing_for(sid)
        if p is None or p.branch is None or p.state not in states:
            raise ValueError("Nothing is waiting for that.")
        return p

    def organize(self, sid):
        """Sends the text the user read. Also after a failure or Stop: the same text again."""
        p = self._organizing(sid, "organize")
        if p.destination != self._helper_destination():
            raise ValueError("The sub-agent changed in Settings. Keep the current structure for now, or prepare the review again.")
        now = self._find_branch(p)
        if now is None or (now.context_id, now.text) != (p.branch.context_id, p.branch.text):
            p.branch = now
            if now is None:
                self._finish(p)
                return
            self._show_state(p)
            raise ValueError("The context changed meanwhile. Read the new text before you send it.")
        p.state, p.branch_failed = "running", ""
        job = HelperJob("organize", reorganize.SYSTEM, now.text, reorganize.schema(now.labels, **now.offer), {})
        self._start(p, [job], lambda job, data: data, lambda results, failed: self._read_plan(p, results, failed))

    def _read_plan(self, p, results, failed):
        if failed:
            p.state, p.branch_failed = "organize", next(iter(failed.values()))
            self._show_state(p)
            return
        why = ""
        try:
            p.plan = reorganize.parse(results["organize"], p.branch, self.store)
        except reorganize.Refused as e:
            why = WHY_NOT.get(e.code, "it could not be followed safely")
        if p.plan is None:
            self._close_branch(p, {"kind": "refused" if why else "keep", "why": why})
            return
        p.state = "organized"
        self._show_state(p)

    def _show_state(self, p):
        self.listener(self._event("session_review", p.sid, {"revision": p.revision}))

    def keep_structure(self, sid):
        """Saves the session without changing the organization. After the user said no, the same context comes up again only once it
        grew; when the sub-agent merely gave no answer, a later End session may offer it again."""
        p = self._organizing(sid, "organize", "organized", "running")
        if p.token is not None:
            token, p.token = p.token, None
            token.cancel()
            self._close_branch(p, None)
            return
        self._close_branch(p, None if p.branch_failed else {"kind": "declined", "why": ""})

    def _close_branch(self, p, looked):
        p.branch_closed, p.plan = True, None
        if looked:
            p.draft.looked = {"context_id": p.branch.context_id, "name": p.branch.name, **looked}
        self._finish(p)

    def accept_organization(self, sid, keep=None):
        """`keep`: for each part of a split, the IDs of the notes that the user left in it. Everything else stays where it is."""
        p = self._organizing(sid, "organized")
        plan = p.plan
        if keep is not None and plan.kind == "split":
            plan = reorganize.only(plan, keep)
            try:
                reorganize.check(plan, self.store)
            except reorganize.Refused as e:
                raise ValueError(f"With that choice it isn't worth a split: {WHY_NOT.get(e.code, 'something changed')}. "
                                 "Tick more notes, or keep the current structure.") from None
        p.draft.structure, p.branch_closed = plan, True
        self._finish(p)

    def structure_effects(self, plan):
        """What the page says beside the notes: connections that rest on moved notes, notes that also stay elsewhere, and goals."""
        moved = [n.id for c in plan.children for n in c.notes] or [n.id for n in plan.branch.notes.get(plan.close, ())]
        source = plan.close or plan.branch.context_id
        shared = {n for n in moved if self.store.execute("SELECT COUNT(*) FROM observation_contexts WHERE observation_id = ?", (n,)).fetchone()[0] > 1}
        return {"links": [x for x in self.links() if source in (x["a_id"], x["b_id"]) and any(i in moved for i, _, _ in x["support"])], "shared": shared}

    # ------------------------------------------------------------------ connections
    def links_on(self):
        return self.pref("context_links") == "1"

    def links(self, statuses=("active", "proposed", "suspended")):
        """Connections with the names of both sides. A suspended one is only listed if the user had accepted it."""
        names = {i: n.label for i, n in self.tree().items()}
        return [{**x, "a": names[x["a_id"]], "b": names[x["b_id"]]} for x in links_repo.listed(self.store, statuses)
                if x["a_id"] in names and x["b_id"] in names and (x["status"] != "suspended" or x["reviewed_utc"])]

    def decide_link(self, link_id, status, scope=None):
        """"active", "declined" or "blocked". Returns the operation, for Undo."""
        if scope and safety.danger_cue(scope):
            raise ValueError("describe the situation in other words")
        return links_repo.decide(self.store, link_id, status, scope)

    def _possible_links(self, p, existing, old, room):
        """What the comparison may be asked about connections: [{"a", "b", "link", "new", "earlier", "direct"}], with `old` extended by the
        notes needed. Only pairs of contexts this review holds: those one occasion of the session is in and that the user connected
        in so many words, that have an earlier occasion in both, or whose connection rests on a note being corrected."""
        if not self.links_on():
            return []
        tree, sections = self.tree(), {c["id"] for c in p.frozen.contexts}
        usable = {e["id"]: e for e in existing if e["status"] == "confirmed" and not e.get("superseded_by")}
        fresh = [o for o in p.draft.observations if o.get("action") not in ("same", "ignore") and o["origin"] == "user_statement"]
        pairs, together = {}, {}

        def pair(a, b, rank, notes):
            a, b = links_repo.ends(a, b)
            if a != b and {a, b} <= sections and b not in self._above(tree, a) and a not in self._above(tree, b):
                x = pairs.setdefault((a, b), {"a": a, "b": b, "new": [], "rank": rank})
                x["rank"] = min(x["rank"], rank)
                x["new"] += [n for n in notes if all(n is not m for m in x["new"])]
        for o in fresh:
            together.setdefault(o.get("event") or o["key"], []).append(o)
            for target in o.get("fixes") or ():
                for lid in links_repo.of_note(self.store, target):
                    link = links_repo.get(self.store, lid)
                    pair(link["a_id"], link["b_id"], 0, [o])
        for notes in together.values():
            ids = sorted({c for o in notes for c in o["context_ids"]})
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    pair(a, b, 1 if any(o.get("connects") and {a, b} <= set(o["context_ids"]) for o in notes) else 2, notes)
        out = []
        for x in sorted(pairs.values(), key=lambda x: (x["rank"], x["a"], x["b"])):
            known = links_repo.between(self.store, x["a"], x["b"])
            if any(k["status"] == "blocked" for k in known):
                continue
            x["link"] = next((k for k in known if k["status"] in ("active", "proposed", "suspended")), None)
            rests = [r[0] for r in self.store.execute("SELECT observation_id FROM link_evidence WHERE link_id = ?", (x["link"]["id"],))] if x["link"] else []
            both = [i for i, e in usable.items() if {x["a"], x["b"]} <= set(e["context_ids"])]
            if x["rank"] == 2 and not both and not rests:
                continue
            x["earlier"], x["direct"] = [], x["rank"] == 1
            for i in dict.fromkeys([*(i for i in rests if i in usable), *sorted(both, key=lambda i: usable[i]["event_date"] or "", reverse=True)]):
                size = 0 if i in old else recall.tokens(usable[i]["text"]) + 20
                if len(x["earlier"]) < 4 and size <= room:
                    room -= size
                    old[i] = usable[i]
                    x["earlier"].append(i)
            out.append(x)
        return out[:links_repo.MAX_PAIRS]

    @staticmethod
    def _above(tree, node_id):
        out = []
        while tree[node_id].parent:
            node_id = tree[node_id].parent
            out.append(node_id)
        return out
