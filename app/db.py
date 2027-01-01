"""SQLite schema and connections for the reflection database.

Only the application controller opens these connections. Saved sessions, goals, contexts and
approved memory live in the on-disk database. Session-only chats use an in-memory
database with the same schema, so they disappear when the app closes. That includes their
pending proposals and provider conversation ID. The `redactions` table holds placeholders that earlier
versions wrote before a remote send; nothing writes it now, and it is deleted with its session.

Schema changes: raise SCHEMA_VERSION, change SCHEMA so a fresh database is created at the new
version, and add a `_migrate_<n>` step to MIGRATIONS that upgrades the previous version in place.
"""
import os
import re
import sqlite3
import uuid

from app import clock, proactive_repo

SCHEMA_VERSION = 12


class SchemaTooNew(RuntimeError):
    """The database was written by a newer version of the app."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions(
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    persistence TEXT NOT NULL CHECK(persistence IN ('saved', 'session_only')),
    state TEXT NOT NULL CHECK(state IN ('draft', 'open', 'ended', 'reviewed')),
    revision INTEGER NOT NULL DEFAULT 0,
    feeling TEXT,
    depth TEXT NOT NULL DEFAULT 'standard',
    approach TEXT NOT NULL DEFAULT 'supportive',
    draft_text TEXT NOT NULL DEFAULT '',
    summary TEXT,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL,
    route TEXT NOT NULL DEFAULT 'local',
    provider TEXT,
    provider_conversation TEXT,
    provider_state TEXT NOT NULL DEFAULT 'none',
    context_ids TEXT NOT NULL DEFAULT '[]',
    consent_json TEXT NOT NULL DEFAULT '{}',
    committed_seq INTEGER NOT NULL DEFAULT 0,
    mode TEXT NOT NULL DEFAULT 'formal' CHECK(mode IN ('formal', 'yapping')),
    yap_style TEXT NOT NULL DEFAULT 'explore'
);
CREATE TABLE IF NOT EXISTS turns(
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'journal')),
    text TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    settings_json TEXT NOT NULL,
    delivery TEXT NOT NULL CHECK(delivery IN
        ('pending', 'answered', 'unanswered', 'stopped', 'reply', 'journal')),
    route TEXT NOT NULL DEFAULT 'local',
    outbound_text TEXT,
    remote_state TEXT NOT NULL DEFAULT '',
    UNIQUE(session_id, seq)
);
CREATE TABLE IF NOT EXISTS review_drafts(
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending', 'superseded', 'committed')),
    summary TEXT NOT NULL,
    proposals_json TEXT NOT NULL,
    updated_utc TEXT NOT NULL,
    PRIMARY KEY(session_id, revision)
);
CREATE TABLE IF NOT EXISTS goals(
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT '',
    target TEXT NOT NULL DEFAULT '',
    target_date TEXT,
    status TEXT NOT NULL CHECK(status IN ('active', 'paused', 'closed', 'completed')),
    pinned INTEGER NOT NULL DEFAULT 0,
    completed_utc TEXT,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS progress(
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('note', 'progress', 'setback')),
    note TEXT NOT NULL,
    entry_date TEXT NOT NULL,
    origin TEXT NOT NULL CHECK(origin IN ('user_entry', 'user_statement', 'model_inference')),
    proposal_id TEXT UNIQUE,
    created_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memories(
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN
        ('pattern', 'preference', 'helpful_strategy', 'unhelpful_strategy', 'next_step')),
    text TEXT NOT NULL,
    origin TEXT NOT NULL CHECK(origin IN ('user_entry', 'user_statement', 'model_inference')),
    goal_id TEXT REFERENCES goals(id) ON DELETE SET NULL,
    tags TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    version INTEGER NOT NULL DEFAULT 1,
    proposal_id TEXT UNIQUE,
    confirmed_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence(
    record_id TEXT NOT NULL,
    session_id TEXT,
    turn_id TEXT,
    speaker TEXT,
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS evidence_record ON evidence(record_id);
CREATE INDEX IF NOT EXISTS evidence_session ON evidence(session_id);
CREATE TABLE IF NOT EXISTS prefs(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
""" + """
CREATE TABLE IF NOT EXISTS contexts(
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    body TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS goal_contexts(
    goal_id TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    context_id TEXT NOT NULL REFERENCES contexts(id) ON DELETE CASCADE,
    PRIMARY KEY(goal_id, context_id)
);
CREATE INDEX IF NOT EXISTS goal_contexts_context ON goal_contexts(context_id);
CREATE TABLE IF NOT EXISTS milestones(
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    criteria TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('open', 'met')),
    position INTEGER NOT NULL DEFAULT 0,
    met_utc TEXT,
    origin TEXT NOT NULL DEFAULT 'user_entry',
    proposal_id TEXT UNIQUE,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS milestones_goal ON milestones(goal_id);
CREATE TABLE IF NOT EXISTS applied_proposals(
    proposal_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    record_id TEXT,
    applied_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_proposals(
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    turn_id TEXT,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending', 'accepted', 'dismissed', 'in_review')),
    created_utc TEXT NOT NULL,
    decided_utc TEXT
);
CREATE INDEX IF NOT EXISTS chat_proposals_session ON chat_proposals(session_id);
CREATE TABLE IF NOT EXISTS session_commits(
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    summary TEXT NOT NULL,
    record_json TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    undone_utc TEXT
);
CREATE INDEX IF NOT EXISTS session_commits_session ON session_commits(session_id);
CREATE TABLE IF NOT EXISTS redactions(
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    placeholder TEXT NOT NULL,
    original TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(session_id, placeholder)
);
""" + """
CREATE TABLE IF NOT EXISTS personal_items(
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL CHECK(origin IN ('user_entry', 'user_statement', 'model_inference')),
    status TEXT NOT NULL CHECK(status IN ('tentative', 'confirmed', 'disputed', 'archived')),
    first_observed TEXT,
    last_observed TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS personal_contexts(
    item_id TEXT NOT NULL REFERENCES personal_items(id) ON DELETE CASCADE,
    context_id TEXT NOT NULL REFERENCES contexts(id) ON DELETE CASCADE,
    PRIMARY KEY(item_id, context_id)
);
CREATE INDEX IF NOT EXISTS personal_contexts_context ON personal_contexts(context_id);
CREATE TABLE IF NOT EXISTS personal_observations(
    id TEXT PRIMARY KEY,
    item_id TEXT REFERENCES personal_items(id) ON DELETE SET NULL,
    commit_id TEXT,
    source_key TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    speaker TEXT NOT NULL DEFAULT 'user',
    event_date TEXT,
    precision TEXT NOT NULL CHECK(precision IN ('day', 'month', 'year', 'unknown')),
    stance TEXT NOT NULL DEFAULT 'support' CHECK(stance IN ('support', 'contradict', 'clarify')),
    origin TEXT NOT NULL CHECK(origin IN ('user_entry', 'user_statement', 'model_inference')),
    status TEXT NOT NULL CHECK(status IN ('tentative', 'confirmed', 'disputed', 'archived')),
    version INTEGER NOT NULL DEFAULT 1,
    recorded_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL,
    superseded_by TEXT REFERENCES personal_observations(id) ON DELETE SET NULL,
    unfiled INTEGER NOT NULL DEFAULT 0,
    topic TEXT NOT NULL DEFAULT '',
    UNIQUE(commit_id, source_key)
);
CREATE INDEX IF NOT EXISTS personal_observations_item ON personal_observations(item_id);
CREATE INDEX IF NOT EXISTS personal_observations_date ON personal_observations(event_date);
CREATE TABLE IF NOT EXISTS observation_contexts(
    observation_id TEXT NOT NULL REFERENCES personal_observations(id) ON DELETE CASCADE,
    context_id TEXT NOT NULL REFERENCES contexts(id) ON DELETE CASCADE,
    PRIMARY KEY(observation_id, context_id)
);
CREATE INDEX IF NOT EXISTS observation_contexts_context ON observation_contexts(context_id);
CREATE TABLE IF NOT EXISTS personal_evidence(
    id TEXT PRIMARY KEY,
    record_type TEXT NOT NULL CHECK(record_type IN ('item', 'observation', 'relation', 'mental', 'entity',
        'mention', 'event', 'period', 'link')),
    record_id TEXT NOT NULL,
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    turn_id TEXT REFERENCES turns(id) ON DELETE SET NULL,
    start_pos INTEGER,
    end_pos INTEGER,
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS personal_evidence_record ON personal_evidence(record_id);
CREATE INDEX IF NOT EXISTS personal_evidence_session ON personal_evidence(session_id);
CREATE INDEX IF NOT EXISTS personal_evidence_turn ON personal_evidence(turn_id);
CREATE TABLE IF NOT EXISTS personal_relations(
    id TEXT PRIMARY KEY,
    from_item TEXT NOT NULL REFERENCES personal_items(id) ON DELETE CASCADE,
    to_item TEXT NOT NULL REFERENCES personal_items(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'tentative' CHECK(status IN ('tentative', 'confirmed', 'disputed', 'archived')),
    version INTEGER NOT NULL DEFAULT 1,
    created_utc TEXT NOT NULL,
    UNIQUE(from_item, to_item, kind),
    CHECK(from_item != to_item)
);
CREATE TABLE IF NOT EXISTS personal_revisions(
    id TEXT PRIMARY KEY,
    record_type TEXT NOT NULL,
    record_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    old_json TEXT NOT NULL,
    new_json TEXT NOT NULL,
    reason TEXT NOT NULL CHECK(reason IN ('correction', 'change', 'status')),
    commit_id TEXT,
    created_utc TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT 'user'
);
CREATE INDEX IF NOT EXISTS personal_revisions_record ON personal_revisions(record_id);
CREATE TABLE IF NOT EXISTS session_logs(
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    commit_id TEXT,
    first_seq INTEGER NOT NULL DEFAULT 0,
    last_seq INTEGER NOT NULL DEFAULT 0,
    log_json TEXT NOT NULL DEFAULT '{}',
    extractor TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'complete',
    created_utc TEXT NOT NULL,
    UNIQUE(session_id, revision)
);
CREATE TABLE IF NOT EXISTS section_views(
    context_id TEXT PRIMARY KEY REFERENCES contexts(id) ON DELETE CASCADE,
    overview TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT 'user_entry',
    sources_json TEXT NOT NULL DEFAULT '[]',
    through_version INTEGER NOT NULL,
    stale INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    generated_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS turn_topics(
    turn_id TEXT NOT NULL REFERENCES turns(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    context_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('matched', 'removed')),
    PRIMARY KEY(turn_id, context_id)
);
CREATE INDEX IF NOT EXISTS turn_topics_session ON turn_topics(session_id);
CREATE TABLE IF NOT EXISTS helper_calls(
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    turn_id TEXT,
    purpose TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    effort TEXT NOT NULL,
    request_text TEXT NOT NULL,
    status TEXT NOT NULL,
    created_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS helper_calls_session ON helper_calls(session_id);
CREATE TABLE IF NOT EXISTS mental_entries(
    id TEXT PRIMARY KEY,
    day TEXT CHECK((day IS NULL) = (precision = 'unknown')),
    end_day TEXT,
    time TEXT,
    time_text TEXT NOT NULL DEFAULT '',
    precision TEXT NOT NULL CHECK(precision IN ('time', 'day', 'range', 'unknown')),
    zone TEXT NOT NULL DEFAULT '',
    recorded_utc TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('check_in', 'session_feeling', 'conversation')),
    words TEXT NOT NULL DEFAULT '',
    energy INTEGER,
    hope INTEGER,
    distress INTEGER,
    support TEXT NOT NULL DEFAULT '',
    safety_text TEXT NOT NULL DEFAULT '',
    safety_when TEXT NOT NULL DEFAULT '' CHECK(safety_when IN ('', 'now', 'past', 'unclear')),
    safety_about TEXT NOT NULL DEFAULT '' CHECK(safety_about IN ('', 'me', 'someone_else')),
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK(status IN ('tentative', 'confirmed')),
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    commit_id TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    updated_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS mental_entries_day ON mental_entries(day);
CREATE TABLE IF NOT EXISTS mental_emotions(
    entry_id TEXT NOT NULL REFERENCES mental_entries(id) ON DELETE CASCADE,
    emotion TEXT NOT NULL COLLATE NOCASE,
    intensity INTEGER,
    PRIMARY KEY(entry_id, emotion)
);
CREATE TABLE IF NOT EXISTS mental_links(
    id TEXT PRIMARY KEY,
    entry_id TEXT NOT NULL REFERENCES mental_entries(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('trigger', 'helped', 'plan', 'event', 'follow_up', 'context')),
    text TEXT NOT NULL DEFAULT '',
    ref_id TEXT
);
CREATE INDEX IF NOT EXISTS mental_links_entry ON mental_links(entry_id);
""" + """
CREATE TABLE IF NOT EXISTS context_nodes(
    context_id TEXT PRIMARY KEY REFERENCES contexts(id) ON DELETE CASCADE,
    parent_id TEXT REFERENCES contexts(id) ON DELETE SET NULL,
    seed_key TEXT UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT 'user' CHECK(origin IN ('seed', 'user', 'agent')),
    use TEXT NOT NULL DEFAULT 'manual' CHECK(use IN ('auto', 'manual', 'excluded')),
    pinned INTEGER NOT NULL DEFAULT 0,
    keep_together INTEGER NOT NULL DEFAULT 0,
    merged_into TEXT REFERENCES contexts(id) ON DELETE CASCADE,
    commit_id TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    reviewed_tokens INTEGER,
    reviewed_utc TEXT,
    CHECK(parent_id IS NULL OR parent_id != context_id)
);
CREATE INDEX IF NOT EXISTS context_nodes_parent ON context_nodes(parent_id);
CREATE TABLE IF NOT EXISTS entities(
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL CHECK(type IN ('self', 'person', 'organization', 'project', 'object')),
    name TEXT NOT NULL COLLATE NOCASE,
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK(status IN ('tentative', 'confirmed', 'archived')),
    merged_into TEXT REFERENCES entities(id) ON DELETE SET NULL,
    commit_id TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entity_names(
    id TEXT PRIMARY KEY,
    entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE,
    kind TEXT NOT NULL CHECK(kind IN ('name', 'nickname', 'role')),
    observation_id TEXT REFERENCES personal_observations(id) ON DELETE CASCADE,
    observation_version INTEGER,
    start_date TEXT,
    end_date TEXT,
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK(status IN ('tentative', 'confirmed', 'stale')),
    version INTEGER NOT NULL DEFAULT 1,
    commit_id TEXT
);
CREATE INDEX IF NOT EXISTS entity_names_entity ON entity_names(entity_id);
CREATE INDEX IF NOT EXISTS entity_names_source ON entity_names(observation_id);
CREATE TABLE IF NOT EXISTS mentions(
    id TEXT PRIMARY KEY,
    observation_id TEXT NOT NULL REFERENCES personal_observations(id) ON DELETE CASCADE,
    observation_version INTEGER NOT NULL,
    name TEXT NOT NULL COLLATE NOCASE,
    type TEXT NOT NULL DEFAULT 'person',
    role TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    entity_id TEXT REFERENCES entities(id) ON DELETE SET NULL,
    suggested_id TEXT REFERENCES entities(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'unresolved' CHECK(status IN ('unresolved', 'suggested', 'confirmed', 'disputed')),
    version INTEGER NOT NULL DEFAULT 1,
    commit_id TEXT,
    UNIQUE(observation_id, name, role)
);
CREATE INDEX IF NOT EXISTS mentions_entity ON mentions(entity_id);
CREATE TABLE IF NOT EXISTS event_members(
    observation_id TEXT PRIMARY KEY REFERENCES personal_observations(id) ON DELETE CASCADE,
    event_id TEXT NOT NULL,
    observation_version INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK(status IN ('tentative', 'confirmed')),
    version INTEGER NOT NULL DEFAULT 1,
    commit_id TEXT
);
CREATE INDEX IF NOT EXISTS event_members_event ON event_members(event_id);
CREATE TABLE IF NOT EXISTS relationship_periods(
    id TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    kind TEXT NOT NULL COLLATE NOCASE,
    object_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    start_date TEXT,
    end_date TEXT,
    time_text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'tentative' CHECK(status IN ('tentative', 'confirmed', 'disputed', 'stale')),
    version INTEGER NOT NULL DEFAULT 1,
    commit_id TEXT,
    recorded_utc TEXT NOT NULL,
    CHECK(subject_id != object_id)
);
CREATE INDEX IF NOT EXISTS relationship_periods_subject ON relationship_periods(subject_id);
CREATE INDEX IF NOT EXISTS relationship_periods_object ON relationship_periods(object_id);
CREATE TABLE IF NOT EXISTS period_sources(
    period_id TEXT NOT NULL REFERENCES relationship_periods(id) ON DELETE CASCADE,
    observation_id TEXT NOT NULL REFERENCES personal_observations(id) ON DELETE CASCADE,
    observation_version INTEGER NOT NULL,
    PRIMARY KEY(period_id, observation_id)
);
CREATE INDEX IF NOT EXISTS period_sources_observation ON period_sources(observation_id);
CREATE TABLE IF NOT EXISTS context_links(
    id TEXT PRIMARY KEY,
    a_id TEXT NOT NULL REFERENCES contexts(id) ON DELETE CASCADE,
    b_id TEXT NOT NULL REFERENCES contexts(id) ON DELETE CASCADE,
    scope TEXT NOT NULL DEFAULT '' COLLATE NOCASE,
    status TEXT NOT NULL CHECK(status IN ('proposed', 'active', 'suspended', 'declined', 'blocked')),
    direct INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    commit_id TEXT,
    created_utc TEXT NOT NULL,
    reviewed_utc TEXT,
    UNIQUE(a_id, b_id, scope),
    CHECK(a_id < b_id)
);
CREATE INDEX IF NOT EXISTS context_links_b ON context_links(b_id);
CREATE TABLE IF NOT EXISTS link_evidence(
    link_id TEXT NOT NULL REFERENCES context_links(id) ON DELETE CASCADE,
    observation_id TEXT NOT NULL REFERENCES personal_observations(id) ON DELETE CASCADE,
    observation_version INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('support', 'contrary')),
    commit_id TEXT,
    PRIMARY KEY(link_id, observation_id)
);
CREATE INDEX IF NOT EXISTS link_evidence_observation ON link_evidence(observation_id);
CREATE TABLE IF NOT EXISTS structure_changes(
    id TEXT PRIMARY KEY,
    commit_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('split', 'merge')),
    context_id TEXT NOT NULL,
    record_json TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    undone_utc TEXT
);
CREATE INDEX IF NOT EXISTS structure_changes_commit ON structure_changes(commit_id);
CREATE TABLE IF NOT EXISTS commit_receipts(
    commit_id TEXT PRIMARY KEY,
    record_json TEXT NOT NULL,
    created_utc TEXT NOT NULL
);
""" + """
CREATE TABLE IF NOT EXISTS patterns(
    id TEXT PRIMARY KEY,
    current_rev INTEGER NOT NULL DEFAULT 1,
    lifecycle TEXT NOT NULL DEFAULT 'candidate' CHECK(lifecycle IN ('candidate', 'investigating', 'supported', 'active',
        'changing', 'dormant', 'retired')),
    verdict TEXT NOT NULL DEFAULT 'none' CHECK(verdict IN ('none', 'agree', 'partly', 'disagree', 'rejected')),
    use_chat INTEGER NOT NULL DEFAULT 0,
    muted INTEGER NOT NULL DEFAULT 0,
    wants TEXT NOT NULL DEFAULT '' CHECK(wants IN ('', 'change', 'reinforce', 'both')),
    importance INTEGER CHECK(importance BETWEEN 0 AND 4),
    snooze_until TEXT,
    review_days INTEGER NOT NULL DEFAULT 90 CHECK(review_days > 0),
    card_sha TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    commit_id TEXT,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pattern_revisions(
    pattern_id TEXT NOT NULL REFERENCES patterns(id) ON DELETE CASCADE,
    rev INTEGER NOT NULL,
    parent_rev INTEGER,
    title TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('behavior', 'emotion', 'relationship', 'time', 'thought', 'strategy', 'sequence', 'lesson')),
    claim TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT '',
    opportunity_rule TEXT NOT NULL DEFAULT '',
    start_date TEXT,
    end_date TEXT,
    aim TEXT NOT NULL DEFAULT '',
    cues_json TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL CHECK(origin IN ('user_entry', 'model_inference')),
    reason TEXT NOT NULL DEFAULT '',
    run_id TEXT,
    commit_id TEXT,
    created_utc TEXT NOT NULL,
    PRIMARY KEY(pattern_id, rev)
);
CREATE INDEX IF NOT EXISTS pattern_revisions_commit ON pattern_revisions(commit_id);
CREATE TABLE IF NOT EXISTS pattern_components(
    id TEXT PRIMARY KEY,
    pattern_id TEXT NOT NULL,
    rev INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('circumstance', 'trigger', 'thought', 'emotion', 'behavior', 'exception')),
    position INTEGER NOT NULL DEFAULT 0,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK(status IN ('tentative', 'confirmed', 'disputed')),
    FOREIGN KEY(pattern_id, rev) REFERENCES pattern_revisions(pattern_id, rev) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS pattern_components_rev ON pattern_components(pattern_id, rev);
CREATE TABLE IF NOT EXISTS pattern_contexts(
    pattern_id TEXT NOT NULL,
    rev INTEGER NOT NULL,
    context_id TEXT NOT NULL REFERENCES contexts(id) ON DELETE CASCADE,
    relation TEXT NOT NULL DEFAULT 'include' CHECK(relation IN ('include', 'exclude')),
    PRIMARY KEY(pattern_id, rev, context_id),
    FOREIGN KEY(pattern_id, rev) REFERENCES pattern_revisions(pattern_id, rev) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS pattern_contexts_context ON pattern_contexts(context_id);
CREATE TABLE IF NOT EXISTS pattern_goals(
    pattern_id TEXT NOT NULL,
    rev INTEGER NOT NULL,
    goal_id TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    relation TEXT NOT NULL DEFAULT 'uncertain' CHECK(relation IN ('helped', 'hindered', 'uncertain')),
    level INTEGER NOT NULL DEFAULT 2 CHECK(level BETWEEN 0 AND 4),
    goal_updated TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(pattern_id, rev, goal_id),
    FOREIGN KEY(pattern_id, rev) REFERENCES pattern_revisions(pattern_id, rev) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS pattern_goals_goal ON pattern_goals(goal_id);
CREATE TABLE IF NOT EXISTS pattern_relations(
    id TEXT PRIMARY KEY,
    from_pattern TEXT NOT NULL REFERENCES patterns(id) ON DELETE CASCADE,
    from_rev INTEGER NOT NULL,
    to_pattern TEXT NOT NULL REFERENCES patterns(id) ON DELETE CASCADE,
    to_rev INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('precedes', 'together', 'shared_trigger', 'may_reinforce', 'interrupts', 'replaces')),
    scope TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'proposed' CHECK(status IN ('proposed', 'active', 'declined')),
    commit_id TEXT,
    created_utc TEXT NOT NULL,
    UNIQUE(from_pattern, to_pattern, kind),
    CHECK(from_pattern != to_pattern)
);
CREATE INDEX IF NOT EXISTS pattern_relations_to ON pattern_relations(to_pattern);
CREATE TABLE IF NOT EXISTS pattern_lineage(
    from_pattern TEXT NOT NULL REFERENCES patterns(id) ON DELETE CASCADE,
    from_rev INTEGER NOT NULL,
    to_pattern TEXT NOT NULL REFERENCES patterns(id) ON DELETE CASCADE,
    to_rev INTEGER NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN ('split', 'merge', 'replace')),
    commit_id TEXT,
    created_utc TEXT NOT NULL,
    PRIMARY KEY(from_pattern, to_pattern, operation)
);
CREATE INDEX IF NOT EXISTS pattern_lineage_to ON pattern_lineage(to_pattern);
CREATE TABLE IF NOT EXISTS pattern_cases(
    id TEXT PRIMARY KEY,
    pattern_id TEXT NOT NULL,
    rev INTEGER NOT NULL,
    comparison_key TEXT NOT NULL,
    event_id TEXT,
    entity_id TEXT REFERENCES entities(id) ON DELETE SET NULL,
    label TEXT NOT NULL DEFAULT '',
    event_date TEXT,
    eligible TEXT NOT NULL DEFAULT 'yes' CHECK(eligible IN ('yes', 'no', 'unknown')),
    occurred TEXT NOT NULL DEFAULT 'unknown' CHECK(occurred IN ('yes', 'no', 'unknown')),
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK(status IN ('tentative', 'confirmed', 'disputed')),
    UNIQUE(pattern_id, rev, comparison_key),
    FOREIGN KEY(pattern_id, rev) REFERENCES pattern_revisions(pattern_id, rev) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS pattern_cases_date ON pattern_cases(pattern_id, rev, event_date);
CREATE INDEX IF NOT EXISTS pattern_cases_entity ON pattern_cases(entity_id);
CREATE TABLE IF NOT EXISTS pattern_evidence(
    id TEXT PRIMARY KEY,
    pattern_id TEXT NOT NULL,
    rev INTEGER NOT NULL,
    case_id TEXT REFERENCES pattern_cases(id) ON DELETE CASCADE,
    observation_id TEXT NOT NULL REFERENCES personal_observations(id) ON DELETE CASCADE,
    observation_version INTEGER NOT NULL,
    event_id TEXT,
    member_version INTEGER,
    role TEXT NOT NULL DEFAULT 'support' CHECK(role IN ('support', 'contrary', 'qualify', 'correction', 'interpretation')),
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK(status IN ('tentative', 'confirmed', 'disputed')),
    UNIQUE(pattern_id, rev, case_id, observation_id),
    FOREIGN KEY(pattern_id, rev) REFERENCES pattern_revisions(pattern_id, rev) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS pattern_evidence_observation ON pattern_evidence(observation_id);
CREATE INDEX IF NOT EXISTS pattern_evidence_case ON pattern_evidence(case_id);
CREATE TABLE IF NOT EXISTS pattern_impacts(
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES pattern_cases(id) ON DELETE CASCADE,
    dimension TEXT NOT NULL,
    horizon TEXT NOT NULL CHECK(horizon IN ('immediate', 'later', 'ongoing')),
    outcome TEXT NOT NULL DEFAULT '',
    direction TEXT NOT NULL DEFAULT 'unknown' CHECK(direction IN ('helpful', 'harmful', 'negligible', 'unknown')),
    magnitude INTEGER CHECK(magnitude BETWEEN 0 AND 4),
    start_date TEXT,
    end_date TEXT,
    attribution TEXT NOT NULL DEFAULT 'uncertain' CHECK(attribution IN ('reported', 'together', 'disputed', 'uncertain')),
    confidence TEXT NOT NULL DEFAULT 'unclear' CHECK(confidence IN ('clear', 'some', 'unclear')),
    assessment TEXT NOT NULL DEFAULT '' CHECK(assessment IN ('', 'matters', 'not_important')),
    UNIQUE(case_id, dimension, horizon, outcome)
);
CREATE TABLE IF NOT EXISTS pattern_interventions(
    id TEXT PRIMARY KEY,
    pattern_id TEXT NOT NULL,
    rev INTEGER NOT NULL,
    case_id TEXT REFERENCES pattern_cases(id) ON DELETE CASCADE,
    strategy TEXT NOT NULL,
    prediction TEXT NOT NULL DEFAULT '',
    attempted TEXT NOT NULL DEFAULT 'suggested' CHECK(attempted IN ('suggested', 'rehearsed', 'attempted', 'unknown')),
    impact_id TEXT REFERENCES pattern_impacts(id) ON DELETE SET NULL,
    interpretation TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(pattern_id, rev) REFERENCES pattern_revisions(pattern_id, rev) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS pattern_interventions_rev ON pattern_interventions(pattern_id, rev);
CREATE INDEX IF NOT EXISTS pattern_interventions_case ON pattern_interventions(case_id);
CREATE INDEX IF NOT EXISTS pattern_interventions_impact ON pattern_interventions(impact_id);
CREATE TABLE IF NOT EXISTS pattern_component_sources(
    component_id TEXT NOT NULL REFERENCES pattern_components(id) ON DELETE CASCADE,
    evidence_id TEXT NOT NULL REFERENCES pattern_evidence(id) ON DELETE CASCADE,
    PRIMARY KEY(component_id, evidence_id)
);
CREATE INDEX IF NOT EXISTS pattern_component_sources_evidence ON pattern_component_sources(evidence_id);
CREATE TABLE IF NOT EXISTS pattern_impact_sources(
    impact_id TEXT NOT NULL REFERENCES pattern_impacts(id) ON DELETE CASCADE,
    evidence_id TEXT NOT NULL REFERENCES pattern_evidence(id) ON DELETE CASCADE,
    PRIMARY KEY(impact_id, evidence_id)
);
CREATE INDEX IF NOT EXISTS pattern_impact_sources_evidence ON pattern_impact_sources(evidence_id);
CREATE TABLE IF NOT EXISTS pattern_relation_sources(
    relation_id TEXT NOT NULL REFERENCES pattern_relations(id) ON DELETE CASCADE,
    evidence_id TEXT NOT NULL REFERENCES pattern_evidence(id) ON DELETE CASCADE,
    PRIMARY KEY(relation_id, evidence_id)
);
CREATE INDEX IF NOT EXISTS pattern_relation_sources_evidence ON pattern_relation_sources(evidence_id);
CREATE TABLE IF NOT EXISTS pattern_intervention_sources(
    intervention_id TEXT NOT NULL REFERENCES pattern_interventions(id) ON DELETE CASCADE,
    evidence_id TEXT NOT NULL REFERENCES pattern_evidence(id) ON DELETE CASCADE,
    PRIMARY KEY(intervention_id, evidence_id)
);
CREATE INDEX IF NOT EXISTS pattern_intervention_sources_evidence ON pattern_intervention_sources(evidence_id);
CREATE TABLE IF NOT EXISTS pattern_snapshots(
    id TEXT PRIMARY KEY,
    pattern_id TEXT NOT NULL REFERENCES patterns(id) ON DELETE CASCADE,
    rev INTEGER NOT NULL,
    scope_id TEXT NOT NULL DEFAULT '',
    window_start TEXT,
    window_end TEXT,
    data_json TEXT NOT NULL,
    policy TEXT NOT NULL,
    created_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pattern_snapshots_pattern ON pattern_snapshots(pattern_id, scope_id, created_utc);
CREATE TABLE IF NOT EXISTS pattern_reviews(
    id TEXT PRIMARY KEY,
    pattern_id TEXT NOT NULL REFERENCES patterns(id) ON DELETE CASCADE,
    rev INTEGER NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pattern_reviews_pattern ON pattern_reviews(pattern_id);
CREATE TABLE IF NOT EXISTS pattern_suppressions(
    id TEXT PRIMARY KEY,
    marks_json TEXT NOT NULL,
    keys_json TEXT NOT NULL DEFAULT '[]',
    created_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pattern_runs(
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('review', 'investigation')),
    commit_id TEXT,
    scope_json TEXT NOT NULL DEFAULT '[]',
    policy TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('running', 'incomplete', 'differences', 'done', 'cancelled')),
    coverage_json TEXT NOT NULL DEFAULT '{}',
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pattern_runs_commit ON pattern_runs(commit_id);
CREATE TABLE IF NOT EXISTS pattern_run_batches(
    op_key TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES pattern_runs(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    effort TEXT NOT NULL,
    request_text TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'waiting' CHECK(state IN ('waiting', 'unknown', 'done', 'failed', 'stale')),
    result_json TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pattern_run_batches_run ON pattern_run_batches(run_id);
CREATE TABLE IF NOT EXISTS pattern_batch_sources(
    op_key TEXT NOT NULL REFERENCES pattern_run_batches(op_key) ON DELETE CASCADE,
    observation_id TEXT NOT NULL,
    observation_version INTEGER NOT NULL,
    PRIMARY KEY(op_key, observation_id)
);
CREATE INDEX IF NOT EXISTS pattern_batch_sources_observation ON pattern_batch_sources(observation_id);
CREATE TABLE IF NOT EXISTS pattern_cards(
    id TEXT PRIMARY KEY,
    pattern_id TEXT NOT NULL REFERENCES patterns(id) ON DELETE CASCADE,
    rev INTEGER NOT NULL,
    scope_id TEXT NOT NULL DEFAULT '',
    generation INTEGER NOT NULL,
    size TEXT NOT NULL DEFAULT 'chat',
    text TEXT NOT NULL,
    tokens INTEGER NOT NULL,
    groups INTEGER NOT NULL,
    cues_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'stale')),
    valid_until TEXT,
    snapshot_id TEXT REFERENCES pattern_snapshots(id) ON DELETE SET NULL,
    created_utc TEXT NOT NULL,
    UNIQUE(pattern_id, rev, scope_id, generation, size)
);
CREATE UNIQUE INDEX IF NOT EXISTS pattern_cards_current ON pattern_cards(pattern_id, scope_id, size) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS pattern_cards_snapshot ON pattern_cards(snapshot_id);
CREATE TABLE IF NOT EXISTS pattern_cues(
    context_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('match', 'name')),
    cue TEXT NOT NULL,
    card_id TEXT NOT NULL REFERENCES pattern_cards(id) ON DELETE CASCADE,
    part INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(context_id, kind, cue, card_id, part)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS pattern_cues_card ON pattern_cues(card_id);
CREATE TABLE IF NOT EXISTS pattern_dependencies(
    card_id TEXT NOT NULL REFERENCES pattern_cards(id) ON DELETE CASCADE,
    source_kind TEXT NOT NULL CHECK(source_kind IN ('observation', 'context', 'goal')),
    source_id TEXT NOT NULL,
    source_version INTEGER,
    generation INTEGER NOT NULL,
    PRIMARY KEY(card_id, source_kind, source_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS pattern_dependencies_source ON pattern_dependencies(source_kind, source_id, generation);
""" + """
CREATE TABLE IF NOT EXISTS experiment_chains(
    id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'answered', 'inconclusive', 'paused', 'irrelevant')),
    focus_id TEXT,
    rev INTEGER NOT NULL DEFAULT 0,
    merged_into TEXT,
    archived_utc TEXT,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS experiment_chain_revisions(
    chain_id TEXT NOT NULL REFERENCES experiment_chains(id) ON DELETE CASCADE,
    rev INTEGER NOT NULL,
    status TEXT NOT NULL,
    understanding TEXT NOT NULL DEFAULT '',
    unresolved TEXT NOT NULL DEFAULT '',
    support_json TEXT NOT NULL DEFAULT '[]',
    deps_json TEXT NOT NULL DEFAULT '{}',
    created_utc TEXT NOT NULL,
    PRIMARY KEY(chain_id, rev)
);
CREATE TABLE IF NOT EXISTS experiments(
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT 'user' CHECK(origin IN ('user', 'chat', 'pattern', 'goal', 'branch')),
    state TEXT NOT NULL DEFAULT 'draft' CHECK(state IN ('draft', 'active', 'paused', 'finished', 'abandoned')),
    plan_rev INTEGER NOT NULL DEFAULT 1,
    chain_id TEXT REFERENCES experiment_chains(id) ON DELETE SET NULL,
    parent_id TEXT REFERENCES experiments(id) ON DELETE SET NULL,
    struct_rev INTEGER NOT NULL DEFAULT 1,
    version INTEGER NOT NULL DEFAULT 1,
    accept_key TEXT UNIQUE,
    archived_utc TEXT,
    created_utc TEXT NOT NULL,
    accepted_utc TEXT,
    started_utc TEXT,
    finished_utc TEXT,
    updated_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS experiments_parent ON experiments(parent_id);
CREATE INDEX IF NOT EXISTS experiments_chain ON experiments(chain_id);
CREATE TABLE IF NOT EXISTS experiment_plans(
    experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    rev INTEGER NOT NULL,
    format TEXT NOT NULL DEFAULT 'one' CHECK(format IN ('one', 'opportunity', 'repeated', 'comparison', 'measured')),
    question TEXT NOT NULL,
    belief TEXT NOT NULL DEFAULT '',
    activity TEXT NOT NULL,
    cue TEXT NOT NULL DEFAULT '',
    alternatives TEXT NOT NULL DEFAULT '',
    effort TEXT NOT NULL DEFAULT '',
    prediction TEXT NOT NULL DEFAULT '',
    prediction_by TEXT NOT NULL DEFAULT 'user',
    target REAL CHECK(target IS NULL OR target > 0),
    unit TEXT NOT NULL DEFAULT 'attempts',
    partly_counts INTEGER NOT NULL DEFAULT 0,
    observed TEXT NOT NULL DEFAULT '',
    comparison TEXT NOT NULL DEFAULT '',
    stopping TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    frozen INTEGER NOT NULL DEFAULT 0,
    created_utc TEXT NOT NULL,
    PRIMARY KEY(experiment_id, rev)
);
CREATE TABLE IF NOT EXISTS experiment_measures(
    id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL,
    rev INTEGER NOT NULL,
    key TEXT NOT NULL,
    label TEXT NOT NULL,
    type TEXT NOT NULL CHECK(type IN ('scale', 'number', 'yesno', 'choice', 'text')),
    unit TEXT NOT NULL DEFAULT '',
    low REAL,
    high REAL,
    low_label TEXT NOT NULL DEFAULT '',
    high_label TEXT NOT NULL DEFAULT '',
    points_json TEXT NOT NULL DEFAULT '["after"]',
    choices_json TEXT NOT NULL DEFAULT '[]',
    position INTEGER NOT NULL DEFAULT 0,
    UNIQUE(experiment_id, rev, key),
    FOREIGN KEY(experiment_id, rev) REFERENCES experiment_plans(experiment_id, rev) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS experiment_attempts(
    id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL,
    plan_rev INTEGER NOT NULL,
    occasion_key TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('planned', 'tried', 'partly', 'skipped', 'no_opportunity', 'unclear')),
    event_date TEXT,
    precision TEXT NOT NULL CHECK(precision IN ('day', 'month', 'year', 'unknown')),
    condition TEXT NOT NULL DEFAULT '',
    amount REAL,
    effort TEXT NOT NULL DEFAULT '',
    prediction TEXT NOT NULL DEFAULT '',
    prediction_when TEXT NOT NULL DEFAULT '' CHECK(prediction_when IN ('', 'before', 'later')),
    outcome TEXT NOT NULL DEFAULT '',
    circumstances TEXT NOT NULL DEFAULT '',
    entry TEXT NOT NULL DEFAULT 'typed' CHECK(entry IN ('typed', 'dictated', 'chat')),
    maybe_same_as TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL,
    UNIQUE(experiment_id, occasion_key),
    FOREIGN KEY(experiment_id, plan_rev) REFERENCES experiment_plans(experiment_id, rev) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS experiment_attempts_date ON experiment_attempts(experiment_id, event_date);
CREATE TABLE IF NOT EXISTS experiment_values(
    attempt_id TEXT NOT NULL REFERENCES experiment_attempts(id) ON DELETE CASCADE,
    measure_id TEXT NOT NULL REFERENCES experiment_measures(id) ON DELETE CASCADE,
    point TEXT NOT NULL,
    number REAL,
    text TEXT NOT NULL DEFAULT '',
    unknown INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(attempt_id, measure_id, point)
);
CREATE INDEX IF NOT EXISTS experiment_values_measure ON experiment_values(measure_id);
CREATE TABLE IF NOT EXISTS experiment_notes(
    id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    attempt_id TEXT REFERENCES experiment_attempts(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT 'user',
    entry TEXT NOT NULL DEFAULT 'typed' CHECK(entry IN ('typed', 'dictated', 'chat')),
    event_date TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS experiment_notes_experiment ON experiment_notes(experiment_id);
CREATE INDEX IF NOT EXISTS experiment_notes_attempt ON experiment_notes(attempt_id);
CREATE TABLE IF NOT EXISTS experiment_edits(
    id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('attempt', 'note', 'summary')),
    item_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    before_json TEXT NOT NULL,
    created_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS experiment_edits_item ON experiment_edits(item_id);
CREATE INDEX IF NOT EXISTS experiment_edits_experiment ON experiment_edits(experiment_id);
CREATE TABLE IF NOT EXISTS experiment_progress(
    id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('attempts', 'fraction', 'minutes', 'text')),
    amount REAL,
    total REAL,
    text TEXT NOT NULL DEFAULT '',
    period TEXT NOT NULL DEFAULT '',
    created_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS experiment_progress_experiment ON experiment_progress(experiment_id);
CREATE TABLE IF NOT EXISTS experiment_finishes(
    id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    rev INTEGER NOT NULL,
    outcome TEXT NOT NULL DEFAULT '' CHECK(outcome IN ('', 'finished', 'abandoned')),
    reason TEXT NOT NULL DEFAULT '',
    reflection TEXT NOT NULL DEFAULT 'unstarted' CHECK(reflection IN ('unstarted', 'in_progress', 'submitted', 'skipped')),
    draft TEXT NOT NULL DEFAULT '',
    created_utc TEXT NOT NULL,
    closed_utc TEXT,
    reopened_utc TEXT,
    UNIQUE(experiment_id, rev)
);
CREATE TABLE IF NOT EXISTS experiment_turns(
    id TEXT PRIMARY KEY,
    finish_id TEXT NOT NULL REFERENCES experiment_finishes(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    speaker TEXT NOT NULL CHECK(speaker IN ('app', 'user')),
    text TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    created_utc TEXT NOT NULL,
    UNIQUE(finish_id, seq)
);
CREATE TABLE IF NOT EXISTS experiment_summaries(
    id TEXT PRIMARY KEY,
    finish_id TEXT NOT NULL REFERENCES experiment_finishes(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK(status IN ('running', 'draft', 'saved', 'cancelled', 'failed', 'unknown', 'stale', 'withdrawn')),
    source TEXT NOT NULL CHECK(source IN ('agent', 'user')),
    destination_json TEXT NOT NULL DEFAULT '{}',
    request_text TEXT NOT NULL DEFAULT '',
    inputs_json TEXT NOT NULL DEFAULT '{}',
    coverage_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    created_utc TEXT NOT NULL,
    approved_utc TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS experiment_summaries_current ON experiment_summaries(finish_id) WHERE status = 'saved';
CREATE INDEX IF NOT EXISTS experiment_summaries_finish ON experiment_summaries(finish_id);
CREATE TABLE IF NOT EXISTS experiment_sources(
    id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    attempt_id TEXT REFERENCES experiment_attempts(id) ON DELETE CASCADE,
    note_id TEXT REFERENCES experiment_notes(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('context', 'goal', 'pattern', 'intervention', 'observation', 'turn')),
    source_id TEXT NOT NULL,
    source_version TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'about' CHECK(role IN ('about', 'told', 'published')),
    speaker TEXT NOT NULL DEFAULT 'user',
    detail TEXT NOT NULL DEFAULT '',
    created_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS experiment_sources_experiment ON experiment_sources(experiment_id);
CREATE INDEX IF NOT EXISTS experiment_sources_attempt ON experiment_sources(attempt_id);
CREATE INDEX IF NOT EXISTS experiment_sources_note ON experiment_sources(note_id);
CREATE INDEX IF NOT EXISTS experiment_sources_source ON experiment_sources(kind, source_id, source_version);
CREATE TABLE IF NOT EXISTS experiment_offers(
    id TEXT PRIMARY KEY,
    session_id TEXT,
    turn_id TEXT,
    automatic INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}',
    marks_json TEXT NOT NULL DEFAULT '[]',
    keys_json TEXT NOT NULL DEFAULT '[]',
    source_kind TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL DEFAULT '',
    source_rev INTEGER,
    state TEXT NOT NULL CHECK(state IN ('shown', 'saved', 'accepted', 'rejected', 'dismissed', 'never', 'expired')),
    experiment_id TEXT REFERENCES experiments(id) ON DELETE SET NULL,
    created_utc TEXT NOT NULL,
    expires_utc TEXT,
    decided_utc TEXT
);
CREATE INDEX IF NOT EXISTS experiment_offers_session ON experiment_offers(session_id);
CREATE INDEX IF NOT EXISTS experiment_offers_state ON experiment_offers(state, created_utc);
CREATE INDEX IF NOT EXISTS experiment_offers_experiment ON experiment_offers(experiment_id);
CREATE TABLE IF NOT EXISTS experiment_attention(
    offer_id TEXT PRIMARY KEY,
    workflow TEXT NOT NULL,
    session_id TEXT NOT NULL,
    day TEXT NOT NULL,
    shown_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS experiment_attention_shown ON experiment_attention(shown_utc);
CREATE TABLE IF NOT EXISTS experiment_links(
    id TEXT PRIMARY KEY,
    from_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    to_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('predecessor', 'related')),
    how TEXT NOT NULL DEFAULT '' CHECK(how IN ('', 'repeat', 'factor', 'explanation', 'elsewhere', 'exception')),
    finish_id TEXT,
    summary_version INTEGER,
    changed TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    uncertainty TEXT NOT NULL DEFAULT '',
    created_utc TEXT NOT NULL,
    UNIQUE(from_id, to_id, kind),
    CHECK(from_id != to_id)
);
CREATE INDEX IF NOT EXISTS experiment_links_to ON experiment_links(to_id);
CREATE TABLE IF NOT EXISTS experiment_moves(
    id TEXT PRIMARY KEY,
    operation TEXT NOT NULL,
    record_json TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    undone_utc TEXT
);
CREATE TABLE IF NOT EXISTS experiment_discoveries(
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    topic TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL DEFAULT '',
    belief TEXT NOT NULL DEFAULT '',
    uncertainty TEXT NOT NULL DEFAULT '',
    date_from TEXT NOT NULL DEFAULT '',
    date_to TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'kept' CHECK(status IN ('kept', 'disputed', 'retired')),
    observation_id TEXT,
    rev INTEGER NOT NULL DEFAULT 1,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS experiment_discovery_revisions(
    discovery_id TEXT NOT NULL REFERENCES experiment_discoveries(id) ON DELETE CASCADE,
    rev INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('kept', 'correction', 'change')),
    data_json TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    PRIMARY KEY(discovery_id, rev)
);
CREATE TABLE IF NOT EXISTS experiment_discovery_links(
    discovery_id TEXT NOT NULL REFERENCES experiment_discoveries(id) ON DELETE CASCADE,
    experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    attempt_id TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'support' CHECK(role IN ('support', 'contrary')),
    PRIMARY KEY(discovery_id, experiment_id, attempt_id)
);
CREATE INDEX IF NOT EXISTS experiment_discovery_links_experiment ON experiment_discovery_links(experiment_id);
CREATE TABLE IF NOT EXISTS experiment_uses(
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('discovery', 'summary')),
    item_id TEXT NOT NULL,
    item_rev INTEGER NOT NULL,
    purpose TEXT NOT NULL DEFAULT 'chat' CHECK(purpose IN ('chat')),
    experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    contexts_json TEXT NOT NULL,
    deps_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'withdrawn', 'stale')),
    created_utc TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS experiment_uses_current ON experiment_uses(kind, item_id, purpose) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS experiment_uses_experiment ON experiment_uses(experiment_id);
"""

