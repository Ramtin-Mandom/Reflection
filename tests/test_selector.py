"""The staged choice of sections: limits, labels and what happens when an answer is late or wrong. No provider, no database."""
import json

import pytest

from app import providers, selector
from app.selector import Card, Directory


def directory(match=()):
    cards = {i: Card(i, n, d, (n,)) for i, n, d in (
        ("p", "Projects", "Personal projects and unfinished ideas"), ("c", "Career", "Work and internships"),
        ("r", "Reflection", "The journaling app and its demo"), ("o", "Other prototypes", "Small experiments"),
        ("i", "Internship", "The summer job"), ("s", "Self", "Confidence and comparisons"))}
    d = Directory(cards, ["s", "c", "p"], {"p": ["r", "o"], "c": ["i"]})
    return selector.with_matches(d, match)


def answer(primary=(), secondary=(), inspect=(), evidence="recent", new=False):
    return {"primary": list(primary), "secondary": list(secondary), "inspect_children": list(inspect), "evidence": evidence,
            "something_new": new}


def walk(message, answers, d=None, budget=selector.NORMAL, active=(), now=None):
    d, seen = d or directory(), []

    def ask(m, seconds):
        seen.append((json.loads(m.text), m, seconds))
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a(m) if callable(a) else a
    first = selector.going_on(message, d, budget, active) if active else selector.opening(message, d, budget)
    kw = {"now": now} if now else {}
    return selector.run(ask, message, d, budget, first, active, **kw), seen


def test_the_roots_first_then_the_children_of_the_chosen_branch():
    out, seen = walk("I keep adding features instead of showing it.", [answer(["R3"], inspect=["R3"]), answer(["S1"])])
    assert out.ids == ["r"] and out.calls == 2 and out.answered and not out.stopped
    assert list(seen[0][0]["menu"]) == ["sections"] and seen[0][0]["menu"]["sections"]["R3"]["has"] == "subsections"
    assert "Internship" not in seen[1][1].text                            # only the chosen branch is opened


def test_a_vague_opener_selects_nothing_and_a_named_child_needs_no_second_call():
    out, seen = walk("I feel stuck.", [answer()])
    assert out.ids == [] and out.answered and out.calls == 1
    out, seen = walk("What is left to do for Reflection?", [answer(["R3"], inspect=["R3"])])
    assert out.ids == ["r"] and out.calls == 1


def test_the_parent_stays_when_no_child_fits():
    out, _ = walk("An idea for a board game", [answer(["R3"], ["R2"], ["R3", "R2"]), answer(["P1"], ["S3"])])
    assert out.ids == ["p", "i"]


@pytest.mark.parametrize("wrong", [providers.ProviderError("timeout"), answer(["R9"]), {"primary": "R1"}, "R1"])
def test_an_unusable_answer_adds_nothing_and_keeps_what_was_chosen(wrong):
    out, _ = walk("What about my plans?", [wrong])
    assert out.ids == [] and not out.answered and out.stopped
    out, _ = walk("What about my plans?", [answer(["R3"], inspect=["R3"]), wrong])
    assert out.ids == ["p"] and out.answered and out.stopped


def test_all_calls_share_one_deadline():
    clock = iter([0.0, 0.0, 3.0, 4.8, 4.8])
    out, seen = walk("What about my plans?", [answer(["R3"], inspect=["R3"]), answer(["S1"])], now=lambda: next(clock))
    assert out.stopped == "timeout" and out.ids == ["p"] and len(seen) == 1
    late = iter([0.0, 0.0, 5.5])
    out, _ = walk("What about my plans?", [answer(["R3"])], now=lambda: next(late))
    assert out.ids == [] and out.stopped == "timeout"


def test_going_on_asks_once_and_a_new_topic_starts_from_the_roots():
    out, seen = walk("And the internship offer?", [answer(["A1"])], active=["p"])
    assert out.ids == ["p"] and out.calls == 1 and set(seen[0][0]["menu"]) == {"the conversation is here", "under Projects"}
    out, seen = walk("I compare myself with others.", [answer(new=True), answer(["R1"])], active=["p"])
    assert out.ids == ["s"] and out.fresh and out.calls == 2


def test_more_branches_only_in_deep():
    three = answer(["R1"], ["R2", "R3"])
    assert walk("All of it", [three])[0].ids == ["s", "c"]
    assert walk("All of it", [three], budget=selector.DEEP)[0].ids == ["s", "c", "p"]


def test_a_wide_branch_shows_the_fitting_children_and_says_that_some_are_missing():
    cards = {"p": Card("p", "Projects", "x")} | {f"k{n}": Card(f"k{n}", f"Child {n}", "garden shed" if n == 11 else "something")
                                                 for n in range(12)}
    d = Directory(cards, ["p"], {"p": [f"k{n}" for n in range(12)]})
    out, seen = walk("How is the garden shed?", [answer(["R1"], inspect=["R1"]), answer()], d)
    under = seen[1][0]["menu"]["under Projects"]
    assert len(under) == selector.CHILDREN and any(c["name"] == "Child 11" for c in under.values()) and seen[1][0]["not_shown"] == 4
    assert out.left_out == 4 and out.ids == ["p"]
    tight = selector.Budget(directory_tokens=60)
    assert selector.opening("x", directory(), tight).left_out > 0


