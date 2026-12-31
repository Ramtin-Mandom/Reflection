"""Second Take entry, isolation and return with disposable data and a fake main."""
from dataclasses import replace

import pytest

from app import second_take as st, workflows
from app.controller import Controller
from app.domain import Feeling
from fakes import MAIN, FakeProvider, settle
from test_desktop_v2 import window  # noqa: F401


class TemporaryMain(FakeProvider):
    def send(self, *, temporary=False, **kw):
        if not temporary:
            return super().send(**kw)
        from app.providers import RemoteResult
        assert kw["create"] and kw["conversation_id"] is None and not kw["web_search"]
        self.calls.append({"temporary": True, **kw})
        return RemoteResult(self.answer(kw["prompt"], kw["schema"]), "temporary")


@pytest.fixture
def practice_env(tmp_path):
    main = TemporaryMain()
    ctl = Controller(str(tmp_path), adapters=lambda _: main)
    ctl.set_profile("main", MAIN, "high")
    ctl.set_route("remote")
    ctl.set_settings(feeling=Feeling.LOST)
    yield ctl, main
    ctl.shutdown()


def actor(text, *, feedback="", sources=()):
    return {"text": text, "state": [], "feedback": feedback, "sources": list(sources)}


def send(ctl, main, task, reply, message=""):
    main.replies.append(reply)
    req = ctl.prepare_practice(task, message)
    ctl.approve_practice(req)
    settle(ctl)
    assert not ctl.practice.error
    return req


def test_practice_and_temporary_followup_leave_saved_chat_untouched(practice_env, tmp_path):
    ctl, main = practice_env
    ctl.write_journal("Ordinary draft and real history")
    snapshot = list(ctl.store.iterdump())
    p = ctl.open_practice(st.Scene(situation="SceneMarker", objective="Explain the delay"), from_chat=True)
    send(ctl, main, "opening", actor("When did you know?"))
    first = p.active
    send(ctl, main, "actor", actor("Can you be more specific?"), "ExclusiveFactTuesday")
    ctl.pause_practice()
    send(ctl, main, "hint", {"text": "CoachMarker"})
    ctl.rewind_practice(first)
    req = send(ctl, main, "actor", actor("Which part first?"), "Ask about priority")
    assert "ExclusiveFactTuesday" not in req.prompt and "CoachMarker" not in req.prompt
    assert len(p.heads) == 2
    ctl.finish_practice()
    send(ctl, main, "evaluation", {"text": "You asked about priority.", "takeaway": "PracticeMarker"})
    assert not p.nodes
    ctl.return_practice(p.takeaway)
    item, = ctl.practice_results_here()
    main.replies.append({"text": "FollowupMarker"})
    req = ctl.prepare_practice_followup(item, "How can I ask?")
    assert "PracticeMarker" in req.prompt and "Ordinary draft" not in req.prompt and "SceneMarker" not in req.prompt
    ctl.approve_practice_followup(item, req)
    settle(ctl)
    assert item.consumed and item.answer == "FollowupMarker"
    assert not main.conversations and all(c["temporary"] for c in main.calls)
    assert list(ctl.store.iterdump()) == snapshot
    ctl.export(str(tmp_path / "practice-export.json"), "json")
    assert "PracticeMarker" not in (tmp_path / "practice-export.json").read_text(encoding="utf-8")
    ctl.end_session()
    assert not ctl.practice_results


def test_mirror_decline_and_stale_callback(practice_env):
    ctl, main = practice_env
    p = ctl.open_practice(st.Scene(mode=st.MODES[-1], objective="Explore a choice", situation="Switch projects"),
                          from_chat=True)
    with pytest.raises(ValueError, match="two sentences"):
        ctl.prepare_practice("opening")
    ctl.edit_practice(replace(p.scene, knowledge="I enjoy new ideas. I want to finish something."))
    req = ctl.prepare_practice("opening")
    assert not main.calls
    ctl.pause_practice()
    with pytest.raises(ValueError, match="preview"):
        ctl.approve_practice(req)
    send(ctl, main, "opening", actor("What's changed?"))
    main.replies.append(actor("Invented source", sources=["S200"]))
    req = ctl.prepare_practice("actor", "It's more interesting.")
    ctl.approve_practice(req)
    settle(ctl)
    assert p.error and len(p.nodes) == 1
    ctl.new_session()
    assert ctl.practice is p and p.status == "paused"
    with pytest.raises(ValueError, match="no practice"):
        ctl.prepare_practice("actor", "Wrong chat")


def test_mirror_excludes_linked_notes_and_rechecks_before_send(practice_env):
    ctl, main = practice_env
    work = ctl.create_context("Synthetic practice context", "")
    locked = ctl.create_context("Synthetic excluded context", "")
    ctl.select_context(work)
    ctl.exclude_here(locked)
    one = ctl.add_observation([work], "I want one finished project.")
    ctl.add_observation([work, locked], "ExcludedMarker")
    ctl.open_practice(st.Scene(mode=st.MODES[-1], objective="Explore a choice", situation="Switch projects"),
                      from_chat=True)
    sources = ctl.practice_sources()
    assert all("ExcludedMarker" not in s.text for s in sources)
    source = next(s for s in sources if s.key == one)
    ctl.set_practice_sources([source])
    req = ctl.prepare_practice("opening")
    assert source.text in req.prompt
    ctl.exclude_here(work)
    ctl.unselect_context(work)
    with pytest.raises(ValueError, match="preview"):
        ctl.approve_practice(req)
    assert not main.calls


