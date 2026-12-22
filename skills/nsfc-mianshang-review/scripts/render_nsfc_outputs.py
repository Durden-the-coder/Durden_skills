#!/usr/bin/env python
"""Deterministically render Chinese 05_final_review.txt and clean 06_submitted_review_comment.txt.

Always validates review_record.json through score_and_validate.py first and refuses
to render invalid records. Guarantees exact score consistency and keeps internal
Kill-mode/provenance metadata strictly out of the copyable section of file 06.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from score_and_validate import (  # noqa: E402
    CAP_RULE_LABELS_ZH,
    load_json,
    safe_print,
    validate_and_score,
    write_json,
)

RUBRIC_LABELS_ZH = {
    "free_exploration": "自由探索类基础研究",
    "goal_oriented": "目标导向类基础研究",
}

FORM_QUESTIONS_ZH = {
    "free_exploration": (
        "1. 研究思想的创新性与立论依据：",
        "2. 科学问题的价值与对领域前沿的贡献：",
        "3. 申请人创新潜力、方案可行性及改进建议：",
    ),
    "goal_oriented": (
        "1. 是否凝练出经济/社会/国家需求背后的基础科学问题及论证：",
        "2. 科学问题的创新性与预期结果的科学价值：",
        "3. 申请人创新潜力、方案可行性及改进建议：",
    ),
}

ATTR_LABELS_ZH = {
    "free_exploration": "自由探索类（free_exploration）",
    "goal_oriented": "目标导向类（goal_oriented）",
    "unclear": "不明确（unclear）",
}

SUBMIT_SEPARATOR = "--- 以下为审阅专家提交前自查提醒（请勿粘贴进系统） ---"


def _fmt_bullets(items: list[str], empty_label: str = "无") -> str:
    cleaned = [str(item).strip() for item in items if str(item).strip()]
    if not cleaned:
        return f"- {empty_label}"
    return "\n".join(f"- {item}" for item in cleaned)


def _fmt_numbered(items: list[str], empty_label: str = "无") -> str:
    cleaned = [str(item).strip() for item in items if str(item).strip()]
    if not cleaned:
        return f"1. {empty_label}"
    return "\n".join(f"{idx}. {item}" for idx, item in enumerate(cleaned, start=1))


def render_05_final_review(record: dict[str, Any]) -> str:
    det = record["deterministic_results"]
    attr = record["research_attribute"]
    ethics = record["ethics_gate"]
    kill = record["kill_mode"]
    visual = record["visual_audit"]
    lit = record["literature_audit"]
    sec = record["review_sections"]
    prov = record["provenance"]

    rubric = record["rubric_used"]
    score_str = (
        "因伦理/合规 BLOCKER 已中止打分"
        if det["scoring_halted"]
        else f"{det['total_weighted_score']:.1f}/100"
    )
    caps_zh = (
        "；".join(CAP_RULE_LABELS_ZH.get(c, c) for c in det["cap_rules_applied"])
        if det["cap_rules_applied"]
        else "无"
    )

    body_pages = record.get("estimated_body_pages")
    if body_pages is None:
        pages_line = "未估算"
    elif record.get("body_pages_over_30"):
        pages_line = f"约 {body_pages} 页（⚠ 疑似超过 30 页上限，请人工核查）"
    else:
        pages_line = f"约 {body_pages} 页"

    score_rows = [
        "| 评审维度 | 权重 | 原始分（/5） | 加权得分 | 证据依据 |",
        "|---|---:|---:|---:|---|",
    ]
    for dim in record["dimension_scores"]:
        basis = str(dim["evidence_basis"]).replace("|", "｜").replace("\n", " ")
        score_rows.append(
            f"| {dim['dimension']} | {dim['weight']:.0f} | {dim['raw_score']:.1f} | {dim['weighted_points']:.2f} | {basis} |"
        )

    visual_pages = ", ".join(str(p) for p in visual["pages_audited"]) if visual["pages_audited"] else "无"
    lit_channels = ", ".join(lit["search_channels"]) if lit["search_channels"] else "无"

    all_reminders = list(sec["manual_review_reminder"])
    for item in visual.get("manual_visual_checks_remaining", []):
        if item not in all_reminders:
            all_reminders.append(item)

    parts = [
        "NSFC 面上项目内部评审终稿（v1.0.0）",
        "=" * 48,
        f"项目编号/标识：{record['proposal_id']}",
        f"项目名称：{record['proposal_title']}",
        f"源文件：{record['source_file']}",
        f"提纲年代：{record['outline_era']} | 估算正文页数：{pages_line}",
        f"合规模式：{record['compliance_mode']} | 评审轨道：{RUBRIC_LABELS_ZH[rubric]} ({rubric})",
        f"执行拓扑：{prov['execution_topology']} | 运行环境：{prov['runtime_harness']} | 生成时间：{prov['generated_at']}",
        "",
        "一、总体评价",
        sec["overall_assessment"].strip(),
        "",
        "二、研究属性匹配核查",
        f"- 申请人勾选属性：{ATTR_LABELS_ZH[attr['applicant_selected']]}",
        f"- 评审推断属性：{ATTR_LABELS_ZH[attr['workflow_inferred']]}",
        f"- 错配程度：{attr['mismatch_level']}",
        f"- 逻辑链条依据：{attr['evidence_chain'].strip()}",
        "",
        "三、主要优势",
        _fmt_numbered(sec["main_strengths"]),
        "",
        "四、创新性评估与文献核查摘要",
        sec["innovation_assessment"].strip(),
        f"- 检索渠道：{lit_channels}",
        f"- 已核验文献数：{lit['verified_citation_count']} | 撤稿/勘误标记数：{lit['retracted_or_erratum_flagged']}",
        f"- 新颖性裁决：{lit['novelty_verdict']}",
        "",
        "五、图文证据核查摘要",
        f"- 模式：{visual['mode']} | 已审阅关键页：{visual_pages}",
        _fmt_bullets(visual["key_findings"], empty_label="未检出额外图文要点或处于纯文本模式"),
        "",
        "六、主要问题",
        _fmt_numbered(sec["major_concerns"], empty_label="未发现需列为主要问题的缺陷"),
        "",
        "七、次要问题",
        _fmt_numbered(sec["minor_concerns"], empty_label="无"),
        "",
        "八、可行性与风险评估",
        sec["feasibility_and_risk"].strip(),
        "",
        "九、量化评分与上限规则（脚本确定性计算）",
        f"- 使用量表：{rubric}",
        "",
        "\n".join(score_rows),
        "",
        f"- 总加权分：{score_str}",
        f"- 封顶前等级：{det['grade_before_cap']}",
        f"- 触发的上限规则：{caps_zh}",
        f"- 封顶后资助等级：{det['final_funding_grade']}",
        f"- 综合评价：{det['comprehensive_evaluation_label']}",
        f"- 资助意见：{det['funding_opinion_label']}",
        "",
        "十、伦理与合规门禁",
        f"- 状态：{ethics['status']}",
        f"- 需人工核查项：{'；'.join(ethics['human_checks_needed']) if ethics['human_checks_needed'] else '无'}",
        f"- AIGC 披露核查：{ethics['aigc_disclosure_note'] or '未见明显异常'}",
        "",
        "十一、人工复核提醒",
        _fmt_bullets(all_reminders),
        "",
        "十二、KILL-MODE 内部决策",
        f"- 决策级缺陷数：{len(kill['decision_level_defects'])}",
        _fmt_bullets(kill["decision_level_defects"]),
        f"- 结构性缺陷数：{len(kill['structural_flaws'])}",
        _fmt_bullets(kill["structural_flaws"]),
        f"- 可修复弱点数：{len(kill['fixable_weaknesses'])}",
        _fmt_bullets(kill["fixable_weaknesses"]),
        f"- 严格内部建议：{kill['strict_internal_recommendation'].strip()}",
        "",
        "十三、资助建议与理由",
        f"- 最终资助意见：{det['funding_opinion_label']}",
        sec["funding_recommendation_rationale"].strip(),
        "",
    ]
    return "\n".join(parts)


def render_06_submitted_comment(record: dict[str, Any]) -> str:
    det = record["deterministic_results"]
    ethics = record["ethics_gate"]
    visual = record["visual_audit"]
    form = record["submitted_form_sections"]
    rubric = record["rubric_used"]
    q1, q2, q3 = FORM_QUESTIONS_ZH[rubric]

    checks = list(ethics.get("human_checks_needed", []))
    for item in visual.get("manual_visual_checks_remaining", []):
        if item not in checks:
            checks.append(item)
    if visual.get("mode") == "text_only":
        note = "当前为纯文本模式，所有技术路线图、机制模式图、前期实验图件及附件必须人工复核。"
        if note not in checks:
            checks.append(note)

    body_over_note = []
    if record.get("body_pages_over_30"):
        body_over_note.append(f"- 正文估算约 {record.get('estimated_body_pages')} 页，疑似超出 30 页要求，请人工核对。")

    parts = [
        f"综合评价：{det['comprehensive_evaluation_label']}",
        f"依据：{form['comprehensive_evaluation_basis'].strip()}",
        "",
        f"资助意见：{det['funding_opinion_label']}",
        f"依据：{form['funding_opinion_basis'].strip()}",
        "",
        f"科学评价描述（属性：{RUBRIC_LABELS_ZH[rubric]}）：",
        form["scientific_evaluation_description"].strip(),
        "",
        "具体评议意见：",
        q1,
        form["specific_comment_1"].strip(),
        "",
        q2,
        form["specific_comment_2"].strip(),
        "",
        q3,
        form["specific_comment_3"].strip(),
        "",
        SUBMIT_SEPARATOR,
        f"- 伦理与合规门禁：{ethics['status']}",
        *body_over_note,
        _fmt_bullets(checks, empty_label="请确认代表作、简历、伦理附件及核心图件无误后提交。"),
        "- 温馨提示：正式函评须由评审专家独立核实并审定提交；请勿将本分隔线及以下内容粘贴至评审系统。",
        "",
    ]
    return "\n".join(parts)


def render_workdir(record_path: Path, write_normalized: bool = True) -> tuple[bool, list[str], Path | None, Path | None]:
    record = load_json(record_path)
    ok, errors, normalized = validate_and_score(record)
    if not ok:
        return False, errors, None, None

    if write_normalized:
        write_json(record_path, normalized)

    out_dir = record_path.parent
    out_05 = out_dir / "05_final_review.txt"
    out_06 = out_dir / "06_submitted_review_comment.txt"
    out_05.write_text(render_05_final_review(normalized), encoding="utf-8", newline="\n")
    out_06.write_text(render_06_submitted_comment(normalized), encoding="utf-8", newline="\n")
    return True, [], out_05, out_06


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render 05 and 06 Chinese review outputs from review_record.json.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--record", default=None, help="Path to review_record.json.")
    group.add_argument("--workdir", default=None, help="NSFC review workdir containing review/review_record.json.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    record_path = (
        Path(args.record).expanduser().resolve()
        if args.record
        else (Path(args.workdir).expanduser().resolve() / "review" / "review_record.json")
    )
    if not record_path.exists():
        safe_print(f"RENDER_FAIL: record not found: {record_path}", stream=sys.stderr)
        return 1

    try:
        ok, errors, out_05, out_06 = render_workdir(record_path, write_normalized=True)
    except Exception as exc:
        safe_print(f"RENDER_FAIL: {exc}", stream=sys.stderr)
        return 1

    if not ok:
        safe_print(f"RENDER_FAIL: validation failed for {record_path}", stream=sys.stderr)
        for err in errors:
            safe_print(f"  - {err}", stream=sys.stderr)
        return 1

    safe_print(f"RENDER_PASS: {record_path}")
    safe_print(f"  05_final_review: {out_05}")
    safe_print(f"  06_submitted_review_comment: {out_06}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
