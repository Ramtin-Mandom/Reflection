"""Whom a message means, when the user's record knows somebody of that name. Fixed rules, no model.

Only people that usable notes tell of are looked at (`app/eligible.py`), so a namesake in a closed section changes neither the search
nor what is sent. Of several people with the name, one is meant when the message says their role, or when only that one belongs to
what the conversation is about. Then notes about the others stay out of this message. Otherwise nobody is dropped, and the main
agent is told by which roles they can be told apart, so that it can ask.
"""
import hashlib
from dataclasses import dataclass, replace

from app import entity_repo, ledger, recall


@dataclass(frozen=True)
class Who:
    eligible: object                # without the notes about somebody else of the same name
    words: str                      # the message with the other names of the people it means, for the search
    lines: tuple = ()               # [(ref, text)]: what the main agent should know about who is meant
    meant: tuple = ()               # entity IDs
    unclear: tuple = ()             # names that can be several people


def read(conn, elig, message, active=()):
    """`active`: the sections the conversation is about."""
    if not conn.execute("SELECT 1 FROM entities WHERE type != 'self' LIMIT 1").fetchone():
        return Who(elig, message)
    ids = elig.allowed
    usable = {r["id"]: r["context_id"] for r in conn.execute(
        "SELECT o.id, c.context_id FROM personal_observations o JOIN observation_contexts c ON c.observation_id = o.id WHERE o.status IN "
        f"('confirmed', 'tentative') AND c.context_id IN ({','.join('?' * len(ids))})", ids) if r["id"] not in elig.notes}
    known = {i: p for i, p in entity_repo.people(conn, usable.__contains__).items() if p.type != "self"}
    named = {}                                                      # name as written -> the people it can mean
    for p in known.values():
        for n in p.names:
            if ledger.said_in(n, message):
                named.setdefault(n.lower(), []).append(p)
    said = recall._terms(message)
    meant, others, unclear = {}, {}, {}
    for name, found in named.items():
        if len(found) > 1:
            by_role = [p for p in found if any(recall._terms(r) & (said - recall._terms(name)) for r in p.roles)]
            here = [p for p in found if any(usable[o] in active for o in p.notes)]
            one = by_role if len(by_role) == 1 else here if not by_role and len(here) == 1 else []
            if not one:
                unclear[name] = found
                continue
            others.update({p.id: p for p in found if p is not one[0]})
            found = one
        meant[found[0].id] = found[0]
    drop = {o for p in others.values() if p.id not in meant for o in p.notes} - {o for p in meant.values() for o in p.notes}
    if drop:
        stale = {r["context_id"] for r in conn.execute("SELECT context_id, sources_json FROM section_views")
                 if any(o in (r["sources_json"] or "") for o in drop)}
        elig = replace(elig, notes=elig.notes | drop, overviews=elig.overviews | stale)
    lines = [f"“{found[0].name if len({p.name for p in found}) == 1 else name}” can be {len(found)} different people: "
             + "; ".join(p.known_as or "no role noted" for p in found) + ". It is not known which one is meant here." for name, found in unclear.items()]
    for p in meant.values():
        held = [q for q in entity_repo.periods(conn, p.id) if q["status"] == "confirmed" and all(
            r["observation_id"] in p.notes for r in conn.execute("SELECT observation_id FROM period_sources WHERE period_id = ?", (q["id"],)))]
        if held:
            lines.append(f"{p.name}, as the user told it: " + "; ".join(map(entity_repo.period_label, held)) + ". Nothing is known about other times.")
    more = sorted({n for p in meant.values() for n in p.names if not ledger.said_in(n, message)})
    return Who(elig, " ".join([message, *more]), tuple((f"who:{hashlib.sha256(x.encode()).hexdigest()[:16]}", x) for x in lines),
               tuple(meant), tuple(unclear))
