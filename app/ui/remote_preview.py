"""The review sheets for what goes to a provider, and the read-only views of what was sent.

Two reviews are separate on purpose: `review_helper` for the sub-agent's exact input, before anything leaves this
computer, and `review` for the main agent's request."""
import tkinter as tk
from tkinter import ttk

from app import agents, clock, providers, remote_request, safety
from app.ui.help_card import HelpPanel
from app.ui.widgets import ScrollPage, WrapLabel, flow_buttons
from app.ui.window_modes import place_client, work_area

WARNING = ("This is sent as you wrote it, names and details included. Read it before sending, and edit or remove "
           "anything you don't want to share. What you send becomes part of "
           "this session's conversation with the provider: removing a context or tag later does not take back what "
           "earlier turns already sent. Start a new session if you want earlier material left out.")
HELPER_WARNING = ("The sub-agent gets only the text below, as a new conversation with no tools and no web search. It "
                  "never sees your history, goals' notes or Mental State. A record of the call can stay with the "
                  "provider and its app on this computer.")
CALL_STATUS = {"answered": "received", "unknown": "may have been received", "not_sent": "not sent"}


def _dialog(app, title):
    t = app.theme
    win = tk.Toplevel(app.root)
    win.title(title)
    win.transient(app.root)
    t.paint(win, bg="background")
    w = min(t.s(760), app.root.winfo_width() - t.s(40))
    h = min(t.s(680), app.root.winfo_height() - t.s(40))
    place_client(win, max(w, t.s(408)), max(h, t.s(400)), work_area(app.root), scale=t.px)
    win.bind("<Escape>", lambda e: win.destroy())
    return win


def _run(app, win, focus, parent=None):
    """Shows the dialog until it closes. A dialog opened from another one gives the grab back."""
    opener = app.root.focus_get()
    win.grab_set()
    focus.focus_set()
    app.root.wait_window(win)
    if parent is not None and parent.winfo_exists():
        parent.grab_set()
    if opener is not None and opener.winfo_exists() and opener.winfo_ismapped():
        opener.focus_set()


def text_box(t, parent, value, height, editable=True):
    box = tk.Text(parent, height=height, wrap="word", relief="flat", highlightthickness=1, bd=0, padx=t.s(8),
                  pady=t.s(6), font=t.fonts["body"], undo=True)
    t.paint(box, bg="background", fg="text", insertbackground="text", highlightbackground="border",
            highlightcolor="focus", selectbackground="accent", selectforeground="background")
    box.insert("1.0", value)
    if not editable:
        box.configure(state="disabled")
    return box


