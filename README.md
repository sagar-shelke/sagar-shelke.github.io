# sagar-shelke.github.io

Dynamic personal portfolio powered by GitHub Pages, `data/resume.json`, and `data/github.json` — zero manual HTML edits needed.

## How it stays up to date automatically

### 1. New or updated GitHub projects
- The **Sync GitHub Projects** workflow (`.github/workflows/sync-github.yml`) runs every **6 hours** (and on manual trigger) via `scripts/sync_github.py`.
- It fetches your public profile, repositories, language breakdowns, topics, star counts, and README summaries into `data/github.json`.
- When someone visits the site, it loads instantaneously from `data/github.json` and then quietly checks the GitHub API in the background (cached per session for 10 minutes) so brand-new repos appear right away even before the next scheduled sync.
- By default, the site shows your non-fork repos (excluding `sagar-shelke.github.io`), with quick toggles for **older repos**, **forks**, **language filters**, and **search**.

### 2. Resume updates
Drop your latest resume into the `resume/` folder (or repo root) as:
- `resume/resume.pdf`
- `resume/resume.docx`
- `resume/resume.md`
- `resume/resume.txt`

Push to `main`, and the **Sync Resume** workflow (`.github/workflows/sync-resume.yml`) runs `scripts/parse_resume.py` to update `data/resume.json` and commit it. If you upload a `.pdf` or `.docx`, the site automatically displays a **Download Resume** button in the hero and contact sections.

> **Optional AI parsing:** Add `GEMINI_API_KEY` or `OPENAI_API_KEY` in **Settings → Secrets and variables → Actions** for high-accuracy structured parsing of complex PDF layouts. Without any secret, the built-in heuristic parser runs completely free.

You can also edit `data/resume.json` directly anytime for pixel-perfect control over copy, ordering, and featured work.

## Local commands

```bash
# Refresh GitHub snapshot locally
python3 scripts/sync_github.py

# Re-parse resume locally (install pypdf first for PDF files)
python3 scripts/parse_resume.py

# Preview locally (needed because browsers restrict fetch() over file://)
python3 -m http.server 8000
```
