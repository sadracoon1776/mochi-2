"""One bounded, opt-in draft job. The foreground remains the only state owner.

No assistant dispatch, memory retrieval, shared adapter history, durable job
storage, automatic reply, tool execution, or cloud provider in the worker.
The job gets only explicitly supplied text and a frozen presentation guide.
"""
from __future__ import annotations

from dataclasses import dataclass
from threading import Lock, Thread
import re
import time
from uuid import uuid4

from . import brain, consent

MAX_INPUT = 2400
MAX_OUTPUT = 6500
MAX_WORDS = 850
MAX_TOKENS = 1200
RUN_LIMIT = 180
RESULT_TTL = 300

COMMAND = re.compile(r"background(?:\s+(status|result|cancel)(?:\s+([a-f0-9]{12}))?[.?!]?|\s*:\s*(.*))", re.I | re.S)
_FORBIDDEN = re.compile(r"<\s*/?\s*(?:think|mochi_lesson_proposal|lesson_proposal|tool_call|function|review)\b|(?im:^\s*(?:internal review|review notes|private analysis)\s*:)", re.I)


def command(text):
    return COMMAND.fullmatch(text.strip()) if isinstance(text, str) and len(text) <= 8000 else None


def _route(application, owner):
    adapter = brain._adapter(application, owner)
    return (adapter.choice if adapter and adapter.choice is not None else brain._environment_choice(), brain._locked(), brain._local_ollama_allowed())


@dataclass(frozen=True)
class DraftSpec:
    instruction: str
    kind: str
    topic: str
    guide: str
    model: str | None
    native_demand: tuple[tuple[str, object], ...]


def _draft(spec):
    """Pure native composition or a single explicitly chosen local invocation.

    No application reference is passed. No call may execute generated text.
    An interrupted/length-limited response is never exposed as a completed draft.
    """
    if not spec.model:
        demand = dict(spec.native_demand)
        if spec.kind == "fiction":
            return brain._story(demand), "native_compositional_fiction"
        if spec.kind == "shorten":
            return brain._shorten(spec.topic), "native_extractive_edit"
        if spec.kind == "literal_message":
            body = spec.topic.strip()
            greeting = "Hi " + demand["recipient"] + ",\n\n" if demand.get("recipient") else ""
            ending = "\n\nThanks." if demand["format"] in {"email", "letter"} else ""
            return greeting + body + ending, "native_literal_draft"
        return None, "native_unavailable"
    name = spec.model
    if brain._native_only() or not brain.MODEL_NAME.fullmatch(name) or brain.cloud_name(name):
        return None, "local_writer_unavailable"
    # The selected model's local-only roster was observed at submission.
    # This bounded read-only provider request does not share BrainAdapter state.
    body = {"model": name, "stream": False, "think": False, "keep_alive": "5m",
            "options": {"num_ctx": 8192, "num_predict": MAX_TOKENS, "temperature": 0.4, "repeat_penalty": 1.15},
            "messages": [{"role": "system", "content": spec.guide},
                         {"role": "user", "content": spec.instruction}]}
    result = brain._call("/api/chat", body, timeout=120)
    if result.get("done_reason") == "length" or result.get("done") is False:
        return None, "incomplete_draft"
    return result["message"]["content"], "selected_local_writer"


def _repetitive(text):
    # A small model can enter a fluent-looking loop before its token limit.
    # Reject substantial copied passages, not ordinary repeated words.
    words = re.findall(r"\w+", text.casefold())
    if len(words) < 48:
        return False
    windows = [tuple(words[i:i + 8]) for i in range(len(words) - 7)]
    redundant = len(windows) - len(set(windows))
    sentences = [tuple(re.findall(r"\w+", part.casefold()))
                 for part in re.split(r"[.!?\n]+", text)]
    long_sentences = [sentence for sentence in sentences if len(sentence) >= 12]
    return (redundant >= 16 and redundant / len(windows) >= 0.03
            or len(long_sentences) - len(set(long_sentences)) >= 3)


def _valid(text):
    return (isinstance(text, str) and bool(text.strip()) and len(text) <= MAX_OUTPUT
            and len(text.split()) <= MAX_WORDS and not _FORBIDDEN.search(text)
            and not consent.protected_memory_text(text) and not consent.sensitive(text)
            and not any(ord(c) < 32 and c not in "\t\r\n" for c in text))


@dataclass
class _Job:
    id: str
    owner: str
    session: str
    epoch: str
    route: tuple
    provider: bool
    started: float
    status: str = "running"
    output: str | None = None
    source: str | None = None
    finished: float | None = None


