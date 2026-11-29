# Run the myScheme downloader from start to finish

This guide explains how to set up and run the existing
`download_myscheme_schemes.py` script on Windows. It is an instruction file; it does
not add another program or launcher.

The script collects the Central Schemes listed under Business & Entrepreneurship on
[myScheme](https://www.myscheme.gov.in/search/category/Business%20%26%20Entrepreneurship).
It saves the available scheme data and valid PDFs directly linked from scheme
records.

## 1. Install Python

Install **Python 3.10 or later** from
[python.org](https://www.python.org/downloads/windows/). During installation, enable
the Python launcher if the installer offers that option.

Open PowerShell or the VS Code terminal and check Python:

```powershell
py -3 --version
```

The version must be 3.10 or later. If `py` is not recognized, install or repair
Python and reopen the terminal.

## 2. Open the project folder

```powershell
cd "C:\Users\Prinsu\Downloads\capstone project\sathi"
```

Confirm these two files are present:

```powershell
Test-Path .\download_myscheme_schemes.py
Test-Path .\RUN_PROJECT.md
```

Both commands should print `True`.

## 3. Create and activate a virtual environment

Create a project-local Python environment:

```powershell
py -3 -m venv .venv
```

Activate it in PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

If PowerShell says script execution is disabled, do not change the system execution
policy. You can avoid activation and run every Python command directly through the
environment instead, for example:

```powershell
.\.venv\Scripts\python.exe --version
```

The remaining commands below assume the environment is activated. If you did not
activate it, replace `python` with `.\.venv\Scripts\python.exe`.

## 4. Install the dependencies

```powershell
python -m pip install --upgrade pip
python -m pip install playwright certifi
python -m playwright install chromium
```

These are local to `.venv`; they do not install packages system-wide.

## 5. Run the downloader

```powershell
python .\download_myscheme_schemes.py
```

The script opens the category listing in a background Chromium browser, selects
**Central Schemes**, and collects every result page. It checks that it found 147
unique scheme listings before continuing. It then fetches available scheme records,
required-document lists, FAQs, and references, checks direct PDF links, saves valid
PDFs, and creates a ZIP archive.

To see Chromium while the listing is being collected:

```powershell
python .\download_myscheme_schemes.py --headed
```

To review the script's command-line options without starting a download:

```powershell
python .\download_myscheme_schemes.py --help
```

If myScheme's Central Schemes count has genuinely changed, first verify that the
**Central Schemes** filter is selected. Then allow the script to use the current
count with:

```powershell
python .\download_myscheme_schemes.py --expected 0
```

## 6. Find the results

By default, the script writes results to:

```text
data\myscheme-central-business-entrepreneurship\
```

It also creates a ZIP archive beside that folder:

```text
data\myscheme-central-business-entrepreneurship.zip
```

The output contains:

- `scheme-index.csv` — one index row per scheme.
- `schemes.json` — the collected scheme listing and API records.
- One `{slug}.json` file per scheme.
- `schemes\{slug}.md` — readable scheme dossiers.
- `referenced-pdfs\` — only files verified to have a PDF signature.
- `pdf-manifest.json` — the URL and outcome for each direct PDF reference.
- `README.txt` — counts and notes about that particular run.

## What is and is not downloaded

The myScheme category and scheme pages provide scheme information; they do not
provide a PDF for every scheme. The script downloads PDFs only when a scheme's
official record directly references a government or myScheme PDF and the response
is a valid PDF. A page may instead have no PDF, a stale or blocked PDF link, or a
URL that returns HTML. Those outcomes are recorded in `pdf-manifest.json`.

The “documents required” section describes paperwork applicants may need. It is not
itself a downloadable scheme guideline.

## Troubleshooting

- **Python or `py` not found:** install Python 3.10 or later and reopen the terminal.
- **Chromium is missing:** rerun `python -m playwright install chromium` inside the
  project environment.
- **Network, HTTP, or TLS errors:** check internet access and rerun the command.
  Windows uses PowerShell's normal certificate validation as a fallback for
  government PDF hosts whose certificate chain Python cannot validate.
- **Scheme count differs from 147:** check the category and **Central Schemes** filter.
  If the site has changed the count, rerun with `--expected 0`.
- **Some PDFs are missing:** read `pdf-manifest.json`; unavailable, blocked, stale,
  and non-PDF responses are reported rather than saved as PDFs.

The script can be rerun with the same command. It fetches the current listing and
rebuilds the output and ZIP archive.

To render PDFs from the downloaded JSON files, see
[RUN_PDF_PROJECT.md](./RUN_PDF_PROJECT.md).
