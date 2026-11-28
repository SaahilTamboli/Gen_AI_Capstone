"""Local approval and audit primitives for the mock portal."""
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from uuid import uuid4

ACTION = "mock-portal.submit_application"
logger = logging.getLogger(__name__)
_configured_key = os.environ.get("SAATHI_APPROVAL_KEY")
_KEY = _configured_key.encode() if _configured_key else secrets.token_bytes(32)
if len(_KEY) < 32:
    raise ValueError("SAATHI_APPROVAL_KEY must be at least 32 bytes")


def new_review() -> str:
    return f"{int(time.time()) + 900}.{uuid4().hex}"


def signature(purpose: str, review: str, thread_id: str, draft_id: str, payload: dict) -> str:
    data = json.dumps(
        [purpose, ACTION, review, thread_id, draft_id, payload],
        sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
    ).encode()
    return hmac.new(_KEY, data, hashlib.sha256).hexdigest()


def matches(proof: object, expected: str) -> bool:
    return isinstance(proof, str) and proof.isascii() and hmac.compare_digest(proof, expected)


def current(review: object) -> bool:
    if not isinstance(review, str):
        return False
    expiry, _, nonce = review.partition(".")
    return len(expiry) <= 12 and expiry.isascii() and expiry.isdecimal() and bool(nonce) and int(expiry) > time.time()


def audit(outcome: str) -> None:
    logger.info(json.dumps({"event": "tool_execution", "tool": ACTION, "outcome": outcome}))
