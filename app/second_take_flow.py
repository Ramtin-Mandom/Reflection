"""Controller intents for Second Take. Exercise data stays in memory."""
import os
from dataclasses import dataclass, replace
from datetime import timedelta
from hashlib import sha256

from app import clock, db, experiment_repo, experiment_rules, goals_repo, pattern_repo, pattern_rules, providers, recall
from app import personal_repo, safety, second_take as st
from app import sessions_repo as srepo


@dataclass
class Takeaway:
    origin: object
    text: str
    destination: dict
    sources: tuple
    prepared: object = None
    token: object = None
    answer: str = ""
    question: str = ""
    error: str = ""
    consumed: bool = False


@dataclass(frozen=True)
class PracticeRequest:
    task: str
    system: str
    prompt: str
    message: str
    labels: tuple
    feedback: bool


class SecondTakeMixin:
    def _practice_event(self):
        self.listener(self._event("practice_changed", self.current.id))

    def _live_practice_origin(self, origin):
        if origin is None:
            return True
        if not origin.id:
            return origin is self.current
        row = srepo.get_session(self.conn_for(origin.id), origin.id)
        return bool(row and row["state"] == "open")

    def _same_practice_origin(self, origin):
        return origin is self.current or bool(origin and origin.id and origin.id == self.current.id)

    def open_practice(self, scene=None, *, from_chat=False, parent=None):
        if self.practice is not None:
            raise ValueError("Resume or leave the current practice first.")
        if (from_chat or parent) and not self._live_practice_origin(self.current):
            raise ValueError("This conversation has ended.")
        if from_chat and self.current.mode != "formal":
            raise ValueError("Open Practice separately from Yapping.")
        self.practice = st.Exercise(db.new_id(), self.current if from_chat or parent else None,
                                    self.destination() if from_chat or parent else self._practice_main(),
                                    parent=parent, scene=scene or st.Scene())
        return self.practice

    def _practice_main(self):
        profile = self.profile("main")
        spec = providers.spec(profile.provider) if profile.confirmed else None
        return {"provider": spec.id, "model": spec.model, "effort": profile.effort} if spec else {}

    def practice_available(self, owner):
        origin = owner.origin
        if origin is not None:
            if not self._same_practice_origin(origin) or not self._live_practice_origin(origin):
                return "Return to the original conversation first."
            if self.current.route != "remote":
                return "This conversation is set to writing only."
            if self.destination() != owner.destination:
                return "The main agent changed. Start a new practice to use it."
            reason = self.remote_block_reason()
            if reason:
                return reason
        elif self._practice_main() != owner.destination:
            return "The main agent changed. Start a new practice to use it."
        dest = owner.destination
        if not dest:
            return "Choose a main agent in Settings → AI agents, or use a local starter."
        return self.role_block_reason("main", dest["provider"], dest["effort"],
                                      origin.persistence if origin else "saved")

    def _practice(self):
        practice = self.practice
        if practice is None or (practice.origin and not self._same_practice_origin(practice.origin)):
            raise ValueError("There is no practice for this page.")
        if not self._live_practice_origin(practice.origin):
            self.leave_practice()
            raise ValueError("The original conversation has ended.")
        if practice.parent_key and self.investigation is not practice.parent_key:
            self.leave_practice()
            raise ValueError("The original investigation has changed.")
        return practice

    def _cancel_practice_work(self, owner):
        if isinstance(owner, st.Exercise):
            owner.generation += 1
        if owner.token:
            owner.token.cancel()
        owner.token = owner.prepared = None

    def pause_practice(self):
        p = self._practice()
        had_request = p.token is not None
        self._cancel_practice_work(p)
        self.cancel_dictation()
        if p.status == "acting":
            p.status = "paused"
        if had_request:
            p.error = "Stopped. The provider may already have received the request."

    def leave_practice(self):
        if self.practice:
            self._cancel_practice_work(self.practice)
            self.cancel_dictation()
            self.practice = None

    def clear_practice(self, origin=None):
        def matches(item):
            return origin is None or item is origin or bool(item and (item.id == origin if isinstance(origin, str) else
                    origin.id and item.id == origin.id))

        changed = False
        if self.practice and matches(self.practice.origin):
            self.leave_practice()
            changed = True
        for item in self.practice_results[:]:
            if matches(item.origin):
                self.remove_practice_result(item)
                changed = True
        self.practice_invites = {key: card for key, card in self.practice_invites.items()
                                 if not matches(card["origin"])}
        if changed:
            self._practice_event()

    def suspend_practice(self):
        if self.practice:
            self._cancel_practice_work(self.practice)
            if self.practice.status == "acting":
                self.practice.status = "paused"
        for note in self.practice_results:
            if self._same_practice_origin(note.origin):
                if note.token:
                    note.error = "Stopped. The provider may already have received the question."
                self._cancel_practice_work(note)

    def _practice_eligible(self):
        if self.practice:
            scene = self.practice.scene
            return self.who_is_meant(f"{scene.role} {scene.situation} {scene.objective}").eligible
        return self.eligible()

    def _practice_source(self, key, allowed=None):
        allowed = allowed or self._practice_eligible()
        if key.startswith("goal:"):
            goal = goals_repo.get_goal(self.store, key[5:])
            contexts = set(goals_repo.goal_context_ids(self.store, key[5:]))
            if (goal and goal["status"] == "active" and contexts & set(allowed.allowed)
                    and not contexts & allowed.blocked):
                stamp = sha256(goal["text"].encode("utf-8")).hexdigest()
                return st.Source(key, goal["updated_utc"][:10], goal["text"][:320], "Current goal", stamp)
            return None
        if key.startswith("item:"):
            item = personal_repo.item(self.store, key[5:])
            contexts = set(personal_repo._contexts_of(self.store, "personal_contexts", "item_id", key[5:]))
            if (item and item["category"] in ("value", "need") and item["status"] == "confirmed"
                    and item["origin"] != "model_inference" and contexts & set(allowed.allowed)
                    and not contexts & allowed.blocked):
                return st.Source(key, item["updated_utc"][:10], (item["text"] or item["title"])[:320],
                                 "Confirmed value or preference", item["version"])
            return None
        if key.startswith("pattern:"):
            p = pattern_repo.get(self.store, key.split(":", 1)[1])
            if not p or p["verdict"] not in ("agree", "partly") or p["lifecycle"] == "retired":
                return None
            pid = p["id"]
            spec = pattern_repo.load(self.store, pid)
            contexts = {c["id"] for c in spec["contexts"]}
            if (not contexts or not contexts.issubset(allowed.allowed) or p["muted"]
                    or pattern_rules.standing(spec, p["review_days"], clock.today()) != "current"):
                return None
            # Exempting the header from case-level exclusions would leak the claim indirectly.
            cases = spec.get("cases", ())
            if any(not self._practice_pattern_case(c, allowed) for c in cases):
                return None
            text = spec.get("claim") or spec.get("title", "")
            exception = next((n["text"] for c in cases if c.get("occurred") == "no"
                              for n in c.get("evidence", ()) if n.get("ok")), "")
            if text:
                return st.Source(key, "", (text + (" · Exception: " + exception if exception else ""))[:320],
                                 "Reviewed pattern", p["current_rev"])
            return None
        note = personal_repo.observation(self.store, key)
        if (not note or note["status"] != "confirmed" or note["superseded_by"] or key in allowed.notes
                or note["speaker"] != "user" or note["origin"] == "model_inference"
                or not set(note["context_ids"]) & set(allowed.allowed)):
            return None
        source_date = note.get("event_date") or note["recorded_utc"][:10]
        return st.Source(key, source_date, note["text"][:320], revision=note["version"])

    def _practice_pattern_case(self, case, allowed):
        return all(n["ok"] and not n["later"] and n["id"] not in allowed.notes
                   and set(n["context_ids"]) & set(allowed.allowed) for n in case.get("evidence", ()))

    def practice_sources(self, person=None):
        p = self._practice()
        allowed = self._practice_eligible()
        if person:
            ids = self.notes_of_person(person)
        else:
            ids = [f"item:{i['id']}" for i in personal_repo.list_items(self.store) if i["category"] in ("value", "need")]
            ids += [f"goal:{g['id']}" for g in goals_repo.list_goals(self.store) if g["status"] == "active"]
            ids += [f"pattern:{pattern['id']}" for pattern in pattern_repo.listed(self.store)]
            ids += [r[0] for r in self.store.execute("SELECT id FROM personal_observations WHERE status='confirmed'")]
        topic = recall._terms(p.scene.situation + " " + p.scene.objective)
        sources = []
        for key in ids:
            source = self._practice_source(key, allowed)
            if source:
                sources.append(st.Source(source.key, source.date, source.text, f"People · {person}", source.revision)
                               if person else source)
        sources.sort(key=lambda s: (len(topic & recall._terms(s.text)), s.date), reverse=True)
        return sources[:30]

    def set_practice_sources(self, sources):
        p = self._practice()
        if (len(sources) > 5 or any(not s.text.strip() or len(s.text) > 320 for s in sources)
                or not self._practice_sources_hold(sources)):
            raise ValueError("Choose up to five current, permitted excerpts.")
        if tuple(sources) != p.sources:
            self._cancel_practice_work(p)
            p.sources = tuple(sources)
            self._reset_practice(p)

    def _practice_sources_hold(self, sources):
        return all((current := self._practice_source(source.key)) is not None
                   and current.revision == source.revision and current.date == source.date
                   and (not source.origin.startswith("People · ") or source.key in self.notes_of_person(source.origin[9:]))
                   for source in sources)

    def _reset_practice(self, p):
        p.nodes.clear()
        p.heads.clear()
        p.drafts.clear()
        p.comfort.clear()
        p.active = p.branch = p.original = None
        p.swapped = False
        p.status = "setup"
        p.coaching = p.evaluation = p.takeaway = p.error = ""
        p.mirror_continue_at = 4

    def edit_practice(self, scene):
        p = self._practice()
        if scene.mode not in st.MODES or scene.difficulty not in st.DIFFICULTIES:
            raise ValueError("Choose a practice mode and difficulty.")
        if any(len(v) > limit for v, limit in ((scene.role, 80), (scene.objective, 300),
               (scene.situation, 800), (scene.limits, 400), (scene.knowledge, 400))):
            raise ValueError("Shorten the role, setup or boundaries.")
        if scene != p.scene:
            self.pause_practice()
            if any(getattr(p.scene, key) != getattr(scene, key)
                   for key in ("mode", "role", "situation", "objective", "limits", "knowledge")):
                self._reset_practice(p)
            p.scene = scene

    def start_local_practice(self, skill):
        p = self._practice()
        if p.active is not None or p.status != "setup":
            raise ValueError("Restart the exercise before choosing a starter.")
        if p.scene.mode == st.MODES[-1]:
            raise ValueError("Choose a role-play mode to use a local starter.")
        role, line = st.STARTERS[skill]
        if not p.scene.situation:
            p.scene = replace(p.scene, role=role, situation=f"A conversation with a {role.lower()}.",
                              objective=p.scene.objective or skill)
        p.append(p.scene.role or role, line)
        p.status = "acting"

    def local_practice_response(self, text):
        p = self._practice()
        self._check_practice_input(text)
        if not text.strip() or p.active is None or p.status in ("finishing", "result"):
            raise ValueError("Begin the scene and write a response first.")
        self._check_branch_room(p)
        p.append("You", text.strip())
        p.status = "paused"

    @staticmethod
    def _check_branch_room(p):
        if p.branch is None and len(p.heads) >= 3:
            raise ValueError("Release an inactive attempt or finish before adding another.")

    def rewind_practice(self, node, branch=None):
        p = self._practice()
        self.pause_practice()
        p.select(node, branch)

    def switch_practice_perspective(self):
        p = self._practice()
        self.pause_practice()
        if p.swapped:
            active, branch, p.scene = p.original
            p.active, p.branch = active, branch
            p.original, p.swapped = None, False
        else:
            if len(p.heads) >= 3:
                raise ValueError("Release an inactive attempt first.")
            p.original = (p.active, p.branch, p.scene)
            p.active = p.branch = None
            p.swapped = True
            p.status = "setup"

    @staticmethod
    def _check_practice_input(*values):
        if any(safety.danger_cue(v) or safety.medical_request(v) for v in values):
            raise ValueError("Pause practice and open Help for support with this.")
        if any(len(v) > 3000 for v in values):
            raise ValueError("Shorten the practice response before continuing.")

    def prepare_practice(self, task, message=""):
        p = self._practice()
        if task not in st.TASKS or task == "followup" or p.token or p.prepared or p.status == "result":
            raise ValueError("Finish or stop the current action first.")
        if task in ("opening", "actor"):
            self._check_branch_room(p)
        if task == "opening" and p.active is not None or task == "actor" and (p.active is None or not message.strip()):
            raise ValueError("Choose a starting point and write a response.")
        if task in ("opening", "actor") and (not p.scene.objective.strip() or not p.scene.situation.strip()):
            raise ValueError("Add a situation and a practice objective.")
        if p.scene.mode == st.MODES[-1] and task in ("opening", "actor") and not p.sources and not p.scene.knowledge.strip():
            raise ValueError("Choose a source or write two sentences in your own words.")
        if task == "actor" and p.scene.mode == st.MODES[-1]:
            exchanges = sum(n.speaker == "You" for n in p.path())
            if exchanges >= p.mirror_continue_at:
                raise ValueError("Choose Continue Mirror or Finish practice.")
        if task == "evaluation" and (p.status != "finishing" or not any(n.speaker == "You" for n in p.path())):
            raise ValueError("Write your own takeaway, or finish after trying a response.")
        self._check_practice_input(p.scene.objective, p.scene.situation, p.scene.knowledge, message)
        if not self._practice_sources_hold(p.sources):
            self.pause_practice()
            raise ValueError("A source changed. Review or remove it to continue.")
        reason = self.practice_available(p)
        if reason:
            raise ValueError(reason)
        if task in ("hint", "coach", "alternatives") and p.status == "acting":
            self.pause_practice()
        system, prompt = st.render(task, p.scene, p.path(), p.sources, message, p.swapped)
        p.prepared = PracticeRequest(task, system, prompt, message, tuple(f"S{i}" for i in range(1, len(p.sources)+1)),
                                     p.scene.feedback)
        return p.prepared

    def approve_practice(self, request):
        p = self._practice()
        if p.prepared is not request or not self._practice_sources_hold(p.sources):
            raise ValueError("That preview changed. Review it again.")
        self._send_practice(p, request, lambda: self.practice is p and self._live_practice_origin(p.origin)
                            and (not p.origin or self._same_practice_origin(p.origin))
                            and (not p.parent_key or self.investigation is p.parent_key))

    def _send_practice(self, owner, request, still_here):
        reason = self.practice_available(owner)
        if reason:
            raise ValueError(reason)
        dest = dict(owner.destination)
        adapter = self._adapter(dest["provider"])
        cwd = os.path.join(self.data_dir, "remote", "practice")
        owner.prepared = None
        owner.error = ""
        token_box = []

        def work(token):
            os.makedirs(cwd, exist_ok=True)
            with self.jobs.slots.hold(token):
                return adapter.send(conversation_id=None, create=True, prompt=request.prompt, system=request.system,
                                    schema=st.schema(request.task), cwd=cwd, token=token, timeout=60,
                                    temporary=True, web_search=False, effort=dest["effort"]).data

        def current():
            return owner.token is token_box[0] and still_here() and self._practice_sources_hold(owner.sources)

        def complete(data):
            if current():
                try:
                    reply = st.parse(request.task, data, request.labels, request.feedback)
                    self._apply_practice(owner, request, reply)
                except ValueError as exc:
                    owner.error = str(exc)
            settled()

        def failed(exc):
            if current():
                owner.error = ("The practice request did not complete. The provider may have received it. "
                               "Review it before trying again, or continue locally.")
            settled()

        def settled():
            if owner.token is token_box[0]:
                owner.token = None
                if still_here():
                    if not self._practice_sources_hold(owner.sources):
                        owner.error = "A source changed. Review or remove it before continuing."
                        if isinstance(owner, st.Exercise):
                            owner.status = "paused"
                    self._practice_event()

        owner.token = self.jobs.submit(work, complete, failed, settled)
        token_box.append(owner.token)

    def _apply_practice(self, p, request, reply):
        task = request.task
        if task == "followup":
            p.question, p.answer, p.consumed = request.message, reply["text"], True
        elif task in ("opening", "actor"):
            if task == "actor":
                p.append("You", request.message)
            speaker = ("Simulated self" if p.scene.mode == st.MODES[-1] else "Hypothetical response"
                       if p.swapped else p.scene.role or "Counterpart")
            p.append(speaker, reply["text"], reply["state"], reply["sources"])
            p.coaching = reply["feedback"]
            p.status = "acting"
        elif task == "evaluation":
            p.evaluation, p.takeaway = reply["text"], reply["takeaway"]
            self._seal_practice(p)
        else:
            p.coaching = reply["text"]
            p.status = "paused"

    def finish_practice(self):
        p = self._practice()
        self.pause_practice()
        p.status = "finishing"
        if not any(n.speaker == "You" for n in p.path()):
            p.evaluation = "There is too little practice to evaluate. You can still write a takeaway."

    def _seal_practice(self, p):
        p.nodes.clear()
        p.heads.clear()
        p.drafts.clear()
        p.comfort.clear()
        p.active = p.branch = p.original = None
        p.coaching = ""
        p.sources = tuple(replace(source, text="") for source in p.sources)
        p.scene = st.Scene(mode=p.scene.mode)
        p.status = "result"

    def return_practice(self, text=""):
        p = self._practice()
        text = " ".join(text.split())
        if len(text.split()) > 60 or len(text) > 600:
            raise ValueError("Keep the takeaway within 60 words and 600 characters.")
        if text:
            self._check_practice_input(text)
            if p.status not in ("finishing", "result"):
                raise ValueError("Finish practice before returning a takeaway.")
            if not self._practice_sources_hold(p.sources):
                raise ValueError("A source changed. Return without the takeaway.")
        if text and p.origin and p.parent is None:
            refs = tuple(replace(source, text="") for source in p.sources)
            self.practice_results.append(Takeaway(p.origin, text, dict(p.destination), refs))
        self.leave_practice()
        return text

    def practice_results_here(self):
        for item in self.practice_results[:]:
            if not self._live_practice_origin(item.origin):
                self.remove_practice_result(item)
            elif self._same_practice_origin(item.origin) and not self._practice_sources_hold(item.sources):
                self.remove_practice_result(item)
        return [item for item in self.practice_results if self._same_practice_origin(item.origin)]

    def remove_practice_result(self, item):
        self._cancel_practice_work(item)
        if item in self.practice_results:
            self.practice_results.remove(item)

    def prepare_practice_followup(self, item, text):
        if item not in self.practice_results_here() or item.consumed or item.token or not text.strip():
            raise ValueError("Choose a pending takeaway and write a question.")
        if self.current.mode != "formal" or recall.is_closing(text):
            raise ValueError("This question cannot use the practice takeaway.")
        self._check_practice_input(text)
        system, prompt = st.render("followup", None, (), (), text, note=item.text)
        item.prepared = PracticeRequest("followup", system, prompt, text, (), False)
        return item.prepared

    def approve_practice_followup(self, item, request):
        if item not in self.practice_results_here() or item.prepared is not request or item.consumed:
            raise ValueError("That takeaway is no longer available.")
        self._send_practice(item, request, lambda: item in self.practice_results and self._same_practice_origin(item.origin)
                            and self._live_practice_origin(item.origin) and self.current.mode == "formal")

    def consider_practice_offer(self, sid, turn, message, decision):
        if self.pref("practice_offers") != "1" or self.current.id != sid or self.current.persistence != "saved":
            return
        if not decision["activity"] or experiment_rules.wants_quiet(message) or any(
                card["turn"] == turn for card in self.practice_invites.values()):
            return
        # Anchor the suggestion to a current real-world concern in the user's own words.
        if not set(recall._terms(message)) & set(recall._terms(decision["activity"] + " " + decision["question"])):
            return
        if not any(word in message.lower() for word in ("meeting", "interview", "conversation", "tomorrow",
                   "feedback", "supervisor", "regret", "wish i", "boundary", "presentation")):
            return
        oid = db.new_id()
        idea = {"marks": experiment_rules.marks(message), "source": "", "keys": experiment_rules.marks(message)}
        self.practice_invites[oid] = {
            "id": oid, "origin": self.current, "turn": turn, "idea": idea, "shown": False,
            "expires": clock.utc() + timedelta(days=14),
            "scene": st.Scene(situation=decision["activity"], objective=decision["question"]),
        }

    def practice_offers_here(self):
        turns = self.turns()
        last = turns[-1]["id"] if turns and turns[-1]["role"] == "assistant" else None
        for oid, card in list(self.practice_invites.items()):
            if card["expires"] <= clock.utc() or (self._same_practice_origin(card["origin"]) and card["turn"] != last):
                del self.practice_invites[oid]
        return [c for c in self.practice_invites.values() if self._same_practice_origin(c["origin"])
                and c["turn"] == last]

    def display_practice_offer(self, card):
        if card not in self.practice_offers_here() or self.pref("practice_offers") != "1":
            return False
        if card["shown"]:
            return True
        sid, now = self.current.id, clock.now()
        if (not self._live_practice_origin(self.current) or self.current.mode != "formal"
                or self.practice or sid in self.processing or self.investigation is not None):
            return False
        said = [t["text"] for t in self.turns() if t["role"] != "assistant"][-3:]
        if any(experiment_rules.wants_quiet(t) or safety.danger_cue(t) or safety.medical_request(t) for t in said):
            return False
        if experiment_rules.in_quiet_hours(now, self.pref("quiet_hours")):
            return False
        if said and recall.is_closing(said[-1]):
            return False
        with self.store:
            self.store.execute("BEGIN IMMEDIATE")
            if not self.proactive_attention_available(sid):
                return False
            if self.store.execute("SELECT 1 FROM experiment_finishes WHERE closed_utc IS NULL AND reopened_utc IS NULL").fetchone():
                return False
            finishes = [r[0] for r in self.store.execute("SELECT closed_utc FROM experiment_finishes WHERE closed_utc IS NOT NULL")]
            if experiment_rules.held(card["idea"], now, sid, displays=experiment_repo.displays(self.store),
                                     completed=experiment_repo.completed_sessions(self.store),
                                     experiments=experiment_repo.ideas(self.store), finishes=finishes,
                                     offers=experiment_repo.offers(self.store)):
                return False
            experiment_repo.count_display(self.store, card["id"], "second_take", sid)
            card["suppression"] = experiment_repo.add_offer(
                self.store, {}, {**card["idea"], "source": "practice:" + card["id"]}, sid, card["turn"],
                automatic=True, state="dismissed")
        card["shown"] = True
        return True

    def decide_practice_offer(self, oid, decision):
        card = next((c for c in self.practice_offers_here() if c["id"] == oid and c["shown"]), None)
        if not card or self.pref("practice_offers") != "1" or not self._live_practice_origin(self.current):
            raise ValueError("This invitation is no longer available.")
        if decision == "accept" and self.practice:
            raise ValueError("Leave the current practice first.")
        del self.practice_invites[oid]
        with self.store:
            experiment_repo.decide_offer(self.store, card["suppression"], "accepted" if decision == "accept" else decision)
        if decision == "accept":
            return card["scene"]
