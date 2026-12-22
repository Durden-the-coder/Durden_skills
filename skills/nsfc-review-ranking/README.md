# nsfc-review-ranking (`v1.0.0`)

对多份 `nsfc-mianshang-review`（`v1.0.0` JSON 或历史 `v0.5.7` TXT）评审结果进行跨本横向比较、双轨（“同类相比”）校准、置信度审计与批次分布诊断。

## 快速使用

```bash
python scripts/collect_review_results.py \
  --root "<root_dir>" \
  --out "<root_dir>/nsfc_review_ranking_inventory.txt" \
  --json-out "<root_dir>/ranking_digest.json"
```

- 优先读取 `review/review_record.json`（零正则错误、完整保留 Cap Rules、Ethics BLOCKER 与双字段评价）。
- 自动兼容历史 `05_final_review.txt`、`06_submitted_review_comment.txt` 与旧版 `04_final_review.txt`（已修复 UTF-8 BOM、精简缓存误杀、否定句极性反转与全角冒号/表格分数漏抓）。
- 仅在 `ranking_digest.json` 不足以区分平局或复核异常警示时，按需阅读单本 `05` 文件。
