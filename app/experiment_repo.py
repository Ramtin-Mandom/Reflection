"""Experiments in the database: plans with frozen revisions, occasions, notes, the way they ended, chains and what the user kept from them.

An experiment is a record of its own. It can say which pattern, goal, note or message it came from, but only by ID, so nothing that happens to
those deletes it. Only the user's report makes an occasion (`experiment_attempts`); accepting a plan makes none.

What leaves the notebook does so through `experiment_uses`: the exact text the user approved for one purpose, with a fingerprint of everything it
rests on. An edit, a deletion or a reopening changes the fingerprint, and the text is withdrawn in the same transaction (`settle`). It is checked again
when it is looked up and right before it is sent, because its sources can change in other parts of the app too.

Functions here run inside the caller's transaction and never commit. Nothing calls a model.
"""
import json
from dataclasses import dataclass

from app import clock, db, ledger, personal_repo, recall
from app import experiment_rules as rules
from app.personal_repo import Conflict

PLAN_FIELDS = ("format", "question", "belief", "activity", "cue", "alternatives", "effort", "prediction", "prediction_by", "target", "unit", "partly_counts", "observed",
               "comparison", "stopping")
OPTIONAL = ("belief", "cue", "alternatives", "effort", "prediction", "observed", "comparison", "stopping")
TEXT_CHARS, LONG_CHARS = 600, 4000
GONE = "This experiment no longer exists"
CHANGED = "This experiment changed since you opened it. Your text is still here; look at the current version first."


def _clean(text, limit=TEXT_CHARS, what=""):
    text = (text or "").strip()
    if what and not text:
        raise ValueError(f"{what} is missing")
    if len(text) > limit:
        raise ValueError(f"Please keep {'this' if not what else what[0].lower() + what[1:]} under {limit} characters")
    return text


def clean_plan(plan):
    out = {"format": plan.get("format") or "one", "question": _clean(plan.get("question"), what="What you want to find out"),
           "activity": _clean(plan.get("activity"), what="What to try"), **{k: _clean(plan.get(k)) for k in OPTIONAL}}
    if out["format"] not in rules.FORMATS:
        raise ValueError(f"unknown format: {out['format']!r}")
    out["prediction_by"] = plan.get("prediction_by") or "user"
    target = plan.get("target")
    try:
        out["target"] = None if target in (None, "") else float(str(target).replace(",", "."))
    except ValueError:
        raise ValueError("The target has to be a number, or empty") from None
    if out["target"] is not None and not 0 < out["target"] < 100000:
        raise ValueError("The target has to be above zero, or empty")
    out["unit"] = _clean(plan.get("unit"), 30) or "attempts"
    out["partly_counts"] = int(bool(plan.get("partly_counts")))
    return out


def _title(title, plan):
    title = " ".join((title or plan["question"]).split())
    return title if len(title) <= 90 else title[:89] + "…"


# ---------------------------------------------------------------- reading

def get(conn, eid):
    r = conn.execute("SELECT * FROM experiments WHERE id = ?", (eid,)).fetchone()
    return dict(r) if r else None


def _must(conn, eid, expected=None):
    e = get(conn, eid)
    if e is None:
        raise Conflict(GONE)
    if expected is not None and e["version"] != expected:
        raise Conflict(CHANGED)
    return e


def plan_of(conn, eid, rev=None):
    r = conn.execute("SELECT * FROM experiment_plans WHERE experiment_id = ? AND rev = COALESCE(?, (SELECT plan_rev FROM experiments WHERE id = ?))", (eid, rev, eid)).fetchone()
    return dict(r) if r else None


def measures_of(conn, eid, rev=None):
    """Those of every revision, or of one. Each knows its `rev`."""
    rows = conn.execute("SELECT * FROM experiment_measures WHERE experiment_id = ? AND (? IS NULL OR rev = ?) ORDER BY rev, position", (eid, rev, rev))
    return [{**{k: r[k] for k in r.keys() if not k.endswith("_json")}, "points": json.loads(r["points_json"]), "choices": json.loads(r["choices_json"])} for r in rows]


def attempts_of(conn, eid):
    """Every occasion, oldest first, with its values, notes and sources."""
    values, notes, sources = {}, {}, {}
    for v in conn.execute("SELECT v.* FROM experiment_values v JOIN experiment_attempts a ON a.id = v.attempt_id WHERE a.experiment_id = ?", (eid,)):
        values.setdefault(v["attempt_id"], {})[v["measure_id"], v["point"]] = {"number": v["number"], "text": v["text"], "unknown": v["unknown"]}
    for n in conn.execute("SELECT * FROM experiment_notes WHERE experiment_id = ? AND attempt_id IS NOT NULL ORDER BY created_utc, rowid", (eid,)):
        notes.setdefault(n["attempt_id"], []).append(dict(n))
    for s in conn.execute("SELECT * FROM experiment_sources WHERE experiment_id = ? AND attempt_id IS NOT NULL ORDER BY rowid", (eid,)):
        sources.setdefault(s["attempt_id"], []).append(dict(s))
    return [{**dict(a), "rev": a["plan_rev"], "date": a["event_date"] or "", "maybe": a["maybe_same_as"], "values": values.get(a["id"], {}), "notes": notes.get(a["id"], []),
             "sources": sources.get(a["id"], [])}
            for a in conn.execute("SELECT * FROM experiment_attempts WHERE experiment_id = ? ORDER BY COALESCE(event_date, substr(created_utc, 1, 10)), created_utc, rowid", (eid,))]


def attempt(conn, aid):
    r = conn.execute("SELECT experiment_id FROM experiment_attempts WHERE id = ?", (aid,)).fetchone()
    return next((a for a in attempts_of(conn, r[0]) if a["id"] == aid), None) if r else None


def notes_of(conn, eid):
    """Notes that belong to no occasion, oldest first."""
    return [dict(r) for r in conn.execute("SELECT * FROM experiment_notes WHERE experiment_id = ? AND attempt_id IS NULL ORDER BY created_utc, rowid", (eid,))]


def note(conn, nid):
    r = conn.execute("SELECT * FROM experiment_notes WHERE id = ?", (nid,)).fetchone()
    return dict(r) if r else None


def reported(conn, eid):
    return [dict(r) for r in conn.execute("SELECT * FROM experiment_progress WHERE experiment_id = ? ORDER BY created_utc, rowid", (eid,))]


def sources_of(conn, eid):
    """What the experiment as a whole came from or belongs to."""
    return [dict(r) for r in conn.execute("SELECT * FROM experiment_sources WHERE experiment_id = ? AND attempt_id IS NULL AND note_id IS NULL ORDER BY rowid", (eid,))]


def finish_of(conn, eid):
    """The latest finish that wasn't taken back by reopening: being written, or closed. None before the first."""
    r = conn.execute("SELECT * FROM experiment_finishes WHERE experiment_id = ? AND reopened_utc IS NULL ORDER BY rev DESC LIMIT 1", (eid,)).fetchone()
    return dict(r) if r else None


def finishes_of(conn, eid):
    return [dict(r) for r in conn.execute("SELECT * FROM experiment_finishes WHERE experiment_id = ? ORDER BY rev", (eid,))]


def turns_of(conn, fid):
    return [dict(r) for r in conn.execute("SELECT * FROM experiment_turns WHERE finish_id = ? ORDER BY seq", (fid,))]


def summary(conn, sid):
    r = conn.execute("SELECT * FROM experiment_summaries WHERE id = ?", (sid,)).fetchone()
    return _summary(r) if r else None


def _summary(r):
    return {**dict(r), "result": json.loads(r["result_json"] or "null"), "inputs": json.loads(r["inputs_json"]), "coverage": json.loads(r["coverage_json"]),
            "destination": json.loads(r["destination_json"])}


def summaries_of(conn, fid):
    return [_summary(r) for r in conn.execute("SELECT * FROM experiment_summaries WHERE finish_id = ? ORDER BY created_utc, rowid", (fid,))]


def saved_summary(conn, eid):
    """The approved one of the current finish, or None. A reopened experiment has none."""
    f = finish_of(conn, eid)
    return next((s for s in summaries_of(conn, f["id"]) if s["status"] == "saved"), None) if f and f["closed_utc"] else None


def listed(conn):
    """One row per experiment with what a list shows, the last changed first."""
    return [dict(r) for r in conn.execute(
        "SELECT e.*, p.question, p.activity, p.target, p.unit, p.partly_counts, p.format, c.question AS chain_question, "
        "(SELECT text FROM experiment_notes n WHERE n.experiment_id = e.id ORDER BY n.created_utc DESC, n.rowid DESC LIMIT 1) AS last_note "
        "FROM experiments e JOIN experiment_plans p ON p.experiment_id = e.id AND p.rev = e.plan_rev LEFT JOIN experiment_chains c ON c.id = e.chain_id "
        "ORDER BY e.updated_utc DESC, e.rowid DESC")]


