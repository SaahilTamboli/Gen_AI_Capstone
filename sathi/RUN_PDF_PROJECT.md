# Generate scheme PDFs from JSON

This guide explains how to generate printable PDFs from the scheme `.json` files
already collected in this project. The PDF renderer reads JSON; it does not need the
matching `.md` files, and it does not download the source data.

## Requirements

- Python 3.10 or later
- The project virtual environment and packages installed as described in
  [RUN_PROJECT.md](./RUN_PROJECT.md)
- The scheme `.json` files under
  `data\myscheme-central-business-entrepreneurship\`

The renderer uses Playwright and its installed Chromium browser to produce PDFs. If
you have not set up the project environment yet, follow the Python and dependency
setup sections in [RUN_PROJECT.md](./RUN_PROJECT.md) first.

## Open the project folder

In PowerShell or the VS Code terminal:

```powershell
cd "C:\Users\Prinsu\Downloads\capstone project\sathi"
```

You can activate the existing environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

Or skip activation and run the virtual environment's Python directly as shown
below.

## Generate one sample PDF

Generate the MDA-FERT sample from its JSON record:

```powershell
.\.venv\Scripts\python.exe .\create_scheme_pdfs.py --slug mda-fert
```

The input file is
`data\myscheme-central-business-entrepreneurship\mda-fert.json`. The PDF is written
to:

```text
data\myscheme-central-business-entrepreneurship\pdfs\mda-fert.pdf
```

You can render another scheme by using its JSON filename (without `.json`) as the
slug. For example:

```powershell
.\.venv\Scripts\python.exe .\create_scheme_pdfs.py --slug aa
```

This reads `aa.json` and writes `pdfs\aa.pdf`.

## Generate PDFs for all scheme JSON files

After confirming the sample layout, generate an individual PDF for every root-level
scheme JSON file that includes English scheme details:

```powershell
.\.venv\Scripts\python.exe .\create_scheme_pdfs.py --all
```

The script skips the combined `schemes.json` and `pdf-manifest.json` files. It also
reports and skips records without English scheme details. The current collected set
has 147 individual records, but a scheme whose detail API returned no record cannot
produce a full scheme PDF.

Generated files go to:

```text
data\myscheme-central-business-entrepreneurship\pdfs\
```

Running a command again replaces the PDF with the same scheme slug.

## Choose a different input or output folder

```powershell
.\.venv\Scripts\python.exe .\create_scheme_pdfs.py `
  --slug mda-fert `
  --data-dir ".\data\myscheme-central-business-entrepreneurship" `
  --output-dir ".\my-scheme-pdfs"
```

Check all available options without creating a PDF:

```powershell
.\.venv\Scripts\python.exe .\create_scheme_pdfs.py --help
```

## PDF contents

Each PDF uses the available English JSON fields, such as the summary, ministry,
department, scheme details, benefits, eligibility, application steps, required
documents, FAQs, and official references. myScheme and reference URLs are clickable.
Referenced government guideline PDFs are linked, not merged into the generated
scheme brief.

## Troubleshooting

- **Python executable not found:** create the `.venv` and install the dependencies
  by following [RUN_PROJECT.md](./RUN_PROJECT.md).
- **Chromium executable not found:** run
  `.\.venv\Scripts\python.exe -m playwright install chromium`.
- **Scheme JSON not found:** check that you are in the project folder and that the
  matching `{slug}.json` file exists.
- **Record has no English details:** that JSON record cannot produce a full brief;
  for `--all`, it is reported and skipped.
- **PDF not visible in the expected folder:** the default is
  `data\myscheme-central-business-entrepreneurship\pdfs\`; use `--output-dir` to
  choose another location.