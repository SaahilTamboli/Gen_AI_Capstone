#!/usr/bin/env python3
"""Render myScheme JSON records as printable, linked scheme PDFs."""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = (
    PROJECT_ROOT / "data" / "myscheme-central-business-entrepreneurship"
)

CSS = """
@page {
  size: A4;
  margin: 24mm 18mm 20mm;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  color: #17212b;
  font-family: "Segoe UI", "Arial", sans-serif;
  font-size: 10.5pt;
  line-height: 1.55;
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
}
a { color: #087c68; text-decoration: none; overflow-wrap: anywhere; }
.hero {
  padding: 22px 24px 24px;
  color: #fff;
  background: linear-gradient(130deg, #073b4c, #087c68);
  border-radius: 12px;
}
.eyebrow {
  color: #b7eee0;
  font-size: 8pt;
  font-weight: 700;
  letter-spacing: 1.2px;
  text-transform: uppercase;
}
h1 { margin: 12px 0 7px; font-size: 26pt; line-height: 1.15; }
.short-title { color: #d3f2e9; font-size: 11pt; font-weight: 600; }
.meta-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 9px;
  margin: 16px 0;
}
.meta-item {
  padding: 10px 12px;
  background: #f0f7f5;
  border: 1px solid #dcebe6;
  border-radius: 7px;
  break-inside: avoid;
}
.meta-label {
  display: block;
  color: #54706a;
  font-size: 7.5pt;
  font-weight: 700;
  letter-spacing: .5px;
  text-transform: uppercase;
}
.meta-value { display: block; margin-top: 2px; font-weight: 600; }
.source-link { margin: 12px 0 18px; font-size: 9pt; }
.summary {
  margin: 17px 0;
  padding: 14px 16px;
  background: #edf8f4;
  border-left: 4px solid #0b8d72;
  border-radius: 5px;
  break-inside: avoid;
}
.summary h2 { margin: 0 0 5px; font-size: 12pt; }
.summary p { margin: 0; }
.section { margin: 19px 0; }
.section > h2 {
  margin: 0 0 9px;
  padding-bottom: 5px;
  color: #075548;
  border-bottom: 1.5px solid #aad7ca;
  font-size: 15pt;
  break-after: avoid;
}
h3 { margin: 12px 0 5px; color: #174b43; font-size: 11pt; break-after: avoid; }
h4, h5 { margin: 10px 0 4px; color: #28645a; font-size: 10pt; break-after: avoid; }
p { margin: 5px 0 8px; orphans: 3; widows: 3; }
ul, ol { margin: 5px 0 10px; padding-left: 21px; }
li { margin: 3px 0; padding-left: 2px; break-inside: avoid; }
.step {
  margin: 8px 0;
  padding: 9px 11px;
  background: #f6f9f8;
  border-left: 3px solid #62ad99;
  border-radius: 4px;
  break-inside: avoid;
}
.step-title { margin-bottom: 3px; font-weight: 700; }
.faq { margin: 10px 0; padding: 0 0 8px; border-bottom: 1px solid #e1e9e6; break-inside: avoid; }
.faq-question { margin: 0 0 4px; font-weight: 700; color: #174b43; }
.reference-list { padding-left: 18px; }
.notice {
  margin-top: 22px;
  padding: 10px 12px;
  color: #465a55;
  background: #f4f6f5;
  border-radius: 5px;
  font-size: 8.5pt;
}
.empty { color: #61716d; font-style: italic; }
"""

HEADER_TEMPLATE = """
<div style="width:100%; margin:0 18mm; color:#54706a; font:8px 'Segoe UI',Arial,sans-serif;">
  myScheme • Central Schemes / Business &amp; Entrepreneurship
</div>
"""
FOOTER_TEMPLATE = """
<div style="width:100%; margin:0 18mm; display:flex; justify-content:space-between;
  color:#64736f; font:8px 'Segoe UI',Arial,sans-serif;">
  <span>Generated from the saved myScheme record</span>
  <span><span class="pageNumber"></span> / <span class="totalPages"></span></span>
</div>
"""


