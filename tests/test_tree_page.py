"""The tree on the Contexts page and the previews of an automatic choice. Needs a Tk display; skipped without one.
Temporary storage, synthetic text only."""
import gc
import tkinter as tk
from tkinter import ttk

import pytest

from app import agents, tree_repo
from app.controller import Controller
from app.domain import Feeling
from fakes import FakeProvider, Helper, adapters, settle, use_agents
from test_summary_page import texts


@pytest.fixture
def app(tmp_path):
    from app.ui.app_window import AppWindow
    try:
        root = tk.Tk()
    except tk.TclError as e:
        pytest.skip(f"no display for Tk: {e}")
    root.withdraw()
    main, helper = FakeProvider(), Helper()
    ctl = Controller(str(tmp_path), adapters=adapters(main, helper))
    use_agents(ctl)
    a = AppWindow(root, ctl)
    a.helper = helper
    yield a
    ctl.shutdown()
    root.destroy()
    del a, root
    gc.collect()


def every(widget, kind):
    out = []
    for w in widget.winfo_children():
        out += ([w] if isinstance(w, kind) else []) + every(w, kind)
    return out


def test_an_earlier_profile_places_its_contexts_and_keeps_their_text(app):
    ctl, page = app.ctl, app.pages["contexts"]
    study = ctl.create_context("Study", "Second year.")
    app.show_page("contexts")
    assert "Set up automatic background" in texts(page.frame)
    from app.ui.tree_view import MappingCard
    card = MappingCard(page, [ctl.tree()[study]])
    card.choices[0][1].set("It is my “Education”")
    card._apply()
    assert ctl.tree()[study].seed == "education" and ctl.context(study)["body"] == "Second year."
    assert "Set up automatic background" not in texts(page.frame)


def test_the_open_context_saves_place_description_and_use(app):
    ctl, page = app.ctl, app.pages["contexts"]
    ctl.set_up_tree()
    career = next(n for n in ctl.tree().values() if n.seed == "career")
    child = ctl.add_child_context(career.id, "Internship")
    app.show_page("contexts", select=child)
    names = [w.cget("text") for w in every(page.frame, ttk.Button)]
    assert names.index("Career") + 1 == names.index("Internship")          # a child right after its parent
    from app.ui.tree_view import PlaceForm
    form = PlaceForm(page.body, page, ctl.tree()[child], ctl.tree())
    form.description.insert(0, "The summer job")
    form.use.set("excluded")
    form.place.set("Top level")
    form.save()
    node = ctl.tree()[child]
    assert (node.description, node.use, node.parent) == ("The summer job", "excluded", None)
    form.save()                                                            # nothing changed: no second write
    assert ctl.tree()[child].version == node.version


def test_the_review_shows_what_may_follow_and_why_a_section_was_chosen(app, monkeypatch):
    from app.ui import remote_preview
    ctl = app.ctl
    ctl.compact_directory = False                                          # only here something follows the first request
    ctl.set_up_tree()
    career = next(n for n in ctl.tree().values() if n.seed == "career")
    child = ctl.add_child_context(career.id, "Internship", "The summer job")
    ctl.add_observation([child], "I signed the contract.", "2026-06-01")
    ctl.set_settings(feeling=Feeling.READY)
    ctl.set_route("remote")
    app.conversation.refresh()
    assert app.conversation.ctx_btn.cget("text") == "Context (auto)"
    seen = []

    def look(a, win, focus, parent=None):
        seen.append((texts(win), [w.get("1.0", "end-1c") for w in every(win, tk.Text)]))
        win.destroy()
    monkeypatch.setattr(remote_preview, "_run", look)
    app.helper.picks = ["Career", "Internship"]
    ctl.prepare_remote("I doubt whether signing that contract was wise.")
    remote_preview.review_helper(app, ctl.prepared_helper())
    labels, boxes = seen[-1]
    assert "It may then see these names and descriptions" in labels and any("Career → Internship: The summer job" in b for b in boxes)
    ctl.approve_helper()
    settle(ctl)
    remote_preview.review(app, ctl.prepared)
    assert any("Career → Internship. " in x for x in seen[-1][0])
    assert agents.PURPOSES["selecting"] and tree_repo.SEEDS
