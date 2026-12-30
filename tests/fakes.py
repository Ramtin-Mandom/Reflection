"""Stand-ins for the two agents, shared by the integration tests. Nothing leaves the test process."""
import json
import time

from app import pattern_extract as px
from app import providers, recall, router, selector
from app import session_extract as ex
from app.cancel import Cancelled

MAIN, SUB = "claude-opus-5-5", "claude-sonnet-5-5"
SCHEMAS = {"summary": ex.SUMMARY_SCHEMA, "observations": ex.OBSERVE_SCHEMA, "feelings": ex.FEELINGS_SCHEMA,
           "compare": ex.COMPARE_SCHEMA, "overviews": ex.OVERVIEW_SCHEMA,
           **{k: px.SCHEMAS[k] for k in ("reconstruct", "discovery", "inventory", "challenge", "scope", "conclude")}}


def is_for(schema, base):
    """Whether an answer format is `base`, whatever labels and further questions the request added to it."""
    return schema is not None and set(base["required"]) <= set(schema["required"])


def settle(ctl, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        ctl.jobs.drain()
        if ctl.jobs.pending == 0:
            ctl.jobs.drain()
            return
        time.sleep(0.01)
    raise AssertionError("background work did not finish")


class FakeProvider:
    """Behaves like a client with stored conversations: create needs a new ID, resume needs an old one."""

    def __init__(self):
        self.conversations = {}
        self.calls = []
        self.replies = []
        self.block = None

    def check(self):
        return providers.Availability(True, "", "fake 1.0")

    def send(self, *, conversation_id, create, prompt, system, schema, cwd, token, timeout=300, on_conversation=None,
             web_search=False, effort=None):
        self.calls.append({"cid": conversation_id, "create": create, "prompt": prompt, "system": system,
                           "cwd": cwd, "schema": schema, "web_search": web_search, "effort": effort})
        if self.block is not None:
            while not self.block.wait(0.01):
                if token.cancelled:
                    raise Cancelled()
        if create and conversation_id in self.conversations:
            raise providers.ProviderError("exists")
        if not create and conversation_id not in self.conversations:
            raise providers.ProviderError("continuation", "No conversation found")
        reply = self.answer(prompt, schema)
        if isinstance(reply, Exception):
            raise reply
        self.conversations.setdefault(conversation_id, [])
        self.conversations[conversation_id].append(prompt)
        return providers.RemoteResult(reply, conversation_id)

    def answer(self, prompt, schema):
        return self.replies.pop(0) if self.replies else {"answer": "What part feels hardest?", "dot": "",
                                                         "proposals": []}


class Helper(FakeProvider):
    """The sub-agent. `tags` are section names; `quotes` answer routing; `found` maps an End session purpose to its
    answer, an exception, or a function of the decoded request."""

    def __init__(self):
        super().__init__()
        self.tags = []
        self.picks = []             # section names to choose from a menu of the tree, best first; "N:Name" only as a connection
        self.something_new = False  # what it says about a message in a running conversation, once
        self.quotes = {"dot": "", "goals": ""}
        self.error = None
        self.found = {}

    def answer(self, prompt, schema):
        if self.error:
            return self.error
        if is_for(schema, recall.TAG_SCHEMA):
            names = {v: k for k, v in json.loads(prompt)["allowed_tags"].items()}
            return {"tags": [names.get(t, t) for t in self.tags]}
        if is_for(schema, selector.SCHEMA):
            return self.choose(json.loads(prompt)["menu"])
        if schema is router.ROUTE_SCHEMA:
            return self.quotes
        for purpose, s in SCHEMAS.items():
            if is_for(schema, s):
                found = self.found.get(purpose, EMPTY[purpose])
                return found(json.loads(prompt)) if callable(found) else found
        return {"ok": True}

    def choose(self, menu):
        cards = {label: card for group in menu.values() for label, card in group.items()}
        chosen = [label for name in self.picks for label, card in cards.items() if name in (card["name"], f"{label[0]}:{card['name']}")]
        chosen = [c for c in chosen if c[0] != "P"] or chosen             # a subsection rather than the section it is in
        new, self.something_new = self.something_new and "the conversation is here" in menu, False
        return {"primary": chosen[:1], "secondary": chosen[1:], "inspect_children": [c for c in chosen if "has" in cards[c]],
                "evidence": "recent", "something_new": new}

    def menus(self):
        """The decoded section menus it received, oldest first."""
        return [json.loads(c["prompt"]) for c in self.calls if is_for(c["schema"], selector.SCHEMA)]

    def asked(self, purpose):
        """The decoded requests this purpose received, oldest first."""
        return [json.loads(c["prompt"]) for c in self.calls if is_for(c["schema"], SCHEMAS[purpose])]


def summary(text="You talked about the exam.", goals=(), **log):
    return {"summary": text, "topics": [], "insights": [], "strategies": [], "questions": [], "goals": list(goals), **log}


EMPTY = {"summary": summary(), "observations": {"observations": []}, "feelings": {"reports": []},
         "compare": {"decisions": []}, "overviews": {"overviews": []},
         "reconstruct": {"candidates": [], "alternatives": [], "question": "", "unknown": ""}, "discovery": {"candidates": []},
         "inventory": {"patterns": []}, "challenge": {"claims": []},
         "scope": {"premise": "", "unit": "", "rule": "", "exception": "", "sections": []},
         "conclude": {"claim": "", "title": "", "strongest": "", "exception": "", "remaining": "", "changed": "", "cases": []}}


def seen(quote, section, text=None, **kw):
    """One observation as the sub-agent would return it. `section` is the section's name; `observe` adds the labels."""
    return {"quote": quote, "text": text or quote, "title": "A note", "category": "life_event",
            "sections": [section] if isinstance(section, str) else list(section), "time": "now", "date": "",
            "origin": "reported", **kw}


def observe(*items):
    """An answer to the observations request: finds each quote's message and the labels of its sections."""
    def answer(request):
        labels = {v: k for k, v in request["sections"].items()}
        return {"observations": [{"source": next((m["id"] for m in request["messages"] if i["quote"] in m["text"]), "T0"),
                                  **i, "sections": [labels.get(s, s) for s in i["sections"]]} for i in items]}
    return answer


def use_agents(ctl, sub=True):
    """Both roles available and chosen."""
    ctl.provider_status = {s.id: providers.Availability(True) for s in providers.SPECS}
    ctl.set_profile("main", MAIN, "high")
    if sub:
        ctl.set_profile("sub", SUB, "low")


def say(ctl, text, origin="pc", **kw):
    """One message to the main agent, approving the exact request if it needs a review."""
    if ctl.current.route != "remote":
        ctl.set_route("remote")
    ctl.prepare_remote(text, origin=origin, **kw)
    settle(ctl)
    if ctl.prepared is None:
        return None
    result = ctl.approve_remote()
    settle(ctl)
    return result


def adapters(main, helper):
    return lambda pid: helper if pid == SUB else main


def end_session(ctl, purposes=None, more=()):
    """End session through the reviews. `more`: what to allow in the second round (() skips it)."""
    ctl.end_session()
    sid = ctl.current.id
    run_processing(ctl, sid, purposes, more)
    return sid


def run_processing(ctl, sid, purposes=None, more=()):
    p = ctl.processing_for(sid)
    if p is not None and p.state == "review":
        ctl.approve_processing(sid, {j.purpose for j in p.jobs} if purposes is None else purposes)
        settle(ctl)
    p = ctl.processing_for(sid)
    if p is not None and p.state == "review_more" and more is not None:
        ctl.approve_more(sid, more)
        settle(ctl)
