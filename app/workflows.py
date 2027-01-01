"""The guided activities a conversation can lead to, and the way back (`docs/future_2.md`, shared workflows).

- `ACTIONS` says what exists and who may start it. A model can only ask for one of `DECIDABLE`; the controller decides whether anything happens.
- A desktop request may ask for one such decision beside the answer. It has its own version of the format; the phone, Yapping and every
  request without it keep the format of `app/router.py` unchanged. A decision that can't be read is dropped and the answer stays.
- A `Visit` remembers which conversation opened a page. A `Result` is one text the user chose to bring back. It belongs to that conversation only.

No database, no provider and no widgets here.
"""
import copy
import re
from dataclasses import dataclass, field

from app import router

VERSION = 1
# workflow -> action -> page, or None while it can't be opened from here
ACTIONS = {
    "life_experiment": {"draft": "experiments", "accept": "experiments", "open": "experiments", "record": "experiments", "finish": "experiments"},
    "pattern_detective": {"open": "patterns"},
    "goal": {"open": "goals"}, "dot": {}, "second_take": {"practice": "second_take"},
    "proactive_assistant": {"open": "for_you"}, "summary": {},
}
DECIDABLE = ("life_experiment.draft", "pattern_detective.open")
_FIELDS = {"question": 300, "activity": 400, "why": 300, "prediction": 300, "effort": 120}
_DECISION = {"type": "object", "additionalProperties": False, "required": ["action", *_FIELDS],
             "properties": {"action": {"type": "string", "enum": ["", *DECIDABLE]}, **{k: {"type": "string"} for k in _FIELDS}}}

INSTRUCTIONS = """

The answer has one more field, "workflow": {"action": "", "question": "", "activity": "", "why": "", "prediction": "", "effort": ""}. Leave every part "" in
almost every answer. It only lets the app show a card; it starts, saves and schedules nothing, and the answer must make sense without it. Never mention the card.
- "life_experiment.draft": the user asks to try something out on themself, or they wonder about something about themself that one small voluntary action would
  teach them. "question" is what they want to find out, "activity" the smallest safe step they could stop at any time, "why" one sentence with what they
  said that led to it, "effort" how much it takes, "prediction" only what the user themself expects. Everything has to come from what the user said.
- "pattern_detective.open": the user asks to look into something that keeps happening to them, over several of their notes. Put it in "question".
Never when the user wants to be heard, is upset or in danger, asked for no advice, or has said no to it. Never anything dangerous, about medication, food or sleep
deprivation, confronting someone unsafe, or testing a person who doesn't know it."""

_UNSAFE = re.compile(r"\b(medicat\w*|meds|dos(e|es|age)|pills?|antidepress\w*|insulin|fast(ing)? for|skip(ping)? (meals?|sleep)|no sleep|stay(ing)? awake|sleep depriv\w*|stop (eating|sleeping|taking)|"
                     r"drink(ing)? (alcohol|vodka|beer)|get drunk|drugs?|cut(ting)? myself|hurt (myself|him|her|them)|confront\w* (my )?(abus\w*|attacker|stalker)|"
                     r"without (them|him|her) knowing|secretly (test|watch|record|follow)\w*|hold(ing)? my breath)\b", re.I)
_ASKS = re.compile(r"\b(experiment|try (it|this|that|something)( out)?|try out|test (it|this|that|whether|if|what)|find out (whether|if|what)|what (would happen|happens) (if|when) i)\b", re.I)


def schema():
    out = copy.deepcopy(router.OUTPUT_SCHEMA)
    out["required"] = [*out["required"], "workflow"]
    out["properties"]["workflow"] = _DECISION
    return out


SCHEMA = schema()
PRACTICE_VERSION = 2
PRACTICE_ACTION = "second_take.practice"
PRACTICE_SCHEMA = copy.deepcopy(SCHEMA)
PRACTICE_SCHEMA["properties"]["workflow"]["properties"]["action"]["enum"].append(PRACTICE_ACTION)
PRACTICE_INSTRUCTIONS = INSTRUCTIONS + """
- "second_take.practice": rarely suggest rehearsal when the user brings up a difficult conversation or regrets a
  specific response. Put the practice objective in question and the editable scene in activity. Stay with the user's
  words. Leave prediction and effort empty. Use ordinary chat for quoted, negated, hypothetical or unrelated requests.
"""
SCHEMAS = {VERSION: SCHEMA, PRACTICE_VERSION: PRACTICE_SCHEMA}
HEADERS = {VERSION: INSTRUCTIONS, PRACTICE_VERSION: PRACTICE_INSTRUCTIONS}


def unsafe(*texts):
    """An activity the app doesn't offer. What the user writes down by themself is theirs."""
    return bool(_UNSAFE.search(" ".join(t or "" for t in texts)))


def asks(message):
    """Whether the user's own message asks to try something. Anything else a model comes up with is unsolicited and falls under the limits."""
    return bool(_ASKS.search(message or ""))


def read(data, version=VERSION):
    """The decision of an answer as {"workflow", "action", ...fields}, or None. Nothing in it can grant a permission."""
    d = data.get("workflow") if isinstance(data, dict) else None
    actions = (*DECIDABLE, PRACTICE_ACTION) if version == PRACTICE_VERSION else DECIDABLE
    if not isinstance(d, dict) or d.get("action") not in actions or set(d) != {"action", *_FIELDS} or any(not isinstance(d[k], str) for k in _FIELDS):
        return None
    out = {k: " ".join(d[k].split())[:n] for k, n in _FIELDS.items()}
    if not out["question"] or d["action"] == "life_experiment.draft" and (not out["activity"] or unsafe(out["activity"], out["question"])):
        return None
    if d["action"] == PRACTICE_ACTION and (not out["activity"] or out["effort"] or out["prediction"]
            or any(len(" ".join(d[k].split())) > n for k, n in _FIELDS.items())
            or unsafe(out["activity"], out["question"])):
        return None
    workflow, _, action = d["action"].partition(".")
    return {"workflow": workflow, "action": action, **out}


def empty(data):
    decision = data.get("workflow") if isinstance(data, dict) else None
    return decision == {key: "" for key in ("action", *_FIELDS)}


@dataclass
class Visit:
    """A page opened from a conversation. `origin`: its `Current` object, which keeps its identity while the user stays or comes back by ID."""
    page: str
    origin: object
    parent: object = None


@dataclass
class Result:
    """One text for one conversation, delivered once."""
    id: str
    title: str
    text: str
    origin: object
    checks: dict = field(default_factory=dict)      # what it rests on, looked at again before it is sent

    def belongs_to(self, current):
        return self.origin is current or bool(self.origin.id) and self.origin.id == current.id
