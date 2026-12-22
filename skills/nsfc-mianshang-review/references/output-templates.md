# Deterministic Output Templates (`05` & `06`)

Both files are **rendered deterministically** by `scripts/render_nsfc_outputs.py` from validated `review/review_record.json`. Do not hand-edit generated scores or section headers; update `review/review_record.json`, re-run `scripts/score_and_validate.py --write`, and re-render.

---

## 1. `review/05_final_review.txt` (Internal Complete Review)

Contains:
1. Header metadata (`workflow_version: 1.0.0`, `proposal_id`, `proposal_title`, `outline_era`, `estimated_body_pages`, `compliance_mode`, `rubric_used`, `execution_topology`)
2. `一、总体评价` (`review_sections.overall_assessment`)
3. `二、研究属性匹配核查` (`applicant_selected`, `workflow_inferred`, `mismatch_level`, `evidence_chain`)
4. `三、主要优势` (`review_sections.main_strengths`)
5. `四、创新性评估与文献核查摘要` (`innovation_assessment` + `literature_audit` summary: channels, verified citations, retracted/erratum flagged, novelty verdict)
6. `五、图文证据核查摘要` (`visual_audit.mode`, `pages_audited`, `key_findings`)
7. `六、主要问题` (`review_sections.major_concerns`)
8. `七、次要问题` (`review_sections.minor_concerns`)
9. `八、可行性与风险评估` (`review_sections.feasibility_and_risk`)
10. `九、量化评分与上限规则（脚本确定性计算）` — exact Markdown table + `总加权分: XX.X/100`, `封顶前等级`, `触发的上限规则`, `封顶后资助等级`, `综合评价`, `资助意见`
11. `十、伦理与合规门禁` (`PASS / CONCERN / BLOCKER` + human checks + AIGC disclosure note)
12. `十一、人工复核提醒` (`review_sections.manual_review_reminder` + remaining visual checks)
13. `十二、KILL-MODE 内部决策` (`decision_level_defects`, `structural_flaws`, `fixable_weaknesses`, `strict_internal_recommendation`)
14. `十三、资助建议与理由` (`funding_opinion_label` + `funding_recommendation_rationale`)

---

## 2. `review/06_submitted_review_comment.txt` (Clean ISIS-Ready Comments)

Strictly separates **copyable portal text** from **internal pre-submission checklist**:

```text
综合评价：A 优 / B 良 / C 中 / D 差
依据：<submitted_form_sections.comprehensive_evaluation_basis>

资助意见：A 优先资助 / B 可资助 / C 不予资助
依据：<submitted_form_sections.funding_opinion_basis>

科学评价描述（属性：<自由探索类基础研究 / 目标导向类基础研究>）：
<submitted_form_sections.scientific_evaluation_description>

具体评议意见：
1. <question 1 for free_exploration or goal_oriented>
<submitted_form_sections.specific_comment_1>

2. <question 2 for free_exploration or goal_oriented>
<submitted_form_sections.specific_comment_2>

3. <question 3 for free_exploration or goal_oriented>
<submitted_form_sections.specific_comment_3>

--- 以下为审阅专家提交前自查提醒（请勿粘贴进系统） ---
- 伦理与合规门禁：<status>；...
- 未覆盖/需人工复核的图件与材料：...
- 温馨提示：正式函评须由评审专家独立核实并审定提交。
```

**Forbidden inside the copyable section above the dashed separator**:
- `NSFC_REVIEW_STAGE_PROVENANCE`
- `KILL-MODE` / `kill-mode`
- `protocol_violation`
- Raw machine IDs (`cap_*`) or unfinished placeholders (`待补充`, `To be completed`, `TODO`).