# A prepared pattern card must not outlive what it rests on, whichever part of the app changes that. So the database itself
# withdraws the card, in the same transaction (`app/pattern_repo.py`). (table, event, kind of source, its ID)
_CARD_SOURCES = (
    ("personal_observations", "UPDATE OF text, event_date, status, version, superseded_by, speaker", "observation", "NEW.id"),
    ("personal_observations", "DELETE", "observation", "OLD.id"),
    ("observation_contexts", "INSERT", "observation", "NEW.observation_id"),
    ("observation_contexts", "DELETE", "observation", "OLD.observation_id"),
    ("event_members", "INSERT", "observation", "NEW.observation_id"),
    ("event_members", "UPDATE OF event_id, status", "observation", "NEW.observation_id"),
    ("event_members", "DELETE", "observation", "OLD.observation_id"),
    ("mentions", "UPDATE OF entity_id, status", "observation", "NEW.observation_id"),
    ("context_nodes", "UPDATE OF use, parent_id, merged_into", "context", "NEW.context_id"),
    ("contexts", "DELETE", "context", "OLD.id"),
    ("goals", "UPDATE OF text, status", "goal", "NEW.id"),
    ("goals", "DELETE", "goal", "OLD.id"))


def _card_triggers():
    out = []
    for n, (table, event, kind, ref) in enumerate(_CARD_SOURCES):
        cards = f"(SELECT card_id FROM pattern_dependencies WHERE source_kind = '{kind}' AND source_id = {ref})"
        batches = "" if table != "personal_observations" else (
            f"UPDATE pattern_run_batches SET result_json = ''{', request_text = ' + repr('') if event == 'DELETE' else ''}, "
            f"state = CASE state WHEN 'done' THEN 'stale' ELSE state END WHERE op_key IN "
            f"(SELECT op_key FROM pattern_batch_sources WHERE observation_id = {ref});")
        out.append(f"CREATE TRIGGER IF NOT EXISTS pattern_source_{n} AFTER {event} ON {table} BEGIN "
                   f"DELETE FROM pattern_cues WHERE card_id IN {cards}; "
                   f"UPDATE pattern_cards SET status = 'stale', text = '', cues_json = '{{}}' WHERE id IN {cards}; {batches} END;")
    return "\n".join(out)


