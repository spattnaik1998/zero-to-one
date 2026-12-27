"""Conversations: who owns them, which release they are pinned to, and running their questions.

A question runs on a worker thread. Until its answer has passed through `ask_audited` (checked,
revised once if needed, logged) the browser is given progress steps and nothing else, so nothing
unverified or unlogged is ever shown.
"""
from __future__ import annotations

import copy
import logging
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ..agent.audit import AuditError, ask_audited
from ..agent.orchestrator import ContextLimitError, Session, open_session
from ..release import current_release_id
from .view import answer_view

log = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 2000
MAX_TURNS = 40                        # per conversation
MAX_CONVERSATIONS = 20                # per user; the oldest is dropped
IDLE_S = 8 * 3600
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

STEPS = {
    "queued": "Waiting to start",
    "thinking": "Working out what to look up",
    "checking": "Checking numbers, verdicts and citations",
    "revising": "Correcting what the check found",
    "recording": "Saving to the audit log",
}
LOOKUPS = {
    "search_notes": "Searching the analyst's notes",
    "search_analysis": "Searching the analysis",
    "find_data": "Finding tables and charts",
    "list_claims": "Looking up the verdicts",
    "get_claim": "Reading the claim",
    "get_chapter": "Reading the chapter record",
    "describe_table": "Checking the table's columns",
    "query_table": "Querying the data",
    "get_figure": "Getting the chart",
    "run_analysis": "Running a new analysis (this can take a minute)",
}


class ChatError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


@dataclass
class Conversation:
    id: str
    user: str
    session: Session
    evaluated: bool
    used: float
    turns: list = field(default_factory=list)

    @property
    def working(self) -> bool:
        return any(t["state"] == "working" for t in self.turns)


