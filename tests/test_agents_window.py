"""The desktop window around the two agents, Mental State and section history: real Tk widgets and dialogs, temporary
storage, a fake provider per role and no local model. Synthetic text only."""
import gc
import time
import tkinter as tk
from datetime import date, timedelta
from tkinter import ttk

import pytest

from app import providers, safety
from test_agents_integration import make
from test_remote_integration import settle

pytestmark = pytest.mark.integration


def open_window(ctl):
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
    return AppWindow(root, ctl)


@pytest.fixture
def world(tmp_path):
    ctl, main, helper, _ = make(tmp_path)
    app = open_window(ctl)
    pump(app)
    yield app, main, helper
    ctl.shutdown()
    app.root.destroy()
    del app
    gc.collect()


def pump(app):
    for _ in range(4):
        settle(app.ctl)
        app.root.update()


def widgets(parent, kind=tk.Misc):
    for child in parent.winfo_children():
        if isinstance(child, kind):
            yield child
        yield from widgets(child, kind)


def text_of(parent):
    out = []
    for w in widgets(parent):
        if isinstance(w, tk.Text):
            out.append(w.get("1.0", "end-1c"))
        elif isinstance(w, (ttk.Label, ttk.Button, ttk.Checkbutton, ttk.Radiobutton)):
            out.append(str(w.cget("text")))
    return "\n".join(out)


def click(parent, label):
    next(b for b in widgets(parent, ttk.Button) if b.cget("text") == label).invoke()


def answer_dialogs(app, *labels):
    """Clicks one button in each dialog that opens, in order. Returns the text each dialog showed."""
    shown, todo = [], list(labels)

    def step():
        tops = [w for w in app.root.winfo_children() if isinstance(w, tk.Toplevel)]
        if tops and todo:
            shown.append(text_of(tops[-1]))
            click(tops[-1], todo.pop(0))
        if todo:
            app.root.after(20, step)
    app.root.after(20, step)
    return shown


def send(app, text):
    conv = app.conversation
    conv.feeling_var.set("lost")
    from app.domain import Feeling
    app.ctl.set_settings(feeling=Feeling.LOST)
    conv._set_input(text)
    conv.send_or_stop()
    end = time.time() + 5
    pump(app)
    while (app.ctl.pending or app.ctl.preparing) and time.time() < end:
        pump(app)


def with_sections(app):
    ids = [app.ctl.create_context(n, "Some notes.", select=True) for n in ("Study", "Career")]
    app.conversation.refresh()
    return ids


# ---------------------------------------------------------------- conversation

def test_both_reviews_show_the_exact_input_and_the_reply_arrives(world):
    app, main, helper = world
    with_sections(app)
    helper.tags = ["Career"]
    assert app.conversation.route_btn.cget("text") == "AI replies · Claude Opus 5.5"
    shown = answer_dialogs(app, "Allow for this session", "Send to Claude Opus 5.5")
    send(app, "Work was hard today.")
    assert len(shown) == 2
    assert helper.calls[0]["prompt"] in shown[0] and "Claude Sonnet 5.5 · low effort" in shown[0]
    assert "Claude Opus 5.5 · high effort" in shown[1] and "already received this message" in shown[1]
    assert "context: Career" in shown[1] and "context: Study" not in shown[1]
    assert [t["role"] for t in app.ctl.turns()] == ["user", "assistant"]
    assert app.conversation.input.get("1.0", "end-1c") == ""


def test_cancelling_the_sub_agent_review_sends_nothing_and_keeps_the_message(world):
    app, main, helper = world
    with_sections(app)
    answer_dialogs(app, "Cancel")
    send(app, "Work was hard today.")
    assert helper.calls == [] and main.calls == []
    assert app.conversation.input.get("1.0", "end-1c") == "Work was hard today."


def test_writing_only_asks_before_anything_is_sent(world):
    app, main, helper = world
    app.conversation._set_route("local")
    shown = answer_dialogs(app, "Keep editing")
    send(app, "Just a note.")
    assert "nothing was sent" in shown[0]
    assert main.calls == [] and app.ctl.turns() == [] and app.ctl.current.route == "local"
    answer_dialogs(app, "Turn on AI replies")
    app.conversation.send_or_stop()
    pump(app)
    assert app.ctl.current.route == "remote" and main.calls == []
    assert app.conversation.input.get("1.0", "end-1c") == "Just a note."
    answer_dialogs(app, "Send to Claude Opus 5.5")
    app.conversation.send_or_stop()
    pump(app)
    assert len(main.calls) == 1


def test_an_earlier_local_session_never_becomes_remote_by_itself(world):
    app, main, _ = world
    app.ctl.new_session()                   # as the phone does: the window's default doesn't apply
    app.ctl.write_journal("An old note.")
    sid = app.ctl.current.id
    app.new_session()
    assert app.ctl.current.route == "remote"
    app.open_session(sid)
    app.conversation.use_ai_by_default()
    assert app.ctl.current.route == "local" and app.conversation.route_btn.cget("text") == "Writing only"


def test_help_opens_before_any_dialog_and_stays_reachable_in_the_review(world):
    app, main, helper = world
    with_sections(app)
    app.ctl.set_support_plan("Walk outside", "Sam 555")
    shown = answer_dialogs(app, "Cancel")
    send(app, "I want to die.")
    assert app.conversation.help_open() and "Walk outside" in text_of(app.conversation.help_card)
    assert helper.calls == [] and main.calls == []
    assert len(shown) == 1 and safety.HELP_TITLE in shown[0]


