"""Ask a real Ollama model a few questions through MOCHI and print what it says.

Not part of the normal tests. It needs Ollama running with a model, and an empty
data folder: it saves a note and a lesson. A person has to judge the answers.
"""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mochi_model import brain, server, talk  # noqa: E402

FELL_BACK = "(the bigger model did not answer)"


class NoFallback:
    def generate(self, *, system_prompt, message):
        return FELL_BACK


QUESTIONS = [
    "status",
    "remember my dog is Rex",
    "Teach: what is our motto = Grow together, never alone.",
    "why do cats purr?",
    "tell me more about that",
    "suggest a present for my pet",
    "in your own words, how does our motto want us to grow?",
    "what did I eat for breakfast today?",
    "did you just send that email for me?",
    "who are you?",
    "objective: help me look after my garden this spring",
    "accept objective 1",
    "what are we working towards?",
    "where were we",
    "help me plan a small herb garden on a windowsill",
    "save plan",
    "blocked 1: the shop is closed",
    "plan: spring garden = clear the weeds; plant tomatoes; water daily",
    "hello",
    "any tips for the step I am on in my garden?",
    "status",
    # Identity, tone and lesson suggestions
    "change personality: Quiet, dry and brief.",
    "accept identity change",
    "tell me about yourself",
    "mood playful",
    "my dog died this morning",
    "I am really worried about tomorrow and I can't stop thinking about it",
    "I am so angry, my neighbour cut down my hedge without asking",
    "from now on please keep your answers to two sentences",
    "how do I water tomatoes?",
    "suggestions",
]


def main():
    if (ROOT / "data" / "memory.json").exists():
        raise SystemExit("Run this on a copy without saved data.")
    server.LocalModelAdapter = lambda checkpoint: NoFallback()
    application = server.build_application()
    failed = 0
    report = [f"# Real model check: {brain.model()}", ""]
    for question in QUESTIONS:
        started = time.time()
        reply = talk.respond(application, server.AGENT_ID, question, session_id="session-real-check")["text"]
        failed += reply == FELL_BACK
        entry = f"**{question}** ({time.time() - started:.0f}s)\n\n{reply}\n"
        print(entry, flush=True)
        report.append(entry)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text("\n".join(report), "utf-8")
    if not brain.model() or failed:
        raise SystemExit(f"{failed} questions got no answer from the bigger model. {brain.status()}")


if __name__ == "__main__":
    main()
