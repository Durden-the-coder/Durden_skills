# NSFC 面上项目评审工作流（`nsfc-mianshang-review v1.0.0`）

面向国家自然科学基金面上项目的结构化评审 Skill（兼容 **2026+ “瘦身提质”改革框架**；2027 申请季请以最新官方指南为准）。

## 核心升级亮点（v1.0.0）

- **合规与保密边界显式分层**：区分 `applicant_pre_review`（申请人授权预审）与 `formal_peer_review_offline`（正式函评离线边界，严禁将未公开标书上传未经许可的公有云模型或向搜索引擎发送原句）。
- **渐进式披露瘦身**：`SKILL.md` 从 699 行 / 34.7KB 精简至 ~100 行 / <6.5KB，移除绑定单一客户端的 `allowed-tools`，补充 `agents/openai.yaml`。
- **单源 JSON + 确定性脚本算分与渲染**：LLM 只产出 `review/review_record.json` 的 0–5 原始分、证据台账与中文评语；由 `score_and_validate.py` 计算加权分、执行 14 项 `cap_triggers` 与 `ETHICS BLOCKER` 门禁；由 `render_nsfc_outputs.py` 确定性生成内部终稿 `05_final_review.txt` 与**可直接粘贴进 ISIS 系统的净版 `06_submitted_review_comment.txt`**（零 `KILL-MODE` 术语与英文头泄露）。
- **图文混合抽取**：`extract_nsfc_text.py` 支持 `fitz (PyMuPDF) → pdfplumber → pypdf → PyPDF2` 自动降级、空用户密码自动解锁、2026+/旧版双提纲索引、30 页正文上限估算，以及核心图页 PNG 导出（支持 `--text-only`）。
- **3 路隔离盲审 + 批量并行编排**：`2A` 科学批判、`2B` 双轨文献查新（移除高危 `literature-review` v1.8，改用 `scientific-literature` 插件/MCP + `verify_citations_lite.py` 撤稿/勘误核验 + 中文补充）、`2C` 多视角红队在独立干净上下文并行执行；配套 `workflows/nsfc_review_workflow.py`（Pilot 优先、Semaphore 并发、单本故障隔离、自动衔接 `nsfc-review-ranking`）。

## 目录结构

```text
nsfc-mianshang-review/
  SKILL.md                        # 精简入口（<6.5KB）
  agents/openai.yaml              # Codex 宿主元数据
  schemas/review_record.schema.json
  references/
    rubric-and-caps.md            # 双轨量表、14 项 cap IDs、A/B/C/D 映射与 2026+/2027 政策清单
    review-roles.md               # S1-V、2A、2B、2C、S3 角色协议
    chinese-fidelity-polish.md    # 中文保真润色（Audit -> Rewrite）
    output-templates.md           # 05/06 确定性渲染结构
    batch-and-orchestration.md    # 批处理与多 Agent 编排指南
  scripts/
    extract_nsfc_text.py
    verify_citations_lite.py
    score_and_validate.py
    render_nsfc_outputs.py
    review_completion_qc.py
    batch_extract_and_qc.py
  workflows/
    nsfc_review_workflow.py       # Antigravity run_workflow 并行编排
  tests/
    test_nsfc_mianshang.py
```

## 快速开始

```bash
# 单本预处理
python scripts/extract_nsfc_text.py --proposal "<proposal.pdf>" --init-review-files

# 文献核验（正式函评请加 --offline）
python scripts/verify_citations_lite.py --input "<workdir>/review/source_cards.jsonl" --out "<workdir>/review/verified_source_cards.jsonl"

# 确定性算分与校验（失败返回退出码 1）
python scripts/score_and_validate.py --workdir "<workdir>" --write

# 确定性渲染 05 / 06 与完成度 QC
python scripts/render_nsfc_outputs.py --workdir "<workdir>"
python scripts/review_completion_qc.py --workdir "<workdir>"
```

## 依赖说明

- 所有核心脚本与单元测试均为 **Python 标准库**实现（PDF 文本抽取可选 `PyMuPDF` / `pdfplumber` / `pypdf`；推荐安装 `PyMuPDF` 以启用关键图页自动导出）。
- 推荐搭配 Antigravity 官方 **`scientific-literature`** 插件进行英文文献结构化查新；**切勿**调用强制生图外发的 `literature-review` v1.8。
