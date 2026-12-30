"""The Patterns page: one finding, the review after a session and an investigation, by pressing what the user presses. Needs a Tk display;
skipped without one. Temporary storage, synthetic text only."""
from tkinter import messagebox, ttk

import pytest

from app import pattern_repo as repo
from app.domain import Feeling
from app.ui import patterns_view
from fakes import settle
from test_automatic import ids
from test_pattern_flow import commit, discover, investigation, notes, reviewed, verdict
from test_people_page import press
from test_summary_page import texts
from test_tree_page import app, every  # noqa: F401 - the fixture


@pytest.fixture
def ready(app):  # noqa: F811
    app.ctl.set_up_tree()
    app.ctl.set_settings(feeling=Feeling.LOST)
    app.ctl.set_route("remote")
    notes(app.ctl)
    return app, app.ctl, app.pages["patterns"], app.helper


def shown(page):
    return " ".join(texts(page.frame))


def test_an_empty_page_says_what_it_is_for(app):  # noqa: F811
    app.show_page("patterns")
    page = app.pages["patterns"]
    assert "Nothing is waiting here." in shown(page) and "Start an investigation" not in shown(page)


def test_from_the_summary_to_a_saved_pattern(ready):
    app, ctl, page, helper = ready  # noqa: F811
    helper.found.update(discovery=discover, challenge=verdict())
    commit(ctl)
    app.show_page("summary")
    press(app.pages["summary"].frame, "Prepare the pattern review")
    assert app.page_name == "patterns" and "Nothing has been sent yet." in shown(page) and not helper.asked("discovery")
    press(page.frame, "Send 1 request")
    settle(ctl)
    assert "A second reading" in shown(page)
    press(page.frame, "Send 1 request")
    settle(ctl)
    assert "Of 6 comparable occasions, it happened on 4 and not on 2." in shown(page)
    press(page.frame, "Save to this device")
    assert ctl.patterns() == []                                             # nothing is saved without a decision
    next(b for b in every(page.frame, ttk.Radiobutton) if b.cget("text") == "It fits me").invoke()
    press(page.frame, "Save to this device")
    assert ctl.patterns()[0]["verdict"] == "agree" and "1 change saved." in shown(page)


def test_one_pattern_is_approved_for_chats_changed_and_retired(ready, monkeypatch):
    app, ctl, page, helper = ready  # noqa: F811
    reviewed(ctl, helper)
    pid = ctl.patterns()[0]["id"]
    app.show_page("patterns", select=pid)
    assert "What it gives you" in shown(page) and "What it costs you" in shown(page)
    press(page.frame, "Use this in chats")
    assert repo.card(ctl.store, pid)
    key = ctl.pattern(pid)["spec"]["cases"][-1]["key"]
    page._fold(key)
    press(page.frame, "It didn't happen" if ctl.pattern(pid)["spec"]["cases"][-1]["occurred"] != "no" else "It happened")
    assert ctl.pattern(pid)["current_rev"] == 2 and repo.card(ctl.store, pid) is None and "Use this in chats" in shown(page)

    def answer(app, title, fields, save, about=""):
        save({k: value for k, _, _, value, _ in fields} | {"title": "My planning"})
    monkeypatch.setattr(patterns_view, "form_dialog", answer)
    press(page.frame, "Edit the wording…")
    assert ctl.pattern(pid)["spec"]["title"] == "My planning" and ctl.pattern(pid)["spec"]["cues"]["groups"]
    press(page.frame, "Retire it")
    page._go("list")
    assert "Retired" in shown(page) and ctl.pattern(pid)["lifecycle"] == "retired"
    page._go("detail", select=pid)
    monkeypatch.setattr(app, "choose", lambda *a: "Delete and never suggest it again")
    press(page.frame, "Delete…")
    assert ctl.patterns() == [] and "1 refused finding won't be suggested again" in shown(page)


def test_every_step_of_an_investigation_has_its_view(ready, monkeypatch):
    app, ctl, page, helper = ready  # noqa: F811
    inv = investigation(ctl, helper)
    app.show_page("patterns", view="investigate")
    assert "The occasions side by side" in shown(page)
    press(page.frame, "Look for what speaks against it")
    press(page.frame, "Send this request")
    settle(ctl)
    assert "What helped with the quiz app?" in shown(page)
    page.answer.insert("1.0", "I want to kill myself")
    calls = len(helper.calls)
    press(page.frame, "Go on with my answer")
    assert len(helper.calls) == calls and inv.state == "question" and page.answer.get("1.0", "end-1c") == "I want to kill myself"
    page.answer.delete("1.0", "end")
    press(page.frame, "Go on without an answer")
    press(page.frame, "Partly")
    assert page.view == "detail" and ctl.patterns()[0]["verdict"] == "partly"
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    page._start("Why do I start so late?", [ids(ctl)["Career"]])
    assert page.view == "investigate" and "make the question precise" in shown(page)
    press(page.frame, "Send this request")
    settle(ctl)
    assert "What exactly are you asking?" in shown(page)


def test_writing_one_down_needs_a_note(ready, monkeypatch):
    app, ctl, page, _ = ready  # noqa: F811
    problems = []

    def answer(app, title, fields, save, about=""):
        found = next(f for f in fields if f[0] == "notes")[4]
        for picked in ([], [found[0][0]]):
            try:
                save({"title": "Mine", "claim": "Something repeats", "kind": "behavior", "notes": picked})
            except ValueError as e:
                problems.append(str(e))
    monkeypatch.setattr(patterns_view, "form_dialog", answer)
    app.show_page("patterns")
    press(page.frame, "Write one down yourself…")
    assert len(problems) == 1 and "It rests on a single occasion so far." in shown(page)
