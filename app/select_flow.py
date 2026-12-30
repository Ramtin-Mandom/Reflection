"""Controller part: letting the app find the sections for a message ("Automatic"), on top of the tree of contexts.

Order of one turn: resolve what may be used (`app/eligible.py`), look for a strong match in it on this computer, ask the
sub-agent over names and descriptions (`app/selector.py`, reviewed first), then build the request from the chosen sections like
any other message (`app/remote_chat.py`). Sections the user picked for the session always come first and use up the same limit. Behind
them the best choice of the sub-agent and the best local match each have a place, before a second one of either.
A failed call adds nothing. The modes "Matching", "Every selected context" and "None" work as before and use none of this.
"""
import hashlib
import json
import re
from dataclasses import replace

from app import continuity, goals_repo, links_repo, personal_repo, recall, retrieval, selector, tree_repo, who
from app import contexts_repo as ctxs
from app import eligible as eligible_mod
from app.agents import HelperJob
from app.memory_index import WEAK

NOTHING_FOUND = "The sub-agent gave no usable answer in time, so this message is answered without further background."
PICKED, FOLLOWS, MATCHED, CHOSEN, EARLIER = ("You picked it for this session.", "The conversation is still about this.",
                                             "A note there fits your message closely.", "The sub-agent chose it for this message.",
                                             "Your message asks about earlier conversations.")

# "What happened next?" asks about the same matter without a word that points back to it.
_GOES_ON = re.compile(r"^\W*((ok|okay|and|so|then)\W+)*(what (happened|came|was) (next|then|after|afterwards)|and then|then what|what else|"
                      r"how did (it|that|this) (go|end|turn out)|(tell|say) (me )?more|go on|anything else)\b[^.?!]{0,20}[.?!]*$", re.I)