def test_only_a_fitting_connection_is_followed_and_never_more_than_allowed():
    d = directory()
    d.neighbors = {"r": [Card("s", "Self", "Confidence", reason="showing unfinished work"), Card("i", "Internship", "", reason="same tools")]}
    out, seen = walk("I'm worried they will judge the demo", [answer(["A1"], ["N1", "N2"])], d, selector.DEEP, active=["r"])
    assert out.neighbors == {"s": "r", "i": "r"}
    out, seen = walk("I'm worried they will judge the demo", [answer(["N1"], ["N2"])], d, active=["r"])
    assert list(out.neighbors) == ["s"] and out.ids == ["s"]
    assert seen[0][0]["menu"]["connected, and may fit this message"]["N1"]["why connected"] == "showing unfinished work"


def test_a_local_match_marks_the_root_above_it_and_says_nothing_else():
    first = selector.opening("Whose projector do I have?", directory(["i"]), selector.NORMAL)
    menu = json.loads(first.text)["menu"]["sections"]
    assert [c["name"] for c in menu.values() if c.get("possible_match")] == ["Career"] and "Internship" not in first.text


def test_the_last_call_also_offers_what_lies_below_the_subsections():
    d = Directory({"p": Card("p", "Projects"), "b": Card("b", "Boat"), "s": Card("s", "Sails"), "h": Card("h", "House")}, ["p"], {"p": ["b", "h"], "b": ["s"]})
    out, seen = walk("The seam of the mainsail", [answer(["R1"], inspect=["R1"]), answer(["S3"])], d)
    assert seen[1][0]["menu"]["under Projects → Boat"] == {"S3": {"name": "Sails"}} and out.ids == ["s"] and out.calls == 2


# ---------------------------------------------------------------- roots and subsections in one request

def journal(many=3, **more):
    """A tree with an empty root, one that only holds subsections, and one with notes of its own."""
    cards = {"e": Card("e", "Education", "Courses", ("Education",), notes=selector.EMPTY), "p": Card("p", "Projects", "Hobbies", ("Projects",), notes=selector.INSIDE),
             "h": Card("h", "Health", "Sleep and sport", ("Health",))}
    cards |= {f"k{n}": Card(f"k{n}", f"Thing {n}", "something to build", ("Projects", f"Thing {n}")) for n in range(many)}
    cards["b"] = Card("b", "Boat", "The rowing boat and its planks", ("Projects", "Boat"))
    return Directory(cards, ["e", "p", "h"], {"p": [*(f"k{n}" for n in range(many)), "b"]}, **more)


def compact(message, d, budget=selector.NORMAL):
    return selector.opening(message, d, budget, compact=True)


def test_a_compact_menu_shows_roots_and_subsections_and_says_where_nothing_is():
    m = compact("How many planks are new?", journal())
    menu = json.loads(m.text)["menu"]
    assert list(menu) == ["sections", "under Projects"] and m.left_out == 0
    assert menu["sections"]["R1"]["notes"] == selector.EMPTY and menu["sections"]["R2"]["notes"] == selector.INSIDE and "notes" not in menu["sections"]["R3"]
    assert "has" not in menu["sections"]["R2"]                            # everything below it is listed already
    staged = json.loads(selector.opening("x", journal(), selector.NORMAL).text)["menu"]
    assert list(staged) == ["sections"] and staged["sections"]["R2"]["has"] == "subsections"


def test_a_compact_menu_that_is_too_long_keeps_every_root_and_the_fitting_subsections():
    d = journal(30)
    m = compact("How many planks of the boat are new?", d, selector.Budget(directory_tokens=130))
    menu = json.loads(m.text)
    assert len(menu["menu"]["sections"]) == 3 and m.tokens <= 130
    assert "Boat" in [c["name"] for c in menu["menu"]["under Projects"].values()] and menu["not_shown"] == m.left_out > 0
    assert menu["menu"]["sections"]["R2"]["has"] == "subsections"         # the others can still be reached in a second call


def test_empty_subsections_leave_the_menu_before_those_with_notes():
    d = journal(12)
    for n in range(8):
        d.cards[f"k{n}"] = selector.replace(d.cards[f"k{n}"], notes=selector.EMPTY)
    names = [c["name"] for c in json.loads(compact("x", d).text)["menu"]["under Projects"].values()]
    assert len(names) == selector.CHILDREN and {"Thing 8", "Thing 9", "Thing 10", "Thing 11", "Boat"} <= set(names)


def test_one_compact_answer_is_enough_and_the_empty_parent_takes_no_place():
    d = journal()
    asked = []
    m = compact("What about the planks and my sleep?", d)
    label = next(k for k, i in m.labels.items() if i == "b")
    out = selector.run(lambda m, s: asked.append(m) or answer(["R2"], [label, "R3"], ["R2"]), "What about the planks and my sleep?", d, selector.NORMAL, m)
    assert out.ids == ["b", "h"] and out.calls == len(asked) == 1 and not out.stopped