def test_regular_provider_thread_resumes_after_practice(practice_env):
    ctl, main = practice_env

    def ordinary(message):
        ctl.prepare_remote(message)
        settle(ctl)
        if ctl.prepared_request():
            ctl.approve_remote()
            settle(ctl)

    ordinary("A synthetic meeting is tomorrow.")
    before = ctl.session()["provider_conversation"]
    assert before and not ctl.pending
    ctl.open_practice(st.Scene(situation="TemporaryMarker", objective="Ask about the timeline"), from_chat=True)
    send(ctl, main, "opening", actor("When would you start?"))
    ctl.leave_practice()
    ordinary("I want to talk about my ordinary work.")
    assert ctl.session()["provider_conversation"] == before
    assert main.calls[-1]["cid"] == before and main.calls[-1]["create"] is False
    assert all("TemporaryMarker" not in prompt for prompt in main.conversations[before])


def test_versioned_practice_decision_and_single_display(practice_env):
    ctl, _ = practice_env
    ctl.set_pref("practice_offers", "1")
    ctl.write_journal("I wish I had explained the delay at the team meeting.")
    sid = ctl.current.id
    from app import experiment_repo, sessions_repo
    tid = sessions_repo.add_turn(ctl.store, sid, "assistant", "That sounds difficult.",
                                 ctl.current.settings.to_json(), "reply", route="remote")
    data = {"workflow": {"action": "second_take.practice", "question": "Explain the delay",
                         "activity": "A team meeting", "why": "", "prediction": "", "effort": ""}}
    assert workflows.read(data) is None
    decision = workflows.read(data, workflows.PRACTICE_VERSION)
    assert decision["workflow"] == "second_take"
    ctl.consider_practice_offer(sid, tid, ctl.turns()[0]["text"], decision)
    card, = ctl.practice_offers_here()
    assert ctl.display_practice_offer(card) and ctl.display_practice_offer(card)
    assert len(experiment_repo.displays(ctl.store)) == 1
    assert ctl.decide_practice_offer(card["id"], "accept").objective == "Explain the delay"
    with pytest.raises(ValueError, match="no longer"):
        ctl.decide_practice_offer(card["id"], "accept")


def test_desktop_practice_returns_to_same_draft_and_keeps_result_in_memory(window):
    ctl, conv = window.ctl, window.conversation
    ctl.write_journal("Real history")
    conv.refresh()
    conv._set_input("A draft I was editing")
    conv.input.mark_set("insert", "1.4")
    conv.input.tag_add("sel", "1.2", "1.7")
    window.show_page("second_take", from_chat=True,
                     scene=st.Scene(situation="Fictional review", objective="Explain a delay"))
    assert window.page_name == "second_take"
    page = window.pages["second_take"]
    ctl.start_local_practice("Negotiate a deadline")
    ctl.local_practice_response("What is the priority?")
    page.finish()
    window.finish_practice_page("Ask for a priority")
    assert window.page_name == "conversation"
    assert conv.input.get("1.0", "end-1c") == "A draft I was editing"
    assert str(conv.input.index("insert")) == "1.4"
    assert tuple(map(str, conv.input.tag_ranges("sel"))) == ("1.2", "1.7")
    assert ctl.practice_results_here()[0].text == "Ask for a priority"
    assert not ctl.visit_results


def test_desktop_typed_acceptance_opens_once_and_compact_can_resume(window):
    ctl, conv = window.ctl, window.conversation
    ctl.set_pref("practice_offers", "1")
    ctl.write_journal("I wish I had explained the delay at the team meeting.")
    from app import sessions_repo
    tid = sessions_repo.add_turn(ctl.store, ctl.current.id, "assistant", "That sounds difficult.",
                                 ctl.current.settings.to_json(), "reply", route="remote")
    ctl.consider_practice_offer(ctl.current.id, tid, ctl.turns()[0]["text"],
                                {"question": "Explain the delay", "activity": "Team meeting"})
    conv.refresh()
    assert len(ctl.practice_offers_here()) == 1
    conv._set_input("Yes")
    conv.send_or_stop()
    assert window.page_name == "second_take"
    p = ctl.practice
    assert p.scene.objective == "Explain the delay" and not ctl.practice_offers_here()
    assert len(ctl.turns()) == 2
    window.set_mode("compact")
    assert window.page_name == "conversation" and ctl.practice is p
    window.set_mode("standard")
    assert window.page_name == "second_take" and ctl.practice is p
    window.finish_practice_page()
    assert window.page_name == "conversation" and not ctl.practice


def test_practice_returns_only_to_the_parent_pattern_page(window):
    ctl = window.ctl
    ctl.write_journal("Synthetic chat")
    window.show_page("patterns")
    parent = ctl.visit
    window.show_page("second_take", from_pattern=True,
                     scene=st.Scene(mode=st.MODES[3], objective="Try a different response"))
    ctl.finish_practice()
    window.finish_practice_page("What would I notice if I paused first?")
    assert window.page_name == "patterns" and ctl.visit is parent
    assert window.pages["patterns"].practice_note is not None
    assert not ctl.practice_results and not ctl.visit_results
    window.back_to_conversation()
    assert window.pages["patterns"].practice_note is None
