"""The tree of contexts: ten starting sections, children the user or a reviewed split adds, and what may be used automatically.

A context keeps its ID, name, text, notes and goals; its place in the tree is one extra row (`context_nodes`). A context without
such a row is "unplaced": it works by hand exactly as before and is never offered to the automatic selection. An existing profile
gets its starting sections only through the mapping review (`apply_mapping`), where the user says what each section is. Nothing
is guessed from a name.

`use` is what the user allows: "auto" (its name and description may be shown to the sub-agent and its notes may be found),
"manual" (only when picked by hand) or "excluded" (never found, never sent, also not through a note it shares with another section).
A parent's choice holds for everything below it.

Functions without a leading underscore commit their own transaction. Nothing here calls a model.
"""
import json
import re
from dataclasses import dataclass

from app import contexts_repo as ctxs
from app import db

SEEDS = (
    ("self", "Self & Identity", "Self-image, confidence, values, beliefs and comparisons with others"),
    ("family", "Family", "Family relationships, upbringing, expectations and childhood experiences"),
    ("relationships", "Relationships", "Friends, partners, classmates and social interactions"),
    ("education", "Education", "Courses, study, exams, academic projects and independent learning"),
    ("career", "Career", "Work, internships, applications and professional development"),
    ("projects", "Projects & Aspirations", "Personal projects, hobbies, ambitions and unfinished ideas"),
    ("health", "Health & Wellbeing", "Everyday routines around sleep, exercise, food and self-care"),
    ("emotions", "Emotions", "Feelings and triggers the user describes in ordinary reflections and chooses to save here"),
    ("habits", "Habits & Productivity", "Planning, procrastination, motivation, attention and daily routines"),
    ("circumstances", "Life Circumstances", "Housing, money, moving, major transitions and practical constraints"))
SEED_NAMES = {key: name for key, name, _ in SEEDS}
USES = ("auto", "manual", "excluded")
AGENT_DEPTH = 3                 # levels including the root that a reviewed split may reach
DESCRIPTION_CHARS = 200         # about 50 tokens
SEEDED = "tree_seeded"          # meta: the starting sections this profile already got, so none comes back


@dataclass(frozen=True)
class Node:
    """A context with its place in the tree. `use` already includes what its parents allow; `own_use` is its own setting."""
    id: str
    name: str
    context_version: int
    placed: bool = False
    parent: str | None = None
    seed: str = ""
    description: str = ""
    own_use: str = "manual"
    use: str = "manual"
    pinned: bool = False
    keep_together: bool = False
    origin: str = "user"
    version: int = 0
    reviewed_tokens: int | None = None
    path: tuple = ()            # the names from the root down to this one

    @property
    def label(self):
        return " → ".join(self.path)


def clean_description(text):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) > DESCRIPTION_CHARS:
        raise ValueError(f"Keep the description under {DESCRIPTION_CHARS} characters")
    return text


def nodes(conn):
    """{context ID: Node} for every context that was not merged into another one, roots and children by name."""
    rows = {r["id"]: r for r in conn.execute(
        "SELECT c.id, c.name, c.version AS context_version, n.context_id, n.parent_id, n.seed_key, n.description, n.origin, n.use, "
        "n.pinned, n.keep_together, n.version, n.reviewed_tokens FROM contexts c LEFT JOIN context_nodes n ON n.context_id = c.id "
        "WHERE n.merged_into IS NULL ORDER BY c.name COLLATE NOCASE")}
    out = {}

    def add(cid, above=()):
        if cid in out:
            return out[cid]
        r = rows[cid]
        up = r["parent_id"] if r["parent_id"] in rows and r["parent_id"] not in above else None
        parent = add(up, (*above, cid)) if up else None
        own = r["use"] or "manual"
        use = USES[max(USES.index(own), USES.index(parent.use))] if parent else own
        out[cid] = Node(cid, r["name"], r["context_version"], r["context_id"] is not None, up, r["seed_key"] or "",
                        r["description"] or "", own, use, bool(r["pinned"]), bool(r["keep_together"]), r["origin"] or "user",
                        r["version"] or 0, r["reviewed_tokens"], (*(parent.path if parent else ()), r["name"]))
        return out[cid]
    for cid in rows:
        add(cid)
    return {cid: out[cid] for cid in rows}


def children(tree, node_id):
    return [n for n in tree.values() if n.parent == node_id]


def below(tree, node_id):
    """The IDs of everything under a node, without the node itself."""
    out, todo = [], [node_id]
    while todo:
        found = [n.id for n in children(tree, todo.pop()) if n.id not in out]
        out += found
        todo += found
    return out


def root_of(tree, node_id):
    while node_id in tree and tree[node_id].parent:
        node_id = tree[node_id].parent
    return node_id


def depth(tree, node_id):
    return len(tree[node_id].path) if node_id in tree else 0


# ---------------------------------------------------------------- the starting sections

def seeded(conn):
    """The seed keys this profile already got. None: the starting sections were never set up."""
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (SEEDED,)).fetchone()
    return None if row is None else json.loads(row["value"])


