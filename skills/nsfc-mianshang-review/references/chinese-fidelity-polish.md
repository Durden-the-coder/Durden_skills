# Chinese Fidelity Polish Protocol (`05` & `06`)

Adapts `academic-humanizer` (`Audit → Rewrite`) for Chinese NSFC General Program peer-review comments. Replaces legacy external `scientific-writing`.

## 1. Hard Immutability Rules (Non-Negotiable)

When polishing prose inside `review_sections` and `submitted_form_sections`:
- **Never** alter any `raw_score`, `total_weighted_score`, `grade_before_cap`, `final_funding_grade`, `comprehensive_evaluation`, `cap_triggers`, or `kill_mode` decision.
- **Never** soften a `FATAL` or `MAJOR` defect into vague polite advice ("建议进一步完善"). State clearly what fails, where (section/page/figure/DOI), and why it impacts feasibility or originality.
- **Never** invent citations, sample sizes, team credentials, preliminary data, or proposal quotes.
- **Never** leak internal metadata (`NSFC_REVIEW_STAGE_PROVENANCE`, `KILL-MODE`, `kill-mode`, `protocol_violation`, `cap_two_structural_flaws`) into `submitted_form_sections` (`06`).

## 2. Two-Pass Chinese `Audit → Rewrite`

### Pass A — Audit Common AI / Hollow Peer-Review Clichés
| Pattern to Flag | Action |
|---|---|
| “总体而言，本项目具有一定创新性和研究价值，但在以下方面仍有提升空间。” | Replace with the concrete scientific question, actual novelty boundary, and decisive strength/flaw. |
| “立项依据较为充分，研究内容较为合理，技术路线基本可行。” | Replace each vague qualifier (`较为/基本`) with anchored evidence (which controls exist, which gap remains unaddressed). |
| “值得注意的是 / 综上所述 / 不可否认 / 在此基础上进一步探索” | Cut filler transitions; use direct academic Chinese. |
| “有望取得突破性成果并具有重要临床转化意义。” | Match verb strength to evidence (use “验证……假设 / 为……提供机制依据” unless directly supported). |
| Generic advice like “建议补充实验、增加样本量、优化技术路线。” | Specify *which* experiment/control/power calculation/rescue test closes *which* causal link. |

### Pass B — Register Separation (`05` vs `06`)
- **`05_final_review.txt` (Internal Full Critique)**: Objective, analytical, complete evidence trail, exact `/100` scoring table, cap rules, Kill-mode decision, and remaining human visual/document checks.
- **`06_submitted_review_comment.txt` (Official ISIS Form Copyable Comments)**:
  - Concise, respectful, authoritative Chinese reviewer tone suitable for direct paste into the NSFC portal.
  - Answer all 3 form-specific questions cleanly according to `rubric_used` (`free_exploration` vs `goal_oriented`).
  - Aim for substantive length (generally ≥120–250 Chinese characters per specific comment item; avoid one-line dismissals or multi-page dumps).
