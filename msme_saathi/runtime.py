"""Authenticated local demo runner. The browser capability owns one checkpoint thread."""
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
import os
import secrets
from threading import RLock
from uuid import uuid4

from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from msme_saathi.approval import current, matches, signature
from msme_saathi.checkpointer import sqlite_checkpointer
from msme_saathi.graph import build_graph
from msme_saathi.memory.store import get_default_memory_store
from msme_saathi.state import EnterpriseProfile
from msme_saathi.tool_boundary import read_adapters, tool_scope
from msme_saathi.telemetry import observe


class RunError(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code


class ResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    interrupt_id: str = Field(min_length=1, max_length=128)
    decision: str | None = Field(default=None, max_length=10)
    fields: dict = Field(default_factory=dict, max_length=20)


class DemoRunner:
    def __init__(self, db_path=None, graph_factory=build_graph, adapters=None):
        self.path = Path(db_path or os.getenv("SAATHI_DB", "data/demo.sqlite"))
        self.graph_factory = graph_factory
        self.adapters = read_adapters(adapters)
        self.lock = RLock()

    def _owners(self, conn):
        conn.execute("CREATE TABLE IF NOT EXISTS demo_owners (id TEXT PRIMARY KEY, digest TEXT NOT NULL)")
        conn.execute("""CREATE TABLE IF NOT EXISTS demo_submissions (
            thread_id TEXT NOT NULL, draft_id TEXT NOT NULL, grant TEXT NOT NULL,
            record TEXT NOT NULL, PRIMARY KEY (thread_id, draft_id))""")
        conn.commit()

    def _auth(self, conn, run_id, authorization):
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token or len(token) > 128:
            raise RunError(401, "session_token_required")
        row = conn.execute("SELECT digest FROM demo_owners WHERE id = ?", (run_id,)).fetchone()
        if not row or not compare_digest(row[0], sha256(token.encode()).hexdigest()):
            raise RunError(404, "run_not_found")

    @staticmethod
    def _config(run_id):
        return {"configurable": {"thread_id": run_id}, "recursion_limit": 60}

    @staticmethod
    def _view(snapshot):
        if snapshot.interrupts:
            pending = snapshot.interrupts[0]
            value = pending.value
            if value["type"] == "intake_question":
                return {"status": "needs_input", "interrupt_id": pending.id,
                        "question": value["question"], "fields": value["fields"]}
            if value["type"] == "approval_gate":
                draft = value["draft"]
                return {
                    "status": "needs_approval", "interrupt_id": pending.id,
                    "draft": {key: draft[key] for key in ("draft_id", "policy_id", "revision", "payload")},
                    "missing_documents": (value.get("document_report") or {}).get("missing_documents", []),
                }
            raise RunError(502, "unsupported_graph_interrupt")
        if snapshot.next:
            return {"status": "interrupted"}
        values = snapshot.values
        return {
            "status": "completed",
            "verdicts": [
                {"policy_id": verdict["policy_id"], "verdict": verdict["verdict"],
                 "demo_clause": verdict["deciding_clause"]}
                for verdict in values.get("verdicts", {}).values()
            ],
            "mock_tracking_id": (values.get("submission_result") or {}).get("tracking_id"),
        }

    def start(self, message, locale):
        run_id, token = uuid4().hex, secrets.token_urlsafe(32)
        with self.lock, sqlite_checkpointer(self.path) as saver:
            self._owners(saver.conn)
            config = self._config(run_id)
            saver.conn.execute("INSERT INTO demo_owners VALUES (?, ?)",
                               (run_id, sha256(token.encode()).hexdigest()))
            saver.conn.commit()
            graph = self.graph_factory(checkpointer=saver)
            try:
                with observe("graph", "start"), tool_scope(self.path, run_id, self.adapters):
                    graph.invoke({
                        "user_query": message, "language": locale,
                        "profile": EnterpriseProfile(enterprise_id=run_id),
                    }, config=config)
                view = self._view(graph.get_state(config))
            except Exception:
                self._delete(saver, run_id)
                raise
        return {"run_id": run_id, "token": token, **view}

    @staticmethod
    def _delete(saver, run_id):
        saver.delete_thread(run_id)
        with saver.conn:
            saver.conn.execute("DELETE FROM demo_submissions WHERE thread_id = ?", (run_id,))
            saver.conn.execute("DELETE FROM demo_owners WHERE id = ?", (run_id,))
        get_default_memory_store().forget_me(run_id)

    def forget(self, run_id, authorization):
        with self.lock, sqlite_checkpointer(self.path) as saver:
            self._owners(saver.conn)
            self._auth(saver.conn, run_id, authorization)
            self._delete(saver, run_id)

    def get(self, run_id, authorization):
        with self.lock, sqlite_checkpointer(self.path) as saver:
            self._owners(saver.conn)
            self._auth(saver.conn, run_id, authorization)
            graph = self.graph_factory(checkpointer=saver)
            return self._view(graph.get_state(self._config(run_id)))

    def resume(self, run_id, authorization, request):
        with self.lock, sqlite_checkpointer(self.path) as saver:
            self._owners(saver.conn)
            self._auth(saver.conn, run_id, authorization)
            graph = self.graph_factory(checkpointer=saver)
            config = self._config(run_id)
            snapshot = graph.get_state(config)
            pending = next(iter(snapshot.interrupts), None)
            if pending is None or pending.id != request.interrupt_id:
                raise RunError(409, "stale_interrupt")
            value = pending.value
            if value["type"] == "intake_question" and request.decision is None:
                changes = self._profile_changes(snapshot.values["profile"], request.fields, set(value["fields"]))
                reply = changes
            elif value["type"] == "approval_gate" and request.decision in {"approve", "edit", "reject"}:
                if request.decision != "reject" and not current(snapshot.values.get("approval_review")):
                    raise RunError(409, "review_expired")
                if request.decision != "reject":
                    draft = value["draft"]
                    expected = signature(
                        "review", snapshot.values["approval_review"], run_id, draft["draft_id"], draft["payload"]
                    )
                    if not matches(value["challenge"], expected):
                        raise RunError(409, "review_key_changed")
                reply = {"decision": request.decision, "challenge": value["challenge"]}
                if request.decision == "edit":
                    editable = set(EnterpriseProfile.model_fields) - {"enterprise_id", "uploaded_documents"}
                    reply["edits"] = self._profile_changes(snapshot.values["profile"], request.fields, editable)
                elif request.fields:
                    raise RunError(422, "unexpected_fields")
            else:
                raise RunError(422, "invalid_decision")
            with observe("graph", value["type"]), tool_scope(self.path, run_id, self.adapters):
                graph.invoke(Command(resume={pending.id: reply}), config=config)
            return self._view(graph.get_state(config))

    @staticmethod
    def _profile_changes(profile, changes, allowed):
        if not changes or not changes.keys() <= allowed:
            raise RunError(422, "invalid_profile_fields")
        for value in changes.values():
            if isinstance(value, str) and (not value.strip() or len(value) > 200):
                raise RunError(422, "invalid_profile_fields")
        try:
            validated = EnterpriseProfile.model_validate(profile.model_dump() | changes, strict=True)
        except ValidationError:
            raise RunError(422, "invalid_profile_fields") from None
        return {key: getattr(validated, key) for key in changes}
