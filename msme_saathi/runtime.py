"""Authenticated local demo runner. The browser capability owns one checkpoint thread."""
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
import os
from queue import Queue
import secrets
from threading import RLock, Thread
from uuid import uuid4

from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from msme_saathi.approval import current, matches, signature
from msme_saathi.checkpointer import sqlite_checkpointer
from msme_saathi.graph import build_graph
from msme_saathi.memory.store import get_default_memory_store
from msme_saathi.state import EnterpriseProfile
from msme_saathi.tool_boundary import read_adapters, tool_scope
from msme_saathi.telemetry import observe, set_waiting_approvals


class RunError(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code


class ResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    interrupt_id: str = Field(min_length=1, max_length=128)
    decision: str | None = Field(default=None, max_length=20)
    fields: dict = Field(default_factory=dict, max_length=20)
    selected_policy_id: str | None = Field(default=None, max_length=64)
    uploaded_documents: list[dict[str, object]] | None = Field(default=None, max_length=15)


class DemoRunner:
    def __init__(self, db_path=None, graph_factory=build_graph, adapters=None):
        self.path = Path(db_path or os.getenv("SAATHI_DB", "data/demo.sqlite"))
        self.graph_factory = graph_factory
        self.adapters = read_adapters(adapters)
        self.lock = RLock()
        self._waiting_approval_runs: set[str] = set()

    def _sync_waiting_approvals(self, run_id: str, view_status: str | None) -> None:
        if view_status == "needs_approval":
            self._waiting_approval_runs.add(run_id)
        else:
            self._waiting_approval_runs.discard(run_id)
        set_waiting_approvals(len(self._waiting_approval_runs))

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
    def _serialize_plan(plan):
        if plan is None:
            return None
        return {
            "version": plan.version,
            "steps": [{"stage": s.stage, "description": s.description, "status": s.status} for s in plan.steps],
            "replans": len(plan.replans),
        }

    @staticmethod
    def _serialize_profile(profile):
        if profile is None:
            return {}
        data = profile.model_dump() if hasattr(profile, "model_dump") else dict(profile)
        return {
            k: v
            for k, v in data.items()
            if k not in {"enterprise_id", "uploaded_documents"} and v is not None
        }

    @staticmethod
    def _serialize_verdicts(values):
        candidates = values.get("candidate_policies") or []
        name_by_id = {
            str(c.get("policy_id")): str(c.get("scheme_name"))
            for c in candidates
            if isinstance(c, dict) and c.get("policy_id") and c.get("scheme_name")
        }
        return [
            {
                "policy_id": verdict["policy_id"],
                "scheme_name": verdict.get("scheme_name") or name_by_id.get(verdict["policy_id"], verdict["policy_id"]),
                "verdict": verdict["verdict"],
                "demo_clause": verdict["deciding_clause"],
                "reason": verdict.get("reason", ""),
                "estimated_subsidy_inr": verdict.get("estimated_subsidy_inr"),
                "missing_fields": verdict.get("missing_fields", []),
            }
            for verdict in values.get("verdicts", {}).values()
        ], name_by_id

    @staticmethod
    def _build_initial_profile(run_id, profile_context=None, uploaded_documents=None):
        base: dict[str, object] = {"enterprise_id": run_id}
        if isinstance(profile_context, dict):
            allowed = set(EnterpriseProfile.model_fields) - {"enterprise_id", "uploaded_documents"}
            clean = {k: v for k, v in profile_context.items() if k in allowed and v is not None}
            base.update(clean)
        if isinstance(uploaded_documents, list):
            clean_docs = [
                {
                    "document_id": str(d.get("document_id") or f"DOC-{idx + 1}"),
                    "document_type": str(d["document_type"]).strip().lower(),
                    "raw_text": str(d.get("raw_text", ""))[:4000],
                }
                for idx, d in enumerate(uploaded_documents)
                if isinstance(d, dict) and d.get("document_type")
            ]
            base["uploaded_documents"] = clean_docs
        try:
            return EnterpriseProfile.model_validate(base)
        except ValidationError:
            return EnterpriseProfile(enterprise_id=run_id)

    @staticmethod
    def _view(snapshot):
        values = snapshot.values or {}
        plan_view = DemoRunner._serialize_plan(values.get("plan"))
        profile_view = DemoRunner._serialize_profile(values.get("profile"))
        profile_updates = values.get("profile_updates") or {}
        verdicts_view, name_by_id = DemoRunner._serialize_verdicts(values)
        doc_report = values.get("document_report") or {}
        mismatches = doc_report.get("mismatches", [])
        referral = values.get("human_referral_reason")
        if snapshot.interrupts:
            pending = snapshot.interrupts[0]
            value = pending.value
            if value["type"] == "intake_question":
                return {
                    "status": "needs_input",
                    "interrupt_id": pending.id,
                    "question": value["question"],
                    "fields": value["fields"],
                    "profile": profile_view,
                    "profile_updates": profile_updates,
                    "verdicts": verdicts_view,
                    "plan": plan_view,
                }
            if value["type"] == "approval_gate":
                draft = value["draft"]
                draft_view = {key: draft[key] for key in ("draft_id", "policy_id", "revision", "payload")}
                draft_view["scheme_name"] = name_by_id.get(draft["policy_id"], draft["policy_id"])
                rep = value.get("document_report") or doc_report
                prof_obj = values.get("profile")
                uploaded_types = [
                    str(d.get("document_type"))
                    for d in (getattr(prof_obj, "uploaded_documents", None) or [])
                    if isinstance(d, dict) and d.get("document_type")
                ]
                return {
                    "status": "needs_approval",
                    "interrupt_id": pending.id,
                    "draft": draft_view,
                    "profile": profile_view,
                    "profile_updates": profile_updates,
                    "verdicts": verdicts_view,
                    "uploaded_document_types": uploaded_types,
                    "missing_documents": rep.get("missing_documents", []),
                    "mismatches": rep.get("mismatches", mismatches),
                    "document_injection_warnings": rep.get("document_injection_warnings", []),
                    "human_referral_reason": referral,
                    "plan": plan_view,
                }
            raise RunError(502, "unsupported_graph_interrupt")
        if snapshot.next:
            return {"status": "interrupted", "profile": profile_view, "profile_updates": profile_updates, "plan": plan_view}
        return {
            "status": "completed",
            "profile": profile_view,
            "profile_updates": profile_updates,
            "verdicts": verdicts_view,
            "mock_tracking_id": (values.get("submission_result") or {}).get("tracking_id"),
            "selected_policy_id": values.get("selected_policy_id"),
            "mismatches": mismatches,
            "human_referral_reason": referral,
            "guardrail_blocked": bool(values.get("guardrail_blocked", False)),
            "guardrail_reason": values.get("guardrail_reason"),
            "final_response": values.get("final_response", ""),
            "plan": plan_view,
        }

    def start(self, message, locale, profile_context=None, selected_policy_id=None, uploaded_documents=None):
        run_id, token = uuid4().hex, secrets.token_urlsafe(32)
        with self.lock, sqlite_checkpointer(self.path) as saver:
            self._owners(saver.conn)
            config = self._config(run_id)
            saver.conn.execute("INSERT INTO demo_owners VALUES (?, ?)",
                               (run_id, sha256(token.encode()).hexdigest()))
            saver.conn.commit()
            graph = self.graph_factory(checkpointer=saver)
            try:
                initial = {
                    "user_query": message,
                    "language": locale,
                    "profile": self._build_initial_profile(run_id, profile_context, uploaded_documents),
                }
                if selected_policy_id:
                    initial["selected_policy_id"] = selected_policy_id
                with observe("graph", "start"), tool_scope(self.path, run_id, self.adapters):
                    graph.invoke(initial, config=config)
                view = self._view(graph.get_state(config))
                self._sync_waiting_approvals(run_id, view.get("status"))
            except Exception:
                self._delete(saver, run_id)
                self._sync_waiting_approvals(run_id, None)
                raise
        return {"run_id": run_id, "token": token, **view}

    def stream_start(self, message, locale, profile_context=None, selected_policy_id=None, uploaded_documents=None):
        """Yield live `(event_name, payload)` tuples directly from `graph.stream(..., stream_mode='updates')`."""
        events: Queue[tuple[str, object] | Exception | None] = Queue()

        def _worker() -> None:
            run_id, token = uuid4().hex, secrets.token_urlsafe(32)
            try:
                with self.lock, sqlite_checkpointer(self.path) as saver:
                    self._owners(saver.conn)
                    config = self._config(run_id)
                    saver.conn.execute(
                        "INSERT INTO demo_owners VALUES (?, ?)",
                        (run_id, sha256(token.encode()).hexdigest()),
                    )
                    saver.conn.commit()
                    graph = self.graph_factory(checkpointer=saver)
                    try:
                        with observe("graph", "stream_start"), tool_scope(self.path, run_id, self.adapters):
                            initial = {
                                "user_query": message,
                                "language": locale,
                                "profile": self._build_initial_profile(run_id, profile_context, uploaded_documents),
                            }
                            if selected_policy_id:
                                initial["selected_policy_id"] = selected_policy_id
                            for update in graph.stream(initial, config=config, stream_mode="updates"):
                                for node_name, node_data in update.items():
                                    if isinstance(node_data, dict) and node_data.get("plan") is not None:
                                        events.put(("plan", self._serialize_plan(node_data["plan"])))
                                    events.put(("node", {"node": node_name, "run_id": run_id}))
                        view = self._view(graph.get_state(config))
                        self._sync_waiting_approvals(run_id, view.get("status"))
                        events.put(("result", {"run_id": run_id, "token": token, **view}))
                    except Exception:
                        self._delete(saver, run_id)
                        self._sync_waiting_approvals(run_id, None)
                        raise
            except Exception as exc:
                events.put(exc)
            finally:
                events.put(None)

        worker = Thread(target=_worker, daemon=True)
        worker.start()
        try:
            while True:
                item = events.get()
                if item is None:
                    break
                if isinstance(item, Exception):
                    raise item
                yield item
        finally:
            worker.join(timeout=5.0)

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
            self._sync_waiting_approvals(run_id, None)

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
            elif value["type"] == "approval_gate" and request.decision in {"approve", "edit", "reject", "select_scheme", "upload_docs"}:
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
                if request.decision == "select_scheme":
                    chosen = request.selected_policy_id
                    verdicts = snapshot.values.get("verdicts") or {}
                    if not chosen or (verdicts.get(chosen) or {}).get("verdict") != "eligible":
                        raise RunError(422, "invalid_scheme_selection")
                    reply["selected_policy_id"] = chosen
                elif request.decision == "upload_docs":
                    if not request.uploaded_documents:
                        raise RunError(422, "invalid_documents")
                    reply["uploaded_documents"] = request.uploaded_documents
                elif request.decision == "edit":
                    editable = set(EnterpriseProfile.model_fields) - {"enterprise_id", "uploaded_documents"}
                    reply["edits"] = self._profile_changes(snapshot.values["profile"], request.fields, editable)
                elif request.fields:
                    raise RunError(422, "unexpected_fields")
            else:
                raise RunError(422, "invalid_decision")
            with observe("graph", value["type"]), tool_scope(self.path, run_id, self.adapters):
                graph.invoke(Command(resume={pending.id: reply}), config=config)
            view = self._view(graph.get_state(config))
            self._sync_waiting_approvals(run_id, view.get("status"))
            return view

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
