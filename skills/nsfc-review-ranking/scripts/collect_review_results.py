#!/usr/bin/env python
"""Collect and deterministically digest NSFC review results for ranking (v1.0.0).

Supports:
- v1.0.0 JSON-first ingestion (review/review_record.json validated via score_and_validate.py).
- Hardened legacy v0.5.7 / 04_final_review.txt TXT fallback:
  * UTF-8-BOM safe reading (utf-8-sig) + OSError -> unreadable classification.
  * Thin nsfc_review_cache.txt NEVER vetoes proposals to Q4/Exclude.
  * Stale 04_final_review.txt ignored when 05_final_review.txt exists.
  * Section-aware, negative-guarded recommendation extraction (no polarity reversal!).
  * Markdown/full-width-colon/table-aware score extraction with 0-100 bounds validation.
  * Strict provenance header parsing (stops at blank line / section heading; never scans body for protocol_violation).
- Outputs both human-readable inventory TXT and compact structured ranking_digest.json
  with dual-track grouping, panel distribution warnings, and severity drift diagnostics.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# Optionally import sibling validator from nsfc-mianshang-review for canonical scoring.
MIANSHANG_SCRIPTS = Path(__file__).resolve().parents[2] / "nsfc-mianshang-review" / "scripts"
if MIANSHANG_SCRIPTS.exists() and str(MIANSHANG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(MIANSHANG_SCRIPTS))

try:
    from score_and_validate import validate_and_score  # type: ignore
except Exception:
    validate_and_score = None  # pragma: no cover


SCANNER_VERSION = "1.0.0"

ARTIFACTS: tuple[tuple[str, str, str], ...] = (
    ("final_review", "review/05_final_review.txt", "primary"),
    ("submitted_comment", "review/06_submitted_review_comment.txt", "primary_form"),
    ("peer_review_draft", "review/04_peer_review_draft.txt", "stage"),
    ("reviewer2_stress_test", "review/03_reviewer2_stress_test.txt", "stage"),
    ("literature_checks", "review/02_literature_checks.txt", "stage"),
    ("scientific_critique", "review/01_scientific_critique.txt", "stage"),
    ("review_cache", "review/nsfc_review_cache.txt", "cache"),
    ("legacy_final_review", "review/04_final_review.txt", "legacy_primary"),
    ("legacy_final_review", "04_final_review.txt", "legacy_primary"),
    ("final_review", "05_final_review.txt", "primary"),
    ("submitted_comment", "06_submitted_review_comment.txt", "primary_form"),
    ("peer_review_draft", "04_peer_review_draft.txt", "stage"),
    ("reviewer2_stress_test", "03_reviewer2_stress_test.txt", "stage"),
    ("literature_checks", "02_literature_checks.txt", "stage"),
    ("scientific_critique", "01_scientific_critique.txt", "stage"),
    ("review_cache", "nsfc_review_cache.txt", "cache"),
)

REQUIRED_STAGE_NAMES = {
    "scientific_critique",
    "literature_checks",
    "reviewer2_stress_test",
    "peer_review_draft",
    "final_review",
    "submitted_comment",
}

EXCLUDE_DIR_NAMES = {"_batch", "input", "extracted", "figures", "__pycache__", ".git"}

PLACEHOLDER_MARKERS = (
    "To be completed",
    "status: pending",
    "status: partial",
    "placeholder",
    "TODO",
    "待补充",
    "待补全",
    "待完成",
    "待填写",
)

FALLBACK_RESULT_VALUES = {
    "permission_blocked",
    "call_failed",
    "not_installed",
    "runtime_not_supported",
    "unavailable",
    "failed",
}

ALL_CAPS_HEADING_RE = re.compile(r"^[A-Z][A-Z0-9 \-/&()]{2,}$")
HEADER_KV_RE = re.compile(r"^([a-z][a-z0-9_]*)\s*:\s*(.*)$")

SCORE_PATTERNS = (
    re.compile(r"Total weighted score\s*[:：=]\s*(?:[^\d\n]{0,12})?(\d+(?:\.\d+)?)\s*/\s*100", re.I),
    re.compile(r"总加权分\s*[:：=]\s*(?:[^\d\n]{0,12})?(\d+(?:\.\d+)?)\s*/\s*100"),
    re.compile(r"综合加权评分\s*[:：=]?\s*(?:[^\d\n]{0,12})?(\d+(?:\.\d+)?)\s*/\s*100"),
    re.compile(r"加权总分\s*[:：=]?\s*(?:[^\d\n]{0,12})?(\d+(?:\.\d+)?)\s*/\s*100"),
    re.compile(r"加权评分\s*[:：=]?\s*(?:[^\d\n]{0,12})?(\d+(?:\.\d+)?)\s*/\s*100"),
)
SCORE_TABLE_RE = re.compile(
    r"^\|\s*(?:Total weighted score|总加权分|加权总分)\s*\|[^\n]*?\|\s*(\d+(?:\.\d+)?)\s*/\s*100\s*\|",
    re.I | re.M,
)

# Section-aware recommendation patterns.
REC_KEY_RE = re.compile(
    r"^(?:[-*•]\s*)?(?:selected option|funding opinion|funding recommendation|strict internal recommendation|"
    r"资助意见|资助建议|最终资助意见|最终建议|评审建议|严格内部建议|选择)\s*[:：]\s*(.+)$",
    re.I,
)
REC_STANDALONE_HEADING_RE = re.compile(
    r"^(?:FUNDING OPINION|FUNDING RECOMMENDATION|资助意见|资助建议|最终资助意见)\s*[:：]?\s*$",
    re.I,
)

NEG_BEFORE_ZH = ("不予", "不建议", "暂不", "未达到", "尚未达到", "难以", "不能", "无法", "并非", "不可")


def safe_print(text: str, stream: Any = None) -> None:
    target = stream if stream is not None else sys.stdout
    try:
        print(text, file=target)
    except UnicodeEncodeError:
        enc = getattr(target, "encoding", None) or "ascii"
        print(text.encode(enc, errors="replace").decode(enc, errors="replace"), file=target)


def strip_md(text: str) -> str:
    return re.sub(r"[*_`]+", "", text).strip()


def read_text_safe(path: Path) -> tuple[str, str | None]:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace"), None
    except OSError as exc:
        return "", f"{type(exc).__name__}: {exc}"


def compact_chars(text: str) -> int:
    return len("".join(text.split()))


def parse_provenance_header(text: str) -> dict[str, str]:
    # Strip any lingering BOM just in case and skip leading blank lines.
    cleaned = text.lstrip("\ufeff")
    lines = cleaned.splitlines()
    start_idx = 0
    while start_idx < len(lines) and not lines[start_idx].strip():
        start_idx += 1
    if start_idx >= len(lines) or lines[start_idx].strip() != "NSFC_REVIEW_STAGE_PROVENANCE":
        return {}

    header: dict[str, str] = {}
    for line in lines[start_idx + 1 : start_idx + 80]:
        stripped = line.strip()
        # Stop at the first blank line or section heading so body keys never overwrite header fields.
        if not stripped:
            break
        if stripped.startswith(("#", "To be completed")) or ALL_CAPS_HEADING_RE.match(stripped):
            break
        m = HEADER_KV_RE.match(stripped)
        if m:
            header[m.group(1)] = m.group(2).strip()
        else:
            break
    return header


def _extract_section_block(text: str, heading_aliases: tuple[str, ...]) -> str:
    lines = text.splitlines()
    capture = False
    collected: list[str] = []
    aliases_low = tuple(a.lower() for a in heading_aliases)
    for raw in lines:
        s = strip_md(raw).strip()
        s_low = s.lower()
        if not capture:
            if any(s_low == a or s_low.startswith(a + ":") or s_low.startswith(a + "：") for a in aliases_low):
                capture = True
                collected.append(raw)
            continue
        if (
            ALL_CAPS_HEADING_RE.match(s)
            or re.match(r"^[一二三四五六七八九十]+、", s)
            or s.startswith("---")
            or s.startswith("# ")
        ) and not any(s_low.startswith(a) for a in aliases_low):
            break
        collected.append(raw)
    return "\n".join(collected)


def extract_score(text: str) -> str:
    # Prefer scoring section if present.
    block = _extract_section_block(
        text,
        ("SCORING SUMMARY AND CAP RULES", "SCORING SUMMARY", "九、量化评分与上限规则"),
    )
    search_targets = (block, text) if block else (text,)

    for target in search_targets:
        clean_target = re.sub(r"[*_`]+", "", target)
        tm = SCORE_TABLE_RE.search(clean_target)
        if tm:
            val = float(tm.group(1))
            if 0.0 <= val <= 100.0:
                return f"{val:.1f}/100"
        for pattern in SCORE_PATTERNS:
            for match in pattern.finditer(clean_target):
                val = float(match.group(1))
                if 0.0 <= val <= 100.0:
                    return f"{val:.1f}/100"
    return "not_found"


def _classify_rec_phrase(raw_value: str) -> str:
    val = strip_md(raw_value)
    val_low = val.lower()

    # Negative / reject checks MUST run first to avoid polarity reversal.
    if re.search(
        r"\b(?:c\s+)?(?:not\s+funded|not\s+fundable|not\s+recommended|cannot\s+be\s+recommended|do\s+not\s+fund)\b",
        val_low,
    ):
        return "not funded"
    if re.search(r"不予资助|不建议资助|不建议支持|不建议本轮资助|建议不资助|暂缓资助|不建议优先资助", val):
        return "不予资助"
    if re.search(r"未达到(?:优先资助|可资助)|尚未达到(?:优先资助|可资助)", val):
        return "not_found"

    # Guard against option-list lines listing multiple options together.
    if ("A." in val and "B." in val) or ("A、" in val and "B、" in val):
        return "not_found"
    if ("priority funding" in val_low and "fundable" in val_low) or (
        "优先资助" in val and ("可资助" in val or "可以资助" in val or "不予资助" in val)
    ):
        return "not_found"

    # Positive / priority checks with negative-prefix guards.
    m_zh_prio = re.search(r"优先资助", val)
    if m_zh_prio and not any(neg in val[max(0, m_zh_prio.start() - 6) : m_zh_prio.start()] for neg in NEG_BEFORE_ZH):
        return "优先资助"

    m_zh_fund = re.search(r"可资助|可以资助|建议资助", val)
    if m_zh_fund and not any(neg in val[max(0, m_zh_fund.start() - 6) : m_zh_fund.start()] for neg in NEG_BEFORE_ZH):
        return "可资助"

    if re.search(r"(?<!not\s)(?<!cannot\sbe\s)\bpriority\s+funding\b", val_low):
        return "priority funding"
    if re.search(r"(?<!not\s)\bfundable\b", val_low):
        return "fundable"
    if re.search(r"(?<!not\s)(?<!cannot\sbe\s)\brecommended\b", val_low):
        return "recommended"
    return "not_found"


def extract_recommendation(text: str) -> str:
    # Pass 1: explicit decision key/value lines (including Markdown bold stripped cleanly).
    lines = text.splitlines()
    for idx, raw in enumerate(lines):
        cleaned = strip_md(raw).strip()
        if not cleaned:
            continue
        if "choose one" in cleaned.lower():
            continue
        m = REC_KEY_RE.match(cleaned)
        if m:
            hit = _classify_rec_phrase(m.group(1))
            if hit != "not_found":
                return hit
        if REC_STANDALONE_HEADING_RE.match(cleaned):
            # Look at the next 1-3 non-empty lines under standalone heading.
            looked = 0
            for nxt in lines[idx + 1 :]:
                ns = strip_md(nxt).strip()
                if not ns:
                    continue
                looked += 1
                m_sub = REC_KEY_RE.match(ns)
                candidate = m_sub.group(1) if m_sub else ns
                hit = _classify_rec_phrase(candidate)
                if hit != "not_found":
                    return hit
                if looked >= 3:
                    break

    # Pass 2: scoped only to decision blocks — NEVER unrestricted whole-body prose!
    for block_names in (
        ("FUNDING OPINION", "资助意见"),
        ("FUNDING RECOMMENDATION", "十三、资助建议与理由", "资助建议"),
        ("KILL-MODE DECISION", "十二、KILL-MODE 内部决策"),
        ("SCORING SUMMARY AND CAP RULES", "九、量化评分与上限规则"),
    ):
        block = _extract_section_block(text, block_names)
        if not block:
            continue
        for raw in block.splitlines():
            cleaned = strip_md(raw).strip()
            if not cleaned or "choose one" in cleaned.lower():
                continue
            hit = _classify_rec_phrase(cleaned)
            if hit != "not_found":
                return hit
    return "not_found"


def _extract_field_value(text: str, patterns: tuple[str, ...]) -> str:
    clean = re.sub(r"[*_`]+", "", text)
    for pat in patterns:
        m = re.search(pat, clean, flags=re.I | re.M)
        if m:
            return m.group(1).strip()
    return ""


def extract_legacy_metadata(text: str) -> dict[str, str]:
    return {
        "grade_before_cap": _extract_field_value(
            text,
            (
                r"(?:grade before cap rules|封顶前等级)\s*[:：]\s*([ABC]|BLOCKED_ETHICS)",
            ),
        ),
        "final_grade_after_cap": _extract_field_value(
            text,
            (
                r"(?:final grade after cap rules|封顶后资助等级|封顶后最终等级)\s*[:：]\s*([ABC]|BLOCKED_ETHICS)",
                r"Final A/B/C grade\s*[:：]\s*([ABC])",
            ),
        ),
        "cap_rules_triggered": _extract_field_value(
            text,
            (
                r"(?:cap rules triggered|触发的上限规则)\s*[:：]\s*(.+)",
            ),
        ),
        "ethics_gate": _extract_field_value(
            text,
            (
                r"ETHICS AND COMPLIANCE GATE\s*[\r\n]+[-* ]*(?:Status\s*[:：]\s*)?(PASS|CONCERN|BLOCKER)",
                r"伦理与合规门禁\s*[\r\n]+[-* ]*状态\s*[:：]\s*(PASS|CONCERN|BLOCKER)",
            ),
        ).upper(),
        "research_attribute": _extract_field_value(
            text,
            (
                r"(?:Rubric used|使用量表)\s*[:：]\s*(free_exploration|goal_oriented)",
            ),
        ).lower(),
    }


def classify_artifact(text: str, header: dict[str, str], read_error: str | None = None, role: str = "") -> tuple[str, str]:
    if read_error:
        return "unreadable", read_error

    chars = compact_chars(text)
    if chars == 0:
        return "placeholder_or_incomplete", "empty"

    # Cache is supplementary; never veto a proposal because a cache is concise!
    if role == "review_cache":
        return "cache_note", f"chars={chars}"

    status = header.get("status", "").lower()
    execution_mode = header.get("execution_mode", "").lower()
    skill_result = header.get("skill_call_result", "").lower()
    attempted = header.get("attempted_skill_call", "").lower()

    # Check protocol_violation strictly in structured header fields (never body prose!).
    if status == "completed_with_protocol_violation" or header.get("protocol_violation", "").lower() == "yes":
        return "protocol_violation", f"header_status={status}; chars={chars}"

    if status in {"pending", "partial", "blocked"}:
        return "placeholder_or_incomplete", f"status={status}; chars={chars}"

    # Completed fallback without attempting skill call is a violation unless runtime_not_supported.
    if status == "completed" and attempted == "no" and skill_result != "runtime_not_supported":
        return "protocol_violation", f"attempted=no,result={skill_result}; chars={chars}"

    lower = text.lower()
    placeholder_hits = sum(1 for marker in PLACEHOLDER_MARKERS if marker.lower() in lower)
    if placeholder_hits and not (status == "completed" and chars >= 600 and placeholder_hits == 1 and "待补全" in lower):
        return "placeholder_or_incomplete", f"placeholder_markers={placeholder_hits}; chars={chars}"

    if execution_mode == "explicit_skill_call" and skill_result == "success" and status == "completed":
        return "explicit_skill_call", f"chars={chars}"

    if execution_mode == "fallback_agent_role" and status == "completed" and chars >= 100:
        return "fallback_agent_role", f"chars={chars}"

    if attempted == "yes" and skill_result in FALLBACK_RESULT_VALUES and status == "completed" and chars >= 100:
        return "fallback_agent_role", f"skill_call_result={skill_result}; chars={chars}"

    if status == "completed" and skill_result == "runtime_not_supported" and chars >= 100:
        return "fallback_agent_role", f"runtime_not_supported; chars={chars}"

    if header and status == "completed":
        return "documented_nonstandard", f"execution_mode={execution_mode or 'missing'}; chars={chars}"

    if chars >= 1200:
        return "unknown_or_unverified", f"chars={chars}"

    return "placeholder_or_incomplete", f"thin_file; chars={chars}"


@dataclass
class ArtifactInfo:
    role: str
    rel_path: str
    importance: str
    path: Path
    chars: int
    classification: str
    note: str
    header: dict[str, str]
    score: str
    recommendation: str
    extra: dict[str, str] = field(default_factory=dict)


@dataclass
class ProposalRecord:
    name: str
    candidate_dir: Path
    source_format: str  # "v1.0.0_json" | "legacy_txt" | "unreadable"
    workflow_status: str
    input_quality: str  # Q1 | Q2 | Q3 | Q4
    input_quality_note: str
    proposal_title: str = ""
    research_attribute: str = "unclear"
    rubric_used: str = ""
    mismatch_level: str = ""
    source_score: float | None = None
    grade_before_cap: str = ""
    cap_rules_triggered: list[str] = field(default_factory=list)
    final_funding_grade: str = ""
    comprehensive_evaluation: str = ""
    ethics_gate: str = ""
    recommendation_final: str = "not_found"
    recommendation_submitted: str = "not_found"
    decision_defect_count: int = 0
    structural_flaw_count: int = 0
    visual_audit_mode: str = ""
    verified_citation_count: int | None = None
    execution_mode_summary: str = ""
    flags: list[str] = field(default_factory=list)
    artifacts: list[ArtifactInfo] = field(default_factory=list)


def _rec_polarity(rec: str) -> str:
    r = rec.lower()
    if r in {"not funded", "不予资助"}:
        return "C"
    if r in {"priority funding", "优先资助"}:
        return "A"
    if r in {"fundable", "recommended", "可资助"}:
        return "B"
    return ""


def _parse_v1_json_candidate(candidate: Path, record_path: Path) -> ProposalRecord:
    text, err = read_text_safe(record_path)
    if err:
        return ProposalRecord(
            name=candidate.name,
            candidate_dir=candidate,
            source_format="unreadable",
            workflow_status="unreadable_json",
            input_quality="Q4",
            input_quality_note=f"unreadable review_record.json: {err}",
        )
    try:
        data = json.loads(text)
    except Exception as exc:
        return ProposalRecord(
            name=candidate.name,
            candidate_dir=candidate,
            source_format="v1.0.0_json",
            workflow_status="invalid_json",
            input_quality="Q4",
            input_quality_note=f"JSON parse error: {exc}",
        )

    validation_ok = True
    val_errors: list[str] = []
    normalized = data
    if validate_and_score is not None:
        validation_ok, val_errors, normalized = validate_and_score(data)

    det = normalized.get("deterministic_results", {}) or {}
    attr = normalized.get("research_attribute", {}) or {}
    ethics = normalized.get("ethics_gate", {}) or {}
    kill = normalized.get("kill_mode", {}) or {}
    visual = normalized.get("visual_audit", {}) or {}
    lit = normalized.get("literature_audit", {}) or {}
    prov = normalized.get("provenance", {}) or {}

    has_05 = (candidate / "review" / "05_final_review.txt").exists()
    has_06 = (candidate / "review" / "06_submitted_review_comment.txt").exists()
    ethics_status = str(ethics.get("status", ""))
    final_grade = str(det.get("final_funding_grade", ""))
    comp_eval = str(det.get("comprehensive_evaluation", ""))
    score_val = det.get("total_weighted_score")
    score_f = float(score_val) if isinstance(score_val, (int, float)) else None

    flags: list[str] = []
    if not validation_ok:
        flags.append(f"validation_errors={len(val_errors)}")
    if not has_05:
        flags.append("missing_05_final_review")
    if not has_06:
        flags.append("missing_06_submitted_comment")
    if visual.get("mode") == "text_only":
        flags.append("text_only_visual_limitation")
    if ethics_status == "BLOCKER":
        flags.append("ethics_blocker")
    if det.get("cap_rules_applied"):
        flags.append("cap_rule_triggered")
    if normalized.get("body_pages_over_30"):
        flags.append("body_pages_over_30")

    if ethics_status == "BLOCKER":
        iq, iq_note = "Q4", "ETHICS BLOCKER halts normal ranking; human escalation required"
    elif not validation_ok:
        iq, iq_note = "Q3", f"v1.0.0 review_record.json failed validation ({'; '.join(val_errors[:3])})"
    elif has_05 and has_06 and visual.get("mode") == "multimodal_key_pages":
        iq, iq_note = "Q1", "validated v1.0.0 JSON with 05/06 and multimodal key-page audit"
    elif has_05 and has_06:
        iq, iq_note = "Q2", "validated v1.0.0 JSON with 05/06 (text_only visual limitation)"
    else:
        iq, iq_note = "Q3", "validated v1.0.0 JSON missing rendered 05 or 06"

    return ProposalRecord(
        name=candidate.name,
        candidate_dir=candidate,
        source_format="v1.0.0_json",
        workflow_status="v1.0.0_complete" if (validation_ok and has_05 and has_06) else "v1.0.0_partial",
        input_quality=iq,
        input_quality_note=iq_note,
        proposal_title=str(normalized.get("proposal_title", "")),
        research_attribute=str(normalized.get("rubric_used") or attr.get("workflow_inferred") or "unclear"),
        rubric_used=str(normalized.get("rubric_used", "")),
        mismatch_level=str(attr.get("mismatch_level", "")),
        source_score=score_f,
        grade_before_cap=str(det.get("grade_before_cap", "")),
        cap_rules_triggered=list(det.get("cap_rules_applied", [])),
        final_funding_grade=final_grade,
        comprehensive_evaluation=comp_eval,
        ethics_gate=ethics_status,
        recommendation_final=str(det.get("funding_opinion_label", "not_found")),
        recommendation_submitted=str(det.get("funding_opinion_label", "not_found")),
        decision_defect_count=len(kill.get("decision_level_defects", [])),
        structural_flaw_count=len(kill.get("structural_flaws", [])),
        visual_audit_mode=str(visual.get("mode", "")),
        verified_citation_count=int(lit.get("verified_citation_count", 0)) if isinstance(lit.get("verified_citation_count"), int) else None,
        execution_mode_summary=str(prov.get("execution_topology", "v1.0.0")),
        flags=flags,
    )


def find_candidate_dirs(root: Path, recursive: bool = False) -> list[Path]:
    candidates: set[Path] = set()
    marker_files = ("review_record.json", "05_final_review.txt", "04_final_review.txt")

    def _is_candidate_dir(p: Path) -> bool:
        if not p.is_dir() or p.name.lower() in EXCLUDE_DIR_NAMES:
            return False
        if (p / "review" / "review_record.json").exists() or (p / "review" / "05_final_review.txt").exists():
            return True
        if (p / "review" / "04_final_review.txt").exists() or (p / "05_final_review.txt").exists():
            return True
        if (p / "04_final_review.txt").exists():
            return True
        return p.name.startswith(("nsfc-review-", "nsfc_review_"))

    for entry in root.iterdir():
        if _is_candidate_dir(entry):
            candidates.add(entry.resolve())

    if recursive:
        for marker in marker_files:
            for found in root.rglob(marker):
                parts_low = {pt.lower() for pt in found.parts}
                if parts_low & EXCLUDE_DIR_NAMES:
                    continue
                parent = found.parent.parent if found.parent.name == "review" else found.parent
                if parent.is_dir() and parent.resolve() != root.resolve():
                    candidates.add(parent.resolve())

    return sorted(candidates, key=lambda p: str(p).lower())


def find_legacy_artifacts(candidate: Path) -> list[ArtifactInfo]:
    found: list[ArtifactInfo] = []
    seen_paths: set[Path] = set()
    seen_roles: set[str] = set()
    for role, rel_path, importance in ARTIFACTS:
        if role in seen_roles:
            continue
        path = candidate / rel_path
        if not path.exists() or not path.is_file():
            continue
        resolved = path.resolve()
        if resolved in seen_paths:
            continue
        text, read_err = read_text_safe(resolved)
        header = {} if read_err else parse_provenance_header(text)
        cls, note = classify_artifact(text, header, read_error=read_err, role=role)
        extra = extract_legacy_metadata(text) if role in {"final_review", "legacy_final_review", "submitted_comment"} else {}
        found.append(
            ArtifactInfo(
                role=role,
                rel_path=rel_path,
                importance=importance,
                path=resolved,
                chars=0 if read_err else compact_chars(text),
                classification=cls,
                note=note,
                header=header,
                score="not_found" if read_err else extract_score(text),
                recommendation="not_found" if read_err else extract_recommendation(text),
                extra=extra,
            )
        )
        seen_paths.add(resolved)
        seen_roles.add(role)

    # Ignore stale 04_final_review.txt when 05_final_review.txt exists.
    if "final_review" in seen_roles:
        found = [a for a in found if a.role != "legacy_final_review"]

    if any(a.role in REQUIRED_STAGE_NAMES or a.role == "legacy_final_review" for a in found):
        return found

    for path in sorted(candidate.rglob("*.txt"), key=lambda p: str(p).lower()):
        if {pt.lower() for pt in path.parts} & EXCLUDE_DIR_NAMES:
            continue
        if path.name.lower().startswith("nsfc_review_ranking_"):
            continue
        resolved = path.resolve()
        if resolved in seen_paths:
            continue
        text, read_err = read_text_safe(resolved)
        header = {} if read_err else parse_provenance_header(text)
        cls, note = classify_artifact(text, header, read_error=read_err, role="unmapped_txt")
        found.append(
            ArtifactInfo(
                role="unmapped_txt",
                rel_path=str(path.relative_to(candidate)),
                importance="fallback_scan",
                path=resolved,
                chars=0 if read_err else compact_chars(text),
                classification=cls,
                note=note,
                header=header,
                score="not_found" if read_err else extract_score(text),
                recommendation="not_found" if read_err else extract_recommendation(text),
            )
        )
        seen_paths.add(resolved)
    return found


def _parse_legacy_candidate(candidate: Path) -> ProposalRecord:
    artifacts = find_legacy_artifacts(candidate)
    # Exclude supplementary cache_note from veto / stage completeness logic.
    evaluated = [a for a in artifacts if a.role != "review_cache"]
    by_role = {a.role: a for a in evaluated}
    missing = sorted(role for role in REQUIRED_STAGE_NAMES if role not in by_role)

    final = by_role.get("final_review") or by_role.get("legacy_final_review")
    submitted = by_role.get("submitted_comment")
    score_f: float | None = None
    if final and final.score != "not_found":
        try:
            score_f = float(final.score.split("/", 1)[0])
        except ValueError:
            score_f = None

    meta = final.extra if final else {}
    ethics_gate = meta.get("ethics_gate", "")
    flags: list[str] = []
    if ethics_gate == "BLOCKER":
        flags.append("ethics_blocker")
    if final and submitted:
        p5 = _rec_polarity(final.recommendation)
        p6 = _rec_polarity(submitted.recommendation)
        if p5 and p6 and p5 != p6:
            flags.append(f"05_vs_06_mismatch({p5} vs {p6})")

    # Quality labeling using Q1-Q4 (never colliding with scientific A/B/C/D).
    major = [a for a in evaluated if a.role in REQUIRED_STAGE_NAMES]
    if not evaluated:
        iq, iq_note, wf = "Q4", "no review artifacts found", "missing_review_artifacts"
    elif ethics_gate == "BLOCKER":
        iq, iq_note, wf = "Q4", "ETHICS BLOCKER halts ranking", "blocked_ethics"
    elif any(a.classification == "unreadable" for a in evaluated):
        iq, iq_note, wf = "Q4", "one or more artifacts unreadable", "unreadable"
    elif final is None or final.classification == "placeholder_or_incomplete":
        iq, iq_note, wf = "Q4", "final review missing or placeholder/incomplete", "incomplete_review"
    elif any(a.classification == "placeholder_or_incomplete" for a in major):
        iq, iq_note, wf = "Q4", "one or more required stage files are placeholders/incomplete", "incomplete_review"
    elif any(a.classification == "protocol_violation" for a in major):
        iq, iq_note, wf = "Q3", "one or more stages record protocol_violation", "v0.5.7_with_violation"
    elif final.role == "legacy_final_review":
        iq, iq_note, wf = "Q3", "legacy 04_final_review.txt input", "legacy_final_review"
    elif missing:
        iq, iq_note, wf = "Q3", "missing stages: " + ",".join(missing), "partial_review_artifacts"
    elif all(a.classification == "explicit_skill_call" for a in major):
        iq, iq_note, wf = "Q1", "complete legacy 01-06 with explicit supporting-skill provenance", "v0.5.7_complete"
    elif all(a.classification in {"explicit_skill_call", "fallback_agent_role", "documented_nonstandard"} for a in major):
        iq, iq_note, wf = "Q2", "complete legacy 01-06 with documented fallback/nonstandard provenance", "v0.5.7_complete"
    else:
        iq, iq_note, wf = "Q3", "complete legacy files with unknown/unverified provenance", "v0.5.7_unverified"

    exec_modes = sorted({a.classification for a in major})
    cap_text = meta.get("cap_rules_triggered", "")
    cap_list = [cap_text] if cap_text and cap_text.lower() not in {"none", "无"} else []

    return ProposalRecord(
        name=candidate.name,
        candidate_dir=candidate,
        source_format="legacy_txt",
        workflow_status=wf,
        input_quality=iq,
        input_quality_note=iq_note,
        research_attribute=meta.get("research_attribute") or "unclear",
        rubric_used=meta.get("research_attribute") or "",
        source_score=score_f,
        grade_before_cap=meta.get("grade_before_cap", ""),
        cap_rules_triggered=cap_list,
        final_funding_grade=meta.get("final_grade_after_cap", ""),
        ethics_gate=ethics_gate,
        recommendation_final=final.recommendation if final else "not_found",
        recommendation_submitted=submitted.recommendation if submitted else "not_found",
        execution_mode_summary=",".join(exec_modes),
        flags=flags,
        artifacts=artifacts,
    )


def collect_candidates(
    root: Path | None = None,
    dirs: list[Path] | None = None,
    files: list[Path] | None = None,
    recursive: bool = False,
) -> list[ProposalRecord]:
    candidate_dirs: set[Path] = set()
    if root is not None:
        candidate_dirs.update(find_candidate_dirs(root, recursive=recursive))
    for d in dirs or []:
        if d.is_dir():
            candidate_dirs.add(d.resolve())
    for f in files or []:
        if f.is_file():
            parent = f.parent.parent if f.parent.name == "review" else f.parent
            candidate_dirs.add(parent.resolve())

    records: list[ProposalRecord] = []
    for candidate in sorted(candidate_dirs, key=lambda p: str(p).lower()):
        v1_json = candidate / "review" / "review_record.json"
        if v1_json.exists():
            records.append(_parse_v1_json_candidate(candidate, v1_json))
        else:
            records.append(_parse_legacy_candidate(candidate))
    return records


def _compute_stats(recs: list[ProposalRecord]) -> dict[str, Any]:
    rankable = [r for r in recs if r.input_quality != "Q4"]
    scores = sorted(r.source_score for r in rankable if r.source_score is not None)
    n = len(rankable)

    def _grade_of(r: ProposalRecord) -> str:
        if r.final_funding_grade in {"A", "B", "C"}:
            return r.final_funding_grade
        pol = _rec_polarity(r.recommendation_final)
        if pol:
            return pol
        if r.source_score is not None:
            return "A" if r.source_score >= 80 else ("B" if r.source_score >= 65 else "C")
        return ""

    grades = [_grade_of(r) for r in rankable]
    count_a = sum(1 for g in grades if g == "A")
    count_ab = sum(1 for g in grades if g in {"A", "B"})
    iqr = None
    if len(scores) >= 4:
        qs = statistics.quantiles(scores, n=4)
        iqr = round(qs[2] - qs[0], 2)

    return {
        "total_count": len(recs),
        "rankable_count": n,
        "excluded_q4_count": len(recs) - n,
        "scored_count": len(scores),
        "mean_score": round(statistics.mean(scores), 2) if scores else None,
        "median_score": round(statistics.median(scores), 2) if scores else None,
        "min_score": min(scores) if scores else None,
        "max_score": max(scores) if scores else None,
        "iqr": iqr,
        "grade_A_count": count_a,
        "grade_AB_count": count_ab,
        "grade_A_share": round(count_a / n, 3) if n else None,
        "grade_AB_share": round(count_ab / n, 3) if n else None,
        "cap_triggered_count": sum(1 for r in recs if r.cap_rules_triggered),
        "ethics_blocker_count": sum(1 for r in recs if r.ethics_gate == "BLOCKER"),
    }


def build_digest(records: list[ProposalRecord], source_desc: str, recursive: bool = False) -> dict[str, Any]:
    tracks: dict[str, list[ProposalRecord]] = {
        "free_exploration": [],
        "goal_oriented": [],
        "unclear": [],
    }
    for r in records:
        key = r.research_attribute if r.research_attribute in tracks else "unclear"
        tracks[key].append(r)

    overall_stats = _compute_stats(records)
    warnings: list[str] = []
    if overall_stats["rankable_count"] >= 4:
        if (overall_stats["grade_A_share"] or 0.0) > 0.15:
            warnings.append(
                f"PANEL_INFLATION_WARNING: grade A share is {overall_stats['grade_A_share']*100:.1f}% "
                "(formal NSFC panel reference typically targets <=10%-15%)."
            )
        if (overall_stats["grade_AB_share"] or 0.0) > 0.35:
            warnings.append(
                f"PANEL_INFLATION_WARNING: grade A+B share is {overall_stats['grade_AB_share']*100:.1f}% "
                "(formal NSFC panel reference typically targets <=30%-35%)."
            )

    # Check severity drift between v1.0.0 JSON and legacy TXT reviews.
    v1_scores = [r.source_score for r in records if r.source_format == "v1.0.0_json" and r.source_score is not None and r.input_quality != "Q4"]
    leg_scores = [r.source_score for r in records if r.source_format == "legacy_txt" and r.source_score is not None and r.input_quality != "Q4"]
    if v1_scores and leg_scores:
        diff = round(statistics.mean(v1_scores) - statistics.mean(leg_scores), 2)
        if abs(diff) >= 5.0:
            warnings.append(
                f"SEVERITY_DRIFT_WARNING: mean score gap between v1.0.0_json and legacy_txt is {diff:+.2f} pts."
            )

    return {
        "scanner_version": SCANNER_VERSION,
        "aligned_with": "nsfc-mianshang-review v1.0.0",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": source_desc,
        "recursive": recursive,
        "overall_stats": overall_stats,
        "track_stats": {k: _compute_stats(v) for k, v in tracks.items()},
        "warnings": warnings,
        "proposals": [
            {
                "name": r.name,
                "dir": str(r.candidate_dir),
                "source_format": r.source_format,
                "workflow_status": r.workflow_status,
                "input_quality": r.input_quality,
                "input_quality_note": r.input_quality_note,
                "proposal_title": r.proposal_title,
                "research_attribute": r.research_attribute,
                "rubric_used": r.rubric_used,
                "mismatch_level": r.mismatch_level,
                "source_score": r.source_score,
                "grade_before_cap": r.grade_before_cap,
                "cap_rules_triggered": r.cap_rules_triggered,
                "final_funding_grade": r.final_funding_grade,
                "comprehensive_evaluation": r.comprehensive_evaluation,
                "ethics_gate": r.ethics_gate,
                "recommendation_final": r.recommendation_final,
                "recommendation_submitted": r.recommendation_submitted,
                "decision_defect_count": r.decision_defect_count,
                "structural_flaw_count": r.structural_flaw_count,
                "visual_audit_mode": r.visual_audit_mode,
                "verified_citation_count": r.verified_citation_count,
                "execution_mode_summary": r.execution_mode_summary,
                "flags": r.flags,
            }
            for r in records
        ],
    }


def render_inventory_txt(digest: dict[str, Any]) -> str:
    overall = digest["overall_stats"]
    lines = [
        "NSFC REVIEW RANKING INVENTORY",
        f"scanner_version: {digest['scanner_version']}",
        f"aligned_with: {digest['aligned_with']}",
        f"source: {digest['source']}",
        f"recursive: {digest['recursive']}",
        f"generated_at: {digest['generated_at']}",
        "",
        "BATCH SUMMARY",
        f"total_count: {overall['total_count']} | rankable: {overall['rankable_count']} | excluded_Q4: {overall['excluded_q4_count']}",
        f"mean_score: {overall['mean_score']} | median: {overall['median_score']} | iqr: {overall['iqr']}",
        f"grade_A_share: {overall['grade_A_share']} | grade_AB_share: {overall['grade_AB_share']}",
        f"cap_triggered: {overall['cap_triggered_count']} | ethics_blockers: {overall['ethics_blocker_count']}",
    ]
    if digest["warnings"]:
        lines.append("")
        lines.append("DIAGNOSTIC WARNINGS")
        for w in digest["warnings"]:
            lines.append(f"- {w}")
    lines.append("")

    proposals = digest["proposals"]
    if not proposals:
        lines.append("No review directories found.")
        return "\n".join(lines) + "\n"

    for idx, p in enumerate(proposals, start=1):
        lines.extend(
            [
                f"[{idx}] {p['name']}",
                f"dir: {p['dir']}",
                f"source_format: {p['source_format']} | workflow_status: {p['workflow_status']}",
                f"input_quality: {p['input_quality']} ({p['input_quality_note']})",
                f"research_attribute: {p['research_attribute']} | mismatch: {p['mismatch_level'] or 'n/a'}",
                f"source_score: {p['source_score'] if p['source_score'] is not None else 'not_found'}",
                f"grade_before_cap: {p['grade_before_cap'] or 'n/a'} | final_funding_grade: {p['final_funding_grade'] or 'n/a'} | comprehensive_evaluation: {p['comprehensive_evaluation'] or 'n/a'}",
                f"cap_rules_triggered: {', '.join(p['cap_rules_triggered']) if p['cap_rules_triggered'] else 'none'}",
                f"ethics_gate: {p['ethics_gate'] or 'n/a'}",
                f"recommendation_final: {p['recommendation_final']} | recommendation_submitted: {p['recommendation_submitted']}",
                f"flags: {', '.join(p['flags']) if p['flags'] else 'none'}",
                "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Collect NSFC review outputs into inventory TXT + ranking_digest.json (v1.0.0).")
    parser.add_argument("--root", default=None, help="Root folder containing review result folders.")
    parser.add_argument("--dir", action="append", default=None, help="Specific review folder (repeatable).")
    parser.add_argument("--files", action="append", default=None, help="Specific review file (repeatable).")
    parser.add_argument("--out", default=None, help="Output inventory TXT path.")
    parser.add_argument("--json-out", default=None, help="Output ranking digest JSON path.")
    parser.add_argument("--recursive", action="store_true", help="Recursively discover nested review folders.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.root and not args.dir and not args.files:
        safe_print("Provide at least one of --root, --dir, or --files.", stream=sys.stderr)
        return 2

    root = Path(args.root).expanduser().resolve() if args.root else None
    if root is not None and (not root.exists() or not root.is_dir()):
        safe_print(f"Root folder not found or not a directory: {root}", stream=sys.stderr)
        return 2

    dirs = [Path(d).expanduser().resolve() for d in (args.dir or [])]
    files = [Path(f).expanduser().resolve() for f in (args.files or [])]
    records = collect_candidates(root=root, dirs=dirs, files=files, recursive=args.recursive)

    anchor = root or (dirs[0].parent if dirs else files[0].parent)
    out_txt = Path(args.out).expanduser().resolve() if args.out else anchor / "nsfc_review_ranking_inventory.txt"
    out_json = Path(args.json_out).expanduser().resolve() if args.json_out else out_txt.with_suffix(".json")

    digest = build_digest(records, source_desc=str(root or anchor), recursive=args.recursive)
    txt = render_inventory_txt(digest)

    out_txt.parent.mkdir(parents=True, exist_ok=True)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_txt.write_text(txt, encoding="utf-8", newline="\n")
    out_json.write_text(json.dumps(digest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    safe_print(txt)
    safe_print(f"json_digest: {out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
