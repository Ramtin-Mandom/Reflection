"""Desktop-specific regressions for the shared transcript and window modes."""
import tkinter as tk

import pytest

from app import proposals, sessions_repo
from app.controller import Controller
from app.ui.app_window import AppWindow
from app.ui.layout import resize_destination


@pytest.mark.parametrize("width,standard,compact", [
    (639, "compact", "compact"), (640, "compact", "compact"), (641, "standard", "compact"),
    (759, "standard", "compact"), (760, "standard", "standard"), (761, "standard", "standard"),
])
def test_resize_thresholds(width, standard, compact):
    assert resize_destination("standard", width) == standard
    assert resize_destination("compact", width) == compact
    assert resize_destination("standard", width, automatic=False) == "standard"
    assert resize_destination("fullscreen", width) == "fullscreen"


@pytest.fixture
def window(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(f"no Tk display: {error}")
    ctl = Controller(str(tmp_path))
    app = AppWindow(root, ctl)
    root.update()
    yield app
    app.resize.close()
    ctl.shutdown()
    root.destroy()


def test_dismiss_one_card_keeps_the_reading_line_other_card_and_selected_draft(window, monkeypatch):
    ctl, conv, root = window.ctl, window.conversation, window.root
    ctl.write_journal("Today")
    sid = ctl.current.id
    conn = ctl.conn_for(sid)
    for i in range(100):
        sessions_repo.add_turn(conn, sid, "assistant",
                               f"Example paragraph {i}. " + "I practiced one question today. " * 3,
                               ctl.current.settings.to_json(), "reply")
    first, second = ctl.turns()[45:47]
    for turn in (first, second):
        proposals.save_chat_proposals(conn, sid, turn["id"],
                                      [{"kind": "goal_new", "payload": {"title": "Practice", "milestones": []}}])
    report = ctl.chat_proposals()
    first_card, second_card = (next(p["id"] for p in report if p["turn_id"] == t["id"]) for t in (first, second))
    conv.refresh()
    root.update()
    text = conv.text
    text.yview(text.tag_ranges(f"t-{second['id']}")[0])
    root.update()
    before = text.get("@0,0", "@0,0 lineend")
    pixel = text.dlineinfo("@0,0")[1]
    nearby_widget = conv._segments["card", second_card][3][0]
    conv.input.insert("1.0", "Next draft")
    conv.input.tag_add("sel", "1.0", "1.4")
    conv.input.mark_set("insert", "1.4")

    def fail(_pid):
        raise ValueError("Synthetic failure")

    with monkeypatch.context() as patch:
        patch.setattr(ctl, "dismiss_proposal", fail)
        conv._dismiss(first_card)
        assert ("card", first_card) in conv._segments

    conv._dismiss(first_card)
    root.update()

    assert ("card", first_card) not in conv._segments
    assert conv._segments["card", second_card][3][0] is nearby_widget and nearby_widget.winfo_exists()
    assert text.get("@0,0", "@0,0 lineend") == before
    assert text.dlineinfo("@0,0")[1] == pixel
    assert conv.input.get("1.0", "end-1c") == "Next draft"
    assert tuple(map(str, conv.input.tag_ranges("sel"))) == ("1.0", "1.4")
    assert conv.input.index("insert") == "1.4"


def test_window_modes_retain_input_and_resume_the_original_page(window):
    app, root, conv = window, window.root, window.conversation
    conv.input.insert("1.0", "Keep this draft")
    conv.input.tag_add("sel", "1.0", "1.4")
    app.show_page("mental")
    mental = app.pages["mental"]
    mental.words.insert("1.0", "Unfinished check-in")
    app.set_mode("compact")
    root.update()
    assert app.mode == "compact" and app.page_name == "conversation"
    assert not app.sessions.frame.winfo_ismapped() and not app.progress_panel.frame.winfo_ismapped()
    assert conv.input.get("1.0", "end-1c") == "Keep this draft"
    assert tuple(map(str, conv.input.tag_ranges("sel"))) == ("1.0", "1.4")
    app.resume_standard()
    assert app.page_name == "mental" and mental.words.get("1.0", "end-1c") == "Unfinished check-in"
    app.toggle_fullscreen()
    assert app.mode == "fullscreen"
    app.toggle_fullscreen()
    assert app.mode == "standard" and app.page_name == "mental"


def test_compact_keeps_writing_actions_reachable_at_double_text_size(window):
    app, conv = window, window.conversation
    app.set_mode("compact")
    app.set_text_scale(200)
    app.root.update()
    for widget in (conv.options_btn, conv.compact_route, conv.feeling_btn, conv.ctx_btn,
                   conv.writing_btn, conv.mic_btn, conv.help_btn, conv.send_btn):
        assert widget.winfo_ismapped()
        assert widget.winfo_width() >= widget.winfo_reqwidth()
        assert widget.winfo_rootx() + widget.winfo_width() <= app.root.winfo_rootx() + app.root.winfo_width()
    app.root.geometry(f"{app.theme.s(360)}x{app.theme.s(520)}")
    app.root.update()
    assert app.mode == "compact" and conv._tight_compact
    assert conv.input.winfo_ismapped() and conv.send_btn.winfo_ismapped() and conv.help_btn.winfo_ismapped()
    assert not conv.ctx_btn.winfo_ismapped()
    conv._build_options_menu()
    assert any(conv.options_menu.type(i) == "cascade"
               and conv.options_menu.entrycget(i, "label") == conv.ctx_btn.cget("text")
               for i in range(conv.options_menu.index("end") + 1))