# ---------------------------------------------------------------- plans

def _touch(conn, eid, **changes):
    changes["updated_utc"] = db.utc_now()
    conn.execute(f"UPDATE experiments SET {', '.join(f'{k} = ?' for k in changes)}, version = version + 1 WHERE id = ?", (*changes.values(), eid))


def _write_plan(conn, eid, rev, plan, measures, frozen, reason=""):
    plan, clean = clean_plan(plan), [rules.clean_measure(m, n) for n, m in enumerate(measures)]
    for m in clean:                                                         # a new one must not take the place of one that is kept
        while sum(x["key"] == m["key"] for x in clean) > 1:
            m["key"] = f"m{db.new_id()[:6]}"
    labels = [m["label"].casefold() for m in clean]
    if len(set(labels)) < len(labels):
        raise ValueError("Two things to note have the same name")
    conn.execute(f"INSERT INTO experiment_plans(experiment_id, rev, {', '.join(PLAN_FIELDS)}, reason, frozen, created_utc) VALUES({','.join('?' * (len(PLAN_FIELDS) + 5))})",
                 (eid, rev, *(plan[k] for k in PLAN_FIELDS), reason[:TEXT_CHARS], int(frozen), db.utc_now()))
    conn.executemany("INSERT INTO experiment_measures(id, experiment_id, rev, key, label, type, unit, low, high, low_label, high_label, points_json, choices_json, position) "
                     "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     [(db.new_id(), eid, rev, m["key"], m["label"], m["type"], m["unit"], m["low"], m["high"], m["low_label"], m["high_label"], json.dumps(m["points"]),
                       json.dumps(m["choices"]), n) for n, m in enumerate(clean)])
    return plan


def create(conn, plan, measures=(), title="", origin="user", sources=()):
    """A draft. `sources`: [{"kind", "id", "version", "detail"}]."""
    eid, now = db.new_id(), db.utc_now()
    conn.execute("INSERT INTO experiments(id, title, origin, created_utc, updated_utc) VALUES(?,?,?,?,?)", (eid, "", origin, now, now))
    clean = _write_plan(conn, eid, 1, plan, measures, False)
    conn.execute("UPDATE experiments SET title = ? WHERE id = ?", (_title(title, clean), eid))
    for s in sources:
        add_source(conn, eid, **s)
    return eid


def save_draft(conn, eid, expected, plan, measures, title=""):
    e = _must(conn, eid, expected)
    if e["state"] != "draft":
        raise Conflict(CHANGED)
    conn.execute("DELETE FROM experiment_plans WHERE experiment_id = ? AND rev = ?", (eid, e["plan_rev"]))
    clean = _write_plan(conn, eid, e["plan_rev"], plan, measures, False)
    _touch(conn, eid, title=_title(title, clean))


def accept(conn, eid, expected, key):
    """The user takes the plan on. `key` stands for this one decision: sent twice, it still is one acceptance."""
    known = conn.execute("SELECT id FROM experiments WHERE accept_key = ?", (key,)).fetchone()
    if known:
        return known["id"]
    e = _must(conn, eid)
    if e["state"] != "draft":
        if e["accepted_utc"]:
            return eid
        raise Conflict(CHANGED)
    if e["version"] != expected:
        raise Conflict(CHANGED)
    conn.execute("UPDATE experiment_plans SET frozen = 1 WHERE experiment_id = ? AND rev = ?", (eid, e["plan_rev"]))
    _touch(conn, eid, state="active", accepted_utc=db.utc_now(), accept_key=key)
    return eid


def revise(conn, eid, expected, plan, measures, reason="", title=""):
    """An accepted plan is never rewritten: later entries follow the new revision, earlier ones keep theirs."""
    e = _must(conn, eid, expected)
    if e["state"] not in ("active", "paused"):
        raise ValueError("Reopen the experiment before changing its plan")
    rev = e["plan_rev"] + 1
    clean = _write_plan(conn, eid, rev, plan, measures, True, reason)
    _touch(conn, eid, plan_rev=rev, title=_title(title or e["title"], clean))
    return rev


def set_state(conn, eid, expected, state):
    """Pause and resume. Finishing has a record of its own (`close`)."""
    e = _must(conn, eid, expected)
    if (e["state"], state) not in (("active", "paused"), ("paused", "active")):
        raise ValueError("That isn't possible for this experiment now")
    _touch(conn, eid, state=state)


