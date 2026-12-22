# Isolated Review Role Protocols (Visual Audit, 2A, 2B, 2C, S3)

Each stage in `S1-V`, `2A`, `2B`, `2C` runs in a **clean, isolated context** reading only the extracted artifacts (`00_full_text.txt`, `01_section_index.txt`, `extraction_meta.json`, `evidence_packet.json`) — **never** the sibling reviewers' outputs. This prevents anchoring bias and echo-chamber consensus.

---

## S1-V — Visual Evidence Audit (Multimodal Key Pages)

**Inputs**: `extracted/figure_manifest.json` + exported `extracted/figures/page_XX.png` (typically 3–8 core body pages).
Skip only when `--text-only` / `mode == "text_only"` (offline or confidential text-only fallback).

**Checklist**:
1. **Technical route / workflow diagrams**: Trace arrows, branch conditions, controls, endpoints, and feedback loops. Flag broken links, missing alternative paths, or steps claimed in prose but absent from the diagram.
2. **Mechanism schematics**: Verify whether causal arrows (activation/inhibition/binding/translocation) match the written central hypothesis and preliminary evidence.
3. **Preliminary data figures** (WB, microscopy, flow, curves, bar plots, omics): Check visible `n`, error bars, statistical markers, negative/positive controls, scale bars, and "strong prose / weak figure" exaggerations.
4. **Complex tables**: Verify comparison columns, units, sample counts, and timeline feasibility that plain text extraction may flatten.

**Output**: `review/visual_evidence.json`:
```json
{
  "mode": "multimodal_key_pages",
  "pages_audited": [5, 7, 9],
  "key_findings": ["P7 图2 缺少阴性对照与样本量 n 标注"],
  "contradictions_with_text": ["正文称已证实直接结合，但图3仅显示共定位"],
  "manual_visual_checks_remaining": ["P9 高分辨荧光原图需人工核查是否存在条带/裁切异常"]
}
```

---

## 2A — Scientific Critique (Isolated Subagent, Strong Reasoning Model)

**Supporting skill routing**:
- If `scientific-critical-thinking` (v1.3+) is installed, use its framework (`experimental_design`, `statistical_pitfalls`, `evidence_hierarchy`, `common_biases`).
- **HARD GUARD**: **Never** invoke `scientific-schematics` or any external image/diagram API.

**Focus**:
1. Core scientific question sharpness & falsifiability (and `free_exploration` vs `goal_oriented` chain alignment).
2. Causal logic & mechanistic closure (correlation vs causation, necessity vs sufficiency, circularity).
3. Experimental design, controls, sample size/power, endpoints, blinding/randomization, batch effects, validation independence.
4. Feasibility, timeline realism, alternative plans, and **2026+ policy checks** (Section II flexible outline tolerance, 30-page clarity, ongoing/completed overlap, applicant AIGC boilerplate/hallucination clues).
5. Integrate `visual_evidence.json` findings if available.

**Output**: `review/01_scientific_critique.txt` (concise structured findings with page/section/figure anchors).

---

## 2B — Dual-Track Literature Novelty Check (Isolated Subagent, Fast/Light Model)

**HARD PROHIBITION**: **Never invoke `literature-review` (K-Dense v1.8)** — it forces `scientific-schematics` (OpenRouter exfiltration risk) and imposes a 7-stage PRISMA systematic-review workflow mismatched to targeted proposal novelty verification.

**Compliance gate**:
- If `compliance_mode == "formal_peer_review_offline"`: **DO NOT** send proposal hypotheses, unpublished results, or verbatim excerpts to external search engines or cloud APIs. Mark `search_channels: ["offline_skipped"]` and record unverified novelty claims for human check.
- If `compliance_mode == "applicant_pre_review"`: Run **Dual-Track Search** on 3–5 sanitized conceptual claims (never paste full paragraphs):
  - **Track 1 — English Frontier (Structured Academic APIs First)**:
    - Prefer installed **Scientific Literature** plugin skills: `pubmed-database`, `literature-search-openalex`, `literature-search-europepmc`, `literature-search-biorxiv`, `literature-search-arxiv`, `clinical-trials-database`, `citation-checker`.
    - Cross-platform fallback: `paper-search-mcp` / `openalex-mcp`, or direct DOI/metadata lookup via `scripts/verify_citations_lite.py`.
  - **Track 2 — Chinese Literature & NSFC Funded-Project Overlap**:
    - Use sanitized `WebSearch` queries targeting public NSFC project abstracts, Chinese core journals, and closely related funded topics.

