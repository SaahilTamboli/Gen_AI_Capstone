#!/usr/bin/env python3
"""Build the 60-case Role 1 factual benchmark from saved myScheme JSON records."""

from __future__ import annotations

import csv
import html
import json
import re
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data" / "myscheme-central-business-entrepreneurship"
OUTPUT_DIR = Path(__file__).resolve().parent

SCHEME_SLUGS = (
    "pmegp",
    "mszcs",
    "esdp",
    "ipr",
    "ds",
    "sfurti",
    "prism-c1-pcpm",
    "prism-c2-fwmpkhttptt",
    "ctms",
    "sclcss",
    "cuy",
    "bnpfrs",
    "tfrs",
    "bgcrs",
    "ics-mda",
)

PROMPTS = {
    "scheme_purpose": "What is {scheme} intended to do?",
    "benefits": "What benefits, assistance amounts, or limits does {scheme} describe?",
    "eligibility": "Who may apply for {scheme}, and what eligibility conditions are listed?",
    "application": (
        "What application steps and supporting documents does the saved record list "
        "for {scheme}?"
    ),
}

RUBRIC_LABELS = (
    "correct_supported",
    "partially_correct",
    "incorrect",
    "unsupported_or_conflicting",
)


def clean_text(value: str) -> str:
    value = html.unescape(value)
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.IGNORECASE)
    value = re.sub(r"</p\s*>", "\n\n", value, flags=re.IGNORECASE)
    value = re.sub(r"<[^>]+>", "", value)
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def inline_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "".join(inline_text(item) for item in value)
    if not isinstance(value, dict):
        return ""
    if "text" in value:
        text = str(value.get("text") or "")
    else:
        text = inline_text(value.get("children", []))
    link = value.get("link") or value.get("url")
    if link:
        text = f"{text} ({link})" if text else str(link)
    return text


def render_process_block(block: Any) -> str:
    if not isinstance(block, dict):
        return clean_text(inline_text(block))
    kind = block.get("type", "")
    content = inline_text(block.get("children", []))
    content = clean_text(content)
    if not content:
        return ""
    if kind.startswith("heading_"):
        return f"### {content}"
    if kind == "ul_list":
        bullets = []
        for item in block.get("children", []):
            item_text = clean_text(inline_text(item))
            if item_text:
                bullets.append(f"- {item_text}")
        return "\n".join(bullets)
    if kind == "ol_list":
        entries = []
        for index, item in enumerate(block.get("children", []), start=1):
            item_text = clean_text(inline_text(item))
            if item_text:
                entries.append(f"{index}. {item_text}")
        return "\n".join(entries)
    return content


def application_process_text(en_record: dict[str, Any]) -> str:
    sections: list[str] = []
    for application in en_record.get("applicationProcess", []) or []:
        if not isinstance(application, dict):
            continue
        mode = clean_text(inline_text(application.get("mode")))
        if mode:
            sections.append(f"Application mode: {mode}")
        for block in application.get("process", []) or []:
            text = render_process_block(block)
            if text:
                sections.append(text)
    return clean_text("\n\n".join(sections))


def references_for(content: dict[str, Any]) -> list[dict[str, str]]:
    references = []
    for item in content.get("references", []) or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or item.get("link") or "").strip()
        if not url:
            continue
        references.append(
            {
                "title": clean_text(
                    str(item.get("title") or item.get("name") or "Official reference")
                ),
                "url": url,
            }
        )
    return references


def require_text(record: dict[str, Any], path: str, value: Any) -> str:
    text = clean_text(value) if isinstance(value, str) else ""
    if not text:
        raise ValueError(f"{record.get('slug')}: required source field is empty: {path}")
    return text


def case_record(
    index: int,
    scheme: dict[str, Any],
    task_type: str,
    prompt: str,
    answer: str,
    evidence: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "case_id": f"GS-{index:03d}",
        "dataset_id": "msme-incentive-saathi-role1-golden",
        "dataset_version": "0.1.0",
        "review_status": "draft_unreviewed",
        "split": "golden_set",
        "task_type": task_type,
        "language": "en",
        "scenario": {
            "user_query": prompt.format(scheme=scheme["name"]),
            "applicant_profile": None,
            "expected_eligibility_decision": None,
        },
        "gold_answer": answer,
        "evaluation": {
            "response_labels": list(RUBRIC_LABELS),
            "criteria": [
                "Factual claims agree with the cited scheme record.",
                "All material facts in the reference answer are covered.",
                "No eligibility decision is inferred without applicant facts.",
                "Unknown or unrecorded details are stated as unknown.",
            ],
            "exact_string_match": False,
        },
        "source": {
            "scheme_slug": scheme["slug"],
            "scheme_name": scheme["name"],
            "myscheme_url": scheme["myscheme_url"],
            "source_json_path": scheme["source_json_path"],
            "source_references": scheme["references"],
            "evidence": evidence,
        },
    }


