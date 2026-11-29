# Run the myScheme Central Schemes collector

Project reference: what the collector does, its requirements, output structure, and a summary of its process.

This script collects the Central Schemes listed under Business & Entrepreneurship on
[myScheme](https://www.myscheme.gov.in/search/category/Business%20%26%20Entrepreneurship).
It saves listing data, scheme details, required-document lists, FAQs, references, and
valid PDF files directly linked by the scheme records.

## Requirements

- Python 3.10 or later
- Internet access
- Windows PowerShell, Command Prompt, or the VS Code terminal

## Setup on Windows

Open a terminal in the project folder:

```powershell
cd "C:\Users\Prinsu\Downloads\capstone project\sathi"
```

Create and activate a virtual environment:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, use Command Prompt instead:

```bat
.venv\Scripts\activate.bat
```

Install the only third-party dependency and its Chromium browser:

```powershell
python -m pip install --upgrade pip
python -m pip install playwright certifi
python -m playwright install chromium
```

## Run

For the complete start-to-finish Windows instructions, including Python setup,
dependencies, execution, output files, and troubleshooting, see
[RUN_PROJECT.md](./RUN_PROJECT.md).

```powershell
python .\download_myscheme_schemes.py
```

By default, the script expects the current listing to contain 147 schemes. If the
website count legitimately changes, check that **Central Schemes** remains selected
and run:

```powershell
python .\download_myscheme_schemes.py --expected 0
```

To see Chromium while the listing is being read:

```powershell
python .\download_myscheme_schemes.py --headed
```

To choose another output directory:

```powershell
python .\download_myscheme_schemes.py --output ".\myScheme-data"
```

## Output

The default output is
`data\myscheme-central-business-entrepreneurship\`, with a matching ZIP archive beside
that folder. It contains:

- `scheme-index.csv`: one row per Central Scheme.
- `schemes.json`: all captured listing and scheme API records.
- One `{slug}.json` file per scheme.
- `schemes\{slug}.md`: readable scheme dossiers.
- `referenced-pdfs\`: downloaded files whose first bytes identify them as PDF.
- `pdf-manifest.json`: source URL and status (`downloaded`, `not_pdf`, or `error`)
  for every direct PDF link found.
- `README.txt`: a machine-generated collection summary.

## What the script does

1. Opens the category page in Chromium and selects the **Central Schemes** tab.
2. Reads the displayed result count, calculates the number of result pages, and
   collects each scheme card and its myScheme URL.
3. Checks that it collected the expected number of unique scheme pages before writing
   the dataset.
4. Reads each public myScheme record via
   `/api/apisetu/schemes?slug=...&lang=en`, then retrieves the available documents
   and FAQ records for that scheme.
5. Finds direct government/myScheme PDF references in each scheme record, downloads
   them with retries, and checks for the `%PDF-` file signature. HTTP errors, stale
   links, and pages that return HTML are recorded rather than saved as PDFs. If a
   government host has a certificate chain that Python cannot validate, Windows uses
   PowerShell's normal Windows certificate store as a fallback; certificate checks
   are not disabled.
6. Writes individual JSON and Markdown files, the CSV index and manifest, then
   packages the output directory into a ZIP archive.

The site/API is public but can change or rate-limit requests. Some scheme pages have
no PDF reference; some references may be stale, blocked, or return non-PDF content.
The `pdf-manifest.json` records those outcomes. The collector does not fabricate a
PDF where the site only provides scheme text or an applicant-document checklist.

To turn the collected scheme JSON records into individual PDFs, see
[RUN_PDF_PROJECT.md](./RUN_PDF_PROJECT.md).
