#!/usr/bin/env python3
"""Collect Central Schemes in myScheme's Business & Entrepreneurship category."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import certifi
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, sync_playwright


CATEGORY_URL = (
    "https://www.myscheme.gov.in/search/category/"
    "Business%20%26%20Entrepreneurship"
)
BASE_URL = "https://www.myscheme.gov.in"
DEFAULT_OUTPUT = Path("data/myscheme-central-business-entrepreneurship")
EXPECTED_SCHEMES = 147
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json,text/plain,*/*",
    "Referer": BASE_URL + "/",
}
SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


def fetch_json(url: str, timeout: int = 45) -> dict[str, Any]:
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(
        request, timeout=timeout, context=SSL_CONTEXT
    ) as response:
        return json.loads(response.read().decode("utf-8"))


def read_listing_page(page: Page) -> list[dict[str, str]]:
    return page.evaluate(
        """() => [...document.querySelectorAll('a[href*="/schemes/"]')].map(a => {
            let card = a;
            while (card && !(card.classList && card.classList.contains("group"))) {
                card = card.parentElement;
            }
            return {
                name: a.innerText.trim(),
                url: a.href,
                card: card ? card.innerText.trim() : a.innerText.trim()
            };
        })"""
    )


def click_page_number(page: Page, number: int) -> None:
    page.evaluate(
        """number => {
            const pagination = [...document.querySelectorAll("ul")].find(ul =>
                [...ul.children].some(child =>
                    child.tagName === "LI" &&
                    child.className.includes("rounded-full")
                )
            );
            const target = pagination && [...pagination.children].find(child =>
                child.tagName === "LI" &&
                child.textContent.trim() === String(number)
            );
            if (!target) throw new Error(`Could not find results page ${number}`);
            target.click();
        }""",
        number,
    )
    try:
        page.wait_for_function(
            """number => {
                const pagination = [...document.querySelectorAll("ul")].find(ul =>
                    [...ul.children].some(child =>
                        child.tagName === "LI" &&
                        child.className.includes("rounded-full")
                    )
                );
                return pagination && [...pagination.children].some(child =>
                    child.tagName === "LI" &&
                    child.className.includes("bg-green-700") &&
                    child.textContent.trim() === String(number)
                );
            }""",
            arg=number,
            timeout=15000,
        )
    except PlaywrightTimeoutError as exc:
        raise RuntimeError(f"myScheme did not load results page {number}") from exc


def collect_listings(headless: bool = True) -> list[dict[str, str]]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless)
        page = browser.new_page()
        try:
            page.goto(CATEGORY_URL, wait_until="domcontentloaded", timeout=60000)
            page.get_by_text("Central Schemes", exact=True).wait_for(timeout=30000)

            central_tab = page.get_by_text("Central Schemes", exact=True).last
            tab_container_class = central_tab.evaluate(
                "(element) => element.parentElement?.className || ''"
            )
            if "border-green-600" not in tab_container_class:
                central_tab.click(timeout=15000)
                page.wait_for_timeout(800)

            count_text = page.locator("body").inner_text()
            match = re.search(r"We found\s+([\d,]+)\s+schemes", count_text)
            if not match:
                raise RuntimeError(
                    "Could not read the scheme count from the myScheme results page."
                )
            count = int(match.group(1).replace(",", ""))
            page_size = len(read_listing_page(page))
            if page_size == 0:
                raise RuntimeError("The Central Schemes listing returned no results.")
            page_count = (count + page_size - 1) // page_size

            listings: list[dict[str, str]] = []
            for number in range(1, page_count + 1):
                if number > 1:
                    click_page_number(page, number)
                listings.extend(read_listing_page(page))

            unique: dict[str, dict[str, str]] = {}
            for listing in listings:
                unique[listing["url"]] = listing
            if len(unique) != count:
                raise RuntimeError(
                    f"myScheme reported {count} schemes, but {len(unique)} unique "
                    "scheme pages were collected. The listing may have changed; "
                    "no partial dataset will be written."
                )
            return list(unique.values())
        finally:
            browser.close()


def fetch_scheme_record(listing: dict[str, str]) -> dict[str, Any]:
    slug = urllib.parse.urlparse(listing["url"]).path.rstrip("/").split("/")[-1]
    query = urllib.parse.urlencode({"slug": slug, "lang": "en"})
    record: dict[str, Any] = {
        "slug": slug,
        "listing": listing,
        "detail": None,
        "required_documents": None,
        "faqs": None,
        "errors": [],
    }

    try:
        detail = fetch_json(f"{BASE_URL}/api/apisetu/schemes?{query}")
        record["detail"] = detail
        data = detail.get("data")
        if not isinstance(data, dict):
            record["errors"].append("Scheme detail API returned no data.")
            return record

        scheme_id = data.get("_id")
        if not scheme_id:
            record["errors"].append("Scheme detail response did not contain an ID.")
            return record

        for field, endpoint in (
            ("required_documents", "documents"),
            ("faqs", "faqs"),
        ):
            url = (
                f"{BASE_URL}/api/apisetu/schemes/"
                f"{urllib.parse.quote(scheme_id, safe='')}/{endpoint}?lang=en"
            )
            try:
                record[field] = fetch_json(url)
            except Exception as exc:  # Keep the error visible in the output record.
                record["errors"].append(f"{endpoint} API: {exc}")
    except Exception as exc:
        record["errors"].append(f"Scheme detail API: {exc}")
    return record


def find_pdf_urls(value: Any) -> set[str]:
    urls: set[str] = set()
    if isinstance(value, dict):
        for child in value.values():
            urls.update(find_pdf_urls(child))
    elif isinstance(value, list):
        for child in value:
            urls.update(find_pdf_urls(child))
    elif isinstance(value, str):
        for url in re.findall(r"https?://[^\s<>\])\"']+", value, flags=re.IGNORECASE):
            url = url.rstrip(".,;")
            parsed = urllib.parse.urlparse(url)
            host = (parsed.hostname or "").lower()
            if ".pdf" in parsed.path.lower() and (
                host.endswith(".gov.in")
                or host in {"gov.in", "myscheme.gov.in", "cdn.myscheme.in"}
            ):
                urls.add(url)
    return urls


def safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._")
    return cleaned or "document.pdf"


def download_with_windows_certificate_store(url: str, output_dir: Path) -> bytes:
    """Retry a certificate-chain failure using Windows' normal TLS validation."""
    if sys.platform != "win32":
        raise RuntimeError("The Windows TLS fallback is available only on Windows.")

    with tempfile.NamedTemporaryFile(
        prefix=".myscheme-download-", suffix=".tmp", dir=output_dir, delete=False
    ) as temporary_file:
        temporary_path = Path(temporary_file.name)

    environment = os.environ.copy()
    environment["MYSCHEME_DOWNLOAD_URL"] = url
    environment["MYSCHEME_DOWNLOAD_PATH"] = str(temporary_path)
    command = (
        "$ErrorActionPreference='Stop'; "
        "$ProgressPreference='SilentlyContinue'; "
        "Invoke-WebRequest -UseBasicParsing "
        "-Uri $env:MYSCHEME_DOWNLOAD_URL "
        "-OutFile $env:MYSCHEME_DOWNLOAD_PATH -TimeoutSec 60"
    )
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            check=False,
            capture_output=True,
            text=True,
            timeout=75,
            env=environment,
        )
        if completed.returncode != 0:
            message = completed.stderr.strip() or completed.stdout.strip()
            raise RuntimeError(
                f"Windows PowerShell download failed: {message or 'unknown error'}"
            )
        return temporary_path.read_bytes()
    finally:
        temporary_path.unlink(missing_ok=True)


