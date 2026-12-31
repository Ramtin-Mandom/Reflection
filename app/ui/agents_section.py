"""Settings → AI agents: one row for the main agent and one for the sub-agent."""
import tkinter as tk
from tkinter import ttk

from app import providers
from app.agents import ROLE_NAMES, ROLES
from app.ui.widgets import WrapLabel, clear

ABOUT = {"main": "Talks with you. Each session keeps one conversation with it.",
         "sub": "Optional. Does small separate jobs, such as finding which of your contexts a message is about. Every "
                "job is a new conversation that gets only the text of that job."}
OFF = {"main": "None (writing only)", "sub": "None"}
MISSING = " (unavailable)"
PATTERNS = (("pattern_review", "Offer a pattern review after End session",
             "Off by default. After a session is saved, its summary offers to look for what keeps happening across your notes. The sub-agent then gets notes "
             "from your contexts for automatic use. You see every request first, and decide about everything it finds."),
            ("pattern_chat", "Let the main agent see a pattern that fits my message",
             "Off by default, and only with automatic background. Only patterns you allowed one by one under Patterns, in the text you approved, at most one unless you ask for more. It is found on "
             "this computer and shown in the request, where you can remove it."),
            ("pattern_investigate", "Let me look into questions about myself",
             "Off by default. Under Patterns you can then ask a question. The sub-agent compares your notes in several requests, and you see each one first."),
            ("experiment_offers", "Suggest a life experiment occasionally",
             "Off by default, and only with automatic background. After a reply, this computer may show one small thing to try from a pattern you allowed in chats: at most one a day, "
             "and never in Yapping, after a refusal or when you want quiet. Nothing is sent for it, and nothing starts until you accept."),
            ("experiment_chat", "Let the main agent see an experiment result that fits my message",
             "Off by default, and only with automatic background. Only summaries and discoveries you allowed one by one, in the text you approved, at most one at a time. You see it in the "
             "request and can remove it."),
            ("practice_offers", "Suggest Second Take occasionally",
             "Off by default. With workflow replies enabled, relevant practice offers share the experiment limits."),
            ("workflow_replies", "Let replies suggest what to do next",
             "Off by default and still being tried out. A reply may then carry one card: a goal, an experiment to try or a look at your patterns. This adds instructions to every request; you see them "
             "in the review. Nothing on a card happens until you press it."))

QUIET = {"": "No quiet hours", "20-8": "20:00 and 8:00", "22-7": "22:00 and 7:00", "22-10": "22:00 and 10:00", "0-9": "0:00 and 9:00"}