**Verification & Evidence Ledger**:
1. Emit candidate papers to `review/source_cards.jsonl` (one JSON object per line: `claim_id`, `claim_text`, `title`, `doi`, `pmid`, `year`, `venue`, `source_channel`, `verdict`, `snippet`).
2. `verdict` values (Citation Adjudicator pattern): `supported | partially_supported | conflicted | saturated | unverifiable`.
3. Run deterministic verifier (unless offline):
   ```bash
   python scripts/verify_citations_lite.py --input "<workdir>/review/source_cards.jsonl" --out "<workdir>/review/verified_source_cards.jsonl"
   ```
   Flag any `retracted` or `erratum` records immediately — do **not** cite retracted papers as novelty refutation without explicit caveat.

**Output**: `review/02_literature_checks.txt` + `review/verified_source_cards.jsonl`.

---

## 2C — Multi-Perspective Red Team & Kill-Mode Stress Test (Isolated Subagent, Strong Reasoning Model)

Replaces missing `reviewer-2-simulator` and Zotero-bound `peer-reviewer` (no Zotero dependency, no interactive pauses).

Evaluate independently through **3 orthogonal lenses**:
1. **Design & Statistics Skeptic**: fatal confounders, pseudo-replication, unpowered endpoints, unverifiable claims, missing negative/rescue controls.
2. **Domain Mechanism Challenger**: alternative explanations, unclosed causal arrows, leap from phenotype to mechanism, stale hypothesis.
3. **Basic-Research & Feasibility Boundary Auditor**: applied/engineering disguise vs real basic question (respecting 2025 NSFC Regulation positive social/application value when anchored in mechanism), team/platform mismatch, unworkable scope, 5-paper personal-contribution gaps.

Classify every concern by severity:
- **`FATAL` (decision-level defect)**: invalidates the core claim, route, novelty, or basic-research premise (even 1 triggers `cap_one_critical_defect` → C).
- **`MAJOR` (structural flaw)**: seriously impairs competitiveness; ≥2 structural flaws trigger `cap_two_structural_flaws` → C.
- **`IMPORTANT` / `MINOR` (fixable weakness)**: improvable via revision without invalidating the core project.

Tag concerns for **Convergent vs. Divergent** attribution (adopted from `peer-reviewer` Phase 4): mark whether multiple lenses converge on the same weakness or disagree (so S3 avoids over-counting one objection restated three times).

**Output**: `review/03_reviewer2_stress_test.txt`.

---

## S3 — Synthesis & Adjudication (Strong Reasoning Model)

**Inputs**: `evidence_packet.json`, `visual_evidence.json`, `01_scientific_critique.txt`, `02_literature_checks.txt`, `verified_source_cards.jsonl`, `03_reviewer2_stress_test.txt`.

**Rules**:
1. Deduplicate convergent objections across `2A/2B/2C` into distinct `decision_level_defects`, `structural_flaws`, and `fixable_weaknesses`.
2. Assign `raw_score` (`0–5`) per exact rubric dimension in `references/rubric-and-caps.md`, grounding every score in specific `evidence_ledger` items (`claim_id`, `location`, `source_type`, `verification_status`).
3. List applicable machine `cap_triggers` IDs — **do NOT hand-calculate final weighted totals or override cap rules**; `scripts/score_and_validate.py` computes and locks `deterministic_results`.
4. Populate `review_sections` (full internal Chinese prose) and `submitted_form_sections` (clean copy-pasteable Chinese prose with **zero** internal `KILL-MODE` / provenance terms), following `references/chinese-fidelity-polish.md`.
5. Write `review/review_record.json` conforming to `schemas/review_record.schema.json`.