class SelectMixin:
    budgets = {"normal": selector.NORMAL, "deep": selector.DEEP}
    know_people = True                  # the benchmark compares the tree with and without what is known about people
    _fits = {}                          # the connections offered for the last message: (from, to) -> when they hold
    compact_directory = True            # roots and fitting subsections in one request; False (staged) is kept for the benchmark

    # ------------------------------------------------------------------ the tree
    def tree(self):
        return tree_repo.nodes(self.store)

    def set_up_tree(self):
        """Called once by the app when it starts: an empty profile gets the starting sections. Others see the mapping review."""
        return tree_repo.seed_new_profile(self.store)

    def mapping_open(self):
        """Whether this profile has sections from before the tree and the user hasn't placed them yet."""
        return tree_repo.seeded(self.store) is None and bool(self.contexts())

    def missing_seeds(self):
        """[(key, name)] of the starting sections this profile doesn't have yet. One the user removed is not missing."""
        have = tree_repo.seeded(self.store) or []
        return [(key, name) for key, name, _ in tree_repo.SEEDS if key not in have]

    def apply_mapping(self, choices):
        return tree_repo.apply_mapping(self.store, choices)

    def add_child_context(self, parent_id, name, description=""):
        return tree_repo.add_child(self.store, parent_id, name, description)

    def place_context(self, context_id, parent_id=None, **settings):
        return tree_repo.place(self.store, context_id, parent_id, **settings)

    # ------------------------------------------------------------------ choices of this session
    def _tree_choices(self):
        return self.session_consent().get("tree") or {}

    def _save_tree_choices(self, **changes):
        consent = self.session_consent()
        consent["tree"] = {**(consent.get("tree") or {}), **changes}
        self._save_consent(consent)

    def excluded_here(self):
        return list(self._tree_choices().get("excluded", []))

    def exclude_here(self, context_id, on=True):
        """Keeps a section (and what is below it) out of the rest of this session."""
        left = [i for i in self.excluded_here() if i != context_id]
        self._save_tree_choices(excluded=left + [context_id] if on else left)
        if on:
            self.unselect_context(context_id)

    def broad_recall(self):
        """Whether the user allowed broader recall in this session. It only counts while the depth is Deep."""
        return bool(self._tree_choices().get("broad")) and self.current.settings.depth.value == "deep"

    def set_broad_recall(self, on):
        if on and self.current.settings.depth.value != "deep":
            raise ValueError("Broader recall is for the depth “Deep”. Choose that first.")
        self._save_tree_choices(broad=bool(on))

    def recall_budget(self):
        return self.budgets["deep" if self.broad_recall() else "normal"]

    # ------------------------------------------------------------------ what may be used
    def tree_ready(self):
        return any(n.use == "auto" for n in self.tree().values())

    def automatic(self, origin="pc"):
        """Whether the app chooses the sections for this message. Never for a message from the phone, which can't review that."""
        return origin == "pc" and self.current.mode != "yapping" and self.helper_mode() == "directory"

    def eligible(self):
        return eligible_mod.resolve(self.store, self.current.context_ids, self.excluded_here())

    def who_is_meant(self, message):
        """`who.Who`: what this message may use, once it is settled whom its names mean."""
        elig = self.eligible()
        if not self.know_people:
            return who.Who(elig, message)
        return who.read(self.store, elig, message, self._active_path(self._earlier_topics(self.current.id), elig))

    def _eligible_goals(self, elig, goals):
        """Goals without those that also belong to a closed section."""
        if not elig.blocked:
            return goals
        return [g for g in goals if not set(goals_repo.goal_context_ids(self.store, g["id"])) & elig.blocked]

    def directory(self, elig, message="", strong=(), found=None):
        """The cards the sub-agent may see: sections for automatic use, pinned ones first, then the starting sections. A card says when
        there is nothing in its section, as far as this chat may use it; whom a message means doesn't change that."""
        seeds = {key: n for n, (key, _, _) in enumerate(tree_repo.SEEDS)}
        nodes = [n for i, n in elig.tree.items() if n.use == "auto" and i in elig.allowed]
        nodes.sort(key=lambda n: (not n.pinned, seeds.get(n.seed, len(seeds))))
        open_ = self.eligible()
        full = self.memory_index().filled([n.id for n in nodes], open_.blocked, open_.skip)
        under = {n.id: any(i in full for i in tree_repo.below(elig.tree, n.id)) for n in nodes}
        cards = {n.id: selector.Card(n.id, n.name, n.description, n.path, notes="" if n.id in full else selector.INSIDE if under[n.id] else selector.EMPTY)
                 for n in nodes}
        kids = {}
        for n in nodes:
            if n.parent in cards:
                kids.setdefault(n.parent, []).append(n.id)
        points = retrieval.local_scores(found, [{"id": c.id, "name": c.name} for c in cards.values()], message, self.retrieval) if found else {}
        d = selector.Directory(cards, [n.id for n in nodes if n.parent not in cards], kids, self._neighbors(elig, message, cards),
                               weight={i: round(sum(p.values()), 6) for i, p in points.items()})
        return selector.with_matches(d, [c for m in strong for c in m.contexts])

    def _neighbors(self, elig, message, cards):
        """{context ID: [Card]}: contexts one accepted connection away that fit this message. Off unless the user turned it on."""
        if not self.links_on():
            return {}
        found = links_repo.fitting(self.store, elig, message, set(cards))
        out = {i: [replace(cards[b], reason=scope) for b, scope in rows if b in cards] for i, rows in found.items()}
        self._fits = {(i, c.id): c.reason for i, rows in out.items() for c in rows}
        return out

    def _active_path(self, earlier, elig):
        """The sections the conversation is about now: those of the last message that had any."""
        return [i for i in next((t for t in reversed(earlier) if t), ()) if i in elig.allowed]

    def _strong(self, message, elig, found):
        return [retrieval.Strong(m.id, tuple(c for c in m.contexts if c in elig.allowed))
                for m in retrieval.strong_matches(found, message, self.retrieval)]

    def _goes_on(self, message, active, strong):
        """A clear continuation needs no new choice, unless a note elsewhere fits it closely. A message with a topic word of its own
        is not one, however short: the sub-agent then sees where the conversation is and says whether it stays there."""
        own = recall._terms(message) - WEAK
        return bool(active) and bool(_GOES_ON.search(message) or not own and (recall.is_follow_up(message) or retrieval.leans(message))) \
            and not any(not set(m.contexts) & set(active) for m in strong)

    # ------------------------------------------------------------------ the sub-agent's part
    def check_picks(self):
        """Raises when the user picked more sections than one message can use. Only they can say which matter most."""
        most, picked = self.recall_budget().contexts, self.selected_contexts()
        if len(picked) > most:
            raise ValueError(f"You picked {len(picked)} contexts, and one message can use {most}. Unpick those that matter least, "
                             "or choose “Every selected context” in the context menu.")

    def _selecting_job(self, message, meant):
        """(HelperJob or None, scope, lines that may follow in later requests)."""
        budget, elig = self.recall_budget(), meant.eligible
        room = budget.contexts - len([i for i in elig.selected])
        active = self._active_path(self._earlier_topics(self.current.id), elig)
        found = self.memory_index().search(meant.words or message, elig.allowed, elig.blocked, elig.skip)
        strong = self._strong(message, elig, found)
        if room <= 0 or self._goes_on(message, active, strong) or not active and not strong and continuity.names_nothing(message):
            return None, set(), []
        d = self.directory(elig, message, strong, found)
        if not d.roots:
            return None, set(), []
        before = self._known_before(message) if active else ""
        first = selector.going_on(message, d, budget, active, before) if active \
            else selector.opening(message, d, budget, compact=self.compact_directory)
        if not first.labels:
            return None, set(), []

        def run(ask):
            return selector.run(lambda m, seconds: ask(m.text, selector.schema(m.labels), seconds), message, d, budget, first,
                                active, before)
        later = [c for c in d.cards.values() if c.id not in first.labels.values()]
        scope = {"purpose:selecting", *(f"card:{c.id}:{card_digest(c)}" for c in d.cards.values()),
                 *(f"link:{c.id}:{card_digest(c)}" for cards in d.neighbors.values() for c in cards)}
        job = HelperJob("selecting", selector.SYSTEM, first.text, selector.schema(first.labels), first.labels, {}, run)
        return job, scope, [" → ".join(c.path) + (f": {c.description}" if c.description else "") + (f" (notes: {c.notes})" if c.notes else "") for c in later]

    def _known_before(self, message):
        """The user's last message, for a short one that refers to it, and only if the sub-agent received that one already."""
        last = next(iter(self._user_texts(1)), "")
        if not last or len(message.split()) > 12:
            return ""
        return last if any(json.dumps(last, ensure_ascii=False)[1:-1] in c["request_text"] and c["status"] == "answered"
                           for c in self.helper_log()) else ""

    # ------------------------------------------------------------------ what the message gets
    def _match_tree(self, text, meant, earlier, helper, ran, delivered):
        """Like `_match_sections`, for the sections the app chose. Returns `Matched`."""
        from app.remote_chat import Matched
        elig = meant.eligible
        budget, selection = self.recall_budget(), helper.get("selecting")
        failed = "selecting" in ran and (selection is None or not selection.answered)
        found = self.memory_index().search(meant.words, elig.allowed, elig.blocked, elig.skip)
        strong, active = self._strong(text, elig, found), self._active_path(earlier, elig)
        out, order, why = Matched(notice=NOTHING_FOUND if failed else ""), [], {}

        def use(cid, reason, only=None):
            if cid in elig.allowed and cid not in order:
                order.append(cid)
                why[cid] = reason
                if only is not None:
                    out.only[cid] = only
        for cid in elig.selected:
            use(cid, PICKED)
        chosen = list(selection.ids) if selection else []
        if not failed:
            if "selecting" not in ran and self._goes_on(text, active, strong):
                for cid in active:
                    use(cid, FOLLOWS)
            homes = {}                             # what the message names, wherever it is: its section -> the notes
            for m in strong:
                home = next((c for c in (*order, *chosen, *homes) if c in m.contexts), None) \
                    or min(m.contexts, key=lambda c: (-len(elig.tree[c].path), elig.allowed.index(c)))
                homes.setdefault(home, []).append(m.id)
                out.lead.setdefault(home, []).append(m.id)
            hollow = selection.hollow if selection else ()
            good = sorted((c for c in chosen if c not in hollow), key=lambda c: c not in homes)
            if chosen and not good and not homes:              # only sections with nothing in them were chosen: the best match, if it is clear
                homes = self._clear_home(text, elig, found)
                out.lead.update({c: list(ids) for c, ids in homes.items()})
            matched = [c for c in homes if c not in order and c not in chosen]
            best = [c for c in list(homes)[:1] if c in matched]
            for cid in (*good[:1], *best, *good[1:], *matched, *(c for c in chosen if c in hollow)):
                source = selection.neighbors.get(cid) if selection else None
                if cid in matched:
                    use(cid, MATCHED, homes[cid])
                else:
                    use(cid, f"Connected with {elig.tree[source].name}: {self._link_reason(source, cid)}" if source in elig.tree else CHOSEN)
        contexts = {c["id"]: c for c in ctxs.get_many(self.store, elig.allowed)}
        out.sections, out.topics = [contexts[i] for i in order], list(order)
        if not failed:
            pool = out.sections or list(contexts.values())
            self._add_continuity(out, text, pool, delivered, elig.notes)
            why.update({c["id"]: EARLIER for c in out.sections if c["id"] not in why})
        out.sections = out.sections[:budget.contexts]
        kept = {c["id"] for c in out.sections}
        out.topics = [i for i in out.topics if i in kept]
        out.reasons = {i: (elig.tree[i].label, why[i]) for i in kept}
        out.people = [(ref, line) for ref, line in meant.lines if out.sections and ref not in delivered]
        out.deeper = bool(selection and selection.evidence in ("earlier", "exception"))
        if self.retrieval_trace is not None:
            self.retrieval_trace.update(
                meant=list(meant.meant), unclear=len(meant.unclear), strategy="directory", asked="selecting" in ran, failed=failed, chosen=chosen, strong=[m.id for m in strong],
                calls=selection.calls if selection else 0, directory_tokens=selection.tokens if selection else 0,
                stopped=selection.stopped if selection else "", cut=selection.cut if selection else 0, settled=dict(selection.settled) if selection else {}, neighbors=dict(selection.neighbors) if selection else {},
                included=[c["id"] for c in out.sections], follow="selecting" not in ran and self._goes_on(text, active, strong))
        return out

    def _clear_home(self, text, elig, found):
        """{section ID: [note IDs]} of the one section whose notes fit the message clearly by the local search, or {}."""
        rows = [{"id": i, "name": elig.tree[i].name} for i in elig.allowed]
        points = {i: sum(p.values()) for i, p in retrieval.local_scores(found, rows, text, self.retrieval).items()}
        best = max(elig.allowed, key=lambda i: points.get(i, 0), default=None)       # of equal ones the first in the user's order
        ids = retrieval.named_notes(found, best, text) if points.get(best, 0) >= self.retrieval.clear else []
        return {best: ids[:3]} if ids else {}

    def _link_reason(self, a, b):
        return self._fits.get((a, b), "")

    def _tree_goals(self, text, elig, included, asks_goals):
        """Goals of the included sections, or, for a question about the user's plans, of every section that may be used."""
        ids = [c["id"] for c in included] or (list(elig.allowed) if asks_goals else [])
        return self._eligible_goals(elig, goals_repo.goals_for_contexts(self.store, ids)) if ids else []

    def _state_now(self, text, origin, context_ids):
        """`_state_of` for a request of this kind. The phone has its own review and gets no second one."""
        if origin != "pc" or not context_ids:
            return {}
        elig = self.who_is_meant(text).eligible if self.automatic(origin) else eligible_mod.resolve(self.store, tuple(context_ids))
        return self._state_of(elig, context_ids)

    def _state_of(self, elig, context_ids):
        """What a prepared request depends on: changes in it mean the request must be built and reviewed again."""
        out, links = {}, links_repo.listed(self.store, ("active",)) if self.links_on() else []
        for c in ctxs.get_many(self.store, context_ids):
            if c["id"] in elig.allowed:
                used = [(x["id"], x["version"]) for x in links if c["id"] in (x["a_id"], x["b_id"]) and {x["a_id"], x["b_id"]} <= set(context_ids)]
                view = elig.overview(c["id"], personal_repo.overview(self.store, c))
                node = elig.tree[c["id"]]
                rows = [(e.ref, e.status, e.over) for e in elig.usable(personal_repo.history(self.store, c))]
                out[c["id"]] = repr((c["name"], c["version"], node.label, node.use, view and (view["version"], view["stale"]), rows, used))
        return out


def card_digest(card):
    return hashlib.sha256("|".join((card.name, card.description, card.reason, *card.path, *([card.notes] if card.notes else []))).encode()).hexdigest()[:16]
