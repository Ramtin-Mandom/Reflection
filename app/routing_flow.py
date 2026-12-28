"""Controller part: the router's side of a turn (`app/router.py`).

`app/remote_chat.py` finds out what a message needs besides an answer (a message for Dot, a change to goals) and
asks the main agent for it in the fixed format. When the answer arrives, `_dispatch` stores each part where it
belongs: the answer is the reply turn (stored by the caller), proposals and notices become cards under it that
the user confirms, and the message for Dot becomes a card: sent to Slack straight away for phone turns, or by
the user's click on the desktop. Changes are applied through `PlanningMixin.accept_proposal` like any other
suggestion, so every one is confirmed by the user and written once.
"""
from app import contexts_repo, goals_repo, matching, router
from app import proposals as proposals_mod


class RoutingMixin:
    # ------------------------------------------------------------------ step 1: what a request can name
    def request_catalog(self):
        """Every goal that isn't in Achievements (closed and paused ones too: they can be resumed or deleted),
        with milestones, and every context, labelled for a model. Returns (catalog, goal details)."""
        goals = self.goal_details(goals_repo.list_goals(self.store), notes=0)
        return matching.build_catalog(goals, contexts_repo.list_contexts(self.store)), goals

    # ------------------------------------------------------------------ step 3: dispatch the parts
    def _dispatch(self, sid, reply_id, output, automatic=True):
        """Runs on the UI thread once the answer is stored as `reply_id`. Returns the number of cards to review
        (a message for Dot isn't one: it is sent, and its result is announced with a dot_result event). Without
        `automatic` the message for Dot is a card like the others: the user reads it and sends it."""
        cards = list(output.proposals or []) + list(output.missing or [])
        dot = router.dot_card(output.dot, output.dot_from_request) if output.dot else None
        if dot:
            cards.append(dot)
        if not cards:
            return 0
        ids = proposals_mod.save_chat_proposals(self.conn_for(sid), sid, reply_id, cards)
        if dot and automatic:
            try:
                self.send_dot_card(ids[-1], session_id=sid, automatic=True)
            except (ValueError, RuntimeError, OSError):          # e.g. Credential Manager unreadable
                self._dot_card_result(sid, ids[-1], "not_sent", "The message couldn't be sent.")
        return len(cards) - (1 if dot and automatic else 0)

    # ------------------------------------------------------------------ cards that aren't changes
    def acknowledge(self, proposal_id):
        """Closes a notice card."""
        self.dismiss_proposal(proposal_id)
