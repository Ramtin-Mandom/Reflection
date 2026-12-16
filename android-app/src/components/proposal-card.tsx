import { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { Button } from '@/components/button';
import { Chip } from '@/components/chip';
import { TextField } from '@/components/text-field';
import { Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';
import type { PcCard, PcContext } from '@/pc/client';
import { confirm } from '@/utils/confirm';

const DOT_STATUS: Record<string, string> = {
  sending: 'Sending to Dot…',
  sent: '✓ Sent to Dot. Slack confirmed it.',
  unknown: "Delivery unknown: Slack didn't confirm. Check your DM with Dot before sending it again on the PC.",
  handoff: "Slack doesn't allow sending automatically here. Copy it from the PC and paste it in your DM with Dot.",
  not_sent: 'Not sent. Try again from the PC.',
  not_set_up: "Not sent: Send to Dot isn't set up yet. Set it up in Settings on the PC.",
};

type Props = {
  card: PcCard;
  contexts: PcContext[];
  disabled?: boolean;
  onAction: (action: 'accept' | 'dismiss', extra?: { text?: string; context_ids?: string[] }) => Promise<boolean>;
};

/** A suggestion or request from a reply, with the same buttons as on the PC. Adjusting a goal change stays on
 * the PC; a note's text can be edited and a new goal given its contexts here. */
export function ProposalCard({ card, contexts, disabled, onAction }: Props) {
  const theme = useTheme();
  const [working, setWorking] = useState(false);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(card.editable_text ?? '');
  const [chosen, setChosen] = useState<string[]>([]);
  const isDot = card.dot_state !== null;
  const prefix = isDot || card.kind === 'notice' || card.kind === 'choose' ? '' : card.requested ? 'Your request · ' : 'Suggestion · ';

  const run = async (action: 'accept' | 'dismiss') => {
    if (action === 'accept' && card.confirm && !(await confirm('Are you sure?', card.confirm, card.accept ?? 'OK'))) {
      return;
    }
    const extra: { text?: string; context_ids?: string[] } = {};
    if (action === 'accept' && editing && card.editable_text !== null) extra.text = text.trim();
    if (action === 'accept' && card.needs_contexts) extra.context_ids = chosen;
    setWorking(true);
    await onAction(action, extra);
    setWorking(false);
  };

  const off = disabled || working;
  return (
    <View style={[styles.card, { backgroundColor: theme.backgroundElement, borderColor: theme.border }]}>
      <Text style={[styles.title, { color: theme.text }]}>{prefix + card.title}</Text>
      {card.detail ? <Text style={[styles.body, { color: theme.text }]}>{card.detail}</Text> : null}
      {card.why ? <Text style={[styles.meta, { color: theme.textSecondary }]}>Why: {card.why}</Text> : null}
      {isDot ? (
        <Text style={[styles.meta, { color: theme.textSecondary }]}>{DOT_STATUS[card.dot_state ?? ''] ?? ''}</Text>
      ) : null}
      {editing ? <TextField label="Note" value={text} onChangeText={setText} multiline maxLength={4000} /> : null}
      {card.needs_contexts ? (
        <>
          <Text style={[styles.meta, { color: theme.textSecondary }]}>
            Choose at least one context for this goal.
          </Text>
          <View style={styles.row}>
            {contexts.map((c) => (
              <Chip
                key={c.id}
                label={c.name}
                selected={chosen.includes(c.id)}
                disabled={off}
                onPress={() =>
                  setChosen((ids) => (ids.includes(c.id) ? ids.filter((x) => x !== c.id) : [...ids, c.id]))
                }
              />
            ))}
          </View>
        </>
      ) : null}
      {card.stale && card.accept && !isDot ? (
        <Text style={[styles.meta, { color: theme.textSecondary }]}>
          This changed since it was suggested. Adjust it on the PC, or dismiss it.
        </Text>
      ) : null}
      <View style={styles.row}>
        {card.accept ? (
          <Button
            label={card.accept}
            variant="primary"
            disabled={off || card.stale || (card.needs_contexts && chosen.length === 0) || (editing && !text.trim())}
            onPress={() => void run('accept')}
          />
        ) : null}
        {card.editable_text !== null && !editing ? (
          <Button label="Edit…" disabled={off} onPress={() => setEditing(true)} />
        ) : null}
        {card.dismiss ? <Button label={card.dismiss} disabled={off} onPress={() => void run('dismiss')} /> : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: { gap: Spacing.two, padding: Spacing.three, borderRadius: Radius, borderWidth: 1, alignSelf: 'stretch' },
  title: { fontSize: 16, fontWeight: '600' },
  body: { fontSize: 15, lineHeight: 22 },
  meta: { fontSize: 14, lineHeight: 20 },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: Spacing.two },
});
