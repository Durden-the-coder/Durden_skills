---
name: nsfc-mianshang-review
version: 1.0.0
description: Review NSFC General Program (国自然面上项目) proposals with hybrid TXT + key-page visual extraction, isolated 3-way blind review, dual-track literature verification, structured review_record.json, and deterministic scoring/rendering of Chinese 05/06 outputs. Aligned with 2026+ reforms (verify 2027 updates against official guidelines).
license: MIT
metadata:
  skill-author: Durden
  schema-version: "1.0.0"
---

# NSFC General Program Review (`v1.0.0`)

Structured, evidence-grounded review workflow for Chinese NSFC General Program proposals. Separates **subjective scientific judgment** (isolated LLM roles) from **deterministic rules** (Python extraction, citation checking, scoring/cap enforcement, rendering, and QC).

## Compliance & Confidentiality Boundary (Check First)

Declare `compliance_mode` before processing any proposal:
- **`applicant_pre_review`** (applicant-authorized internal triage/revision): Cloud models, key-page visual checks, and sanitized (non-verbatim) external literature searches are allowed.
- **`formal_peer_review_offline`** (third-party unpublished proposals under formal peer review): **Do NOT** upload unpublished proposals to unauthorized public-cloud LLMs or send verbatim hypotheses/results to `WebSearch` or external APIs. Use an authorized local/offline environment, skip online search (`--offline`), and remind the human reviewer that **expert-side AI use requires prior NSFC authorization and independent human sign-off**.

> **2026+ / 2027 Compatibility**: Aligns with the 2025 revised *NSFC Regulations* and 2026+ "瘦身提质" reforms (≤30-page body, flexible Section II outline, 5 representative papers personal contribution, AIGC disclosure). For 2027 submissions, verify new limits or form prompts against the official 2027 *NSFC Project Guidelines*.

## Execution Fast Path (S0 → S5 DAG)

```text
S0  Deterministic Prep (0 token)
    python scripts/extract_nsfc_text.py --proposal "<pdf|txt>" [--workdir "<dir>"] [--text-only] [--init-review-files]
    → extracted/00_full_text.txt, 01_section_index.txt, extraction_meta.json, figure_manifest.json, figures/*.png

S1  Parallel Fact Packet & Visual Audit (light/fast model)
    - S1-T: Extract structured facts into review/evidence_packet.json (from TXT only)
    - S1-V: Inspect exported extracted/figures/page_*.png → review/visual_evidence.json (skip if --text-only)

S2  3-Way Isolated Blind Review (PARALLEL, separate clean contexts — never read sibling outputs!)
    - 2A Scientific Critique (strong model)   → review/01_scientific_critique.txt
    - 2B Dual-Track Literature (fast model)   → review/02_literature_checks.txt + verified_source_cards.jsonl
    - 2C Multi-Perspective Red Team (strong)  → review/03_reviewer2_stress_test.txt

S3  Synthesis & Adjudication (strong model)
    Deduplicate convergent/divergent defects, score 0–5 raw dimensions, pick machine cap_triggers,
    draft polished Chinese prose → review/review_record.json (per schemas/review_record.schema.json)

S4  Deterministic Score, Cap & Schema Gate (0 token)
    python scripts/score_and_validate.py --workdir "<dir>" --write
    (Must exit 0. Fix any reported schema/placeholder/clean-form error before rendering.)

S5  Deterministic Render & Final QC (0 token)
    python scripts/render_nsfc_outputs.py --workdir "<dir>"
    python scripts/review_completion_qc.py --workdir "<dir>"
    → review/05_final_review.txt (internal full) + review/06_submitted_review_comment.txt (clean ISIS copyable)
```

For multiple proposals, run `scripts/batch_extract_and_qc.py` first and execute `workflows/nsfc_review_workflow.py` (Pilot-first, bounded concurrency, auto-ranking handoff).

## Hard Anti-Patterns

1. **NEVER** invoke `literature-review` (K-Dense v1.8) — it forces `scientific-schematics` (OpenRouter exfiltration risk) and imposes a 7-stage PRISMA workflow. Use `scientific-literature` plugin / MCP + `scripts/verify_citations_lite.py` instead.
2. **NEVER** invoke `scientific-schematics` or external diagram APIs when applying `scientific-critical-thinking`.
3. **NEVER** re-read the raw proposal PDF after S0 (only inspect exported `extracted/figures/page_*.png`).
4. **NEVER** hand-calculate final weighted scores, apply cap rules mentally, or bypass `score_and_validate.py`.
5. **NEVER** leak `NSFC_REVIEW_STAGE_PROVENANCE`, `KILL-MODE`, `protocol_violation`, or `cap_*` IDs into the copyable section of `06_submitted_review_comment.txt`.
6. **NEVER** penalize applicants solely for custom subheadings under `（二）研究内容` (2026+ flexible outline).
7. **NEVER** write outside the target workdir or into OS/agent system directories.

## On-Demand Reference Index

Read only the reference needed for your current stage:

| Resource | Purpose |
|---|---|
| `schemas/review_record.schema.json` | Canonical JSON contract shared with `nsfc-review-ranking` |
| `references/rubric-and-caps.md` | Dual-track rubrics, 14 `cap_triggers`, A/B/C/D mapping, 2026+/2027 audit checklist |
| `references/review-roles.md` | Standalone prompts for S1-V, 2A, 2B (dual-track literature), 2C (red team), S3 |
| `references/chinese-fidelity-polish.md` | Two-pass Chinese `Audit → Rewrite` fidelity polish rules |
| `references/output-templates.md` | Deterministic output structures for `05` and clean copyable `06` |
| `references/batch-and-orchestration.md` | Batch prep, Pilot confirmation, `run_workflow` & subagent pool guide |
| `workflows/nsfc_review_workflow.py` | Antigravity native parallel orchestrator (single & batch + ranking) |

## Scripts

- `scripts/extract_nsfc_text.py` — Multi-backend PDF/TXT extractor (`fitz` → `pdfplumber` → `pypdf` → `PyPDF2`), empty-password unlock, key-page PNG export, 2026+/legacy section indexer, 30-page body estimator.
- `scripts/verify_citations_lite.py` — Pure-stdlib DOI/PMID verifier (Crossref, Europe PMC retraction/erratum check, OpenAlex) with `--offline` mode.
- `scripts/score_and_validate.py` — Deterministic rubric math, auto-cap rules, Ethics BLOCKER halt, placeholder & clean-form guard.
- `scripts/render_nsfc_outputs.py` — Deterministic renderer for Chinese `05_final_review.txt` and ISIS-ready `06_submitted_review_comment.txt`.
- `scripts/review_completion_qc.py` — Validates `v1.0.0` JSON bundles and legacy `v0.5.7` TXT reviews; exits `1` on failure.
- `scripts/batch_extract_and_qc.py` — Collision-safe batch prep preserving `review_status.tsv` progress and emitting `_batch/manifest.json`.
