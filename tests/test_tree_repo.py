"""The tree of contexts: starting sections, the mapping review for an existing profile, exclusion and deletion. Synthetic only."""
import pytest

from app import contexts_repo, goals_repo, tree_repo


def by_name(conn):
    return {n.name: n for n in tree_repo.nodes(conn).values()}


def test_an_empty_profile_gets_ten_sections_once(conn):
    assert tree_repo.seed_new_profile(conn) is True
    tree = by_name(conn)
    assert len(tree) == 10 and all(n.use == "auto" and n.parent is None and n.description for n in tree.values())
    contexts_repo.update_context(conn, tree["Career"].id, name="Work")
    contexts_repo.delete_context(conn, tree["Family"].id)
    assert tree_repo.seed_new_profile(conn) is False                     # neither a renamed nor a removed one comes back
    assert "Career" not in by_name(conn) and "Family" not in by_name(conn) and len(by_name(conn)) == 9


def test_an_existing_section_survives_and_is_never_placed_by_its_name(conn):
    study = contexts_repo.create_context(conn, "Study", "Second-year courses.")
    family = contexts_repo.create_context(conn, "Family", "My own text.")
    goal = goals_repo.create_goal(conn, "Pass the exam", [study])
    assert tree_repo.seed_new_profile(conn) is False
    assert [(n.name, n.placed, n.use) for n in tree_repo.nodes(conn).values()] == [("Family", False, "manual"), ("Study", False, "manual")]
    missing = tree_repo.apply_mapping(conn, {study: ("root", "education")})
    tree = by_name(conn)
    assert missing == ["Family"] and not tree["Family"].placed           # the same name is not a decision
    assert "Education" not in tree and tree["Study"].seed == "education" and len(tree) == 10
    kept = contexts_repo.get_context(conn, study)
    assert (kept["body"], kept["version"]) == ("Second-year courses.", 1) and goals_repo.goal_context_ids(conn, goal) == [study]
    tree_repo.apply_mapping(conn, {family: ("root", "family")})
    assert by_name(conn)["Family"].seed == "family" and len(by_name(conn)) == 10


def test_mapping_refuses_two_sections_for_one_place(conn):
    a, b = contexts_repo.create_context(conn, "A"), contexts_repo.create_context(conn, "B")
    with pytest.raises(ValueError):
        tree_repo.apply_mapping(conn, {a: ("root", "career"), b: ("root", "career")})
    tree_repo.apply_mapping(conn, {a: ("root", "career"), b: ("under", "career")})
    assert tree_repo.nodes(conn)[b].path == ("A", "B")


def test_an_excluded_parent_closes_its_children_also_when_it_is_deleted(conn):
    tree_repo.seed_new_profile(conn)
    top = by_name(conn)["Projects & Aspirations"].id
    child = tree_repo.add_child(conn, top, "Prototype", "The demo")
    assert tree_repo.nodes(conn)[child].use == "auto"
    tree_repo.place(conn, top, None, use="excluded")
    assert tree_repo.nodes(conn)[child].use == "excluded" and tree_repo.excluded(tree_repo.nodes(conn)) == {top, child}
    contexts_repo.delete_context(conn, top)
    assert tree_repo.nodes(conn)[child].use == "excluded" and tree_repo.nodes(conn)[child].parent is None


def test_a_section_cannot_end_up_under_itself_and_stale_edits_are_refused(conn):
    tree_repo.seed_new_profile(conn)
    top = by_name(conn)["Career"].id
    child = tree_repo.add_child(conn, top, "Internship")
    with pytest.raises(ValueError):
        tree_repo.place(conn, top, child)
    version = tree_repo.nodes(conn)[child].version
    tree_repo.place(conn, child, top, description="The summer one", expected_version=version)
    with pytest.raises(contexts_repo.ContextConflict):
        tree_repo.place(conn, child, top, description="late", expected_version=version)
