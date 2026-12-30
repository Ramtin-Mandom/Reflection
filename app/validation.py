"""What became of an answer's parts when they were checked: how many came, were kept, corrected or left out, and why.

Codes and numbers only, never a word of what was written: the result is stored with the commit and may be counted anywhere. A
part that is left out on purpose (`EXPECTED`) is no fault; everything else is information the user may miss.
"""
from collections import Counter
from dataclasses import dataclass, field

INVALID_STRUCTURE = "invalid_output_structure"
MISSING_FIELD = "missing_required_field"
INVALID_CATEGORY = "invalid_category"
MISSING_EVIDENCE = "missing_evidence"
INVALID_SOURCE = "invalid_source_reference"
UNSUPPORTED_SPEAKER = "unsupported_speaker"               # the assistant's words, or somebody else's
QUOTE_NOT_FOUND = "quote_not_found"
NO_SECTION = "no_section_reference"                       # it names none at all
UNKNOWN_SECTION = "unknown_section_reference"
AMBIGUOUS_SECTION = "ambiguous_section_reference"
UNAUTHORIZED_SECTION = "unauthorized_section_reference"
PARTIAL_SECTIONS = "partial_section_resolution"
UNKNOWN_REFERENCE = "unknown_reference"                   # a goal, a milestone or a note that was not offered
DUPLICATE = "duplicate_observation"
SENSITIVE = "sensitive_information_excluded"
REFUSED_BEFORE = "refused_before"                         # the user had disagreed with it, archived or corrected it
NOT_A_REPORT = "not_a_report"                             # a feeling of someone else, denied or quoted
LIMIT = "observation_limit_exceeded"
UNKNOWN_DAY = "unknown_day"                               # a feeling whose day the message doesn't give: kept without one
UNUSABLE_TEXT = "unusable_text"                           # an overview that is too long or gives medical advice
UNSUPPORTED_DATE = "unsupported_date"                     # an overview that names a day none of its notes has
STALE = "stale_reference"
COMMIT_CONFLICT = "commit_conflict"
PERSISTENCE = "persistence_failure"
CORRECTED_LATER = "corrected_later"                       # the user corrected it in the same conversation
UNCLEAR_CORRECTION = "unclear_correction"                 # several earlier notes could be meant, or the words don't say it

SECTIONS = (NO_SECTION, UNKNOWN_SECTION, AMBIGUOUS_SECTION, UNAUTHORIZED_SECTION)
SOURCES = (MISSING_EVIDENCE, INVALID_SOURCE, QUOTE_NOT_FOUND)
FORMAT = (INVALID_STRUCTURE, MISSING_FIELD, INVALID_CATEGORY)
EXPECTED = (UNSUPPORTED_SPEAKER, DUPLICATE, SENSITIVE, REFUSED_BEFORE, NOT_A_REPORT, CORRECTED_LATER)
CODES = (*FORMAT, *SOURCES, *SECTIONS, *EXPECTED, PARTIAL_SECTIONS, UNKNOWN_REFERENCE, UNKNOWN_DAY, LIMIT, UNUSABLE_TEXT, UNSUPPORTED_DATE, UNCLEAR_CORRECTION, STALE, COMMIT_CONFLICT,
         PERSISTENCE)


@dataclass
class Outcome:
    received: int = 0
    accepted: int = 0
    partially_resolved: int = 0          # accepted, but not every reference in it could be followed
    normalized_references: int = 0
    reasons: Counter = field(default_factory=Counter)             # code -> parts that were left out for it
    unresolved: Counter = field(default_factory=Counter)          # code -> references inside parts that were kept

    def reject(self, code):
        self.reasons[code] += 1

    @property
    def rejected(self):
        return sum(self.reasons.values())

    @property
    def defects(self):
        """The parts that were lost, not left out on purpose."""
        return sum(n for code, n in self.reasons.items() if code not in EXPECTED)

    @property
    def nothing_left(self):
        """Something came, and none of it could be used although not all of it was meant to be left out."""
        return self.received > 0 and not self.accepted and self.defects > 0

    def to_json(self):
        return {"received": self.received, "accepted": self.accepted, "rejected": self.rejected,
                "partially_resolved": self.partially_resolved, "normalized_references": self.normalized_references,
                "rejection_reasons": dict(sorted(self.reasons.items())), "unresolved_references": dict(sorted(self.unresolved.items()))}


def _sum(reasons, codes):
    return sum(reasons.get(c, 0) for c in codes)


def _count(n, one, many=None):
    return f"{n} {one if n == 1 else many or one + 's'}"


def notes(checks):
    """What the user should know about the checks of a commit (`record["checks"]`), as sentences. A harmless correction is not
    mentioned."""
    out, get = [], lambda k: (checks.get(k) or {}).get("rejection_reasons", {})  # noqa: E731
    r, what = get("observations"), lambda n: _count(n, "observation")  # noqa: E731
    if n := _sum(r, SECTIONS):
        out.append(f"{what(n)} could not be linked to a section and {'was' if n == 1 else 'were'} not saved.")
    if n := _sum(r, SOURCES):
        out.append(f"{what(n)} {'was' if n == 1 else 'were'} excluded because {'its' if n == 1 else 'their'} source could not be verified.")
    if n := _sum(r, FORMAT):
        out.append(f"{what(n)} {'was' if n == 1 else 'were'} incomplete and not saved.")
    if n := r.get(LIMIT, 0):
        out.append(f"{what(n)} more than one session can add {'was' if n == 1 else 'were'} not saved.")
    if n := (checks.get("observations") or {}).get("partially_resolved", 0):
        out.append(f"{what(n)} {'was' if n == 1 else 'were'} saved, but not in every section {'it was' if n == 1 else 'they were'} meant for.")
    if n := ((checks.get("compare") or {}).get("unresolved_references") or {}).get(UNCLEAR_CORRECTION, 0):
        out.append(f"{_count(n, 'correction')} could not be matched to one earlier entry, so both versions were kept. You can correct the "
                   "earlier entry under Contexts.")
    if n := _sum(get("feelings"), (*SOURCES, *FORMAT)):
        out.append(f"{_count(n, 'report')} of a feeling could not be traced to your own words.")
    if n := ((checks.get("feelings") or {}).get("unresolved_references") or {}).get(UNKNOWN_DAY, 0):
        out.append(f"{_count(n, 'feeling')} {'was' if n == 1 else 'were'} saved without a date, because you didn't say when it was. "
                   "You can add the date under Mental State.")
    if n := _sum(get("summary"), (UNKNOWN_REFERENCE,)):
        out.append(f"{_count(n, 'note')} for a goal {'was' if n == 1 else 'were'} left out because the goal could not be identified.")
    if n := sum(get("overviews").values()):
        out.append(f"{_count(n, 'short overview')} could not be used; the dated entries are shown instead.")
    if n := (checks.get("commit") or {}).get("partially_resolved", 0):
        out.append(f"{_count(n, 'entry', 'entries')} {'was' if n == 1 else 'were'} saved without a context that was deleted meanwhile.")
    if n := _sum(r, EXPECTED) + _sum(get("feelings"), EXPECTED):
        out.append(f"Left out on purpose: {_count(n, 'suggestion')} that {'was' if n == 1 else 'were'} not your own report, already there, "
                   "refused or corrected by you, or too sensitive for a context.")
    return out
