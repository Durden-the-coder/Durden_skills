---
name: nsfc-review-ranking
version: 1.0.0
description: Rank multiple NSFC General Program review outputs using JSON-first ranking_digest.json (with hardened legacy v0.5.7 TXT fallback), dual-track ("同类相比") calibration, Q1-Q4 confidence auditing, Cap/Ethics preservation, and comparative Chinese reporting.
license: MIT
metadata:
  skill-author: Durden
  schema-version: "1.0.0"
---

# NSFC Review Ranking (`v1.0.0`)

Compares already-generated NSFC General Program reviews. **Never re-read raw proposal PDFs.**
Aligned directly with `nsfc-mianshang-review v1.0.0` (`review/review_record.json` + `05`/`06` TXT), while maintaining hardened fallback support for legacy `v0.5.7` and `04_final_review.txt` outputs.

## Step 1 — Deterministic Ingestion & Diagnostics (0 token)

```bash
python scripts/collect_review_results.py \
  --root "<root_dir>" \
  --out "<root_dir>/nsfc_review_ranking_inventory.txt" \
  --json-out "<root_dir>/ranking_digest.json"
```

Also accepts `--dir <path>` (repeatable), `--files <path>` (repeatable), and `--recursive`.
Discovers any folder containing `review/review_record.json`, `review/05_final_review.txt`, or `04_final_review.txt` (no longer restricted to `nsfc-review-*` folder names).

## Step 2 — Read `ranking_digest.json` First

Read `ranking_digest.json` first (~15k–25k tokens even for 20+ proposals). Open individual `05_final_review.txt` or stage files **only** for tie-breaking, verifying `±5+` calibration adjustments, or inspecting flagged `05_vs_06_mismatch` / `Q3` entries.

## Input Quality Labels (`Q1–Q4`, Distinct from Scientific Grades)

- **`Q1` (High)**: Validated `v1.0.0` `review_record.json` + `05`/`06` + multimodal key-page audit (or complete legacy `01–06` with explicit skill provenance).
- **`Q2` (Good)**: Validated `v1.0.0` JSON with `text_only` visual limitation (or complete legacy `01–06` with documented fallback).
- **`Q3` (Limited)**: Partial/legacy stages, validation errors, `protocol_violation`, or unknown provenance. Rank with explicit confidence caveats.
- **`Q4` (Exclude)**: Missing/unreadable/placeholder final review or **`ETHICS BLOCKER`**. Exclude from normal ranking and list separately.

> Supplementary `nsfc_review_cache.txt` files never trigger `Q4` exclusion.

## Dual-Track Ranking & Calibration Rules

Read `references/ranking-rubric.md`:
1. **Separate tracks ("同类相比")**: Rank `free_exploration` and `goal_oriented` separately first; present any combined table only as an annotated secondary overview.
2. **Preserve upstream Cap Rules & Ethics BLOCKER**: Never silently lift a cap or override an ethics block.
3. **Explain `≥5 pt` adjustments**: Record source score, calibrated score, delta, and comparative rationale.
4. **Honest uncertainty**: Allow explicit ties / `±2 pt` bands when upstream evidence is close or `Q2/Q3`.
5. **Check batch diagnostics**: Surface `PANEL_INFLATION_WARNING` (`A > 15%` or `A+B > 35%`) and `SEVERITY_DRIFT_WARNING` from `ranking_digest.json`.

## Required Output

1. Write **`nsfc_review_ranking_report.txt`** (in Chinese) under the target root folder with:
   - 一、排序原则、模式（正式函评参考 vs 内部淘汰）与批次分布诊断
   - 二、分轨主排名表（`自由探索类` / `目标导向类` 分别列出：Rank | 项目 | 综合评价 | 资助意见 | 原始分 | 校准分 | 触发上限 | 输入质量 Q1-Q4 | 核心依据）
   - 三、跨轨参考总览（显式标注研究属性，仅作辅助）
   - 四、输入质量、来源与合规审计（含被排除的 `Q4`/伦理阻断项）
   - 五、逐项简评与相邻项目比较
   - 六、人工复核提醒（图件盲区、跨本漂移、`05/06` 冲突）
2. Print a compact Chinese session summary (output path, counts, top 3 / bottom 3 per track, excluded `Q4` list, key caveats & warnings).
