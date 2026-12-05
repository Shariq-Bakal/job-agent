# Building the 3-day guide

`make docs` (from the repo root) rebuilds both files in `docs/`:

1. `fill_snippets.py` reads `LEARN_3_DAYS.template.md` and replaces every placeholder with the
   real code, then writes `docs/LEARN_3_DAYS.md`. It stops with an error if a function or marker
   is no longer found, so the guide can never show code that doesn't exist.
   - `{{code PATH NAME}}` a whole top-level function or class (`Class.method` works too)
   - `{{excerpt PATH LABEL | START | END}}` from the line containing START to the next line containing END
   - `{{js PATH LABEL | START | END}}` the same for JavaScript; END `^` means the next line that is exactly `}`
2. `build_pdf.py` opens the Markdown in Playwright's Chromium (from `backend/.venv`), renders it
   with marked, highlight.js and Mermaid (local copies in `node_modules`, from `package.json`),
   turns each diagram into an image, prints a draft, finds each heading's page with `pdftotext`,
   fills in the table of contents and prints `docs/Job-Agent-3-Day-Plan.pdf`.

Edit the template, never `docs/LEARN_3_DAYS.md` directly. Needs `pdftotext` (poppler-utils).
