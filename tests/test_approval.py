import json
import logging

from msme_saathi.approval import new_review, signature
from msme_saathi.tools import get_application_status, reset_portal_state, submit_application


def test_forged_tampered_cross_thread_and_expired_approvals_cannot_write():
    reset_portal_state()
    draft_id = "protected-draft"
    payload = {"policy_id": "demo", "enterprise_name": "Synthetic MSME"}
    review = new_review()
    grant = signature("grant", review, "thread-1", draft_id, payload)
    expired = "1.old"
    expired_grant = signature("grant", expired, "thread-1", draft_id, payload)
    attempts = [
        (payload, "forged", review, "thread-1"),
        (payload | {"enterprise_name": "Changed"}, grant, review, "thread-1"),
        (payload, grant, review, "thread-2"),
        (payload, expired_grant, expired, "thread-1"),
        (payload, signature("review", review, "thread-1", draft_id, payload), review, "thread-1"),
    ]
    for arguments, token, review_id, thread in attempts:
        assert not submit_application(draft_id, arguments, token, review=review_id, thread_id=thread)["ok"]
    assert get_application_status(f"TRK-{draft_id}")["status"] == "not_found"


def test_exact_approved_mock_write_is_idempotent(caplog):
    caplog.set_level(logging.INFO, logger="msme_saathi.approval")
    reset_portal_state()
    draft_id = "idempotent-draft"
    payload = {"policy_id": "demo"}
    review = new_review()
    grant = signature("grant", review, "thread-1", draft_id, payload)

    def submit():
        return submit_application(draft_id, payload, grant, review=review, thread_id="thread-1")

    original = submit()
    assert original["ok"]
    assert submit() == original
    assert get_application_status(original["tracking_id"]) == original
    assert [json.loads(record.message)["outcome"] for record in caplog.records] == [
        "submitted",
        "duplicate",
    ]
    assert grant not in caplog.text
    assert draft_id not in caplog.text
