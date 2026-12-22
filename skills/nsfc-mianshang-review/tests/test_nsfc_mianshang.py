#!/usr/bin/env python
"""Pure-stdlib regression test suite for nsfc-mianshang-review v1.0.0."""

from __future__ import annotations

import ast
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import batch_extract_and_qc as batch_mod  # noqa: E402
import extract_nsfc_text as ext_mod  # noqa: E402
import render_nsfc_outputs as render_mod  # noqa: E402
import review_completion_qc as qc_mod  # noqa: E402
import score_and_validate as score_mod  # noqa: E402
import verify_citations_lite as cite_mod  # noqa: E402


def make_valid_record(rubric: str = "free_exploration", raw_score: float = 4.0) -> dict:
    dims = score_mod.RUBRICS[rubric]
    return {
        "schema_version": "1.0.0",
        "workflow_version": "1.0.0",
        "proposal_id": "NSFC-TEST-001",
        "proposal_title": "细胞代谢重编程调控免疫微环境机制研究",
        "source_file": "proposal.pdf",
        "outline_era": "2026+",
        "estimated_body_pages": 24,
        "body_pages_over_30": False,
        "compliance_mode": "applicant_pre_review",
        "research_attribute": {
            "applicant_selected": rubric,
            "workflow_inferred": rubric,
            "mismatch_level": "None",
            "evidence_chain": "前沿科学问题->核心假说->因果验证->普适机制。",
        },
        "ethics_gate": {
            "status": "PASS",
            "human_checks_needed": ["确认伦理批件号"],
            "aigc_disclosure_note": "未发现明显 AI 套话或虚构引用。",
        },
        "rubric_used": rubric,
        "dimension_scores": [
            {"dimension": name, "weight": weight, "raw_score": raw_score, "evidence_basis": f"{name} 证据充分"}
            for name, weight in dims
        ],
        "cap_triggers": [],
        "kill_mode": {
            "decision_level_defects": [],
            "structural_flaws": [],
            "fixable_weaknesses": ["需补充样本量功效估算"],
            "strict_internal_recommendation": "逻辑闭环较完整，建议进入重点讨论。",
        },
        "visual_audit": {
            "mode": "multimodal_key_pages",
            "pages_audited": [5, 8],
            "key_findings": ["P5 技术路线图逻辑清晰"],
            "manual_visual_checks_remaining": ["人工复核 P8 原始条带"],
        },
        "literature_audit": {
            "search_channels": ["pubmed", "openalex"],
            "source_cards_path": "review/verified_source_cards.jsonl",
            "verified_citation_count": 3,
            "retracted_or_erratum_flagged": 0,
            "novelty_verdict": "创新边界较清晰。",
        },
        "evidence_ledger": [
            {
                "claim_id": "C1",
                "location": "P5 图1",
                "source_type": "figure",
                "verification_status": "verified",
                "note": "路线图与正文一致",
            }
        ],
        "review_sections": {
            "overall_assessment": "项目聚焦明确的科学问题，假说清晰且验证设计较为严谨。",
            "main_strengths": ["核心科学问题聚焦", "前期数据支撑关键节点"],
            "innovation_assessment": "相较已有文献具备清晰差异化机制切入点。",
            "major_concerns": [],
            "minor_concerns": ["补充样本量估算细节"],
            "feasibility_and_risk": "团队平台匹配度高，替代方案明确。",
            "funding_recommendation_rationale": "建议优先资助。",
            "manual_review_reminder": ["请专家复核代表作署名与伦理附件。"],
        },
        "submitted_form_sections": {
            "comprehensive_evaluation_basis": "科学问题聚焦、创新性突出、研究方案可行。",
            "funding_opinion_basis": "各项评价指标均达到优先资助要求。",
            "scientific_evaluation_description": "本项目针对基础科学问题提出了可证伪的机制假说。",
            "specific_comment_1": "研究思路清晰，针对现有研究空白提出了有新意的机制切入点，论证逻辑较为扎实。",
            "specific_comment_2": "所凝练的科学问题明确，预期结果有助于深化对领域核心机制的认识。",
            "specific_comment_3": "申请人具备较好的前期研究基础与实验条件，建议进一步细化统计功效计算。",
        },
        "provenance": {
            "runtime_harness": "antigravity",
            "execution_topology": "run_workflow",
            "stages": {k: "completed" for k in score_mod.REQUIRED_PROVENANCE_STAGES},
            "generated_at": "2026-12-19T21:00:00",
        },
    }


