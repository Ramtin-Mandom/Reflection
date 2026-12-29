"""What a note says about itself in a request: its day, whether it is confirmed, a plan, replaced or said again."""
from datetime import datetime, timezone

from app import clock, db, personal_repo, recall, remote_request, session_extract
from app.contexts_repo import create_context, get_context


def at(*a):
    return clock.use(lambda: datetime(*a, 12, tzinfo=timezone.utc))


def lines(conn, cid):
    s = [{"context": get_context(conn, cid), "level": 3, "entries": personal_repo.history(conn, get_context(conn, cid)), "overview": None}]
    return recall.select(s, "How is it now?")[0].text


def test_every_note_says_what_it_is():
    conn = db.connect(":memory:")
    with at(2026, 3, 2):
        cid = create_context(conn, "Choir")
        item = personal_repo.add_item(conn, "life_event", "The debt", [cid])
        old = personal_repo.add_observation(conn, [cid], "Lena owes me forty euros.", "2026-03-02", item_id=item)
        personal_repo.add_observation(conn, [cid], "I will ask the choir for a solo.", "2026-03-02")
        personal_repo.add_observation(conn, [cid], "I once sang in Vienna.")
        personal_repo.add_observation(conn, [cid], "Loud halls tire me.", "2026-03-01", origin="model_inference", status="tentative")
    with at(2026, 5, 4):
        personal_repo.add_change(conn, old, "Lena paid me back.", "2026-05-04")
        text = lines(conn, cid)
    assert "[2 Mar 2026, no longer so since 4 May 2026 · " in text and "[2 Mar 2026, a plan then · " in text
    assert "[date unknown, written down 2 Mar 2026 · " in text and "[1 Mar 2026, not confirmed · " in text
    assert "[4 May 2026 · " in text and text.index("Lena owes") < text.index("Lena paid")


def test_a_plan_of_today_and_one_without_a_date_are_no_old_plans():
    with at(2026, 3, 2):
        e = personal_repo.Entry("a" * 32, 1, "I will call the baker.", "2026-03-02")
        assert "a plan then" not in recall._line(e)
        assert "a plan then" in recall._line(personal_repo.Entry("a" * 32, 1, "I will call the baker.", "2026-03-01"))


def test_the_rules_for_using_notes_are_part_of_every_reflection_request():
    text = " ".join(remote_request.HEADER.split())
    for rule in ("how long something has lasted", "never call it done, or still open", "say so and don't guess", "ask which one is meant",
                 "without announcing where it comes from", '"updated later" and "no longer so" mean a later note replaces it', "prefer what the user says now"):
        assert rule in text


def test_true_notes_are_not_connected_and_only_the_app_saves():
    text = " ".join(remote_request.HEADER.split())
    for rule in ("a date, a time of day, a place", "Connect them only where the user, a note or \"same event\" does", "Dates put notes in order only when both have one",
                 "\"written down\" says when it was told, not when it happened", "say without hedging", "say what it rests on and that it isn't certain",
                 "You can't save, change or delete notes", "after the user chooses End session", "only with their permission", "with Undo",
                 "Never say that it has been saved, updated, removed or noted down, and never that it can't be corrected"):
        assert rule in text, rule
    # What the rules promise is what the app has.
    from app.ui import review, section_view
    import inspect
    assert "Undo what was added" in inspect.getsource(review) and 'label="Correct…"' in inspect.getsource(section_view)
    assert "Never write that a note was saved, changed or corrected" in " ".join(session_extract.SUMMARY_SYSTEM.split())


def test_the_marks_of_the_app_are_not_passed_off_as_the_users_words():
    line = recall._line(personal_repo.Entry("a1b2c3d4", 1, "I let Bea sign off a drawing.", "2026-12-15", stance="contradict"))
    assert "unlike other notes" in line and "exception" not in line
    assert "never something the user said" in " ".join(remote_request.HEADER.split())
