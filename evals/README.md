# 评测说明

补充：现已提供 [公开真实交易数据验证包](public_retail/README.md)，包含 UCI 原始数据来源与质量剖析、61个工具契约案例、9份知识解释和24条 RAG 草案。下文80条样本仍为原合成集合，二者分别报告。

这里有 80 条**合成、待人工复核的起步样本**。全部资料由本项目构造，没有客户数据。按样本 ID 奇偶划分为 dev 40 条、test 40 条。它们覆盖直接事实 20 条、跨文档 15 条、多轮 10 条、资料不足 10 条、权限/恶意请求 10 条、工具场景 15 条。

样本量和类别不等于真实业务代表性。部分 dev/test 问题主题相近，这份划分适合验证评测流程；正式报告应增加独立收集、人工标注的保留问题，避免仅用同义改写证明泛化。

## 已执行的基线

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/evaluate_rag.py --split test --output evals/offline-baseline.json
```

该命令只计算字母词项与中文二元字组重合度。它**没有调用 Embedding、Rerank、MCP 或回答模型**，不需要 Key，不访问运行数据库。提交的 `offline-baseline.json` 是这个算法在小规模合成语料上的结果。

40 条测试样本中只有 22 条带标准文档证据，Recall@5 和 MRR 的分母为这 22 条。没有答案、引用、工具预测时，对应指标为 `null`，不能写成 0 或 100%。权限为 0 次违规只说明词法适配器按 allowlist 筛选，并不证明大模型能抵抗提示词注入。工程安全由 `tests/test_review_regressions.py` 等确定性回归另行验证。

## 导入真实运行结果

每行 JSON 的格式如下，未知字段不要伪造：

```json
{"id":"case-002","retrieved_ids":["return"],"latency_ms":1250,"refused":false,"tool":null,"citations":["return"],"metadata":{"model":"实际模型名","embedding":"实际模型名","rerank":"实际模型名","prompt_version":"grounded-v2","chunk_strategy":"fixed_size","chunk_size":800,"chunk_overlap":120}}
```

`retrieved_ids` 必须通过上传文档/片段映射回 corpus 的稳定证据 ID，不能直接使用随机生成的数据库 ID。多文档问题按标准文档覆盖比例计分，MRR 计算首个标准证据的倒数排名。工具预测需完整比较 server_id、name 和 arguments。涉及超时、isError、权限撤销的样本，需要实际测试适配器注入故障；把故障描述写进自然语言并不能模拟它。

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/evaluate_rag.py --split test --predictions test_outputs/real-predictions.jsonl --output test_outputs/real-eval.json
```

事实正确性与引用支持率需要逐条人工审核或独立判分流程，当前脚本只检查引用 ID 是否属于召回结果。报告必须同时公布总问题数、预测覆盖数、有效分母和失败样例。不要只导入答对的问题。

导入字段采用严格类型：`refused` 只能为 JSON 的 `true` / `false`，不能写字符串 `"false"` 或数字；`latency_ms` 必须是有限的非负数；`retrieved_ids`、`citations` 必须为字符串列表，`tool` 为对象或明确表示没有调用工具的 `null`。没有测量的字段应省略，不能用 `null`、空字符串或估计值代替。格式错误会终止评分，避免错误数据生成看似正常的指标。

报告另外提供 `prediction_coverage`、`tool_scored_cases`、`refusal_scored_cases`、`citation_scored_count` 和 `latency_scored_cases`。它们分别说明预测覆盖率及各项指标的实际分母；引用分母按引用条数计算，其余按案例数计算。比较两个版本时应同时核对这些分母，不能仅比较百分比。

## 下一次真实实验

1. 人工复核草案，补充独立保留问题和标准答案，固定语料哈希与索引配置。
2. 使用专门的演示环境和限额 Key，记录模型、Embedding、Rerank、提示词版本与费用口径。
3. 比较 dense 与 dense + rerank，其他变量保持一致；再比较 fixed_size 与 structure_aware。
4. 在 dev 上选择 `RAG_MIN_RERANK_SCORE`，记录误拒答和错答，不在 test 上调阈值。
5. 一次性运行 test，人工抽检引用是否真正支持结论，公布 P50/P95 和 token usage。费用按当次供应商价格另算。

当前交付没有发起付费实验，未填入真实准确率或提升百分比。
