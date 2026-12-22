# Plan 技术栈与迁移说明

2026-12-22 · 对应[统一需求基线](plan-baseline.md)第 5 至 8 节

## 1. 当前架构与目标

| 层次 | 当前运行方式 | 本期处理与后续边界 |
|---|---|---|
| Web | Next.js、React、TypeScript，转发到 FastAPI | 保持原员工、管理员及客服页面和路由。后端承担最终权限校验 |
| 应用 | Python、FastAPI 模块化单体 | 保留路由、服务、工具注册与轻量任务队列。优先收拢数据库相关代码，避免同步重写各业务接口 |
| 事务数据 | SQLite、WAL、外键、30 秒锁等待 | 本轮提取连接生命周期并补索引。共享模式下 PostgreSQL 16 承接问答额度、占位与用量，账号与业务表仍使用 SQLite |
| 检索 | 文档解析、分块、向量化、Qdrant、Rerank | 保留 Qdrant。结构化记录保存文档版本及向量标识。升级向量模型时用独立集合重建，验证后再切 |
| 协调 | SQLite 保存问答占位、额度记录和任务租约 | 共享模式下 Redis 7 执行每账号并发准入，PostgreSQL 事务再次核对。任务事实、最终扣费、用户授权和历史记录保留在事务库 |
| 调用 | 统一模型配置、只读 MCP、工作流注册 | 不更换现有账号及模型。多候选、熔断和公平排队在后续单独评审 |
| 部署 | 主项目 Compose 与本机运行并存 | 独立演练项目不映射宿主端口，不读主项目 .env，不复用正式卷 |

## 2. 已落地的本机优化

[数据库入口](../backend/app/database.py)继续提供 get_conn。连接建立、PRAGMA、事务提交、异常回滚与关闭集中在 [sqlite_runtime.py](../backend/app/sqlite_runtime.py)。初始化参数失败也会关闭连接。调用方已有的显式事务边界不变。

登录和问答清理按时间跨账号执行。原有联合索引以账号或登录范围开头，不能直接按时间定位。保留它们用于账号查询，增加下列索引。

| 操作 | 索引 |
|---|---|
| 清理过期登录尝试 | idx_login_expiry |
| 清理过期问答用量 | idx_chat_usage_expiry |
| 回收过期问答占位 | idx_chat_slot_expiry |
| 统计账号在途请求 | idx_chat_slot_owner |

启动时由 migrate_db 幂等创建。索引增加少量写入与存储开销。首次在大库建索引前应先备份并评估写锁时间。测试验证查询计划，无吞吐量提升百分比结论。

## 3. 可重复的隔离检查

在项目根目录使用 PowerShell。下列检查只使用临时数据和本地镜像。

```powershell
$testRoot = Join-Path 'tmp' ([guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -m pytest -q tests/test_sqlite_runtime.py tests/test_task_queue.py tests/test_auth.py tests/test_admin_auth.py tests/test_user_access.py tests/test_rag_chat.py tests/test_trade_inbox.py --basetemp=$testRoot
.\.venv\Scripts\python.exe scripts/check_stack_lab.py
```

[测试](../tests/test_sqlite_runtime.py)验证事务回滚、连接关闭、重复初始化、外键一致性及四个查询计划。[演练脚本](../scripts/check_stack_lab.py)使用[独立 Compose](../compose.rehearsal.yaml)，要求本机已有 postgres:16-alpine 和 redis:7-alpine。每次随机生成项目名与临时口令，禁止拉取镜像，完成后仅清理本次演练的容器、网络与卷。

PostgreSQL 使用临时表验证文本编号 001、多规格唯一键、保存点回滚和单次 SKIP LOCKED 领取。Redis 验证带过期时间的条件写入、重复占位拒绝和剩余时长。没有执行真实数据搬迁、多实例抢占压测或业务读写切换。

## 4. 共享问答准入

在主 Compose 配置之上叠加 [compose.shared.yaml](../compose.shared.yaml)。使用环境配置提供独立的 PLAN_PG_PASSWORD 与 PLAN_REDIS_PASSWORD，采用足够长的随机十六进制值，禁止写入仓库。两个服务仅连接内部网络，不映射主机端口。使用新建的独立 PostgreSQL 数据卷，已有卷需沿用原凭据。

- 默认不叠加时 PLAN_CHAT_STORE 为 local，沿用历史 SQLite 额度逻辑。共享部署必须让所有 API 实例使用同一模式、同一数据库和缓存。切换之前排空本地在途请求。
- [准入模块](../backend/app/shared_admission.py)启动时幂等导入近 48 小时额度记录。Redis 有序集合按账号和请求标识占位，PostgreSQL 事务锁串行核对同一账号的并发与 24 小时额度，避免缓存丢失后重复放行。只记录请求标识、用户标识、时间和租约，不保存正文。租约上限 600 秒，超长请求仍需另行设计续期。
- 超额返回 429，存储不可用返回 503。禁止故障时切换到空额度库。已经执行的请求发生释放异常，交由租约过期回收。每次新请求清理超过 48 小时的明细。正式备份需一并保留准入数据库和原有 SQLite、附件、向量库。
- 回退时先停止 API 写入，保持共享库在线。使用当前后端容器环境执行下方代码，确认没有在途请求，再启动旧版。保留共享卷，避免盲目覆盖业务库。

```python
from app.database import get_conn
from app.shared_admission import restore_local
with get_conn() as conn:
    restore_local(conn)
```

[共享模式集成测试](../scripts/check_shared_admission.py)只可在一次性数据库执行，环境参数见 CI。生产环境不要执行。脚本覆盖六路竞争、缓存丢失、额度、账号隔离和回退。

## 5. Web、检索及交付

前端任务轮询间隔从 1 秒逐步增至 5 秒，取消时停止等待。私有接口禁止共享缓存。前端构建使用锁文件，运行镜像使用 node 用户。向量写入只组装当前 64 条请求，分块预览仅请求文本、页码及序号。仪表盘按日期范围查询，并为运行、日志和在途租约建立索引。健康检查验证实际数据库可读性与共享服务连接。

## 6. 后续业务表迁移的顺序

1. **盘点与备份**。在隔离副本核对库表、外键、孤立记录、任务状态、附件与向量版本。沿用项目已有备份和恢复验证脚本。记录冻结时间与校验结果。
2. **隔离数据库方言**。先迁移认证和基础查询，再迁移会话、知识、队列和业务表。将 sqlite_master、PRAGMA、rowid、占位符、时间排序和冲突处理分别替换成适配实现。现有业务连接层为 SQLite 专用。问答准入模块使用独立 PostgreSQL 事务。
3. **验证队列语义**。PostgreSQL 用行锁与 SKIP LOCKED 领取，租约持有人及过期时间参与更新条件。并行领取不得重复。耗时网络请求移出写事务，外部写入状态未知时人工核查。
4. **切换与回退**。先在副本逐表对账，再暂停写入、排空队列、同步差量、复核所有权和引用。放行前有差异即回到原库。新库已有写入时先冻结并对账回补，禁止直接切回旧快照。
5. **扩展共享协调到任务队列**。Redis 使用带所有者标识与过期时间的租约，原子核对持有者后释放。验证进程退出、超时、重试与 Redis 失联。额度和任务最终状态仍以事务库为准。

部门体系拆分在数据归属和授权策略确认后进行。涉及真实供应商、正式迁移与对外部署的操作另行执行。
