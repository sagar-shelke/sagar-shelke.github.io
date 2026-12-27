# Resume Auto-Sync

Drop your latest resume in this folder (or in the repository root) as any of:

- `resume.pdf`
- `resume.docx`
- `resume.md`
- `resume.txt`

Whenever you push an update, the **Sync Resume** GitHub Action automatically:

1. Parses your resume into `data/resume.json`.
2. Enables a **Download Resume** button on your portfolio (for `.pdf` / `.docx` files).
3. Commits the updated `data/resume.json` so your live site updates immediately.

> **Tip (higher accuracy for complex PDF layouts):** Add a `GEMINI_API_KEY` or `OPENAI_API_KEY` secret in **Settings → Secrets and variables → Actions** and the parser will automatically use structured AI extraction instead of the built-in heuristic parser. Without any key, it still works completely free using section-based parsing.
