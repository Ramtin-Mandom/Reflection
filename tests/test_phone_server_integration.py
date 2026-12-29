"""Phone access across its boundaries: real HTTP on loopback, the login account and tokens, the bridge to the
UI thread (played here by a loop thread), the controller with temporary storage and fake providers.
Synthetic conversations and credentials only."""
import gc
import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from app import providers, safety
from app.controller import Controller
from app.domain import Feeling
from app.phone_api import PhoneApi
from app.phone_auth import LoginThrottle, PhoneAccount
from app.phone_server import Bridge, PhoneServer
from app.secret_store import MemoryStore
from fakes import SUB, FakeProvider, Helper, adapters, observe, seen, summary, use_agents

pytestmark = pytest.mark.integration

PASSWORD = "correct horse battery"


class Main(FakeProvider):
    def answer(self, prompt, schema):
        reply = self.replies.pop(0) if self.replies else "What part feels hardest today?"
        return {"answer": reply, "dot": "", "proposals": []} if isinstance(reply, str) else reply


class Phone:
    """A minimal client, like the Android app."""

    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.token = None

    def call(self, method, path, body=None, token=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        tok = token if token is not None else self.token
        if tok:
            req.add_header("Authorization", f"Bearer {tok}")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"{}"), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), dict(e.headers)

    def login(self, username="me", password=PASSWORD):
        status, body, _ = self.call("POST", "/api/login", {"username": username, "password": password}, token="")
        if status == 200:
            self.token = body["token"]
        return status, body

    def say(self, sid, text, **body):
        """One message and its reply, approving the request on the phone when the PC asks for that."""
        status, out, _ = self.call("POST", f"/api/sessions/{sid}/messages", {"text": text, "route": "remote", **body})
        assert status == 200, out
        sid = out["session_id"]
        end = time.time() + 5
        while time.time() < end:
            view = self.call("GET", f"/api/sessions/{sid}")[1]
            if view["remote"]["state"] == "review":
                assert self.call("POST", f"/api/sessions/{sid}/approve", {})[0] == 200
            elif not view["busy"] and view["turns"] and view["turns"][-1]["role"] == "assistant":
                return sid
            time.sleep(0.01)
        raise AssertionError("no reply")

    def wait_for(self, sid, done, timeout=5):
        end = time.time() + timeout
        version = None
        while time.time() < end:
            q = f"?wait=2&since={version}" if version is not None else ""
            status, view, _ = self.call("GET", f"/api/sessions/{sid}{q}")
            assert status == 200
            if done(view):
                return view
            version = view["version"]
        raise AssertionError("the session did not reach the expected state")


@pytest.fixture
def world(tmp_path):
    runner, helper = Main(), Helper()
    ctl = Controller(str(tmp_path), secrets=MemoryStore(), adapters=adapters(runner, helper))
    use_agents(ctl, sub=False)
    ctl.helper = helper
    bridge = Bridge()
    api = PhoneApi(ctl)
    ctl.listener = lambda e: (api.on_event(e), bridge.changed())
    account = PhoneAccount(MemoryStore(), iterations=1000)
    account.set("me", PASSWORD)
    server = PhoneServer(api, bridge, account, host="127.0.0.1", port=0,
                         throttle=LoginThrottle(per_address=3, overall=50, window=600))
    server.start()
    stop = threading.Event()

    def ui_thread():
        while not stop.is_set():
            bridge.drain()
            ctl.jobs.drain()
            time.sleep(0.005)

    ui = threading.Thread(target=ui_thread, daemon=True)
    ui.start()
    phone = Phone(server.port)
    phone.on_ui = lambda fn: bridge.call(fn)        # controller calls from the test run on the "UI thread"
    yield phone, ctl, runner, server
    server.stop()
    stop.set()
    ui.join(2)
    ctl.shutdown()


def saved_session(phone, ctl, text="I opened the practice sheet today."):
    """A saved session with one answered turn, made on the PC side."""
    def start():
        ctl.new_session("saved")
        ctl.set_settings(feeling=Feeling.READY)
        ctl.set_route("remote")
        ctl.prepare_remote(text)
        return ctl.current

    current = phone.on_ui(start)
    end = time.time() + 5
    while phone.on_ui(lambda: ctl.preparing is not None) and time.time() < end:
        time.sleep(0.01)
    phone.on_ui(ctl.approve_remote)
    while phone.on_ui(lambda: ctl.pending is not None) and time.time() < end:
        time.sleep(0.01)
    return current.id


def test_everything_needs_a_valid_login(world):
    phone, _, _, _ = world
    assert phone.call("GET", "/api/sessions")[0] == 401
    assert phone.call("GET", "/api/sessions", token="made-up")[0] == 401
    assert phone.login(password="wrong password")[0] == 401
    assert phone.login(username="someone")[0] == 401
    status, body = phone.login()
    assert status == 200 and body["username"] == "me" and body["expires_in"] > 0
    assert phone.call("GET", "/api/sessions")[0] == 200
    assert phone.call("POST", "/api/logout", {})[0] == 200
    assert phone.call("GET", "/api/sessions")[0] == 401


def test_repeated_wrong_passwords_are_throttled(world):
    phone, _, _, _ = world
    for _ in range(3):
        assert phone.login(password="wrong password")[0] == 401
    status, body, headers = phone.call("POST", "/api/login", {"username": "me", "password": PASSWORD}, token="")
    assert status == 429 and int(headers["Retry-After"]) > 0