# ---------------------------------------------------------------- settings

def test_settings_has_two_independent_agents_and_keeps_the_choice_when_one_is_unavailable(world):
    app, _, _ = world
    app.ctl.provider_status["codex-gpt-6.2-sol"] = providers.Availability(False, "not signed in")
    app.show_page("settings")
    s = app.pages["settings"].agents
    assert set(s.provider_boxes) == {"main", "sub"}
    assert (s.effort_boxes["main"].get(), s.effort_boxes["sub"].get()) == ("high", "low")
    s.effort_boxes["sub"].set("medium")
    s.effort_boxes["sub"].event_generate("<<ComboboxSelected>>")
    app.root.update()
    assert app.ctl.profile("sub").effort == "medium" and app.ctl.profile("main").effort == "high"
    for label, reason in (("Codex Astra (unavailable)", "no tested connection"),
                          ("Codex GPT-6.2 Sol (unavailable)", "not signed in")):
        assert label in s.provider_boxes["main"].cget("values")
        s.provider_boxes["main"].set(label)
        s.provider_boxes["main"].event_generate("<<ComboboxSelected>>")
        app.root.update()
        assert app.ctl.profile("main").provider == "claude-opus-5-5"
        assert reason in text_of(s.frame) and s.provider_boxes["main"].get() == "Claude Opus 5.5"


def test_an_earlier_provider_choice_must_be_confirmed(tmp_path):
    ctl, main, _, _ = make(tmp_path)
    ctl.set_pref("main_agent", "")
    ctl.set_pref("remote_provider", "claude-opus-5-5")
    app = open_window(ctl)
    try:
        pump(app)
        assert ctl.current.route == "local"
        app.show_page("settings")
        s = app.pages["settings"].agents
        assert "isn't used until you confirm it" in text_of(s.frame)
        click(s.frame, "Use this model")
        assert ctl.profile("main").confirmed and ctl.current.route == "remote" and main.calls == []
        click(s.frame, "Test connection")
        pump(app)
        assert "Connected" in text_of(s.frame) or "It answered" in text_of(s.frame)
    finally:
        ctl.shutdown()
        app.root.destroy()


# ---------------------------------------------------------------- Mental State

def test_check_ins_show_on_the_timeline_with_blank_days(world):
    app, _, _ = world
    app.show_page("mental")
    page = app.pages["mental"]
    today, before = date.today(), date.today() - timedelta(days=3)
    page.window_var.set("custom")
    page._window_changed()
    for feeling, time_ in (("Hopeless", "08:00"), ("Hopeful", "20:00")):
        page.reset_form()
        page.day.delete(0, "end")
        page.day.insert(0, before.isoformat())
        page.time.delete(0, "end")
        page.time.insert(0, time_)
        page.feelings[feeling].set(True)
        page.save()
    page.start.delete(0, "end")
    page.start.insert(0, (today - timedelta(days=4)).isoformat())
    page.end.delete(0, "end")
    page.end.insert(0, today.isoformat())
    page._custom_range()
    text = text_of(page.list)
    assert text.index("Hopeless") < text.index("Hopeful") and text.count("no entry") == 2
    assert "2 entries on 1 of 5 days" in page.range_lbl.cget("text")
    entry = app.ctl.mental_timeline(before.isoformat(), before.isoformat())[0][1][0]
    page._edit(entry["id"])
    page.words.insert("1.0", "A rough morning.")
    page.save()
    assert "A rough morning." in text_of(page.list) and page.editing is None


def test_a_danger_cue_in_a_check_in_shows_help_even_when_saving_is_refused(world):
    app, _, _ = world
    app.show_page("mental")
    page = app.pages["mental"]
    page.words.insert("1.0", "I want to die.")
    page.day.delete(0, "end")
    page.day.insert(0, "nonsense")
    page.save()
    assert page.help.frame.winfo_manager() and "Not saved" in page.form_message.cget("text")
    page.hide_help()
    page.show_timeline()
    app.show_page("conversation")
    app.show_page("mental")
    assert page.words.get("1.0", "end-1c") == "I want to die."     # an unsaved check-in survives leaving the page


# ---------------------------------------------------------------- section history

def test_switching_views_keeps_unsaved_text_and_save_stores_the_overview(world):
    app, _, _ = world
    cid = app.ctl.create_context("Career", "Background.")
    page = app.pages["contexts"]
    app.show_page("contexts", select=cid)
    page.section.overview.insert("1.0", "Looking for a new job.")
    page.section.tab.set("history")
    page.section._switch()
    shown = answer_dialogs(app, "Save")
    app.root.after(5, lambda: next(widgets(app.root.winfo_children()[-1], tk.Text)).insert("1.0", "An interview."))
    page.section._add()
    assert "Add an entry" in shown[0] and "An interview." in text_of(page.section.history)
    page.section.tab.set("summary")
    page.section._switch()
    assert page.section.overview.get("1.0", "end-1c") == "Looking for a new job."
    click(page.body, "Save")
    assert app.ctl.section_overview(cid)["overview"] == "Looking for a new job."