def display_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        return display_value(value.get("label") or value.get("text") or "")
    if isinstance(value, list):
        return ", ".join(item for item in (display_value(v) for v in value) if item)
    if isinstance(value, str):
        return value.strip()
    return str(value)


def inline_html(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return html.escape(value)
    if isinstance(value, list):
        return "".join(inline_html(item) for item in value)
    if not isinstance(value, dict):
        return html.escape(str(value))

    text = value.get("text")
    if text is not None:
        rendered = html.escape(str(text))
    else:
        rendered = inline_html(value.get("children", []))

    link = value.get("link") or value.get("url")
    if link:
        safe_url = html.escape(str(link), quote=True)
        rendered = f'<a href="{safe_url}">{rendered or safe_url}</a>'
    if value.get("bold"):
        rendered = f"<strong>{rendered}</strong>"
    if value.get("italic"):
        rendered = f"<em>{rendered}</em>"
    if value.get("underline"):
        rendered = f"<u>{rendered}</u>"
    return rendered


def render_block(block: Any) -> str:
    if not isinstance(block, dict):
        text = inline_html(block).strip()
        return f"<p>{text}</p>" if text else ""

    kind = block.get("type", "")
    children = block.get("children", [])
    if kind.startswith("heading_"):
        level_match = re.search(r"(\d+)$", kind)
        level = int(level_match.group(1)) if level_match else 3
        level = min(max(level, 3), 5)
        content = inline_html(children).strip()
        return f"<h{level}>{content}</h{level}>" if content else ""
    if kind == "paragraph":
        content = inline_html(children).strip()
        return f"<p>{content}</p>" if content else ""
    if kind in {"ul_list", "ol_list"}:
        tag = "ol" if kind == "ol_list" else "ul"
        items = "".join(render_list_item(item) for item in children)
        return f"<{tag}>{items}</{tag}>" if items else ""
    if kind == "list_item":
        return render_list_item(block)

    content = inline_html(children).strip()
    return f"<p>{content}</p>" if content else ""


def render_list_item(item: Any) -> str:
    if isinstance(item, dict):
        children = item.get("children", [])
        if children and any(
            isinstance(child, dict)
            and child.get("type") in {"ul_list", "ol_list"}
            for child in children
        ):
            content: list[str] = []
            for child in children:
                if isinstance(child, dict) and child.get("type") in {
                    "ul_list",
                    "ol_list",
                }:
                    content.append(render_block(child))
                else:
                    content.append(inline_html(child))
            return f"<li>{''.join(content)}</li>"
        rendered = inline_html(children).strip()
    else:
        rendered = inline_html(item).strip()
    return f"<li>{rendered}</li>" if rendered else ""


def render_blocks(blocks: Any) -> str:
    if not isinstance(blocks, list):
        blocks = [blocks]
    return "".join(render_block(block) for block in blocks)


def section(title: str, content: str) -> str:
    if not re.sub(r"<[^>]+>", "", content).strip():
        return ""
    return f'<section class="section"><h2>{html.escape(title)}</h2>{content}</section>'


def metadata_item(label: str, value: Any) -> str:
    text = display_value(value)
    if not text:
        return ""
    return (
        '<div class="meta-item">'
        f'<span class="meta-label">{html.escape(label)}</span>'
        f'<span class="meta-value">{html.escape(text)}</span>'
        "</div>"
    )


def make_html(record: dict[str, Any]) -> str:
    detail = (record.get("detail") or {}).get("data") or {}
    english = detail.get("en") or {}
    basic = english.get("basicDetails") or {}
    content = english.get("schemeContent") or {}
    eligibility = english.get("eligibilityCriteria") or {}
    documents_response = (record.get("required_documents") or {}).get("data") or {}
    documents = documents_response.get("en") or {}
    faq_response = (record.get("faqs") or {}).get("data") or {}
    faq_data = faq_response.get("en") or {}

    title = display_value(basic.get("schemeName")) or record["slug"]
    short_title = display_value(basic.get("schemeShortTitle"))
    source_url = record.get("source_url") or record.get("listing", {}).get("url", "")
    ministry = basic.get("nodalMinistryName")
    department = basic.get("nodalDepartmentName")
    scheme_type = basic.get("schemeType")
    beneficiary = basic.get("targetBeneficiaries")

    metadata = "".join(
        metadata_item(label, value)
        for label, value in (
            ("Ministry", ministry),
            ("Department", department),
            ("Scheme type", scheme_type),
            ("Intended beneficiaries", beneficiary),
        )
    )
    if not metadata:
        listing = record.get("listing", {}).get("card", "").splitlines()
        ministry_fallback = listing[1] if len(listing) > 1 else ""
        metadata = metadata_item("Ministry", ministry_fallback)

    summary = display_value(content.get("briefDescription"))
    summary_html = (
        f'<div class="summary"><h2>At a glance</h2>'
        f"<p>{html.escape(summary)}</p></div>"
        if summary
        else ""
    )

    benefits = render_blocks(content.get("benefits", []))
    exclusions = render_blocks(content.get("exclusions", []))
    eligibility_html = render_blocks(
        eligibility.get("eligibilityDescription", [])
    )
    application_html: list[str] = []
    for application in english.get("applicationProcess", []) or []:
        mode = display_value(application.get("mode"))
        if mode:
            application_html.append(
                f'<p><strong>Application mode:</strong> {html.escape(mode)}</p>'
            )
        for block in application.get("process", []):
            rendered = render_block(block)
            if block.get("type") == "paragraph":
                content_html = inline_html(block.get("children", [])).strip()
                if re.match(r"<strong>Step\s+\d+:", content_html, flags=re.IGNORECASE):
                    application_html.append(
                        f'<div class="step"><div class="step-title">{content_html}</div>'
                    )
                elif application_html and application_html[-1].startswith(
                    '<div class="step">'
                ):
                    application_html[-1] += rendered + "</div>"
                else:
                    application_html.append(rendered)
            else:
                application_html.append(rendered)

    documents_html = render_blocks(documents.get("documents_required", []))
    faq_html: list[str] = []
    for faq in faq_data.get("faqs", []) or []:
        question = inline_html(faq.get("question", "")).strip()
        answer = render_blocks(faq.get("answer", []))
        if question or answer:
            faq_html.append(
                '<article class="faq">'
                f'<p class="faq-question">{question}</p>{answer}</article>'
            )

    references_html: list[str] = []
    for reference in content.get("references", []) or []:
        if not isinstance(reference, dict):
            continue
        label = (
            reference.get("title")
            or reference.get("name")
            or reference.get("label")
            or reference.get("url")
            or "Official reference"
        )
        url = reference.get("url") or reference.get("link")
        safe_label = html.escape(str(label))
        if url:
            safe_url = html.escape(str(url), quote=True)
            references_html.append(
                f'<li><a href="{safe_url}">{safe_label}</a></li>'
            )
        else:
            references_html.append(f"<li>{safe_label}</li>")
    references_content = (
        '<ul class="reference-list">' + "".join(references_html) + "</ul>"
        if references_html
        else ""
    )

    source_link = ""
    if source_url:
        safe_source = html.escape(source_url, quote=True)
        source_link = (
            f'<p class="source-link">Official myScheme page: '
            f'<a href="{safe_source}">{html.escape(source_url)}</a></p>'
        )
    generated = datetime.now().astimezone().strftime("%d %B %Y")
    disclaimer = (
        '<div class="notice">Prepared from the saved myScheme record; '
        f"generated {html.escape(generated)}. This informational summary is not "
        "a substitute for the latest official scheme guidelines or notices. "
        "Please verify details with the nodal ministry and linked references."
        "</div>"
    )

    body = (
        '<header class="hero">'
        '<div class="eyebrow">Central scheme • Business &amp; Entrepreneurship</div>'
        f"<h1>{html.escape(title)}</h1>"
        f'<div class="short-title">{html.escape(short_title)}</div>'
        "</header>"
        f'<div class="meta-grid">{metadata}</div>'
        f"{source_link}{summary_html}"
        + section("Scheme details", render_blocks(content.get("detailedDescription", [])))
        + section("Benefits", benefits)
        + section("Exclusions", exclusions)
        + section("Eligibility", eligibility_html)
        + section("Application process", "".join(application_html))
        + section("Documents required", documents_html)
        + section("Frequently asked questions", "".join(faq_html))
        + section("Official references", references_content)
        + disclaimer
    )
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{html.escape(title)}</title><style>{CSS}</style></head>"
        f"<body>{body}</body></html>"
    )


