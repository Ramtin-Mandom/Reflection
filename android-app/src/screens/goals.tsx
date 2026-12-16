import { useFocusEffect } from 'expo-router';
import { useCallback, useState, type ReactNode } from 'react';
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { Button } from '@/components/button';
import { Chip } from '@/components/chip';
import { TextField } from '@/components/text-field';
import { MaxContentWidth, MinTarget, Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';
import {
  addContext,
  addGoal,
  addMilestone,
  addNote,
  completeGoal,
  editContext,
  type PcConnection,
  type PcContext,
  type PcGoal,
  type PcNoteKind,
} from '@/pc/client';
import { useReflection } from '@/state/reflection-store';
import { confirm } from '@/utils/confirm';

type Form =
  | { kind: 'goal' }
  | { kind: 'milestone' | 'note'; goalId: string }
  | { kind: 'context'; contextId: string | null };

const NOTE_KINDS: { id: PcNoteKind; label: string }[] = [
  { id: 'progress', label: 'Progress' },
  { id: 'note', label: 'Note' },
  { id: 'setback', label: 'Setback' },
];

/** Goals, Achievements and contexts from the PC. Changes made here are saved on the PC; deleting goals or
 * contexts stays on the PC. */
export function Goals() {
  const theme = useTheme();
  const { planning, refreshPlanning, changePlanning, toggleMilestone, error } = useReflection();
  const [refreshing, setRefreshing] = useState(false);
  const [form, setForm] = useState<Form | null>(null);
  const contexts = planning?.contexts ?? [];
  const goals = planning?.goals ?? [];
  const achievements = planning?.achievements ?? [];
  const contextName = (id: string) => contexts.find((c) => c.id === id)?.name ?? '';

  const refresh = useCallback(async () => {
    setRefreshing(true);
    await refreshPlanning();
    setRefreshing(false);
  }, [refreshPlanning]);

  useFocusEffect(
    useCallback(() => {
      void refreshPlanning();
    }, [refreshPlanning]),
  );

  const save = async (fn: (c: PcConnection) => Promise<unknown>) => {
    if (await changePlanning(fn)) setForm(null);
  };

  const complete = async (goal: PcGoal) => {
    if (
      await confirm(
        'Complete goal',
        `Move “${goal.title}” to Achievements with its milestones and notes?`,
        'Complete goal',
      )
    ) {
      await changePlanning((c) => completeGoal(c, goal.id));
    }
  };

  const onTick = (goal: PcGoal, milestoneId: string, met: boolean) => {
    toggleMilestone(milestoneId, met);
    const allMet = goal.milestones.every((m) => (m.id === milestoneId ? met : m.met));
    if (met && allMet) {
      void (async () => {
        if (
          await confirm(
            'All milestones met',
            `Every milestone of “${goal.title}” is met. Complete the goal and move it to Achievements?`,
            'Complete goal',
            'Not now',
          )
        ) {
          await changePlanning((c) => completeGoal(c, goal.id));
        }
      })();
    }
  };

  return (
    <SafeAreaView edges={['top']} style={[styles.screen, { backgroundColor: theme.background }]}>
      <ScrollView
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={refresh} />}>
        <View style={styles.headerRow}>
          <Text style={[styles.title, styles.flex, { color: theme.text }]}>Goals</Text>
          <Button
            label="New goal"
            variant="primary"
            disabled={!planning || form?.kind === 'goal'}
            onPress={() => setForm({ kind: 'goal' })}
          />
        </View>
        <Text style={[styles.meta, { color: theme.textSecondary }]}>
          Saved on your PC. Tap a milestone to mark it met. Deleting goals and contexts is done on the PC.
        </Text>
        {error ? <Text style={[styles.meta, { color: theme.text }]}>{error}</Text> : null}
        {!planning ? (
          <Text style={[styles.meta, { color: theme.textSecondary }]}>Loading from your PC…</Text>
        ) : null}
        {form?.kind === 'goal' ? (
          <GoalForm contexts={contexts} onCancel={() => setForm(null)} onSave={(goal) => save((c) => addGoal(c, goal))} />
        ) : null}
        {planning && goals.length === 0 && form?.kind !== 'goal' ? (
          <Text style={[styles.body, { color: theme.textSecondary }]}>No active goals.</Text>
        ) : null}

        {goals.map((goal) => {
          const met = goal.milestones.filter((m) => m.met).length;
          const total = goal.milestones.length;
          const latest = goal.notes[0];
          const open = form && 'goalId' in form && form.goalId === goal.id ? form.kind : null;
          return (
            <View key={goal.id} style={[styles.card, { backgroundColor: theme.backgroundElement }]}>
              <Text style={[styles.goalTitle, { color: theme.text }]}>
                {goal.title}
                {goal.status === 'paused' ? ' (paused)' : ''}
              </Text>
              {goal.outcome ? (
                <Text style={[styles.body, { color: theme.textSecondary }]}>{goal.outcome}</Text>
              ) : null}
              <Text style={[styles.progress, { color: theme.accent }]}>
                {total ? `${met} of ${total} milestones met` : 'No milestones yet'}
              </Text>

              <View style={styles.milestones}>
                {goal.milestones.map((milestone) => (
                  <Pressable
                    key={milestone.id}
                    accessibilityRole="checkbox"
                    accessibilityState={{ checked: milestone.met }}
                    accessibilityHint={milestone.criteria || undefined}
                    onPress={() => onTick(goal, milestone.id, !milestone.met)}
                    style={({ pressed }) => [styles.milestone, pressed && { opacity: 0.7 }]}>
                    <View
                      style={[
                        styles.box,
                        {
                          borderColor: milestone.met ? theme.accent : theme.border,
                          backgroundColor: milestone.met ? theme.accent : 'transparent',
                        },
                      ]}>
                      {milestone.met ? (
                        <Text style={[styles.tick, { color: theme.onAccent }]}>✓</Text>
                      ) : null}
                    </View>
                    <View style={styles.flex}>
                      <Text style={[styles.body, { color: theme.text }]}>{milestone.title}</Text>
                      {milestone.criteria ? (
                        <Text style={[styles.meta, { color: theme.textSecondary }]}>
                          Done when: {milestone.criteria}
                        </Text>
                      ) : null}
                    </View>
                  </Pressable>
                ))}
              </View>

              {latest ? (
                <Text style={[styles.meta, { color: theme.textSecondary }]}>
                  Latest {latest.kind === 'setback' ? 'setback' : latest.kind === 'progress' ? 'progress' : 'note'}{' '}
                  ({latest.date}): {latest.note}
                </Text>
              ) : null}
              {goal.context_ids.length ? (
                <Text style={[styles.meta, { color: theme.textSecondary }]}>
                  Contexts: {goal.context_ids.map(contextName).filter(Boolean).join(', ')}
                </Text>
              ) : null}

              {open === 'milestone' ? (
                <MilestoneForm
                  onCancel={() => setForm(null)}
                  onSave={(title, criteria) => save((c) => addMilestone(c, goal.id, title, criteria))}
                />
              ) : null}
              {open === 'note' ? (
                <NoteForm
                  onCancel={() => setForm(null)}
                  onSave={(kind, text) => save((c) => addNote(c, goal.id, kind, text))}
                />
              ) : null}
              {open ? null : (
                <View style={styles.row}>
                  {goal.progress.all_met ? (
                    <Button label="Complete goal" variant="primary" onPress={() => void complete(goal)} />
                  ) : null}
                  <Button label="Add milestone" onPress={() => setForm({ kind: 'milestone', goalId: goal.id })} />
                  <Button label="Add note" onPress={() => setForm({ kind: 'note', goalId: goal.id })} />
                </View>
              )}
            </View>
          );
        })}

        {achievements.length ? (
          <>
            <Text style={[styles.section, { color: theme.text }]}>Achievements</Text>
            {achievements.map((a) => (
              <View key={a.id} style={[styles.card, { borderColor: theme.border, borderWidth: 1 }]}>
                <Text style={[styles.goalTitle, { color: theme.text }]}>✓ {a.title}</Text>
                {a.outcome ? <Text style={[styles.body, { color: theme.textSecondary }]}>{a.outcome}</Text> : null}
                {a.completed_utc ? (
                  <Text style={[styles.meta, { color: theme.textSecondary }]}>
                    Completed {a.completed_utc.slice(0, 10)}
                  </Text>
                ) : null}
              </View>
            ))}
          </>
        ) : null}

        <View style={styles.headerRow}>
          <Text style={[styles.section, styles.flex, { color: theme.text }]}>Contexts</Text>
          <Button
            label="New context"
            disabled={!planning || (form?.kind === 'context' && form.contextId === null)}
            onPress={() => setForm({ kind: 'context', contextId: null })}
          />
        </View>
        {form?.kind === 'context' && form.contextId === null ? (
          <ContextForm
            onCancel={() => setForm(null)}
            onSave={(name, body) => save((c) => addContext(c, name, body))}
          />
        ) : null}
        {planning && contexts.length === 0 ? (
          <Text style={[styles.meta, { color: theme.textSecondary }]}>No contexts yet.</Text>
        ) : null}
        {contexts.map((context) =>
          form?.kind === 'context' && form.contextId === context.id ? (
            <ContextForm
              key={context.id}
              context={context}
              onCancel={() => setForm(null)}
              onSave={(name, body) => save((c) => editContext(c, context.id, name, body, context.version))}
            />
          ) : (
            <View key={context.id} style={[styles.card, { borderColor: theme.border, borderWidth: 1 }]}>
              <View style={styles.headerRow}>
                <Text style={[styles.goalTitle, styles.flex, { color: theme.text }]}>{context.name}</Text>
                <Button
                  label="Edit"
                  variant="quiet"
                  onPress={() => setForm({ kind: 'context', contextId: context.id })}
                />
              </View>
              {context.body.trim() ? (
                context.body
                  .trim()
                  .split(/\n\s*\n/)
                  .map((entry, i) => (
                    <Text key={i} style={[styles.body, { color: theme.text }]}>
                      {entry}
                    </Text>
                  ))
              ) : (
                <Text style={[styles.meta, { color: theme.textSecondary }]}>Nothing written yet.</Text>
              )}
            </View>
          ),
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

function FormCard({ children }: { children: ReactNode }) {
  const theme = useTheme();
  return (
    <View style={[styles.card, { borderColor: theme.accent, borderWidth: 1, backgroundColor: theme.background }]}>
      {children}
    </View>
  );
}

function FormButtons({ onSave, onCancel, saveLabel, disabled }: {
  onSave: () => Promise<void> | void;
  onCancel: () => void;
  saveLabel: string;
  disabled: boolean;
}) {
  const [working, setWorking] = useState(false);
  return (
    <View style={styles.row}>
      <Button
        label={working ? 'Saving…' : saveLabel}
        variant="primary"
        disabled={disabled || working}
        onPress={async () => {
          setWorking(true);
          await onSave();
          setWorking(false);
        }}
      />
      <Button label="Cancel" variant="quiet" disabled={working} onPress={onCancel} />
    </View>
  );
}

function GoalForm({ contexts, onSave, onCancel }: {
  contexts: PcContext[];
  onSave: (goal: { title: string; outcome: string; context_ids: string[]; milestones: { title: string; criteria: string }[] }) => Promise<void>;
  onCancel: () => void;
}) {
  const theme = useTheme();
  const [title, setTitle] = useState('');
  const [outcome, setOutcome] = useState('');
  const [chosen, setChosen] = useState<string[]>([]);
  const [milestones, setMilestones] = useState('');
  const lines = milestones
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
  return (
    <FormCard>
      <TextField label="Goal" value={title} onChangeText={setTitle} placeholder="Practice twice a week" maxLength={200} />
      <TextField label="Outcome (optional)" value={outcome} onChangeText={setOutcome} placeholder="What it looks like when it's done" />
      <Text style={[styles.label, { color: theme.textSecondary }]}>Contexts · at least one</Text>
      {contexts.length === 0 ? (
        <Text style={[styles.meta, { color: theme.textSecondary }]}>Add a context below first.</Text>
      ) : null}
      <View style={styles.row}>
        {contexts.map((c) => (
          <Chip
            key={c.id}
            label={c.name}
            selected={chosen.includes(c.id)}
            onPress={() => setChosen((ids) => (ids.includes(c.id) ? ids.filter((x) => x !== c.id) : [...ids, c.id]))}
          />
        ))}
      </View>
      <TextField
        label="Milestones (optional, one per line)"
        value={milestones}
        onChangeText={setMilestones}
        multiline
      />
      <FormButtons
        saveLabel="Add goal"
        disabled={!title.trim() || chosen.length === 0}
        onCancel={onCancel}
        onSave={() =>
          onSave({
            title: title.trim(),
            outcome: outcome.trim(),
            context_ids: chosen,
            milestones: lines.map((l) => ({ title: l, criteria: '' })),
          })
        }
      />
    </FormCard>
  );
}

function MilestoneForm({ onSave, onCancel }: {
  onSave: (title: string, criteria: string) => Promise<void>;
  onCancel: () => void;
}) {
  const [title, setTitle] = useState('');
  const [criteria, setCriteria] = useState('');
  return (
    <FormCard>
      <TextField label="Milestone" value={title} onChangeText={setTitle} maxLength={200} />
      <TextField label="How you'll know it's done (optional)" value={criteria} onChangeText={setCriteria} maxLength={400} />
      <FormButtons
        saveLabel="Add milestone"
        disabled={!title.trim()}
        onCancel={onCancel}
        onSave={() => onSave(title.trim(), criteria.trim())}
      />
    </FormCard>
  );
}

function NoteForm({ onSave, onCancel }: {
  onSave: (kind: PcNoteKind, text: string) => Promise<void>;
  onCancel: () => void;
}) {
  const [kind, setKind] = useState<PcNoteKind>('progress');
  const [text, setText] = useState('');
  return (
    <FormCard>
      <View style={styles.row}>
        {NOTE_KINDS.map((k) => (
          <Chip key={k.id} label={k.label} selected={kind === k.id} onPress={() => setKind(k.id)} />
        ))}
      </View>
      <TextField label="Note for today" value={text} onChangeText={setText} multiline maxLength={4000} />
      <FormButtons saveLabel="Save note" disabled={!text.trim()} onCancel={onCancel} onSave={() => onSave(kind, text.trim())} />
    </FormCard>
  );
}

function ContextForm({ context, onSave, onCancel }: {
  context?: PcContext;
  onSave: (name: string, body: string) => Promise<void>;
  onCancel: () => void;
}) {
  const theme = useTheme();
  const [name, setName] = useState(context?.name ?? '');
  const [body, setBody] = useState(context?.body ?? '');
  return (
    <FormCard>
      <TextField label="Name" value={name} onChangeText={setName} placeholder="Study" maxLength={80} />
      <TextField label="What to keep in mind" value={body} onChangeText={setBody} multiline maxLength={4000} />
      {context ? (
        <Text style={[styles.meta, { color: theme.textSecondary }]}>
          If this context changes on the PC before you save, reload and edit it again.
        </Text>
      ) : null}
      <FormButtons
        saveLabel={context ? 'Save context' : 'Add context'}
        disabled={!name.trim()}
        onCancel={onCancel}
        onSave={() => onSave(name.trim(), body)}
      />
    </FormCard>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
  },
  flex: {
    flex: 1,
  },
  headerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.two,
  },
  row: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: Spacing.two,
  },
  label: {
    fontSize: 14,
    fontWeight: '600',
  },
  content: {
    padding: Spacing.three,
    gap: Spacing.three,
    maxWidth: MaxContentWidth,
    width: '100%',
    alignSelf: 'center',
  },
  title: {
    fontSize: 26,
    fontWeight: '600',
  },
  section: {
    fontSize: 20,
    fontWeight: '600',
    marginTop: Spacing.two,
  },
  meta: {
    fontSize: 14,
    lineHeight: 20,
  },
  card: {
    borderRadius: Radius,
    padding: Spacing.three,
    gap: Spacing.two,
  },
  goalTitle: {
    fontSize: 18,
    fontWeight: '600',
  },
  body: {
    fontSize: 16,
    lineHeight: 24,
  },
  progress: {
    fontSize: 15,
    fontWeight: '600',
  },
  milestones: {
    gap: Spacing.one,
  },
  milestone: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.two,
    minHeight: MinTarget,
  },
  box: {
    width: 24,
    height: 24,
    borderWidth: 2,
    borderRadius: 4,
    alignItems: 'center',
    justifyContent: 'center',
  },
  tick: {
    fontSize: 14,
    fontWeight: '700',
  },
});