def load_scheme(slug: str) -> dict[str, Any]:
    path = DATA_DIR / f"{slug}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Missing scheme JSON: {path}")
    record = json.loads(path.read_text(encoding="utf-8"))
    detail = (record.get("detail") or {}).get("data") or {}
    english = detail.get("en") or {}
    basic = english.get("basicDetails") or {}
    content = english.get("schemeContent") or {}
    eligibility = english.get("eligibilityCriteria") or {}
    documents_response = (record.get("required_documents") or {}).get("data") or {}
    documents_english = documents_response.get("en") or {}

    scheme_name = clean_text(str(basic.get("schemeName") or ""))
    source_url = str(record.get("source_url") or "").strip()
    if not scheme_name or not source_url:
        raise ValueError(f"{slug}: scheme name or source URL is missing.")

    purpose = require_text(
        record,
        "detail.data.en.schemeContent.briefDescription",
        content.get("briefDescription"),
    )
    benefits = require_text(
        record,
        "detail.data.en.schemeContent.benefits_md",
        content.get("benefits_md"),
    )
    eligibility_text = require_text(
        record,
        "detail.data.en.eligibilityCriteria.eligibilityDescription_md",
        eligibility.get("eligibilityDescription_md"),
    )
    process_text = application_process_text(english)
    if not process_text:
        raise ValueError(f"{slug}: no application process text was found.")

    documents_text = clean_text(
        str(documents_english.get("documentsRequired_md") or "")
    )
    application_answer = f"Application steps:\n{process_text}"
    evidence = [
        {
            "source_json_path": "detail.data.en.applicationProcess",
            "quote": process_text,
        }
    ]
    if documents_text:
        application_answer += f"\n\nDocuments listed:\n{documents_text}"
        evidence.append(
            {
                "source_json_path": "required_documents.data.en.documentsRequired_md",
                "quote": documents_text,
            }
        )
    else:
        application_answer += (
            "\n\nThe captured myScheme record does not contain a separate "
            "required-documents list. This does not establish that no documents "
            "are required; consult the official scheme instructions."
        )
        evidence.append(
            {
                "source_json_path": "required_documents.data.en.documentsRequired_md",
                "quote": None,
                "presence": "not_available_in_captured_record",
            }
        )

    return {
        "slug": slug,
        "name": scheme_name,
        "myscheme_url": source_url,
        "source_json_path": f"data/myscheme-central-business-entrepreneurship/{slug}.json",
        "references": references_for(content),
        "answers": {
            "scheme_purpose": (
                purpose,
                [
                    {
                        "source_json_path": (
                            "detail.data.en.schemeContent.briefDescription"
                        ),
                        "quote": purpose,
                    }
                ],
            ),
            "benefits": (
                benefits,
                [
                    {
                        "source_json_path": "detail.data.en.schemeContent.benefits_md",
                        "quote": benefits,
                    }
                ],
            ),
            "eligibility": (
                eligibility_text,
                [
                    {
                        "source_json_path": (
                            "detail.data.en.eligibilityCriteria."
                            "eligibilityDescription_md"
                        ),
                        "quote": eligibility_text,
                    }
                ],
            ),
            "application": (application_answer, evidence),
        },
    }


def write_outputs() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    schemes = [load_scheme(slug) for slug in SCHEME_SLUGS]
    cases = []
    case_index = 1
    for scheme in schemes:
        for task_type, prompt in PROMPTS.items():
            answer, evidence = scheme["answers"][task_type]
            cases.append(
                case_record(
                    case_index,
                    scheme,
                    task_type,
                    prompt,
                    answer,
                    evidence,
                )
            )
            case_index += 1

    if len(cases) != 60:
        raise AssertionError(f"Expected 60 cases; generated {len(cases)}.")
    case_ids = [case["case_id"] for case in cases]
    if len(case_ids) != len(set(case_ids)):
        raise AssertionError("Generated duplicate case IDs.")

    cases_path = OUTPUT_DIR / "golden_set.jsonl"
    with cases_path.open("w", encoding="utf-8", newline="\n") as output:
        for case in cases:
            output.write(json.dumps(case, ensure_ascii=False) + "\n")

    with (OUTPUT_DIR / "source_manifest.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as output:
        writer = csv.DictWriter(
            output,
            fieldnames=(
                "scheme_slug",
                "scheme_name",
                "myScheme_url",
                "source_json_path",
                "official_reference_count",
            ),
        )
        writer.writeheader()
        for scheme in schemes:
            writer.writerow(
                {
                    "scheme_slug": scheme["slug"],
                    "scheme_name": scheme["name"],
                    "myScheme_url": scheme["myscheme_url"],
                    "source_json_path": scheme["source_json_path"],
                    "official_reference_count": len(scheme["references"]),
                }
            )

    with (OUTPUT_DIR / "annotation_template.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as output:
        writer = csv.DictWriter(
            output,
            fieldnames=(
                "case_id",
                "response_id",
                "system_variant",
                "model_response_ref",
                "judge_a_label",
                "judge_a_notes",
                "judge_b_label",
                "judge_b_notes",
                "adjudicated_label",
                "source_verified",
                "reviewer",
                "review_date",
            ),
        )
        writer.writeheader()
        for case in cases:
            writer.writerow(
                {
                    "case_id": case["case_id"],
                    "response_id": "",
                    "system_variant": "",
                    "model_response_ref": "",
                    "judge_a_label": "",
                    "judge_a_notes": "",
                    "judge_b_label": "",
                    "judge_b_notes": "",
                    "adjudicated_label": "",
                    "source_verified": "",
                    "reviewer": "",
                    "review_date": "",
                }
            )

    print(
        json.dumps(
            {
                "case_count": len(cases),
                "scheme_count": len(schemes),
                "cases_file": str(cases_path),
                "task_types": {
                    task: sum(case["task_type"] == task for case in cases)
                    for task in PROMPTS
                },
                "review_status": "draft_unreviewed",
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(write_outputs())
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
