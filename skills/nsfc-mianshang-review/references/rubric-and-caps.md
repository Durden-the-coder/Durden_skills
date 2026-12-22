# NSFC General Program Rubric, Cap Rules & 2026+/2027 Policy Audit

Single source of truth for `nsfc-mianshang-review` (`v1.0.0`) and `nsfc-review-ranking` (`v1.0.0`).
Exact dimension names and weights are enforced deterministically by `scripts/score_and_validate.py`.

> **Annual Guideline Note**: This rubric aligns with the 2025 revised *NSFC Regulations* (科学价值、创新性、社会影响、研究方案可行性) and the 2026+ "瘦身提质" General Program reform. For the 2027 submission cycle, verify any newly announced limits, ages, or discipline-specific form prompts against the official 2027 *NSFC Project Guidelines*.

---

## 1. General 0–5 Anchor Scale

- **5 (Excellent)**: Strong verifiable evidence, complete logic, no substantive weakness.
- **4 (Good)**: Mostly convincing; minor issues do not materially reduce competitiveness.
- **3 (Moderate)**: Present and plausible, but requires clear strengthening.
- **2 (Weak)**: Substantive problems materially lower funding priority.
- **1 (Very weak)**: Barely supports the proposal.
- **0 (Absent / Invalid)**: Missing, factually wrong, contradicted by evidence, or irrelevant.

Formula (computed by `scripts/score_and_validate.py`, **never** by freehand LLM arithmetic):
`weighted_points = round(raw_score / 5.0 * weight, 2)` and `total_weighted_score = round(sum(weighted_points), 1)`.

---

## 2. Ethics & Compliance Gate (Outside 100-Point Score)

- **`PASS`**: No obvious ethics, biosafety, confidentiality, dual-use, or AIGC-integrity issue.
- **`CONCERN`**: Requires human verification (e.g., unclear IACUC/IRB status, unverified AI-disclosure), does **not** halt scoring.
- **`BLOCKER`**: Serious ethics/compliance/confidentiality violation. **Triggers `cap_ethics_blocker`, halts normal scoring (`total_weighted_score = null`), and requires human escalation.**

---

## 3. Research Attribute Classification & Mismatch Levels

Record `applicant_selected` and `workflow_inferred` (`free_exploration` | `goal_oriented` | `unclear`):

- **`free_exploration` chain**: Academic frontier / unknown phenomenon → basic scientific question → original hypothesis / mechanism / principle → generalizable new knowledge.
- **`goal_oriented` chain**: Economic / social / national / clinical need → key bottleneck → underlying unknown basic scientific problem → mechanistic research in this proposal → generalizable new knowledge + clear long-term application/social value.

Mismatch levels:
- **`None`**: Selected attribute and scientific logic fully aligned.
- **`Mild`**: Imperfect wording, core logic still matches.
- **`Moderate`**: Label and main logic visibly misaligned, though a valid scientific question exists → auto-triggers **`cap_attr_mismatch_moderate` (max B)**.
- **`Severe`**: Attribute chain fails centrally → auto-triggers **`cap_attr_mismatch_severe` (max C)**.

---

## 4. Exact Dual-Track Rubrics (Must Match `score_and_validate.py`)

### 4.1 `free_exploration` (5 dimensions, sum = 100)

| Exact `dimension` key | Weight | High (4–5) vs Low (0–2) Focus |
|---|---:|---|
| `Scientific question and originality` | 30 | Focused unknown mechanism/principle vs vague task list / "study X in Y" |
| `Literature novelty and field positioning` | 20 | Accurately cites closest prior work & gap vs covered/contradicted novelty |
| `Mechanistic hypothesis and logical closure` | 20 | Falsifiable, causally closed hypothesis vs descriptive/jumping/untestable |
| `Technical route and key experimental design` | 15 | Controls, sample size, statistics, endpoints close hypothesis vs pile-up |
| `Preliminary basis, feasibility, and risk control` | 15 | Direct preliminary data, fit team/platform, concrete alternatives vs missing |

### 4.2 `goal_oriented` (6 dimensions, sum = 100)

| Exact `dimension` key | Weight | High (4–5) vs Low (0–2) Focus |
|---|---:|---|
| `Need-bottleneck-basic-science match` | 25 | Specific need → bottleneck → explicit basic question vs slogan-like need |
| `Mechanistic chain and bottleneck explanatory power` | 25 | Mechanism directly explains target bottleneck vs phenotype/efficacy only |
| `Basic-research nature and translational boundary` | 15 | Core output is mechanism/principle **with credible application/social impact** (positive under 2025 NSFC Reg) vs pure product/drug-efficacy/process validation lacking a basic question |
| `Difference from literature/existing solutions and innovation` | 15 | Explains why existing solutions fail at the basic bottleneck vs incremental |
| `Technical route and key validation design` | 10 | Decisive validation of need-bottleneck-mechanism chain vs scattered assays |
| `Preliminary basis, feasibility, and risk control` | 10 | Data, samples/models, team & risk mitigation vs missing key capability |