def test_the_mark_of_a_match_stands_where_the_note_is():
    d = selector.with_matches(journal(), ["b"])
    menu = json.loads(compact("Whose saw?", d).text)["menu"]
    marked = [c["name"] for group in menu.values() for c in group.values() if c.get("possible_match")]
    assert marked == ["Boat"]
    assert json.loads(selector.opening("Whose saw?", d, selector.NORMAL).text)["menu"]["sections"]["R2"]["possible_match"] is True


def test_two_sections_of_one_name_keep_their_subsections_apart():
    cards = {"a": Card("a", "Home", "", ("Home",)), "x": Card("x", "Garden", "", ("Home", "Garden")), "b": Card("b", "Club", "", ("Club",)), "y": Card("y", "Garden", "", ("Club", "Garden")),
             "x1": Card("x1", "Beans", "", ("Home", "Garden", "Beans")), "y1": Card("y1", "Roses", "", ("Club", "Garden", "Roses"))}
    m = compact("x", Directory(cards, ["a", "b"], {"a": ["x"], "b": ["y"], "x": ["x1"], "y": ["y1"]}))
    shown = {c["name"] for group in json.loads(m.text)["menu"].values() for c in group.values()}
    assert {"Beans", "Roses"} <= shown and len(m.labels) == 6


def test_a_connection_in_a_compact_menu_counts_only_beside_its_section():
    near = {"b": [selector.replace(journal().cards["h"], reason="long evenings of work")]}
    d = journal(neighbors=near)
    m = compact("The planks again", d)
    boat, link = (next(k for k, i in m.labels.items() if i == want and k[0] == kind) for want, kind in (("b", "S"), ("h", "N")))
    out = selector.run(lambda m, s: answer([boat], [link]), "The planks again", d, selector.NORMAL, m)
    assert out.ids == ["b", "h"] and out.neighbors == {"h": "b"} and out.calls == 1


def test_one_section_under_two_labels_takes_one_place_and_keeps_the_connection():
    cards = journal().cards
    near = {"b": [selector.replace(cards["h"], reason="long evenings of work")], "h": [selector.replace(cards["b"], reason="long evenings of work")]}
    d = journal(neighbors=near)
    m = compact("The planks again", d)
    at = {(k[0], i): k for k, i in m.labels.items()}
    for own in ([at["S", "b"]], [at["S", "b"], at["R", "h"]]):            # both ends of a connection are offered as connected, too
        out = selector.run(lambda m, s: answer(own, [at["N", "b"], at["N", "h"]]), "The planks again", d, selector.NORMAL, m)  # noqa: B023
        assert out.ids == ["b", "h"] and out.neighbors == {"h": "b"} and out.calls == 1


# ---------------------------------------------------------------- an answer that is valid and leads nowhere

def test_a_chosen_section_without_notes_gives_way_to_the_fitting_one_below_it():
    slow = providers.ProviderError("unknown", "no answer in time", timed_out=True)
    out, _ = walk("How many planks are new?", [answer(["R2"], inspect=["R2"]), slow], journal())
    assert out.ids == ["b"] and out.settled == {"b": "p"} and out.stopped == "timeout" and out.cut == 1 and not out.hollow
    out, _ = walk("Whose saw is it?", [answer(["R2"])], selector.with_matches(journal(), ["k1"]))
    assert out.ids == ["k1"]
    out, _ = walk("The hammering", [answer(["R2"])], journal(weight={"k2": 0.6}))
    assert out.ids == ["k2"]


def test_without_a_sign_the_section_stays_and_is_known_to_hold_nothing():
    out, _ = walk("Something else", [answer(["R2"], ["R1"])], journal(weight={"k2": 0.1}))
    assert out.ids == ["p", "e"] and out.hollow == ["p", "e"] and not out.settled
    out, _ = walk("How is my boat, and my health?", [answer(["R3"])], journal())
    assert out.ids == ["h"] and not out.settled                           # nothing outside the choice is added, however well it fits


def test_running_out_of_time_is_not_a_failure():
    late, broken = providers.ProviderError("unknown", "no answer in time", timed_out=True), providers.ProviderError("unknown", "the answer broke off")
    assert walk("x", [late])[0].stopped == "timeout" and walk("x", [broken])[0].stopped == "failed" and walk("x", [broken])[0].cut == 0


def test_no_second_call_when_less_time_is_left_than_the_first_one_took():
    clock = iter([0.0, 0.0, 4.0, 4.0])
    out, seen = walk("What about my plans?", [answer(["R3"], inspect=["R3"]), answer(["S1"])], now=lambda: next(clock))
    assert len(seen) == 1 and out.stopped == "timeout" and out.cut == 0 and out.ids == ["p"]
    clock = iter([0.0, 0.0, 2.0, 2.0, 4.0])
    assert walk("What about my plans?", [answer(["R3"], inspect=["R3"]), answer(["S1"])], now=lambda: next(clock))[0].ids == ["r"]
