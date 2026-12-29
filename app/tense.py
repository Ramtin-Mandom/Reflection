"""Which verbs of a sentence say when: past, present, future. Pure functions with fixed rules for everyday English, no model.

`verbs` finds the finite verbs of a stretch of text in the order they stand there. It is made for one question: may a statement
be taken for something that holds on the day it was written? So a word counts as past only where it is a verb ("I finished it"),
not where it describes ("I feel relieved", "my unfinished letter", "it is settled"). What can't be told gives nothing, and the
caller then has to manage without.
"""
import re

PAST, PRESENT, PERFECT, DONE, FUTURE = "past", "present", "perfect", "done", "future"
# PERFECT: "I have been tired", "I haven't started": it still holds. DONE: "I have sold it": over, whenever it was.

_IRREGULAR = frozenset(
    "ate awoke beat became began bent bit bled blew bound bought bred broke brought built burnt came caught chose clung crept dealt did drank dreamt "
    "drew drove dug fed fell felt fled flew forbade forgave forgot fought found froze gave went got grew had heard held hid hung kept "
    "knelt knew laid led leant learnt left lent lit lost made meant met misunderstood overheard overslept paid ran rang rode rose said sang sank sat saw "
    "sent shook shone shot shrank slept slid sold sought spat spent spoke sprang spun stole stood stood stuck struck stung swam swept swore swung "
    "taught thought threw told took tore understood was were withdrew woke won wore wound wrote wept leapt flung slung wrung trod strode strove sped "
    "spilt spelt smelt stank lay withheld foresaw overcame undertook mistook overdid undid redid rewrote outgrew overate retold rebuilt resold "
    "foretold unwound upheld".split())
_SAME_FORM = frozenset("put cut set hit shut quit split burst cast".split())      # "I put it away": the past, unless it is a habit
_PARTICIPLES = _IRREGULAR | _SAME_FORM | frozenset(
    "awoken beaten become been begun bitten blown broken chosen come done drawn driven drunk eaten fallen flown forgiven forgotten frozen given "
    "gone grown hidden hurt known let lain ridden risen read run rung seen shaken shown sung sunk spoken sprung stolen sworn swum taken thrown torn "
    "woken worn written".split())
_NOT_ED = frozenset("need seed weed feed speed breed bleed red bed bred fed led shed wed sled indeed hundred sacred naked wicked rugged proceed exceed "
                    "succeed greed creed deed reed used unused beloved so-called".split())
# Words for a state that look like a verb's past: without a subject right before them they describe.
_STATE = re.compile(r"(?:tired|bored|scared|worried|stressed|exhausted|relaxed|confused|relieved|ashamed|frustrated|annoyed|excited|overwhelmed|"
                    r"depressed|disappointed|embarrassed|irritated|drained|pleased|satisfied|interested|surprised|shocked|disgusted|terrified|"
                    r"married|divorced|engaged|retired|unemployed|qualified|crowded|complicated|mixed|settled|sorted|finished|done|gone|left)$")
_BE = r"(?:am|is|are|be|been|being|was|were|i'm|we're|you're|they're|he's|she's|it's|that's|there's|isn't|aren't|wasn't|weren't|ain't)"
_LINKS = re.compile(rf"(?:{_BE}|feel|feels|feeling|felt|get|gets|getting|got|seem|seems|seemed|look|looks|looked|stay|stays|stayed|remain|become|becomes|"
                    r"became|sound|sounds|make|makes|keep|keeps|have|has|having|i've|we've|you've|they've|haven't|hasn't|had|hadn't|"
                    r"a|an|the|my|your|his|her|its|our|their|this|these|those|some|any|no|every|each|another|"
                    r"to|of|in|on|at|by|with|without|for|from|about|as|than|very|so|too|more|most|less|quite|pretty|rather|not|or|into|"
                    r"can|can't|could|couldn't|will|won't|would|wouldn't|should|shouldn't|may|might|must|let|don't|doesn't|didn't|do|does|did)$")
_ADVERB = re.compile(r"(?:\w+ly|just|also|never|ever|then|even|still|already|always|often|again|almost|sometimes|now|both|all|soon|once|first|later|"
                     r"today|yesterday|twice|too|once|kind|sort|of)$")
_PLURAL = r"(?:i|we|they|you)"
_SINGLE = r"(?:he|she|it|that|this|everything|everyone|everybody|nobody|nothing|someone|somebody|something)"
_PRONOUN = re.compile(rf"(?:{_PLURAL}|{_SINGLE}|who|which)$")
_WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?")
_NOW = re.compile(r"(?:am|is|are|isn't|aren't|ain't|i'm|we're|you're|they're|he's|she's|it's|that's|there's|here's|what's|who's|do|don't|does|doesn't|can|can't|"
                  r"cannot|should|shouldn't|must|may|might|feel|feels|want|wants|need|needs|seem|seems|hope|know|knows|think|thinks|believe|"
                  r"believes)$")
_HAVE = re.compile(r"(?:have|has|haven't|hasn't|i've|we've|you've|they've)$")
_SHORT_HAS = re.compile(r"(?:he's|she's|it's|that's|there's|who's)$")
_BEEN = frozenset("been felt had".split())
_BEFORE_MONTH = frozenset("in last since during early late mid this until till by from through around of before after".split())
_AHEAD = re.compile(r"(?:will|won't|shall|i'll|we'll|you'll|he'll|she'll|it'll|they'll|that'll|gonna)$")
_LEADS = re.compile(r"\s*(?:and |but |so |then )*(?:when|whenever|since|ever since|after|before|because|as|if|while|although|though|until|once|now that)\b")
_SUBJECT = re.compile(rf"\b(?:{_PLURAL}|{_SINGLE}|i'm|i've|we're|they're|he's|she's|it's|(?:my|our|his|her|their|the) \w+)\b")
_NOUN_OF = re.compile(r"\s*(?:(?:the|a|an|my|our|his|her|their|this|that|these|those) (?:\w+ ){1,3}?(?:that |which |who )?(?:i|we|he|she|they|you)|"
                      r"what(?:ever)?|how|everything|all)\b")