TRIGGERS = _card_triggers()


def utc_now():
    """Current UTC time as an ISO 8601 string with seconds, e.g. '2026-12-05T18:04:11+00:00'."""
    return clock.utc().replace(microsecond=0).isoformat()


def new_id():
    """A new random record ID (32 hex characters)."""
    return uuid.uuid4().hex


def init_schema(conn):
    """Creates a fresh database at SCHEMA_VERSION, or upgrades an older one step by step."""
    existing = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sessions'").fetchone()
    if existing:
        version = schema_version(conn) or 1
        if version > SCHEMA_VERSION:
            raise SchemaTooNew(f"database schema {version} is newer than this app ({SCHEMA_VERSION})")
        for target in range(version + 1, SCHEMA_VERSION + 1):
            _run_migration(conn, target)
    conn.executescript(SCHEMA + TRIGGERS)
    with conn:
        conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)",
                     (str(SCHEMA_VERSION),))


def _run_migration(conn, target):
    """Runs one upgrade step in a transaction with foreign keys off, as SQLite's table rebuild requires."""
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            MIGRATIONS[target](conn)
            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise RuntimeError(f"migration to schema {target} left {len(broken)} broken references")
            conn.execute("INSERT INTO meta(key, value) VALUES('schema_version', ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (str(target),))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def _rebuild(conn, table, create_sql, columns):
    """Replaces a table with a new definition, keeping its rows (SQLite's documented rebuild steps)."""
    cols = ", ".join(columns)
    conn.execute(create_sql.replace(f"CREATE TABLE IF NOT EXISTS {table}(", f"CREATE TABLE {table}_new("))
    conn.execute(f"INSERT INTO {table}_new({cols}) SELECT {cols} FROM {table}")
    conn.execute(f"DROP TABLE {table}")
    conn.execute(f"ALTER TABLE {table}_new RENAME TO {table}")


def _table_sql(name):
    start = SCHEMA.index(f"CREATE TABLE IF NOT EXISTS {name}(")
    return SCHEMA[start:SCHEMA.index(";", SCHEMA.index("\n)", start)) + 1]


def _migrate_2(conn):
    """0.1.0 -> remote-assisted chat, contexts and milestone goals."""
    for col in ("route TEXT NOT NULL DEFAULT 'local'", "provider TEXT", "provider_conversation TEXT",
                "provider_state TEXT NOT NULL DEFAULT 'none'", "context_ids TEXT NOT NULL DEFAULT '[]'",
                "consent_json TEXT NOT NULL DEFAULT '{}'"):
        conn.execute(f"ALTER TABLE sessions ADD COLUMN {col}")
    for col in ("route TEXT NOT NULL DEFAULT 'local'", "outbound_text TEXT", "remote_state TEXT NOT NULL DEFAULT ''"):
        conn.execute(f"ALTER TABLE turns ADD COLUMN {col}")
    _rebuild(conn, "goals", _table_sql("goals"),
             ["id", "text", "target", "target_date", "status", "pinned", "created_utc", "updated_utc"])
    _rebuild(conn, "progress", _table_sql("progress"),
             ["id", "goal_id", "kind", "note", "entry_date", "origin", "proposal_id", "created_utc"])
    for name in ("contexts", "goal_contexts", "milestones", "applied_proposals", "chat_proposals", "redactions"):
        conn.execute(_table_sql(name))
    goals = [r[0] for r in conn.execute("SELECT id FROM goals")]
    if goals:
        # Every goal now belongs to at least one context; earlier goals share one the user can rename.
        cid, now = new_id(), utc_now()
        conn.execute("INSERT INTO contexts(id, name, body, version, created_utc, updated_utc) "
                     "VALUES(?, 'My goals', '', 1, ?, ?)", (cid, now, now))
        conn.executemany("INSERT INTO goal_contexts(goal_id, context_id) VALUES(?, ?)", [(g, cid) for g in goals])


def _migrate_3(conn):
    """Sessions can be continued after a finished review. committed_seq is the last turn a finished review
    covered, so the next review drafts only from what came after it."""
    conn.execute("ALTER TABLE sessions ADD COLUMN committed_seq INTEGER NOT NULL DEFAULT 0")
    conn.execute("UPDATE sessions SET committed_seq = (SELECT COALESCE(MAX(seq), 0) FROM turns "
                 "WHERE turns.session_id = sessions.id) WHERE state = 'reviewed'")


def _migrate_4(conn):
    """End session is a commit with no per-item review: what each commit changed, so it can be undone."""
    conn.execute(_table_sql("session_commits"))


def _migrate_5(conn):
    """Session modes: formal (every earlier session) or yapping, with the yapping style."""
    conn.execute("ALTER TABLE sessions ADD COLUMN mode TEXT NOT NULL DEFAULT 'formal' "
                 "CHECK(mode IN ('formal', 'yapping'))")
    conn.execute("ALTER TABLE sessions ADD COLUMN yap_style TEXT NOT NULL DEFAULT 'explore'")


PERSONAL_TABLES = ("personal_items", "personal_contexts", "personal_observations", "observation_contexts",
                   "personal_evidence", "personal_relations", "personal_revisions", "session_logs", "section_views",
                   "turn_topics", "helper_calls", "mental_entries", "mental_emotions", "mental_links")


def _migrate_6(conn):
    """The personal record, the Mental State timeline and the log of helper calls. Only new tables: existing
    contexts keep their text, which the history view reads as it is (`app/personal_repo.py`). Their indexes are
    created with the rest of SCHEMA right after."""
    for name in PERSONAL_TABLES:
        conn.execute(_table_sql(name))


def _migrate_7(conn):
    """The user's own wording for when a feeling was, such as "by noon". Earlier entries have none."""
    if "time_text" not in {r["name"] for r in conn.execute("PRAGMA table_info(mental_entries)")}:    # new since step 6
        conn.execute("ALTER TABLE mental_entries ADD COLUMN time_text TEXT NOT NULL DEFAULT ''")


def _migrate_8(conn):
    """A note can say which later one took its place, and a reported feeling may have no known day. Nothing that is there changes."""
    if "superseded_by" not in {r["name"] for r in conn.execute("PRAGMA table_info(personal_observations)")}:
        conn.execute("ALTER TABLE personal_observations ADD COLUMN superseded_by TEXT REFERENCES personal_observations(id) ON DELETE SET NULL")
    columns = {r["name"]: r["notnull"] for r in conn.execute("PRAGMA table_info(mental_entries)")}
    if columns["day"]:
        _rebuild(conn, "mental_entries", _table_sql("mental_entries"), list(columns))


TREE_TABLES = ("context_nodes", "entities", "entity_names", "mentions", "event_members", "relationship_periods",
               "period_sources", "context_links", "link_evidence", "structure_changes", "commit_receipts")


def _migrate_9(conn):
    """The tree of contexts, people and events with stable IDs, and connections between contexts. Only new tables and columns:
    every context, note, membership, goal link and session keeps its ID and content. No context gets a place in the tree by
    itself; the user decides that (`app/tree_repo.py`)."""
    have = {r["name"] for r in conn.execute("PRAGMA table_info(personal_observations)")}
    for name, kind in (("unfiled", "INTEGER NOT NULL DEFAULT 0"), ("topic", "TEXT NOT NULL DEFAULT ''")):
        if name not in have:
            conn.execute(f"ALTER TABLE personal_observations ADD COLUMN {name} {kind}")
    if "actor" not in {r["name"] for r in conn.execute("PRAGMA table_info(personal_revisions)")}:
        conn.execute("ALTER TABLE personal_revisions ADD COLUMN actor TEXT NOT NULL DEFAULT 'user'")
    _rebuild(conn, "personal_evidence", _table_sql("personal_evidence"),
             [r["name"] for r in conn.execute("PRAGMA table_info(personal_evidence)")])
    for name in TREE_TABLES:
        conn.execute(_table_sql(name))


PATTERN_TABLES = tuple(name for name in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)\(", SCHEMA) if name.startswith("pattern"))


def _migrate_10(conn):
    """Patterns with their evidence, reviews and prepared cards. Only new tables: nothing that was saved before changes, and no
    pattern is made from it by itself. The triggers that withdraw a card follow with the rest of the schema."""
    for name in PATTERN_TABLES:
        conn.execute(_table_sql(name))


EXPERIMENT_TABLES = tuple(name for name in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)\(", SCHEMA) if name.startswith("experiment"))


def _migrate_11(conn):
    """Life Experiments. Only new, empty tables: a strategy written down on a pattern stays there and becomes no accepted plan."""
    for name in EXPERIMENT_TABLES:
        conn.execute(_table_sql(name))


def _migrate_12(conn):
    for statement in proactive_repo.SCHEMA:
        conn.execute(statement)


SCHEMA += ";\n" + ";\n".join(proactive_repo.SCHEMA) + ";\n"
MIGRATIONS = {2: _migrate_2, 3: _migrate_3, 4: _migrate_4, 5: _migrate_5, 6: _migrate_6, 7: _migrate_7,
              8: _migrate_8, 9: _migrate_9, 10: _migrate_10, 11: _migrate_11, 12: _migrate_12}


def connect(path=":memory:"):
    """Opens (and if needed creates) a reflection database. ':memory:' gives a private
    in-memory database for session-only chats and tests. Rows come back as sqlite3.Row."""
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        _copy_before_upgrade(conn, path)
    init_schema(conn)
    return conn


def _copy_before_upgrade(conn, path):
    """Before an older database is upgraded, keeps a consistent copy next to it (reflection.db.v1.bak)."""
    version = schema_version(conn)
    if version is None or version >= SCHEMA_VERSION:
        return
    copy_path = f"{path}.v{version}.bak"
    if not os.path.exists(copy_path):
        dest = sqlite3.connect(copy_path)
        try:
            conn.backup(dest)
        finally:
            dest.close()


def schema_version(conn):
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    except sqlite3.OperationalError:
        return None
    return int(row[0]) if row else None
