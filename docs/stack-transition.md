# Plan 技术栈与迁移说明

2026-12-22 · 对应[统一需求基线](plan-baseline.md)第 5 至 8 节

## 1. 当前架构与目标

| 层次 | 当前运行方式 | 本期处理与后续边界 |
|---|---|---|
| Web | Next.js、React、TypeScript，转发到 FastAPI | 保持原员工、管理员及客服页面和路由。后端承担最终权限校验 |
| 应用 | Python、FastAPI 模块化单体 | 保留路由、服务、工具注册与轻量任务队列。优先收拢数据库相关代码，避免同步重写各业务接口 |
| 事务数据 | SQLite、WAL、外键、30 秒锁等待 | 本机默认 SQLite。正式业务模式下 PostgreSQL 16 承接业务表（本次版本含 66 张），额度、占位与用量使用独立的公共表 |
| 检索 | 文档解析、分块、向量化、Qdrant、Rerank | 保留 Qdrant。结构化记录保存文档版本及向量标识。升级向量模型时用独立集合重建，验证后再切 |
| 协调 | SQLite 保存问答占位、额度记录和任务租约 | 共享模式下 Redis 7 执行每账号并发准入，PostgreSQL 事务再次核对。任务事实、最终扣费、用户授权和历史记录保留在事务库 |
| 调用 | 统一模型配置、只读 MCP、工作流注册 | 不更换现有账号及模型。调度按优先级和最近一次派发顺序轮转，已接入按服务端点与模型区分的熔断，备选对话模型须显式配置 |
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

本节的 SQLite 回退操作仅适用于未启用第 6 节全库迁移的原部署。在主 Compose 配置之上叠加 [compose.shared.yaml](../compose.shared.yaml)。使用环境配置提供独立的 PLAN_PG_PASSWORD 与 PLAN_REDIS_PASSWORD，采用足够长的随机十六进制值，禁止写入仓库。两个服务仅连接内部网络，不映射主机端口。使用新建的独立 PostgreSQL 数据卷，已有卷需沿用原凭据。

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

## 6. PostgreSQL 业务模式

[业务部署覆盖文件](../compose.business.yaml)与共享准入配置一起使用。后端和独立知识任务进程共享同一版本镜像、PostgreSQL、上传卷和 Qdrant。PLAN_DATABASE 取 postgres 时，[连接层](../backend/app/pg_runtime.py)只访问已安装的业务模式。缺表或连接失败会中止启动。未设置时保留 SQLite 本地兼容路径。

### 数据切换

1. 核对业务库版本，检查任务与问答均已排空。冻结写入，使用 SQLite backup API 生成一致快照，另存 PostgreSQL 全库备份、配置、附件和向量快照。快照包含凭据，始终使用受限目录。
2. 在新版本后端容器中运行下方预演命令。省略 --apply 时事务最终回滚。正式导入只允许新建 plan_business 模式，不清空已有目标。出现未知表、列不一致、外键错误、数据不一致或未排空任务都会中断。迁移使用明确的建表脚本和流式复制，并逐行回读全部字段。
3. 63 张业务表按外键依赖顺序导入。SQLite 的 sqlite_sequence 作为内部元数据处理，历史自增上限映射到 PostgreSQL 序列。保留会话撤销触发器、大小写不敏感标识、上海时区日期筛选和原行顺序。数据库额外保存迁移版本、调度顺序和等待中的轮询源。公共 chat_usage 表继续计量，Redis 只承担并发准入。
4. 设置 PLAN_WORKER_IMAGE 为相同版本的后端镜像。启动后端及 queue-worker，验证健康检查、认证、知识库、仪表盘、队列及 PostgreSQL 备份后，再放行前端。
5. 回退前暂停入口及后台写入。若已产生新数据，使用导出命令生成全新 SQLite 库，核对新增记录、完整性、外键和主键，再恢复旧版应用。原始 SQLite 快照只提供结构，不能直接覆盖新业务数据。共享额度数据库需一并保留。

```bash
python -m app.pg_migration /audit/pre-pg.db
python -m app.pg_migration /audit/pre-pg.db --apply
python -m app.pg_export /audit/pre-pg.db /audit/rollback-new.db
```

### 队列与容量边界

领取时使用短事务、数据库事务锁、行锁与 SKIP LOCKED，在全局和分组并发限制内派发。优先级相同时，按来源与监听器轮换，没有监听器则按工作流轮换。同一组内按入队时间与行序领取。来源专属进程只消费自己的任务。等待超过 7 秒且没有继续轮询的来源暂时退出竞争。持有者和租约过期检查用于阻止旧进程回写。外部写入任务中断后仍需人工核对。

[迁移与回退测试](../scripts/verify_pg_roundtrip.py)和[队列压测](../scripts/pg_queue_soak.py)只能在独立空库运行。后者默认 4 进程、全局上限 3、任务模拟耗时 100 毫秒、持续 900 秒，只测试任务调度，不调用工作流或模型。实际端到端容量需另做经批准的线上测试。当前采用单 PostgreSQL 实例，仍需单独规划高可用、备份周期和故障恢复目标。