class AgentsSection:
    """Rebuilds only itself, so the rest of Settings keeps its fields and scroll position."""

    def __init__(self, box, app):
        self.app, self.ctl, self.theme = app, app.ctl, app.theme
        self.frame = self.theme.frame(box)
        self.frame.pack(fill="x")
        self.messages = {}            # role -> the last problem or test result
        self.provider_boxes, self.effort_boxes = {}, {}
        self.refresh()

    def refresh(self):
        t, ctl = self.theme, self.ctl
        clear(self.frame)
        WrapLabel(self.frame, style="Muted.TLabel", text=(
            "Replies come from the models you choose here, through their own apps on this computer. Choosing one sends "
            "nothing: in every session you review what goes to each of them first. Without a main agent you can still "
            "write, check in, read and edit everything.")).pack(fill="x")
        for role in ROLES:
            self._row(role)
        used = {ctl.profile(r).provider for r in ROLES} - {""}
        for spec in (s for s in providers.SPECS if s.id in used):
            WrapLabel(self.frame, text=f"{spec.label}: {spec.handling} {spec.session_only_note}",
                      style="Muted.TLabel").pack(fill="x", pady=(t.s(8), 0))
        web = tk.BooleanVar(value=ctl.pref("web_search_reflection") == "1")
        ttk.Checkbutton(self.frame, text="Let the main agent search the web in reflection sessions", variable=web,
                        command=lambda: ctl.set_pref("web_search_reflection", "1" if web.get() else "0")).pack(
            anchor="w", pady=(t.s(10), 0))
        self._web = web
        WrapLabel(self.frame, text="Off by default, because a search can carry words from your message to a search "
                                   "service. Yapping always has web search; the sub-agent never does.",
                  style="Muted.TLabel").pack(fill="x")
        links = tk.BooleanVar(value=ctl.pref("context_links") == "1")
        ttk.Checkbutton(self.frame, text="Suggest and use connections between contexts", variable=links,
                        command=lambda: ctl.set_pref("context_links", "1" if links.get() else "0")).pack(anchor="w", pady=(t.s(10), 0))
        self._links = links
        WrapLabel(self.frame, text="Off by default. The comparison at End session may then suggest that two contexts matter for each other in a certain "
                                   "situation. A connection is used only after you accepted it under Contexts, and only shows the sub-agent one more "
                                   "context to choose from.", style="Muted.TLabel").pack(fill="x")
        self._patterns = {}
        for key, label, about in PATTERNS:
            var = self._patterns[key] = tk.BooleanVar(value=ctl.pref(key) == "1")
            ttk.Checkbutton(self.frame, text=label, variable=var, command=lambda k=key, v=var: ctl.set_pref(k, "1" if v.get() else "0")).pack(anchor="w", pady=(t.s(10), 0))
            WrapLabel(self.frame, text=about, style="Muted.TLabel").pack(fill="x")
        row = t.frame(self.frame)
        row.pack(fill="x", pady=(t.s(10), 0))
        ttk.Label(row, text="No experiment or practice suggestions between").pack(side="left")
        quiet = ttk.Combobox(row, values=list(QUIET.values()), state="readonly", width=24, font=t.fonts["label"])
        quiet.set(QUIET.get(ctl.pref("quiet_hours"), ctl.pref("quiet_hours")))
        quiet.pack(side="left", padx=(t.s(8), 0))
        quiet.bind("<<ComboboxSelected>>", lambda e: ctl.set_pref("quiet_hours", next(k for k, v in QUIET.items() if v == quiet.get())))
        ttk.Button(self.frame, text="Check availability again", style="Link.TButton",
                   command=self.app.check_providers).pack(anchor="w", pady=(t.s(4), 0))

    def _label(self, spec):
        av = self.ctl.provider_status.get(spec.id)
        return spec.label + (MISSING if av is not None and not av.ok else "")

    def _row(self, role):
        t, ctl = self.theme, self.ctl
        p = ctl.profile(role)
        spec = providers.spec(p.provider)
        ttk.Label(self.frame, text=ROLE_NAMES[role], style="Heading.TLabel").pack(anchor="w", pady=(t.s(14), 0))
        WrapLabel(self.frame, text=ABOUT[role], style="Muted.TLabel").pack(fill="x")
        row = t.frame(self.frame)
        row.pack(fill="x", pady=(t.s(6), 0))
        by_label = {OFF[role]: "", **{self._label(s): s.id for s in providers.SPECS},
                    **{name + MISSING: None for name, _ in providers.CANDIDATES}}
        ttk.Label(row, text="Model").pack(side="left")
        pick = ttk.Combobox(row, values=list(by_label), state="readonly", width=30, font=t.fonts["label"])
        pick.set(self._label(spec) if spec else OFF[role])
        pick.pack(side="left", padx=(t.s(8), t.s(12)))
        pick.bind("<<ComboboxSelected>>", lambda e: self._choose(role, by_label, pick))
        ttk.Label(row, text="Intensity").pack(side="left")
        effort = ttk.Combobox(row, values=ctl.efforts_for(p.provider), width=9, font=t.fonts["label"],
                              state="readonly" if spec else "disabled")
        effort.set(p.effort)
        effort.pack(side="left", padx=(t.s(8), 0))
        effort.bind("<<ComboboxSelected>>", lambda e: self._save(role, p.provider, effort.get()))
        self.provider_boxes[role], self.effort_boxes[role] = pick, effort
        row = t.frame(self.frame)
        row.pack(fill="x", pady=(t.s(6), 0))
        if spec and not p.confirmed:
            ttk.Button(row, text="Use this model", style="Accent.TButton",
                       command=lambda: self._save(role, p.provider, p.effort)).pack(side="left", padx=(0, t.s(8)))
            status = "Carried over from an earlier version. It isn't used until you confirm it."
        elif spec:
            test = ttk.Button(row, text="Test connection", command=lambda: self._test(role))
            test.pack(side="left", padx=(0, t.s(8)))
            if ctl.testing is not None:
                test.state(["disabled"])
            av = ctl.provider_status.get(p.provider)
            reason = ctl.role_block_reason(role, persistence="saved")
            status = self.messages.get(role) or reason or (
                "Availability not checked yet." if av is None else f"Available · {av.version}")
        else:
            status = self.messages.get(role, "")
        WrapLabel(row, text=status, style="Muted.TLabel").pack(side="left", fill="x", expand=True)

    def _choose(self, role, by_label, pick):
        chosen = by_label[pick.get()]
        reason = ""
        if chosen is None:
            reason = dict(providers.CANDIDATES)[pick.get().removesuffix(MISSING)]
        elif chosen:
            av = self.ctl.provider_status.get(chosen)
            if av is not None and not av.ok:
                reason = f"{providers.spec(chosen).label} is unavailable: {av.reason}"
        if reason:                       # keep the current choice; nothing similar is chosen instead
            self.messages[role] = reason
            self.refresh()
            return
        self._save(role, chosen)

    def _save(self, role, provider_id, effort=None):
        self.messages.pop(role, None)
        try:
            self.ctl.set_profile(role, provider_id, effort)
        except ValueError as e:
            self.messages[role] = str(e)
        self.refresh()
        self.app.agents_changed()

    def _test(self, role):
        try:
            self.ctl.test_agent(role)
            self.messages[role] = "Testing with a made-up message…"
        except (ValueError, RuntimeError) as e:
            self.messages[role] = str(e)
        self.refresh()
        self.app.pump()

    def on_tested(self, data):
        self.messages[data["role"]] = data["message"]
        if self.frame.winfo_exists():
            self.refresh()
