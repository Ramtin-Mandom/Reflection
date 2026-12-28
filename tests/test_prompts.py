"""How feeling, depth and approach reach the main agent (app/prompts.py, app/remote_request.py)."""
import pytest

from app import approaches, prompts, remote_request
from app.domain import Depth, Feeling, SessionSettings, all_combinations


def text(settings, flags=()):
    return remote_request.settings_text(settings, flags)


@pytest.mark.parametrize("settings", all_combinations(), ids=lambda s: s.to_json())
def test_every_combination_is_described(settings):
    out = text(settings)
    assert prompts.FEELING_GUIDE[settings.feeling] in out and prompts.DEPTH_GUIDE[settings.depth] in out
    approach = approaches.resolve(settings.approach)
    assert approach.instruction in out and approach.label in out


def test_tired_deep_stays_short():
    out = text(SessionSettings(Feeling.TIRED, Depth.DEEP, "cbt"))
    assert "one or two short sentences" in out and "Depth: deep" in out and approaches.resolve("cbt").instruction in out


def test_approach_changes_only_its_own_line():
    a, b = (text(SessionSettings(Feeling.SAD, Depth.LIGHT, x)).splitlines() for x in ("act", "narrative"))
    assert [i for i, (x, y) in enumerate(zip(a, b)) if x != y] == [0] and len(a) == len(b)


def test_unknown_approach_resolves_to_default():
    assert approaches.resolve("person_centered").instruction in text(SessionSettings(Feeling.LOST,
                                                                                    approach="retired_style"))


def test_flags_add_safety_guidance():
    s = SessionSettings(Feeling.SAD)
    assert "immediate danger" in text(s, {"danger"}) and "Follow the medical rule" in text(s, {"medical"})
    assert "immediate danger" not in text(s)


def test_the_standing_rules_and_data_boundary_are_in_the_header():
    header = " ".join(remote_request.HEADER.split())
    assert "Never diagnose" in header and "DATA" in header and "pharmacist" in header
