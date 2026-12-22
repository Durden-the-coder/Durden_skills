#!/usr/bin/env python
"""Prepare hybrid TXT + key-page visual artifacts for NSFC grant review (v1.0.0).

Backends (automatic cascade):
  1. PyMuPDF (fitz): best Chinese reading order, empty-password unlock, key-page PNG export.
  2. pdfplumber: fallback text extraction.
  3. pypdf / PyPDF2: pure-Python fallback text extraction (no PNG export).

All scripts are Windows UTF-8 safe and keep pure stdlib + optional PDF backends.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


WORKFLOW_VERSION = "1.0.0"

BLOCKED_DOT_DIRS = {".codex", ".claude", ".agents", ".gemini", ".cursor", ".windsurf"}
SYSTEM_ROOT_PREFIXES_POSIX = ("/etc", "/usr", "/bin", "/sbin", "/system", "/library/system")

PAGE_RE = re.compile(r"^===== PAGE (\d+) =====$")
TOC_LINE_RE = re.compile(r"(?:\.{3,}|…{2,}|·{3,})\s*\d+\s*$")
INLINE_REF_RE = re.compile(r"^(?:详见|参见|请参见|将在|见|如图|如表)")
FIGURE_CAPTION_RE = re.compile(r"(?:图\s*\d+|Fig\.?\s*\d+|技术路线|研究框架|机制示意图|模式图|流程图)")

# Anchored section patterns supporting both 2026+ and legacy (<=2025) NSFC outlines.
HEADING_PATTERNS_2026 = {
    "chinese_abstract": (
        r"^\s*中\s*文\s*摘\s*要\s*[:：]?\s*$",
        r"^\s*摘\s*要\s*[:：]?\s*$",
    ),
    "project_rationale": (
        r"^\s*[（(]\s*一\s*[）)]\s*立\s*项\s*依\s*据(?!.*与\s*研\s*究\s*内\s*容)",
        r"^\s*一\s*[、.．]\s*立\s*项\s*依\s*据(?!.*与\s*研\s*究\s*内\s*容)",
    ),
    "research_content": (
        r"^\s*[（(]\s*二\s*[）)]\s*研\s*究\s*内\s*容",
        r"^\s*二\s*[、.．]\s*研\s*究\s*内\s*容",
    ),
    "research_basis": (
        r"^\s*[（(]\s*三\s*[）)]\s*研\s*究\s*基\s*础",
        r"^\s*三\s*[、.．]\s*研\s*究\s*基\s*础",
    ),
}

HEADING_PATTERNS_LEGACY = {
    "project_rationale": (
        r"^\s*[（(]\s*一\s*[）)]\s*立\s*项\s*依\s*据\s*与\s*研\s*究\s*内\s*容",
        r"^\s*一\s*[、.．]\s*立\s*项\s*依\s*据\s*与\s*研\s*究\s*内\s*容",
    ),
    "research_content": (
        r"^\s*2\s*[.．、]\s*项\s*目\s*的\s*研\s*究\s*内\s*容",
        r"^\s*2\s*[.．、]\s*研\s*究\s*内\s*容",
    ),
    "research_basis": (
        r"^\s*[（(]\s*二\s*[）)]\s*研\s*究\s*基\s*础\s*与\s*工\s*作\s*条\s*件",
        r"^\s*二\s*[、.．]\s*研\s*究\s*基\s*础\s*与\s*工\s*作\s*条\s*件",
    ),
}

EXTRA_HEADING_PATTERNS = {
    "ongoing_projects": (
        r"^\s*(?:\d+\s*[.．、]\s*)?正\s*在\s*承\s*担\s*的\s*与\s*本\s*项\s*目\s*相\s*关",
    ),
    "completed_nsfc_projects": (
        r"^\s*(?:\d+\s*[.．、]\s*)?完\s*成\s*国\s*家\s*自\s*然\s*科\s*学\s*基\s*金\s*项\s*目\s*情\s*况",
    ),
    "other_notes": (
        r"^\s*[（(]\s*[三四五]\s*[）)]\s*其\s*他\s*需\s*要\s*说\s*明\s*的\s*情\s*况",
    ),
    "representative_papers": (
        r"^\s*(?:\d+\s*[.．、]\s*)?代\s*表\s*性\s*(?:论\s*著|成\s*果)|^\s*代\s*表\s*作",
    ),
    "cv_or_attachments": (
        r"^\s*(?:主\s*要\s*参\s*与\s*者\s*简\s*历|申\s*请\s*人\s*简\s*历|附\s*件\s*清\s*单|附\s*件\s*材\s*料|个\s*人\s*简\s*历)\s*$",
    ),
}

SKIP_PAGE_FOR_FIGURES_RE = re.compile(
    r"(?:签字盖章|依托单位意见|国家自然科学基金委员会|申报声明|个人简历|附件清单)"
)


def safe_print(text: str, stream: Any = None) -> None:
    target = stream if stream is not None else sys.stdout
    try:
        print(text, file=target)
    except UnicodeEncodeError:
        enc = getattr(target, "encoding", None) or "ascii"
        print(text.encode(enc, errors="replace").decode(enc, errors="replace"), file=target)


def is_blocked_workdir(path: Path) -> bool:
    resolved = path.resolve()
    parts_lower = {p.lower() for p in resolved.parts}
    if parts_lower & BLOCKED_DOT_DIRS:
        return True

    # Windows system roots (prefix match, never substring match on normal paths like D:\Projects\Windows\).
    resolved_str = str(resolved).lower().replace("/", "\\").rstrip("\\")
    if os.name == "nt" or re.match(r"^[a-z]:\\", resolved_str):
        win_roots = [
            os.environ.get("WINDIR", r"C:\Windows"),
            os.environ.get("SystemRoot", r"C:\Windows"),
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            r"C:\Windows",
            r"C:\Program Files",
            r"C:\Program Files (x86)",
        ]
        for root in win_roots:
            root_norm = str(root).lower().replace("/", "\\").rstrip("\\")
            if root_norm and (resolved_str == root_norm or resolved_str.startswith(root_norm + "\\")):
                return True
        # Block AppData except the standard Windows temp directory (AppData\Local\Temp).
        if re.match(r"^[a-z]:\\users\\[^\\]+\\appdata(?:\\|$)", resolved_str):
            if not re.match(r"^[a-z]:\\users\\[^\\]+\\appdata\\local\\temp(?:\\|$)", resolved_str):
                return True
    else:
        posix_norm = resolved.as_posix().lower()
        for prefix in SYSTEM_ROOT_PREFIXES_POSIX:
            if posix_norm == prefix or posix_norm.startswith(prefix + "/"):
                return True
    return False


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_json(path: Path, payload: dict[str, Any]) -> None:
    write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _try_import_fitz():
    try:
        import fitz  # type: ignore

        return fitz
    except Exception:
        return None


def _try_import_pdfplumber():
    try:
        import pdfplumber  # type: ignore

        return pdfplumber
    except Exception:
        return None


def try_import_pdf_reader():
    try:
        from pypdf import PdfReader  # type: ignore

        return PdfReader, "pypdf"
    except Exception:
        pass
    try:
        from PyPDF2 import PdfReader  # type: ignore

        return PdfReader, "PyPDF2"
    except Exception:
        return None, None


def _is_dependency_error(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    return "dependencyerror" in name or "cryptography" in msg or "pycryptodome" in msg


def _is_real_content_ok(real_non_ws: int, page_count: int, page_error_count: int) -> str:
    if page_count > 0 and page_error_count >= page_count:
        return "PDF_EXTRACTION_ALL_PAGES_FAILED"
    if real_non_ws >= max(500, page_count * 50):
        return "OK"
    return "LOW_TEXT_POSSIBLE_OCR_NEEDED"


def _extract_with_fitz(
    pdf_path: Path,
    password: str | None,
    figures_dir: Path | None,
    text_only: bool,
    max_figure_pages: int,
    dpi: int,
) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    fitz = _try_import_fitz()
    if fitz is None:
        raise ImportError("fitz not available")

    try:
        doc = fitz.open(str(pdf_path))
    except Exception as exc:
        return "", {"status": "PDF_OPEN_ERROR", "message": str(exc), "backend": "fitz"}, []

    encrypted = bool(doc.needs_pass)
    if encrypted:
        try:
            unlocked = bool(doc.authenticate(""))
            if not unlocked:
                if not password:
                    doc.close()
                    return "", {
                        "status": "ENCRYPTED_PDF",
                        "message": "PDF requires a non-empty user password.",
                        "backend": "fitz",
                    }, []
                unlocked = bool(doc.authenticate(password))
                if not unlocked:
                    doc.close()
                    return "", {
                        "status": "ENCRYPTED_PDF_PASSWORD_FAILED",
                        "message": "Password did not decrypt the PDF.",
                        "backend": "fitz",
                    }, []
        except Exception as exc:
            doc.close()
            return "", {"status": "ENCRYPTED_PDF_PASSWORD_ERROR", "message": str(exc), "backend": "fitz"}, []

    pages_out: list[str] = []
    real_non_ws = 0
    page_error_count = 0
    empty_page_count = 0
    page_count = len(doc)
    candidate_pages: list[tuple[int, int, str]] = []

    for idx in range(1, page_count + 1):
        try:
            page = doc[idx - 1]
            page_text = page.get_text("text", sort=True) or ""
            stripped = page_text.strip()
            real_non_ws += sum(1 for ch in stripped if not ch.isspace())
            if not stripped:
                empty_page_count += 1

            # Score pages for multimodal key-page export (skip cover/signatures/CV).
            if not text_only and idx >= 2 and not SKIP_PAGE_FOR_FIGURES_RE.search(stripped[:400]):
                img_count = len(page.get_images(full=False))
                drawing_count = len(page.get_drawings())
                cap_hits = len(FIGURE_CAPTION_RE.findall(stripped))
                score = img_count * 4 + (3 if drawing_count >= 25 else 0) + cap_hits * 3
                if score >= 4:
                    reason = f"images={img_count}, drawings={drawing_count}, caption_hits={cap_hits}"
                    candidate_pages.append((score, idx, reason))
        except Exception as exc:
            page_error_count += 1
            stripped = f"[PAGE {idx} EXTRACTION ERROR: {exc}]"
        pages_out.append(f"\n\n===== PAGE {idx} =====\n{stripped}\n")

    exported: list[dict[str, Any]] = []
    if not text_only and figures_dir is not None and candidate_pages:
        figures_dir.mkdir(parents=True, exist_ok=True)
        # Keep highest-scoring pages up to limit, then order by page number.
        selected = sorted(
            sorted(candidate_pages, key=lambda t: (-t[0], t[1]))[: max(0, max_figure_pages)],
            key=lambda t: t[1],
        )
        zoom = max(72, dpi) / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        for score, page_no, reason in selected:
            try:
                pix = doc[page_no - 1].get_pixmap(matrix=matrix, alpha=False)
                out_png = figures_dir / f"page_{page_no:02d}.png"
                pix.save(str(out_png))
                exported.append(
                    {
                        "page": page_no,
                        "path": str(out_png),
                        "score": score,
                        "reason": reason,
                        "dpi": dpi,
                    }
                )
            except Exception as exc:
                exported.append(
                    {
                        "page": page_no,
                        "path": None,
                        "score": score,
                        "reason": reason,
                        "error": str(exc),
                    }
                )

    doc.close()
    full_text = "".join(pages_out).strip() + "\n"
    status = _is_real_content_ok(real_non_ws, page_count, page_error_count)
    return full_text, {
        "status": status,
        "backend": "fitz",
        "pages": page_count,
        "non_whitespace_chars": real_non_ws,
        "page_error_count": page_error_count,
        "empty_page_count": empty_page_count,
        "encrypted": encrypted,
    }, exported


def _extract_with_pdfplumber(pdf_path: Path, password: str | None) -> tuple[str, dict[str, Any]]:
    pdfplumber = _try_import_pdfplumber()
    if pdfplumber is None:
        raise ImportError("pdfplumber not available")

    encrypted = False
    open_kwargs: dict[str, Any] = {}
    if password:
        open_kwargs["password"] = password
    try:
        pdf = pdfplumber.open(str(pdf_path), **open_kwargs)
    except Exception as exc:
        msg = str(exc).lower()
        if "password" in msg or "encrypt" in msg:
            try:
                pdf = pdfplumber.open(str(pdf_path), password="")
                encrypted = True
            except Exception:
                return "", {
                    "status": "ENCRYPTED_PDF" if not password else "ENCRYPTED_PDF_PASSWORD_FAILED",
                    "message": str(exc),
                    "backend": "pdfplumber",
                }
        else:
            return "", {"status": "PDF_OPEN_ERROR", "message": str(exc), "backend": "pdfplumber"}

    pages_out: list[str] = []
    real_non_ws = 0
    page_error_count = 0
    empty_page_count = 0
    try:
        page_count = len(pdf.pages)
        for idx, page in enumerate(pdf.pages, start=1):
            try:
                stripped = (page.extract_text() or "").strip()
                real_non_ws += sum(1 for ch in stripped if not ch.isspace())
                if not stripped:
                    empty_page_count += 1
            except Exception as exc:
                page_error_count += 1
                stripped = f"[PAGE {idx} EXTRACTION ERROR: {exc}]"
            pages_out.append(f"\n\n===== PAGE {idx} =====\n{stripped}\n")
    finally:
        pdf.close()

    full_text = "".join(pages_out).strip() + "\n"
    status = _is_real_content_ok(real_non_ws, page_count, page_error_count)
    return full_text, {
        "status": status,
        "backend": "pdfplumber",
        "pages": page_count,
        "non_whitespace_chars": real_non_ws,
        "page_error_count": page_error_count,
        "empty_page_count": empty_page_count,
        "encrypted": encrypted,
    }


def _extract_with_pypdf(pdf_path: Path, password: str | None) -> tuple[str, dict[str, Any]]:
    PdfReader, backend = try_import_pdf_reader()
    if PdfReader is None:
        return "", {
            "status": "DEPENDENCY_MISSING",
            "message": "Install pymupdf/pdfplumber/pypdf or provide an exported TXT file.",
        }

    try:
        reader = PdfReader(str(pdf_path))
    except Exception as exc:
        if _is_dependency_error(exc):
            return "", {
                "status": "CRYPTOGRAPHY_DEPENDENCY_MISSING",
                "message": "Install cryptography (for AES-encrypted PDFs) or pymupdf.",
                "backend": backend,
            }
        return "", {"status": "PDF_OPEN_ERROR", "message": str(exc), "backend": backend}

    encrypted = bool(getattr(reader, "is_encrypted", False))
    if encrypted:
        try:
            # Always try empty user password first (common on NSFC ISIS owner-protected PDFs).
            unlocked = reader.decrypt("") if not password else 0
            if unlocked == 0:
                if not password:
                    return "", {
                        "status": "ENCRYPTED_PDF",
                        "message": "PDF is encrypted with a non-empty user password. Provide password, decrypted PDF, TXT, or OCR text.",
                        "backend": backend,
                    }
                result = reader.decrypt(password)
                if result == 0:
                    return "", {
                        "status": "ENCRYPTED_PDF_PASSWORD_FAILED",
                        "message": "Password did not decrypt the PDF. Ask the user for another format.",
                        "backend": backend,
                    }
        except Exception as exc:
            if _is_dependency_error(exc):
                return "", {
                    "status": "CRYPTOGRAPHY_DEPENDENCY_MISSING",
                    "message": "PDF uses encryption requiring 'cryptography' package (or use pymupdf backend).",
                    "backend": backend,
                }
            return "", {
                "status": "ENCRYPTED_PDF_PASSWORD_ERROR",
                "message": str(exc),
                "backend": backend,
            }

    pages_out: list[str] = []
    real_non_ws = 0
    page_error_count = 0
    empty_page_count = 0
    page_count = len(reader.pages)
    for idx, page in enumerate(reader.pages, start=1):
        try:
            page_text = page.extract_text() or ""
            stripped = page_text.strip()
            real_non_ws += sum(1 for ch in stripped if not ch.isspace())
            if not stripped:
                empty_page_count += 1
        except Exception as exc:
            page_error_count += 1
            stripped = f"[PAGE {idx} EXTRACTION ERROR: {exc}]"
        pages_out.append(f"\n\n===== PAGE {idx} =====\n{stripped}\n")

    full_text = "".join(pages_out).strip() + "\n"
    status = _is_real_content_ok(real_non_ws, page_count, page_error_count)
    return full_text, {
        "status": status,
        "backend": backend,
        "pages": page_count,
        "non_whitespace_chars": real_non_ws,
        "page_error_count": page_error_count,
        "empty_page_count": empty_page_count,
        "encrypted": encrypted,
    }


def extract_pdf_text(
    pdf_path: Path,
    password: str | None,
    figures_dir: Path | None = None,
    text_only: bool = False,
    max_figure_pages: int = 8,
    dpi: int = 160,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    manifest: dict[str, Any] = {
        "workflow_version": WORKFLOW_VERSION,
        "mode": "text_only" if text_only else "multimodal_key_pages",
        "backend": None,
        "figures_exported": [],
        "note": "",
    }
    if _try_import_fitz() is not None:
        text, meta, exported = _extract_with_fitz(pdf_path, password, figures_dir, text_only, max_figure_pages, dpi)
        manifest["backend"] = meta.get("backend")
        manifest["figures_exported"] = exported
        if text_only:
            manifest["note"] = "Figure export skipped (--text-only)."
        elif not exported:
            manifest["note"] = "No high-priority figure/diagram pages detected."
        return text, meta, manifest

    if _try_import_pdfplumber() is not None:
        text, meta = _extract_with_pdfplumber(pdf_path, password)
        manifest["backend"] = meta.get("backend")
        manifest["mode"] = "text_only"
        manifest["note"] = "Install PyMuPDF (pymupdf/fitz) to enable automatic key-page PNG export."
        return text, meta, manifest

    text, meta = _extract_with_pypdf(pdf_path, password)
    manifest["backend"] = meta.get("backend")
    manifest["mode"] = "text_only"
    manifest["note"] = (
        "Figure export skipped (--text-only)."
        if text_only
        else "pypdf/PyPDF2 backend active; install PyMuPDF (pymupdf/fitz) for automatic key-page PNG export."
    )
    return text, meta, manifest


def read_txt_with_fallback(path: Path) -> tuple[str, str, int]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            text = raw.decode(enc)
            return text, enc, text.count("\ufffd")
        except UnicodeDecodeError:
            continue
    text = raw.decode("utf-8", errors="replace")
    return text, "utf-8-replace", text.count("\ufffd")


def normalize_line(line: str) -> str:
    line = line.replace("\u00a0", " ").replace("\u3000", " ")
    return re.sub(r"\s+", "", line).strip()


def split_pages(full_text: str) -> list[tuple[int, list[str]]]:
    pages: list[tuple[int, list[str]]] = []
    current_page = 0
    current_lines: list[str] = []
    for raw_line in full_text.splitlines():
        match = PAGE_RE.match(raw_line)
        if match:
            if current_page:
                pages.append((current_page, current_lines))
            current_page = int(match.group(1))
            current_lines = []
            continue
        if current_page:
            current_lines.append(raw_line.rstrip())
    if current_page:
        pages.append((current_page, current_lines))
    if not pages:
        pages.append((1, [line.rstrip() for line in full_text.splitlines()]))
    return pages


def page_char_offset(full_text: str, page_no: int, line_text: str) -> int:
    page_marker = f"===== PAGE {page_no} ====="
    page_pos = full_text.find(page_marker)
    if page_pos < 0:
        return max(0, full_text.find(line_text))
    pos = full_text.find(line_text, page_pos)
    return pos if pos >= 0 else page_pos


def page_for_pos(full_text: str, pos: int) -> int:
    page_no = 0
    for match in re.finditer(r"^===== PAGE (\d+) =====$", full_text, flags=re.MULTILINE):
        if match.start() > pos:
            break
        page_no = int(match.group(1))
    return page_no or 1


def line_around_pos(full_text: str, pos: int) -> str:
    line_start = full_text.rfind("\n", 0, pos) + 1
    line_end = full_text.find("\n", pos)
    if line_end < 0:
        line_end = len(full_text)
    line = " ".join(full_text[line_start:line_end].split())
    return line if line else " ".join(full_text[pos : pos + 80].split())


def find_heading_by_regex(
    full_text: str,
    patterns: tuple[str, ...],
    start_pos: int = 0,
    end_pos: int | None = None,
) -> tuple[int, int, str] | None:
    search_slice = full_text[start_pos:end_pos]
    candidates: list[tuple[int, str]] = []
    for pattern in patterns:
        for match in re.finditer(pattern, search_slice, flags=re.IGNORECASE | re.MULTILINE):
            abs_pos = start_pos + match.start()
            line = line_around_pos(full_text, abs_pos)
            # Skip TOC entries and inline cross-references.
            if TOC_LINE_RE.search(line):
                continue
            if INLINE_REF_RE.search(line):
                continue
            if len(line) > 120:
                continue
            candidates.append((abs_pos, line))
    if not candidates:
        return None
    best_pos, best_line = min(candidates, key=lambda item: item[0])
    return page_for_pos(full_text, best_pos), best_pos, best_line


def find_title(pages: list[tuple[int, list[str]]], full_text: str) -> tuple[int, int, str] | None:
    # Restrict title detection to the first 3 pages so funded-project tables later don't hijack it.
    title_label_re = re.compile(r"^\s*项\s*目\s*名\s*称\s*([:：])?\s*(.*)$")
    for page_no, lines in pages:
        if page_no > 3:
            break
        for i, line in enumerate(lines):
            m = title_label_re.match(line.replace("\u3000", " "))
            if not m:
                continue
            inline_val = m.group(2).strip()
            if inline_val:
                pos = page_char_offset(full_text, page_no, line)
                return page_no, pos, f"项目名称：{inline_val}"
            # Table layout: value on the next non-empty line.
            for nxt in lines[i + 1 :]:
                if normalize_line(nxt):
                    pos = page_char_offset(full_text, page_no, nxt)
                    return page_no, pos, f"项目名称：{' '.join(nxt.split())}"
            pos = page_char_offset(full_text, page_no, line)
            return page_no, pos, " ".join(line.split())

    skip_candidates = (
        "申请代码",
        "受理部门",
        "国家自然科学基金",
        "项目申请书",
        "基本信息",
        "报告正文",
    )
    for page_no, lines in pages:
        if page_no > 3:
            break
        for line in lines:
            compact = normalize_line(line)
            if not compact or any(s in compact for s in skip_candidates):
                continue
            pos = page_char_offset(full_text, page_no, line)
            return page_no, pos, " ".join(line.split())
    return None


def analyze_sections(full_text: str) -> dict[str, Any]:
    pages = split_pages(full_text)
    title = find_title(pages, full_text)

    # First locate completed_nsfc_projects so we never confuse its 500-char summary with proposal abstract.
    completed_nsfc = find_heading_by_regex(full_text, EXTRA_HEADING_PATTERNS["completed_nsfc_projects"])
    abstract_end_bound = completed_nsfc[1] if completed_nsfc else None

    abstract = find_heading_by_regex(
        full_text,
        HEADING_PATTERNS_2026["chinese_abstract"],
        start_pos=0,
        end_pos=abstract_end_bound,
    )
    # Guard against matching inside completed project notes ("研究工作总结摘要（限500字）").
    if abstract is not None and "研究工作总结摘要" in abstract[2]:
        abstract = None

    # Detect 2026+ vs legacy <=2025 outline.
    rationale_2026 = find_heading_by_regex(full_text, HEADING_PATTERNS_2026["project_rationale"])
    rationale_legacy = find_heading_by_regex(full_text, HEADING_PATTERNS_LEGACY["project_rationale"])

    if rationale_2026 is not None and (rationale_legacy is None or rationale_2026[1] <= rationale_legacy[1]):
        outline_era = "2026+"
        project_rationale = rationale_2026
        research_content = find_heading_by_regex(
            full_text,
            HEADING_PATTERNS_2026["research_content"],
            start_pos=project_rationale[1] + 1,
        )
        basis_start = (
            research_content[1] + 1
            if research_content is not None
            else project_rationale[1] + 1
        )
        research_basis = find_heading_by_regex(
            full_text,
            HEADING_PATTERNS_2026["research_basis"],
            start_pos=basis_start,
        )
    elif rationale_legacy is not None:
        outline_era = "legacy_pre2026"
        project_rationale = rationale_legacy
        research_content = find_heading_by_regex(
            full_text,
            HEADING_PATTERNS_LEGACY["research_content"],
            start_pos=project_rationale[1] + 1,
        )
        basis_start = (
            research_content[1] + 1
            if research_content is not None
            else project_rationale[1] + 1
        )
        research_basis = find_heading_by_regex(
            full_text,
            HEADING_PATTERNS_LEGACY["research_basis"],
            start_pos=basis_start,
        )
    else:
        outline_era = "unknown"
        project_rationale = None
        research_content = find_heading_by_regex(full_text, HEADING_PATTERNS_2026["research_content"])
        basis_start = research_content[1] + 1 if research_content is not None else 0
        research_basis = find_heading_by_regex(
            full_text,
            HEADING_PATTERNS_2026["research_basis"],
            start_pos=basis_start,
        )

    ongoing_projects = find_heading_by_regex(full_text, EXTRA_HEADING_PATTERNS["ongoing_projects"])
    other_notes = find_heading_by_regex(full_text, EXTRA_HEADING_PATTERNS["other_notes"])
    rep_papers = find_heading_by_regex(full_text, EXTRA_HEADING_PATTERNS["representative_papers"])
    cv_start = (research_basis[1] + 1) if research_basis else 0
    cv_or_attachments = find_heading_by_regex(full_text, EXTRA_HEADING_PATTERNS["cv_or_attachments"], start_pos=cv_start)

    total_pages = pages[-1][0] if pages else 1
    estimated_body_pages: int | None = None
    body_pages_over_30: bool | None = None
    if project_rationale is not None:
        body_start_page = project_rationale[0]
        if cv_or_attachments is not None and cv_or_attachments[0] >= body_start_page:
            body_end_page = max(body_start_page, cv_or_attachments[0] - 1)
        else:
            body_end_page = total_pages
        estimated_body_pages = max(1, body_end_page - body_start_page + 1)
        body_pages_over_30 = estimated_body_pages > 30

    return {
        "outline_era": outline_era,
        "estimated_body_pages": estimated_body_pages,
        "body_pages_over_30": body_pages_over_30,
        "sections": {
            "title": title,
            "chinese_abstract": abstract,
            "project_rationale": project_rationale,
            "research_content": research_content,
            "research_basis": research_basis,
            "ongoing_projects": ongoing_projects,
            "completed_nsfc_projects": completed_nsfc,
            "other_notes": other_notes,
            "representative_papers": rep_papers,
            "cv_or_attachments": cv_or_attachments,
        },
    }


def format_section(name: str, found: tuple[int, int, str] | None) -> str:
    if found is None:
        return f"{name}: not found"
    page_no, pos, snippet = found
    return f"{name}: page {page_no}, char {pos}\n  {snippet}"


def make_section_index(full_text: str, analysis: dict[str, Any] | None = None) -> str:
    info = analysis if analysis is not None else analyze_sections(full_text)
    secs = info["sections"]
    lines = [
        f"outline_era: {info['outline_era']}",
        f"estimated_body_pages: {info['estimated_body_pages']}",
        f"body_pages_over_30: {info['body_pages_over_30']}",
        "",
    ]
    for key in (
        "title",
        "chinese_abstract",
        "project_rationale",
        "research_content",
        "research_basis",
        "ongoing_projects",
        "completed_nsfc_projects",
        "other_notes",
        "representative_papers",
        "cv_or_attachments",
    ):
        lines.append(format_section(key, secs[key]))
    lines.extend(
        [
            "",
            "notes:",
            "- Under 2026+ reforms, fixed subheadings under Section II (研究内容) were removed; do not penalize custom outlines.",
            "- Body length target is <= 30 pages (estimated_body_pages is approximate and excludes CV/attachments if indexed).",
            "- Check extracted/figure_manifest.json for exported key-page PNGs.",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def initial_cache_template(source_name: str, outline_era: str) -> str:
    return f"""NSFC GENERAL PROGRAM REVIEW CACHE (v{WORKFLOW_VERSION})