def test_stopping_the_server_ends_logins(world):
    phone, _, _, server = world
    phone.login()
    server.stop()
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(phone.base + "/api/sessions", timeout=2)


def test_lists_saved_sessions_by_name_and_brings_one(world):
    phone, ctl, runner, _ = world
    sid = saved_session(phone, ctl)
    phone.on_ui(lambda: (ctl.new_session("session_only"), ctl.set_settings(feeling=Feeling.SAD),
                         ctl.write_journal("Only in memory")))
    phone.login()
    status, body, headers = phone.call("GET", "/api/sessions")
    assert status == 200 and headers["Cache-Control"] == "no-store"
    assert [s["id"] for s in body["sessions"]] == [sid]          # session-only chats stay on the PC
    assert set(body["sessions"][0]) >= {"id", "title", "state", "updated_utc"}
    status, view, _ = phone.call("GET", f"/api/sessions/{sid}")
    assert status == 200
    assert [(t["role"], t["text"]) for t in view["turns"]] == [
        ("user", "I opened the practice sheet today."), ("assistant", "What part feels hardest today?")]
    assert view["session"]["feeling"] == "ready" and view["busy"] is False
    assert phone.call("GET", "/api/sessions/no-such-id")[0] == 404


def test_talking_in_a_brought_session_saves_on_the_pc(world):
    phone, ctl, runner, _ = world
    sid = saved_session(phone, ctl)
    phone.on_ui(lambda: ctl.new_session("saved"))  # the PC is on another (empty) session
    phone.login()
    runner.replies = ["Which question is next?"]
    status, body, _ = phone.call("POST", f"/api/sessions/{sid}/messages", {"text": "  I did the first question.  "})
    assert status == 200 and body["session_id"] == sid and body["danger"] is False
    view = phone.wait_for(sid, lambda v: not v["busy"] and len(v["turns"]) == 4)
    assert view["turns"][-2]["text"] == "I did the first question."
    assert view["turns"][-1]["text"] == "Which question is next?"
    assert ctl.current.id == sid                   # the PC window follows the phone
    assert [t["text"] for t in ctl.turns(sid)][-1] == "Which question is next?"


def test_new_session_from_the_phone_is_saved(world):
    phone, ctl, _, _ = world
    phone.login()
    status, body, _ = phone.call("POST", "/api/sessions/new/messages", {"text": "Hello", "route": "remote"})
    assert status == 400 and "feeling" in body["error"]
    status, body, _ = phone.call("POST", "/api/sessions/new/messages",
                                 {"text": "Some days I want to die.", "feeling": "depressed", "depth": "light",
                                  "route": "remote"})
    assert status == 200 and body["danger"] is True
    sid = body["session_id"]
    phone.wait_for(sid, lambda v: v["remote"]["state"] == "review")
    assert phone.call("POST", f"/api/sessions/{sid}/approve", {})[1]["danger"] is True
    phone.wait_for(sid, lambda v: not v["busy"] and len(v["turns"]) == 2)
    s = ctl.session(sid)
    assert s["persistence"] == "saved" and s["feeling"] == "depressed" and s["depth"] == "light"


@pytest.mark.parametrize("body", [{"text": ""}, {"text": "   "}, {"text": 5}, {"text": "x" * 8001},
                                  {"text": "Hi", "feeling": "angry"}, {"text": "Hi", "depth": "bottomless"}])
def test_bad_messages_are_refused(world, body):
    phone, ctl, runner, _ = world
    sid = saved_session(phone, ctl)
    phone.login()
    assert phone.call("POST", f"/api/sessions/{sid}/messages", body)[0] == 400


