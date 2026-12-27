#!/usr/bin/env python3
"""Parse a resume file (.pdf, .docx, .md, or .txt) into data/resume.json.

Lookup order:
  1. Explicit CLI path argument: python3 scripts/parse_resume.py path/to/resume.pdf
  2. Files inside resume/ (preferring resume.* then newest supported file)
  3. Root-level resume.pdf, resume.docx, resume.md, resume.txt

Extraction strategy:
  - If GEMINI_API_KEY or OPENAI_API_KEY is set, uses structured LLM extraction
    for maximum accuracy across any resume layout.
  - Otherwise falls back to a deterministic section-based parser (zero API keys).
  - Always preserves existing metadata/fields when a section isn't found in the
    uploaded resume so nothing on the site is accidentally wiped out.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RESUME_DIR = ROOT / "resume"
OUTPUT_PATH = ROOT / "data" / "resume.json"
SUPPORTED_EXTS = (".pdf", ".docx", ".md", ".txt")
DOWNLOADABLE_EXTS = (".pdf", ".docx")

SECTION_ALIASES = {
    "summary": [
        "summary", "professional summary", "profile", "about", "about me",
        "objective", "career summary", "executive summary",
    ],
    "experience": [
        "experience", "work experience", "professional experience", "employment",
        "employment history", "career history", "work history", "roles",
    ],
    "skills": [
        "skills", "technical skills", "core skills", "competencies",
        "core competencies", "technologies", "tech stack", "tools",
        "tools & technologies", "skills & tools",
    ],
    "featuredWork": [
        "projects", "selected work", "key projects", "notable projects",
        "featured projects", "highlighted work", "selected projects",
    ],
    "education": [
        "education", "academic background", "academics", "qualifications",
    ],
    "certifications": [
        "certifications", "certificates", "licenses & certifications",
        "licenses", "credentials", "training & certifications",
    ],
    "courses": [
        "courses", "coursework", "relevant coursework", "training",
        "learning", "professional development",
    ],
    "community": [
        "community", "volunteer", "volunteering", "extracurricular",
        "leadership", "awards", "honors & awards", "achievements",
    ],
}

DATE_RANGE_RE = re.compile(
    r"((?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)\s+\d{4}|\b(?:19|20)\d{2}\b|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec))\s*[–—\-to]+\s*"
    r"((?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)\s+\d{4}|\b(?:19|20)\d{2}\b|Present|Current|Now)",
    re.IGNORECASE,
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9\-_%]+/?", re.IGNORECASE)
GITHUB_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9\-]+)(?:/|\b)", re.IGNORECASE)
BULLET_RE = re.compile(r"^\s*(?:[•●◦▪▸►\-*–—]|\d+\.)\s+(.*)$")


def find_resume_file(explicit: str | None = None) -> Path | None:
    if explicit:
        p = Path(explicit)
        if not p.is_absolute():
            p = (ROOT / p).resolve()
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
            return p
        raise FileNotFoundError(f"Resume file not found or unsupported: {explicit}")

    candidates: list[Path] = []
    if RESUME_DIR.is_dir():
        for ext in SUPPORTED_EXTS:
            canonical = RESUME_DIR / f"resume{ext}"
            if canonical.is_file():
                candidates.append(canonical)
        for p in sorted(RESUME_DIR.iterdir()):
            if (
                p.is_file()
                and p.suffix.lower() in SUPPORTED_EXTS
                and p.name.lower() != "readme.md"
                and p not in candidates
            ):
                candidates.append(p)

    for ext in SUPPORTED_EXTS:
        root_file = ROOT / f"resume{ext}"
        if root_file.is_file() and root_file not in candidates:
            candidates.append(root_file)

    return candidates[0] if candidates else None


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".md", ".txt"):
        return path.read_text(encoding="utf-8", errors="replace")

    if ext == ".docx":
        return extract_docx_text(path)

    if ext == ".pdf":
        return extract_pdf_text(path)

    raise ValueError(f"Unsupported file extension: {ext}")


def extract_docx_text(path: Path) -> str:
    """Extract paragraph text from a .docx file using only Python stdlib."""
    with zipfile.ZipFile(path) as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    lines: list[str] = []
    for para in root.findall(".//w:p", ns):
        texts = [node.text for node in para.findall(".//w:t", ns) if node.text]
        line = "".join(texts).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def extract_pdf_text(path: Path) -> str:
    """Extract text from a PDF using pypdf (or pdfplumber / pdftotext fallback)."""
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        text = "\n".join(pages).strip()
        if text:
            return text
    except ImportError:
        pass

    try:
        import pdfplumber  # type: ignore

        with pdfplumber.open(str(path)) as pdf:
            pages = [page.extract_text() or "" for page in pdf.pages]
        text = "\n".join(pages).strip()
        if text:
            return text
    except ImportError:
        pass

    raise RuntimeError(
        "Could not extract text from PDF. Install pypdf (`pip install pypdf`) "
        "or upload a .docx / .md resume."
    )


def normalize_heading(line: str) -> str:
    cleaned = re.sub(r"^#+\s*", "", line).strip()
    cleaned = re.sub(r"[:\-–—|]+$", "", cleaned).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.lower()


def match_section(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or len(stripped) > 48:
        return None
    if BULLET_RE.match(stripped):
        return None
    norm = normalize_heading(stripped)
    for key, aliases in SECTION_ALIASES.items():
        if norm in aliases:
            return key
    return None


def split_sections(text: str) -> tuple[list[str], dict[str, list[str]]]:
    header_lines: list[str] = []
    sections: dict[str, list[str]] = {}
    current: str | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        sec = match_section(line)
        if sec:
            current = sec
            sections.setdefault(current, [])
            continue
        if current is None:
            header_lines.append(line)
        else:
            sections[current].append(line)

    return header_lines, sections


def parse_experience_lines(lines: list[str]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def flush() -> None:
        if current and (current.get("title") or current.get("company")):
            if not current.get("highlights"):
                current["highlights"] = []
            entries.append(current)

    for raw_line in lines:
        line = re.sub(r"^#+\s*", "", raw_line).strip()
        if not line:
            continue
        bullet = BULLET_RE.match(line)
        if bullet:
            if current is None:
                current = {"period": "", "title": "Experience", "company": "", "highlights": []}
            current["highlights"].append(bullet.group(1).strip())
            continue

        date_match = DATE_RANGE_RE.search(line)
        if date_match:
            # Determine if this starts a new role or supplies period/company for an entry without one
            period = date_match.group(0).strip()
            remainder = (line[: date_match.start()] + line[date_match.end() :]).strip(" |·–—,-")

            if current and not current.get("period") and not current.get("highlights"):
                current["period"] = period
                if remainder and not current.get("company"):
                    current["company"] = remainder
                elif remainder and not current.get("title"):
                    current["title"] = remainder
                continue

            flush()
            title = ""
            company = ""
            if remainder:
                parts = re.split(r"\s*(?:\||—|–|@|\bat\b)\s*", remainder, maxsplit=1)
                title = parts[0].strip(" ,-|")
                if len(parts) > 1:
                    company = parts[1].strip(" ,-|")
            current = {"period": period, "title": title, "company": company, "highlights": []}
            continue

        # Non-bullet, non-date line
        if current and not current.get("company") and not current.get("highlights"):
            current["company"] = line.strip(" |·–—,-")
        elif current and not current.get("title") and not current.get("highlights"):
            current["title"] = line.strip(" |·–—,-")
        elif current and current.get("title") and current.get("company"):
            # Continuation line or unbulleted highlight
            if len(line) > 35:
                current["highlights"].append(line)
            else:
                flush()
                parts = re.split(r"\s*(?:\||—|–|@|\bat\b)\s*", line, maxsplit=1)
                current = {
                    "period": "",
                    "title": parts[0].strip(),
                    "company": parts[1].strip() if len(parts) > 1 else "",
                    "highlights": [],
                }
        else:
            flush()
            parts = re.split(r"\s*(?:\||—|–|@|\bat\b)\s*", line, maxsplit=1)
            current = {
                "period": "",
                "title": parts[0].strip(),
                "company": parts[1].strip() if len(parts) > 1 else "",
                "highlights": [],
            }

    flush()
    return [e for e in entries if e.get("title") or e.get("highlights")]


def parse_skills_lines(lines: list[str]) -> list[dict[str, str]]:
    skills: list[dict[str, str]] = []
    loose: list[str] = []
    for raw_line in lines:
        line = re.sub(r"^#+\s*", "", raw_line).strip()
        if not line:
            continue
        cleaned = BULLET_RE.sub(r"\1", line).strip()
        if ":" in cleaned:
            cat, items = cleaned.split(":", 1)
            cat = cat.strip(" *_-")
            items = items.strip()
            if cat and items and len(cat) <= 40:
                skills.append({"category": cat, "items": items})
                continue
        if cleaned:
            loose.append(cleaned)
    if loose:
        skills.append({"category": "Core skills" if not skills else "Additional", "items": ", ".join(loose)})
    return skills


def parse_projects_lines(lines: list[str]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    current: dict[str, str] | None = None

    for raw_line in lines:
        line = re.sub(r"^#+\s*", "", raw_line).strip()
        if not line:
            continue
        bullet = BULLET_RE.match(line)
        if bullet:
            text = bullet.group(1).strip()
            if current is None:
                if ":" in text:
                    t, d = text.split(":", 1)
                    items.append({"title": t.strip(" *_-"), "description": d.strip(), "stack": ""})
                else:
                    items.append({"title": text[:60], "description": text, "stack": ""})
            else:
                current["description"] = (current["description"] + " " + text).strip()
            continue

        if current:
            items.append(current)
        if "|" in line:
            parts = [p.strip() for p in line.split("|", 1)]
            current = {"title": parts[0], "description": "", "stack": parts[1]}
        elif ":" in line and len(line.split(":", 1)[0]) <= 50:
            t, d = line.split(":", 1)
            current = {"title": t.strip(" *_-"), "description": d.strip(), "stack": ""}
        else:
            current = {"title": line.strip(), "description": "", "stack": ""}

    if current:
        items.append(current)
    return [i for i in items if i.get("title")]


def parse_education_block(sections: dict[str, list[str]]) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []

    for line in sections.get("education", []):
        cleaned = BULLET_RE.sub(r"\1", line).strip()
        m = DATE_RANGE_RE.search(cleaned)
        if m:
            label = m.group(0).strip()
            value = (cleaned[: m.start()] + cleaned[m.end() :]).strip(" |·–—,-")
            if value:
                entries.append({"label": label, "value": value})
                continue
        if cleaned:
            entries.append({"label": "Education", "value": cleaned})

    certs = [BULLET_RE.sub(r"\1", l).strip() for l in sections.get("certifications", []) if l.strip()]
    if certs:
        entries.append({"label": "Certifications", "value": "; ".join(certs)})

    courses = [BULLET_RE.sub(r"\1", l).strip() for l in sections.get("courses", []) if l.strip()]
    if courses:
        entries.append({"label": "Courses", "value": ", ".join(courses)})

    community = [BULLET_RE.sub(r"\1", l).strip() for l in sections.get("community", []) if l.strip()]
    if community:
        entries.append({"label": "Community & Awards", "value": " ".join(community)})

    return entries


def heuristic_parse(text: str, existing: dict[str, Any]) -> dict[str, Any]:
    header_lines, sections = split_sections(text)
    result = json.loads(json.dumps(existing))  # deep copy

    profile = result.setdefault("profile", {})
    email_match = EMAIL_RE.search(text)
    if email_match:
        profile["email"] = email_match.group(0)

    linkedin_match = LINKEDIN_RE.search(text)
    if linkedin_match:
        url = linkedin_match.group(0)
        if not url.startswith("http"):
            url = "https://" + url
        profile["linkedin"] = url

    github_match = GITHUB_RE.search(text)
    if github_match and github_match.group(1).lower() not in ("topics", "features", "settings"):
        username = github_match.group(1)
        profile["github"] = f"https://github.com/{username}"
        profile["githubUsername"] = username

    if header_lines:
        first_line = re.sub(r"^#+\s*", "", header_lines[0]).strip()
        if 2 <= len(first_line) <= 60 and not EMAIL_RE.search(first_line):
            profile["name"] = first_line
        if len(header_lines) > 1:
            second = header_lines[1].strip()
            if (
                2 <= len(second) <= 100
                and not EMAIL_RE.search(second)
                and not LINKEDIN_RE.search(second)
                and not GITHUB_RE.search(second)
            ):
                profile["tagline"] = second

    if sections.get("summary"):
        summary = " ".join(BULLET_RE.sub(r"\1", l).strip() for l in sections["summary"]).strip()
        if summary:
            profile["summary"] = summary

    if sections.get("experience"):
        parsed_exp = parse_experience_lines(sections["experience"])
        if parsed_exp:
            result["experience"] = parsed_exp

    if sections.get("skills"):
        parsed_skills = parse_skills_lines(sections["skills"])
        if parsed_skills:
            result["skills"] = parsed_skills

    if sections.get("featuredWork"):
        parsed_proj = parse_projects_lines(sections["featuredWork"])
        if parsed_proj:
            fw = result.setdefault("featuredWork", {"heading": "Selected projects", "items": []})
            fw["items"] = parsed_proj

    parsed_edu = parse_education_block(sections)
    if parsed_edu:
        result["education"] = parsed_edu

    return result


def build_llm_prompt(resume_text: str, existing: dict[str, Any]) -> str:
    schema_hint = {
        "profile": {
            "name": "string",
            "tagline": "string (short headline)",
            "summary": "string (2-3 crisp sentences)",
            "metaDescription": "string",
            "ogTitle": "string",
            "email": "string",
            "linkedin": "string URL",
            "github": "string URL",
            "githubUsername": "string",
            "location": "string",
            "website": "string URL",
        },
        "glance": [{"label": "string", "value": "string"}],
        "experience": [
            {
                "period": "string (e.g. Dec 2025 – Present)",
                "title": "string",
                "company": "string",
                "highlights": ["string"],
            }
        ],
        "skills": [{"category": "string", "items": "string"}],
        "featuredWork": {
            "heading": "string",
            "items": [{"title": "string", "description": "string", "stack": "string"}],
        },
        "education": [{"label": "string", "value": "string"}],
    }
    return (
        "Extract the structured portfolio JSON from the resume text below. "
        "Keep ALL facts accurate and preserve anything in the existing JSON that the resume omits (like intro video, website URL, or GitHub username). "
        "Return ONLY valid JSON matching the schema—no markdown fences, no commentary.\n\n"
        f"Schema:\n{json.dumps(schema_hint, indent=2)}\n\n"
        f"Existing JSON (for defaults/missing fields):\n{json.dumps({k: existing.get(k) for k in schema_hint}, indent=2)}\n\n"
        f"Resume text:\n{resume_text}"
    )


def strip_json_fence(raw: str) -> str:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    return raw.strip()


def try_gemini_parse(resume_text: str, existing: dict[str, Any]) -> dict[str, Any] | None:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return None
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": build_llm_prompt(resume_text, existing)}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(strip_json_fence(raw_text))


def try_openai_parse(resume_text: str, existing: dict[str, Any]) -> dict[str, Any] | None:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return None
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    payload = {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "You convert resumes into clean JSON for a personal portfolio website."},
            {"role": "user", "content": build_llm_prompt(resume_text, existing)},
        ],
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw_text = data["choices"][0]["message"]["content"]
    return json.loads(strip_json_fence(raw_text))


def merge_llm_result(parsed: dict[str, Any], existing: dict[str, Any]) -> dict[str, Any]:
    merged = json.loads(json.dumps(existing))
    for key in ("profile", "glance", "experience", "skills", "featuredWork", "education"):
        val = parsed.get(key)
        if not val:
            continue
        if key == "profile" and isinstance(val, dict):
            merged.setdefault("profile", {}).update({k: v for k, v in val.items() if v})
        else:
            merged[key] = val
    return merged


def main() -> int:
    explicit = sys.argv[1] if len(sys.argv) > 1 else None
    existing: dict[str, Any] = {}
    if OUTPUT_PATH.exists():
        existing = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))

    resume_path = find_resume_file(explicit)
    if resume_path is None:
        print("No resume file found in resume/ or repo root. Keeping existing data/resume.json.")
        return 0

    print(f"Parsing resume: {resume_path.relative_to(ROOT)}")
    text = extract_text(resume_path)
    if not text.strip():
        print("Resume text is empty; keeping existing data/resume.json.", file=sys.stderr)
        return 1

    updated: dict[str, Any] | None = None
    parser_mode = "heuristic"

    for name, fn in (("gemini", try_gemini_parse), ("openai", try_openai_parse)):
        try:
            candidate = fn(text, existing)
            if candidate:
                updated = merge_llm_result(candidate, existing)
                parser_mode = f"llm:{name}"
                break
        except (urllib.error.HTTPError, urllib.error.URLError, KeyError, ValueError, TimeoutError) as exc:
            print(f"{name} parser skipped due to error: {exc}", file=sys.stderr)

    if updated is None:
        updated = heuristic_parse(text, existing)

    rel_path = resume_path.relative_to(ROOT).as_posix()
    updated["meta"] = {
        "sourceFile": rel_path,
        "resumeUrl": rel_path if resume_path.suffix.lower() in DOWNLOADABLE_EXTS else None,
        "parserMode": parser_mode,
        "lastUpdated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Updated {OUTPUT_PATH.relative_to(ROOT)} using {parser_mode} parser.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