class Chat:
    def __init__(self, settings, audit, open_base=open_session, evaluated=None, workers: int = 4,
                 clock=time.monotonic):
        self.settings, self.audit, self.open_base, self.clock = settings, audit, open_base, clock
        self._check_evaluated = evaluated or self._promotable
        self._lock = threading.Lock()                         # conversations and turns
        self._releases_lock = threading.Lock()                # opening a release
        self._bases: dict[str, Session] = {}
        self._evaluated: dict[str, bool] = {}
        self._conversations: dict[str, Conversation] = {}
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="chat")

    def close(self) -> None:
        """Let questions already started finish: each is paid for, and must reach the audit log."""
        self._pool.shutdown(wait=True)

    # ------------------------------------------------------------ releases
    def _promotable(self, release_id: str) -> bool:
        from ..eval.run import promotable
        return promotable(self.settings, release_id)[0]

    def current(self) -> tuple[Session, bool]:
        """A base session on the release being served now, and whether it passed its evaluation."""
        release_id = current_release_id(self.settings)
        if not release_id:
            raise ChatError(503, "No release is being served. Ask the operator to promote one.")
        with self._releases_lock:
            if release_id not in self._bases:
                base = self.open_base(self.settings, release_id)     # re-hashes every file
                try:
                    passed = bool(self._check_evaluated(release_id))
                except Exception:
                    log.exception("could not read the evaluation of %s", release_id)
                    passed = False
                self._bases[release_id], self._evaluated[release_id] = base, passed
            return self._bases[release_id], self._evaluated[release_id]

    def status(self) -> dict:
        base, passed = self.current()
        return {"release_id": base.release_id, "evaluated": passed}

    # ------------------------------------------------------------ conversations
    def _verify_pin(self, session):
        from ..release import open_release
        if not getattr(self.settings, "build_dir", None):
            return
        try:
            release = open_release(self.settings, session.release_id)
            from ..runtime import packaged
            if packaged() and self.open_base is open_session and not self._promotable(session.release_id):
                raise ValueError("Packaged approval unavailable")
            if release.manifest["content_digest"] != session.toolset.release.manifest["content_digest"]:
                raise ValueError("Changed release")
        except (ValueError, OSError, KeyError):
            raise ChatError(503, "The pinned research release is unavailable.") from None

    def resume(self, user: str, record_id: str) -> dict:
        """Restore verified text context through a chosen audit record after restart."""
        if self.audit.verify():
            raise ChatError(503, "Audit verification failed.")
        last = self.audit.find(record_id)
        if not last or last.get("user") != user or last.get("event") != "answer":
            raise ChatError(404, "No such answer.")
        try:
            session = self.open_base(self.settings, last["release_id"]).new_session()
            self._verify_pin(session)
        except (ValueError, OSError, KeyError):
            raise ChatError(503, "The pinned research release is unavailable.") from None
        for _, _, row in self.audit.records():
            if (row.get("session_id") == last["session_id"] and row.get("user") == user
                    and row.get("event") == "answer"):
                if (row["release_id"] != session.release_id or
                        row["release_digest"] != session.toolset.release.manifest["content_digest"]):
                    raise ChatError(503, "Release mismatch in conversation.")
                if row.get("ok") and not row.get("flagged"):
                    session.messages.extend([{"role": "user", "content": row["question"]},
                                             {"role": "assistant", "content": row["answer"]}])
            if row["record_id"] == record_id:
                break
        return self._register(user, session, self._check_evaluated(session.release_id))

    def create(self, user: str) -> dict:
        base, passed = self.current()
        return self._register(user, base.new_session(), passed)

    def _register(self, user, session, passed):
        now = self.clock()
        conversation = Conversation(uuid.uuid4().hex, user, session, passed, now)
        with self._lock:
            kept = {k: c for k, c in self._conversations.items() if c.working or now - c.used <= IDLE_S}
            mine = sorted((c for c in kept.values() if c.user == user and not c.working), key=lambda c: c.used)
            for old in mine[:max(0, len(mine) - MAX_CONVERSATIONS + 1)]:
                del kept[old.id]
            kept[conversation.id] = conversation
            self._conversations = kept
            return self._snapshot(conversation)

    def _owned(self, user: str, conversation_id: str) -> Conversation:
        c = self._conversations.get(conversation_id)
        if c is None or c.user != user:                       # someone else's looks like none at all
            raise ChatError(404, "That conversation has ended. Start a new one.")
        return c

    @staticmethod
    def _snapshot(c: Conversation) -> dict:
        return {"id": c.id, "release_id": c.session.release_id, "evaluated": c.evaluated,
                "turns": copy.deepcopy(c.turns)}

    def recent(self, user: str) -> dict:
        """Only in-memory threads visible to this analyst. Listing never extends expiry."""
        with self._lock:
            now = self.clock()
            mine = sorted((c for c in self._conversations.values()
                           if c.user == user and c.turns and (c.working or now - c.used <= IDLE_S)),
                          key=lambda c: c.used, reverse=True)
            return {"items": [{"id": c.id, "title": c.turns[0]["question"][:120],
                               "count": len(c.turns), "working": c.working}
                              for c in mine[:MAX_CONVERSATIONS]]}

    def get(self, user: str, conversation_id: str) -> dict:
        with self._lock:
            return self._snapshot(self._owned(user, conversation_id))

    def turn(self, user: str, conversation_id: str, index: int) -> dict:
        with self._lock:
            turns = self._owned(user, conversation_id).turns
            if not 0 <= index < len(turns):
                raise ChatError(404, "That question isn't in this conversation.")
            return copy.deepcopy(turns[index])

    def figure(self, user: str, conversation_id: str, name: str) -> bytes:
        with self._lock:
            session = self._owned(user, conversation_id).session
        self._verify_pin(session)
        try:
            if name not in session.toolset.figures:
                raise KeyError(name)
            return session.toolset.release.file(f"figures/{name}.png").read_bytes()   # the pinned release's copy
        except (KeyError, OSError):
            raise ChatError(404, "That chart isn't in this release.") from None

    def run_chart(self, user: str, conversation_id: str, run_id: str) -> bytes:
        """A new analysis's chart, only for the conversation whose answer ran it."""
        with self._lock:
            session = self._owned(user, conversation_id).session
            ran = any(c.ok and c.name == "run_analysis" and c.result["results"][0].get("chart") == f"runs/{run_id}.png"
                      for c in list(session.calls_history))
        image = None
        self._verify_pin(session)
        if ran:
            try:
                image = session.toolset.run_chart(run_id)
            except Exception:
                log.exception("could not redraw the chart of run %s", run_id)
        if not image:
            raise ChatError(404, "That chart isn't available. Ask the question again to redraw it.")
        return image

    # ------------------------------------------------------------ questions
    def ask(self, user: str, conversation_id: str, question) -> dict:
        if not isinstance(question, str):
            raise ChatError(400, "Send the question as text.")
        question = CONTROL.sub("", question).strip()
        if not question:
            raise ChatError(400, "Type a question first.")
        if len(question) > MAX_QUESTION_CHARS:
            raise ChatError(400, f"Keep the question under {MAX_QUESTION_CHARS:,} characters.")
        try:
            question.encode("utf-8")
        except UnicodeEncodeError:
            raise ChatError(400, "The question contains characters that can't be read.") from None
        with self._lock:
            conversation = self._owned(user, conversation_id)
            if any(c.working for c in self._conversations.values() if c.user == user):
                raise ChatError(409, "Wait for your current answer before asking another question.")
            if len(conversation.turns) >= MAX_TURNS:
                raise ChatError(409, "This conversation is full. Start a new one.")
            turn = {"index": len(conversation.turns), "question": question, "state": "working",
                    "steps": [STEPS["queued"]], "answer": None, "error": None}
            conversation.turns.append(turn)
            conversation.used = self.clock()
            try:
                self._pool.submit(self._run, conversation, turn)
            except RuntimeError:                              # shutting down
                conversation.turns.pop()
                raise ChatError(503, "The server is stopping. Ask again when it restarts.") from None
            return copy.deepcopy(turn)

    def _run(self, conversation: Conversation, turn: dict) -> None:
        session = conversation.session

        def progress(stage: str, detail: str | None = None) -> None:
            step = LOOKUPS.get(detail, "Looking up the results") if stage == "tool" else STEPS.get(stage)
            if step:
                with self._lock:
                    if turn["steps"][-1] != step:
                        turn["steps"].append(step)

        session.on_event = progress
        answer = error = None
        try:
            self._verify_pin(session)
            checked, record = ask_audited(session, turn["question"], self.audit, user=conversation.user)
            answer = answer_view(checked, record, session)
        except AuditError:
            log.exception("answer withheld: the audit log could not be written")
            error = "The answer was withheld because it couldn't be saved to the audit log. Tell the operator."
        except ContextLimitError:
            error = "This conversation is too long to continue. Start a new one."
        except Exception as exc:
            log.error("question failed: %s", type(exc).__name__)
            error = "The question couldn't be answered because a service failed. Ask again in a moment."
        finally:
            session.on_event = None
            with self._lock:
                if answer is not None:
                    turn.update(state="done", answer=answer)
                else:
                    turn.update(state="error", error=error or "The question was interrupted. Ask it again.")
                conversation.used = self.clock()