def download_pdf(
    url: str, owners: list[str], output_dir: Path, retries: int
) -> dict[str, Any]:
    result: dict[str, Any] = {"url": url, "owners": owners, "status": "error"}
    request = urllib.request.Request(url, headers=HEADERS)
    last_error = ""
    for attempt in range(retries + 1):
        try:
            try:
                with urllib.request.urlopen(
                    request, timeout=60, context=SSL_CONTEXT
                ) as response:
                    content = response.read()
                    content_type = response.headers.get("Content-Type", "")
            except urllib.error.URLError as exc:
                if isinstance(exc.reason, ssl.SSLCertVerificationError):
                    content = download_with_windows_certificate_store(
                        url, output_dir
                    )
                    content_type = "application/pdf"
                else:
                    raise
            if not content.startswith(b"%PDF-"):
                result.update(
                    status="not_pdf",
                    content_type=content_type,
                    bytes=len(content),
                )
                return result

            url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:10]
            source_name = urllib.parse.unquote(
                Path(urllib.parse.urlparse(url).path).name
            )
            if not source_name.lower().endswith(".pdf"):
                source_name += ".pdf"
            filename = f"{url_hash}_{safe_filename(source_name)}"
            output_path = output_dir / filename
            output_path.write_bytes(content)
            result.update(
                status="downloaded",
                file=f"referenced-pdfs/{filename}",
                bytes=len(content),
                content_type=content_type,
            )
            return result
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            RuntimeError,
            subprocess.SubprocessError,
        ) as exc:
            last_error = str(exc)
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))

    result["error"] = last_error
    return result