_IS = re.compile(r"\b(?:is|are|isn't|aren't|feels?|seems?|works?|helps?|hurts?|means?|keeps?|makes?)\b")


def _is_past(word, before, after, sentence_start):
    """Whether a word is a verb of the past there. `before`: the words before it, nearest first. `after`: those that follow."""
    if word in ("was", "were", "wasn't", "weren't", "didn't", "couldn't", "hadn't"):
        return True
    near = next((w for w in before if not _ADVERB.match(w)), "")
    if near and _LINKS.match(near):
        return False
    if word in _IRREGULAR or word in _SAME_FORM:
        return not (word in ("left", "lost") and not near and sentence_start)            # "Lost again."
    if word == "let":
        return bool(near)
    if word in ("read", "cost", "beat", "spread"):       # like the present, except after someone who would "reads" it
        return bool(near) and not re.match(rf"{_PLURAL}$", near)
    if not word.endswith("ed") or word in _NOT_ED or len(word) < 4 or word.endswith("eed") and word not in ("agreed", "freed", "guaranteed", "disagreed"):
        return False
    if _STATE.match(word):
        return bool(_PRONOUN.match(near)) or near and after[:1] and after[0] in ("me", "him", "her", "us", "them") or word in ("sorted", "finished", "settled") and not near.endswith("ly")
    return True


def verbs(t, a=0, b=None):
    """[(position, kind)] of the finite verbs in `t[a:b]`, in lower case. The words before `a` are looked at, not reported."""
    b = len(t) if b is None else b
    begin = max(t.rfind(ch, 0, a) for ch in ".!?\n") + 1
    words = [(m.start(), m[0]) for m in _WORD.finditer(t, begin, b)]
    out, skip = [], set()
    for n, (at, w) in enumerate(words):
        if n in skip:
            continue
        gap = max((i for i in range(n) if re.search(r"[,;:()\u2013\u2014]", t[words[i][0] + len(words[i][1]):words[i + 1][0] if i + 1 <= n else at])), default=-1)
        before = [x for _, x in words[gap + 1:n]][::-1]
        after = [x for _, x in words[n + 1:n + 6]]
        kind = ""
        if _HAVE.match(w) or _SHORT_HAS.match(w):
            i = next((i for i, x in enumerate(after) if not _ADVERB.match(x) and x != "not"), None)
            done = after[i] if i is not None and i <= 3 else ""
            if done in _PARTICIPLES or done.endswith("ed") and done not in _NOT_ED and not _STATE.match(done) or done in ("finished", "sorted") and _HAVE.match(w):
                if _HAVE.match(w) or done in _BEEN:
                    kind = PERFECT if done in _BEEN or "n't" in w or "not" in after[:i] or "never" in after[:i] else DONE
                    skip.add(n + 1 + i)
                else:
                    kind = PRESENT                          # "it's decided", "that's broken"
            else:
                kind = PRESENT
        elif _AHEAD.match(w) or w == "going" and after[:1] == ["to"] and before[:1] and re.match(r"(?:am|is|are|i'm|we're|you're|they're|he's|she's|it's|not)$", before[0]):
            kind = FUTURE
        elif w == "am" and before[:1] != ["i"] or w == "may" and before[:1] and before[0] in _BEFORE_MONTH:      # "8 a.m.", "in May"
            continue
        elif _NOW.match(w):
            kind = PRESENT if not (w in ("need", "hope") and before[:1] and _LINKS.match(before[0])) else ""
            if after[:2] == ["going", "to"] or after[:3] in (["not", "going", "to"],):
                kind = FUTURE
        elif _is_past(w, before, after, not before):
            kind = PAST
        else:
            near = next((x for x in before if not _ADVERB.match(x)), "")
            if re.match(rf"{_PLURAL}$", near) and not _ADVERB.match(w) and not _LINKS.match(w) and not w.endswith("ing") and "'" not in w and w not in ("would", "could", "and", "who"):
                kind = PRESENT                              # "I run the shop", "they ask"
            elif re.match(rf"{_SINGLE}$", near) and re.search(r"[^s]s$", w) and w not in ("this", "always", "perhaps", "yes", "his", "its"):
                kind = PRESENT                              # "she asks", "it works"
        if kind and at >= a:
            out.append((at, kind))
    return out


def main(t, a, b):
    """The kind of the main verb of a clause: its first one, leaving out what only introduces it ("since I moved, ...", "the
    book I bought is ..."). "" when it can't be told."""
    lead = _LEADS.match(t, a, b)
    if lead:
        comma = t.find(",", lead.end(), b)
        subjects = [m.start() for m in _SUBJECT.finditer(t, lead.end(), b)]
        own = comma + 1 if comma > 0 else subjects[1] if len(subjects) > 1 else a
        found = verbs(t, own, b)
        if found or own != a:
            return found[0][1] if found else ""
    found = verbs(t, a, b)
    if found and found[0][1] == PAST and _NOUN_OF.match(t, a, b) and _NOUN_OF.match(t, a, b).end() <= found[0][0]:
        later = _IS.search(t, found[0][0], b)
        if later and not re.search(r"\b(?:that|because|so|if|whether)\b|,", t[found[0][0]:later.start()]):
            return PRESENT
    return found[0][1] if found else ""
