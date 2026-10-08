# 求职项目描述

## 项目名称

**Plan AI｜企业知识问答与业务查询助手（RAG + MCP）**

技术栈：Python、FastAPI、Next.js、React、TypeScript、SQLite、Qdrant、Docker Compose、MCP。

2026-10-08 公开数据补充：可加入“引入 UCI Online Retail 54万余条公开真实历史交易，构建带来源哈希与原始行号的只读 MCP 查询；61组交易、客户及期间汇总与独立参考结果核对一致”。这是查询与集成验证，不是模型准确率或真实客户采用。证据见 [公开数据实验](public-data-validation-2026-10-08.md)。

## 简历四条版

- 构建员工问答端与管理后台，支持 PDF / DOCX / TXT 异步入库、可配置切块、Qdrant 向量召回和多知识库统一 Rerank，展示答案引用与原文片段。
- 实现先判断信息需求、再按需查询的路由：制度问题走 RAG，记录查询走 MCP，混合问题合并证据；使用服务与工具联合标识、JSON Schema 校验及跨轮补参状态，限制每轮一个已授权只读工具。
- 完善后端授权和一致性边界：知识库权限收回后拦截相关历史会话；索引采用新版本写入后切换；任务采用持久队列、租约和过期恢复，限制跨来源总并发。
- 建立故障回归、MCP HTTP 契约测试与问答 trace，补充 80 条合成评测草案、评分脚本及隔离演示环境；提供 Docker Compose、前端生产构建和 CI 检查配置。

## 篇幅紧时的两条版

- 基于 FastAPI、Next.js 与 Qdrant 实现企业 RAG 助手，支持多格式异步入库、授权范围检索、统一精排及可追溯引用，并接入受控 MCP 业务查询和缺参恢复。
- 针对权限撤销、索引更新失败和 worker 中断完善会话鉴权、版本切换与租约机制，配套故障回归、调用追踪和可重复评测脚手架。

## 项目介绍页开头

企业员工的业务问题常常需要同时查制度和查客户订单。Plan AI 用 RAG 获取内部资料，用只读 MCP 工具获取业务数据，并通过后端授权、参数校验、引用和持久状态组织成可检查的回答。当前内置 ERP 使用合成数据，项目重点展示 AI 应用工程与可靠性设计。

## 怎样放证据

| 简历表述 | 面试可展示的证据 |
| --- | --- |
| 历史权限隔离 | `test_revoked_secondary_kb_is_not_returned_or_reused` |
| 版本化索引 | `test_partial_new_index_failure_preserves_old_points` 与 active 过滤 |
| 租约恢复 | `test_stale_worker_cannot_complete_recovered_task` |
| MCP 兼容与补参 | 本地 HTTP 契约测试、补参表单、pending 状态 |
| 可重复评测 | `evals/README.md`、样本与基线文件、指标口径 |

没有真实实验前不填写准确率、费用下降或工时收益。可以写“建立评测流程”，不能把“80 条草案”写成“80 条人工验证的真实业务测试集”。个人职责请按真实参与范围填写。
