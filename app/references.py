"""What a name or label in a model's answer refers to.

A request offers records under short labels (C1, G1, M1, T1, ...). An answer may only speak of those: a reference is looked up
in the catalog that was frozen with the request, never in the database. Nothing is guessed. A label counts first, with
other capitals or spaces too. Only for sections, and only where the caller says so, the name of an offered section counts as
well when exactly one has it. Everything that changes a record on its own word (a goal, a milestone, a decision about an
earlier note) and every source of a quote needs its label (docs/architecture.md, "References").
"""
import unicodedata

from app import validation as v

MAX_ENUM = 100        # an answer format lists the allowed labels only up to this many: providers limit its size


def plain(text):
    """A name without differences that carry no meaning: Unicode form, capitals and spaces."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def as_label(value):
    """A reference written the way labels are."""
    return " ".join(unicodedata.normalize("NFKC", value).upper().split()) if isinstance(value, str) else ""


def labels(prefix, count, names=()):
    """`count` labels C1, C2, ... that no section is called, so that a label can never be mistaken for a name."""
    taken, out, n = {as_label(x) for x in names}, [], 0
    while len(out) < count:
        n += 1
        if f"{prefix}{n}" not in taken:
            out.append(f"{prefix}{n}")
    return out


def resolve(value, catalog, kind, names=False, hidden=()):
    """(entry, "" or "normalized") for a reference that was offered, or (None, reason code). `catalog`: label ->
    {"type", "id", "name", ...}. `names`: the name of an offered record is accepted too. `hidden`: `plain` names of the records
    that exist and were not offered; they only tell an unknown reference from a forbidden one."""
    if not isinstance(value, str) or not value.strip():
        return None, v.UNKNOWN_SECTION
    hit = catalog.get(value) or catalog.get(as_label(value))
    same = [e for e in catalog.values() if e["type"] == kind] if names else []
    named = [e for e in same if e["name"] == value] or [e for e in same if plain(e["name"]) == plain(value)]
    if hit:
        if any(e is not hit for e in named):
            return None, v.AMBIGUOUS_SECTION                 # a label of one record and the name of another
        if hit["type"] == kind:
            return hit, "" if value in catalog else "normalized"
        return None, v.UNKNOWN_SECTION                       # a label of something else
    if len(named) == 1:
        return named[0], "normalized"
    if named:
        return None, v.AMBIGUOUS_SECTION
    return None, v.UNAUTHORIZED_SECTION if plain(value) in hidden else v.UNKNOWN_SECTION


def resolve_all(values, catalog, kind, names=False, hidden=()):
    """([entries, each once], [reason codes], number of normalized references) of a list of references. One name instead of a
    list counts as a list of one."""
    found, wrong, changed = [], [], 0
    for value in [values] if isinstance(values, str) else values if isinstance(values, list) else []:
        entry, how = resolve(value, catalog, kind, names, hidden)
        if entry is None:
            wrong.append(how)
            continue
        changed += how == "normalized"
        if all(e is not entry for e in found):
            found.append(entry)
    return found, wrong, changed


def allowed(names, *more):
    """The part of an answer format for one reference: only these labels. Without any, or with too many for a provider, it
    stays free text; the answer is checked here in any case."""
    names = [*more, *names]
    return {"type": "string", "enum": names} if len(names) > len(more) and len(names) <= MAX_ENUM else {"type": "string"}

