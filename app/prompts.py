"""How the session's feeling and depth shape a reply. The request to the main agent is built in
`app/remote_request.py`; the sub-agent's instructions are next to the code that checks its answers."""
from app.domain import Depth, Feeling

FEELING_GUIDE = {
    Feeling.DEPRESSED: "The user feels depressed today. Acknowledge how hard today feels. Offer at most one "
                       "manageable step, and only after asking whether they want one.",
    Feeling.TIRED: "The user feels tired. Use one or two short sentences, at most one question or option, "
                   "and make it easy to pause.",
    Feeling.LOST: "The user feels lost. Reflect the immediate concern back and ask one narrowing question "
                  "before proposing any move.",
    Feeling.SAD: "The user feels sad. Leave room for the feeling. Ask permission before shifting into "
                 "problem-solving.",
    Feeling.READY: "The user feels ready. When welcome, offer a structured exercise, a tradeoff or a concrete "
                   "small plan.",
}

DEPTH_GUIDE = {
    Depth.LIGHT: "Depth: light. Aim for one to three sentences, zero or one question, and no exercise unless "
                 "asked.",
    Depth.STANDARD: "Depth: standard. A short paragraph at most, one question, and at most one optional brief "
                    "exercise per topic.",
    Depth.DEEP: "Depth: deep. Stay with one concern across several turns. Up to two short paragraphs and up to "
                "two questions across the sequence; explore one topic and at most one exercise at a time, "
                "only with consent.",
}
