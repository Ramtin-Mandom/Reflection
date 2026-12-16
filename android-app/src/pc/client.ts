// Client for the Reflection desktop app's phone server (Settings → Phone access on the PC).
// Nothing is stored on the phone: the address, username and login token live in memory only.

export type PcTurn = {
  id: string;
  seq: number;
  role: 'user' | 'assistant' | 'journal';
  text: string;
  delivery: 'pending' | 'answered' | 'unanswered' | 'stopped' | 'reply' | 'journal';
  created_utc: string;
  /** local: the PC's model; remote: Claude or Codex, sent by the PC. */
  route: PcRoute;
};

export type PcRoute = 'local' | 'remote';

/** A block of a remote request, as the PC will send it. */
export type PcRequestSection = { key: string; title: string; text: string; removable: boolean };

export type PcMode = 'formal' | 'yapping';

export type PcSessionSummary = {
  id: string;
  title: string;
  state: 'open' | 'ended' | 'reviewed';
  updated_utc: string;
  summary: string;
  mode: PcMode;
};

/** A card a routed reply left under a turn: a goal or context change, a note, a notice, or a message for Dot.
 * `accept` and `dismiss` are the button labels (null: no such button), as on the PC. */
export type PcCard = {
  id: string;
  turn_id: string;
  kind: string;
  title: string;
  detail: string;
  why: string;
  requested: boolean;
  /** The goal, milestone or context changed since: it can't be applied as it is. */
  stale: boolean;
  accept: string | null;
  dismiss: string | null;
  /** Ask this before accepting (deleting a goal). */
  confirm: string | null;
  /** A note whose text can be edited before saving. */
  editable_text: string | null;
  /** A new goal with no context yet: choose at least one before accepting. */
  needs_contexts: boolean;
  /** Messages for Dot only: sending, sent, not_sent, unknown, handoff or not_set_up. Sent from the PC. */
  dot_state: string | null;
};

export type PcSessionView = {
  session: {
    id: string;
    title: string;
    state: 'draft' | 'open' | 'ended' | 'reviewed';
    feeling: string | null;
    depth: string;
    approach: string;
    updated_utc: string;
    context_ids: string[];
    /** Formal (reflection) or yapping (topics for fun; closing it writes nothing). */
    mode: PcMode;
    /** Yapping sessions only: debate, learn or explore. */
    style: string | null;
    route: PcRoute;
  };
  turns: PcTurn[];
  busy: boolean;
  /** For an ended session: the summary is being written, failed, or waits to be started again. */
  review: 'drafting' | 'failed' | 'waiting' | null;
  /** A remote-assisted turn: preparing on the PC, waiting for this phone's review (with the exact request), or
   * waiting for review on the PC; and why the last remote send from the phone failed. */
  remote: {
    state: 'preparing' | 'review' | 'review_on_pc' | null;
    provider: string;
    request: { text: string; sections: PcRequestSection[] } | null;
    error: string | null;
  };
  /** Cards waiting under replies, and messages for Dot. */
  cards: PcCard[];
  commit: {
    summary: string;
    contexts: string[];
    notes: number;
    milestones: number;
    undone: boolean;
  } | null;
  version: number;
};

export type PcConnection = { base: string; username: string; token: string };

export type PcContext = { id: string; name: string; body: string; updated_utc: string; version: number };

export type PcProgress = { met: number; total: number; all_met: boolean; label: string };

export type PcGoal = {
  id: string;
  title: string;
  outcome: string;
  status: 'active' | 'paused';
  pinned: boolean;
  context_ids: string[];
  milestones: { id: string; title: string; criteria: string; met: boolean }[];
  notes: { id: string; kind: 'note' | 'progress' | 'setback'; note: string; date: string }[];
  progress: PcProgress;
};

export type PcAchievement = { id: string; title: string; outcome: string; completed_utc: string };

export type PcPlanning = { contexts: PcContext[]; goals: PcGoal[]; achievements: PcAchievement[] };