def test_bad_requests(world):
    phone, ctl, runner, server = world
    phone.login()
    req = urllib.request.Request(phone.base + "/api/sessions/new/messages", data=b"{not json", method="POST",
                                 headers={"Authorization": f"Bearer {phone.token}"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)
    assert e.value.code == 400
    big = urllib.request.Request(phone.base + "/api/sessions/new/messages", data=b"x" * 70000, method="POST",
                                 headers={"Authorization": f"Bearer {phone.token}"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(big, timeout=5)
    assert e.value.code == 413
    assert phone.call("GET", "/api/nothing-here")[0] == 404
    assert phone.call("DELETE", "/api/sessions")[0] in (404, 405, 501)


def test_second_message_while_a_reply_is_prepared_conflicts(world):
    phone, ctl, runner, _ = world
    sid = saved_session(phone, ctl)
    phone.login()
    runner.block = threading.Event()
    assert phone.call("POST", f"/api/sessions/{sid}/messages", {"text": "One"})[0] == 200
    status, body, _ = phone.call("POST", f"/api/sessions/{sid}/messages", {"text": "Two"})
    assert status == 409 and body["error"]
    view = phone.call("GET", f"/api/sessions/{sid}")[1]
    assert view["busy"] is True
    assert phone.call("POST", f"/api/sessions/{sid}/stop", {})[0] == 200
    runner.block.set()
    view = phone.wait_for(sid, lambda v: not v["busy"])
    assert view["turns"][-1]["delivery"] == "stopped"


def on_pc(phone, ctl, sid, **found):
    """The user's part on the PC after End session on the phone: review what the sub-agent reads and allow it."""
    ctl.helper.found = found
    phone.on_ui(lambda: ctl.approve_processing(sid, {"summary", "observations"}, compare=False))


def test_end_session_from_the_phone_waits_for_the_review_on_the_pc(world):
    phone, ctl, runner, _ = world
    phone.on_ui(lambda: ctl.set_profile("sub", SUB, "low"))
    study = phone.on_ui(lambda: ctl.create_context("Study", "Second year."))
    sid = saved_session(phone, ctl)
    phone.on_ui(lambda: ctl.new_session("saved"))
    phone.login()
    assert phone.call("POST", f"/api/sessions/{sid}/end", {})[0] == 200
    view = phone.call("GET", f"/api/sessions/{sid}")[1]
    assert view["session"]["state"] == "ended" and view["review"] == "waiting" and view["commit"] is None
    status, body, _ = phone.call("POST", f"/api/sessions/{sid}/end", {})          # "Try again" on the phone
    assert status == 409 and "on the PC" in body["error"]
    assert ctl.helper.calls == []                                                 # nothing was sent from the phone
    assert "Study" not in "".join(j.text for j in ctl.processing_for(sid).jobs)   # no section was selected in this session
    phone.on_ui(lambda: ctl.choose_sections(sid, [study]))
    on_pc(phone, ctl, sid, summary=summary("You talked about the practice sheet."),
          observations=observe(seen("I opened the practice sheet today.", "Study")))
    view = phone.wait_for(sid, lambda v: v["session"]["state"] == "reviewed")
    assert view["commit"] == {"summary": "You talked about the practice sheet.", "contexts": ["Study"], "notes": 0,
                              "milestones": 0, "undone": False}
    assert phone.call("POST", f"/api/sessions/{sid}/messages", {"text": "One more thing"})[0] == 400
    assert phone.call("POST", f"/api/sessions/{sid}/end", {})[0] == 400
    assert phone.call("POST", f"/api/sessions/{sid}/continue", {})[0] == 200
    assert ctl.session(sid)["state"] == "open"
    assert len(phone.on_ui(lambda: ctl.section_history(study))) == 2


def test_a_session_without_a_sub_agent_is_finished_on_the_pc(world):
    phone, ctl, runner, _ = world
    sid = saved_session(phone, ctl)
    phone.login()
    assert phone.call("POST", f"/api/sessions/{sid}/end", {})[0] == 200
    view = phone.wait_for(sid, lambda v: v["review"] == "failed")
    assert view["session"]["state"] == "ended"
    phone.on_ui(lambda: ctl.write_summary_myself(sid, "Written on the PC."))
    view = phone.wait_for(sid, lambda v: v["session"]["state"] == "reviewed")
    assert view["commit"]["summary"] == "Written on the PC." and view["review"] is None


# ---------------------------------------------------------------- phones that still ask for the model on the PC

def test_a_local_request_is_refused_before_anything_changes(world):
    phone, ctl, runner, _ = world
    phone.login()
    before = phone.on_ui(lambda: ctl.current.id)
    for body in ({"text": "Hi", "feeling": "sad"}, {"text": "Hi", "feeling": "sad", "route": "local"},
                 {"text": "Hi", "mode": "yapping"}):
        status, out, _ = phone.call("POST", "/api/sessions/new/messages", body)
        assert status == 400 and "nothing was sent" in out["error"] and "Remote" in out["error"]
        assert safety.HELP_TEXT not in out["error"]
    status, out, _ = phone.call("POST", "/api/sessions/new/messages", {"text": "I want to die.", "feeling": "sad"})
    assert status == 400 and safety.HELP_TEXT in out["error"]                     # Help still arrives
    assert phone.call("GET", "/api/sessions")[1]["sessions"] == [] and runner.calls == []
    assert phone.on_ui(lambda: ctl.current.id) == before


def test_an_earlier_local_session_never_becomes_remote_by_itself(world):
    phone, ctl, runner, _ = world
    sid = phone.on_ui(lambda: (ctl.set_settings(feeling=Feeling.READY), ctl.write_journal("Private note."),
                               ctl.current.id))[2]
    phone.login()
    assert phone.call("POST", f"/api/sessions/{sid}/messages", {"text": "More"})[0] == 400
    assert phone.call("GET", f"/api/sessions/{sid}")[1]["session"]["route"] == "local"
    assert runner.calls == [] and len(ctl.turns(sid)) == 1
    phone.say(sid, "More")                                                        # after choosing Remote and approving
    assert len(runner.calls) == 1 and ctl.session(sid)["route"] == "remote"


def test_long_poll_returns_on_change(world):
    phone, ctl, runner, _ = world
    sid = saved_session(phone, ctl)
    phone.login()
    version = phone.call("GET", f"/api/sessions/{sid}")[1]["version"]
    t0 = time.time()
    status, view, _ = phone.call("GET", f"/api/sessions/{sid}?wait=1&since={version}")
    assert status == 200 and time.time() - t0 >= 0.9          # nothing changed: waits the full time
    runner.block = threading.Event()
    phone.call("POST", f"/api/sessions/{sid}/messages", {"text": "Next"})
    version = phone.call("GET", f"/api/sessions/{sid}")[1]["version"]
    threading.Timer(0.3, runner.block.set).start()
    t0 = time.time()
    view = phone.call("GET", f"/api/sessions/{sid}?wait=5&since={version}")[1]
    assert time.time() - t0 < 4


# ---------------------------------------------------------------- the desktop window

@pytest.fixture
def window(tmp_path, monkeypatch):
    import tkinter as tk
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
    ctl = Controller(str(tmp_path), secrets=MemoryStore(), adapters=lambda pid: Main())
    use_agents(ctl, sub=False)
    ctl.set_pref("phone_port", "0")
    monkeypatch.setattr(AppWindow, "phone_host", "127.0.0.1")
    monkeypatch.setattr("app.phone_auth.ITERATIONS", 1000)
    a = AppWindow(root, ctl)
    yield a
    a.stop_phone_server()
    ctl.shutdown()
    root.destroy()
    del a, root
    gc.collect()      # free Tk objects on this (the main) thread, not later on a server thread: Tcl aborts on that


def in_background(fn):
    """Runs a phone request on another thread while the test thread plays the Tk main loop."""
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("result", fn()), daemon=True)
    t.start()
    return t, box


def run_ui(app, until, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        app.root.update()
        app.ctl.jobs.drain()
        if until():
            return
        time.sleep(0.01)
    raise AssertionError("the window didn't get there")


def test_server_button_needs_an_account_and_serves_the_phone(window):
    from app.phone_auth import PhoneAccount
    app = window
    app.show_page("settings")
    with pytest.raises(ValueError):
        app.start_phone_server()
    PhoneAccount(app.ctl.secrets, iterations=1000).set("me", PASSWORD)
    app.start_phone_server()
    app.pages["settings"].refresh()
    assert app.phone is not None and app.phone.running
    phone = Phone(app.phone.port)
    t, box = in_background(phone.login)
    run_ui(app, lambda: not t.is_alive())
    assert box["result"][0] == 200
    t, box = in_background(lambda: phone.call("POST", "/api/sessions/new/messages",
                                              {"text": "I want to plan my week.", "feeling": "ready",
                                               "route": "remote"}))
    run_ui(app, lambda: not t.is_alive() and app.ctl.prepared is not None)
    app.ctl.approve_remote()
    run_ui(app, lambda: app.ctl.pending is None and len(app.ctl.turns()) == 2)
    sid = box["result"][1]["session_id"]
    assert app.ctl.current.id == sid
    assert app.conversation.title_lbl.cget("text") == app.ctl.session(sid)["title"]
    app.stop_phone_server()
    assert app.phone is None
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(phone.base + "/api/sessions", timeout=2)


def test_stopping_with_an_open_keep_alive_connection_is_quick_and_refuses_it(world):
    import http.client
    phone, _, _, server = world
    phone.login()
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    conn.request("GET", "/api/sessions", headers={"Authorization": f"Bearer {phone.token}"})
    first = conn.getresponse()
    first.read()
    assert first.status == 200                      # the connection stays open (HTTP/1.1 keep-alive)
    t0 = time.time()
    server.stop()
    assert time.time() - t0 < 3
    try:
        conn.request("POST", "/api/login", body=json.dumps({"username": "me", "password": PASSWORD}),
                     headers={"Content-Type": "application/json"})
        status = conn.getresponse().status
    except (ConnectionError, http.client.HTTPException, OSError):
        status = None
    assert status in (None, 503)
    conn.close()


# ---------------------------------------------------------------- options, goals and undo from the phone

def test_planning_lists_contexts_and_active_goals_and_ticks_milestones(world):
    phone, ctl, _, _ = world
    study = phone.on_ui(lambda: ctl.create_context("Study", "Second year."))
    gid = phone.on_ui(lambda: ctl.add_goal("Practice twice a week", [study], outcome="Ready for the exam",
                                           milestones=[{"title": "Open the practice sheet"},
                                                       {"title": "Book the exam"}]))
    done = phone.on_ui(lambda: ctl.add_goal("Old goal", [study], milestones=[{"title": "Done"}]))
    phone.on_ui(lambda: (ctl.set_milestone_status(ctl.milestones(done)[0]["id"], "met"), ctl.complete_goal(done)))
    phone.login()
    status, body, _ = phone.call("GET", "/api/planning")
    assert status == 200
    assert [(c["name"], c["body"]) for c in body["contexts"]] == [("Study", "Second year.")]
    assert [g["title"] for g in body["goals"]] == ["Practice twice a week"]      # achievements left out
    goal = body["goals"][0]
    assert goal["outcome"] == "Ready for the exam" and goal["context_ids"] == [study]
    assert [m["met"] for m in goal["milestones"]] == [False, False] and goal["progress"]["total"] == 2
    first = goal["milestones"][0]["id"]
    status, progress, _ = phone.call("POST", f"/api/milestones/{first}", {"met": True})
    assert status == 200 and progress["met"] == 1 and progress["all_met"] is False
    assert phone.on_ui(lambda: ctl.goal_progress(gid))["met"] == 1
    assert phone.call("POST", f"/api/milestones/{first}", {"met": "yes"})[0] == 400
    assert phone.call("POST", "/api/milestones/no-such-id", {"met": True})[0] == 404
    assert phone.call("POST", f"/api/milestones/{first}", {"met": False})[1]["met"] == 0


def test_options_and_contexts_for_new_and_open_sessions(world):
    phone, ctl, _, _ = world
    study = phone.on_ui(lambda: ctl.create_context("Study", "Second year."))
    health = phone.on_ui(lambda: ctl.create_context("Health", ""))
    phone.login()
    sid = phone.say("new", "Hi", feeling="tired", context_ids=[study])
    view = phone.call("GET", f"/api/sessions/{sid}")[1]
    assert view["session"]["context_ids"] == [study]
    status, _, _ = phone.call("POST", f"/api/sessions/{sid}/options",
                              {"depth": "deep", "feeling": "ready", "context_ids": [health]})
    assert status == 200
    view = phone.call("GET", f"/api/sessions/{sid}")[1]
    assert view["session"]["depth"] == "deep" and view["session"]["feeling"] == "ready"
    assert view["session"]["context_ids"] == [health]
    assert phone.call("POST", f"/api/sessions/{sid}/options", {"context_ids": ["gone"]})[0] == 400
    assert phone.call("POST", f"/api/sessions/{sid}/options", {"context_ids": "Study"})[0] == 400
    assert phone.call("POST", f"/api/sessions/{sid}/options", {"depth": "bottomless"})[0] == 400
    assert phone.call("POST", "/api/sessions/new/messages",
                      {"text": "Hi", "feeling": "tired", "context_ids": ["gone"]})[0] == 400


def test_undo_from_the_phone_restores_contexts(world):
    phone, ctl, runner, _ = world
    study = phone.on_ui(lambda: ctl.create_context("Study", "Second year."))
    phone.login()
    sid = phone.say("new", "I did one question.", feeling="ready", context_ids=[study])
    assert phone.call("POST", f"/api/sessions/{sid}/undo", {})[0] == 400        # nothing committed yet
    phone.on_ui(lambda: ctl.set_profile("sub", SUB, "low"))
    phone.call("POST", f"/api/sessions/{sid}/end", {})
    on_pc(phone, ctl, sid, summary=summary("One question."), observations=observe(seen("I did one question.", "Study")))
    view = phone.wait_for(sid, lambda v: v["session"]["state"] == "reviewed")
    assert view["commit"]["contexts"] == ["Study"] and view["commit"]["undone"] is False
    assert len(phone.on_ui(lambda: ctl.section_history(study))) == 2
    status, body, _ = phone.call("POST", f"/api/sessions/{sid}/undo", {})
    assert status == 200 and body["restored"] == ["Study"]
    assert [e.text for e in phone.on_ui(lambda: ctl.section_history(study))] == ["Second year."]
    view = phone.call("GET", f"/api/sessions/{sid}")[1]
    assert view["commit"]["undone"] is True and view["commit"]["summary"] == "One question."
    assert phone.call("POST", f"/api/sessions/{sid}/undo", {})[0] == 400        # only once


# ---------------------------------------------------------------- approach and settings from the phone

def test_approach_for_new_and_open_sessions(world):
    phone, ctl, _, _ = world
    phone.login()
    sid = phone.say("new", "Hi", feeling="lost", approach="solution_focused")
    view = phone.call("GET", f"/api/sessions/{sid}")[1]
    assert view["session"]["approach"] == "solution_focused"
    assert json.loads(ctl.turns(sid)[0]["settings_json"])["approach"] == "solution_focused"
    assert phone.call("POST", f"/api/sessions/{sid}/options", {"approach": "cbt"})[0] == 200
    assert phone.call("GET", f"/api/sessions/{sid}")[1]["session"]["approach"] == "cbt"
    assert phone.call("POST", f"/api/sessions/{sid}/options", {"approach": "made_up"})[0] == 400
    assert phone.call("POST", "/api/sessions/new/messages",
                      {"text": "Hi", "feeling": "lost", "approach": 3})[0] == 400


def test_settings_default_approach_and_the_removed_model(world):
    from app import approaches
    phone, ctl, _, _ = world
    phone.login()
    status, s, _ = phone.call("GET", "/api/settings")
    assert status == 200
    assert [a["id"] for a in s["approaches"]] == [a.id for a in approaches.APPROACHES]
    assert set(s["approaches"][0]) == {"id", "label", "term", "description"}     # no prompt instructions
    assert s["default_approach"] == approaches.DEFAULT_ID
    # the fields an installed phone app reads are still there, saying that no model runs on the PC
    assert (s["model"], s["models"], s["model_status"]) == ("", [], "unavailable")
    status, s, _ = phone.call("POST", "/api/settings", {"default_approach": "narrative"})
    assert status == 200 and s["default_approach"] == "narrative"
    assert phone.on_ui(lambda: ctl.pref("default_approach")) == "narrative"
    assert phone.call("POST", "/api/settings", {"model": "qwen3.5:9b"})[0] == 400
    assert phone.call("POST", "/api/settings", {"default_approach": "made_up"})[0] == 400
    # a new session from the phone without an approach starts with the default
    sid = phone.say("new", "Hi", feeling="sad")
    assert phone.call("GET", f"/api/sessions/{sid}")[1]["session"]["approach"] == "narrative"


# ---------------------------------------------------------------- yapping from the phone

def test_yapping_session_from_the_phone(world):
    phone, ctl, _, _ = world
    study = phone.on_ui(lambda: ctl.create_context("History class", "The late Republic."))
    phone.login()
    assert phone.call("POST", "/api/sessions/new/messages", {"text": "Hi", "mode": "chatty"})[0] == 400
    assert phone.call("POST", "/api/sessions/new/messages",
                      {"text": "Hi", "feeling": "sad", "style": "debate"})[0] == 400       # formal has no style
    sid = phone.say("new", "Was Caesar a tyrant?", mode="yapping", style="debate", context_ids=[study])  # no feeling
    view = phone.call("GET", f"/api/sessions/{sid}")[1]
    assert view["session"]["mode"] == "yapping" and view["session"]["style"] == "debate"
    assert phone.call("GET", "/api/sessions")[1]["sessions"][0]["mode"] == "yapping"
    assert phone.call("POST", f"/api/sessions/{sid}/options", {"style": "learn"})[0] == 200
    assert phone.call("GET", f"/api/sessions/{sid}")[1]["session"]["style"] == "learn"
    assert phone.call("POST", f"/api/sessions/{sid}/messages", {"text": "Hi", "mode": "formal"})[0] == 400
    status, _, _ = phone.call("POST", f"/api/sessions/{sid}/end", {})
    assert status == 200
    view = phone.call("GET", f"/api/sessions/{sid}")[1]
    assert view["session"]["state"] == "reviewed" and view["commit"] is None and view["review"] is None
    assert phone.on_ui(lambda: ctl.context(study))["body"] == "The late Republic."
    assert phone.call("POST", f"/api/sessions/{sid}/undo", {})[0] == 400               # nothing to undo
    styles = phone.call("GET", "/api/settings")[1]["yapping_styles"]
    assert [s["id"] for s in styles] == ["debate", "learn", "explore"]


def test_formal_sessions_still_need_a_feeling_and_have_no_style(world):
    phone, ctl, _, _ = world
    phone.login()
    sid = phone.say("new", "Hi", feeling="ready")
    view = phone.call("GET", f"/api/sessions/{sid}")[1]
    assert view["session"]["mode"] == "formal" and view["session"]["style"] is None
    assert phone.call("POST", f"/api/sessions/{sid}/options", {"style": "debate"})[0] == 400


# ---------------------------------------------------------------- remote-assisted turns from the phone

@pytest.fixture
def remote_world(tmp_path):
    provider = FakeProvider()
    ctl = Controller(str(tmp_path), secrets=MemoryStore(), adapters=lambda pid: provider)
    ctl.set_remote_provider("claude-sonnet-5-5")
    ctl.provider_status = {s.id: providers.Availability(True, "", "fake 1.0") for s in providers.SPECS}
    bridge = Bridge()
    api = PhoneApi(ctl)
    ctl.listener = lambda e: (api.on_event(e), bridge.changed())
    account = PhoneAccount(MemoryStore(), iterations=1000)
    account.set("me", PASSWORD)
    server = PhoneServer(api, bridge, account, host="127.0.0.1", port=0)
    server.start()
    stop = threading.Event()

    def ui_thread():
        while not stop.is_set():
            bridge.drain()
            ctl.jobs.drain()
            time.sleep(0.005)

    ui = threading.Thread(target=ui_thread, daemon=True)
    ui.start()
    phone = Phone(server.port)
    phone.on_ui = lambda fn: bridge.call(fn)
    phone.login()
    yield phone, ctl, provider
    server.stop()
    stop.set()
    ui.join(2)
    ctl.shutdown()


def test_phone_remote_turn_is_reviewed_on_the_phone_then_sent_by_the_pc(remote_world):
    phone, ctl, provider = remote_world
    study = phone.on_ui(lambda: ctl.create_context("History class", "The late Republic."))
    status, s, _ = phone.call("GET", "/api/settings")
    assert s["remote"]["provider"] and s["remote"]["available"] is True
    status, body, _ = phone.call("POST", "/api/sessions/new/messages",
                                 {"text": "Was Caesar a tyrant?", "mode": "yapping", "route": "remote",
                                  "context_ids": [study]})
    assert status == 200 and body["remote"] is True and body["turn_id"] is None
    sid = body["session_id"]
    view = phone.wait_for(sid, lambda v: v["remote"]["state"] == "review")
    assert view["session"]["route"] == "remote" and view["remote"]["provider"]
    sections = {sec["key"]: sec for sec in view["remote"]["request"]["sections"]}
    assert "message" in sections and sections["message"]["removable"] is False
    assert "context:" + study in sections and sections["context:" + study]["removable"] is True
    assert view["remote"]["request"]["text"].endswith("Was Caesar a tyrant?")      # just the message, no workflow
    assert provider.calls == []                                  # nothing sent before approval
    # approve without the context block
    status, body, _ = phone.call("POST", f"/api/sessions/{sid}/approve", {"remove": ["context:" + study]})
    assert status == 200 and body["turn_id"]
    view = phone.wait_for(sid, lambda v: not v["busy"] and len(v["turns"]) == 2)
    assert "The late Republic." not in provider.calls[0]["prompt"]
    assert [t["route"] for t in view["turns"]] == ["remote", "remote"]
    assert view["remote"]["state"] is None
    # the context was left out, so a request that includes it needs a new review
    status, body, _ = phone.call("POST", f"/api/sessions/{sid}/messages", {"text": "And Augustus?"})
    assert status == 200 and body["remote"] is True
    phone.wait_for(sid, lambda v: v["remote"]["state"] == "review")
    assert phone.call("POST", f"/api/sessions/{sid}/approve", {})[0] == 200
    phone.wait_for(sid, lambda v: not v["busy"] and len(v["turns"]) == 4)
    assert "The late Republic." in provider.calls[1]["prompt"] and provider.calls[1]["create"] is False
    # the same sources again: no review, sent straight away
    assert phone.call("POST", f"/api/sessions/{sid}/messages", {"text": "And Nero?"})[0] == 200
    view = phone.wait_for(sid, lambda v: not v["busy"] and len(v["turns"]) == 6)
    assert len(provider.calls) == 3 and view["remote"]["state"] is None


def test_phone_can_decline_a_remote_request(remote_world):
    phone, ctl, provider = remote_world
    sid = phone.call("POST", "/api/sessions/new/messages",
                     {"text": "Hello", "feeling": "ready", "route": "remote"})[1]["session_id"]
    phone.wait_for(sid, lambda v: v["remote"]["state"] == "review")
    status, body, _ = phone.call("POST", f"/api/sessions/{sid}/decline", {})
    assert status == 200 and body["text"] == "Hello"
    assert provider.calls == []
    assert phone.on_ui(lambda: ctl.prepared) is None
    assert phone.call("POST", f"/api/sessions/{sid}/approve", {})[0] in (400, 404)    # nothing waiting


def test_phone_route_option_and_its_refusals(remote_world):
    phone, ctl, _ = remote_world
    sid = phone.on_ui(lambda: (ctl.set_settings(feeling=Feeling.SAD), ctl.write_journal("Hi"), ctl.current.id))[2]
    assert phone.call("GET", f"/api/sessions/{sid}")[1]["session"]["route"] == "local"
    assert phone.call("POST", f"/api/sessions/{sid}/options", {"route": "remote"})[0] == 200
    assert phone.call("GET", f"/api/sessions/{sid}")[1]["session"]["route"] == "remote"
    assert phone.call("POST", f"/api/sessions/{sid}/options", {"route": "moon"})[0] == 400
    phone.on_ui(lambda: ctl.set_remote_provider(""))
    status, body, _ = phone.call("POST", f"/api/sessions/{sid}/messages", {"text": "Hi"})
    assert status == 400 and "main agent" in body["error"]
    assert phone.call("GET", "/api/settings")[1]["remote"]["available"] is False


def test_remote_failure_reaches_the_phone(remote_world):
    phone, ctl, provider = remote_world
    provider.replies = [providers.ProviderError("unavailable", "Claude Code is not installed")]
    sid = phone.call("POST", "/api/sessions/new/messages",
                     {"text": "Hi", "mode": "yapping", "route": "remote"})[1]["session_id"]
    phone.wait_for(sid, lambda v: v["remote"]["state"] == "review")
    phone.call("POST", f"/api/sessions/{sid}/approve", {})
    view = phone.wait_for(sid, lambda v: not v["busy"] and v["turns"] and v["turns"][-1]["delivery"] == "unanswered")
    assert view["turns"][-1]["route"] == "remote"


def test_window_leaves_phone_remote_reviews_to_the_phone(window):
    from app.controller import Event
    app = window
    opened = []
    app.conversation.on_remote_review = lambda: opened.append("review")
    app.conversation.on_remote_failed = lambda message: opened.append("failed")
    app.on_event(Event("remote_review", "", {"origin": "phone"}))
    app.on_event(Event("remote_failed", "", {"origin": "phone", "message": "x"}))
    app.root.update()
    assert opened == []
    app.on_event(Event("remote_review", "", {"origin": "pc"}))
    app.root.update()
    assert opened == ["review"]


# ---------------------------------------------------------------- cards, goals and contexts from the phone

def _cards(phone, ctl, sid, cards):
    """Cards under the session's last reply, as a routed reply leaves them."""
    from app import proposals

    def add():
        reply = [t for t in ctl.turns(sid) if t["role"] == "assistant"][-1]["id"]
        return proposals.save_chat_proposals(ctl.conn_for(sid), sid, reply, cards)
    return phone.on_ui(add)


def test_cards_under_replies_are_shown_and_handled_on_the_phone(world):
    phone, ctl, _, _ = world
    study = phone.on_ui(lambda: ctl.create_context("Study", "Second year."))
    gid = phone.on_ui(lambda: ctl.add_goal("Practice", [study], milestones=[{"title": "Open the sheet"}]))
    mid = phone.on_ui(lambda: ctl.milestones(gid))[0]["id"]
    sid = saved_session(phone, ctl)
    note, met, new, notice = _cards(phone, ctl, sid, [
        {"kind": "goal_note", "payload": {"goal_id": gid, "note_kind": "progress", "text": "Did one",
                                          "reason": "You mentioned it."}},
        {"kind": "milestone_status", "payload": {"goal_id": gid, "milestone_id": mid, "status": "met"}},
        {"kind": "goal_new", "payload": {"title": "Sleep earlier", "outcome": "", "context_ids": [],
                                         "milestones": [], "reason": "You asked for this."}},
        {"kind": "notice", "payload": {"title": "No goal matched", "text": "Say which one."}}])
    phone.login()
    view = phone.call("GET", f"/api/sessions/{sid}")[1]
    cards = {c["id"]: c for c in view["cards"]}
    assert cards[note]["accept"] == "Save note" and cards[note]["editable_text"] == "Did one"
    assert cards[note]["why"] == "You mentioned it."
    assert cards[met]["accept"] == "Confirm" and cards[met]["dismiss"] == "Not yet"
    assert cards[new]["needs_contexts"] is True and cards[new]["requested"] and cards[new]["dismiss"] == "Cancel"
    assert cards[notice]["accept"] == "OK" and cards[notice]["dismiss"] is None

    path = f"/api/sessions/{sid}/cards/"
    assert phone.call("POST", path + note, {"action": "accept", "text": "Did two"})[0] == 200
    assert phone.on_ui(lambda: ctl.progress(gid))[0]["note"] == "Did two"
    status, body, _ = phone.call("POST", path + met, {"action": "accept"})
    assert status == 200 and body["goal_ready"] == gid
    assert phone.call("POST", path + new, {"action": "accept"})[0] == 400          # no context yet
    assert phone.call("POST", path + new, {"action": "accept", "context_ids": [study]})[0] == 200
    assert "Sleep earlier" in [g["text"] for g in phone.on_ui(lambda: ctl.goals())]
    assert phone.call("POST", path + notice, {"action": "accept"})[0] == 200
    assert phone.call("GET", f"/api/sessions/{sid}")[1]["cards"] == []
    assert phone.call("POST", path + note, {"action": "dismiss"})[0] == 400        # already handled
    assert phone.call("POST", path + "no-such-card", {"action": "accept"})[0] == 404
    assert phone.call("POST", path + note, {"action": "maybe"})[0] == 400


def test_dismissing_a_card_saves_nothing(world):
    phone, ctl, _, _ = world
    study = phone.on_ui(lambda: ctl.create_context("Study", "Second year."))
    gid = phone.on_ui(lambda: ctl.add_goal("Practice", [study]))
    sid = saved_session(phone, ctl)
    (note,) = _cards(phone, ctl, sid, [{"kind": "goal_note", "payload": {"goal_id": gid, "note_kind": "note",
                                                                         "text": "Maybe"}}])
    phone.login()
    assert phone.call("POST", f"/api/sessions/{sid}/cards/{note}", {"action": "dismiss", "text": "x"})[0] == 400
    assert phone.call("POST", f"/api/sessions/{sid}/cards/{note}", {"action": "dismiss"})[0] == 200
    assert phone.on_ui(lambda: ctl.progress(gid)) == []


def test_rename_session_from_the_phone(world):
    phone, ctl, _, _ = world
    sid = saved_session(phone, ctl)
    phone.login()
    assert phone.call("POST", f"/api/sessions/{sid}/rename", {"title": "  Practice day "})[0] == 200
    assert [s["title"] for s in phone.call("GET", "/api/sessions")[1]["sessions"]] == ["Practice day"]
    assert phone.call("POST", f"/api/sessions/{sid}/rename", {"title": " "})[0] == 400
    assert phone.call("POST", "/api/sessions/nope/rename", {"title": "x"})[0] == 404


def test_goals_milestones_notes_and_achievements_from_the_phone(world):
    phone, ctl, _, _ = world
    study = phone.on_ui(lambda: ctl.create_context("Study", ""))
    phone.login()
    assert phone.call("POST", "/api/goals", {"title": "Practice", "context_ids": []})[0] == 400
    assert phone.call("POST", "/api/goals", {"title": " ", "context_ids": [study]})[0] == 400
    status, body, _ = phone.call("POST", "/api/goals", {"title": "Practice", "outcome": "Ready",
                                                        "context_ids": [study],
                                                        "milestones": [{"title": "Open the sheet"}]})
    assert status == 200
    gid = body["goal_id"]
    assert phone.call("POST", f"/api/goals/{gid}/milestones", {"title": "Book the exam",
                                                               "criteria": "Booked"})[0] == 200
    assert phone.call("POST", f"/api/goals/{gid}/notes", {"kind": "progress", "text": "Started"})[0] == 200
    assert phone.call("POST", f"/api/goals/{gid}/notes", {"kind": "rant", "text": "x"})[0] == 400
    assert phone.call("POST", f"/api/goals/{gid}/complete", {})[0] == 400      # milestones not met
    goal = phone.call("GET", "/api/planning")[1]["goals"][0]
    assert [m["title"] for m in goal["milestones"]] == ["Open the sheet", "Book the exam"]
    assert goal["notes"][0]["note"] == "Started"
    for m in goal["milestones"]:
        phone.call("POST", f"/api/milestones/{m['id']}", {"met": True})
    assert phone.call("POST", f"/api/goals/{gid}/complete", {})[0] == 200
    plan = phone.call("GET", "/api/planning")[1]
    assert plan["goals"] == [] and [a["title"] for a in plan["achievements"]] == ["Practice"]
    assert phone.call("POST", f"/api/goals/{gid}/notes", {"kind": "note", "text": "x"})[0] == 400
    assert phone.call("POST", "/api/goals/nope/milestones", {"title": "x"})[0] == 404


def test_contexts_from_the_phone_with_edit_conflicts(world):
    phone, ctl, _, _ = world
    phone.login()
    status, body, _ = phone.call("POST", "/api/contexts", {"name": "Study", "body": "Second year."})
    assert status == 200
    cid = body["context_id"]
    assert phone.call("POST", "/api/contexts", {"name": "Study"})[0] == 400       # name taken
    ctx = phone.call("GET", "/api/planning")[1]["contexts"][0]
    status, body, _ = phone.call("POST", f"/api/contexts/{cid}", {"body": "Third year.",
                                                                 "version": ctx["version"]})
    assert status == 200 and phone.on_ui(lambda: ctl.context(cid))["body"] == "Third year."
    assert phone.call("POST", f"/api/contexts/{cid}", {"body": "Old", "version": ctx["version"]})[0] == 409
    assert phone.call("POST", f"/api/contexts/{cid}", {"body": "No version"})[0] == 400
    assert phone.call("POST", "/api/contexts/nope", {"body": "x", "version": 1})[0] == 404
