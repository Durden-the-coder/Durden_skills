#!/usr/bin/env python
"""Batch prepare NSFC proposal artifacts and deterministic QC reports (v1.0.0).

Improvements over v0.5.7:
- UTF-8 safe subprocess execution (PYTHONUTF8=1) and safe console printing.
- Deterministic 6-char SHA-1 suffix when proposal stems collide (same stem or 80-char truncation).
- Preserves existing review_status.tsv progress/notes on re-run (unless --reset-status).
- Blocks LOW_TEXT_POSSIBLE_OCR_NEEDED, PDF_EXTRACTION_ALL_PAGES_FAILED, CRYPTOGRAPHY_DEPENDENCY_MISSING.
- Emits structured _batch/manifest.json for automated parallel workflows (run_workflow).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from extract_nsfc_text import is_blocked_workdir, safe_print  # noqa: E402


WORKFLOW_VERSION = "1.0.0"

REQUIRED_SECTIONS = (
    "title",
    "chinese_abstract",
    "project_rationale",
    "research_content",
    "research_basis",
)

BLOCKING_REPORT_MARKERS = (
    "ENCRYPTED_PDF",
    "DEPENDENCY_MISSING",
    "CRYPTOGRAPHY_DEPENDENCY_MISSING",
    "UNSUPPORTED_INPUT_FORMAT",
    "PDF_OPEN_ERROR",
    "LOW_TEXT_POSSIBLE_OCR_NEEDED",
    "PDF_EXTRACTION_ALL_PAGES_FAILED",
)

SECTION_LOCATION_RE = re.compile(r"^([a-z_]+): page\s+(\d+), char\s+(\d+)", re.MULTILINE)


def safe_stem(name: str) -> str:
    stem = Path(name).stem.strip()
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", stem)
    stem = re.sub(r"\s+", "_", stem)
    return stem[:80] or "proposal"


def allocate_workdirs(proposals: list[Path], work_root: Path) -> dict[Path, Path]:
    base_counts: dict[str, int] = {}
    for proposal in proposals:
        key = safe_stem(proposal.name).lower()
        base_counts[key] = base_counts.get(key, 0) + 1

    mapping: dict[Path, Path] = {}
    used_names: set[str] = set()
    for proposal in proposals:
        stem = safe_stem(proposal.name)
        if base_counts[stem.lower()] > 1:
            digest = hashlib.sha1(str(proposal).encode("utf-8")).hexdigest()[:6]
            folder = f"nsfc-review-{stem}-{digest}"
        else:
            folder = f"nsfc-review-{stem}"
        while folder.lower() in used_names:
            digest = hashlib.sha1(f"{proposal}:{len(used_names)}".encode("utf-8")).hexdigest()[:6]
            folder = f"nsfc-review-{stem}-{digest}"
        used_names.add(folder.lower())
        mapping[proposal] = work_root / folder
    return mapping


def load_passwords(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    if not path.exists():
        raise FileNotFoundError(f"Password TSV not found: {path}")
    passwords: dict[str, str] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for row in reader:
            key = (row.get("file") or row.get("filename") or row.get("proposal") or "").strip()
            # Preserve intentional leading/trailing spaces inside passwords; strip only CR/LF.
            raw_pw = row.get("password") or ""
            password = raw_pw.rstrip("\r\n")
            if key:
                passwords[key] = password
    return passwords


def discover_inputs(proposal_dir: Path) -> list[Path]:
    allowed = {".pdf", ".txt", ".text"}
    files = [
        p.resolve()
        for p in proposal_dir.iterdir()
        if p.is_file() and p.suffix.lower() in allowed
    ]
    return sorted(files, key=lambda p: p.name.lower())


def run_extract(
    extract_script: Path,
    proposal: Path,
    workdir: Path,
    password: str | None,
    text_only: bool = False,
) -> tuple[int, str]:
    cmd = [
        sys.executable,
        str(extract_script),
        "--proposal",
        str(proposal),
        "--workdir",
        str(workdir),
        "--init-review-files",
    ]
    if password:
        cmd.extend(["--password", password])
    if text_only:
        cmd.append("--text-only")

    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        cmd,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
    )
    return proc.returncode, proc.stdout


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace") if path.exists() else ""


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def parse_section_locations(index: str) -> dict[str, tuple[int, int]]:
    return {m.group(1): (int(m.group(2)), int(m.group(3))) for m in SECTION_LOCATION_RE.finditer(index)}


def qc_workdir(workdir: Path) -> tuple[str, list[str], dict[str, Any]]:
    details: dict[str, Any] = {}
    issues: list[str] = []

    full_text = workdir / "extracted" / "00_full_text.txt"
    section_index = workdir / "extracted" / "01_section_index.txt"
    report = workdir / "extracted" / "extraction_report.txt"
    meta_path = workdir / "extracted" / "extraction_meta.json"
    review_dir = workdir / "review"

    meta = read_json(meta_path)
    details["outline_era"] = meta.get("outline_era", "unknown")
    details["estimated_body_pages"] = meta.get("estimated_body_pages")
    details["body_pages_over_30"] = meta.get("body_pages_over_30")
    details["figures_exported_count"] = meta.get("figures_exported_count", 0)
    details["backend"] = meta.get("backend", "")

    if not full_text.exists():
        issues.append("missing 00_full_text.txt")
    else:
        text = read_text(full_text)
        non_ws = sum(1 for ch in text if not ch.isspace())
        details["non_whitespace_chars"] = non_ws
        if non_ws < 1500:
            issues.append(f"low text volume: {non_ws} non-whitespace chars")

    if not section_index.exists():
        issues.append("missing 01_section_index.txt")
    else:
        index = read_text(section_index)
        missing = [s for s in REQUIRED_SECTIONS if f"{s}: not found" in index or f"{s}:" not in index]
        details["missing_sections"] = ",".join(missing) if missing else "none"
        if missing:
            issues.append("missing section index entries: " + ",".join(missing))
        positions = parse_section_locations(index)
        expected_order = [s for s in REQUIRED_SECTIONS if s in positions]
        if expected_order != sorted(expected_order, key=lambda s: positions[s]):
            issues.append("section index locations are inconsistent")

    if not report.exists():
        issues.append("missing extraction_report.txt")
    else:
        report_text = read_text(report)
        meta_status = str(meta.get("status", ""))
        for marker in BLOCKING_REPORT_MARKERS:
            if meta_status == marker or f"\n{marker}\n" in report_text:
                issues.append(f"extraction report contains {marker}")

    if not review_dir.exists():
        issues.append("missing review directory")
    else:
        if not (review_dir / "nsfc_review_cache.txt").exists():
            issues.append("missing review/nsfc_review_cache.txt")
        if not (review_dir / "review_record.template.json").exists():
            issues.append("missing review/review_record.template.json")

    status = "READY_FOR_REVIEW" if not issues else "NEEDS_ATTENTION"
    return status, issues, details


def write_tsv(path: Path, rows: list[dict[str, str]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def load_existing_status(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    existing: dict[str, dict[str, str]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for row in reader:
            proposal_key = (row.get("proposal") or "").strip()
            if proposal_key:
                existing[proposal_key] = {
                    "review_status": (row.get("review_status") or "NOT_STARTED").strip(),
                    "notes": row.get("notes") or "",
                }
    return existing


def write_review_task_card(
    task_path: Path,
    index: str,
    proposal: Path,
    workdir: Path,
    score_script: Path,
    render_script: Path,
    qc_script: Path,
) -> None:
    task_path.parent.mkdir(parents=True, exist_ok=True)
    text = f"""# NSFC Review Task {index} (v{WORKFLOW_VERSION})