def add_source(conn, eid, kind, id, version="", role="about", speaker="user", detail="", attempt_id=None, note_id=None):  # noqa: A002 - reads as what it is
    conn.execute("INSERT INTO experiment_sources(id, experiment_id, attempt_id, note_id, kind, source_id, source_version, role, speaker, detail, created_utc) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (db.new_id(), eid, attempt_id, note_id, kind, id, str(version), role, speaker, detail, db.utc_now()))


def set_contexts(conn, eid, context_ids, attempt_id=None):
    """Which contexts the experiment, or one occasion of it, belongs to."""
    conn.execute("DELETE FROM experiment_sources WHERE experiment_id = ? AND attempt_id IS ? AND kind = 'context'", (eid, attempt_id))
    for c in dict.fromkeys(context_ids):
        add_source(conn, eid, "context", c, attempt_id=attempt_id)
    _touch(conn, eid)
    settle(conn)


# ---------------------------------------------------------------- occasions, notes and reported progress

def _open(conn, eid):
    e = _must(conn, eid)
    if e["state"] == "draft":
        raise ValueError("Accept the plan first")
    if e["state"] in ("finished", "abandoned"):
        raise ValueError("This experiment is closed. Reopen it to add something.")
    return e


def _values(conn, eid, rev, values):
    """Checks {(measure key, point): raw} against the plan that was tried. Returns rows without the attempt."""
    known, out = {m["key"]: m for m in measures_of(conn, eid, rev)}, []
    for (key, point), raw in values.items():
        m = known.get(key)
        if m is None or point not in m["points"]:
            raise Conflict("The plan changed: one of these answers belongs to another version of it. Your entry is still here.")
        v = rules.clean_value(m, raw)
        out.append((m["id"], point, v["number"], v["text"], v["unknown"]))
    return out


def _amount(raw):
    if raw in (None, ""):
        return None
    try:
        value = float(str(raw).replace(",", "."))
    except ValueError:
        raise ValueError("The amount has to be a number, or empty") from None
    if not 0 <= value < 1e9:
        raise ValueError("The amount can't be negative")
    return value


def _fields(data):
    when, precision = personal_repo.clean_date(data.get("date"))
    if data.get("status") not in rules.ATTEMPTS:
        raise ValueError("Choose whether it was tried")
    if when and data["status"] in ("tried", "partly") and when > clock.today().isoformat():
        raise ValueError("That day hasn't come yet. Choose “Planned” for something you intend to do.")
    return {"status": data["status"], "event_date": when, "precision": precision, "condition": _clean(data.get("condition"), 60), "amount": _amount(data.get("amount")),
            "effort": _clean(data.get("effort")), "prediction": _clean(data.get("prediction")), "prediction_when": (data.get("prediction_when") or "later") if data.get("prediction") else "",
            "outcome": _clean(data.get("outcome"), LONG_CHARS), "circumstances": _clean(data.get("circumstances"))}


def record(conn, eid, data, plan_rev=None, sources=(), key=None):
    """One occasion with its values, an optional note and where it was told, all or nothing. `data`: the fields of `_fields`, "values", "note", "entry",
    "maybe" (another occasion it could be). `plan_rev`: the plan that was tried, the current one by default. `key`: the same entry sent twice is stored once."""
    e = _open(conn, eid)
    rev, now, aid, key = plan_rev or e["plan_rev"], db.utc_now(), db.new_id(), key or db.new_id()
    known = conn.execute("SELECT id FROM experiment_attempts WHERE experiment_id = ? AND occasion_key = ?", (eid, key)).fetchone()
    if known:
        return known["id"]
    if plan_of(conn, eid, rev) is None:
        raise Conflict(CHANGED)
    f, values, maybe = _fields(data), _values(conn, eid, rev, data.get("values") or {}), data.get("maybe") or ""
    if maybe and not conn.execute("SELECT 1 FROM experiment_attempts WHERE id = ? AND experiment_id = ?", (maybe, eid)).fetchone():
        raise Conflict("The other occasion no longer exists")
    conn.execute(f"INSERT INTO experiment_attempts(id, experiment_id, plan_rev, occasion_key, {', '.join(f)}, entry, maybe_same_as, created_utc, updated_utc) "
                 f"VALUES({','.join('?' * (len(f) + 8))})", (aid, eid, rev, key, *f.values(), data.get("entry") or "typed", maybe, now, now))
    conn.executemany("INSERT INTO experiment_values VALUES(?,?,?,?,?,?)", [(aid, *v) for v in values])
    for s in sources:
        add_source(conn, eid, **s, attempt_id=aid)
    if (data.get("note") or "").strip():
        _add_note(conn, eid, data["note"], aid, data.get("entry") or "typed")
    _started(conn, eid)
    settle(conn)
    return aid


def _started(conn, eid):
    first = conn.execute("SELECT MIN(COALESCE(event_date, substr(created_utc, 1, 10))) FROM experiment_attempts WHERE experiment_id = ? AND status IN ('tried', 'partly')", (eid,)).fetchone()[0]
    _touch(conn, eid, started_utc=first)


def _keep(conn, eid, kind, item_id, version, before):
    conn.execute("INSERT INTO experiment_edits VALUES(?,?,?,?,?,?,?)", (db.new_id(), eid, kind, item_id, version, json.dumps(before), db.utc_now()))


def edits_of(conn, item_id):
    return [{**dict(r), "before": json.loads(r["before_json"])} for r in conn.execute("SELECT * FROM experiment_edits WHERE item_id = ? ORDER BY version DESC", (item_id,))]


def edit_attempt(conn, aid, expected, data):
    """The user corrects an occasion. What it said before stays in the history of the notebook, and whatever rested on it is withdrawn."""
    a = attempt(conn, aid)
    if a is None or a["version"] != expected:
        raise Conflict("This occasion changed since you opened it. Your text is still here.")
    f = _fields(data)
    values = _values(conn, a["experiment_id"], a["plan_rev"], data.get("values") or {})
    before = {**{k: a[k] for k in f}, "values": [[*k, v["number"], v["text"], v["unknown"]] for k, v in a["values"].items()]}
    if a["prediction"] and f["prediction"] == a["prediction"]:
        f["prediction_when"] = a["prediction_when"]
    _keep(conn, a["experiment_id"], "attempt", aid, a["version"], before)
    f["maybe_same_as"] = data.get("maybe", a["maybe_same_as"])
    conn.execute(f"UPDATE experiment_attempts SET {', '.join(f'{k} = ?' for k in f)}, version = version + 1, updated_utc = ? WHERE id = ?", (*f.values(), db.utc_now(), aid))
    conn.execute("DELETE FROM experiment_values WHERE attempt_id = ?", (aid,))
    conn.executemany("INSERT INTO experiment_values VALUES(?,?,?,?,?,?)", [(aid, *v) for v in values])
    _take_back(conn, a)
    _started(conn, a["experiment_id"])
    settle(conn)
    return a["version"] + 1


def _take_back(conn, a):
    """The note for Patterns made from this occasion says something else now, so it isn't used until the user looked at it again. One the user
    changed themself since stays as it is."""
    for s in a["sources"]:
        if s["kind"] == "observation" and s["role"] == "published":
            o = personal_repo.observation(conn, s["source_id"])
            if o and str(o["version"]) == s["source_version"] and o["status"] in ledger.USABLE:
                version = personal_repo.amend(conn, "observation", o["id"], {"status": "disputed"}, "status", None, None)
                conn.execute("UPDATE experiment_sources SET source_version = ? WHERE id = ?", (str(version), s["id"]))


def join_attempts(conn, aid, other):
    """Two entries tell of one occasion: the notes of the second go to the first, and it counts once."""
    a, b = attempt(conn, aid), attempt(conn, other)
    if a is None or b is None or a["experiment_id"] != b["experiment_id"] or aid == other:
        raise Conflict("One of the two no longer exists")
    told = "; ".join(x for x in (b["outcome"], b["circumstances"]) if x)
    if told:
        _add_note(conn, a["experiment_id"], told, aid, b["entry"])
    conn.execute("UPDATE experiment_notes SET attempt_id = ? WHERE attempt_id = ?", (aid, other))
    conn.execute("UPDATE experiment_sources SET attempt_id = ? WHERE attempt_id = ?", (aid, other))
    conn.execute("UPDATE experiment_attempts SET maybe_same_as = '', version = version + 1 WHERE id = ?", (aid,))
    conn.execute("UPDATE experiment_attempts SET maybe_same_as = '' WHERE maybe_same_as = ?", (other,))
    _keep(conn, a["experiment_id"], "attempt", aid, a["version"], {"joined": {k: b[k] for k in ("status", "event_date", "outcome", "circumstances", "amount")},
                                                                      "values": [[*k, v["number"], v["text"], v["unknown"]] for k, v in b["values"].items()]})
    conn.execute("DELETE FROM experiment_attempts WHERE id = ?", (other,))
    _started(conn, a["experiment_id"])
    settle(conn)


def delete_attempt(conn, aid):
    a = attempt(conn, aid)
    if a is None:
        return
    _take_back(conn, a)
    ids = [aid, *(n["id"] for n in a["notes"])]
    conn.execute(f"DELETE FROM experiment_edits WHERE item_id IN ({','.join('?' * len(ids))})", ids)
    for key in (f"attempt:{aid}", *(f"note:{n['id']}" for n in a["notes"])):
        _forget_input(conn, a["experiment_id"], key)
    conn.execute("DELETE FROM experiment_attempts WHERE id = ?", (aid,))
    conn.execute("UPDATE experiment_attempts SET maybe_same_as = '' WHERE maybe_same_as = ?", (aid,))
    _started(conn, a["experiment_id"])
    settle(conn)


def _add_note(conn, eid, text, attempt_id=None, entry="typed", date=""):
    nid, now = db.new_id(), db.utc_now()
    conn.execute("INSERT INTO experiment_notes(id, experiment_id, attempt_id, text, entry, event_date, created_utc, updated_utc) VALUES(?,?,?,?,?,?,?,?)",
                 (nid, eid, attempt_id, _clean(text, LONG_CHARS, "The note"), entry, personal_repo.clean_date(date)[0], now, now))
    return nid


def add_note(conn, eid, text, attempt_id=None, entry="typed", date="", sources=()):
    """A note alone, or one more about an occasion that is there. It never makes an occasion."""
    _open(conn, eid)
    if attempt_id and not conn.execute("SELECT 1 FROM experiment_attempts WHERE id = ? AND experiment_id = ?", (attempt_id, eid)).fetchone():
        raise Conflict("This occasion no longer exists")
    nid = _add_note(conn, eid, text, attempt_id, entry, date)
    for s in sources:
        add_source(conn, eid, **s, attempt_id=attempt_id, note_id=nid)
    _touch(conn, eid)
    settle(conn)
    return nid


def edit_note(conn, nid, expected, text):
    n = note(conn, nid)
    if n is None or n["version"] != expected:
        raise Conflict("This note changed since you opened it. Your text is still here.")
    text = _clean(text, LONG_CHARS, "The note")
    if text != n["text"]:
        _keep(conn, n["experiment_id"], "note", nid, n["version"], {"text": n["text"]})
        conn.execute("UPDATE experiment_notes SET text = ?, version = version + 1, updated_utc = ? WHERE id = ?", (text, db.utc_now(), nid))
        _touch(conn, n["experiment_id"])
        settle(conn)


def delete_note(conn, nid):
    n = note(conn, nid)
    if n:
        conn.execute("DELETE FROM experiment_edits WHERE item_id = ?", (nid,))
        _forget_input(conn, n["experiment_id"], f"note:{nid}")
        conn.execute("DELETE FROM experiment_notes WHERE id = ?", (nid,))
        _touch(conn, n["experiment_id"])
        settle(conn)


def report(conn, eid, kind, amount=None, total=None, text="", period=""):
    """What the user says about the whole, such as “four times so far”. It stays apart from the documented occasions."""
    _open(conn, eid)
    amount, total = _amount(amount), _amount(total)
    if kind == "text":
        text = _clean(text, what="Your report")
    elif amount is None:
        raise ValueError("Write a number")
    elif kind == "fraction" and (not total or amount > total):
        raise ValueError("Write how much of how much, such as 3 of 5")
    pid = db.new_id()
    conn.execute("INSERT INTO experiment_progress VALUES(?,?,?,?,?,?,?,?)", (pid, eid, kind, amount, total if kind == "fraction" else None, _clean(text), _clean(period, 100), db.utc_now()))
    _touch(conn, eid)
    return pid


def delete_report(conn, pid):
    r = conn.execute("SELECT experiment_id FROM experiment_progress WHERE id = ?", (pid,)).fetchone()
    if r:
        conn.execute("DELETE FROM experiment_progress WHERE id = ?", (pid,))
        _touch(conn, r[0])


# ---------------------------------------------------------------- the end, and the way back

def open_finish(conn, eid):
    """The reflection beside the notes. The experiment stays active or paused until `close`. Returns the finish, the same one when it was begun before."""
    e = _must(conn, eid)
    f = finish_of(conn, eid)
    if f:
        return f
    if e["state"] not in ("active", "paused"):
        raise ValueError("Only an accepted experiment can be finished")
    fid = db.new_id()
    rev = conn.execute("SELECT COALESCE(MAX(rev), 0) + 1 FROM experiment_finishes WHERE experiment_id = ?", (eid,)).fetchone()[0]
    conn.execute("INSERT INTO experiment_finishes(id, experiment_id, rev, created_utc) VALUES(?,?,?,?)", (fid, eid, rev, db.utc_now()))
    return finish_of(conn, eid)


def save_reflection_draft(conn, fid, text):
    conn.execute("UPDATE experiment_finishes SET draft = ?, reflection = CASE WHEN reflection = 'unstarted' AND ? != '' THEN 'in_progress' ELSE reflection END WHERE id = ?",
                 (text, text.strip(), fid))


def add_turn(conn, fid, speaker, text):
    seq = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM experiment_turns WHERE finish_id = ?", (fid,)).fetchone()[0]
    conn.execute("INSERT INTO experiment_turns(id, finish_id, seq, speaker, text, created_utc) VALUES(?,?,?,?,?,?)",
                 (db.new_id(), fid, seq, speaker, _clean(text, LONG_CHARS, "Your answer"), db.utc_now()))
    if speaker == "user":
        conn.execute("UPDATE experiment_finishes SET reflection = CASE reflection WHEN 'unstarted' THEN 'in_progress' ELSE reflection END, draft = '' WHERE id = ?", (fid,))


def edit_turn(conn, tid, text):
    r = conn.execute("SELECT t.finish_id, f.experiment_id FROM experiment_turns t JOIN experiment_finishes f ON f.id = t.finish_id WHERE t.id = ? AND t.speaker = 'user'", (tid,)).fetchone()
    if r is None:
        raise Conflict("This answer no longer exists")
    conn.execute("UPDATE experiment_turns SET text = ?, version = version + 1 WHERE id = ?", (_clean(text, LONG_CHARS, "Your answer"), tid))
    _touch(conn, r["experiment_id"])
    settle(conn)


def close(conn, eid, outcome="finished", reason=""):
    """The end, on this computer only. Works before the first occasion and never waits for a reflection or a summary."""
    e = _must(conn, eid)
    if e["state"] == outcome:
        return finish_of(conn, eid)
    f = open_finish(conn, eid)
    told = any(t["speaker"] == "user" for t in turns_of(conn, f["id"]))
    now = db.utc_now()
    conn.execute("UPDATE experiment_finishes SET outcome = ?, reason = ?, reflection = ?, closed_utc = ? WHERE id = ?",
                 (outcome, _clean(reason), "submitted" if told else "skipped", now, f["id"]))
    _touch(conn, eid, state=outcome, finished_utc=now)
    settle(conn)
    return finish_of(conn, eid)


def reopen(conn, eid):
    """Back to Active. The old finish stays in the history, and its result is used nowhere until the user approved one again."""
    e, f = _must(conn, eid), finish_of(conn, eid)
    if e["state"] not in ("finished", "abandoned"):
        raise ValueError("This experiment is still open")
    now = db.utc_now()
    if f:
        conn.execute("UPDATE experiment_finishes SET reopened_utc = ? WHERE id = ?", (now, f["id"]))
        conn.execute("UPDATE experiment_summaries SET status = 'stale' WHERE finish_id = ? AND status IN ('running', 'draft')", (f["id"],))
    _touch(conn, eid, state="active", finished_utc=None)
    settle(conn)


# ---------------------------------------------------------------- summaries

def add_summary(conn, fid, status, source, destination=None, request_text="", inputs=None, coverage=None):
    sid = db.new_id()
    conn.execute("INSERT INTO experiment_summaries(id, finish_id, status, source, destination_json, request_text, inputs_json, coverage_json, created_utc) VALUES(?,?,?,?,?,?,?,?,?)",
                 (sid, fid, status, source, json.dumps(destination or {}), request_text, json.dumps(inputs or {}), json.dumps(coverage or {}), db.utc_now()))
    return sid


def set_summary(conn, sid, **changes):
    if "result" in changes:
        changes["result_json"] = json.dumps(changes.pop("result"))
    conn.execute(f"UPDATE experiment_summaries SET {', '.join(f'{k} = ?' for k in changes)} WHERE id = ?", (*changes.values(), sid))


def publish_summary(conn, sid, text, expected=None):
    """The user's reviewed wording becomes the one result of this finish. The one before stays in the history."""
    s = summary(conn, sid)
    if s is None or s["status"] not in ("draft", "saved") or expected is not None and s["version"] != expected:
        raise Conflict("This summary can't be saved any more. Your text is still here.")
    eid = conn.execute("SELECT experiment_id FROM experiment_finishes WHERE id = ? AND reopened_utc IS NULL", (s["finish_id"],)).fetchone()
    if eid is None:
        raise Conflict("The experiment was reopened since. Your text is still here.")
    text = _clean(text, LONG_CHARS, "The summary")
    if s["status"] == "saved":
        _keep(conn, eid[0], "summary", sid, s["version"], {"text": s["text"]})
    conn.execute("UPDATE experiment_summaries SET status = 'withdrawn' WHERE finish_id = ? AND status = 'saved' AND id != ?", (s["finish_id"], sid))
    conn.execute("UPDATE experiment_summaries SET status = 'saved', text = ?, version = version + 1, approved_utc = ? WHERE id = ?", (text, db.utc_now(), sid))
    _touch(conn, eid[0])
    settle(conn)


def versions(conn, eid):
    """{entry: version} of everything a summary can rest on now."""
    f = finish_of(conn, eid)
    out = {f"attempt:{a['id']}": str(a["version"]) for a in attempts_of(conn, eid)}
    out.update({f"note:{r['id']}": str(r["version"]) for r in conn.execute("SELECT id, version FROM experiment_notes WHERE experiment_id = ?", (eid,))})
    return {**out, **{f"turn:{t['id']}": str(t["version"]) for t in (turns_of(conn, f["id"]) if f else ())}}


def inputs_hold(conn, eid, inputs):
    """Whether the entries a summary was made from are as they were."""
    now = versions(conn, eid)
    return all(now.get(k) == v for k, v in inputs.items() if k.split(":")[0] in ("attempt", "note", "turn"))


def _forget_input(conn, eid, key):
    """An entry was deleted for good, so the requests and drafts that held it go too. What the user approved in their own words stays."""
    for s in conn.execute("SELECT s.id, s.inputs_json, s.status FROM experiment_summaries s JOIN experiment_finishes f ON f.id = s.finish_id WHERE f.experiment_id = ?", (eid,)).fetchall():
        if key in json.loads(s["inputs_json"]):
            conn.execute("UPDATE experiment_summaries SET request_text = '', result_json = '', status = CASE status WHEN 'saved' THEN status WHEN 'withdrawn' THEN status ELSE 'stale' END, "
                         "text = CASE status WHEN 'saved' THEN text ELSE '' END WHERE id = ?", (s["id"],))


def withdraw_summary(conn, sid):
    """Undo of saving it. The reflection stays, without a saved conclusion."""
    r = conn.execute("SELECT f.experiment_id FROM experiment_summaries s JOIN experiment_finishes f ON f.id = s.finish_id WHERE s.id = ? AND s.status = 'saved'", (sid,)).fetchone()
    if r:
        conn.execute("UPDATE experiment_summaries SET status = 'withdrawn' WHERE id = ?", (sid,))
        _touch(conn, r[0])
        settle(conn)


# ---------------------------------------------------------------- what a text rests on

def fingerprint(conn, support):
    """{item: state} of everything `support` ([[experiment ID, attempt ID or ""]]) stands for, or None when a part of it is gone."""
    out = {}
    for eid, aid in support:
        e = get(conn, eid)
        if e is None:
            return None
        rows = [a for a in attempts_of(conn, eid) if not aid or a["id"] == aid]
        if aid and not rows:
            return None
        f = finish_of(conn, eid)
        if f and f["closed_utc"]:
            out[f"finish:{f['id']}"] = ""
            for t in turns_of(conn, f["id"]) if not aid else ():
                out[f"turn:{t['id']}"] = str(t["version"])
        done = saved_summary(conn, eid)
        if done:
            out[f"summary:{done['id']}"] = str(done["version"])
        sources = [s for a in rows for s in a["sources"]]
        if not aid:
            out.update({f"note:{n['id']}": str(n["version"]) for n in notes_of(conn, eid)})
            sources += [dict(s) for s in conn.execute("SELECT * FROM experiment_sources WHERE experiment_id = ? AND attempt_id IS NULL", (eid,))]
        for a in rows:
            out[f"attempt:{a['id']}"] = str(a["version"])
            out.update({f"note:{n['id']}": str(n["version"]) for n in a["notes"]})
        for s in sources:
            if s["kind"] == "observation" and s["role"] == "told":
                o = conn.execute("SELECT version, status, superseded_by FROM personal_observations WHERE id = ?", (s["source_id"],)).fetchone()
                out[f"observation:{s['source_id']}"] = f"{o['version']}.{o['superseded_by'] or ''}" if o and o["status"] in ledger.USABLE else "gone"
            elif s["kind"] == "turn":
                out[f"message:{s['source_id']}"] = "" if conn.execute("SELECT 1 FROM turns WHERE id = ?", (s["source_id"],)).fetchone() else "gone"
            elif s["kind"] == "context":
                out[f"context:{s['source_id']}"] = "" if conn.execute("SELECT 1 FROM contexts WHERE id = ?", (s["source_id"],)).fetchone() else "gone"
    return out


def holds(conn, deps):
    """Whether everything is as it was when the user approved the text. A finish or a summary that came later takes nothing back."""
    now = fingerprint(conn, deps.get("support", []))
    if now is None or not deps.get("support"):
        return False
    old = deps["items"]
    return {k: v for k, v in now.items() if k in old or k.split(":")[0] not in ("finish", "summary", "turn")} == old


def deps_of(conn, support):
    support = [list(x) for x in dict.fromkeys(map(tuple, support))]
    items = fingerprint(conn, support)
    if items is None or not support:
        raise Conflict("Something this rests on no longer exists")
    if "gone" in items.values():
        raise ValueError("Something this rests on was deleted or taken back. Look at the entries first.")
    return {"support": support, "items": items}


def settle(conn):
    """After every change: a text for elsewhere whose basis changed is withdrawn at once, wording included."""
    for u in conn.execute("SELECT id, deps_json, kind, item_id, item_rev FROM experiment_uses WHERE status = 'active'").fetchall():
        if not _use_holds(conn, u):
            conn.execute("UPDATE experiment_uses SET status = 'stale', text = '' WHERE id = ?", (u["id"],))
    for d in conn.execute("SELECT id FROM experiment_discoveries WHERE observation_id IS NOT NULL").fetchall():
        if not discovery_current(conn, d["id"]):
            _dispute_item(conn, d["id"])


def _dispute_item(conn, did):
    """The copy in the Personal Model isn't used while its basis is in doubt. One the user changed there since is theirs and stays."""
    r = conn.execute("SELECT observation_id FROM experiment_discoveries WHERE id = ?", (did,)).fetchone()
    if r and r[0]:
        item, _, version = r[0].partition("@")
        now = personal_repo.item(conn, item)
        if now and str(now["version"]) == version and now["status"] in ledger.USABLE:
            personal_repo.amend(conn, "item", item, {"status": "disputed"}, "status", None, None)
        conn.execute("UPDATE experiment_discoveries SET observation_id = NULL WHERE id = ?", (did,))


def _use_holds(conn, u):
    if u["kind"] == "discovery":
        d = conn.execute("SELECT rev, status FROM experiment_discoveries WHERE id = ?", (u["item_id"],)).fetchone()
        if d is None or d["status"] != "kept" or d["rev"] != u["item_rev"]:
            return False
    else:
        s = conn.execute("SELECT version, status FROM experiment_summaries WHERE id = ?", (u["item_id"],)).fetchone()
        if s is None or s["status"] != "saved" or s["version"] != u["item_rev"]:
            return False
    return holds(conn, json.loads(u["deps_json"]))


# ---------------------------------------------------------------- discoveries

DISCOVERY_FIELDS = ("text", "topic", "scope", "belief", "uncertainty", "date_from", "date_to")


def _discovery_fields(data):
    out = {k: _clean(data.get(k)) for k in DISCOVERY_FIELDS}
    out["text"] = _clean(data.get("text"), what="What you found out")
    for k in ("date_from", "date_to"):
        out[k] = personal_repo.clean_date(out[k])[0] or ""
    return out


def _link_discovery(conn, did, links):
    conn.execute("DELETE FROM experiment_discovery_links WHERE discovery_id = ?", (did,))
    conn.executemany("INSERT OR REPLACE INTO experiment_discovery_links VALUES(?,?,?,?)", [(did, e, a or "", role) for e, a, role in links])


def _discovery_revision(conn, did, rev, kind):
    data = {k: v for k, v in discovery(conn, did).items() if k in (*DISCOVERY_FIELDS, "status", "links")}
    data["deps"] = deps_of(conn, [(l["experiment_id"], l["attempt_id"]) for l in data["links"]])
    conn.execute("INSERT INTO experiment_discovery_revisions VALUES(?,?,?,?,?)", (did, rev, kind, json.dumps(data), db.utc_now()))


def keep_discovery(conn, data, links):
    """`links`: [(experiment ID, attempt ID or "", "support" or "contrary")]."""
    f, did, now = _discovery_fields(data), db.new_id(), db.utc_now()
    if not links:
        raise ValueError("A discovery rests on at least one experiment")
    conn.execute(f"INSERT INTO experiment_discoveries(id, {', '.join(f)}, created_utc, updated_utc) VALUES({','.join('?' * (len(f) + 3))})", (did, *f.values(), now, now))
    _link_discovery(conn, did, links)
    _discovery_revision(conn, did, 1, "kept")
    return did


def discovery(conn, did):
    r = conn.execute("SELECT * FROM experiment_discoveries WHERE id = ?", (did,)).fetchone()
    if r is None:
        return None
    links = [dict(x) for x in conn.execute("SELECT l.*, e.title FROM experiment_discovery_links l JOIN experiments e ON e.id = l.experiment_id WHERE l.discovery_id = ? ORDER BY l.role DESC, e.created_utc", (did,))]
    return {**dict(r), "links": links}


def discoveries(conn):
    return [{**discovery(conn, r[0]), "current": discovery_current(conn, r[0]), "use": use_of(conn, "discovery", r[0])}
            for r in conn.execute("SELECT id FROM experiment_discoveries ORDER BY topic, updated_utc DESC, rowid DESC").fetchall()]


def discovery_current(conn, did):
    """Whether what it rested on at the last review still is the same."""
    r = conn.execute("SELECT data_json FROM experiment_discovery_revisions WHERE discovery_id = ? ORDER BY rev DESC LIMIT 1", (did,)).fetchone()
    return bool(r) and holds(conn, json.loads(r[0])["deps"])


def discovery_history(conn, did):
    return [{**dict(r), "data": json.loads(r["data_json"])} for r in conn.execute("SELECT * FROM experiment_discovery_revisions WHERE discovery_id = ? ORDER BY rev DESC", (did,))]


def change_discovery(conn, did, expected, data=None, kind="correction", status=None, links=None):
    """`kind`: "correction" when the wording was wrong, "change" when it was right and isn't any more. Any change ends its use in chats."""
    d = discovery(conn, did)
    if d is None or d["rev"] != expected:
        raise Conflict("This discovery changed since you opened it. Your text is still here.")
    f = _discovery_fields({**d, **(data or {})})
    f["status"] = status or d["status"]
    if links is not None:
        if not links:
            raise ValueError("A discovery rests on at least one experiment")
        _link_discovery(conn, did, links)
    _dispute_item(conn, did)
    conn.execute(f"UPDATE experiment_discoveries SET {', '.join(f'{k} = ?' for k in f)}, rev = rev + 1, updated_utc = ? WHERE id = ?", (*f.values(), db.utc_now(), did))
    if discovery(conn, did)["links"]:
        _discovery_revision(conn, did, expected + 1, kind)
    settle(conn)
    return expected + 1


def delete_discovery(conn, did):
    _dispute_item(conn, did)
    conn.execute("DELETE FROM experiment_uses WHERE kind = 'discovery' AND item_id = ?", (did,))
    conn.execute("DELETE FROM experiment_discoveries WHERE id = ?", (did,))


# ---------------------------------------------------------------- one approved text for chats

@dataclass(frozen=True)
class Excerpt:
    id: str
    experiment_id: str
    ref: str                    # "experiment:<use>@<revision>": part of the consent and of what was delivered
    text: str
    tokens: int


def excerpt_text(conn, kind, item_id):
    """What an agent would read, for the user to approve. It says whose view it is and from when."""
    if kind == "discovery":
        d = discovery(conn, item_id)
        e = get(conn, d["links"][0]["experiment_id"])
        parts = [d["text"], f"Applies to: {d['scope']}." if d["scope"] else "", f"Still open: {d['uncertainty']}" if d["uncertainty"] else ""]
    else:
        s = summary(conn, item_id)
        e = get(conn, conn.execute("SELECT experiment_id FROM experiment_finishes WHERE id = ?", (s["finish_id"],)).fetchone()[0])
        parts = [s["text"]]
    days = [a["date"] for a in rules.happened(attempts_of(conn, e["id"])) if a["date"]]
    when = "" if not days else personal_repo.date_label(min(days)) if min(days) == max(days) else f"{personal_repo.date_label(min(days))} to {personal_repo.date_label(max(days))}"
    return " ".join(p if p.endswith((".", "!", "?")) else p + "." for p in (f"From the user's own experiment “{e['title']}”" + (f", {when}" if when else ""), *parts) if p)


def allow_use(conn, kind, item_id, text, context_ids):
    """The user lets chats about these contexts read exactly this text."""
    if not context_ids:
        raise ValueError("Choose at least one context in which it may come up")
    text = " ".join(_clean(text, what="The text").split())
    if kind == "discovery":
        d = discovery(conn, item_id)
        if d is None or d["status"] != "kept" or not discovery_current(conn, item_id):
            raise ValueError("Something it rests on changed. Review the discovery first.")
        rev, support = d["rev"], [(x["experiment_id"], x["attempt_id"]) for x in d["links"]]
    else:
        s = summary(conn, item_id)
        if s is None or s["status"] != "saved":
            raise ValueError("Only a saved summary can be used in a chat")
        rev = s["version"]
        support = [(conn.execute("SELECT experiment_id FROM experiment_finishes WHERE id = ?", (s["finish_id"],)).fetchone()[0], "")]
    if any((get(conn, e) or {}).get("state") not in ("finished", "abandoned") for e, _ in support):
        raise ValueError("Finish the experiment first. Until then its result can still change.")
    deps = deps_of(conn, support)
    stop_use(conn, kind, item_id)
    uid = db.new_id()
    conn.execute("INSERT INTO experiment_uses(id, kind, item_id, item_rev, experiment_id, text, contexts_json, deps_json, created_utc) VALUES(?,?,?,?,?,?,?,?,?)",
                 (uid, kind, item_id, rev, support[0][0], text, json.dumps(list(dict.fromkeys(context_ids))), json.dumps(deps), db.utc_now()))
    return uid


def stop_use(conn, kind, item_id):
    conn.execute("UPDATE experiment_uses SET status = 'withdrawn', text = '' WHERE kind = ? AND item_id = ? AND status = 'active'", (kind, item_id))


def use_of(conn, kind, item_id):
    """The last decision about it: {"status", "text", "contexts"} or None."""
    r = conn.execute("SELECT * FROM experiment_uses WHERE kind = ? AND item_id = ? ORDER BY created_utc DESC, rowid DESC LIMIT 1", (kind, item_id)).fetchone()
    return {**dict(r), "contexts": json.loads(r["contexts_json"])} if r else None


def _may_use(conn, u, elig):
    """Whether every source may be used in this chat. One closed context vetoes the text, whatever else is open."""
    contexts = json.loads(u["contexts_json"])
    if not set(contexts) & set(elig.allowed) or not _use_holds(conn, u):
        return False
    for item in json.loads(u["deps_json"])["items"]:
        kind, _, i = item.partition(":")
        if kind == "context" and i in elig.blocked or kind == "observation" and i in elig.notes:
            return False
    return True


def lookup(conn, message, context_ids, elig, delivered=(), off=(), room=200):
    """At most one approved text for a message. `context_ids`: the sections it matched. What isn't permitted is gone before anything is compared."""
    words, found = recall.topic_terms(message), []
    if not words or room <= 0:
        return None
    for u in conn.execute("SELECT * FROM experiment_uses WHERE status = 'active' ORDER BY created_utc DESC, rowid DESC").fetchall():
        ref = f"experiment:{u['id']}@{u['item_rev']}"
        size = recall.tokens(u["text"])
        if u["item_id"] in off or ref in delivered or size > room or not _may_use(conn, u, elig):
            continue
        p = plan_of(conn, u["experiment_id"])
        hits = len(words & recall.topic_terms(f"{u['text']} {p['question']} {p['activity']} {p['cue']}"))
        here = bool(set(json.loads(u["contexts_json"])) & set(context_ids))
        if hits >= (1 if here else 2) + 1:
            found.append((hits + here, Excerpt(u["id"], u["experiment_id"], ref, u["text"], size)))
    found.sort(key=lambda x: -x[0])                                         # equal ones stay newest first
    if len(found) > 1 and found[0][0] == found[1][0] and found[0][1].experiment_id != found[1][1].experiment_id:
        return None                                                         # none stands out
    return found[0][1] if found else None


def still_usable(conn, use_id, elig):
    u = conn.execute("SELECT * FROM experiment_uses WHERE id = ? AND status = 'active'", (use_id,)).fetchone()
    return u is not None and _may_use(conn, u, elig)


# ---------------------------------------------------------------- chains

def chain(conn, cid):
    c = conn.execute("SELECT * FROM experiment_chains WHERE id = ?", (cid,)).fetchone()
    if c is None:
        return None
    r = conn.execute("SELECT * FROM experiment_chain_revisions WHERE chain_id = ? AND rev = ?", (cid, c["rev"])).fetchone()
    now = {"understanding": r["understanding"], "unresolved": r["unresolved"], "support": json.loads(r["support_json"])} if r else {"understanding": "", "unresolved": "", "support": []}
    deps = json.loads(r["deps_json"]) if r else {}
    return {**dict(c), **now, "current": not deps or holds(conn, deps)}


def chains(conn):
    return [chain(conn, r[0]) for r in conn.execute("SELECT id FROM experiment_chains WHERE merged_into IS NULL ORDER BY updated_utc DESC, rowid DESC").fetchall()]


def chain_history(conn, cid):
    return [dict(r) for r in conn.execute("SELECT * FROM experiment_chain_revisions WHERE chain_id = ? ORDER BY rev DESC", (cid,))]


def add_chain(conn, question):
    cid, now = db.new_id(), db.utc_now()
    conn.execute("INSERT INTO experiment_chains(id, question, created_utc, updated_utc) VALUES(?,?,?,?)", (cid, _clean(question, what="The question"), now, now))
    return cid


def set_chain(conn, cid, expected, question=None, status=None, understanding=None, unresolved=None, support=None, focus=None):
    """A new revision of what the user makes of the question. `support`: [[experiment ID, "support" or "contrary"]]. It is a view, never an occasion."""
    c = chain(conn, cid)
    if c is None or c["rev"] != expected:
        raise Conflict("This question changed since you opened it. Your text is still here.")
    status = status or c["status"]
    if status not in rules.CHAIN_STATES:
        raise ValueError(f"unknown status: {status!r}")
    text = c["understanding"] if understanding is None else _clean(understanding, LONG_CHARS)
    support = c["support"] if support is None else [list(x) for x in support]
    members = {r[0] for r in conn.execute("SELECT id FROM experiments WHERE chain_id = ?", (cid,))}
    if not {x[0] for x in support} <= members:
        raise ValueError("Only experiments of this question can support what you make of it")
    deps = deps_of(conn, [(x[0], "") for x in support]) if support else {}
    conn.execute("INSERT INTO experiment_chain_revisions VALUES(?,?,?,?,?,?,?,?)",
                 (cid, expected + 1, status, text, c["unresolved"] if unresolved is None else _clean(unresolved), json.dumps(support), json.dumps(deps), db.utc_now()))
    conn.execute("UPDATE experiment_chains SET question = ?, status = ?, focus_id = ?, rev = rev + 1, updated_utc = ? WHERE id = ?",
                 (c["question"] if question is None else _clean(question, what="The question"), status, c["focus_id"] if focus is None else focus or None, db.utc_now(), cid))


def parents(conn, cid=None):
    return {r["id"]: r["parent_id"] for r in conn.execute("SELECT id, parent_id FROM experiments WHERE ? IS NULL OR chain_id = ?", (cid, cid))}


def links_of(conn, eid):
    """Where it comes from, and what is related, both ways."""
    return [dict(r) for r in conn.execute("SELECT l.*, a.title AS from_title, b.title AS to_title FROM experiment_links l JOIN experiments a ON a.id = l.from_id JOIN experiments b ON b.id = l.to_id "
                                          "WHERE l.from_id = ? OR l.to_id = ? ORDER BY l.created_utc, l.rowid", (eid, eid))]


def branch_from(conn, parent, plan, measures, how, title="", changed="", reason="", uncertainty=""):
    """A draft that follows from an experiment. A repeat owns its new occasions; nothing is copied and no permission is passed on."""
    p = _must(conn, parent)
    if how not in rules.BRANCHES:
        raise ValueError(f"unknown kind: {how!r}")
    if not p["chain_id"]:
        cid = add_chain(conn, plan_of(conn, parent)["question"])
        conn.execute("UPDATE experiments SET chain_id = ?, struct_rev = struct_rev + 1 WHERE id = ?", (cid, parent))
        p["chain_id"] = cid
    eid = create(conn, plan, measures, title, "branch")
    conn.execute("UPDATE experiments SET chain_id = ?, parent_id = ? WHERE id = ?", (p["chain_id"], parent, eid))
    f, s = finish_of(conn, parent), saved_summary(conn, parent)
    conn.execute("INSERT INTO experiment_links(id, from_id, to_id, kind, how, finish_id, summary_version, changed, reason, uncertainty, created_utc) VALUES(?,?,?,'predecessor',?,?,?,?,?,?,?)",
                 (db.new_id(), parent, eid, how, f["id"] if f else None, s["version"] if s else None, _clean(changed), _clean(reason), _clean(uncertainty), db.utc_now()))
    conn.execute("UPDATE experiment_chains SET updated_utc = ? WHERE id = ?", (db.utc_now(), p["chain_id"]))
    return eid


def relate(conn, a, b, reason=""):
    """A pointer between two experiments. It copies nothing and opens nothing."""
    _must(conn, a), _must(conn, b)
    if a == b:
        raise ValueError("Choose two different experiments")
    if not conn.execute("SELECT 1 FROM experiment_links WHERE kind = 'related' AND (from_id = ? AND to_id = ? OR from_id = ? AND to_id = ?)", (a, b, b, a)).fetchone():
        conn.execute("INSERT INTO experiment_links(id, from_id, to_id, kind, reason, created_utc) VALUES(?,?,?,'related',?,?)", (db.new_id(), a, b, _clean(reason), db.utc_now()))


def unrelate(conn, link_id):
    conn.execute("DELETE FROM experiment_links WHERE id = ? AND kind = 'related'", (link_id,))


def branch_versions(conn, eid):
    """What a move of this experiment takes along: {ID: its place's revision}, for the preview and for the check when it is confirmed."""
    ids = rules.branch(parents(conn), eid)
    return {i: get(conn, i)["struct_rev"] for i in ids}


def _place(conn, operation, to, expected, chains_before=None, created=None):
    """Writes new places ({ID: {"chain_id", "parent_id", "archived_utc"}}) as one step that can be undone. Returns its ID."""
    before, after = {}, {}
    for i, change in to.items():
        e = _must(conn, i)
        if expected is not None and expected.get(i) != e["struct_rev"]:
            raise Conflict("The branch changed since this was shown. Please look at it again.")
        before[i] = {k: e[k] for k in ("chain_id", "parent_id", "archived_utc")}
        new = {**before[i], **change}
        conn.execute("UPDATE experiments SET chain_id = ?, parent_id = ?, archived_utc = ?, struct_rev = struct_rev + 1 WHERE id = ?", (*new.values(), i))
        after[i] = e["struct_rev"] + 1
    _check_tree(conn)
    mid = db.new_id()
    conn.execute("INSERT INTO experiment_moves(id, operation, record_json, created_utc) VALUES(?,?,?,?)",
                 (mid, operation, json.dumps({"before": before, "after": after, "chains": chains_before or {}, "created": created}), db.utc_now()))
    return mid


def _check_tree(conn):
    up = parents(conn)
    for i in up:
        if len(rules.ancestors(up, i)) != len(set(rules.ancestors(up, i))) or i in rules.ancestors(up, i):
            raise ValueError("An experiment can't follow from itself")
    if conn.execute("SELECT 1 FROM experiments a JOIN experiments b ON b.id = a.parent_id WHERE a.chain_id IS NOT b.chain_id").fetchone():
        raise Conflict("An experiment has to stay under the question of the one it follows from")


def move(conn, eid, parent, expected=None):
    """Puts an experiment with everything below it under another one."""
    p = _must(conn, parent)
    ids = rules.branch(parents(conn), eid)
    if parent in ids:
        raise ValueError("An experiment can't follow from itself or from one below it")
    if not p["chain_id"]:
        raise ValueError("Give the other experiment a question first")
    return _place(conn, "move", {i: {"chain_id": p["chain_id"], **({"parent_id": parent} if i == eid else {})} for i in ids}, expected)


def detach(conn, eid, expected=None):
    """It stands at the top of its question again, with everything below it."""
    _must(conn, eid)
    return _place(conn, "detach", {eid: {"parent_id": None}}, None if expected is None else {eid: expected.get(eid)})


def into_chain(conn, eid, cid, expected=None):
    """An experiment that stands alone, or a branch, under an existing question."""
    if chain(conn, cid) is None:
        raise Conflict("This question no longer exists")
    ids = rules.branch(parents(conn), eid)
    return _place(conn, "group", {i: {"chain_id": cid, **({"parent_id": None} if i == eid else {})} for i in ids}, expected)


def split_chain(conn, eid, question, expected=None):
    """The branch gets a question of its own."""
    ids, cid = rules.branch(parents(conn), eid), add_chain(conn, question)
    return _place(conn, "split", {i: {"chain_id": cid, **({"parent_id": None} if i == eid else {})} for i in ids}, expected, created=cid)


def merge_chains(conn, keep, other, expected=None):
    """Two questions turn out to be one. Every experiment keeps its results and its place below its parent."""
    a, b = chain(conn, keep), chain(conn, other)
    if a is None or b is None or keep == other or a["merged_into"] or b["merged_into"]:
        raise ValueError("Choose two different questions")
    members = [r[0] for r in conn.execute("SELECT id FROM experiments WHERE chain_id = ?", (other,))]
    conn.execute("UPDATE experiment_chains SET merged_into = ? WHERE id = ?", (keep, other))
    return _place(conn, "merge", {i: {"chain_id": keep} for i in members}, expected, {other: {"merged_into": None, "archived_utc": b["archived_utc"]}})


def archive(conn, eid, on=True, expected=None):
    """Only what a list shows changes. The branch goes along."""
    ids, at = rules.branch(parents(conn), eid), db.utc_now() if on else None
    return _place(conn, "archive" if on else "unarchive", {i: {"archived_utc": at} for i in ids}, expected)


def last_move(conn):
    r = conn.execute("SELECT * FROM experiment_moves WHERE undone_utc IS NULL ORDER BY created_utc DESC, rowid DESC LIMIT 1").fetchone()
    return {**dict(r), "record": json.loads(r["record_json"])} if r else None


def undo_move(conn, mid):
    """Takes one step back. When a place changed again since, nothing is written."""
    r = conn.execute("SELECT * FROM experiment_moves WHERE id = ? AND undone_utc IS NULL", (mid,)).fetchone()
    if r is None:
        raise Conflict("This was already undone")
    rec = json.loads(r["record_json"])
    for i, rev in rec["after"].items():
        e = get(conn, i)
        if e is None or e["struct_rev"] != rev:
            raise Conflict("This can't be undone: one of these experiments was moved or deleted since.")
    if rec["created"] and set(rec["after"]) != {x[0] for x in conn.execute("SELECT id FROM experiments WHERE chain_id = ?", (rec["created"],))}:
        raise Conflict("This can't be undone: the new question has other experiments now.")
    for cid, old in rec["chains"].items():
        conn.execute("UPDATE experiment_chains SET merged_into = ?, archived_utc = ? WHERE id = ?", (old["merged_into"], old["archived_utc"], cid))
    for i, old in rec["before"].items():
        conn.execute("UPDATE experiments SET chain_id = ?, parent_id = ?, archived_utc = ?, struct_rev = struct_rev + 1 WHERE id = ?", (old["chain_id"], old["parent_id"], old["archived_utc"], i))
    _check_tree(conn)                                                       # something added below one of them since would lose its question
    if rec["created"]:
        conn.execute("DELETE FROM experiment_chains WHERE id = ?", (rec["created"],))
    conn.execute("UPDATE experiment_moves SET undone_utc = ? WHERE id = ?", (db.utc_now(), mid))


def children(conn, eid):
    return [dict(r) for r in conn.execute("SELECT * FROM experiments WHERE parent_id = ? ORDER BY created_utc, rowid", (eid,))]


def delete(conn, eid, reattach=False):
    """For good, with its entries. What follows from it survives: on its own, or with `reattach` under the one above."""
    e = _must(conn, eid)
    for a in attempts_of(conn, eid):
        _take_back(conn, a)
    conn.execute("UPDATE experiments SET parent_id = ?, struct_rev = struct_rev + 1 WHERE parent_id = ?", (e["parent_id"] if reattach else None, eid))
    conn.execute("UPDATE experiment_offers SET payload_json = '{}' WHERE experiment_id = ?", (eid,))
    conn.execute("UPDATE experiment_chains SET focus_id = NULL WHERE focus_id = ?", (eid,))
    conn.execute("DELETE FROM experiments WHERE id = ?", (eid,))
    settle(conn)
    _check_tree(conn)


# ---------------------------------------------------------------- offers in a chat

def add_offer(conn, payload, idea, session_id=None, turn_id=None, automatic=False, source_rev=None, state="shown", days=rules.OFFER_DAYS):
    """`payload`: {"plan", "measures", "title", "why", "sources"}. `idea`: {"marks", "source", "keys"}."""
    from datetime import timedelta
    oid, (kind, _, source_id) = db.new_id(), idea.get("source", "").partition(":")
    until = (clock.utc() + timedelta(days=days)).replace(microsecond=0).isoformat()
    conn.execute("INSERT INTO experiment_offers(id, session_id, turn_id, automatic, payload_json, marks_json, keys_json, source_kind, source_id, source_rev, state, created_utc, expires_utc) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (oid, session_id, turn_id, int(automatic), json.dumps(payload), json.dumps(idea["marks"]), json.dumps(sorted(idea.get("keys", ()))), kind,
                                                       source_id, source_rev, state, db.utc_now(), until))
    return oid


