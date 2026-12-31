"""Desktop rehearsal and temporary follow-up UI."""
import tkinter as tk
from dataclasses import replace
from tkinter import simpledialog, ttk

from app import dictation, providers, safety, second_take as st
from app.ui import remote_preview
from app.ui.widgets import ScrollPage, WrapLabel, flow_buttons


def review(app, owner, request, approve):
    """Show exactly what the selected adapter will receive."""
    t = app.theme
    win = remote_preview._dialog(app, "Review temporary request")
    spec = providers.spec(owner.destination.get("provider"))
    if spec:
        text = (f"{providers.describe(spec, owner.destination['effort'])}. The client is asked to skip its "
                "normal transcript. Your provider can still retain the request under its account terms.")
        WrapLabel(win, text=text).pack(fill="x", padx=t.s(12), pady=t.s(10))
    box = remote_preview.text_box(t, win, request.system + "\n\n" + request.prompt, 16, editable=False)
    box.pack(fill="both", expand=True, padx=t.s(12))
    bar = ttk.Frame(win)
    bar.pack(fill="x", padx=t.s(12), pady=t.s(10))

    def send():
        try:
            approve(request)
        except (ValueError, RuntimeError) as exc:
            app.announce(str(exc))
        win.destroy()

    ttk.Button(bar, text="Send reviewed request", command=send, style="Accent.TButton").pack(side="right")
    ttk.Button(bar, text="Keep editing", command=win.destroy).pack(side="right")
    remote_preview._run(app, win, box)
    if owner.prepared is request:
        owner.prepared = None
    app.pump()


