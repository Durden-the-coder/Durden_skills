# Batch Preparation & Multi-Agent Orchestration

## 1. Deterministic Batch Prep (`batch_extract_and_qc.py`)

Prepare a directory of PDFs/TXTs in one pass:

```bash
python scripts/batch_extract_and_qc.py \
  --proposal-dir "<proposal_dir>" \
  --work-root "<work_root>" \
  --password-file "<optional_tsv>" \
  --text-only   # optional: skip PNG export for strict offline/text-only runs
```

Outputs under `<work_root>/_batch/`:
- `manifest.json` — structured batch index for automated workflows (`proposal`, `workdir`, `status`, `outline_era`, `estimated_body_pages`, `figures_exported`, `issues`)
- `manifest.tsv` — tabular summary
- `review_queue.tsv` — ready items only
- `review_status.tsv` — **preserves existing progress & notes on re-run** (pass `--reset-status` only to wipe)
- `review_task_index.tsv`, `review_tasks/*.md`, `review_prompts.txt` — fallback single-window task cards
- `extraction_qc_report.txt`

Stem collisions (e.g., `foo.pdf` + `foo.txt` or identical 80-char prefixes) automatically receive a 6-char SHA-1 suffix to prevent overwriting another proposal's cache.

---

## 2. Automated Parallel Execution (Recommended)

### Option A — Antigravity `run_workflow`
Use `workflows/nsfc_review_workflow.py`:
- **Pilot-first default**: Set `pilot_only=true` (default in batch mode) to run proposal #1 end-to-end and return a structured summary for user confirmation before processing the remaining N-1 proposals.
- **Controlled concurrency**: `max_concurrency` (default `4`) via `asyncio.Semaphore`.
- **Fault isolation**: Every proposal is wrapped in `try/except` so one failed PDF never cancels sibling reviews inside `parallel()`.
- **Model routing**:
  - Deterministic scripts (`extract`, `verify_citations_lite`, `score_and_validate`, `render`, `qc`, `collect`): **0 tokens**
  - `S1` fact/visual extraction, `S2B` literature check, `S5` polish check: `model="flash"`
  - `S2A` scientific critique, `S2C` red-team stress test, `S3` synthesis: `model="pro"`
- **Auto-handoff to ranking**: When `run_ranking=true`, automatically runs `nsfc-review-ranking/scripts/collect_review_results.py` to generate `_batch/ranking_digest.json` and dual-track rankings.

### Option B — Claude Code / Codex Subagent Pool
1. Spawn 3–5 independent subagents per batch wave (or 3 blind-review subagents per single proposal: `2A`, `2B`, `2C`).
2. Each proposal writes strictly to its own `nsfc-review-<stem>/review/review_record.json`.
3. Run `scripts/score_and_validate.py --write` + `scripts/render_nsfc_outputs.py` per proposal, then run `scripts/review_completion_qc.py --work-root <work_root>`.

### Option C — Manual Isolated Windows (Fallback)
When the runtime lacks subagents or `run_workflow`, use `_batch/review_prompts.txt` — **one proposal per fresh session/window**.
