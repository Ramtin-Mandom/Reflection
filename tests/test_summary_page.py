"""The Session summary page in each state of End session. Needs a Tk display; skipped without one.
Temporary storage, a fake sub-agent, synthetic text only."""
import gc
import threading
import tkinter as tk
from tkinter import ttk

import pytest

from app import providers
from app.controller import Controller
from app.domain import Feeling
from fakes import Helper, observe, seen, settle, summary, use_agents


@pytest.fixture
def app(tmp_path):
    from app.ui.app_window import AppWindow
    error = None
    for _ in range(3):
        try:
            root = tk.Tk()
            break
        except tk.TclError as e:
            error = e
    else:
        pytest.skip(f"no display for Tk: {error}")
    root.withdraw()
    helper = Helper()
    helper.found = {"summary": summary("You talked about the exam.\n\nYou decided to revise chapter 4.",
                                       topics=["The statistics exam"]),
                    "observations": observe(seen("I booked the exam.", "Study"))}
    ctl = Controller(str(tmp_path), adapters=lambda pid: helper)
    use_agents(ctl)
    a = AppWindow(root, ctl)
    a.helper = helper
    yield a
    ctl.shutdown()
    root.destroy()
    del a, root
    gc.collect()      # free Tk images here, not later on a worker thread, where Tcl would wait forever


def texts(widget):
    out = []
    for w in widget.winfo_children():
        if isinstance(w, (ttk.Label, ttk.Button)):
            out.append(str(w.cget("text")))
        out += texts(w)
    return out


def start(app, persistence="saved"):
    ctl = app.ctl
    ctl.new_session(persistence)
    study = ctl.create_context("Study", "Second year.")
    ctl.select_context(study)
    ctl.set_settings(feeling=Feeling.READY)
    ctl.write_journal("I booked the exam.")
    return study


def shown(app):
    page = app.pages["summary"]
    page.refresh()
    return texts(page.body)


def button(app, label):
    def find(w):
        for c in w.winfo_children():
            if isinstance(c, ttk.Button) and str(c.cget("text")) == label:
                return c
            found = find(c)
            if found:
                return found
    return find(app.pages["summary"].body)


def boxes(widget):
    out = []
    for w in widget.winfo_children():
        if isinstance(w, tk.Text):
            out.append(w.get("1.0", "end-1c"))
        out += boxes(w)
    return out


def test_open_session_explains_what_end_session_does(app):
    start(app)
    text = " ".join(shown(app))
    assert "End session" in text and "sub-agent" in text and app.helper.calls == []


def test_the_review_shows_the_exact_requests_and_sends_only_after_the_click(app):
    start(app)
    app.ctl.end_session()
    settle(app.ctl)
    assert "Nothing has been sent yet" in " ".join(shown(app)) and app.helper.calls == []
    page = app.pages["summary"]
    assert [j.text for j in app.ctl.processing_for(app.ctl.current.id).jobs] == [
        b for b in boxes(page.body) if b.startswith("{")]
    app.helper.block = threading.Event()
    page._approve()
    assert "Stop" in shown(app)
    page._stop()
    settle(app.ctl)
    assert {"Write summary myself", "End without a summary"} <= set(shown(app))


def finish(app):
    app.ctl.end_session()
    page = app.pages["summary"]
    page.refresh()
    page._approve()
    settle(app.ctl)
    page.refresh()
    if app.ctl.processing_for(app.ctl.current.id) is not None:
        page._approve_more(())
        settle(app.ctl)
    return page


def test_committed_session_shows_summary_entries_undo_and_continue(app):
    study = start(app)
    page = finish(app)
    text = shown(app)
    assert "You talked about the exam." in text and "You decided to revise chapter 4." in text
    assert any("The statistics exam" in t for t in text) and any("I booked the exam." in t for t in text)
    assert "Continue session" in text and "Undo what was added" in text
    page._undo()
    assert [e.text for e in app.ctl.section_history(study)] == ["Second year."]
    assert "Undo what was added" not in shown(app)
    page._continue()
    assert app.ctl.session()["state"] == "open"


def test_session_only_asks_before_saving(app):
    study = start(app, "session_only")
    page = finish(app)
    text = shown(app)
    assert "Save to this device" in text and "Don't save" in text and any("I booked the exam." in t for t in text)
    assert len(app.ctl.section_history(study)) == 1
    page._done(lambda: app.ctl.save_pending_commit(page.sid), "Saved")
    assert len(app.ctl.section_history(study)) == 2 and app.ctl.session()["state"] == "reviewed"


def test_a_failed_part_can_be_retried_or_left_out(app):
    start(app)
    app.helper.found["summary"] = providers.ProviderError("unknown", "timed out")
    page = finish(app)
    text = " ".join(shown(app))
    assert "Try again" in text and app.ctl.processing_for(page.sid).state == "partial"


def test_the_page_says_what_was_lost_and_why(app):
    start(app)
    found = app.helper.found["observations"]

    def partly(request):
        rows = found(request)["observations"]
        return {"observations": [*rows, {**rows[0], "text": "Another", "sections": ["Kitchen"]}, {**rows[0], "quote": "Never said"}]}
    app.helper.found["observations"] = partly
    finish(app)
    text = " ".join(shown(app))
    assert "Saved 1 observation." in text and "1 observation could not be linked to a section and was not saved." in text
    assert "1 observation was excluded because its source could not be verified." in text and "Kitchen" not in text


def test_an_answer_that_was_rejected_as_a_whole_is_shown_as_a_failure(app):
    start(app)
    found = app.helper.found["observations"]
    app.helper.found["observations"] = lambda r: {"observations": [{**o, "sections": ["Kitchen"]} for o in found(r)["observations"]]}
    page = finish(app)
    text = " ".join(shown(app))
    assert app.ctl.processing_for(page.sid).state == "partial" and "none of them passed the checks" in text
    assert "could not be linked to a section" in text and {"Try again", "Save without it", "Write summary myself"} <= set(shown(app))


def test_without_a_sub_agent_the_page_offers_the_other_ways(app):
    start(app)
    app.ctl.set_profile("sub", "")
    app.ctl.end_session()
    settle(app.ctl)
    assert {"Write summary myself", "End without a summary"} <= set(shown(app))
    page = app.pages["summary"]
    page._write_myself()
    assert "Save summary" in texts(page.body) and app.helper.calls == []


def test_without_a_selected_context_the_review_offers_a_choice(app):
    study = start(app)
    app.ctl.unselect_context(study)
    app.ctl.end_session()
    settle(app.ctl)
    text = shown(app)
    assert any("No context is selected" in t for t in text) and "Use these contexts" in text and app.helper.calls == []
    app.ctl.choose_sections(app.ctl.current.id, [study])
    assert "Use these contexts" not in shown(app)