def offer(conn, oid):
    r = conn.execute("SELECT * FROM experiment_offers WHERE id = ?", (oid,)).fetchone()
    return _offer(r) if r else None


def _offer(r):
    return {**dict(r), "payload": json.loads(r["payload_json"]), "marks": json.loads(r["marks_json"]), "keys": json.loads(r["keys_json"]),
            "source": f"{r['source_kind']}:{r['source_id']}" if r["source_kind"] else ""}


def offers(conn, session_id=None, states=None):
    return [o for o in map(_offer, conn.execute("SELECT * FROM experiment_offers WHERE ? IS NULL OR session_id = ? ORDER BY created_utc, rowid", (session_id, session_id)))
            if states is None or o["state"] in states]


def expire_offers(conn):
    conn.execute("UPDATE experiment_offers SET state = 'expired', payload_json = '{}' WHERE state = 'shown' AND expires_utc <= ?", (db.utc_now(),))


def decide_offer(conn, oid, state, experiment_id=None):
    """Once: whichever of two answers comes second finds it decided. A refused idea keeps only marks of its words."""
    changed = conn.execute("UPDATE experiment_offers SET state = ?, experiment_id = COALESCE(?, experiment_id), decided_utc = ? WHERE id = ? AND state IN ('shown', 'saved', 'dismissed')",
                           (state, experiment_id, db.utc_now(), oid)).rowcount
    if changed and state in ("rejected", "never"):
        conn.execute("UPDATE experiment_offers SET payload_json = '{}' WHERE id = ?", (oid,))
    return bool(changed)