def load_record(json_path: Path) -> dict[str, Any]:
    try:
        record = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read scheme record {json_path}: {exc}") from exc
    if not isinstance(record, dict) or not record.get("slug"):
        raise RuntimeError(f"Invalid scheme record: {json_path}")
    detail = (record.get("detail") or {}).get("data") or {}
    if not detail.get("en"):
        raise RuntimeError(
            f"Scheme {record['slug']} has no English detail record to render."
        )
    return record


def render_pdf(browser: Any, record: dict[str, Any], output_path: Path) -> None:
    page = browser.new_page()
    try:
        page.set_content(make_html(record), wait_until="load")
        page.pdf(
            path=str(output_path),
            format="A4",
            print_background=True,
            prefer_css_page_size=True,
            display_header_footer=True,
            header_template=HEADER_TEMPLATE,
            footer_template=FOOTER_TEMPLATE,
            margin={
                "top": "24mm",
                "right": "18mm",
                "bottom": "20mm",
                "left": "18mm",
            },
        )
    finally:
        page.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create printable PDFs from the downloaded scheme JSON records."
    )
    target = parser.add_mutually_exclusive_group()
    target.add_argument(
        "--slug",
        help="Create one PDF (default: mda-fert).",
    )
    target.add_argument(
        "--all",
        action="store_true",
        help="Create individual PDFs for all scheme records with English details.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help=f"Folder containing scheme JSON files (default: {DEFAULT_DATA_DIR}).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="PDF output folder (default: <data-dir>\\pdfs).",
    )
    args = parser.parse_args()
    data_dir: Path = args.data_dir.resolve()
    output_dir: Path = (
        args.output_dir.resolve() if args.output_dir else data_dir / "pdfs"
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    if args.all:
        input_files = sorted(
            path
            for path in data_dir.glob("*.json")
            if path.name != "schemes.json"
            and path.name != "pdf-manifest.json"
        )
    else:
        slug = args.slug or "mda-fert"
        input_files = [data_dir / f"{slug}.json"]

    missing = [path for path in input_files if not path.is_file()]
    if missing:
        raise RuntimeError(
            "Scheme JSON file(s) not found: " + ", ".join(str(path) for path in missing)
        )

    records: list[dict[str, Any]] = []
    for path in input_files:
        try:
            records.append(load_record(path))
        except RuntimeError as exc:
            if args.all:
                print(f"Skipping record: {exc}", file=sys.stderr)
            else:
                raise
    if not records:
        raise RuntimeError(f"No scheme records with English details found in {data_dir}.")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for record in records:
                output_path = output_dir / f"{record['slug']}.pdf"
                render_pdf(browser, record, output_path)
                print(f"Created {output_path}")
        finally:
            browser.close()

    print(f"Created {len(records)} PDF file(s) in {output_dir}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