> **Important Distinction for Dimension 3 (`goal_oriented`)**: Under the 2025 revised *NSFC Regulations*, articulating clear **social/clinical/industrial impact** anchored in an underlying basic scientific mechanism is a **positive strength** — do **not** penalize legitimate application prospects. Penalize only proposals that substitute engineering development, screening, or efficacy testing for a basic scientific question.

---

## 5. Canonical Machine Cap Trigger IDs

Use **only** these closed IDs in `review_record.json.cap_triggers`:

| ID | Effect | When to Trigger |
|---|---|---|
| `cap_unclear_question` | max B | Core scientific question is vague or poorly framed |
| `cap_novelty_covered_moderate` | max B | Substantial overlap with prior work; boundary needs narrowing |
| `cap_novelty_covered_severe` | max C | Core innovation already answered or directly refuted by literature |
| `cap_route_mismatch` | max C | Technical route cannot decisively test the central hypothesis |
| `cap_weak_basis_moderate` | max B | Preliminary basis is thin for secondary objectives |
| `cap_weak_basis_severe` | max C | Preliminary basis cannot support key decisive experiments |
| `cap_goal_chain_broken_moderate` | max B | Goal-oriented link between need, bottleneck, and basic question is weak |
| `cap_goal_chain_broken_severe` | max C | Goal-oriented chain is severed |
| `cap_applied_not_basic` | max C | Predominantly applied/engineering/efficacy work, not basic research |
| `cap_ethics_blocker` | BLOCKED_ETHICS | Auto-added when `ethics_gate.status == "BLOCKER"` |
| `cap_two_structural_flaws` | max C | Auto-added when `len(kill_mode.structural_flaws) >= 2` |
| `cap_one_critical_defect` | max C | Auto-added when `len(kill_mode.decision_level_defects) >= 1` |
| `cap_attr_mismatch_moderate` | max B | Auto-added when `mismatch_level == "Moderate"` |
| `cap_attr_mismatch_severe` | max C | Auto-added when `mismatch_level == "Severe"` |

---

## 6. Official Dual-Field Grade Mapping

### 6.1 Funding Opinion (`资助意见`, 3-tier, matches `final_funding_grade`)
- **`A 优先资助`**: `total_weighted_score >= 80`, no `B`/`C` cap triggered, zero decision-level defects.
- **`B 可资助`**: `total_weighted_score` in `65–79.9`, or capped from `A` to `B`.
- **`C 不予资助`**: `total_weighted_score < 65`, or any `C` cap triggered.
- **`BLOCKED_ETHICS`**: `ethics_gate.status == "BLOCKER"`.

### 6.2 Comprehensive Evaluation (`综合评价`, 4-tier, for official ISIS form `06`)
- **`A 优`**: `final_funding_grade == "A"` and `total_weighted_score >= 80`.
- **`B 良`**: `final_funding_grade == "B"` (score `65–79.9`, or `>=80` capped to `B`).
- **`C 中`**: `final_funding_grade == "C"` and `total_weighted_score >= 50` and no severe non-basic/untestable cap (`cap_applied_not_basic` / `cap_route_mismatch`).
- **`D 差`**: `total_weighted_score < 50`, **or** `final_funding_grade == "C"` with `cap_applied_not_basic` or `cap_route_mismatch`.
- Optional override: Adjudicator may set `deterministic_results.comprehensive_override_reason` to record an explicit justified C↔D adjustment (never silently overriding `BLOCKED_ETHICS`).

> **Note on `06` Form Adaptation**: Check the target NSFC department's actual ISIS form minimum length (typically ≥100 Chinese characters per specific comment box) and exact question wording before submission.

---

## 7. 2026+ / 2027 Policy Audit Checklist

1. **Body length limit (≤ 30 pages)**: Check `estimated_body_pages` / `body_pages_over_30` from `extraction_meta.json`. Flag bloated "text-wall" reviews or over-length bodies; do not fabricate exact limits if attachments skew PDF total page count.
2. **Flexible Section II outline (`（二）研究内容`)**: Under 2026+ reform, fixed subheadings under Section II were removed. **Never penalize applicants for organizing Section II with custom logical subheadings** — evaluate logical completeness instead.
3. **5 representative papers (`代表作`)**: Check relevance to the proposed route, applicant's stated **personal contribution** and authorship position (no false first/corresponding-author claims or inflated ordering), and verify key citations exist.
4. **Ongoing & completed NSFC project overlap (`（三）3`/`4` & `（四）`)**: Check continuity vs duplication with ongoing projects and the 500-char completed-project summary (post-removal of "申二停一" restriction).
5. **Applicant-side AIGC integrity**: Flag hallucinated/non-existent citations, generic boilerplate disconnected from preliminary data, or missing required AI-assisted disclosure/labeling per current NSFC policy.