class SecondTakePage:
    def __init__(self, parent, app):
        self.app, self.ctl, self.t = app, app.ctl, app.theme
        t = self.t
        self.frame = t.frame(parent)
        self.heading = ttk.Label(self.frame, text="Second Take · Simulation", style="Heading.TLabel", takefocus=True)
        self.heading.pack(fill="x", padx=t.s(12), pady=(t.s(12), t.s(4)))
        top = ttk.Frame(self.frame)
        top.pack(fill="x", padx=t.s(12))
        flow_buttons(top, [
            ttk.Button(top, text="Leave now", command=lambda: app.finish_practice_page()),
            ttk.Button(top, text="Finish practice", command=self.finish),
            ttk.Button(top, text="New practice", command=self.new_practice),
            ttk.Button(top, text="Help", command=self.help),
        ], t.s(6))
        self.scroll = ScrollPage(self.frame, t)
        self.scroll.outer.pack(fill="both", expand=True)
        parent = self.scroll.body
        self.setup_button = ttk.Button(parent, text="Hide setup", command=self.toggle_setup)
        self.setup_button.pack(anchor="w")
        self.setup = ttk.Frame(parent)
        self.setup.pack(fill="x", pady=t.s(5))
        self.setup.columnconfigure(1, weight=1)
        self.variables = {}
        for row, (key, label, choices) in enumerate((
                ("mode", "Mode", st.MODES), ("role", "Role", ()), ("situation", "Situation", ()),
                ("objective", "Objective", ()), ("limits", "Boundaries", ()),
                ("knowledge", "What the counterpart knows or your own Mirror examples", ()),
                ("difficulty", "Difficulty", st.DIFFICULTIES))):
            WrapLabel(self.setup, text=label, wraplength=t.s(130)).grid(row=row, column=0, sticky="ew", padx=t.s(4))
            var = self.variables[key] = tk.StringVar()
            widget = ttk.Combobox(self.setup, values=choices, textvariable=var, state="readonly") if choices else ttk.Entry(self.setup, textvariable=var)
            widget.grid(row=row, column=1, sticky="ew", pady=t.s(2))
        self.feedback = tk.BooleanVar()
        ttk.Checkbutton(self.setup, text="Feedback after each attempt", variable=self.feedback).grid(
            row=len(self.variables), column=0, columnspan=2, sticky="w")
        self.setup_controls = ttk.Frame(parent)
        self.setup_controls.pack(fill="x")
        flow_buttons(self.setup_controls, [
            ttk.Button(self.setup_controls, text="What sources will be used?", command=self.sources),
            ttk.Button(self.setup_controls, text="Apply setup", command=self.apply_setup),
            ttk.Button(self.setup_controls, text="Local starter", command=self.starter),
            ttk.Button(self.setup_controls, text="Start with agent", command=lambda: self.request("opening")),
        ], t.s(5))
        self.label = WrapLabel(parent, text="", style="Muted.TLabel")
        self.label.pack(fill="x", pady=t.s(8))
        self.transcript = remote_preview.text_box(t, parent, "", 9, editable=False)
        self.transcript.pack(fill="x")
        self.coach = WrapLabel(parent, text="")
        self.coach.pack(fill="x", pady=t.s(6))
        self.input = remote_preview.text_box(t, parent, "", 3)
        self.input.pack(fill="x")
        self.controls = ttk.Frame(parent)
        self.controls.pack(fill="x")
        flow_buttons(self.controls, [ttk.Button(self.controls, text=label, command=fn) for label, fn in (
            ("Send", lambda: self.request("actor")), ("Try locally", self.local_turn),
            ("Dictate", self.dictate), ("Pause / Resume", self.pause), ("Stop", self.stop),
            ("Ask for a hint", lambda: self.request("hint")), ("Coach me here", lambda: self.request("coach")),
            ("Show alternatives", lambda: self.request("alternatives")), ("Rewind", self.rewind),
            ("Try another response", self.rewind), ("Compare attempts", self.compare),
            ("Switch perspective", self.swap), ("Rate comfort", self.rate_comfort), ("Continue Mirror", self.continue_mirror),
            ("Why did the mirror say that?", self.why), ("That doesn't sound like me", self.correct),
        )], t.s(5))
        self.finish_area = ttk.Frame(parent)
        self.evaluation = WrapLabel(self.finish_area, text="")
        self.evaluation.pack(fill="x")
        self.takeaway = remote_preview.text_box(t, self.finish_area, "", 3)
        self.takeaway.pack(fill="x")
        buttons = ttk.Frame(self.finish_area)
        buttons.pack(fill="x")
        flow_buttons(buttons, [
            ttk.Button(buttons, text="Evaluate / Retry", command=lambda: self.request("evaluation")),
            ttk.Button(buttons, text="Return with my takeaway", command=self.deliver),
            ttk.Button(buttons, text="Return without result", command=lambda: app.finish_practice_page()),
        ], t.s(5))
        self.owner = self.capture = self.rendered = None
        self.setup_shown = True
        self.last_takeaway = ""

    @staticmethod
    def _get(box):
        return box.get("1.0", "end-1c")

    @staticmethod
    def _put(box, text, readonly=False):
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", text)
        if readonly:
            box.configure(state="disabled")

    def refresh(self, **_):
        p = self.ctl.practice
        if p is None:
            return
        if self.owner != p.id:
            self.owner, self.capture, self.rendered = p.id, None, None
            self.last_takeaway = ""
            self._put(self.input, "")
            self._put(self.takeaway, "")
            self.sync_setup()
            self.show_setup(p.active is None)
            self.scroll.to_top()
        self.update()

    def sync_setup(self):
        scene = self.ctl.practice.scene
        for key, var in self.variables.items():
            var.set(getattr(scene, key))
        self.feedback.set(scene.feedback)

    def show_setup(self, shown):
        self.setup_shown = shown
        self.setup_button.configure(text="Hide setup" if shown else "Edit setup and sources")
        if shown:
            self.setup.pack(fill="x", before=self.label, pady=self.t.s(5))
            self.setup_controls.pack(fill="x", before=self.label)
        else:
            self.setup.pack_forget()
            self.setup_controls.pack_forget()

    def toggle_setup(self):
        self.show_setup(not self.setup_shown)

    def new_practice(self):
        def run():
            p = self.ctl._practice()
            if (p.active is not None or p.takeaway or self._get(self.input).strip()) and self.app.choose(
                    "Start a new practice?", "Starting fresh releases this exercise.",
                    ["Start fresh", "Keep practicing"]) != "Start fresh":
                return
            self.ctl.pause_practice()
            self.ctl._reset_practice(p)
            p.scene, p.sources = st.Scene(), ()
            self.discard_widgets()
            self.refresh()
        self.run(run)

    def discard_widgets(self):
        for var in self.variables.values():
            var.set("")
        for box in (self.input, self.takeaway):
            self._put(box, "")
        self._put(self.transcript, "", readonly=True)
        for label in (self.label, self.coach, self.evaluation):
            label.configure(text="")
        self.owner = self.capture = self.rendered = None
        self.last_takeaway = ""

    def update(self):
        p = self.ctl.practice
        if p is None:
            return
        self.label.configure(text=p.error or ("Waiting for the selected main agent…" if p.token else
                             f"{p.status.title()} · {p.scene.difficulty} · {p.scene.objective}"))
        mirror = p.scene.mode == st.MODES[-1]
        view = tuple((n.speaker, n.text) for n in p.path())
        if view != self.rendered:
            self._put(self.transcript, "\n\n".join(
                f"{speaker}{' · Simulated' if speaker not in ('You', 'Simulated self', 'Hypothetical response') else ''}\n{text}"
                for speaker, text in view), readonly=True)
            self.transcript.see("end")
            self.rendered = view
        self.coach.configure(text=f"Reflection · Coach\n{p.coaching}" if p.coaching else "")
        self.heading.configure(text="Second Take · Simulated self" if mirror else "Second Take · Simulation")
        if p.status in ("finishing", "result"):
            self.controls.pack_forget()
            self.finish_area.pack(fill="x", pady=self.t.s(10))
            self.evaluation.configure(text=p.evaluation or "Write your takeaway or ask for an evaluation.")
            if p.takeaway != self.last_takeaway:
                self._put(self.takeaway, p.takeaway)
                self.last_takeaway = p.takeaway
        else:
            self.finish_area.pack_forget()
            if not self.controls.winfo_manager():
                self.controls.pack(fill="x")

    def run(self, action):
        try:
            action()
        except (ValueError, RuntimeError, dictation.DictationError) as exc:
            self.app.announce(str(exc))
            if "open Help" in str(exc):
                self.help()
        self.update()

    def apply_setup(self):
        self.run(self._apply_setup)

    def _apply_setup(self):
        p = self.ctl._practice()
        scene = st.Scene(**{key: var.get().strip() for key, var in self.variables.items()}, feedback=self.feedback.get())
        if p.active is not None and any(getattr(p.scene, key) != getattr(scene, key)
                for key in ("mode", "role", "situation", "objective", "limits", "knowledge")):
            if self.app.choose("Start a fresh scene?", "Changing these facts starts a fresh scene.",
                               ["Start fresh", "Keep current"]) != "Start fresh":
                self.sync_setup()
                raise ValueError("The current scene is still open.")
        self.ctl.edit_practice(scene)

    def request(self, task):
        def run():
            if task in ("opening", "actor"):
                self._apply_setup()
            text = self._get(self.input) if task == "actor" else self._get(self.takeaway) if task == "evaluation" else ""
            p = self.ctl._practice()
            request = self.ctl.prepare_practice(task, text)
            review(self.app, p, request, self.ctl.approve_practice)
        self.run(run)

    def on_changed(self):
        p = self.ctl.practice
        if p and p.active is not None:
            path = p.path()
            if len(path) == 1 and not p.error:
                self.show_setup(False)
            if len(path) >= 2 and path[-2].speaker == "You" and path[-2].text == self._get(self.input).strip():
                self._put(self.input, "")
        elif p and p.status == "result":
            self.sync_setup()
            self._put(self.input, "")
        self.update()

    def starter(self):
        def run():
            self._apply_setup()
            labels = list(st.STARTERS)
            choice = self.app.choose("Local starter", "Choose one skill to try.", labels)
            if choice in labels:
                self.ctl.start_local_practice(choice)
                self.sync_setup()
                self.show_setup(False)
        self.run(run)

    def local_turn(self):
        def run():
            self.ctl.local_practice_response(self._get(self.input))
            self._put(self.input, "")
        self.run(run)

    def pause(self):
        def run():
            p = self.ctl._practice()
            if p.status == "paused":
                p.status = "acting"
            else:
                self.ctl.pause_practice()
        self.run(run)

    def stop(self):
        self.run(self.ctl.pause_practice)

    def finish(self):
        self.run(self.ctl.finish_practice)
        self.takeaway.focus_set()

    def deliver(self):
        self.run(lambda: self.app.finish_practice_page(self._get(self.takeaway)))

    def help(self):
        self.stop()
        self.app.finish_practice_page()
        if self.app.page_name == "conversation":
            self.app.conversation.show_help()
        else:
            win = remote_preview._dialog(self.app, "Help")
            _, bar, _ = remote_preview._page(self.app, win, "Help", True)
            button = ttk.Button(bar, text="Close", command=win.destroy)
            button.pack(side="right")
            remote_preview._run(self.app, win, button)

    def rewind(self):
        def run():
            p = self.ctl._practice()
            points = [i for i, node in p.nodes.items() if node.speaker != "You"]
            if not points:
                raise ValueError("Begin the scene to choose a decision point.")
            labels = {f"{i} · {p.nodes[i].text[:80]}": i for i in points[-12:]}
            choice = self.app.choose("Rewind", "Choose a decision point.", list(labels))
            if choice in labels:
                p.drafts[p.active] = self._get(self.input)
                self.ctl.rewind_practice(labels[choice])
                self._put(self.input, p.drafts.get(p.active, ""))
                self.sync_setup()
        self.run(run)

    def compare(self):
        def run():
            p = self.ctl._practice()
            if not p.heads:
                raise ValueError("There are no attempts to compare yet.")
            descriptions = []
            for i, node in enumerate(p.heads):
                path = p.path(node)
                lines = [n.text for n in path if n.speaker == "You"]
                conditions = " → ".join(dict.fromkeys(n.scene.difficulty for n in path))
                descriptions.append(f"Attempt {chr(65+i)} · {conditions}\n" +
                                    ("\n".join(lines[-3:]) if lines else "No response yet.") +
                                    f"\nComfort you reported · {p.comfort.get(node, 'Unknown')}")
            labels = [f"Open {chr(65+i)}" for i in range(len(p.heads))]
            others = [i for i in range(len(p.heads)) if i != p.branch]
            choices = labels + [f"Release {chr(65+i)}" for i in others]
            choice = self.app.choose("Compare attempts", "\n\n".join(descriptions), choices)
            if choice not in choices:
                return
            choice = choices.index(choice)
            if choice < len(labels):
                p.drafts[p.active] = self._get(self.input)
                self.ctl.rewind_practice(p.heads[choice], choice)
                self._put(self.input, p.drafts.get(p.active, ""))
                self.sync_setup()
            else:
                self.ctl.pause_practice()
                p.release(others[choice-len(labels)])
        self.run(run)

    def rate_comfort(self):
        def run():
            p = self.ctl._practice()
            if p.branch is None:
                raise ValueError("Select a current attempt first.")
            rating = simpledialog.askinteger("Comfort", "How comfortable did this attempt feel, from 1 to 10?",
                                             minvalue=1, maxvalue=10, parent=self.frame)
            if rating is not None:
                p.comfort[p.heads[p.branch]] = rating
        self.run(run)

    def swap(self):
        def run():
            p = self.ctl._practice()
            p.drafts[p.active] = self._get(self.input)
            self.ctl.switch_practice_perspective()
            self._put(self.input, p.drafts.get(p.active, ""))
            self.sync_setup()
        self.run(run)

    def continue_mirror(self):
        self.run(lambda: self._continue_mirror())

    def _continue_mirror(self):
        p = self.ctl._practice()
        p.mirror_continue_at += 4
        p.error = ""

    def why(self):
        def run():
            p = self.ctl._practice()
            refs = p.path()[-1].sources if p.active is not None else ()
            text = "\n\n".join(p.sources[int(ref[1:])-1].text for ref in refs)
            self.app.choose("Why did the mirror say that?", text or "This line is a hypothetical possibility.", ["Close"])
        self.run(run)

    def correct(self):
        def run():
            p = self.ctl._practice()
            text = simpledialog.askstring("Correct the portrayal", "What would sound more like you?", parent=self.frame)
            if text:
                self.ctl.edit_practice(replace(p.scene, knowledge=text))
                self.sync_setup()
                self._put(self.input, "")
        self.run(run)

    def sources(self, person=None):
        def run():
            self._apply_setup()
            p = self.ctl._practice()
            win = remote_preview._dialog(self.app, "What this practice will use")
            scroll = ScrollPage(win, self.t)
            scroll.outer.pack(fill="both", expand=True)
            WrapLabel(scroll.body, text="Select up to five permitted excerpts. Edit an excerpt to remove names or details. "
                      "Changing sources starts a fresh portrayal.").pack(fill="x")
            people = {f"{p['person'].name} · {i+1}": p["person"].id
                      for i, p in enumerate(self.ctl.people()) if p["person"].type == "person"}
            if people:
                names = ttk.Combobox(scroll.body, values=["All permitted sources", *people], state="readonly")
                names.set(next((k for k, v in people.items() if v == person), "All permitted sources"))
                names.pack(fill="x")
                def pick(_):
                    win.destroy()
                    self.sources(people.get(names.get()))
                names.bind("<<ComboboxSelected>>", pick)
            selected = {source.key: source for source in p.sources}
            rows = {}
            for source in [*p.sources, *(s for s in self.ctl.practice_sources(person) if s.key not in selected)]:
                chosen = tk.BooleanVar(value=source.key in selected)
                origin = "People excerpt" if source.origin.startswith("People · ") else source.origin
                ttk.Checkbutton(scroll.body, text=f"{origin} · {source.date}", variable=chosen).pack(anchor="w")
                box = remote_preview.text_box(self.t, scroll.body, source.text, 2)
                box.pack(fill="x")
                rows[source.key] = (source, chosen, box)

            def apply():
                sources = [replace(source, text=self._get(box).strip()) for source, on, box in rows.values()
                           if on.get() and self._get(box).strip()]
                if any(len(source.text) > 320 for source in sources):
                    self.app.announce("Keep each excerpt within 320 characters.")
                    return
                try:
                    self.ctl.set_practice_sources(sources)
                except ValueError as exc:
                    self.app.announce(str(exc))
                    return
                win.destroy()

            button = ttk.Button(win, text="Use selected excerpts", command=apply)
            button.pack(pady=self.t.s(8))
            remote_preview._run(self.app, win, button)
        self.run(run)

    def dictate(self):
        def run():
            p = self.ctl._practice()
            if self.capture and self.ctl.dictation_state() == "recording":
                self.input.mark_set("practice-dictation", "insert")
                self.ctl.stop_dictation()
            elif not self.ctl.dictation_state():
                self.capture = (self.ctl.start_dictation(), p.id, p.generation, p.active)
                self.app.announce("Recording. Press Dictate again to stop.")
                self._watch_capture(self.capture)
            self.app.pump()
        self.run(run)

    def _watch_capture(self, capture):
        if capture is not self.capture or self.ctl.dictation_state() != "recording":
            return
        if self.ctl.dictation_full():
            self.dictate()
        else:
            self.frame.after(250, self._watch_capture, capture)

    def on_dictation(self, event):
        if not self.capture or self.capture[0] != event.data.get("id"):
            return False
        capture, self.capture = self.capture, None
        p = self.ctl.practice
        if (p and capture[1:] == (p.id, p.generation, p.active)
                and self.app.page_name == "second_take" and event.kind == "dictation_done"):
            self.input.insert("practice-dictation", event.data["text"])
        elif self.app.page_name == "second_take" and event.kind == "dictation_failed":
            self.app.announce("Dictation could not be transcribed. Your response is still here.")
        return True


def followup(app, item):
    """Use a separate RAM-only question field beside an ordinary saved chat."""
    text = simpledialog.askstring("Temporary · Uses practice takeaway", "What would you like to ask?",
                                  initialvalue=item.question, parent=app.root)
    if not text:
        return
    item.question = text
    if safety.danger_cue(text) or safety.medical_request(text):
        app.conversation.show_help()
        return
    try:
        request = app.ctl.prepare_practice_followup(item, text)
        review(app, item, request, lambda req: app.ctl.approve_practice_followup(item, req))
    except ValueError as exc:
        app.announce(str(exc))