def set_offer(conn, oid, payload):
    conn.execute("UPDATE experiment_offers SET payload_json = ? WHERE id = ? AND state IN ('shown', 'saved')", (json.dumps(payload), oid))


def displays(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM experiment_attention")]


def count_display(conn, oid, workflow, session_id):
    conn.execute("INSERT INTO experiment_attention VALUES(?,?,?,?,?)", (oid, workflow, session_id, clock.today().isoformat(), db.utc_now()))


def completed_sessions(conn):
    """When formal sessions were ended and saved. One that was undone doesn't count."""
    return [r[0] for r in conn.execute("SELECT MAX(c.created_utc) FROM session_commits c JOIN sessions s ON s.id = c.session_id WHERE c.undone_utc IS NULL AND s.mode = 'formal' GROUP BY c.session_id")]


def ideas(conn):
    """The open experiments as ideas, to compare a new one with."""
    out = []
    for e in conn.execute("SELECT e.id, e.state, p.question, p.activity FROM experiments e JOIN experiment_plans p ON p.experiment_id = e.id AND p.rev = e.plan_rev WHERE e.state IN ('active', 'paused', 'draft')").fetchall():
        source = conn.execute("SELECT source_id FROM experiment_sources WHERE experiment_id = ? AND kind = 'pattern' LIMIT 1", (e["id"],)).fetchone()
        out.append({"id": e["id"], "state": e["state"], "marks": rules.marks(f"{e['question']} {e['activity']}"), "source": f"pattern:{source[0]}" if source else ""})
    return out


def forget_session(conn, session_id, turn_ids=()):
    """A chat was deleted. An experiment the user saved stays, without the pointer to it; a card that was never accepted goes."""
    conn.execute("UPDATE experiment_offers SET payload_json = '{}', session_id = NULL, turn_id = NULL, state = CASE state WHEN 'shown' THEN 'expired' ELSE state END WHERE session_id = ? AND "
                 "state != 'saved'", (session_id,))
    conn.execute("UPDATE experiment_offers SET session_id = NULL, turn_id = NULL WHERE session_id = ?", (session_id,))
    conn.executemany("DELETE FROM experiment_sources WHERE kind = 'turn' AND source_id = ?", [(t,) for t in turn_ids])
    settle(conn)


# ---------------------------------------------------------------- from a session-only chat to this device, and out

def copy(source, target, eid):
    """Saves an experiment that so far was only in memory. Pointers to the unsaved chat, requests and unfinished jobs stay behind."""
    tables = (("experiments", "id = ?"), ("experiment_plans", "experiment_id = ?"), ("experiment_measures", "experiment_id = ?"), ("experiment_attempts", "experiment_id = ?"),
              ("experiment_values", "attempt_id IN (SELECT id FROM experiment_attempts WHERE experiment_id = ?)"), ("experiment_notes", "experiment_id = ?"),
              ("experiment_progress", "experiment_id = ?"), ("experiment_finishes", "experiment_id = ?"),
              ("experiment_turns", "finish_id IN (SELECT id FROM experiment_finishes WHERE experiment_id = ?)"),
              ("experiment_summaries", "status IN ('saved', 'draft', 'withdrawn') AND finish_id IN (SELECT id FROM experiment_finishes WHERE experiment_id = ?)"),
              ("experiment_sources", "kind != 'turn' AND experiment_id = ?"))
    for table, where in tables:
        for r in source.execute(f"SELECT * FROM {table} WHERE {where} ORDER BY rowid", (eid,)):
            row = dict(r)
            row.update({k: v for k, v in (("chain_id", None), ("parent_id", None), ("request_text", ""), ("inputs_json", "{}"), ("destination_json", "{}")) if k in row})
            target.execute(f"INSERT INTO {table}({', '.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
    return eid


def collect(conn):
    """For the export: every experiment with its plans, occasions and conclusions, and what the user kept."""
    out = []
    for e in listed(conn):
        revs = [plan_of(conn, e["id"], r) for r in range(1, e["plan_rev"] + 1)]
        names = {m["id"]: m for m in measures_of(conn, e["id"])}
        attempts = [{**{k: a[k] for k in ("date", "status", "plan_rev", "condition", "amount", "effort", "prediction", "prediction_when", "outcome", "circumstances")},
                     "values": [{"label": names[m]["label"], "when": p, "value": None if v["unknown"] else v["text"] if v["number"] is None else v["number"]} for (m, p), v in a["values"].items()],
                     "notes": [n["text"] for n in a["notes"]]} for a in attempts_of(conn, e["id"])]
        done = saved_summary(conn, e["id"])
        out.append({**{k: e[k] for k in ("id", "title", "state", "origin", "chain_id", "parent_id", "created_utc", "accepted_utc", "finished_utc")}, "plans": [p for p in revs if p],
                    "measures": list(names.values()), "attempts": attempts, "notes": [{"text": n["text"], "date": n["event_date"]} for n in notes_of(conn, e["id"])],
                    "reported": reported(conn, e["id"]), "finishes": [{**{k: f[k] for k in ("rev", "outcome", "reason", "closed_utc", "reopened_utc")},
                                                                       "reflection": [{"speaker": t["speaker"], "text": t["text"]} for t in turns_of(conn, f["id"])]} for f in finishes_of(conn, e["id"])],
                    "summary": done["text"] if done else ""})
    questions = [{k: c[k] for k in ("id", "question", "status", "understanding", "unresolved")} for c in chains(conn)]
    kept = [{k: d[k] for k in ("id", *DISCOVERY_FIELDS, "status")} for d in discoveries(conn)]
    return {"experiments": out, "questions": questions, "discoveries": kept} if out or questions or kept else {}
