# NSFC Cross-Batch Ranking Rubric & Calibration Protocol (`v1.0.0`)

Single-source alignment: **this skill does NOT maintain a separate conflicting 6-dimension rubric**.
All per-project dimension names, weights, cap rules, and Ethics gates are inherited directly from:

`../nsfc-mianshang-review/references/rubric-and-caps.md`

This eliminates cross-skill weight drift and removes the legacy double-counting `Penalty anchors` bug.

---

## 1. Dual-Track Ranking ("分类评价、同类相比")

1. Rank **`free_exploration`** and **`goal_oriented`** proposals in **separate primary track tables** first.
2. Only produce a combined cross-track overview as a **secondary reference**, explicitly labeling each proposal's `research_attribute` and `mismatch_level`.
3. Do not re-score `goal_oriented` proposals with a `free_exploration` rubric (or vice versa).

---

## 2. Bounded Calibration Deltas (NOT Double-Counted Penalties)

Start from each proposal's deterministic `source_score` (`total_weighted_score` in `review_record.json`):

- **`±0–2 pts`**: Minor relative sharpening between near-peers in the same track.
- **`±3–4 pts`**: Clear comparative difference in novelty boundary, mechanistic closure, or decisive preliminary controls when upstream reviews share the same band.
- **`±5+ pts`**: Requires an **explicit written justification** explaining the cross-batch severity drift being corrected (e.g., comparing `v1.0.0` vs legacy reviews, or inconsistent reviewer strictness).
- **NO silent Cap/Ethics override**: Calibration deltas **cannot** lift an upstream `final_funding_grade` cap (e.g., `cap_two_structural_flaws`, `cap_one_critical_defect`, `cap_route_mismatch`, `cap_applied_not_basic`) or `ETHICS BLOCKER`. If a reviewer strongly disputes an upstream cap, list it explicitly under `需人工裁决的跨本覆写争议` instead of silently changing the grade.

---

## 3. Operating Modes

### A. Formal Panel Reference Mode (模拟正式函评分布)
Use NSFC panel macro benchmarks as **distribution sanity checks** (never mechanical quotas overriding truth):
- **`A` (优先资助)**: reference typically **≤ 10%–15%**
- **`A + B` (同意资助)**: reference typically **≤ 30%–35%**
- Flag `PANEL_INFLATION_WARNING` from `ranking_digest.json` whenever the batch exceeds these ranges.

### B. Internal Kill-Mode Triage Mode (院内预审淘汰)
All proposals may cluster in `C` if genuinely weak. Separate relative priority with calibrated scores and defect counts (`decision_defect_count`, `structural_flaw_count`). **Explicit ties or narrow uncertainty bands (±2 pts) are allowed** when evidence is indistinguishable or `Q2/Q3` confidence limits precision — do not fabricate spurious 1-point gaps.

---

## 4. Official Dual Fields vs Input Quality Labels

- **Comprehensive Evaluation (`综合评价`)**: `A 优 / B 良 / C 中 / D 差`
- **Funding Opinion (`资助意见`)**: `A 优先资助 / B 可资助 / C 不予资助`
- **Input Quality (Confidence Only)**: `Q1 (High) / Q2 (Good) / Q3 (Limited) / Q4 (Exclude)` — intentionally distinct from `A/B/C/D` so scientific grades and data-completeness grades never collide visually.