export type PcNoteKind = 'note' | 'progress' | 'setback';

export type PcApproach = { id: string; label: string; term: string; description: string };

export type PcYappingStyle = { id: string; label: string; description: string };

export type PcSettings = {
  approaches: PcApproach[];
  yapping_styles: PcYappingStyle[];
  default_approach: string;
  model: string;
  /** Models installed in Ollama on the PC, as of the PC's last check. */
  models: string[];
  model_status: 'ready' | 'checking' | 'unavailable' | 'model_missing';
  /** The remote provider chosen on the PC (Settings → Providers). */
  remote: { provider: string; available: boolean; reason: string };
};

export class PcError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

/** "192.168.1.20:8765" or "http://192.168.1.20:8765/" → "http://192.168.1.20:8765". */
export function normalizeAddress(input: string): string {
  let address = input.trim().replace(/\/+$/, '');
  if (!/^https?:\/\//i.test(address)) {
    address = `http://${address}`;
  }
  if (!/:\d+$/.test(address.replace(/^https?:\/\//i, ''))) {
    address += ':8765';
  }
  return address;
}

async function request<T>(
  base: string,
  method: 'GET' | 'POST',
  path: string,
  token: string | null,
  body?: object,
  timeoutMs = 15000,
): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response: Response;
  try {
    response = await fetch(base + path, {
      method,
      headers: {
        ...(body ? { 'Content-Type': 'application/json' } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
  } catch {
    throw new PcError(0, "Can't reach the PC. Check the address, that the phone server is on, and your network.");
  } finally {
    clearTimeout(timer);
  }
  let data: { error?: string } = {};
  try {
    data = await response.json();
  } catch {
    // not JSON: handled below by status
  }
  if (!response.ok) {
    throw new PcError(response.status, data.error ?? `The PC answered with error ${response.status}.`);
  }
  return data as T;
}

export async function login(address: string, username: string, password: string): Promise<PcConnection> {
  const base = normalizeAddress(address);
  const r = await request<{ token: string; username: string }>(base, 'POST', '/api/login', null, {
    username,
    password,
  });
  return { base, username: r.username, token: r.token };
}

export function logout(c: PcConnection) {
  return request<object>(c.base, 'POST', '/api/logout', c.token, {}).catch(() => undefined);
}

export async function listSessions(c: PcConnection): Promise<PcSessionSummary[]> {
  const r = await request<{ sessions: PcSessionSummary[] }>(c.base, 'GET', '/api/sessions', c.token);
  return r.sessions;
}

/** With `since`, the PC holds the answer for up to `waitSeconds` until something changes. */
export function getSession(
  c: PcConnection,
  id: string,
  since?: number,
  waitSeconds = 20,
): Promise<PcSessionView> {
  const query = since === undefined ? '' : `?since=${since}&wait=${waitSeconds}`;
  return request<PcSessionView>(
    c.base,
    'GET',
    `/api/sessions/${encodeURIComponent(id)}${query}`,
    c.token,
    undefined,
    (waitSeconds + 10) * 1000,
  );
}

export type PcOptions = {
  feeling?: string;
  depth?: string;
  approach?: string;
  style?: string;
  context_ids?: string[];
  /** New sessions only. */
  mode?: PcMode;
  route?: PcRoute;
};

export function sendMessage(
  c: PcConnection,
  id: string | null,
  text: string,
  options: PcOptions = {},
): Promise<{ session_id: string; turn_id: string | null; danger: boolean; remote: boolean }> {
  return request(c.base, 'POST', `/api/sessions/${id ? encodeURIComponent(id) : 'new'}/messages`, c.token, {
    text,
    ...options,
  });
}

export function setOptions(c: PcConnection, id: string, options: PcOptions) {
  return request<object>(c.base, 'POST', `/api/sessions/${encodeURIComponent(id)}/options`, c.token, options);
}

/** Sends the remote request waiting for this phone's review, without the blocks in `remove`. */
export function approveRemote(c: PcConnection, id: string, remove: string[]) {
  return request<{ turn_id: string; danger: boolean }>(
    c.base,
    'POST',
    `/api/sessions/${encodeURIComponent(id)}/approve`,
    c.token,
    { remove },
  );
}

/** Nothing is sent; returns the message so it can go back to the composer. */
export function declineRemote(c: PcConnection, id: string) {
  return request<{ text: string }>(c.base, 'POST', `/api/sessions/${encodeURIComponent(id)}/decline`, c.token, {});
}

export function sessionAction(c: PcConnection, id: string, action: 'stop' | 'end' | 'continue' | 'undo') {
  return request<object>(c.base, 'POST', `/api/sessions/${encodeURIComponent(id)}/${action}`, c.token, {});
}

export function getPlanning(c: PcConnection): Promise<PcPlanning> {
  return request<PcPlanning>(c.base, 'GET', '/api/planning', c.token);
}

export function getSettings(c: PcConnection): Promise<PcSettings> {
  return request<PcSettings>(c.base, 'GET', '/api/settings', c.token);
}

export function saveSettings(
  c: PcConnection,
  changes: { default_approach?: string; model?: string },
): Promise<PcSettings> {
  return request<PcSettings>(c.base, 'POST', '/api/settings', c.token, changes);
}

export function setMilestone(c: PcConnection, id: string, met: boolean): Promise<PcProgress> {
  return request<PcProgress>(c.base, 'POST', `/api/milestones/${encodeURIComponent(id)}`, c.token, { met });
}

/** Accepts or dismisses a card under a reply. A note can carry edited `text`, a new goal its `context_ids`. */
export function cardAction(
  c: PcConnection,
  sessionId: string,
  cardId: string,
  action: 'accept' | 'dismiss',
  extra: { text?: string; context_ids?: string[] } = {},
): Promise<{ goal_ready: string | null }> {
  return request(
    c.base,
    'POST',
    `/api/sessions/${encodeURIComponent(sessionId)}/cards/${encodeURIComponent(cardId)}`,
    c.token,
    { action, ...extra },
  );
}

export function renameSession(c: PcConnection, id: string, title: string) {
  return request<{ title: string }>(c.base, 'POST', `/api/sessions/${encodeURIComponent(id)}/rename`, c.token, {
    title,
  });
}

export function addGoal(
  c: PcConnection,
  goal: { title: string; outcome: string; context_ids: string[]; milestones: { title: string; criteria: string }[] },
) {
  return request<{ goal_id: string }>(c.base, 'POST', '/api/goals', c.token, goal);
}

export function addMilestone(c: PcConnection, goalId: string, title: string, criteria: string) {
  return request<{ milestone_id: string }>(
    c.base,
    'POST',
    `/api/goals/${encodeURIComponent(goalId)}/milestones`,
    c.token,
    { title, criteria },
  );
}

export function addNote(c: PcConnection, goalId: string, kind: PcNoteKind, text: string) {
  return request<{ note_id: string }>(c.base, 'POST', `/api/goals/${encodeURIComponent(goalId)}/notes`, c.token, {
    kind,
    text,
  });
}

/** Moves a goal whose milestones are all met to Achievements. */
export function completeGoal(c: PcConnection, goalId: string) {
  return request<object>(c.base, 'POST', `/api/goals/${encodeURIComponent(goalId)}/complete`, c.token, {});
}

export function addContext(c: PcConnection, name: string, body: string) {
  return request<{ context_id: string }>(c.base, 'POST', '/api/contexts', c.token, { name, body });
}

/** Refused (409) when the context changed on the PC after `version` was fetched. */
export function editContext(c: PcConnection, id: string, name: string, body: string, version: number) {
  return request<{ version: number }>(c.base, 'POST', `/api/contexts/${encodeURIComponent(id)}`, c.token, {
    name,
    body,
    version,
  });
}
