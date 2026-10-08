# 云端公开交易 MCP 的部署与数据位置

代码、业务数据和应用状态分开管理：GitHub 保存代码、评测样例与文档；公开历史交易 SQLite 文件单独上传到服务器的持久目录；平台账号、历史会话、知识文件和 Qdrant 保留在原有 Docker 数据卷中。不要用本地整个平台数据库覆盖已有云端平台。

2026-10-08已在现有云服务器完成本指南的迁移，并通过61项 MCP 工具检查、5个实际模型问题与公网浏览器查询/追问。访问入口、证据和备份位置见[云端发布验收](cloud-release-2026-10-08.md)。

## 运行关系

```mermaid
flowchart LR
    U[浏览器] --> W[HTTPS 网站]
    W --> B[平台后端：授权与路由]
    B --> R[知识检索与 Qdrant]
    B --> M[MCP 查询容器]
    D[云端持久目录内的交易 SQLite] -. 只读挂载 .-> M
    B --> L[已配置的模型 API]
```

当前公开数据是 UCI Online Retail 的2010—2011年历史快照，541909行、25900个交易单号。迁移完成后查询不依赖个人电脑在线；服务器、容器和模型 API 仍需可用。迁移不会让历史数据自动变成实时 ERP。

## 首次接入已有服务器

1. 备份云端平台 SQLite、知识文件、Qdrant 快照、环境配置和当前代码／镜像，检查没有正在写入知识库的任务。
2. 将生成好的 `retail.sqlite3` 上传到独立持久目录，例如 `/opt/apps/plan-data/public-retail/retail.sqlite3`，核对上传前后的 SHA-256。数据库不通过 GitHub 发布。
3. 在云端现有 `.env` 中加入 `PUBLIC_RETAIL_DB_PATH=/opt/apps/plan-data/public-retail/retail.sqlite3`。保留原来的 HTTPS、登录与端口配置；数据文件需允许容器用户65534读取。
4. 使用公开数据覆盖文件构建并启动。服务名固定为 `public-retail`，MCP 内部地址是 `http://public-retail:18011/mcp`。

```bash
docker compose -f compose.yaml -f compose.public-retail.yaml -f deploy/compose.server.yaml build backend frontend public-retail
docker compose -f compose.yaml -f compose.public-retail.yaml -f deploy/compose.server.yaml up -d --no-deps --wait public-retail backend frontend
```

`public-retail` 只加入 Docker 内部网络，不发布宿主机端口；数据库和容器根文件系统均为只读，容器以非 root 用户运行。不要把 MCP URL 改成个人电脑的 `127.0.0.1`，也不需要把18011端口开放到公网。

5. 在后端容器内运行接入脚本，发现四个工具并加入九份公开数据口径说明。它只创建／复用这个具名连接和知识库，保留原有账号、知识库、会话与业务数据。默认仅管理员可聊天调用工具。

```bash
docker cp scripts/configure_public_retail.py plan-backend-1:/tmp/configure_public_retail.py
docker cp evals/public_retail/knowledge plan-backend-1:/tmp/public-retail-knowledge
docker exec -e PYTHONPATH=/app plan-backend-1 python /tmp/configure_public_retail.py --knowledge-dir /tmp/public-retail-knowledge
```

九份文件通过平台的正常队列索引，使用云端已有 Embedding 配置；这是新文档入库，会产生对应的模型请求。等待文档全部 `ready` 后再验证混合问答。

6. 在云端后端容器内运行 `scripts/verify_public_retail.py`，传入 `--endpoint http://public-retail:18011/mcp` 和 `evals/public_retail/tool-cases.jsonl`，核对61条工具结果；另外检查公网登录、发票查询、制度问答和混合问答。

## 后续更新与恢复

- 更新代码时继续携带三个 Compose 文件，保留 `.env` 和数据库路径。重建容器不删除持久文件。
- 更新交易快照时先生成新文件并验证，再停止查询容器、替换挂载文件、重启并复核哈希和工具结果；保留旧文件用于回退。不要直接在线改写当前只读快照。
- 平台、知识文件与向量数据要保持配套备份。回滚代码时同时评估数据库迁移是否兼容，不把旧镜像启动成功当作完整恢复。
- 当前只对管理员开放公开交易工具；要给其他账号使用，需在管理端明确配置工具角色和知识库访问范围。

如果以后接真实 ERP，一般由 MCP 容器通过受限账号访问企业 API 或数据库。若数据源只能在企业内网访问，服务器需要企业允许的私网连接或部署在企业内网；当前公开 SQLite 迁移方案本身不能解决企业网络与行级权限问题。
