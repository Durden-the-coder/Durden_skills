#!/usr/bin/env python
"""Deterministic scorer, cap-rule enforcer, and schema validator for NSFC review records.

Pure Python standard library. Reads UTF-8/UTF-8-BOM JSON, validates required fields,
closed enums, exact rubric weights, placeholders, and clean-form constraints, then
computes weighted points, cap-rule effects, final A/B/C funding grade, and 4-tier
A/B/C/D comprehensive evaluation.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


SCHEMA_VERSION = "1.0.0"
WORKFLOW_VERSION = "1.0.0"

RUBRICS: dict[str, list[tuple[str, float]]] = {
    "free_exploration": [
        ("Scientific question and originality", 30.0),
        ("Literature novelty and field positioning", 20.0),
        ("Mechanistic hypothesis and logical closure", 20.0),
        ("Technical route and key experimental design", 15.0),
        ("Preliminary basis, feasibility, and risk control", 15.0),
    ],
    "goal_oriented": [
        ("Need-bottleneck-basic-science match", 25.0),
        ("Mechanistic chain and bottleneck explanatory power", 25.0),
        ("Basic-research nature and translational boundary", 15.0),
        ("Difference from literature/existing solutions and innovation", 15.0),
        ("Technical route and key validation design", 10.0),
        ("Preliminary basis, feasibility, and risk control", 10.0),
    ],
}

CAP_RULE_LIMITS: dict[str, str] = {
    "cap_unclear_question": "B",
    "cap_novelty_covered_moderate": "B",
    "cap_novelty_covered_severe": "C",
    "cap_route_mismatch": "C",
    "cap_weak_basis_moderate": "B",
    "cap_weak_basis_severe": "C",
    "cap_goal_chain_broken_moderate": "B",
    "cap_goal_chain_broken_severe": "C",
    "cap_applied_not_basic": "C",
    "cap_ethics_blocker": "BLOCKED_ETHICS",
    "cap_two_structural_flaws": "C",
    "cap_one_critical_defect": "C",
    "cap_attr_mismatch_moderate": "B",
    "cap_attr_mismatch_severe": "C",
}

CAP_RULE_LABELS_ZH: dict[str, str] = {
    "cap_unclear_question": "核心科学问题不清晰（上限 B）",
    "cap_novelty_covered_moderate": "创新性部分被已有文献覆盖（上限 B）",
    "cap_novelty_covered_severe": "核心创新点被文献严重覆盖或否定（上限 C）",
    "cap_route_mismatch": "技术路线无法检验核心假说（上限 C）",
    "cap_weak_basis_moderate": "前期基础对次要目标支撑偏弱（上限 B）",
    "cap_weak_basis_severe": "前期基础无法支撑关键验证实验（上限 C）",
    "cap_goal_chain_broken_moderate": "目标导向链条存在薄弱环节（上限 B）",
    "cap_goal_chain_broken_severe": "目标导向链条断裂（上限 C）",
    "cap_applied_not_basic": "偏应用开发/工程验证而非基础研究（上限 C）",
    "cap_ethics_blocker": "伦理/合规/保密阻断（停止常规打分）",
    "cap_two_structural_flaws": "存在两项及以上结构性缺陷（默认 C）",
    "cap_one_critical_defect": "存在关键决策级缺陷（通常 C）",
    "cap_attr_mismatch_moderate": "研究属性中度错配（上限 B）",
    "cap_attr_mismatch_severe": "研究属性严重错配（上限 C）",
}

GRADE_RANK = {"A": 3, "B": 2, "C": 1, "BLOCKED_ETHICS": 0}
FUNDING_LABELS = {
    "A": "A 优先资助",
    "B": "B 可资助",
    "C": "C 不予资助",
    "BLOCKED_ETHICS": "BLOCKED_ETHICS",
}
COMPREHENSIVE_LABELS = {
    "A": "A 优",
    "B": "B 良",
    "C": "C 中",
    "D": "D 差",
    "BLOCKED_ETHICS": "BLOCKED_ETHICS",
}

PLACEHOLDER_MARKERS = (
    "To be completed",
    "待补充",
    "待补全",
    "待完成",
    "待填写",
    "<x>/100",
    "TBD",
)

FORBIDDEN_FORM_MARKERS = (
    "NSFC_REVIEW_STAGE_PROVENANCE",
    "KILL-MODE",
    "kill-mode",
    "protocol_violation",
    "cap_unclear_question",
    "cap_novelty_covered",
    "cap_route_mismatch",
    "cap_weak_basis",
    "cap_goal_chain_broken",
    "cap_applied_not_basic",
    "cap_ethics_blocker",
    "cap_two_structural_flaws",
    "cap_one_critical_defect",
    "cap_attr_mismatch",
)

REQUIRED_TOP_KEYS = (
    "schema_version",
    "workflow_version",
    "proposal_id",
    "proposal_title",
    "source_file",
    "outline_era",
    "compliance_mode",
    "research_attribute",
    "ethics_gate",
    "rubric_used",
    "dimension_scores",
    "cap_triggers",
    "kill_mode",
    "visual_audit",
    "literature_audit",
    "evidence_ledger",
    "review_sections",
    "submitted_form_sections",
    "provenance",
)

REQUIRED_REVIEW_SECTIONS = (
    "overall_assessment",
    "main_strengths",
    "innovation_assessment",
    "major_concerns",
    "minor_concerns",
    "feasibility_and_risk",
    "funding_recommendation_rationale",
    "manual_review_reminder",
)

REQUIRED_FORM_SECTIONS = (
    "comprehensive_evaluation_basis",
    "funding_opinion_basis",
    "scientific_evaluation_description",
    "specific_comment_1",
    "specific_comment_2",
    "specific_comment_3",
)

REQUIRED_PROVENANCE_STAGES = (
    "prep",
    "fact_visual",
    "critique",
    "literature",
    "red_team",
    "synthesis",
    "validation",
    "render",
)


def safe_print(text: str, stream: Any = None) -> None:
    target = stream if stream is not None else sys.stdout
    try:
        print(text, file=target)
    except UnicodeEncodeError:
        enc = getattr(target, "encoding", None) or "ascii"
        safe = text.encode(enc, errors="replace").decode(enc, errors="replace")
        print(safe, file=target)


def _walk_strings(obj: Any, path: str = "$") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(obj, str):
        found.append((path, obj))
    elif isinstance(obj, dict):
        for key, value in obj.items():
            found.extend(_walk_strings(value, f"{path}.{key}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.extend(_walk_strings(item, f"{path}[{idx}]"))
    return found


def _grade_from_score(score: float) -> str:
    if score >= 80.0:
        return "A"
    if score >= 65.0:
        return "B"
    return "C"


def _apply_cap(current_grade: str, cap_id: str) -> str:
    limit = CAP_RULE_LIMITS[cap_id]
    if GRADE_RANK[limit] < GRADE_RANK[current_grade]:
        return limit
    return current_grade


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_and_score(record: dict[str, Any], strict: bool = False) -> tuple[bool, list[str], dict[str, Any]]:
    errors: list[str] = []
    if not isinstance(record, dict):
        return False, ["record root must be a JSON object"], {}

    for key in REQUIRED_TOP_KEYS:
        if key not in record:
            errors.append(f"missing required field: {key}")

    if record.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be '{SCHEMA_VERSION}', got {record.get('schema_version')!r}")
    if record.get("workflow_version") != WORKFLOW_VERSION:
        errors.append(f"workflow_version must be '{WORKFLOW_VERSION}', got {record.get('workflow_version')!r}")

    for key in ("proposal_id", "proposal_title", "source_file"):
        if not _is_nonempty_str(record.get(key)):
            errors.append(f"{key} must be a non-empty string")

    if record.get("outline_era") not in {"2026+", "legacy_pre2026", "unknown"}:
        errors.append(f"invalid outline_era: {record.get('outline_era')!r}")

    if record.get("compliance_mode") not in {"applicant_pre_review", "formal_peer_review_offline"}:
        errors.append(f"invalid compliance_mode: {record.get('compliance_mode')!r}")

    attr = record.get("research_attribute")
    mismatch = None
    if not isinstance(attr, dict):
        errors.append("research_attribute must be an object")
    else:
        for key in ("applicant_selected", "workflow_inferred"):
            if attr.get(key) not in {"free_exploration", "goal_oriented", "unclear"}:
                errors.append(f"invalid research_attribute.{key}: {attr.get(key)!r}")
        mismatch = attr.get("mismatch_level")
        if mismatch not in {"None", "Mild", "Moderate", "Severe"}:
            errors.append(f"invalid research_attribute.mismatch_level: {mismatch!r}")
        if not _is_nonempty_str(attr.get("evidence_chain")):
            errors.append("research_attribute.evidence_chain must be non-empty")

    ethics = record.get("ethics_gate")
    ethics_status = None
    if not isinstance(ethics, dict):
        errors.append("ethics_gate must be an object")
    else:
        ethics_status = ethics.get("status")
        if ethics_status not in {"PASS", "CONCERN", "BLOCKER"}:
            errors.append(f"invalid ethics_gate.status: {ethics_status!r}")
        if not isinstance(ethics.get("human_checks_needed"), list):
            errors.append("ethics_gate.human_checks_needed must be a list")
        if not isinstance(ethics.get("aigc_disclosure_note"), str):
            errors.append("ethics_gate.aigc_disclosure_note must be a string")

    rubric_name = record.get("rubric_used")
    if rubric_name not in RUBRICS:
        errors.append(f"invalid rubric_used: {rubric_name!r}")

    dim_scores = record.get("dimension_scores")
    normalized_dims: list[dict[str, Any]] = []
    computed_total: float | None = None
    if rubric_name in RUBRICS:
        expected_dims = RUBRICS[rubric_name]
        expected_map = dict(expected_dims)
        if not isinstance(dim_scores, list):
            errors.append("dimension_scores must be a list")
        else:
            seen_dims: dict[str, dict[str, Any]] = {}
            for idx, item in enumerate(dim_scores):
                if not isinstance(item, dict):
                    errors.append(f"dimension_scores[{idx}] must be an object")
                    continue
                dim_name = item.get("dimension")
                if not _is_nonempty_str(dim_name):
                    errors.append(f"dimension_scores[{idx}].dimension missing")
                    continue
                if dim_name in seen_dims:
                    errors.append(f"duplicate dimension: {dim_name}")
                    continue
                seen_dims[dim_name] = item

            missing_dims = [name for name, _ in expected_dims if name not in seen_dims]
            extra_dims = [name for name in seen_dims if name not in expected_map]
            if missing_dims:
                errors.append("missing rubric dimensions: " + ", ".join(missing_dims))
            if extra_dims:
                errors.append("unexpected rubric dimensions: " + ", ".join(extra_dims))

            weight_sum = 0.0
            weighted_sum = 0.0
            all_dims_numeric = True
            for dim_name, expected_weight in expected_dims:
                item = seen_dims.get(dim_name)
                if item is None:
                    all_dims_numeric = False
                    continue
                raw_weight = item.get("weight")
                if not isinstance(raw_weight, (int, float)) or isinstance(raw_weight, bool):
                    errors.append(f"dimension '{dim_name}' weight must be numeric")
                    all_dims_numeric = False
                    continue
                if abs(float(raw_weight) - expected_weight) > 1e-6:
                    errors.append(
                        f"dimension '{dim_name}' weight mismatch: expected {expected_weight}, got {raw_weight}"
                    )
                raw_score = item.get("raw_score")
                if not isinstance(raw_score, (int, float)) or isinstance(raw_score, bool):
                    errors.append(f"dimension '{dim_name}' raw_score must be numeric")
                    all_dims_numeric = False
                    continue
                raw_score_f = float(raw_score)
                if raw_score_f < 0.0 or raw_score_f > 5.0:
                    errors.append(f"dimension '{dim_name}' raw_score out of range [0,5]: {raw_score_f}")
                    all_dims_numeric = False
                    continue
                if not _is_nonempty_str(item.get("evidence_basis")):
                    errors.append(f"dimension '{dim_name}' evidence_basis must be non-empty")

                w_points = round((raw_score_f / 5.0) * expected_weight, 2)
                weight_sum += float(raw_weight)
                weighted_sum += w_points
                normalized_dims.append(
                    {
                        "dimension": dim_name,
                        "weight": expected_weight,
                        "raw_score": raw_score_f,
                        "weighted_points": w_points,
                        "evidence_basis": str(item.get("evidence_basis", "")).strip(),
                    }
                )
            if not missing_dims and not extra_dims and abs(weight_sum - 100.0) > 1e-6:
                errors.append(f"rubric weights must sum to 100, got {weight_sum}")
            if all_dims_numeric and not missing_dims and not extra_dims:
                computed_total = round(weighted_sum, 1)

    cap_triggers_raw = record.get("cap_triggers")
    cap_triggers: list[str] = []
    if not isinstance(cap_triggers_raw, list):
        errors.append("cap_triggers must be a list")
    else:
        for cap_id in cap_triggers_raw:
            if cap_id not in CAP_RULE_LIMITS:
                errors.append(f"unknown cap_trigger id: {cap_id!r}")
            elif cap_id not in cap_triggers:
                cap_triggers.append(cap_id)

    kill_mode = record.get("kill_mode")
    decision_defects: list[str] = []
    structural_flaws: list[str] = []
    if not isinstance(kill_mode, dict):
        errors.append("kill_mode must be an object")
    else:
        for list_key in ("decision_level_defects", "structural_flaws", "fixable_weaknesses"):
            if not isinstance(kill_mode.get(list_key), list):
                errors.append(f"kill_mode.{list_key} must be a list")
        if isinstance(kill_mode.get("decision_level_defects"), list):
            decision_defects = [str(x).strip() for x in kill_mode["decision_level_defects"] if str(x).strip()]
        if isinstance(kill_mode.get("structural_flaws"), list):
            structural_flaws = [str(x).strip() for x in kill_mode["structural_flaws"] if str(x).strip()]
        if not _is_nonempty_str(kill_mode.get("strict_internal_recommendation")):
            errors.append("kill_mode.strict_internal_recommendation must be non-empty")

    # Auto-enforce implicit cap rules.
    applied_caps = list(cap_triggers)
    if mismatch == "Moderate" and "cap_attr_mismatch_moderate" not in applied_caps:
        applied_caps.append("cap_attr_mismatch_moderate")
    if mismatch == "Severe" and "cap_attr_mismatch_severe" not in applied_caps:
        applied_caps.append("cap_attr_mismatch_severe")
    if len(structural_flaws) >= 2 and "cap_two_structural_flaws" not in applied_caps:
        applied_caps.append("cap_two_structural_flaws")
    if len(decision_defects) >= 1 and "cap_one_critical_defect" not in applied_caps:
        applied_caps.append("cap_one_critical_defect")
    if ethics_status == "BLOCKER" and "cap_ethics_blocker" not in applied_caps:
        applied_caps.append("cap_ethics_blocker")

    visual = record.get("visual_audit")
    if not isinstance(visual, dict):
        errors.append("visual_audit must be an object")
    else:
        if visual.get("mode") not in {"multimodal_key_pages", "text_only"}:
            errors.append(f"invalid visual_audit.mode: {visual.get('mode')!r}")
        for lk in ("pages_audited", "key_findings", "manual_visual_checks_remaining"):
            if not isinstance(visual.get(lk), list):
                errors.append(f"visual_audit.{lk} must be a list")

    lit = record.get("literature_audit")
    if not isinstance(lit, dict):
        errors.append("literature_audit must be an object")
    else:
        if not isinstance(lit.get("search_channels"), list):
            errors.append("literature_audit.search_channels must be a list")
        if not _is_nonempty_str(lit.get("novelty_verdict")):
            errors.append("literature_audit.novelty_verdict must be non-empty")
        for nk in ("verified_citation_count", "retracted_or_erratum_flagged"):
            val = lit.get(nk)
            if not isinstance(val, int) or isinstance(val, bool) or val < 0:
                errors.append(f"literature_audit.{nk} must be a non-negative integer")

    ledger = record.get("evidence_ledger")
    if not isinstance(ledger, list):
        errors.append("evidence_ledger must be a list")
    else:
        for idx, entry in enumerate(ledger):
            if not isinstance(entry, dict):
                errors.append(f"evidence_ledger[{idx}] must be an object")
                continue
            for key in ("claim_id", "location"):
                if not _is_nonempty_str(entry.get(key)):
                    errors.append(f"evidence_ledger[{idx}].{key} must be non-empty")
            if entry.get("source_type") not in {"text", "figure", "table", "literature"}:
                errors.append(f"evidence_ledger[{idx}].source_type invalid: {entry.get('source_type')!r}")
            if entry.get("verification_status") not in {"verified", "unverified", "contradicted"}:
                errors.append(
                    f"evidence_ledger[{idx}].verification_status invalid: {entry.get('verification_status')!r}"
                )

    review_sections = record.get("review_sections")
    if not isinstance(review_sections, dict):
        errors.append("review_sections must be an object")
    else:
        for key in REQUIRED_REVIEW_SECTIONS:
            val = review_sections.get(key)
            if key in {"main_strengths", "manual_review_reminder"}:
                if not isinstance(val, list) or not any(_is_nonempty_str(x) for x in val):
                    errors.append(f"review_sections.{key} must be a non-empty list of strings")
            elif key in {"major_concerns", "minor_concerns"}:
                if not isinstance(val, list):
                    errors.append(f"review_sections.{key} must be a list")
            elif not _is_nonempty_str(val):
                errors.append(f"review_sections.{key} must be a non-empty string")

    form_sections = record.get("submitted_form_sections")
    if not isinstance(form_sections, dict):
        errors.append("submitted_form_sections must be an object")
    else:
        for key in REQUIRED_FORM_SECTIONS:
            val = form_sections.get(key)
            if not _is_nonempty_str(val):
                errors.append(f"submitted_form_sections.{key} must be a non-empty string")
            else:
                for forbidden in FORBIDDEN_FORM_MARKERS:
                    if forbidden in val:
                        errors.append(
                            f"submitted_form_sections.{key} leaks forbidden internal marker: {forbidden}"
                        )

    provenance = record.get("provenance")
    if not isinstance(provenance, dict):
        errors.append("provenance must be an object")
    else:
        if not _is_nonempty_str(provenance.get("runtime_harness")):
            errors.append("provenance.runtime_harness must be non-empty")
        if provenance.get("execution_topology") not in {"parallel_subagents", "run_workflow", "sequential_isolated"}:
            errors.append(f"invalid provenance.execution_topology: {provenance.get('execution_topology')!r}")
        if not _is_nonempty_str(provenance.get("generated_at")):
            errors.append("provenance.generated_at must be non-empty")
        stages = provenance.get("stages")
        if not isinstance(stages, dict):
            errors.append("provenance.stages must be an object")
        else:
            for stage_key in REQUIRED_PROVENANCE_STAGES:
                if stage_key not in stages:
                    errors.append(f"provenance.stages missing '{stage_key}'")

    # Global placeholder scan (exclude deterministic_results since script fills it).
    scan_copy = {k: v for k, v in record.items() if k != "deterministic_results"}
    for json_path, text_val in _walk_strings(scan_copy):
        for marker in PLACEHOLDER_MARKERS:
            if marker.lower() in text_val.lower():
                errors.append(f"placeholder '{marker}' found at {json_path}")
                break

    if strict and isinstance(ledger, list) and len(ledger) == 0:
        errors.append("strict mode: evidence_ledger must not be empty")

    # Compute deterministic_results even if minor prose errors remain? Only finalize when score/caps valid.
    override_reason = None
    existing_det = record.get("deterministic_results")
    if isinstance(existing_det, dict):
        reason = existing_det.get("comprehensive_override_reason")
        if _is_nonempty_str(reason):
            override_reason = reason.strip()

    deterministic: dict[str, Any] = {}
    if ethics_status == "BLOCKER" or "cap_ethics_blocker" in applied_caps:
        deterministic = {
            "scoring_halted": True,
            "total_weighted_score": None,
            "grade_before_cap": "BLOCKED_ETHICS",
            "cap_rules_applied": applied_caps,
            "final_funding_grade": "BLOCKED_ETHICS",
            "comprehensive_evaluation": "BLOCKED_ETHICS",
            "funding_opinion_label": FUNDING_LABELS["BLOCKED_ETHICS"],
            "comprehensive_evaluation_label": COMPREHENSIVE_LABELS["BLOCKED_ETHICS"],
            "comprehensive_override_reason": override_reason,
        }
    elif computed_total is not None:
        grade_before = _grade_from_score(computed_total)
        final_grade = grade_before
        for cap_id in applied_caps:
            final_grade = _apply_cap(final_grade, cap_id)

        if final_grade == "A":
            comp_eval = "A"
        elif final_grade == "B":
            comp_eval = "B"
        else:
            if computed_total < 50.0 or any(
                c in applied_caps for c in ("cap_applied_not_basic", "cap_route_mismatch")
            ):
                comp_eval = "D"
            else:
                comp_eval = "C"

        # Allow explicit justified override strictly between C and D when not blocked.
        if override_reason and isinstance(existing_det, dict):
            req_comp = existing_det.get("comprehensive_evaluation")
            if final_grade == "C" and req_comp in {"C", "D"}:
                comp_eval = req_comp

        deterministic = {
            "scoring_halted": False,
            "total_weighted_score": computed_total,
            "grade_before_cap": grade_before,
            "cap_rules_applied": applied_caps,
            "final_funding_grade": final_grade,
            "comprehensive_evaluation": comp_eval,
            "funding_opinion_label": FUNDING_LABELS[final_grade],
            "comprehensive_evaluation_label": COMPREHENSIVE_LABELS[comp_eval],
            "comprehensive_override_reason": override_reason,
        }

    normalized = dict(record)
    if normalized_dims:
        normalized["dimension_scores"] = normalized_dims
    normalized["cap_triggers"] = applied_caps
    if deterministic:
        normalized["deterministic_results"] = deterministic

    return len(errors) == 0, errors, normalized


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate and deterministically score review_record.json.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--record", default=None, help="Path to review_record.json.")
    group.add_argument("--workdir", default=None, help="NSFC review workdir containing review/review_record.json.")
    parser.add_argument("--write", action="store_true", help="Write normalized record with deterministic_results back.")
    parser.add_argument("--strict", action="store_true", help="Require non-empty evidence_ledger.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    record_path = (
        Path(args.record).expanduser().resolve()
        if args.record
        else (Path(args.workdir).expanduser().resolve() / "review" / "review_record.json")
    )
    if not record_path.exists():
        safe_print(f"VALIDATION_FAIL: record not found: {record_path}", stream=sys.stderr)
        return 1

    try:
        record = load_json(record_path)
    except Exception as exc:
        safe_print(f"VALIDATION_FAIL: invalid JSON in {record_path}: {exc}", stream=sys.stderr)
        return 1

    ok, errors, normalized = validate_and_score(record, strict=args.strict)
    if not ok:
        safe_print(f"VALIDATION_FAIL: {record_path}")
        for err in errors:
            safe_print(f"  - {err}")
        return 1

    if args.write:
        write_json(record_path, normalized)

    det = normalized.get("deterministic_results", {})
    safe_print(f"VALIDATION_PASS: {record_path}")
    safe_print(f"rubric_used: {normalized.get('rubric_used')}")
    safe_print(f"total_weighted_score: {det.get('total_weighted_score')}")
    safe_print(f"grade_before_cap: {det.get('grade_before_cap')}")
    safe_print(f"cap_rules_applied: {det.get('cap_rules_applied')}")
    safe_print(f"final_funding_grade: {det.get('final_funding_grade')}")
    safe_print(f"comprehensive_evaluation: {det.get('comprehensive_evaluation')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