def markdown_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "\n".join(
            text for item in value if (text := markdown_text(item))
        )
    if isinstance(value, dict):
        text = str(value.get("text") or "").strip()
        link = value.get("link") or value.get("url")
        children = markdown_text(value.get("children"))
        if link:
            text = f"[{text or link}]({link})"
        return "\n".join(part for part in (text, children) if part)
    return str(value)


def markdown_field(data: Any, *names: str) -> str:
    if not isinstance(data, dict):
        return ""
    for name in names:
        value = data.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def write_scheme_files(
    records: list[dict[str, Any]],
    output_dir: Path,
    pdf_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    schemes_dir = output_dir / "schemes"
    schemes_dir.mkdir(parents=True, exist_ok=True)
    pdfs_by_slug: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for result in pdf_results:
        for slug in result["owners"]:
            pdfs_by_slug[slug].append(result)

    index: list[dict[str, Any]] = []
    for record in records:
        slug = record["slug"]
        listing = record["listing"]
        data = (record.get("detail") or {}).get("data") or {}
        english = data.get("en") or {}
        basic = english.get("basicDetails") or {}
        content = english.get("schemeContent") or {}
        eligibility = english.get("eligibilityCriteria") or {}
        document_data = (record.get("required_documents") or {}).get("data") or {}
        document_english = document_data.get("en") or {}
        faq_data = (record.get("faqs") or {}).get("data") or {}
        faq_english = faq_data.get("en") or {}

        json_path = output_dir / f"{slug}.json"
        json_path.write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        title = basic.get("schemeName") or listing["name"]
        ministry = basic.get("nodalMinistryName", "")
        department = basic.get("nodalDepartmentName", "")
        summary = markdown_field(content, "briefDescription_md", "briefDescription")
        if not ministry:
            card_lines = listing["card"].splitlines()
            ministry = card_lines[1] if len(card_lines) > 1 else ""
        if not summary:
            card_lines = listing["card"].splitlines()
            summary = card_lines[2] if len(card_lines) > 2 else ""

        lines = [
            f"# {title}",
            "",
            f"- **myScheme page:** {listing['url']}",
            f"- **Ministry:** {ministry}",
            f"- **Department:** {department}",
            f"- **Scheme type:** {basic.get('schemeType', '')}",
            f"- **Category:** {basic.get('schemeCategory', '')}",
            f"- **Slug:** `{slug}`",
            "",
            "## Summary",
            "",
            summary,
            "",
        ]
        sections = [
            (
                "Details",
                markdown_field(
                    content, "detailedDescription_md", "detailedDescription"
                ),
            ),
            ("Benefits", markdown_field(content, "benefits_md", "benefits")),
            ("Exclusions", markdown_field(content, "exclusions_md", "exclusions")),
            (
                "Eligibility",
                markdown_field(
                    eligibility,
                    "eligibilityDescription_md",
                    "eligibilityDescription",
                ),
            ),
            (
                "Application process",
                markdown_text(english.get("applicationProcess")),
            ),
            (
                "Documents required",
                markdown_field(
                    document_english,
                    "documents_required_md",
                    "documents_required",
                ),
            ),
        ]
        for heading, body in sections:
            if body:
                lines.extend([f"## {heading}", "", body, ""])

        faqs = faq_english.get("faqs") or []
        if faqs:
            lines.extend(["## Frequently asked questions", ""])
            for item in faqs:
                if isinstance(item, dict):
                    question = markdown_text(item.get("question"))
                    answer = markdown_text(item.get("answer"))
                    if question:
                        lines.extend([f"### {question}", "", answer, ""])
                    elif answer:
                        lines.extend([answer, ""])

        references = content.get("references") or []
        if references:
            lines.extend(["## References", ""])
            for reference in references:
                if isinstance(reference, dict):
                    label = (
                        reference.get("name")
                        or reference.get("title")
                        or reference.get("label")
                        or reference.get("url")
                        or "Reference"
                    )
                    url = reference.get("url") or reference.get("link")
                    lines.append(
                        f"- [{label}]({url})" if url else f"- {label}"
                    )
                else:
                    lines.append(f"- {markdown_text(reference)}")
            lines.append("")

        downloadable_pdfs = [
            result
            for result in pdfs_by_slug.get(slug, [])
            if result["status"] == "downloaded"
        ]
        if downloadable_pdfs:
            lines.extend(["## Downloadable PDFs", ""])
            for result in downloadable_pdfs:
                lines.append(
                    f"- [{Path(result['file']).name}](../{result['file']})"
                    f" — source: {result['url']}"
                )
            lines.append("")
        if record["errors"]:
            lines.extend(["## Retrieval notes", ""])
            lines.extend(f"- {error}" for error in record["errors"])
            lines.append("")

        (schemes_dir / f"{slug}.md").write_text(
            "\n".join(lines).strip() + "\n", encoding="utf-8"
        )

        index.append(
            {
                "slug": slug,
                "name": title,
                "ministry": ministry,
                "department": department,
                "scheme_type": basic.get("schemeType", ""),
                "myScheme_url": listing["url"],
                "summary": summary,
                "record_file": f"{slug}.json",
                "document_file": f"schemes/{slug}.md",
                "detail_ok": bool(data),
                "required_documents_ok": bool(
                    (record.get("required_documents") or {}).get("data")
                ),
                "faqs_ok": bool((record.get("faqs") or {}).get("data")),
                "downloadable_pdf_count": len(downloadable_pdfs),
                "retrieval_errors": " | ".join(record["errors"]),
            }
        )
    return index


def write_archive(output_dir: Path) -> Path:
    archive_path = output_dir.parent / f"{output_dir.name}.zip"
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in output_dir.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(output_dir.parent))
    return archive_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Save all Central Schemes in myScheme's Business & Entrepreneurship "
            "category, their readable details, and directly referenced PDFs."
        )
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output directory (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Show the Chromium window while collecting the scheme listing.",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=2,
        help="Retry count for PDF downloads (default: 2).",
    )
    parser.add_argument(
        "--expected",
        type=int,
        default=EXPECTED_SCHEMES,
        help=(
            "Expected current listing count. Set to 0 to accept any count "
            "(default: 147)."
        ),
    )
    args = parser.parse_args()
    output_dir: Path = args.output.resolve()
    (output_dir / "referenced-pdfs").mkdir(parents=True, exist_ok=True)

    print(f"Reading Central Schemes from {CATEGORY_URL}")
    listings = collect_listings(headless=not args.headed)
    if args.expected and len(listings) != args.expected:
        raise RuntimeError(
            f"The site currently lists {len(listings)} Central Schemes; "
            f"--expected is {args.expected}. If this is a genuine site update, "
            "rerun with --expected 0 after checking the category filter."
        )
    print(f"Collected {len(listings)} unique scheme listings.")

    records: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(fetch_scheme_record, item) for item in listings]
        for number, future in enumerate(as_completed(futures), start=1):
            record = future.result()
            records.append(record)
            if number % 10 == 0 or number == len(listings):
                print(f"Fetched details for {number}/{len(listings)} schemes.")
    records.sort(key=lambda item: item["listing"]["name"].casefold())

    owners_by_url: dict[str, set[str]] = defaultdict(set)
    for record in records:
        for url in find_pdf_urls(record.get("detail")):
            owners_by_url[url].add(record["slug"])
    pdf_results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [
            executor.submit(
                download_pdf,
                url,
                sorted(owners),
                output_dir / "referenced-pdfs",
                max(0, args.retries),
            )
            for url, owners in owners_by_url.items()
        ]
        for number, future in enumerate(as_completed(futures), start=1):
            result = future.result()
            pdf_results.append(result)
            print(f"Checked PDF link {number}/{len(futures)}: {result['status']}")
    pdf_results.sort(key=lambda item: item["url"].casefold())

    index = write_scheme_files(records, output_dir, pdf_results)
    with (output_dir / "scheme-index.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=list(index[0].keys()))
        writer.writeheader()
        writer.writerows(index)
    (output_dir / "schemes.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "pdf-manifest.json").write_text(
        json.dumps(pdf_results, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    pdf_counts = Counter(result["status"] for result in pdf_results)
    detail_count = sum(
        bool((record.get("detail") or {}).get("data")) for record in records
    )
    info = {
        "category_url": CATEGORY_URL,
        "filter": "Central Schemes",
        "listed_count": len(listings),
        "detail_records_ok": detail_count,
        "listing_only_records": len(listings) - detail_count,
        "required_documents_api_ok": sum(
            bool((record.get("required_documents") or {}).get("data"))
            for record in records
        ),
        "faq_api_ok": sum(
            bool((record.get("faqs") or {}).get("data")) for record in records
        ),
        "unique_direct_pdf_references": len(pdf_results),
        "downloaded_pdf_files": pdf_counts["downloaded"],
        "not_pdf_responses": pdf_counts["not_pdf"],
        "unavailable_or_blocked_pdf_links": pdf_counts["error"],
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "note": (
            "myScheme scheme pages may link to PDFs but do not provide a PDF for "
            "every scheme. Only responses with a PDF file signature are saved."
        ),
    }
    readme = [
        "myScheme — Central Schemes / Business & Entrepreneurship",
        "",
        json.dumps(info, ensure_ascii=False, indent=2),
        "",
        "Contents:",
        "- Individual scheme JSON records at the folder root.",
        "- Readable Markdown scheme dossiers in schemes/.",
        "- scheme-index.csv provides one row per scheme.",
        "- referenced-pdfs/ contains verified PDF files from direct references.",
        "- pdf-manifest.json records each referenced PDF and its outcome.",
        "",
        "Some schemes may have no downloadable PDF. A required-documents list",
        "describes applicant paperwork; it is not itself a scheme guideline.",
        "Check the PDF manifest for blocked, stale, or non-PDF source links.",
    ]
    (output_dir / "README.txt").write_text("\n".join(readme) + "\n", encoding="utf-8")

    archive_path = write_archive(output_dir)
    summary = {
        **info,
        "output_directory": str(output_dir),
        "zip_archive": str(archive_path),
    }
    print("\nCollection complete:")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