SOURCE
{source_name}
outline_era: {outline_era}

BASIC INFORMATION
Title:
Field:
Research attribute: free_exploration / goal_oriented / unclear
Duration:
Collaborators:

RESEARCH ATTRIBUTE MATCH
Applicant-selected attribute: free_exploration / goal_oriented / unclear
Workflow-inferred attribute: free_exploration / goal_oriented / unclear
Mismatch level: None / Mild / Moderate / Severe
Evidence chain:

CORE SCIENTIFIC QUESTION

CENTRAL HYPOTHESIS OR MAIN LOGIC

SIGNIFICANCE CLAIMS

RESEARCH OBJECTIVES AND CONTENT

CLAIMED INNOVATION

TECHNICAL ROUTE

PRELIMINARY BASIS AND FEASIBILITY

RISKS AND ALTERNATIVES

APPLICANT/TEAM FIT & REPRESENTATIVE PAPERS (personal contribution)

RELATED PROJECT OVERLAP OR CONTINUITY

KEY LITERATURE CLAIMS TO VERIFY

CANDIDATE MAJOR CONCERNS

CANDIDATE MINOR CONCERNS
"""


def review_record_template(proposal_name: str, proposal_id: str, analysis: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": WORKFLOW_VERSION,
        "workflow_version": WORKFLOW_VERSION,
        "proposal_id": proposal_id,
        "proposal_title": "To be completed",
        "source_file": proposal_name,
        "outline_era": analysis.get("outline_era", "unknown"),
        "estimated_body_pages": analysis.get("estimated_body_pages"),
        "body_pages_over_30": analysis.get("body_pages_over_30"),
        "compliance_mode": "applicant_pre_review",
        "research_attribute": {
            "applicant_selected": "unclear",
            "workflow_inferred": "unclear",
            "mismatch_level": "None",
            "evidence_chain": "To be completed",
        },
        "ethics_gate": {
            "status": "PASS",
            "human_checks_needed": [],
            "aigc_disclosure_note": "To be completed",
        },
        "rubric_used": "free_exploration",
        "dimension_scores": [],
        "cap_triggers": [],
        "kill_mode": {
            "decision_level_defects": [],
            "structural_flaws": [],
            "fixable_weaknesses": [],
            "strict_internal_recommendation": "To be completed",
        },
        "visual_audit": {
            "mode": "text_only",
            "pages_audited": [],
            "key_findings": [],
            "manual_visual_checks_remaining": [],
        },
        "literature_audit": {
            "search_channels": [],
            "source_cards_path": "review/verified_source_cards.jsonl",
            "verified_citation_count": 0,
            "retracted_or_erratum_flagged": 0,
            "novelty_verdict": "To be completed",
        },
        "evidence_ledger": [],
        "review_sections": {
            "overall_assessment": "To be completed",
            "main_strengths": ["To be completed"],
            "innovation_assessment": "To be completed",
            "major_concerns": [],
            "minor_concerns": [],
            "feasibility_and_risk": "To be completed",
            "funding_recommendation_rationale": "To be completed",
            "manual_review_reminder": ["To be completed"],
        },
        "submitted_form_sections": {
            "comprehensive_evaluation_basis": "To be completed",
            "funding_opinion_basis": "To be completed",
            "scientific_evaluation_description": "To be completed",
            "specific_comment_1": "To be completed",
            "specific_comment_2": "To be completed",
            "specific_comment_3": "To be completed",
        },
        "provenance": {
            "runtime_harness": "unknown",
            "execution_topology": "parallel_subagents",
            "stages": {
                "prep": "completed",
                "fact_visual": "pending",
                "critique": "pending",
                "literature": "pending",
                "red_team": "pending",
                "synthesis": "pending",
                "validation": "pending",
                "render": "pending",
            },
            "generated_at": datetime.now().isoformat(timespec="seconds"),
        },
    }


def report_text(proposal: Path, workdir: Path, metadata: dict[str, Any], outputs: list[Path]) -> str:
    lines = [
        f"NSFC PDF/TXT EXTRACTION REPORT (v{WORKFLOW_VERSION})",
        f"Timestamp: {datetime.now().isoformat(timespec='seconds')}",
        f"Proposal: {proposal}",
        f"Workdir: {workdir}",
        "",
        "STATUS",
        str(metadata.get("status", "UNKNOWN")),
        "",
        "DETAILS",
    ]
    for key, value in metadata.items():
        lines.append(f"{key}: {value}")
    lines.extend(["", "OUTPUTS"])
    lines.extend(str(p) for p in outputs)
    return "\n".join(lines) + "\n"


def safe_stem(name: str) -> str:
    stem = Path(name).stem.strip()
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", stem)
    stem = re.sub(r"\s+", "_", stem)
    return stem[:80] or "proposal"


def default_workdir_for(proposal: Path) -> Path:
    folder_name = f"nsfc-review-{safe_stem(proposal.name)}"
    parent = proposal.parent
    grandparent = parent.parent
    home = Path.home().resolve()
    # Avoid writing directly into a drive root or directly into user's home directory.
    if grandparent == parent or grandparent.resolve() == home:
        return parent / folder_name
    return grandparent / folder_name


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extract NSFC proposal PDF/TXT into review artifacts (v1.0.0).")
    parser.add_argument("--proposal", required=True, help="Path to proposal PDF or TXT.")
    parser.add_argument("--workdir", default=None, help="Output review workflow directory.")
    parser.add_argument("--password", default=None, help="Optional PDF user password.")
    parser.add_argument("--copy-input", action="store_true", help="Copy input file into workdir/input.")
    parser.add_argument("--init-review-files", action="store_true", help="Initialize cache and JSON template.")
    parser.add_argument("--text-only", action="store_true", help="Skip key-page PNG export.")
    parser.add_argument("--max-figure-pages", type=int, default=8, help="Max key figure/diagram pages to export.")
    parser.add_argument("--dpi", type=int, default=160, help="DPI for exported PNG figure pages.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    proposal = Path(args.proposal).expanduser().resolve()
    workdir = Path(args.workdir).expanduser().resolve() if args.workdir else default_workdir_for(proposal).resolve()

    if not proposal.exists():
        safe_print(f"Proposal not found: {proposal}", stream=sys.stderr)
        return 2
    if is_blocked_workdir(workdir):
        safe_print(f"Refusing to write to blocked/system-like workdir: {workdir}", stream=sys.stderr)
        return 3

    extracted = workdir / "extracted"
    review = workdir / "review"
    figures_dir = extracted / "figures"
    extracted.mkdir(parents=True, exist_ok=True)
    review.mkdir(parents=True, exist_ok=True)

    outputs: list[Path] = []
    suffix = proposal.suffix.lower()
    metadata: dict[str, Any] = {}
    figure_manifest: dict[str, Any] = {
        "workflow_version": WORKFLOW_VERSION,
        "mode": "text_only",
        "backend": None,
        "figures_exported": [],
        "note": "",
    }
    analysis: dict[str, Any] = {
        "outline_era": "unknown",
        "estimated_body_pages": None,
        "body_pages_over_30": None,
        "sections": {},
    }

    if suffix == ".pdf":
        full_text, metadata, figure_manifest = extract_pdf_text(
            proposal,
            args.password,
            figures_dir=figures_dir,
            text_only=args.text_only,
            max_figure_pages=args.max_figure_pages,
            dpi=args.dpi,
        )
        status = str(metadata.get("status", ""))
        if status.startswith("ENCRYPTED_PDF"):
            action_path = extracted / "ACTION_REQUIRED_encrypted_pdf.txt"
            write_text(
                action_path,
                "The proposal PDF requires a user password.\n"
                "Provide: (1) password, (2) decrypted PDF, (3) exported TXT, or (4) OCR text.\n",
            )
            outputs.append(action_path)
        elif status in {"DEPENDENCY_MISSING", "CRYPTOGRAPHY_DEPENDENCY_MISSING"}:
            action_path = extracted / "ACTION_REQUIRED_pdf_dependency_or_txt.txt"
            write_text(
                action_path,
                f"PDF extraction blocked: {status}.\n"
                f"Detail: {metadata.get('message', '')}\n"
                "Install pymupdf (or cryptography for AES-encrypted PDFs) or supply exported TXT.\n",
            )
            outputs.append(action_path)
        elif status in {"LOW_TEXT_POSSIBLE_OCR_NEEDED", "PDF_EXTRACTION_ALL_PAGES_FAILED"}:
            action_path = extracted / "ACTION_REQUIRED_ocr_needed.txt"
            write_text(
                action_path,
                f"Extraction returned {status} (non_whitespace_chars={metadata.get('non_whitespace_chars', 0)}, "
                f"page_error_count={metadata.get('page_error_count', 0)}).\n"
                "This PDF may be scanned/image-only or corrupted. Run OCR or provide exported TXT before reviewing.\n",
            )
            outputs.append(action_path)
            if status == "LOW_TEXT_POSSIBLE_OCR_NEEDED" and full_text.strip():
                full_path = extracted / "00_full_text.txt"
                index_path = extracted / "01_section_index.txt"
                analysis = analyze_sections(full_text)
                write_text(full_path, full_text)
                write_text(index_path, make_section_index(full_text, analysis))
                outputs.extend([full_path, index_path])
        elif status.startswith("OK"):
            full_path = extracted / "00_full_text.txt"
            index_path = extracted / "01_section_index.txt"
            analysis = analyze_sections(full_text)
            write_text(full_path, full_text)
            write_text(index_path, make_section_index(full_text, analysis))
            outputs.extend([full_path, index_path])
    elif suffix in {".txt", ".text"}:
        full_text, detected_enc, replacement_count = read_txt_with_fallback(proposal)
        non_ws = sum(1 for ch in full_text if not ch.isspace())
        metadata = {
            "status": "OK_TXT_INPUT" if replacement_count < max(20, non_ws // 10) else "TXT_DECODING_WARNING",
            "backend": "txt",
            "detected_encoding": detected_enc,
            "replacement_chars": replacement_count,
            "chars": len(full_text),
            "non_whitespace_chars": non_ws,
        }
        figure_manifest["backend"] = "txt"
        figure_manifest["note"] = "TXT input has no embedded figures."
        if metadata["status"] == "OK_TXT_INPUT":
            full_path = extracted / "00_full_text.txt"
            index_path = extracted / "01_section_index.txt"
            analysis = analyze_sections(full_text)
            write_text(full_path, full_text)
            write_text(index_path, make_section_index(full_text, analysis))
            outputs.extend([full_path, index_path])
    else:
        metadata = {
            "status": "UNSUPPORTED_INPUT_FORMAT",
            "message": "Provide PDF or TXT for this workflow.",
            "suffix": suffix,
        }

    metadata["workflow_version"] = WORKFLOW_VERSION
    metadata["outline_era"] = analysis.get("outline_era", "unknown")
    metadata["estimated_body_pages"] = analysis.get("estimated_body_pages")
    metadata["body_pages_over_30"] = analysis.get("body_pages_over_30")
    metadata["figures_exported_count"] = len(figure_manifest.get("figures_exported", []))

    status = str(metadata.get("status", ""))
    if args.copy_input and status not in {"UNSUPPORTED_INPUT_FORMAT"}:
        input_dir = workdir / "input"
        input_dir.mkdir(parents=True, exist_ok=True)
        copied = input_dir / proposal.name
        shutil.copy2(proposal, copied)
        outputs.append(copied)

    if status.startswith("OK"):
        cache_path = review / "nsfc_review_cache.txt"
        if not cache_path.exists():
            write_text(cache_path, initial_cache_template(proposal.name, metadata["outline_era"]))
            outputs.append(cache_path)
        if args.init_review_files:
            tmpl_path = review / "review_record.template.json"
            if not tmpl_path.exists():
                write_json(tmpl_path, review_record_template(proposal.name, safe_stem(proposal.name), analysis))
                outputs.append(tmpl_path)

    manifest_path = extracted / "figure_manifest.json"
    meta_path = extracted / "extraction_meta.json"
    report_path = extracted / "extraction_report.txt"
    outputs.extend([manifest_path, meta_path, report_path])

    write_json(manifest_path, figure_manifest)
    metadata_to_write = dict(metadata)
    metadata_to_write["proposal"] = str(proposal)
    metadata_to_write["workdir"] = str(workdir)
    metadata_to_write["generated_at"] = datetime.now().isoformat(timespec="seconds")
    metadata_to_write["outputs"] = [str(p) for p in outputs]
    write_json(meta_path, metadata_to_write)

    final_report = report_text(proposal, workdir, metadata, outputs)
    write_text(report_path, final_report)
    safe_print(final_report)

    if status.startswith("OK"):
        return 0
    if status in {"LOW_TEXT_POSSIBLE_OCR_NEEDED", "PDF_EXTRACTION_ALL_PAGES_FAILED"}:
        return 5
    return 4


if __name__ == "__main__":
    raise SystemExit(main())