IMPORTANT: Review only this one proposal in an isolated session/subagent context.

## Suggested Prompt

使用 `nsfc-mianshang-review`，只审阅下面这一个项目，不要处理其他项目。
读取并执行本任务卡中的路径和要求：

`{task_path}`

## Proposal
`{proposal}`

## Review Directory
`{workdir}`

## Inputs To Use
- `{workdir / "extracted" / "00_full_text.txt"}`
- `{workdir / "extracted" / "01_section_index.txt"}`
- `{workdir / "extracted" / "extraction_meta.json"}`
- `{workdir / "extracted" / "figure_manifest.json"}` (inspect exported `extracted/figures/page_*.png` if present)
- `{workdir / "review" / "review_record.template.json"}`

Do not re-read the raw PDF during review.

## Required Work
1. Run S1 (fact packet + optional visual audit) and S2 isolated blind reviews (2A critique, 2B dual-track literature check, 2C multi-perspective red team).
2. Synthesize S3 into `{workdir / "review" / "review_record.json"}` using exact rubric dimensions and machine `cap_triggers`.
3. Validate & score deterministically:
   `"{sys.executable}" "{score_script}" --workdir "{workdir}" --write`
4. Render Chinese `05_final_review.txt` & clean ISIS-ready `06_submitted_review_comment.txt`:
   `"{sys.executable}" "{render_script}" --workdir "{workdir}"`
