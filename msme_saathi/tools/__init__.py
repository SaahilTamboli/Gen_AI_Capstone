"""MCP tool stubs (to be replaced by Team Member 2's FastMCP servers via langchain-mcp-adapters)."""

from msme_saathi.tool_boundary import protect
from msme_saathi.tools.mcp_stubs import (
    compare_document_fields,
    create_application_draft,
    evaluate_eligibility,
    extract_document_fields,
    get_application_status,
    get_document_checklist,
    get_policy_clause,
    reset_portal_state,
    search_policies,
    submit_application,
)

__all__ = [
    "compare_document_fields",
    "create_application_draft",
    "evaluate_eligibility",
    "extract_document_fields",
    "get_application_status",
    "get_document_checklist",
    "get_policy_clause",
    "reset_portal_state",
    "search_policies",
    "submit_application",
]

for _name in __all__:
    if _name != "reset_portal_state":
        globals()[_name] = protect(globals()[_name])
