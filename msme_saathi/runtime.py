"""Authenticated local demo runner. The browser capability owns one checkpoint thread."""
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
import os
import secrets
from threading import RLock
from typing import Literal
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
from msme_saathi.tools import get_application_status


DocType = Literal[
    "udyam_certificate",
    "gstin_certificate",
    "ca_investment_cert",
    "machinery_invoices",
    "electricity_sanction_letter",
    "solar_quotation",
    "other",
]


class RunError(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code


class UploadedDocInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    document_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    document_type: DocType
    filename: str | None = Field(default=None, max_length=120)
    raw_text: str = Field(min_length=1, max_length=4000)


class ResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    interrupt_id: str = Field(min_length=1, max_length=128)
    decision: str | None = Field(default=None, max_length=10)
    fields: dict = Field(default_factory=dict, max_length=20)
    message: str | None = Field(default=None, max_length=2000)
    documents: list[UploadedDocInput] = Field(default_factory=list, max_length=6)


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
    def _ui_meta(values: dict) -> dict:
        plan_obj = values.get("plan")
        plan_view = None
        if plan_obj is not None:
            plan_view = {
                "version": getattr(plan_obj, "version", 1),
                "replans": len(getattr(plan_obj, "replans", []) or []),
                "steps": [
                    {"stage": s.stage, "status": s.status}
                    for s in (getattr(plan_obj, "steps", []) or [])
                ],
            }
        prof = values.get("profile")
        profile_view = None
        if prof is not None:
            raw = prof.model_dump() if hasattr(prof, "model_dump") else dict(prof)
            profile_view = {
                k: raw.get(k)
                for k in (
                    "state",
                    "district",
                    "taluka_zone",
                    "sector",
                    "enterprise_scale",
                    "plant_machinery_investment_lakhs",
                    "udyam_registered",
                    "commercial_production_date",
                    "project_type",
                    "solar_upgrade_requested",
                )
                if raw.get(k) is not None
            }
            if raw.get("uploaded_documents"):
                profile_view["uploaded_documents"] = [
                    str(d.get("document_type", "other")) for d in raw["uploaded_documents"]
                ]
        handoffs_raw = values.get("handoffs") or []
        handoffs = [
            {
                "from": getattr(h, "from_agent", ""),
                "to": getattr(h, "to_agent", ""),
                "stage": getattr(h, "stage", ""),
                "summary": getattr(h, "summary", ""),
                "tools": list(getattr(h, "tools_used", []) or []),
            }
            for h in handoffs_raw[-12:]
        ]
        scam_ids = [
            w.get("policy_id")
            for w in (values.get("scam_warnings") or [])
            if isinstance(w, dict) and w.get("policy_id")
        ]
        return {
            "language": values.get("language", "en"),
            "memory_consent": bool(values.get("memory_consent", False)),
            "plan": plan_view,
            "profile": profile_view,
            "handoffs": handoffs,
            "scam_warnings": scam_ids,
            "guardrail_blocked": bool(values.get("guardrail_blocked", False)),
        }

    @staticmethod
    def _serialize_docs(docs: list[UploadedDocInput] | None, offset: int = 0) -> list[dict]:
        serialized: list[dict] = []
        for idx, doc in enumerate(docs or ()):
            item = {
                "document_id": doc.document_id or f"DOC-{offset + idx + 1}",
                "document_type": doc.document_type,
                "raw_text": doc.raw_text,
            }
            if doc.filename:
                item["filename"] = doc.filename
            serialized.append(item)
        return serialized

    @staticmethod
    def _doc_report_view(doc_report: dict | None) -> dict:
        report = doc_report or {}
        return {
            "present_documents": list(report.get("present_documents", [])),
            "missing_documents": list(report.get("missing_documents", [])),
            "document_mismatches": list(report.get("mismatches", [])),
            "extracted_documents": list(report.get("extracted_documents", [])),
            "document_injection_warnings": list(report.get("document_injection_warnings", [])),
        }

    @classmethod
    def _view(cls, snapshot):
        values = snapshot.values or {}
        meta = cls._ui_meta(values)
        if snapshot.interrupts:
            pending = snapshot.interrupts[0]
            value = pending.value
            if value["type"] == "intake_question":
                return {
                    "status": "needs_input",
                    "interrupt_id": pending.id,
                    "question": value["question"],
                    "fields": value["fields"],
                    **meta,
                }
            if value["type"] == "approval_gate":
                draft = value["draft"]
                return {
                    "status": "needs_approval",
                    "interrupt_id": pending.id,
                    "draft": {key: draft[key] for key in ("draft_id", "policy_id", "revision", "payload")},
                    **cls._doc_report_view(value.get("document_report")),
                    "verdicts": [
                        {
                            "policy_id": verdict["policy_id"],
                            "verdict": verdict["verdict"],
                            "demo_clause": verdict["deciding_clause"],
                            "estimated_subsidy_inr": verdict.get("estimated_subsidy_inr"),
                        }
                        for verdict in values.get("verdicts", {}).values()
                    ],
                    **meta,
                }
            raise RunError(502, "unsupported_graph_interrupt")
        if snapshot.next:
            return {"status": "interrupted", **meta}
        prof = values.get("profile")
        ent_id = getattr(prof, "enterprise_id", None) if prof is not None else None
        memory_record = None
        if values.get("memory_consent") and ent_id:
            mem = get_default_memory_store().load_memory(ent_id)
            if mem.get("found"):
                memory_record = {
                    "saved": True,
                    "pseudonymous_id": mem["pseudonymous_id"],
                    "expires_at": mem["expires_at"],
                    "applications_count": len(mem.get("past_applications", [])),
                }
        return {
            "status": "completed",
            "answer": values.get("final_response") or "",
            **cls._doc_report_view(values.get("document_report")),
            "verdicts": [
                {
                    "policy_id": verdict["policy_id"],
                    "verdict": verdict["verdict"],
                    "demo_clause": verdict["deciding_clause"],
                    "estimated_subsidy_inr": verdict.get("estimated_subsidy_inr"),
                }
                for verdict in values.get("verdicts", {}).values()
            ],
            "mock_tracking_id": (values.get("submission_result") or {}).get("tracking_id"),
            "memory_record": memory_record,
            **meta,
        }

    def start(self, message, locale, documents=None, memory_consent=False):
        run_id, token = uuid4().hex, secrets.token_urlsafe(32)
        uploaded = self._serialize_docs(documents)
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
                        "memory_consent": bool(memory_consent),
                        "profile": EnterpriseProfile(enterprise_id=run_id, uploaded_documents=uploaded),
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

    def status(self, run_id, authorization):
        with self.lock, sqlite_checkpointer(self.path) as saver:
            self._owners(saver.conn)
            self._auth(saver.conn, run_id, authorization)
            graph = self.graph_factory(checkpointer=saver)
            snapshot = graph.get_state(self._config(run_id))
            values = snapshot.values or {}
            mem = get_default_memory_store().load_memory(run_id)
            apps = []
            with observe("graph", "status"), tool_scope(self.path, run_id, self.adapters):
                for app in mem.get("past_applications", []):
                    live = get_application_status(app["tracking_id"])
                    apps.append({**app, "portal_status": live.get("status", app.get("status"))})
            return {
                "ok": True,
                "found": bool(mem.get("found")),
                "expired": bool(mem.get("expired", False)),
                "memory_consent": bool(values.get("memory_consent", False)),
                "pseudonymous_id": mem.get("pseudonymous_id"),
                "expires_at": mem.get("expires_at"),
                "profile": dict(mem.get("profile", {})),
                "applications": apps,
            }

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
                if request.documents:
                    existing_docs = list(snapshot.values["profile"].uploaded_documents or [])
                    new_docs = self._serialize_docs(request.documents, offset=len(existing_docs))
                    merged_docs = existing_docs + new_docs
                    if len(merged_docs) > 12:
                        raise RunError(422, "too_many_documents")
                    if request.message is not None and request.message.strip():
                        reply = {"_message": request.message.strip(), "uploaded_documents": merged_docs}
                    elif request.fields:
                        changes = self._profile_changes(
                            snapshot.values["profile"], request.fields, set(value["fields"])
                        )
                        reply = {**changes, "uploaded_documents": merged_docs}
                    else:
                        reply = {"uploaded_documents": merged_docs}
                elif request.message is not None and request.message.strip():
                    reply = request.message.strip()
                else:
                    changes = self._profile_changes(snapshot.values["profile"], request.fields, set(value["fields"]))
                    reply = changes
            elif value["type"] == "approval_gate" and request.decision in {"approve", "edit", "reject"}:
                if request.documents:
                    raise RunError(422, "unexpected_fields")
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