def _remember(conn, keys):
    conn.execute("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (SEEDED, json.dumps(sorted(keys))))


def _insert_node(conn, context_id, parent_id=None, seed_key=None, description="", origin="user", use="auto", commit_id=None):
    conn.execute("INSERT INTO context_nodes(context_id, parent_id, seed_key, description, origin, use, commit_id) "
                 "VALUES(?,?,?,?,?,?,?)", (context_id, parent_id, seed_key, clean_description(description), origin, use, commit_id))


def _add_seeds(conn, skip=()):
    """Creates the starting sections that are not in `skip`. One whose name is taken by an unplaced context is left out."""
    made, blocked = [], []
    for key, name, description in SEEDS:
        if key in skip:
            continue
        if conn.execute("SELECT 1 FROM contexts WHERE name = ?", (name,)).fetchone():
            blocked.append(key)
            continue
        _insert_node(conn, ctxs._insert_context(conn, name), None, key, description, "seed", "auto")
        made.append(key)
    return made, blocked


def seed_new_profile(conn):
    """Gives an empty profile its ten sections, once. A profile that has any context waits for the mapping review."""
    if seeded(conn) is not None or conn.execute("SELECT 1 FROM contexts LIMIT 1").fetchone():
        return False
    with conn:
        _remember(conn, _add_seeds(conn)[0])
    return True


def apply_mapping(conn, choices):
    """What the user decided in the mapping review: {context ID: ("root", seed key) | ("under", seed key) | ("own", "")}. "root"
    makes the section that starting section and keeps its name and text, "under" makes it a child of one, "own" makes it a further
    root. Sections that are not in `choices` stay as they are, for use by hand. The remaining starting sections are created.
    Returns the names of those that could not be, because an unplaced section has the same name."""
    roots = {}
    known = {c["id"] for c in ctxs.list_contexts(conn)}
    for cid, (kind, key) in choices.items():
        if cid not in known or kind not in ("root", "under", "own") or (kind != "own" and key not in SEED_NAMES):
            raise ValueError("That choice no longer fits the sections you have")
        if kind == "root":
            if key in roots:
                raise ValueError(f"Two sections can't both be “{SEED_NAMES[key]}”")
            roots[key] = cid
    with conn:
        before = set(seeded(conn) or [])
        placed = {r["context_id"]: r["seed_key"] for r in conn.execute("SELECT context_id, seed_key FROM context_nodes")}
        if set(roots) & before:
            raise ValueError("That starting section already exists")
        if set(choices) & set(placed):
            raise ValueError("One of these sections already has a place")
        described = {key: text for key, _, text in SEEDS}
        for key, cid in roots.items():
            _insert_node(conn, cid, None, key, described[key], "user", "auto")
        made, blocked = _add_seeds(conn, before | set(roots))
        _remember(conn, before | set(roots) | set(made))
        by_seed = {r["seed_key"]: r["context_id"] for r in conn.execute("SELECT * FROM context_nodes WHERE seed_key IS NOT NULL")}
        for cid, (kind, key) in choices.items():
            if kind == "own":
                _insert_node(conn, cid)
            elif kind == "under":
                if key not in by_seed:
                    raise ValueError(f"“{SEED_NAMES[key]}” does not exist, so nothing can go under it")
                _insert_node(conn, cid, by_seed[key])
    return [SEED_NAMES[k] for k in blocked]


# ---------------------------------------------------------------- changing the tree

def add_child(conn, parent_id, name, description=""):
    """A section the user makes under another one."""
    if not nodes(conn).get(parent_id, Node("", "", 0)).placed:
        raise ValueError("Give the parent section a place first")
    with conn:
        cid = ctxs._insert_context(conn, name)
        _insert_node(conn, cid, parent_id, None, description)
    return cid


def place(conn, context_id, parent_id=None, description=None, use=None, pinned=None, keep_together=None, expected_version=None):
    """Sets a section's place and settings (None leaves a setting alone; `parent_id` is always applied: None makes it a root). A
    section that had no place gets one."""
    if use is not None and use not in USES:
        raise ValueError(f"unknown use: {use!r}")
    with conn:
        tree = nodes(conn)
        node = tree.get(context_id)
        if node is None:
            raise ctxs.ContextConflict("this context was deleted")
        if expected_version is not None and node.version != expected_version:
            raise ctxs.ContextConflict("this section changed since you opened it")
        if parent_id is not None and (parent_id not in tree or not tree[parent_id].placed):
            raise ValueError("Choose a section that has a place itself")
        if parent_id == context_id or parent_id in below(tree, context_id):
            raise ValueError("A section can't be under itself")
        if not node.placed:
            _insert_node(conn, context_id, parent_id, description=description or "", use=use or "auto")
            node = nodes(conn)[context_id]
        values = {"parent_id": parent_id, "description": node.description if description is None else clean_description(description),
                  "use": use or node.own_use, "pinned": int(node.pinned if pinned is None else pinned),
                  "keep_together": int(node.keep_together if keep_together is None else keep_together)}
        conn.execute(f"UPDATE context_nodes SET {', '.join(f'{k} = ?' for k in values)}, version = version + 1 WHERE context_id = ?",
                     (*values.values(), context_id))
    return nodes(conn)[context_id]


def _before_delete(conn, context_id):
    """Inside the deletion of a context: what was under it moves up and never becomes more open by that. Children of an excluded or
    manual section keep that limit as their own."""
    tree = nodes(conn)
    if (node := tree.get(context_id)) is None:
        return
    conn.execute("DELETE FROM contexts WHERE id IN (SELECT context_id FROM context_nodes WHERE merged_into = ?)", (context_id,))
    for child in children(tree, context_id):
        conn.execute("UPDATE context_nodes SET parent_id = ?, use = ?, version = version + 1 WHERE context_id = ?",
                     (node.parent, child.use, child.id))


def reviewed(conn, context_id, tokens):
    """Inside the caller's transaction: remembers how large a branch was when its organization was last looked at."""
    conn.execute("UPDATE context_nodes SET reviewed_tokens = ?, reviewed_utc = ? WHERE context_id = ?",
                 (tokens, db.utc_now(), context_id))


def excluded(tree):
    """The contexts that never take part automatically, also not through a note they share."""
    return {n.id for n in tree.values() if n.use == "excluded"}
