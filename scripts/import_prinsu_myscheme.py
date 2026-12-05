"""Convert the 147 official myScheme Central schemes from `feature-role-1-prinsu` into `data/schemes/myscheme_central_corpus.json`.

Reads JSON records directly from git (`FETCH_HEAD` / `origin/feature-role-1-prinsu`) or a local directory
via `--source-dir`, omitting binary archives/PDFs so the normalized corpus stays lightweight and audit-clean.
"""

from __future__ import annotations

import argparse
from html import unescape
import json
from pathlib import Path
import re
import subprocess
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BRANCH_DIR = "sathi/data/myscheme-central-business-entrepreneurship"
DEFAULT_OUTPUT_PATH = ROOT / "data" / "schemes" / "myscheme_central_corpus.json"
COLLECTION_DATE = "2026-11-14"
VALIDITY_DATE = "2027-12-31"
_SKIP_FILES = {"pdf-manifest.json", "schemes.json"}


def _clean_text(raw: Any, max_len: int = 1500) -> str:
    if raw is None:
        return ""
    text = unescape(str(raw))
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()
    if len(text) > max_len:
        text = text[: max_len - 3].rstrip() + "..."
    return text


def _extract_slate_items(node: Any) -> list[str]:
    """Flatten myScheme Slate rich-text structures into readable strings or list items."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        items: list[str] = []
        for elem in node:
            items.extend(_extract_slate_items(elem))
        return items
    if isinstance(node, dict):
        node_type = str(node.get("type") or "")
        if "text" in node and not node.get("children"):
            return [str(node["text"])]
        child_parts = _extract_slate_items(node.get("children") or [])
        joined = "".join(child_parts).strip()
        if node_type in {"list_item", "paragraph"} and joined:
            return [joined]
        return child_parts
    return []


def _extract_required_docs(raw_scheme: dict[str, Any]) -> list[str]:
    req_root = raw_scheme.get("required_documents")
    if not isinstance(req_root, dict):
        return []
    docs_raw = (((req_root.get("data") or {}).get("en") or {}).get("documents_required") or [])
    docs: list[str] = []
    for block in docs_raw:
        if isinstance(block, dict) and block.get("type") in {"ul_list", "ol_list"}:
            for child in block.get("children") or []:
                line = _clean_text("".join(_extract_slate_items(child)), max_len=240)
                if line and line not in docs:
                    docs.append(line)
        else:
            for item in _extract_slate_items(block):
                line = _clean_text(item, max_len=240)
                if line and line not in docs:
                    docs.append(line)
    return docs[:20]


def _extract_application_text(en_detail: dict[str, Any], required_docs: list[str]) -> str:
    parts: list[str] = []
    app_proc = en_detail.get("applicationProcess")
    if isinstance(app_proc, list):
        for entry in app_proc:
            if not isinstance(entry, dict):
                continue
            mode = str(entry.get("mode") or "Application").strip()
            steps = _extract_slate_items(entry.get("process") or [])
            clean_steps = [_clean_text(s, max_len=300) for s in steps if s and s.strip()]
            if clean_steps:
                parts.append(f"{mode}: " + " ".join(clean_steps))
    elif isinstance(app_proc, str) and app_proc.strip():
        parts.append(_clean_text(app_proc, max_len=1000))

    if required_docs:
        parts.append("Required documents: " + "; ".join(required_docs[:10]))
    return _clean_text("\n".join(parts), max_len=1500)


def _extract_authority(basic: dict[str, Any], listing_lines: list[str]) -> str:
    ministry = basic.get("nodalMinistryName")
    dept = basic.get("nodalDepartmentName")
    labels: list[str] = []
    for item in (ministry, dept):
        if isinstance(item, dict) and item.get("label"):
            labels.append(str(item["label"]).strip())
        elif isinstance(item, str) and item.strip():
            labels.append(item.strip())
    if labels:
        return ", ".join(dict.fromkeys(labels))
    if len(listing_lines) >= 2 and listing_lines[1]:
        return listing_lines[1]
    return "Government of India"


def _normalize_scheme(raw_scheme: dict[str, Any]) -> dict[str, Any]:
    slug = str(raw_scheme.get("slug") or "").strip()
    policy_id = f"MYSCHEME-{slug.upper()}"

    listing_card = raw_scheme.get("listing_card")
    listing_lines = [line.strip() for line in listing_card.splitlines() if line.strip()] if isinstance(listing_card, str) else []

    en = (((raw_scheme.get("detail") or {}).get("data") or {}).get("en") or {})
    basic = en.get("basicDetails") or {}
    content = en.get("schemeContent") or {}
    eligibility = en.get("eligibilityCriteria") or {}

    scheme_name = _clean_text(
        basic.get("schemeName") or (listing_lines[0] if listing_lines else slug),
        max_len=300,
    )
    authority = _extract_authority(basic, listing_lines)
    source_url = str(raw_scheme.get("source_url") or f"https://www.myscheme.gov.in/schemes/{slug}").strip()
    required_docs = _extract_required_docs(raw_scheme)

    brief = _clean_text(content.get("briefDescription"), max_len=1200)
    detailed = _clean_text(content.get("detailedDescription_md") or content.get("detailedDescription"), max_len=1200)
    overview_text = _clean_text("\n\n".join(p for p in (brief, detailed) if p), max_len=1500)
    if not overview_text and len(listing_lines) >= 3:
        overview_text = _clean_text(" ".join(listing_lines[2:]), max_len=1500)
    if not overview_text:
        overview_text = f"{scheme_name} ({authority})."

    benefits_text = _clean_text(content.get("benefits_md") or content.get("benefits"), max_len=1500)
    eligibility_text = _clean_text(
        eligibility.get("eligibilityDescription_md") or eligibility.get("eligibilityDescription"),
        max_len=1500,
    )
    exclusions_text = _clean_text(content.get("exclusions_md") or content.get("exclusions"), max_len=1200)
    application_text = _extract_application_text(en, required_docs)

    clauses: list[dict[str, str]] = [
        {
            "clause_id": f"{policy_id}/Sec.1/Overview",
            "section": "1. Overview",
            "title": f"{scheme_name} — Purpose & Scope",
            "text": overview_text,
        }
    ]
    if benefits_text:
        clauses.append(
            {
                "clause_id": f"{policy_id}/Sec.2/Benefits",
                "section": "2. Benefits & Assistance",
                "title": f"{scheme_name} — Benefits",
                "text": benefits_text,
            }
        )
    if eligibility_text:
        clauses.append(
            {
                "clause_id": f"{policy_id}/Sec.3/Eligibility",
                "section": "3. Eligibility Criteria",
                "title": f"{scheme_name} — Eligibility",
                "text": eligibility_text,
            }
        )
    if exclusions_text:
        clauses.append(
            {
                "clause_id": f"{policy_id}/Sec.4/Exclusions",
                "section": "4. Exclusions",
                "title": f"{scheme_name} — Exclusions",
                "text": exclusions_text,
            }
        )
    if application_text:
        clauses.append(
            {
                "clause_id": f"{policy_id}/Sec.5/Application",
                "section": "5. Application & Documents",
                "title": f"{scheme_name} — How to Apply",
                "text": application_text,
            }
        )

    short_title = str(basic.get("schemeShortTitle") or "").strip()
    tags = [str(t).strip() for t in (basic.get("tags") or []) if str(t).strip()]
    if not tags and len(listing_lines) > 3:
        tags = listing_lines[3:]
    kw_en = list(dict.fromkeys(k for k in [slug, short_title, *tags[:10]] if k))

    snippet_source = brief or (listing_lines[2] if len(listing_lines) >= 3 else overview_text)
    snippet = _clean_text(snippet_source, max_len=240)

    return {
        "policy_id": policy_id,
        "scheme_name": scheme_name,
        "authority": authority,
        "state": "ALL",
        "source_url": source_url,
        "is_official_source": True,
        "collection_date": COLLECTION_DATE,
        "validity_date": VALIDITY_DATE,
        "primary_clause_id": clauses[0]["clause_id"],
        "eligible_scales": ["micro", "small", "medium"],
        "taluka_zones": ["A", "B", "C", "D", "D+"],
        "target_sectors": ["all_manufacturing"],
        "requires_solar": False,
        "required_documents": required_docs,
        "snippet": snippet,
        "keywords": {"en": kw_en, "hi": [], "mr": []},
        "clauses": clauses,
    }


def _resolve_git_ref(preferred: str | None = None) -> str:
    candidates = [preferred] if preferred else ["origin/feature-role-1-prinsu", "FETCH_HEAD"]
    for ref in candidates:
        check = subprocess.run(["git", "rev-parse", "--verify", ref], capture_output=True, text=True)
        if check.returncode == 0:
            return ref
    raise RuntimeError(f"Could not find git ref in {candidates}; run `git fetch origin feature-role-1-prinsu` first.")


def _load_raw_records(git_ref: str | None, source_dir: Path | None) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if source_dir is not None:
        for path in sorted(source_dir.glob("*.json")):
            if path.name in _SKIP_FILES:
                continue
            payload = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and payload.get("slug"):
                records.append(payload)
        return records

    ref = _resolve_git_ref(git_ref)
    tree = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", ref, DEFAULT_BRANCH_DIR], text=True)
    for rel_path in sorted(tree.splitlines()):
        rel_path = rel_path.strip()
        if not rel_path.endswith(".json") or rel_path.count("/") != 3:
            continue
        if rel_path.rsplit("/", 1)[-1] in _SKIP_FILES:
            continue
        raw = subprocess.check_output(["git", "show", f"{ref}:{rel_path}"])
        payload = json.loads(raw.decode("utf-8"))
        if isinstance(payload, dict) and payload.get("slug"):
            records.append(payload)
    return records


def import_myscheme_corpus(
    *,
    output_path: Path = DEFAULT_OUTPUT_PATH,
    git_ref: str | None = None,
    source_dir: Path | None = None,
) -> dict[str, Any]:
    """Import and normalize all myScheme Central scheme JSONs into `output_path`."""
    raw_records = _load_raw_records(git_ref=git_ref, source_dir=source_dir)
    schemes = [_normalize_scheme(rec) for rec in raw_records]
    schemes.sort(key=lambda s: s["policy_id"])

    bundle = {
        "collection_date": COLLECTION_DATE,
        "source_branch": "feature-role-1-prinsu",
        "total_schemes": len(schemes),
        "schemes": schemes,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "output_path": str(output_path),
        "total_schemes": len(schemes),
        "total_clauses": sum(len(s["clauses"]) for s in schemes),
        "size_kb": round(output_path.stat().st_size / 1024, 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Import myScheme JSON records from feature-role-1-prinsu.")
    parser.add_argument("--git-ref", default=None, help="Git ref containing Prinsu's `sathi/` corpus.")
    parser.add_argument("--source-dir", type=Path, default=None, help="Optional local folder override.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    args = parser.parse_args()
    summary = import_myscheme_corpus(output_path=args.output, git_ref=args.git_ref, source_dir=args.source_dir)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