class DraftJobs:
    """Single application-scoped slot. Even cancellation cannot start a
    second worker until the first has returned. No job survives a restart."""
    def __init__(self):
        self._lock = Lock()
        self._job = None
        self._active = False

    def busy(self):
        with self._lock:
            return self._active

    def _clear_expired(self, application):
        job = self._job
        if not job:
            return
        if (application.session_epoch(job.owner, job.session) != job.epoch
                or (job.provider and job.route != _route(application, job.owner))
                or (job.finished is not None and time.monotonic() - job.finished >= RESULT_TTL)
                or (job.status == "running" and time.monotonic() - job.started >= RUN_LIMIT)):
            job.status = "discarded"
            job.output = None
            if not self._active:
                self._job = None

    def cancel_session(self, owner, session):
        with self._lock:
            job = self._job
            if job and (job.owner, job.session) == (owner, session):
                job.status = "discarded"
                job.output = None
                if not self._active:
                    self._job = None

    def cancel_owner(self, owner):
        with self._lock:
            job = self._job
            if job and job.owner == owner:
                job.status = "discarded"
                job.output = None
                if not self._active:
                    self._job = None

    def _run(self, job, spec):
        text, source = None, None
        try:
            text, source = _draft(spec)
            if not _valid(text) or (source == "selected_local_writer" and (len(text.split()) > 550 or _repetitive(text))):
                text = None
        except Exception:
            text = None
        finally:
            with self._lock:
                if self._job is job:
                    if job.status == "running":
                        if time.monotonic() - job.started >= RUN_LIMIT:
                            job.status = "discarded"
                        else:
                            job.status = "ready" if text is not None else "failed"
                            job.output = text.strip() if text is not None else None
                            job.source = source if text is not None else None
                        job.finished = time.monotonic()
                    if job.status == "discarded":
                        self._job = None
                self._active = False

    def handle(self, application, owner, session, parsed):
        action, job_id, instruction = parsed.groups()
        action = (action or "").casefold()
        with self._lock:
            self._clear_expired(application)
            job = self._job
            if instruction is None:
                if not job or (job.owner, job.session) != (owner, session) or (job_id and job.id != job_id.casefold()):
                    return "There is no background draft available in this conversation.", "none"
                if action == "cancel":
                    job.status = "discarded"
                    job.output = None
                    if not self._active:
                        self._job = None
                    return ("Background draft discarded. A running local request may take time to stop; no result will be inserted.", "cancelled")
                if action == "status":
                    status = "cancelled; finishing cleanup" if job.status == "discarded" else job.status
                    return f"Background draft {job.id}: {status}. Use Background result or Background cancel.", job.status
                if job.status == "ready":
                    output, source = job.output, job.source
                    # Consume exactly once. Result remains a draft, not a
                    # fact, verified action or durable chat/memory record.
                    self._job = None
                    label = ("Native offline draft (bounded, not a long neural answer)" if source.startswith("native_")
                             else "Local background draft (not independently fact-verified)")
                    return f"{label}:\n\n{output}\n\nNothing was sent, executed or saved as a lesson.", "ready"
                if job.status == "failed":
                    self._job = None
                    return "I couldn't produce a complete safe background draft. Nothing was saved. Try a shorter explicit writing request.", "failed"
                return "The background draft is still running or being discarded. You can keep chatting.", job.status
            if self._active or job:
                return "A background draft is already running or awaiting collection. One draft at a time.", "busy"
            if not 0 < len(instruction) <= MAX_INPUT:
                return "Give me one explicit writing request within 2,400 characters.", "invalid"
            # The existing native grammar is the first interpretation. Long
            # modifiers and explicit essay/report forms are confined to this
            # opt-in draft command, not a new general-purpose action route.
            demand = brain.writing_demand(instruction)
            if not demand:
                simple = re.sub(r"^(write|draft|compose|create) (a|an) (?:long|detailed|extended) ", r"\1 \2 ", instruction, count=1, flags=re.I)
                demand = brain.writing_demand(simple)
                report = re.fullmatch(r"(?:write|draft|compose) (?:a|an) (?:(?:long|detailed|extended) )?(report|article|essay) (?:about|on|using) (.+)", instruction, re.I|re.S)
                if not demand and report:
                    demand = {"kind": "local_writer", "format": report[1].casefold(), "topic": report[2]}
            if (not demand or consent.sensitive(instruction) or consent.protected_memory_text(instruction)
                    or demand["kind"] not in {"fiction", "shorten", "literal_message", "local_writer"}):
                return "Background mode is for explicit non-private writing or editing drafts only. I won't perform tasks, access private records, or run commands.", "invalid"
            # This route runs on the serial foreground, not in the worker.
            # No implicit provider selection; preserve the offline lock.
            local = None if demand["kind"] in {"shorten", "literal_message"} else brain.model(application, owner)
            if not local and demand["kind"] == "local_writer":
                return "The native offline writer is limited to short fiction, literal drafts and excerpts. Select a local writer for longer free-form prose.", "unavailable"
            guide = ("You are Mochi's isolated writing component. Create only a draft using the supplied request. "
                     "Do not access tools, invent sources or factual details, claim actions, emit hidden blocks, or learn. "
                     "Mark unsupported factual details as gaps. Fiction must remain fiction. "
                     "Return a complete draft with a clear ending, no repeated passages, in about 350 words and no more than 550 words. "
                     + application.temperament.guidance(owner))
            epoch = application.session_epoch(owner, session)
            if not epoch:
                return "Start this job from an active conversation.", "invalid"
            spec = DraftSpec(instruction, demand["kind"], demand["topic"], guide, local, tuple(demand.items()))
            job = _Job(uuid4().hex[:12], owner, session, epoch, _route(application, owner), bool(local), time.monotonic())
            self._job, self._active = job, True
            try:
                Thread(target=self._run, args=(job, spec), name="mochi-draft-worker", daemon=True).start()
            except RuntimeError:
                self._job, self._active = None, False
                return "The local background writer could not start. Nothing was saved.", "failed"
            return (f"Background draft {job.id} started. Keep chatting; use Background status, Background result or Background cancel. "
                    "While it runs, quick foreground chat uses native/local paths.", "started")


def manager(application):
    # Only the serial foreground creates/looks up the manager.
    jobs = getattr(application, "_background_drafts", None)
    if jobs is None:
        jobs = DraftJobs()
        application._background_drafts = jobs
    return jobs


def busy(application):
    jobs = getattr(application, "_background_drafts", None)
    return bool(jobs and jobs.busy())


def cancel_session(application, owner, session):
    jobs = getattr(application, "_background_drafts", None)
    if jobs:
        jobs.cancel_session(owner, session)
