"""What one message may use when the app chooses the sections itself. Resolved once per message by the controller and used by
every step after it: the local index, the sections' histories, overviews, earlier sessions, goals and the final request.

Exclusions come first. A note that also belongs to an excluded section stays out everywhere, and so does an overview written from
such a note, so that a second membership never shows what the user closed. They are taken away before names, rare words and counts
are looked at, so an excluded record can't change what is found either. A section that is merely not chosen vetoes nothing.
"""
import json
from dataclasses import dataclass

from app import contexts_repo, tree_repo


@dataclass(frozen=True)
class Eligible:
    tree: dict                          # context ID -> tree_repo.Node
    allowed: tuple = ()                 # context IDs that may be used
    blocked: frozenset = frozenset()    # context IDs whose notes stay out, also when another section has them too
    notes: frozenset = frozenset()      # the IDs of those notes
    overviews: frozenset = frozenset()  # contexts whose overview was written from one of them
    selected: tuple = ()                # those the user picked for the session

    @property
    def skip(self):
        """Record IDs for `MemoryIndex.search`."""
        return self.notes | {f"overview-{c}" for c in self.overviews}

    def usable(self, entries):
        """The entries of a section's history that may be used. An entry whose successor is closed can't be told truthfully
        without hinting at it, so it is left out too."""
        return [e for e in entries if e.id not in self.notes and e.successor not in self.notes] if self.notes else entries

    def overview(self, context_id, view):
        return None if context_id in self.overviews else view


def resolve(conn, selected=(), excluded_here=()):
    """`selected`: contexts the user picked by hand for this session, which count even when they are not for automatic use.
    `excluded_here`: closed for this session only."""
    tree = tree_repo.nodes(conn)
    selected = tuple(i for i in contexts_repo.current_ids(conn, selected) if i in tree)
    closed = tree_repo.excluded(tree)
    for cid in excluded_here:
        closed |= {cid, *tree_repo.below(tree, cid)} & tree.keys()
    closed -= set(selected)
    allowed = tuple(i for i, n in tree.items() if i not in closed and (n.use == "auto" or i in selected))
    notes, overviews = frozenset(), frozenset()
    if closed:
        marks = ",".join("?" * len(closed))
        notes = frozenset(r[0] for r in conn.execute(
            f"SELECT DISTINCT observation_id FROM observation_contexts WHERE context_id IN ({marks})", tuple(closed)))
        overviews = frozenset(r["context_id"] for r in conn.execute("SELECT context_id, sources_json FROM section_views")
                              if notes & set(json.loads(r["sources_json"] or "[]")))
    return Eligible(tree, allowed, frozenset(closed), notes, overviews, selected)