class TestExtractNsfcText(unittest.TestCase):
    def test_blocked_workdir_allows_normal_windows_substring(self):
        self.assertFalse(ext_mod.is_blocked_workdir(Path(r"D:\Projects\Windows\test_review")))
        self.assertTrue(ext_mod.is_blocked_workdir(Path(r"C:\Users\Admin\.gemini\test")))
        self.assertTrue(ext_mod.is_blocked_workdir(Path(r"C:\Windows\Temp\test")))

    def test_empty_password_unlocks_owner_encrypted_pdf(self):
        class FakePage:
            def extract_text(self):
                return "项目名称：测试项目\n（一）立项依据\n" + ("有效研究内容文本。" * 100)

        class FakeReader:
            is_encrypted = True

            def __init__(self, _path):
                self.pages = [FakePage()]
                self.decrypt_calls = []

            def decrypt(self, pw):
                self.decrypt_calls.append(pw)
                return 2 if pw == "" else 0

        fake_instance = FakeReader("dummy")
        with mock.patch.object(ext_mod, "_try_import_fitz", return_value=None), \
             mock.patch.object(ext_mod, "_try_import_pdfplumber", return_value=None), \
             mock.patch.object(ext_mod, "try_import_pdf_reader", return_value=(lambda _p: fake_instance, "pypdf")):
            text, meta, _ = ext_mod.extract_pdf_text(Path("dummy.pdf"), password=None)
        self.assertEqual(meta["status"], "OK")
        self.assertEqual(fake_instance.decrypt_calls, [""])
        self.assertIn("测试项目", text)

    def test_dependency_error_not_misreported_as_password_error(self):
        class DependencyError(Exception):
            pass

        class FakeReader:
            is_encrypted = True
            pages = []

            def __init__(self, _path):
                pass

            def decrypt(self, _pw):
                raise DependencyError("cryptography>=3.1 is required for AES algorithm")

        with mock.patch.object(ext_mod, "_try_import_fitz", return_value=None), \
             mock.patch.object(ext_mod, "_try_import_pdfplumber", return_value=None), \
             mock.patch.object(ext_mod, "try_import_pdf_reader", return_value=(FakeReader, "pypdf")):
            _, meta, _ = ext_mod.extract_pdf_text(Path("aes.pdf"), password=None)
        self.assertEqual(meta["status"], "CRYPTOGRAPHY_DEPENDENCY_MISSING")

    def test_all_pages_error_pdf_not_marked_ok(self):
        class BadPage:
            def extract_text(self):
                raise RuntimeError("corrupt page stream with a very long error message " * 5)

        class FakeReader:
            is_encrypted = False

            def __init__(self, _path):
                self.pages = [BadPage() for _ in range(30)]

        with mock.patch.object(ext_mod, "_try_import_fitz", return_value=None), \
             mock.patch.object(ext_mod, "_try_import_pdfplumber", return_value=None), \
             mock.patch.object(ext_mod, "try_import_pdf_reader", return_value=(FakeReader, "pypdf")):
            _, meta, _ = ext_mod.extract_pdf_text(Path("corrupt.pdf"), password=None)
        self.assertEqual(meta["status"], "PDF_EXTRACTION_ALL_PAGES_FAILED")
        self.assertEqual(meta["non_whitespace_chars"], 0)
        self.assertEqual(meta["page_error_count"], 30)

    def test_pdf_open_error_does_not_write_empty_full_text(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdf = root / "broken.pdf"
            pdf.write_bytes(b"not a pdf")
            wd = root / "wd"
            with mock.patch.object(
                ext_mod,
                "extract_pdf_text",
                return_value=("", {"status": "PDF_OPEN_ERROR", "message": "bad header"}, {"figures_exported": []}),
            ), mock.patch.object(sys, "argv", ["extract_nsfc_text.py", "--proposal", str(pdf), "--workdir", str(wd)]):
                rc = ext_mod.main()
            self.assertEqual(rc, 4)
            self.assertFalse((wd / "extracted" / "00_full_text.txt").exists())
            report_text = (wd / "extracted" / "extraction_report.txt").read_text(encoding="utf-8")
            self.assertIn("extraction_report.txt", report_text)

    def test_gb18030_txt_decoding_and_section_analysis(self):
        sample = (
            "===== PAGE 1 =====\n"
            "项目名称：\n"
            "基于代谢重编程的免疫调控研究\n"
            "中文摘要\n"
            "这里是中文摘要内容。\n"
            "详见（二）研究内容部分。\n"
            "（一）立项依据\n"
            "立项背景...\n"
            "===== PAGE 2 =====\n"
            "（二）研究内容\n"
            "自主提纲小节...\n"
            "（三）研究基础\n"
            "3. 正在承担的与本项目相关的科研项目情况\n"
            "4. 完成国家自然科学基金项目情况\n"
            "另附该项目的研究工作总结摘要（限500字）\n"
            + ("===== PAGE 35 =====\n附件材料\n" if False else "")
        )
        # Simulate >30 body pages
        pages_extra = "\n".join(f"===== PAGE {i} =====\n正文第 {i} 页" for i in range(3, 35))
        sample_full = sample + "\n" + pages_extra + "\n===== PAGE 35 =====\n申请人简历\n"

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "gbk.txt"
            p.write_bytes(sample_full.encode("gb18030"))
            decoded, enc, repl = ext_mod.read_txt_with_fallback(p)
        self.assertEqual(enc, "gb18030")
        self.assertEqual(repl, 0)
        info = ext_mod.analyze_sections(decoded)
        self.assertEqual(info["outline_era"], "2026+")
        self.assertEqual(info["sections"]["chinese_abstract"][0], 1)
        self.assertEqual(info["sections"]["research_content"][0], 2)
        self.assertIsNotNone(info["sections"]["completed_nsfc_projects"])
        self.assertEqual(info["estimated_body_pages"], 34)
        self.assertTrue(info["body_pages_over_30"])

    def test_legacy_pre2026_outline_detected(self):
        legacy = (
            "===== PAGE 1 =====\n"
            "项目名称：旧提纲项目\n"
            "（一）立项依据与研究内容\n"
            "1. 立项依据\n"
            "2. 项目的研究内容\n"
            "===== PAGE 5 =====\n"
            "（二）研究基础与工作条件\n"
        )
        info = ext_mod.analyze_sections(legacy)
        self.assertEqual(info["outline_era"], "legacy_pre2026")
        self.assertIsNotNone(info["sections"]["research_content"])
        self.assertIsNotNone(info["sections"]["research_basis"])


class TestBatchExtractAndQc(unittest.TestCase):
    def test_collision_allocation_adds_hash_suffix(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p1 = root / "same_name.pdf"
            p2 = root / "same_name.txt"
            long_prefix = "A" * 90
            p3 = root / f"{long_prefix}_1.pdf"
            p4 = root / f"{long_prefix}_2.pdf"
            mapping = batch_mod.allocate_workdirs([p1, p2, p3, p4], root / "out")
            names = [p.name for p in mapping.values()]
            self.assertEqual(len(set(names)), 4)

    def test_blocks_low_text_ocr_needed(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td) / "nsfc-review-ocr"
            (wd / "extracted").mkdir(parents=True)
            (wd / "review").mkdir(parents=True)
            (wd / "extracted" / "00_full_text.txt").write_text("x" * 2000, encoding="utf-8")
            (wd / "extracted" / "01_section_index.txt").write_text("title: not found\n", encoding="utf-8")
            (wd / "extracted" / "extraction_report.txt").write_text(
                "STATUS\nLOW_TEXT_POSSIBLE_OCR_NEEDED\n", encoding="utf-8"
            )
            status, issues, _ = batch_mod.qc_workdir(wd)
            self.assertEqual(status, "NEEDS_ATTENTION")
            self.assertTrue(any("LOW_TEXT_POSSIBLE_OCR_NEEDED" in i for i in issues))

    def test_rerun_preserves_review_status_and_emits_manifest_json(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "proposals"
            pdir.mkdir()
            prop = pdir / "demo.txt"
            body = (
                "项目名称：测试项目\n中文摘要\n摘要内容。\n（一）立项依据\n"
                + ("立项依据内容丰富完整。" * 100)
                + "\n（二）研究内容\n"
                + ("研究内容详细合理。" * 100)
                + "\n（三）研究基础\n"
                + ("前期基础扎实可靠。" * 100)
            )
            prop.write_text(body, encoding="utf-8")
            wroot = root / "work"
            batch_dir = wroot / "_batch"

            with mock.patch.object(
                sys, "argv", ["batch_extract_and_qc.py", "--proposal-dir", str(pdir), "--work-root", str(wroot)]
            ):
                rc = batch_mod.main()
            self.assertEqual(rc, 0)
            self.assertTrue((batch_dir / "manifest.json").exists())

            # Simulate user progress update.
            status_tsv = batch_dir / "review_status.tsv"
            rows = list(csv.DictReader(status_tsv.open("r", encoding="utf-8-sig"), delimiter="\t"))
            rows[0]["review_status"] = "COMPLETED"
            rows[0]["notes"] = "已审完"
            batch_mod.write_tsv(status_tsv, rows, ["index", "proposal", "workdir", "task_file", "review_status", "notes"])

            # Re-run without --reset-status.
            with mock.patch.object(
                sys, "argv", ["batch_extract_and_qc.py", "--proposal-dir", str(pdir), "--work-root", str(wroot)]
            ):
                batch_mod.main()
            rows_after = list(csv.DictReader(status_tsv.open("r", encoding="utf-8-sig"), delimiter="\t"))
            self.assertEqual(rows_after[0]["review_status"], "COMPLETED")
            self.assertEqual(rows_after[0]["notes"], "已审完")


class TestScoreRenderAndQc(unittest.TestCase):
    def test_scoring_free_and_goal_oriented_and_cap_rules(self):
        rec = make_valid_record("free_exploration", raw_score=4.2)
        ok, errs, norm = score_mod.validate_and_score(rec)
        self.assertTrue(ok, errs)
        self.assertAlmostEqual(norm["deterministic_results"]["total_weighted_score"], 84.0)
        self.assertEqual(norm["deterministic_results"]["final_funding_grade"], "A")
        self.assertEqual(norm["deterministic_results"]["comprehensive_evaluation"], "A")

        # Moderate attribute mismatch caps A -> B.
        rec["research_attribute"]["mismatch_level"] = "Moderate"
        ok, _, norm = score_mod.validate_and_score(rec)
        self.assertTrue(ok)
        self.assertEqual(norm["deterministic_results"]["final_funding_grade"], "B")
        self.assertIn("cap_attr_mismatch_moderate", norm["deterministic_results"]["cap_rules_applied"])

        # Two structural flaws cap -> C.
        rec_go = make_valid_record("goal_oriented", raw_score=4.0)
        rec_go["kill_mode"]["structural_flaws"] = ["缺陷1", "缺陷2"]
        ok, _, norm = score_mod.validate_and_score(rec_go)
        self.assertTrue(ok)
        self.assertEqual(norm["deterministic_results"]["final_funding_grade"], "C")
        self.assertEqual(norm["deterministic_results"]["comprehensive_evaluation"], "C")

        # Ethics BLOCKER halts scoring.
        rec_eth = make_valid_record("free_exploration", raw_score=4.5)
        rec_eth["ethics_gate"]["status"] = "BLOCKER"
        ok, _, norm = score_mod.validate_and_score(rec_eth)
        self.assertTrue(ok)
        self.assertTrue(norm["deterministic_results"]["scoring_halted"])
        self.assertIsNone(norm["deterministic_results"]["total_weighted_score"])
        self.assertEqual(norm["deterministic_results"]["final_funding_grade"], "BLOCKED_ETHICS")

    def test_validation_blocks_leak_and_placeholders(self):
        rec = make_valid_record()
        rec["submitted_form_sections"]["specific_comment_1"] = "内部 KILL-MODE DECISION 判定通过"
        ok, errs, _ = score_mod.validate_and_score(rec)
        self.assertFalse(ok)
        self.assertTrue(any("KILL-MODE" in e for e in errs))

        rec2 = make_valid_record()
        rec2["review_sections"]["overall_assessment"] = "此处待补充"
        ok, errs, _ = score_mod.validate_and_score(rec2)
        self.assertFalse(ok)
        self.assertTrue(any("待补充" in e for e in errs))

    def test_render_clean_06_and_v1_qc_pass_and_single_workdir_output(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td) / "nsfc-review-demo"
            rdir = wd / "review"
            rdir.mkdir(parents=True)
            rec_path = rdir / "review_record.json"
            rec_path.write_text(json.dumps(make_valid_record(), ensure_ascii=False, indent=2), encoding="utf-8")

            ok, errs, out_05, out_06 = render_mod.render_workdir(rec_path)
            self.assertTrue(ok, errs)
            self.assertIsNotNone(out_05)
            self.assertIsNotNone(out_06)

            txt_06 = out_06.read_text(encoding="utf-8")
            copyable = txt_06.split(render_mod.SUBMIT_SEPARATOR)[0]
            self.assertNotIn("NSFC_REVIEW_STAGE_PROVENANCE", copyable)
            self.assertNotIn("KILL-MODE", copyable)
            self.assertNotIn("cap_", copyable)

            with mock.patch.object(sys, "argv", ["review_completion_qc.py", "--workdir", str(wd)]):
                rc = qc_mod.main()
            self.assertEqual(rc, 0)
            self.assertTrue((wd / "review" / "review_completion_qc.tsv").exists())
            self.assertFalse((Path(td) / "_batch").exists())

    def test_legacy_qc_uppercase_chinese_passes_and_bad_avg5_fails(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td) / "nsfc-review-legacy"
            rdir = wd / "review"
            rdir.mkdir(parents=True)
            hdr = (
                "NSFC_REVIEW_STAGE_PROVENANCE\n"
                "workflow_version: 0.5.7\n"
                "attempted_skill_call: no\n"
                "skill_call_result: runtime_not_supported\n"
                "execution_mode: fallback_agent_role\n"
                "status: completed\n\n"
            )
            for name in qc_mod.REVIEW_STAGE_FILES:
                content = hdr + " substantive content "
                if name == "04_peer_review_draft.txt":
                    content += "\nKILL-MODE DECISION\nNone\n"
                elif name == "05_final_review.txt":
                    content += (
                        "\nRESEARCH ATTRIBUTE: free_exploration\n"
                        "Total weighted score: 78.0/100\n"
                        "加权总分：约 78/100\n"
                        "Raw score /5\nWeighted points\n"
                        "Grade before cap rules: B\n"
                        "Final grade after cap rules: B\n"
                        "KILL-MODE DECISION\nMANUAL-REVIEW REMINDER\nFUNDING RECOMMENDATION\n"
                    )
                elif name == "06_submitted_review_comment.txt":
                    content += (
                        "\nCOMPREHENSIVE EVALUATION\nFUNDING OPINION\nKILL-MODE DECISION\n"
                        "SCIENTIFIC EVALUATION DESCRIPTION\nSPECIFIC REVIEW COMMENTS\nMANUAL REVIEW REMINDER\n"
                    )
                (rdir / name).write_text(content, encoding="utf-8")

            status, issues, _ = qc_mod.qc_review_workdir(wd)
            self.assertEqual(status, "REVIEW_QC_PASS", issues)

            # Now inject genuine 0-5 average bug.
            bad_05 = (rdir / "05_final_review.txt").read_text(encoding="utf-8") + "\n综合均分：3.2/5\n"
            (rdir / "05_final_review.txt").write_text(bad_05, encoding="utf-8")
            status2, issues2, _ = qc_mod.qc_review_workdir(wd)
            self.assertEqual(status2, "NEEDS_ATTENTION")
            self.assertTrue(any("0-5 average" in i for i in issues2))


class TestVerifyCitationsLite(unittest.TestCase):
    def test_offline_jsonl_and_mocked_retraction_flagging(self):
        with tempfile.TemporaryDirectory() as td:
            in_p = Path(td) / "cards.jsonl"
            out_p = Path(td) / "out.jsonl"
            in_p.write_text(
                json.dumps({"claim_id": "C1", "title": "Paper A", "doi": "10.1000/xyz", "verdict": "supported"}) + "\n",
                encoding="utf-8",
            )
            summary = cite_mod.verify_jsonl(in_p, out_p, offline=True)
            self.assertEqual(summary["offline_schema_only"], 1)
            self.assertEqual(summary["schema_invalid"], 0)

        with mock.patch.object(
            cite_mod, "check_crossref", return_value={"matched": True, "title": "Paper A", "year": 2025}
        ), mock.patch.object(
            cite_mod,
            "check_europe_pmc",
            return_value={
                "matched": True,
                "retracted": True,
                "erratum": False,
                "integrity_flags": ["pubType:Retracted Publication"],
            },
        ), mock.patch.object(
            cite_mod, "check_openalex", return_value={"matched": True, "is_retracted": True}
        ):
            res = cite_mod.verify_card(
                {"claim_id": "C1", "title": "Paper A", "doi": "https://doi.org/10.1000/XYZ", "verdict": "conflicted"}
            )
        self.assertEqual(res["normalized_doi"], "10.1000/xyz")
        self.assertEqual(res["verification_status"], "retracted_flagged")
        self.assertTrue(res["retracted_or_erratum"])


class TestWorkflowSyntax(unittest.TestCase):
    def test_run_workflow_script_parses_with_top_level_await(self):
        wf_path = SKILL_DIR / "workflows" / "nsfc_review_workflow.py"
        src = wf_path.read_text(encoding="utf-8")
        compile(src, str(wf_path), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)


if __name__ == "__main__":
    unittest.main()