def box_height(text, most=10):
    return min(max(text.count("\n") + 1 + len(text) // 90, 2), most)


def note_panel(t, body, text):
    warn = t.frame(body, "panel")
    warn.pack(fill="x", pady=t.s(10), padx=t.s(20))
    WrapLabel(warn, text=text, style="Panel.TLabel").pack(fill="x", padx=t.s(12), pady=t.s(10))


def _page(app, win, title, show_help):
    """The button row and the scrolling body. Help stays reachable while the dialog is open."""
    t = app.theme
    buttons = t.frame(win)
    buttons.pack(side="bottom", fill="x", padx=t.s(20), pady=t.s(12))
    page = ScrollPage(win, t, max_width=t.s(740))
    page.outer.pack(fill="both", expand=True)
    slot = t.frame(page.body)
    slot.pack(fill="x")
    WrapLabel(page.body, text=title, style="Title.TLabel").pack(fill="x", pady=(t.s(14), 0), padx=t.s(20))
    panel = HelpPanel(slot, app)

    def help_on():
        panel.frame.pack(fill="x", padx=t.s(20), pady=(t.s(14), 0))
        page.to_top()

    help_btn = ttk.Button(buttons, text="Help", style="Link.TButton", command=help_on, width=0)
    if show_help:
        help_on()
    return page.body, buttons, help_btn


def show_destination(t, body, destination):
    spec = providers.spec(destination["provider"])
    pad = {"padx": t.s(20)}
    WrapLabel(body, text=f"To: {spec.vendor} · {providers.describe(spec, destination['effort'])}",
              style="Heading.TLabel").pack(fill="x", pady=(t.s(6), 0), **pad)
    WrapLabel(body, text=f"{spec.handling} {spec.session_only_note}", style="Muted.TLabel").pack(fill="x", **pad)
    return spec


# ====================================================================== the sub-agent
def review_helper(app, helper):
    """Shows exactly what the sub-agent would receive. Returns "session" or "once" (allowed), "sections" or "none"
    (continue without it), or None (cancel)."""
    t = app.theme
    win = _dialog(app, "Let the sub-agent read this?")
    result = {"value": None}
    body, buttons, help_btn = _page(app, win, "Let the sub-agent read this?", safety.danger_cue(helper.text))
    show_destination(t, body, helper.destination)
    note_panel(t, body, HELPER_WARNING)
    for job in helper.jobs:
        what = agents.PURPOSES[job.purpose]
        ttk.Label(body, text=what[0].upper() + what[1:], style="Heading.TLabel").pack(
            anchor="w", padx=t.s(20), pady=(t.s(8), 0))
        text_box(t, body, job.text, box_height(job.text, 14), editable=False).pack(fill="x", padx=t.s(20), pady=(t.s(2), 0))
        ttk.Label(body, text="App instructions", style="Muted.TLabel").pack(anchor="w", padx=t.s(20),
                                                                            pady=(t.s(6), 0))
        text_box(t, body, job.system, 4, editable=False).pack(fill="x", padx=t.s(20), pady=(t.s(2), 0))
    if helper.later:
        text = "\n".join(helper.later)
        ttk.Label(body, text="It may then see these names and descriptions", style="Heading.TLabel").pack(
            anchor="w", padx=t.s(20), pady=(t.s(8), 0))
        WrapLabel(body, style="Muted.TLabel", text="To narrow a section down, a second request (a third in broader recall) has the same "
                  "message and some of these. Contexts you closed are not among them.").pack(fill="x", padx=t.s(20))
        text_box(t, body, text, box_height(text, 8), editable=False).pack(fill="x", padx=t.s(20), pady=(t.s(2), 0))
    WrapLabel(body, style="Muted.TLabel", text=(
        "“Allow for this session” also covers later messages here, for the same purposes and the same section and "
        "goal names. A new name, description, purpose or destination asks again. The main agent's request is reviewed "
        "separately.")).pack(fill="x", padx=t.s(20), pady=(t.s(12), 0))
    other = t.frame(body)
    other.pack(fill="x", padx=t.s(20), pady=(t.s(8), t.s(16)))
    WrapLabel(body, text="Or continue without the sub-agent", style="Muted.TLabel").pack(
        fill="x", padx=t.s(20), before=other)

    def choose(value):
        result["value"] = value
        win.destroy()

    selected = ttk.Button(other, text="Use my selected contexts", style="Link.TButton",
                          command=lambda: choose("sections"), width=0)
    no_context = ttk.Button(other, text="No background", style="Link.TButton",
                            command=lambda: choose("none"), width=0)
    flow_buttons(other, (selected, no_context), t.s(8))
    session = ttk.Button(buttons, text="Allow for this session", style="Accent.TButton",
                         command=lambda: choose("session"), width=0)
    once = ttk.Button(buttons, text="Just this message", command=lambda: choose("once"), width=0)
    cancel = ttk.Button(buttons, text="Cancel", command=win.destroy, width=0)
    flow_buttons(buttons, (session, once, cancel, help_btn), t.s(8))
    _run(app, win, cancel)
    return result["value"]


def show_helper_log(app, parent=None):
    """What the sub-agent received in this session."""
    t = app.theme
    win = _dialog(app, "What the sub-agent received")
    close = ttk.Button(win, text="Close", command=win.destroy)
    close.pack(side="bottom", anchor="e", padx=t.s(20), pady=t.s(12))
    page = ScrollPage(win, t, max_width=t.s(740))
    page.outer.pack(fill="both", expand=True)
    calls = app.ctl.helper_log()
    if not calls:
        WrapLabel(page.body, text="The sub-agent has received nothing in this session.").pack(
            fill="x", padx=t.s(20), pady=t.s(16))
    for call in calls:
        spec = providers.spec(call["provider"])
        what = agents.PURPOSES.get(call["purpose"], call["purpose"])
        state = CALL_STATUS.get(call["status"], "received, but it gave no usable answer")
        ttk.Label(page.body, text=f"{what[0].upper() + what[1:]} · {state}", style="Heading.TLabel").pack(
            anchor="w", padx=t.s(20), pady=(t.s(14), 0))
        ttk.Label(page.body, text=providers.describe(spec, call["effort"]) if spec else call["provider"],
                  style="Muted.TLabel").pack(anchor="w", padx=t.s(20))
        text_box(t, page.body, call["request_text"], box_height(call["request_text"]), editable=False).pack(
            fill="x", padx=t.s(20), pady=(t.s(2), 0))
    _run(app, win, close, parent)


# ====================================================================== the main agent
def review(app, prepared):
    """Shows the prepared request. Returns the approved (possibly edited or reduced) request, or None."""
    t, request = app.theme, prepared.request
    win = _dialog(app, "Review what will be sent")
    result = {"request": None}
    body, buttons, help_btn = _page(app, win, "Review what will be sent", safety.danger_cue(prepared.text))
    pad = {"padx": t.s(20)}
    spec = show_destination(t, body, prepared.destination)
    note_panel(t, body, WARNING)
    calls = [c for c in app.ctl.helper_log() if c["turn_id"] is None and c["status"] != "not_sent"
             and c["purpose"] in agents.MESSAGE_PURPOSES]
    if calls:
        row = t.frame(body)
        row.pack(fill="x", **pad)
        ttk.Button(row, text="Show", style="Link.TButton", command=lambda: show_helper_log(app, win)).pack(side="right")
        WrapLabel(row, style="Muted.TLabel", text=(
            "The sub-agent already received this message. Cancelling here doesn't take that back.")).pack(
            side="left", fill="x", expand=True)
    if prepared.notice:
        WrapLabel(body, text=prepared.notice).pack(fill="x", pady=(t.s(6), 0), **pad)

    removed, boxes = set(), {}
    for s in request.sections:
        f = t.frame(body)
        f.pack(fill="x", pady=(t.s(8), 0), **pad)
        head = t.frame(f)
        head.pack(fill="x")
        title = {"settings": "Session settings (from the app)", "app": "Your request, as the app passes it on",
                 "now": "Date and time (from the app)"}.get(
            s.key, s.title[0].upper() + s.title[1:])
        ttk.Label(head, text=title, style="Heading.TLabel").pack(side="left")
        if s.removable:
            def remove(key=s.key, frame=f):
                removed.add(key)
                frame.pack_forget()
            ttk.Button(head, text="Remove", style="Link.TButton", command=remove).pack(side="right")
        path, why = prepared.reasons.get(s.key.removeprefix("context:"), ("", ""))
        if why:
            WrapLabel(f, style="Muted.TLabel", text=f"{path}. {why}" if "→" in path else why).pack(fill="x")
        box = text_box(t, f, s.text, box_height(s.text), editable=s.editable)
        box.pack(fill="x", pady=(t.s(2), 0))
        boxes[s.key] = box
    ttk.Label(body, text="App instructions sent with every request", style="Heading.TLabel").pack(
        anchor="w", pady=(t.s(14), 0), **pad)
    header = remote_request.header_for(app.ctl.current.mode if app.ctl.current.mode == "yapping" else "reflection",
                                       app.ctl.current.settings, clock.reference(), workflow=(prepared.app or {}).get("workflow"))
    text_box(t, body, header, 8, editable=False).pack(fill="x", pady=(t.s(2), t.s(16)), **pad)

    def approve():
        req = request
        for key in removed:
            req = req.without(key)
        for key, box in boxes.items():
            s = request.section(key)
            if key not in removed and s.editable:
                text = box.get("1.0", "end-1c").strip()
                if text != s.text:
                    req = req.with_edit(key, text)
        if not req.section("message").text.strip():
            app.announce("The message to send is empty.")
            return
        result["request"] = req
        win.destroy()

    send = ttk.Button(buttons, text=f"Send to {spec.label}", style="Accent.TButton", command=approve, width=0)
    cancel = ttk.Button(buttons, text="Cancel", command=win.destroy, width=0)
    flow_buttons(buttons, (send, cancel, help_btn), t.s(8))
    _run(app, win, cancel)
    return result["request"]


def show_sent(app, outbound):
    """Read-only view of the exact request a remote turn sent (or tried to send)."""
    t = app.theme
    spec = providers.spec(outbound.get("provider"))
    win = _dialog(app, "What was sent")
    close = ttk.Button(win, text="Close", command=win.destroy)
    close.pack(side="bottom", anchor="e", padx=t.s(20), pady=t.s(12))
    name = providers.describe(spec, outbound["effort"]) if spec and outbound.get("effort") else spec and spec.label
    ttk.Label(win, text=f"Sent to {spec.vendor} · {name}" if spec else "Sent to a remote provider",
              style="Heading.TLabel").pack(anchor="w", padx=t.s(20), pady=(t.s(14), t.s(4)))
    WrapLabel(win, text="This is the request exactly as it left this computer, followed by the app's "
                        "instructions.", style="Muted.TLabel").pack(fill="x", padx=t.s(20))
    header = remote_request.header_for("yapping", app.ctl.current.settings) \
        if (outbound.get("app") or {}).get("mode") == "yapping" else remote_request.header_for("reflection", workflow=(outbound.get("app") or {}).get("workflow"))
    box = text_box(t, win, outbound["request"] + "\n\n— App instructions —\n" + header, 20, editable=False)
    box.pack(fill="both", expand=True, padx=t.s(20), pady=t.s(8))
    _run(app, win, close)
