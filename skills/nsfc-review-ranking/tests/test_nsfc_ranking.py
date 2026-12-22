#!/usr/bin/env python
"""Pure-stdlib regression test suite for nsfc-review-ranking v1.0.0."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
MIANSHANG_SCRIPTS = SKILL_DIR.parent / "nsfc-mianshang-review" / "scripts"
for p in (SCRIPTS_DIR, MIANSHANG_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import collect_review_results as col  # noqa: E402
import score_and_validate as score_mod  # noqa: E402


def make_v1_json(proposal_id: str, rubric: str, raw_score: float, ethics: str = "PASS", caps: list[str] | None = None) -> dict:
    dims = score_mod.RUBRICS[rubric]
    rec = {
        "schema_version": "1.0.0",
        "workflow_version": "1.0.0",
        "proposal_id": proposal_id,
        "proposal_title": f"标题 {proposal_id}",
        "source_file": f"{proposal_id}.pdf",
        "outline_era": "2026+",
        "estimated_body_pages": 20,
        "body_pages_over_30": False,
        "compliance_mode": "applicant_pre_review",
        "research_attribute": {
            "applicant_selected": rubric,
            "workflow_inferred": rubric,
            "mismatch_level": "None",
            "evidence_chain": "完整链条",
        },
        "ethics_gate": {"status": ethics, "human_checks_needed": [], "aigc_disclosure_note": "ok"},
        "rubric_used": rubric,
        "dimension_scores": [
            {"dimension": name, "weight": weight, "raw_score": raw_score, "evidence_basis": "依据明确"}
            for name, weight in dims
        ],
        "cap_triggers": caps or [],
        "kill_mode": {
            "decision_level_defects": [],
            "structural_flaws": [],
            "fixable_weaknesses": [],
            "strict_internal_recommendation": "内部评估完成",
        },
        "visual_audit": {
            "mode": "multimodal_key_pages",
            "pages_audited": [4],
            "key_findings": ["清晰"],
            "manual_visual_checks_remaining": [],
        },
        "literature_audit": {
            "search_channels": ["pubmed"],
            "source_cards_path": "review/verified_source_cards.jsonl",
            "verified_citation_count": 2,
            "retracted_or_erratum_flagged": 0,
            "novelty_verdict": "有新意",
        },
        "evidence_ledger": [{"claim_id": "C1", "location": "P4", "source_type": "text", "verification_status": "verified", "note": ""}],
        "review_sections": {
            "overall_assessment": "整体完整",
            "main_strengths": ["优势一"],
            "innovation_assessment": "创新清晰",
            "major_concerns": [],
            "minor_concerns": [],
            "feasibility_and_risk": "可行",
            "funding_recommendation_rationale": "理由明确",
            "manual_review_reminder": ["人工核查附件"],
        },
        "submitted_form_sections": {
            "comprehensive_evaluation_basis": "依据清晰",
            "funding_opinion_basis": "依据清晰",
            "scientific_evaluation_description": "科学评价描述",
            "specific_comment_1": "意见1",
            "specific_comment_2": "意见2",
            "specific_comment_3": "意见3",
        },
        "provenance": {
            "runtime_harness": "antigravity",
            "execution_topology": "run_workflow",
            "stages": {k: "completed" for k in score_mod.REQUIRED_PROVENANCE_STAGES},
            "generated_at": "2026-12-19T21:00:00",
        },
    }
    _, _, norm = score_mod.validate_and_score(rec)
    return norm


class TestLegacyRegexRegressions(unittest.TestCase):
    def test_utf8_bom_provenance_header_parsed(self):
        text = (
            "\ufeffNSFC_REVIEW_STAGE_PROVENANCE\n"
            "status: completed\n"
            "execution_mode: explicit_skill_call\n"
            "skill_call_result: success\n\n"
            "BODY CONTENT\n"
            "status: pending\n"
        )
        hdr = col.parse_provenance_header(text)
        self.assertEqual(hdr.get("status"), "completed")
        self.assertEqual(hdr.get("execution_mode"), "explicit_skill_call")

    def test_recommendation_no_polarity_reversal(self):
        cases = [
            ("Funding opinion: C not funded", "not funded"),
            (
                "FUNDING OPINION\n- Selected option: C not funded\n- Basis: proposal is not fundable due to flaws.\n",
                "not funded",
            ),
            (
                "OVERALL ASSESSMENT\n该项目尚未达到优先资助或可资助水平。\n\n"
                "SCORING SUMMARY AND CAP RULES\nFunding opinion: C 不予资助\n\n"
                "FUNDING RECOMMENDATION\n不予资助\n",
                "不予资助",
            ),
            ("资助建议：不建议优先资助，建议暂缓或不予资助", "不予资助"),
            ("FUNDING RECOMMENDATION\nThis application cannot be recommended for funding.", "not funded"),
            ("OVERALL ASSESSMENT\n与常规可资助项目相比缺乏亮点。\n**资助意见**：C. 不予资助", "不予资助"),
        ]
        for text, expected in cases:
            self.assertEqual(col.extract_recommendation(text), expected, msg=f"failed on: {text}")

    def test_score_extraction_formats_and_bounds(self):
        self.assertEqual(col.extract_score("Total weighted score：74.5/100"), "74.5/100")
        self.assertEqual(col.extract_score("**Total weighted score**: **74.5**/100"), "74.5/100")
        self.assertEqual(col.extract_score("**总加权分**：72/100"), "72.0/100")
        self.assertEqual(
            col.extract_score("| Total weighted score | 100 | — | 74.5/100 |"),
            "74.5/100",
        )
        self.assertEqual(col.extract_score("Total weighted score: 120/100"), "not_found")

    def test_body_protocol_violation_phrase_not_false_positive(self):
        hdr = {
            "status": "completed",
            "execution_mode": "explicit_skill_call",
            "skill_call_result": "success",
            "attempted_skill_call": "yes",
        }
        text = "No clinical protocol violation was identified. " + ("analysis " * 200)
        cls, _ = col.classify_artifact(text, hdr)
        self.assertEqual(cls, "explicit_skill_call")


class TestCollectCandidatesAndDigest(unittest.TestCase):
    def test_thin_cache_does_not_veto_and_custom_dir_discovered(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cand = root / "custom_project_folder"
            rdir = cand / "review"
            rdir.mkdir(parents=True)
            hdr = (
                "NSFC_REVIEW_STAGE_PROVENANCE\n"
                "workflow_version: 0.5.7\n"
                "attempted_skill_call: yes\n"
                "skill_call_result: success\n"
                "execution_mode: explicit_skill_call\n"
                "status: completed\n\n"
            )
            body = "x" * 1500
            for name in (
                "01_scientific_critique.txt",
                "02_literature_checks.txt",
                "03_reviewer2_stress_test.txt",
                "04_peer_review_draft.txt",
            ):
                (rdir / name).write_text(hdr + body, encoding="utf-8")
            (rdir / "05_final_review.txt").write_text(
                hdr + body + "\nRubric used: free_exploration\nTotal weighted score: 74.0/100\n"
                "Grade before cap rules: B\nFinal grade after cap rules: C\n"
                "Cap rules triggered: two structural flaws\nFunding opinion: C 不予资助\n",
                encoding="utf-8",
            )
            (rdir / "06_submitted_review_comment.txt").write_text(
                "\ufeff" + hdr + body + "\nFUNDING OPINION\n- Selected option: C 不予资助\n",
                encoding="utf-8",
            )
            # Thin cache (<1800 chars, no provenance header) + stale 04_final_review.txt.
            (rdir / "nsfc_review_cache.txt").write_text("brief cache", encoding="utf-8")
            (rdir / "04_final_review.txt").write_text("stale", encoding="utf-8")

            records = col.collect_candidates(root=root)
            self.assertEqual(len(records), 1)
            rec = records[0]
            self.assertEqual(rec.input_quality, "Q1")
            self.assertEqual(rec.final_funding_grade, "C")
            self.assertEqual(rec.recommendation_final, "不予资助")
            self.assertEqual(rec.recommendation_submitted, "不予资助")

    def test_v1_json_dual_track_digest_and_inflation_warning_and_mkdir(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            configs = [
                ("p1", "free_exploration", 4.5, "PASS", []),  # A
                ("p2", "free_exploration", 4.2, "PASS", []),  # A
                ("p3", "goal_oriented", 3.5, "PASS", []),     # B
                ("p4", "goal_oriented", 2.0, "PASS", ["cap_applied_not_basic"]),  # C/D
                ("p5", "free_exploration", 4.0, "BLOCKER", []),  # Q4 excluded
            ]
            for pid, rub, raw, eth, caps in configs:
                rdir = root / f"proj_{pid}" / "review"
                rdir.mkdir(parents=True)
                data = make_v1_json(pid, rub, raw, ethics=eth, caps=caps)
                (rdir / "review_record.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                (rdir / "05_final_review.txt").write_text("rendered 05", encoding="utf-8")
                (rdir / "06_submitted_review_comment.txt").write_text("rendered 06", encoding="utf-8")

            out_txt = root / "nested_out" / "inv.txt"
            out_json = root / "nested_out" / "digest.json"
            with mock.patch.object(
                sys,
                "argv",
                ["collect_review_results.py", "--root", str(root), "--out", str(out_txt), "--json-out", str(out_json)],
            ):
                rc = col.main()
            self.assertEqual(rc, 0)
            self.assertTrue(out_txt.exists())
            digest = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(digest["overall_stats"]["rankable_count"], 4)
            self.assertEqual(digest["overall_stats"]["excluded_q4_count"], 1)
            self.assertEqual(digest["track_stats"]["free_exploration"]["rankable_count"], 2)
            self.assertEqual(digest["track_stats"]["goal_oriented"]["rankable_count"], 2)
            self.assertTrue(any("PANEL_INFLATION_WARNING" in w for w in digest["warnings"]))
            p4 = next(p for p in digest["proposals"] if p["proposal_title"] == "标题 p4")
            self.assertEqual(p4["comprehensive_evaluation"], "D")
            self.assertEqual(p4["final_funding_grade"], "C")
            p5 = next(p for p in digest["proposals"] if p["proposal_title"] == "标题 p5")
            self.assertEqual(p5["input_quality"], "Q4")
            self.assertEqual(p5["ethics_gate"], "BLOCKER")


if __name__ == "__main__":
    unittest.main()