5. Run completion QC (must exit 0):
   `"{sys.executable}" "{qc_script}" --workdir "{workdir}"`
6. Update `_batch/review_status.tsv` row for this proposal if tracking manually, then stop.
"""
    task_path.write_text(text, encoding="utf-8", newline="\n")


def review_prompt_text(position: int, total: int, task_file: str) -> str:
    return (
        f"【NSFC审阅任务 {position}/{total}】\n"
        "推荐直接使用 workflows/nsfc_review_workflow.py 自动并发执行；若需手动开窗，请新建一个窗口执行：\n"
        "使用 `nsfc-mianshang-review`，只审阅这一个项目，不要处理其他项目。\n"
        f"读取并执行：{task_file}\n"
        "完成后停止。"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Batch extract NSFC proposals and run deterministic QC (v1.0.0).")
    parser.add_argument("--proposal-dir", required=True, help="Folder containing proposal PDFs/TXTs.")
    parser.add_argument("--work-root", default=None, help="Root folder for nsfc-review-* outputs.")
    parser.add_argument("--batch-dir", default=None, help="Batch metadata directory (defaults to work-root/_batch).")
    parser.add_argument("--password", default=None, help="Optional shared PDF password.")
    parser.add_argument("--password-file", default=None, help="Optional UTF-8 TSV with columns file,password.")
    parser.add_argument("--limit", type=int, default=None, help="Optional max number of files to process.")
    parser.add_argument("--text-only", action="store_true", help="Skip key-page PNG export.")
    parser.add_argument("--reset-status", action="store_true", help="Reset review_status.tsv instead of preserving progress.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    proposal_dir = Path(args.proposal_dir).expanduser().resolve()
    if not proposal_dir.exists() or not proposal_dir.is_dir():
        safe_print(f"Proposal directory not found: {proposal_dir}", stream=sys.stderr)
        return 2

    work_root = Path(args.work_root).expanduser().resolve() if args.work_root else proposal_dir.parent.resolve()
    batch_dir = Path(args.batch_dir).expanduser().resolve() if args.batch_dir else work_root / "_batch"
    if is_blocked_workdir(work_root) or is_blocked_workdir(batch_dir):
        safe_print(f"Refusing to write to blocked/system-like directory: {work_root} / {batch_dir}", stream=sys.stderr)
        return 3

    task_dir = batch_dir / "review_tasks"
    extract_script = SCRIPT_DIR / "extract_nsfc_text.py"
    score_script = SCRIPT_DIR / "score_and_validate.py"
    render_script = SCRIPT_DIR / "render_nsfc_outputs.py"
    qc_script = SCRIPT_DIR / "review_completion_qc.py"

    try:
        passwords = load_passwords(Path(args.password_file).expanduser().resolve() if args.password_file else None)
    except Exception as exc:
        safe_print(f"Failed to load password file: {exc}", stream=sys.stderr)
        return 2

    proposals = discover_inputs(proposal_dir)
    if args.limit is not None:
        proposals = proposals[: args.limit]

    workdir_map = allocate_workdirs(proposals, work_root)
    existing_status = {} if args.reset_status else load_existing_status(batch_dir / "review_status.tsv")

    manifest_rows: list[dict[str, str]] = []
    manifest_json_items: list[dict[str, Any]] = []
    queue_rows: list[dict[str, str]] = []
    report_lines = [
        f"NSFC BATCH EXTRACTION QC REPORT (v{WORKFLOW_VERSION})",
        f"generated_at: {datetime.now().isoformat(timespec='seconds')}",
        f"proposal_dir: {proposal_dir}",
        f"work_root: {work_root}",
        f"batch_dir: {batch_dir}",
        f"proposal_count: {len(proposals)}",
        "",
    ]

    for idx, proposal in enumerate(proposals, start=1):
        password = (
            passwords.get(str(proposal))
            or passwords.get(proposal.name)
            or passwords.get(proposal.stem)
            or args.password
        )
        workdir = workdir_map[proposal]
        returncode, output = run_extract(extract_script, proposal, workdir, password, text_only=args.text_only)
        status, issues, details = qc_workdir(workdir)
        if returncode != 0:
            status = "NEEDS_ATTENTION"
            issues.append(f"extract_script_returncode={returncode}")

        issue_text = "; ".join(issues) if issues else "none"
        manifest_rows.append(
            {
                "index": str(idx),
                "proposal": str(proposal),
                "workdir": str(workdir),
                "status": status,
                "outline_era": str(details.get("outline_era", "unknown")),
                "estimated_body_pages": "" if details.get("estimated_body_pages") is None else str(details["estimated_body_pages"]),
                "figures_exported_count": str(details.get("figures_exported_count", 0)),
                "issues": issue_text,
                "non_whitespace_chars": str(details.get("non_whitespace_chars", "")),
                "missing_sections": str(details.get("missing_sections", "")),
            }
        )
        manifest_json_items.append(
            {
                "index": idx,
                "proposal": str(proposal),
                "proposal_name": proposal.name,
                "workdir": str(workdir),
                "status": status,
                "issues": issues,
                "outline_era": details.get("outline_era", "unknown"),
                "estimated_body_pages": details.get("estimated_body_pages"),
                "body_pages_over_30": details.get("body_pages_over_30"),
                "figures_exported_count": details.get("figures_exported_count", 0),
                "non_whitespace_chars": details.get("non_whitespace_chars", 0),
                "backend": details.get("backend", ""),
            }
        )
        if status == "READY_FOR_REVIEW":
            task_file = task_dir / f"{idx:03d}_{workdir.name.removeprefix('nsfc-review-')}.md"
            write_review_task_card(task_file, f"{idx:03d}", proposal, workdir, score_script, render_script, qc_script)
            queue_rows.append(
                {
                    "index": str(idx),
                    "proposal": str(proposal),
                    "workdir": str(workdir),
                    "task_file": str(task_file),
                    "next_step": "run_workflow_or_isolated_subagent",
                    "status": "QUEUED",
                }
            )

        report_lines.extend(
            [
                f"[{idx}] {proposal.name}",
                f"workdir: {workdir}",
                f"status: {status}",
                f"outline_era: {details.get('outline_era', 'unknown')}",
                f"estimated_body_pages: {details.get('estimated_body_pages')}",
                f"figures_exported_count: {details.get('figures_exported_count', 0)}",
                f"issues: {issue_text}",
                "",
            ]
        )
        if returncode != 0:
            report_lines.extend(["extract_output:", output[-2000:], ""])

    batch_dir.mkdir(parents=True, exist_ok=True)
    write_tsv(
        batch_dir / "manifest.tsv",
        manifest_rows,
        [
            "index",
            "proposal",
            "workdir",
            "status",
            "outline_era",
            "estimated_body_pages",
            "figures_exported_count",
            "issues",
            "non_whitespace_chars",
            "missing_sections",
        ],
    )
    (batch_dir / "manifest.json").write_text(
        json.dumps(
            {
                "workflow_version": WORKFLOW_VERSION,
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "proposal_dir": str(proposal_dir),
                "work_root": str(work_root),
                "batch_dir": str(batch_dir),
                "text_only": args.text_only,
                "proposal_count": len(proposals),
                "ready_count": len(queue_rows),
                "items": manifest_json_items,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    write_tsv(batch_dir / "review_queue.tsv", queue_rows, ["index", "proposal", "workdir", "task_file", "next_step", "status"])

    status_rows = []
    for row in queue_rows:
        prev = existing_status.get(row["proposal"], {})
        status_rows.append(
            {
                "index": row["index"],
                "proposal": row["proposal"],
                "workdir": row["workdir"],
                "task_file": row["task_file"],
                "review_status": prev.get("review_status", "NOT_STARTED"),
                "notes": prev.get("notes", ""),
            }
        )
    write_tsv(
        batch_dir / "review_status.tsv",
        status_rows,
        ["index", "proposal", "workdir", "task_file", "review_status", "notes"],
    )
    write_tsv(
        batch_dir / "review_task_index.tsv",
        queue_rows,
        ["index", "proposal", "workdir", "task_file", "next_step", "status"],
    )

    prompt_blocks = [
        f"NSFC REVIEW PROMPTS (v{WORKFLOW_VERSION})",
        "Recommended: run workflows/nsfc_review_workflow.py for automated parallel review.",
        "Manual fallback: open one fresh session per task block below.",
        "",
    ]
    for pos, row in enumerate(queue_rows, start=1):
        prompt_blocks.append(review_prompt_text(pos, len(queue_rows), row["task_file"]))
        prompt_blocks.append("")
    (batch_dir / "review_prompts.txt").write_text("\n".join(prompt_blocks).rstrip() + "\n", encoding="utf-8", newline="\n")
    (batch_dir / "extraction_qc_report.txt").write_text("\n".join(report_lines).rstrip() + "\n", encoding="utf-8", newline="\n")

    safe_print("\n".join(report_lines))
    safe_print(f"manifest_json: {batch_dir / 'manifest.json'}")
    safe_print(f"ready_review_tasks: {len(queue_rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
