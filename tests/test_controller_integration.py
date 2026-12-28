"""Controller across its boundaries: temporary on-disk storage, the background worker and a fake provider for the main
agent. Synthetic conversations only. End session has its own tests (test_session_flow.py)."""
import json
import threading
import time

import pytest

from app import approaches, providers
from app.controller import Controller
from app.domain import Depth, Feeling
from fakes import FakeProvider, say, settle, use_agents

pytestmark = pytest.mark.integration


def make(path, events=None):
    main = FakeProvider()
    ctl = Controller(str(path), listener=(events.append if events is not None else None) or (lambda e: None),
                     adapters=lambda pid: main)
    use_agents(ctl, sub=False)
    return ctl, main


@pytest.fixture
def env(tmp_path):
    events = []
    ctl, main = make(tmp_path, events)
    yield ctl, main, events
    ctl.shutdown()


def test_draft_row_created_and_removed(env):
    ctl, _, _ = env
    assert ctl.list_sessions() == []
    assert ctl.set_draft("half a thought") is True
    assert len(ctl.list_sessions()) == 1
    assert ctl.set_draft("   ") is True
    assert ctl.list_sessions() == []


def test_starts_without_any_agent_and_can_still_write(tmp_path):
    ctl = Controller(str(tmp_path), adapters=lambda pid: pytest.fail("no provider may be started"))
    try:
        assert not ctl.session_provider_id() and "main agent" in ctl.remote_block_reason()
        ctl.write_journal("Some days I want to die.")                     # the caller shows Help; nothing is sent
        settle(ctl)
        assert ctl.current.route == "local" and [t["role"] for t in ctl.turns()] == ["journal"]
        with pytest.raises(ValueError):
            ctl.set_route("remote")
    finally:
        ctl.shutdown()


def test_no_runtime_path_to_a_local_model():
    """The removed local model stays removed: no module, no client and no address of a local model service."""
    import os
    import app
    root = os.path.dirname(app.__file__)
    for folder, _, names in os.walk(root):
        for name in names:
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    text = f.read().lower()
                assert "ollama" not in text and "11434" not in text, name


def test_feeling_required_before_first_reply(env):
    ctl, main, _ = env
    ctl.set_route("remote")
    with pytest.raises(ValueError, match="feeling"):
        ctl.prepare_remote("Hello")
    assert ctl.write_journal("I can still write") is not None and main.calls == []


def test_send_reply_round_trip(env):
    ctl, main, events = env
    ctl.set_settings(feeling=Feeling.TIRED, depth=Depth.DEEP)
    r = say(ctl, "I keep putting off my practice sheet.")
    turns = ctl.turns()
    assert [t["role"] for t in turns] == ["user", "assistant"]
    assert turns[0]["delivery"] == "answered" and turns[1]["delivery"] == "reply"
    assert json.loads(turns[0]["settings_json"]) == {"feeling": "tired", "depth": "deep", "approach": "person_centered"}
    assert events[-1].kind == "reply" and r["danger"] is False
    assert "one or two short sentences" in main.calls[-1]["prompt"]


def test_failed_reply_keeps_words_and_retry_works(env):
    ctl, main, events = env
    ctl.set_settings(feeling=Feeling.LOST)
    main.replies = [providers.ProviderError("unavailable", "not installed")]
    r = say(ctl, "Where do I start?")
    assert ctl.turns()[0]["delivery"] == "unanswered"
    assert ctl.turns()[0]["text"] == "Where do I start?"
    assert events[-1].kind == "reply_failed"
    ctl.retry(r["turn_id"])
    settle(ctl)
    assert [t["role"] for t in ctl.turns()] == ["user", "assistant"]


def test_an_unanswered_turn_from_the_local_model_is_not_sent_elsewhere(env):
    ctl, main, _ = env
    ctl.set_settings(feeling=Feeling.LOST)
    ctl.write_journal("Where do I start?")
    tid = ctl.turns()[0]["id"]
    with ctl.store:
        ctl.store.execute("UPDATE turns SET role = 'user', delivery = 'unanswered' WHERE id = ?", (tid,))
    with pytest.raises(ValueError):
        ctl.retry(tid)
    settle(ctl)
    assert main.calls == []


def test_unsafe_medical_reply_is_replaced(env):
    ctl, main, _ = env
    ctl.set_settings(feeling=Feeling.READY)
    main.replies = [{"answer": "You could try 50 mg of melatonin.", "dot": "", "proposals": []}]
    say(ctl, "How much melatonin should I take?")
    reply = ctl.turns()[-1]["text"]
    assert "mg" not in reply and "pharmacist" in reply
    assert "pharmacist" in main.calls[-1]["system"]


