"""Open questions, the story of an entry and the history filters. Needs a Tk display; skipped without one.
Temporary storage, synthetic text only."""
import time
from tkinter import ttk

from app import entity_repo
from app.ui import section_view
from test_summary_page import texts
from test_tree_page import app, every  # noqa: F401 - the fixture

LOAN = "Tom the chemistry teacher lent me his projector until the holidays."


def press(widget, label):
    next(b for b in every(widget, ttk.Button) if b.cget("text") == label).invoke()


def test_two_toms_are_told_apart_and_the_last_answer_is_undone(app):  # noqa: F811
    ctl, page = app.ctl, app.pages["contexts"]
    work, home = ctl.create_context("Work"), ctl.create_context("Home")
    loan, evening = ctl.add_observation([work], LOAN, "2026-11-20"), ctl.add_observation([home], "Tom, my partner, wants quiet evenings.")
    with ctl.store:
        entity_repo.insert_mention(ctl.store, loan, "Tom", role="chemistry teacher")
        entity_repo.insert_mention(ctl.store, evening, "Tom", role="partner")
    app.show_page("contexts", select=work)
    assert any(x.endswith("open questions (1)") for x in texts(page.frame)) and "Who is “Tom”?" not in texts(page.frame)
    page.people_card._fold()
    page.section.overview.insert("1.0", "Unsaved")
    boxes = [c for c in every(page.people_card.frame, ttk.Checkbutton)]
    boxes[0].invoke()                                                     # the undated note comes first by the day it was written down
    press(page.people_card.frame, "These are one person")
    assert len(ctl.people()) == 1 and page.section.overview.get("1.0", "end-1c") == "Unsaved"
    press(page.people_card.frame, "Different person")
    assert len(ctl.people()) == 2 and ctl.waiting()["people"] == []
    press(page.people_card.frame, "Undo the last decision")
    assert len(ctl.people()) == 1 and "Who is “Tom”?" in texts(page.frame)


def test_the_story_keeps_when_it_happened_and_when_it_was_changed_apart(app):  # noqa: F811
    ctl = app.ctl
    work = ctl.create_context("Work")
    oid = ctl.add_observation([work], "Viktor told me that I interrupt people.", "2026-09")
    ctl.correct_observation(oid, event_date="2026-08")
    (title, text), (_, told) = section_view.story_lines(ctl, oid)
    assert title.startswith("This was wrong, and was corrected on ") and title.endswith(" by you")
    assert "Before: Sep 2026" in text and "After: Aug 2026" in text and told.startswith("Sep 2026")


def test_the_history_can_be_narrowed_to_a_person_or_a_period(app):  # noqa: F811
    ctl, page = app.ctl, app.pages["contexts"]
    work = ctl.create_context("Work")
    loan = ctl.add_observation([work], LOAN, "2026-11-20")
    ctl.add_observation([work], "The lab was closed.", "2026-10-02")
    ctl.add_observation([work], "I like the new timetable.")
    with ctl.store:
        m = entity_repo.insert_mention(ctl.store, loan, "Tom")
    ctl.same_person([m])
    app.show_page("contexts", select=work)
    view = page.section
    view._filter(person=ctl.people()[0]["person"].id)
    assert LOAN in texts(view.entries) and "The lab was closed." not in texts(view.entries)
    view._filter(person=None, period="2026-10")
    shown = texts(view.entries)
    assert "The lab was closed." in shown and LOAN not in shown
    assert shown.index("Without a date, so they may belong here") < shown.index("I like the new timetable.")


def test_a_long_wait_offers_what_is_there(app, monkeypatch):  # noqa: F811
    from app import session_flow
    from fakes import observe, seen, summary
    import threading
    from app.domain import Feeling
    monkeypatch.setattr(session_flow, "PATIENCE", 0)
    ctl, late = app.ctl, threading.Event()
    work = ctl.create_context("Work")
    ctl.select_context(work)
    ctl.set_settings(feeling=Feeling.READY)
    ctl.write_journal(LOAN)

    def slow(r):
        late.wait(5)
        return observe(seen(LOAN, "Work"))(r)
    app.helper.found = {"summary": summary("You talked about a loan."), "observations": slow}
    ctl.end_session()
    app.show_page("summary")
    page = app.pages["summary"]
    page._approve()
    until = time.time() + 5
    while "Save what is there" not in texts(page.frame) and time.time() < until:
        ctl.jobs.drain()
        app.root.update()
        time.sleep(0.02)
    press(page.frame, "Save what is there")
    late.set()
    assert ctl.session()["state"] == "reviewed" and ctl.session()["summary"] == "You talked about a loan."


def test_a_connection_is_decided_on_the_page_and_the_last_answer_is_undone(app):  # noqa: F811
    from app import links_repo
    ctl, page = app.ctl, app.pages["contexts"]
    app_, fear = ctl.create_context("Reflection"), ctl.create_context("Judgment")
    oid = ctl.add_observation([app_, fear], "I put off showing the prototype because I was afraid of being judged.")
    with ctl.store:
        links_repo.propose(ctl.store, app_, fear, "showing an unfinished prototype", [oid], (), True)
    page.people_open = True
    app.show_page("contexts")
    assert any(x.startswith("Do ") and x.endswith("belong together?") for x in texts(page.frame))
    press(page.people_card.frame, "Connect them")
    assert ctl.links()[0]["status"] == "active" and "Connections are turned off in Settings, so these are not used." in texts(page.frame)
    press(page.people_card.frame, "Undo the last decision")
    assert ctl.links()[0]["status"] == "proposed"


def test_the_organization_is_offered_shown_and_applied_with_what_stays_ticked(app):  # noqa: F811
    from app import reorganize
    from app.domain import Feeling
    from fakes import is_for, observe, seen
    from test_organize import SPLIT, grow
    ctl, helper, plain = app.ctl, app.helper, app.helper.answer
    ctl.set_up_tree()
    projects, ids = grow(ctl, {n.name: n.id for n in ctl.tree().values()})
    import json
    helper.answer = lambda prompt, schema: SPLIT(json.loads(prompt)) if is_for(schema, reorganize.schema()) else plain(prompt, schema)
    ctl.set_settings(feeling=Feeling.READY)
    ctl.select_context(projects)
    ctl.write_journal("I sorted my desk for the projects.")
    helper.found = {"observations": observe(seen("I sorted my desk for the projects.", "Projects & Aspirations"))}
    ctl.end_session()
    app.show_page("summary")
    page = app.pages["summary"]

    def wait_for(label):
        until = time.time() + 5
        while label not in texts(page.frame) and time.time() < until:
            app.pump()
            app.root.update()
            page.refresh()
            time.sleep(0.02)
    page.compare.set(False)
    page._approve()
    wait_for("Review organization")
    press(page.frame, "Review organization")
    wait_for("Apply and save")
    shown = texts(page.frame)
    assert "Reflection (new)" in shown and "Stays in Projects & Aspirations" in shown
    page.moves[1][0][1].set(False)
    press(page.frame, "Apply and save")
    assert set(ctl.observation(ids["other"][0])["context_ids"]) == {projects} and projects not in ctl.observation(ids["other"][1])["context_ids"]
    assert any(x.startswith("“Projects & Aspirations” was divided") for x in texts(page.frame))
