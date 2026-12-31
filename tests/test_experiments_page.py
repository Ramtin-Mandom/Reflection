"""The Experiments page and its card in a chat, by pressing what the user presses. Needs a Tk display; skipped without one. Temporary storage, synthetic text only."""
from tkinter import ttk

import pytest

from app import experiment_repo as repo
from app.ui import experiments_view as view
from fakes import settle
from test_experiments import MEASURES, MONDAY, PLAN, answer, start, three
from test_people_page import press
from test_summary_page import texts
from test_tree_page import app, every  # noqa: F401 - the fixture

pytestmark = pytest.mark.integration


def shown(page):
    return " ".join(texts(page.frame))


def fill(monkeypatch, *answers):
    """Each dialog that opens gets the next answers over what it was filled with."""
    todo = list(answers)

    def dialog(_app, title, fields, save, about=""):
        values = {key: value for key, _label, _kind, value, _options in fields}
        for key, _label, kind, value, options in fields:
            assert kind != "choice" or value in options and len(set(options.values())) == len(options), (title, key)
        save({**values, **todo.pop(0)})
    monkeypatch.setattr(view, "form_dialog", dialog)
    return todo


def test_from_a_question_to_a_saved_summary(app, monkeypatch):  # noqa: F811
    ctl = app.ctl
    app.show_page("experiments")
    page = app.pages["experiments"]
    assert "New experiment…" in shown(page) and "Nothing here yet." in shown(page)
    todo = fill(monkeypatch, {"question": PLAN["question"], "activity": PLAN["activity"], "target": "5", "format": "repeated", "measures": "Willingness: 0-10, before and after\nContinued: yes/no"},
                {"date": "2026-05-04", "outcome": MONDAY["outcome"], "v0before": "2", "v0after": "7", "v1after": "yes"})
    press(page.frame, "New experiment…")
    assert page.view == "detail" and "0 of 5" in shown(page)
    press(page.frame, "Record what happened…")
    assert not todo and "1 of 5" in shown(page) and "Willingness: 2 → 7 · Continued: yes" in shown(page)
    page.box.insert("1.0", "I had chosen the task before.")
    press(page.frame, "Save note")
    assert "I had chosen the task before." in shown(page) and page.box.get("1.0", "end-1c") == "" and "1 of 5" in shown(page)
    press(page.frame, "Finish experiment")
    page.reflection.insert("1.0", "Starting helped when I knew the task.")
    helper = app.helper
    before = helper.answer
    helper.answer = lambda prompt, schema: answer(account={"text": "1 attempt was recorded.", "sources": ["C", "A1"]}, reactions=[], limits=[], open_question="") if schema is view.summaries.SCHEMA else before(prompt, schema)
    asked = []
    monkeypatch.setattr(view, "review_summary", lambda a: asked.append(a.ctl.experiment_prepared.request.text) or True)
    press(page.frame, "Finish and summarize…")
    assert "Starting helped when I knew the task." in asked[0] and ctl.experiment(page.selected)["state"] == "finished"
    settle(ctl)
    app.pump()
    assert "A draft from the sub-agent." in shown(page) and ctl.experiment(page.selected)["saved"] is None
    press(page.frame, "Save summary")
    assert "1 attempt was recorded." in ctl.experiment(page.selected)["saved"]["text"]
    page._go("list", tab="completed")
    assert "summary saved" in shown(page)


def test_a_note_being_typed_stays_while_the_rest_changes(app):  # noqa: F811
    ctl = app.ctl
    eid, (monday, *_) = three(ctl)
    other = start(ctl, {**PLAN, "question": "Another?", "activity": "Walk"})
    app.show_page("experiments", select=eid)
    page = app.pages["experiments"]
    box = page.box
    box.insert("1.0", "Half a tho")
    ctl.edit_attempt(monday, 1, {**MONDAY, "outcome": "Fixed two bugs."})
    app.pump()
    assert page.box is box and box.get("1.0", "end-1c") == "Half a tho" and "Fixed two bugs." in shown(page)
    page._go(select=other)
    assert page.box.get("1.0", "end-1c") == ""
    page._go(select=eid)
    assert page.box.get("1.0", "end-1c") == "Half a tho"
    ctl.begin_reflection(eid)
    page.reflection.insert("1.0", "Not done yet")
    page._go("list")
    assert ctl.experiment(eid)["finish"]["draft"] == "Not done yet"