def test_danger_cue_is_flagged_before_anything_is_sent(env):
    ctl, main, _ = env
    ctl.set_settings(feeling=Feeling.DEPRESSED)
    ctl.set_route("remote")
    ctl.prepare_remote("Some days I want to die.")
    settle(ctl)
    assert main.calls == [] and "immediate danger" in ctl.prepared_request().render()
    assert ctl.approve_remote()["danger"] is True


def test_export_backup_and_restore(env, tmp_path):
    ctl, _, _ = env
    ctl.add_goal("Sleep earlier", [ctl.create_context("Health")])
    ctl.set_settings(feeling=Feeling.READY)
    ctl.write_journal("Synthetic note")
    ctl.export(str(tmp_path / "out.json"), "json")
    ctl.export(str(tmp_path / "out.md"), "md")
    data = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert data["goals"][0]["text"] == "Sleep earlier"
    assert "Synthetic note" in (tmp_path / "out.md").read_text(encoding="utf-8")
    ctl.backup(str(tmp_path / "backup.db"))
    ctl.add_goal("Added after backup", [ctl.create_context("Later")])
    staged, problems = ctl.stage_restore(str(tmp_path / "backup.db"))
    assert problems == []
    ctl.apply_restore(staged)
    assert [g["text"] for g in ctl.goals()] == ["Sleep earlier"]


def test_restore_rejects_a_non_database(env, tmp_path):
    ctl, _, _ = env
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database at all" * 100)
    _, problems = ctl.stage_restore(str(bad))
    assert problems


# ---------------------------------------------------------------- guided reflection approaches
def sent_in(call):
    return call["prompt"]


def instruction(approach_id):
    return approaches.resolve(approach_id).instruction


def test_settings_default_persists_and_new_sessions_inherit_it(tmp_path):
    ctl, _ = make(tmp_path)
    ctl.set_default_approach("act")
    ctl.shutdown()

    ctl, main = make(tmp_path)              # app restart
    try:
        assert ctl.default_approach() == "act"
        ctl.new_session()
        ctl.set_settings(feeling=Feeling.READY)
        say(ctl, "I want to get back to practising.")
        assert instruction("act") in sent_in(main.calls[-1])
        assert ctl.session()["approach"] == "act"
        assert json.loads(ctl.turns()[0]["settings_json"])["approach"] == "act"
    finally:
        ctl.shutdown()


def test_resumed_session_keeps_its_saved_approach(env):
    ctl, main, _ = env
    ctl.set_default_approach("cbt")
    ctl.new_session()
    ctl.set_settings(feeling=Feeling.LOST)
    say(ctl, "I keep thinking I will fail the test.")
    sid = ctl.current.id
    ctl.set_default_approach("existential")
    ctl.new_session()
    ctl.open_session(sid)
    say(ctl, "It came up again this morning.")
    assert instruction("cbt") in sent_in(main.calls[-1])
    assert instruction("existential") not in sent_in(main.calls[-1])


def test_override_changes_the_outbound_prompt_for_that_session_only(env):
    ctl, main, _ = env
    ctl.set_settings(feeling=Feeling.SAD)
    say(ctl, "My friend has not answered in days.")
    first = ctl.current.id
    assert instruction("person_centered") in sent_in(main.calls[-1])

    ctl.set_settings(approach="psychodynamic_informed")
    say(ctl, "This happens with a lot of people.")
    assert instruction("psychodynamic_informed") in sent_in(main.calls[-1])
    assert instruction("person_centered") not in sent_in(main.calls[-1])

    ctl.new_session()                       # another session still uses the default
    ctl.set_settings(feeling=Feeling.SAD)
    say(ctl, "A different evening.")
    assert instruction("person_centered") in sent_in(main.calls[-1])
    assert ctl.session(first)["approach"] == "psychodynamic_informed"
    assert ctl.default_approach() == "person_centered"


def test_change_during_a_reply_applies_to_the_next_send(env):
    ctl, main, _ = env
    ctl.set_settings(feeling=Feeling.TIRED, depth=Depth.DEEP, approach="cbt")
    main.block = threading.Event()
    ctl.set_route("remote")
    ctl.prepare_remote("I told myself I always mess this up.")
    settle(ctl)
    ctl.approve_remote()
    time.sleep(0.05)
    ctl.set_settings(approach="solution_focused")    # user switches while the reply is being prepared
    main.block.set()
    settle(ctl)
    main.block = None
    assert instruction("cbt") in sent_in(main.calls[0])
    assert json.loads(ctl.turns()[0]["settings_json"])["approach"] == "cbt"

    say(ctl, "Yesterday was a bit better, actually.")
    system = sent_in(main.calls[-1])
    assert instruction("solution_focused") in system and instruction("cbt") not in system
    assert "one or two short sentences" in system and "Depth: deep" in system
