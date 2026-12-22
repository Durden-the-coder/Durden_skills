"""Antigravity run_workflow orchestrator for nsfc-mianshang-review v1.0.0.

Supports:
  - mode="single": hybrid prep -> S1 parallel fact+visual -> S2 3-way isolated blind review
                   -> S3 synthesis -> S4 deterministic score/cap gate (with 1 auto-repair)
                   -> S5 deterministic render & QC.
  - mode="batch":  batch_extract_and_qc.py -> Pilot-first confirmation (pilot_only=True default)
                   -> bounded concurrent review (Semaphore) with per-proposal fault isolation
                   -> automatic handoff to nsfc-review-ranking collect_review_results.py.

Note: Written for Antigravity's run_workflow runtime (uses top-level `await` inside `run()`).
Validate syntax with `compile(src, path, 'exec', flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)`.
"""

import asyncio
import json
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_ROOT / "scripts"
RANKING_COLLECT = SKILL_ROOT.parent / "nsfc-review-ranking" / "scripts" / "collect_review_results.py"


async def _run_shell(cmd: str) -> str:
    return await call_tool("run_command", CommandLine=cmd, WaitMsBeforeAsync=10000, toolSummary="Run NSFC workflow script")


async def review_single_workdir(
    workdir: str,
    compliance_mode: str,
    text_only: bool,
) -> dict:
    wd = Path(workdir)
    meta_path = wd / "extracted" / "extraction_meta.json"
    fig_manifest_path = wd / "extracted" / "figure_manifest.json"
    full_txt = wd / "extracted" / "00_full_text.txt"
    idx_txt = wd / "extracted" / "01_section_index.txt"
    record_path = wd / "review" / "review_record.json"

    try:
        # S1: Fact packet (TXT) and Visual Audit (exported key PNGs) in parallel using light model.
        s1_tasks = [
            agent(
                f"Read {full_txt}, {idx_txt}, and {meta_path}. "
                f"Extract a compact structured evidence packet into {wd / 'review' / 'evidence_packet.json'} "
                f"covering title, research attribute, core question, hypothesis, innovation claims, "
                f"route summary, preliminary basis, representative papers personal contributions, and ongoing/completed overlap.",
                schema={"type": "string"},
                role=f"S1 Fact {wd.name}",
                model="flash",
            )
        ]
        if not text_only:
            s1_tasks.append(
                agent(
                    f"Read {fig_manifest_path}. If figures_exported is non-empty, inspect each exported PNG "
                    f"(never the raw PDF) following {SKILL_ROOT / 'references' / 'review-roles.md'} S1-V, "
                    f"and write {wd / 'review' / 'visual_evidence.json'}. If empty, write a text_only stub JSON.",
                    schema={"type": "string"},
                    role=f"S1 Visual {wd.name}",
                    model="flash",
                )
            )
        await parallel(s1_tasks, lambda coro: coro)

        # S2: 3-Way Isolated Blind Review (separate clean contexts — never read sibling outputs).
        lit_instruction = (
            "Offline formal peer review mode: DO NOT run WebSearch or external APIs. "
            "List novelty claims needing human verification and write offline_skipped status."
            if compliance_mode == "formal_peer_review_offline"
            else (
                "Applicant pre-review mode: use sanitized conceptual queries via installed scientific-literature "
                "plugin/MCP (NEVER invoke literature-review v1.8 or scientific-schematics) + WebSearch for Chinese/NSFC overlap. "
                f"Write {wd / 'review' / 'source_cards.jsonl'} and verify via {SCRIPTS / 'verify_citations_lite.py'}."
            )
        )

        s2_specs = [
            (
                f"2A Critique {wd.name}",
                "pro",
                f"Follow {SKILL_ROOT / 'references' / 'review-roles.md'} section 2A. "
                f"Read ONLY {wd / 'review' / 'evidence_packet.json'}, {full_txt}, {idx_txt}, "
                f"and optional {wd / 'review' / 'visual_evidence.json'}. "
                f"Write {wd / 'review' / '01_scientific_critique.txt'}. Do not read 02 or 03.",
            ),
            (
                f"2B Literature {wd.name}",
                "flash",
                f"Follow {SKILL_ROOT / 'references' / 'review-roles.md'} section 2B. "
                f"Read ONLY {wd / 'review' / 'evidence_packet.json'} and {idx_txt}. {lit_instruction} "
                f"Write {wd / 'review' / '02_literature_checks.txt'}. Do not read 01 or 03.",
            ),
            (
                f"2C RedTeam {wd.name}",
                "pro",
                f"Follow {SKILL_ROOT / 'references' / 'review-roles.md'} section 2C (3 orthogonal lenses, "
                f"FATAL/MAJOR/IMPORTANT/MINOR, Convergent vs Divergent). "
                f"Read ONLY {wd / 'review' / 'evidence_packet.json'}, {full_txt}, and optional {wd / 'review' / 'visual_evidence.json'}. "
                f"Write {wd / 'review' / '03_reviewer2_stress_test.txt'}. Do not read 01 or 02.",
            ),
        ]
        await parallel(
            s2_specs,
            lambda spec: agent(spec[2], schema={"type": "string"}, role=spec[0], model=spec[1]),
        )

        # S3: Synthesis & Adjudication into canonical review_record.json.
        await agent(
            f"Follow {SKILL_ROOT / 'references' / 'review-roles.md'} section S3, "
            f"{SKILL_ROOT / 'references' / 'rubric-and-caps.md'}, "
            f"{SKILL_ROOT / 'references' / 'chinese-fidelity-polish.md'}, and "
            f"{SKILL_ROOT / 'schemas' / 'review_record.schema.json'}. "
            f"Read evidence_packet.json, visual_evidence.json (if present), 01/02/03, and verified_source_cards.jsonl (if present). "
            f"Write complete {record_path} (compliance_mode='{compliance_mode}', execution_topology='run_workflow'). "
            f"Do NOT calculate final weighted score yourself and do NOT leak KILL-MODE into submitted_form_sections.",
            schema={"type": "string"},
            role=f"S3 Synthesis {wd.name}",
            model="pro",
        )

        # S4: Deterministic validation & scoring gate (1 automatic repair attempt on error).
        for attempt in range(2):
            try:
                await _run_shell(f'python "{SCRIPTS / "score_and_validate.py"}" --workdir "{wd}" --write')
                break
            except Exception as val_err:
                if attempt == 1:
                    raise
                await agent(
                    f"Fix validation errors in {record_path}:\n{val_err}\n"
                    f"Keep all scientific judgments truthful and remove any placeholders or forbidden form markers.",
                    schema={"type": "string"},
                    role=f"S4 Repair {wd.name}",
                    model="flash",
                )

        # S5: Deterministic render & completion QC.
        await _run_shell(f'python "{SCRIPTS / "render_nsfc_outputs.py"}" --workdir "{wd}"')
        await _run_shell(f'python "{SCRIPTS / "review_completion_qc.py"}" --workdir "{wd}"')

        rec = json.loads(record_path.read_text(encoding="utf-8-sig"))
        det = rec.get("deterministic_results", {})
        return {
            "workdir": str(wd),
            "status": "COMPLETED",
            "proposal_title": rec.get("proposal_title", ""),
            "rubric_used": rec.get("rubric_used", ""),
            "total_weighted_score": det.get("total_weighted_score"),
            "final_funding_grade": det.get("final_funding_grade"),
            "comprehensive_evaluation": det.get("comprehensive_evaluation"),
        }
    except Exception as exc:
        return {"workdir": str(wd), "status": "ERROR", "error": str(exc)}