def test_a_recording_goes_to_the_box_it_was_started_in_or_nowhere(app, monkeypatch):  # noqa: F811
    from app.controller import Event
    ctl = app.ctl
    eid = start(ctl)
    app.show_page("experiments", select=eid)
    page, state = app.pages["experiments"], {}
    monkeypatch.setattr(ctl, "start_dictation", lambda: state.update(on=True) or "d1")
    monkeypatch.setattr(ctl, "cancel_dictation", lambda: state.update(on=False))
    press(page.frame, "Dictate")
    app.on_event(Event("dictation_done", None, {"id": "d1", "text": "It went well."}))
    assert page.box.get("1.0", "end-1c") == "It went well." and app.conversation.input.get("1.0", "end-1c") == ""
    press(page.frame, "Save note")
    assert ctl.experiment(eid)["notes"][0]["entry"] == "dictated"
    press(page.frame, "Dictate")
    page._go("list")
    app.on_event(Event("dictation_done", None, {"id": "d1", "text": "Too late."}))
    assert state["on"] is False and "Too late." not in app.conversation.input.get("1.0", "end-1c") and len(ctl.experiment(eid)["notes"]) == 1


def test_a_result_is_brought_to_the_chat_it_was_opened_from(app, monkeypatch):  # noqa: F811
    ctl, conv = app.ctl, app.conversation
    eid, _ = three(ctl)
    conv.input.insert("1.0", "What do you think?")
    app.show_page("experiments", select=eid)
    page = app.pages["experiments"]
    app.back_to_conversation()
    assert ctl.visit is None and ctl.results_here() == []                    # going back brings nothing along
    app.show_page("experiments", select=eid)
    fill(monkeypatch, {"text": "Starting helped twice."})
    press(page.frame, "Bring this to the chat…")
    assert app.page_name == "conversation" and conv.input.get("1.0", "end-1c") == "What do you think?"
    assert any("Starting helped twice." in x for x in texts(conv.results_row))
    press(conv.results_row, "Remove")
    assert ctl.results_here() == [] and texts(conv.results_row) == []


def test_a_card_in_the_chat_is_accepted_once(app):  # noqa: F811
    ctl, conv = app.ctl, app.conversation
    ctl.write_journal("I never start.")
    sid, turn = ctl.current.id, ctl.turns()[-1]["id"]
    payload = {"plan": {**dict.fromkeys(("cue", "effort", "belief"), ""), **PLAN}, "measures": MEASURES, "title": "", "why": "You said so", "sources": []}
    with ctl.store:
        oid = repo.add_offer(ctl.store, payload, {"marks": []}, sid, turn)
    conv.refresh()
    accept = next(b for b in every(conv.text, ttk.Button) if b.cget("text") == "Accept")
    accept.invoke()
    assert [e["state"] for e in ctl.experiments()] == ["active"] and ctl.experiments()[0]["progress"]["tried"] == 0
    assert "Added to Experiments" in conv.text.get("1.0", "end") and not any(b.cget("text") == "Accept" for b in every(conv.text, ttk.Button))
    assert ctl.accept_offer(oid) == ctl.experiments()[0]["id"] and len(ctl.experiments()) == 1
    press(conv.text, "Open")
    assert app.pages["experiments"].view == "detail"


def test_a_branch_a_comparison_and_the_question_behind_them(app, monkeypatch):  # noqa: F811
    ctl = app.ctl
    eid, _ = three(ctl)
    app.show_page("experiments", select=eid)
    page = app.pages["experiments"]
    fill(monkeypatch, {"how": "factor", "changed": "Task chosen the night before"}, {"activity": "Choose the task the evening before"})
    press(page.frame, "Follow it up…")
    child = page.selected
    assert child != eid and ctl.experiment(child)["state"] == "draft" and "Where it comes from" in shown(page)
    press(page.frame, "Accept")
    page._go(chain=ctl.experiment(child)["chain_id"])
    assert page.tree.get_children(eid) == (child,)
    fill(monkeypatch, {"understanding": "Knowing the task matters.", "support": [eid]})
    press(page.frame, "Update what you make of it…")
    assert "Knowing the task matters." in shown(page)
    page._go("list", tab="active")
    page.grouped.set(True)
    page._rows()
    assert PLAN["question"][:20] in shown(page)
    page._go("list", tab="discoveries")
    monkeypatch.setattr(app, "choose", lambda title, message, buttons: buttons[0])
    page._go(select=eid)
    press(page.frame, "Delete the experiment…")
    assert [e["id"] for e in ctl.experiments()] == [child] and page.view == "list"


