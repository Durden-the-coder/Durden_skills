#!/usr/bin/env python
"""QC completed NSFC review outputs (supports v1.0.0 JSON + legacy v0.5.7 TXT).

Key fixes over legacy QC:
- Validates v1.0.0 review/review_record.json via score_and_validate.py and verifies
  rendered 05_final_review.txt & 06_submitted_review_comment.txt.
- Fixes false failures on compliant uppercase/Chinese legacy 05_final_review.txt files.
- Fixes broken '/5' average detection using exact same-sentence regex.
- Single --workdir writes to <workdir>/review/review_completion_qc.tsv (never parent _batch).
- Returns exit code 0 only when all checked workdirs pass; exits 1 otherwise.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from score_and_validate import load_json, safe_print, validate_and_score  # noqa: E402


REVIEW_STAGE_FILES = (
    "01_scientific_critique.txt",
    "02_literature_checks.txt",
    "03_reviewer2_stress_test.txt",
    "04_peer_review_draft.txt",
    "05_final_review.txt",
    "06_submitted_review_comment.txt",
)

STATUS_COMPLETED_RE = re.compile(r"(?m)^status:\s*completed\s*$")
STATUS_VIOLATION_RE = re.compile(r"(?m)^status:\s*completed_with_protocol_violation\s*$")
ATTEMPTED_NO_RE = re.compile(r"(?m)^attempted_skill_call:\s*no\s*$")
RUNTIME_UNSUPPORTED_RE = re.compile(r"(?m)^skill_call_result:\s*runtime_not_supported\s*$")
BAD_AVG_5_RE = re.compile(r"(?:综合加权评分|加权总分|综合均分)[^\n]{0,12}\d(?:\.\d+)?\s*/\s*5(?!\d)")

LEGACY_PLACEHOLDERS = ("To be completed", "待补充", "待补全", "待完成", "待填写", "<x>/100", "fallback_reason: not yet run")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace") if path.exists() else ""


def discover_workdirs(work_root: Path) -> list[Path]:
    found: set[Path] = set()
    for p in work_root.iterdir():
        if not p.is_dir():
            continue
        if p.name.lower() in {"_batch", "input", "extracted", "figures"}:
            continue
        if (
            p.name.startswith(("nsfc-review-", "nsfc_review_"))
            or (p / "review" / "review_record.json").exists()
            or (p / "review" / "05_final_review.txt").exists()
        ):
            found.add(p)
    return sorted(found, key=lambda p: p.name.lower())


def _qc_v1_record(review_dir: Path, strict: bool = False) -> tuple[str, list[str], dict[str, str]]:
    issues: list[str] = []
    record_path = review_dir / "review_record.json"
    try:
        record = load_json(record_path)
    except Exception as exc:
        return "NEEDS_ATTENTION", [f"invalid review_record.json: {exc}"], {"mode": "v1.0.0"}

    ok, errors, normalized = validate_and_score(record, strict=strict)
    if not ok:
        issues.extend(errors)

    det = normalized.get("deterministic_results", {})
    out_05 = review_dir / "05_final_review.txt"
    out_06 = review_dir / "06_submitted_review_comment.txt"
    if not out_05.exists():
        issues.append("missing rendered 05_final_review.txt")
    else:
        txt_05 = read_text(out_05)
        if not det.get("scoring_halted") and det.get("total_weighted_score") is not None:
            expected_score = f"{det['total_weighted_score']:.1f}/100"
            if expected_score not in txt_05:
                issues.append(f"05_final_review.txt score mismatch (expected {expected_score})")

    if not out_06.exists():
        issues.append("missing rendered 06_submitted_review_comment.txt")
    else:
        txt_06 = read_text(out_06)
        copyable = txt_06.split("--- 以下为审阅专家提交前自查提醒")[0]
        for forbidden in ("NSFC_REVIEW_STAGE_PROVENANCE", "KILL-MODE", "kill-mode", "protocol_violation"):
            if forbidden in copyable:
                issues.append(f"06 copyable body leaks forbidden marker: {forbidden}")

    details = {
        "mode": "v1.0.0",
        "completed_stage_files": "json_record",
        "explicit_skill_calls": str(
            sum(1 for v in normalized.get("provenance", {}).get("stages", {}).values() if "explicit" in str(v))
        ),
        "fallback_agent_roles": str(
            sum(1 for v in normalized.get("provenance", {}).get("stages", {}).values() if "fallback" in str(v))
        ),
        "score": "" if det.get("total_weighted_score") is None else f"{det.get('total_weighted_score'):.1f}/100",
        "final_grade": str(det.get("final_funding_grade", "")),
    }
    return ("REVIEW_QC_PASS" if not issues else "NEEDS_ATTENTION"), issues, details


def _qc_legacy_txt(review_dir: Path) -> tuple[str, list[str], dict[str, str]]:
    issues: list[str] = []
    explicit_count = 0
    fallback_count = 0
    completed_count = 0

    for name in REVIEW_STAGE_FILES:
        path = review_dir / name
        if not path.exists():
            issues.append(f"missing review file: {name}")
            continue
        text = read_text(path)
        head = text[:2000]
        if "NSFC_REVIEW_STAGE_PROVENANCE" not in head:
            issues.append(f"missing provenance header: {name}")
        if "attempted_skill_call:" not in head:
            issues.append(f"missing attempted_skill_call: {name}")
        if "skill_call_result:" not in head:
            issues.append(f"missing skill_call_result: {name}")

        if STATUS_VIOLATION_RE.search(head):
            issues.append(f"protocol violation recorded: {name}")
        elif STATUS_COMPLETED_RE.search(head):
            completed_count += 1
            if ATTEMPTED_NO_RE.search(head) and not RUNTIME_UNSUPPORTED_RE.search(head):
                issues.append(f"completed file has unattempted supporting skill call: {name}")
        else:
            issues.append(f"not completed: {name}")

        if "execution_mode: explicit_skill_call" in head:
            explicit_count += 1
        if "execution_mode: fallback_agent_role" in head:
            fallback_count += 1
        for marker in LEGACY_PLACEHOLDERS:
            if marker in text:
                issues.append(f"placeholder remains ({marker}): {name}")
                break

    draft_text = read_text(review_dir / "04_peer_review_draft.txt")
    if draft_text and "KILL-MODE DECISION" not in draft_text.upper():
        issues.append("04_peer_review_draft.txt missing KILL-MODE DECISION")

    final_text = read_text(review_dir / "05_final_review.txt")
    if final_text:
        final_low = final_text.lower()
        if "kill-mode decision" not in final_low and "kill-mode" not in final_low:
            issues.append("final review missing KILL-MODE DECISION section")
        if not any(m in final_low for m in ("manual-review", "manual review", "human inspection", "人工复核", "人工审核")):
            issues.append("final review missing manual-review reminder")
        if not any(m in final_low for m in ("funding", "recommendation", "资助建议", "资助意见")):
            issues.append("final review missing funding recommendation")
        if not any(m in final_low for m in ("attribute", "free_exploration", "goal_oriented", "研究属性", "自由探索", "目标导向")):
            issues.append("final review missing research attribute match judgment")
        if not any(m in final_low for m in ("total weighted score", "总加权分", "加权总分", "综合加权评分")):
            issues.append("final review missing total weighted score label")
        if "/100" not in final_text:
            issues.append("final review missing /100 score scale")
        if not any(m in final_low for m in ("grade before cap rules", "封顶前等级")):
            issues.append("final review missing grade before cap rules")
        if not any(m in final_low for m in ("final grade after cap rules", "final grade", "封顶后", "最终等级")):
            issues.append("final review missing final grade after cap rules")
        if BAD_AVG_5_RE.search(final_text):
            issues.append("final review appears to use 0-5 average instead of /100 weighted score")

    submitted_text = read_text(review_dir / "06_submitted_review_comment.txt")
    if submitted_text:
        sub_low = submitted_text.lower()
        bilingual_sections = (
            ("comprehensive evaluation", "综合评价"),
            ("funding opinion", "资助意见"),
            ("scientific evaluation description", "科学评价描述"),
            ("specific review comments", "具体评议意见"),
            ("manual review reminder", "人工复核", "提交前自查"),
        )
        for aliases in bilingual_sections:
            if not any(a in sub_low for a in aliases):
                issues.append(f"submitted review comment missing section: {aliases[0]}")

    details = {
        "mode": "legacy_v0.5.7",
        "completed_stage_files": str(completed_count),
        "explicit_skill_calls": str(explicit_count),
        "fallback_agent_roles": str(fallback_count),
        "score": "",
        "final_grade": "",
    }
    return ("REVIEW_QC_PASS" if not issues else "NEEDS_ATTENTION"), issues, details


def qc_review_workdir(workdir: Path, strict: bool = False) -> tuple[str, list[str], dict[str, str]]:
    review_dir = workdir / "review"
    if not review_dir.exists():
        return "NEEDS_ATTENTION", ["missing review directory"], {"mode": "missing"}
    if (review_dir / "review_record.json").exists():
        return _qc_v1_record(review_dir, strict=strict)
    return _qc_legacy_txt(review_dir)


def write_tsv(path: Path, rows: list[dict[str, str]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="QC completed NSFC review outputs (v1.0.0 & legacy v0.5.7).")
    parser.add_argument("--work-root", default=None, help="Folder containing review directories.")
    parser.add_argument("--workdir", action="append", default=None, help="Specific review directory. Repeatable.")
    parser.add_argument("--output", default=None, help="Output TSV path.")
    parser.add_argument("--strict", action="store_true", help="Strict validation for v1.0.0 records.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.workdir:
        workdirs = [Path(p).expanduser().resolve() for p in args.workdir]
        if args.output:
            output = Path(args.output).expanduser().resolve()
        elif len(workdirs) == 1:
            # Never write outside a single target workdir or overwrite a shared _batch report.
            output = workdirs[0] / "review" / "review_completion_qc.tsv"
        else:
            output = workdirs[0].parent / "_batch" / "review_completion_qc_report.tsv"
    else:
        work_root = Path(args.work_root).expanduser().resolve() if args.work_root else Path.cwd().resolve()
        workdirs = discover_workdirs(work_root) if work_root.exists() else []
        output = (
            Path(args.output).expanduser().resolve()
            if args.output
            else work_root / "_batch" / "review_completion_qc_report.tsv"
        )

    rows: list[dict[str, str]] = []
    any_fail = len(workdirs) == 0
    for idx, workdir in enumerate(workdirs, start=1):
        status, issues, details = qc_review_workdir(workdir, strict=args.strict)
        if status != "REVIEW_QC_PASS":
            any_fail = True
        rows.append(
            {
                "index": str(idx),
                "workdir": str(workdir),
                "mode": details.get("mode", ""),
                "status": status,
                "score": details.get("score", ""),
                "final_grade": details.get("final_grade", ""),
                "issues": "; ".join(issues) if issues else "none",
                "completed_stage_files": details.get("completed_stage_files", ""),
                "explicit_skill_calls": details.get("explicit_skill_calls", ""),
                "fallback_agent_roles": details.get("fallback_agent_roles", ""),
            }
        )

    write_tsv(
        output,
        rows,
        [
            "index",
            "workdir",
            "mode",
            "status",
            "score",
            "final_grade",
            "issues",
            "completed_stage_files",
            "explicit_skill_calls",
            "fallback_agent_roles",
        ],
    )
    safe_print(f"review_completion_qc_report: {output}")
    safe_print(f"checked_workdirs: {len(rows)}")
    safe_print(f"generated_at: {datetime.now().isoformat(timespec='seconds')}")
    for row in rows:
        safe_print(f"  [{row['index']}] {Path(row['workdir']).name}: {row['status']} ({row['mode']}) - {row['issues']}")
    return 1 if any_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