async def run(cfg: dict) -> dict:
    mode = cfg.get("mode", "single")
    compliance_mode = cfg.get("compliance_mode", "applicant_pre_review")
    text_only = bool(cfg.get("text_only", compliance_mode == "formal_peer_review_offline"))

    if mode == "single":
        proposal = cfg["proposal"]
        workdir = cfg.get("workdir")
        phase("Prep")
        cmd = f'python "{SCRIPTS / "extract_nsfc_text.py"}" --proposal "{proposal}" --init-review-files'
        if workdir:
            cmd += f' --workdir "{workdir}"'
        if text_only:
            cmd += " --text-only"
        out = await _run_shell(cmd)
        if not workdir:
            for line in out.splitlines():
                if line.startswith("Workdir: "):
                    workdir = line.split("Workdir: ", 1)[1].strip()
                    break
        phase("Review")
        res = await review_single_workdir(workdir, compliance_mode, text_only)
        log(json.dumps(res, ensure_ascii=False))
        return res

    # Batch mode
    proposal_dir = cfg["input_dir"]
    work_root = cfg.get("root_dir") or str(Path(proposal_dir).parent)
    pilot_only = bool(cfg.get("pilot_only", True))
    max_concurrency = max(1, int(cfg.get("max_concurrency", 4)))
    run_ranking = bool(cfg.get("run_ranking", True))

    phase("Batch Prep")
    prep_cmd = f'python "{SCRIPTS / "batch_extract_and_qc.py"}" --proposal-dir "{proposal_dir}" --work-root "{work_root}"'
    if text_only:
        prep_cmd += " --text-only"
    await _run_shell(prep_cmd)

    manifest_path = Path(work_root) / "_batch" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    ready = [item for item in manifest.get("items", []) if item.get("status") == "READY_FOR_REVIEW"]
    log(f"Ready proposals: {len(ready)}")
    if not ready:
        return {"status": "NO_READY_PROPOSALS", "manifest": str(manifest_path)}

    targets = ready[:1] if pilot_only else ready
    sem = asyncio.Semaphore(max_concurrency)

    async def _bounded(item: dict) -> dict:
        async with sem:
            return await review_single_workdir(item["workdir"], compliance_mode, text_only)

    phase("Pilot Review" if pilot_only else "Batch Review")
    results = await parallel(targets, _bounded)

    ranking_summary = None
    if not pilot_only and run_ranking and RANKING_COLLECT.exists():
        phase("Ranking Digest")
        inv_txt = Path(work_root) / "nsfc_review_ranking_inventory.txt"
        inv_json = Path(work_root) / "ranking_digest.json"
        await _run_shell(
            f'python "{RANKING_COLLECT}" --root "{work_root}" --out "{inv_txt}" --json-out "{inv_json}"'
        )
        ranking_summary = {"inventory_txt": str(inv_txt), "ranking_digest_json": str(inv_json)}

    return {
        "status": "PILOT_COMPLETE_AWAITING_CONFIRMATION" if pilot_only else "BATCH_COMPLETE",
        "total_ready": len(ready),
        "processed": len(results),
        "results": results,
        "ranking": ranking_summary,
    }


result = await run(args)
print(json.dumps(result, ensure_ascii=False, indent=2))