def test_what_is_kept_is_listed_and_allowed_in_the_words_shown(app, monkeypatch):  # noqa: F811
    ctl = app.ctl
    where = ctl.create_context("Study")
    eid, _ = three(ctl)
    ctl.begin_reflection(eid)
    ctl.answer_reflection(eid, "Starting helped.")
    ctl.finish_experiment(eid)
    app.show_page("experiments", select=eid)
    page = app.pages["experiments"]
    fill(monkeypatch, {"text": "Starting helps when I know the task.", "scope": "Study"}, {"contexts": [where]})
    press(page.frame, "Keep as a discovery…")
    page._go("list", tab="discoveries")
    assert "Starting helps when I know the task." in shown(page)
    press(page.frame, "Use in chats…")
    assert ctl.discoveries()[0]["use"]["status"] == "active" and "Remove from chats" in shown(page)


def test_every_form_opens_and_a_refused_plan_stays_open(app, monkeypatch):  # noqa: F811
    """The real dialog, once: a plan without an activity is refused with the reason and nothing is lost."""
    seen = {}

    def wait(win):
        press(win, "Save")
        if win.winfo_exists():                                              # it closes itself once it was saved
            seen["problem"] = " ".join(texts(win))
            win.destroy()
    monkeypatch.setattr(app.root, "wait_window", wait)
    view.start_dialog(app, {"plan": {"question": "What if?"}, "measures": []})
    assert "Not saved:" in seen["problem"]
    attempt = {}
    eid = start(app.ctl)
    view.attempt_dialog(app, app.ctl.experiment(eid), save=attempt.update)
    assert attempt["status"] == "tried" and attempt["values"][("will", "before")] == ""


def test_a_message_is_attached_as_the_kind_the_user_picks(app, monkeypatch):  # noqa: F811
    ctl, conv = app.ctl, app.conversation
    eid = start(ctl)
    ctl.write_journal("I opened the task and kept going.")
    conv.refresh()
    fill(monkeypatch, {})
    conv.attach_to_experiment()
    x = ctl.experiment(eid)
    assert [n["text"] for n in x["notes"]] == ["I opened the task and kept going."] and x["attempts"] == []
    fill(monkeypatch, {"how": "attempt:tried"})
    conv.attach_to_experiment()
    assert ctl.experiment(eid)["attempts"][0]["outcome"] == "I opened the task and kept going."


def test_a_nested_visit_goes_back_step_by_step(app):  # noqa: F811
    ctl = app.ctl
    app.show_page("patterns")
    app.show_page("experiments")
    assert ctl.visit.page == "experiments" and ctl.visit.parent.page == "patterns"
    app.back_to_conversation()
    assert app.page_name == "patterns" and ctl.visit.page == "patterns"
    app.show_page("goals")
    app.show_page("conversation")
    assert ctl.visit is None


def test_a_session_only_plan_stays_in_memory_until_it_is_kept(app, monkeypatch):  # noqa: F811
    ctl = app.ctl
    ctl.new_session()
    ctl.set_persistence("session_only") if hasattr(ctl, "set_persistence") else setattr(ctl.current, "persistence", "session_only")
    app.show_page("experiments")
    page = app.pages["experiments"]
    fill(monkeypatch, {"question": "What if?", "activity": "Walk"})
    press(page.frame, "New experiment…")
    assert ctl.store.execute("SELECT count(*) FROM experiments").fetchone()[0] == 0 and "memory only" in shown(page)
    press(page.frame, "Save to this device")
    assert ctl.store.execute("SELECT count(*) FROM experiments").fetchone()[0] == 1 and "memory only" not in shown(page)
