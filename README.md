# Plan AI · 企业知识问答与业务查询助手（RAG + MCP）

[需求 V1.1](docs/plan-v1.1.md) · [智能体与授权说明](docs/agents-runbook.md) · [三部门权限与财务工具](docs/department-access.md) · [统一需求基线 V1.0](docs/plan-baseline.md) · [技术栈与迁移说明](docs/stack-transition.md)

面向员工查询制度、客户和订单的 AI 应用。知识库提供可引用的资料，MCP 只读工具提供业务数据，后端负责授权、输入校验、状态与故障处理。FastAPI + Next.js + SQLite + Qdrant。正式部署可用 PostgreSQL 承载业务数据与问答额度，Redis 承担并发准入，独立工作进程参与队列派发。迁移操作见技术栈说明第 6 节。

核心演示问题：**“查询张三最近订单，并结合售后制度判断是否仍在退货期内。”** ERP 和离线回放使用明确标记的合成数据，未宣称真实企业业务收益。

![合成演示：回答、表格与来源](docs/assets/synthetic-chat.png)

截图来自临时数据库的固定回放，只证明界面与流程。真实模型回答质量需按下方评测说明单独测量。

- [三分钟演示与首次启动](docs/demo-guide.md)
- [2026-11-13 项目完成度、岗位匹配与本轮补缺](docs/job-fit-review-2026-11-13.md)
- [30 秒 / 2 分钟介绍与技术追问](docs/interview-script.md)
- [可用于简历的项目描述](docs/project-highlights.md)
- [10 页 Agent / RAG 作品集](output/PlanAI_Agent_RAG_作品集_20261002.pptx)
- [本轮优化、验证及升级边界](docs/optimization-delivery-2026-10-02.md)
- [企业适用性研究与 Docker 故障验证（2026-10-08）](docs/enterprise-readiness-2026-10-08.md)
- [公开真实交易数据：可运行实验与验证证据](docs/public-data-validation-2026-10-08.md)
- [本地主平台查询公开交易：入口、演示问题与启动方法](docs/local-public-retail-guide.md)
- [先路由再查询：RAG / MCP 分支、补参恢复与本地实测](docs/route-first-validation-2026-10-08.md)
- [云端 MCP 数据迁移：持久目录、私有网络与更新方法](docs/cloud-public-retail-guide.md)
- [云端发布验收：公网问答、数据迁移及146项发布测试](docs/cloud-release-2026-10-08.md)
- [电商运营工作台：淘宝库存接入、公开竞品价格与实际验证](docs/commerce-guide.md)
- [店铺报表到今日待办：小红书开店准备、库存规则与只读 MCP](docs/ecommerce-operations-guide.md)
- [AI 智能客服使用与接入说明（虚拟知识库、自动回复、转人工）](docs/customer-service-module-plan.md)
- [个人店试款（独立预览）：商品、实拍、内容、订单售后与复盘](docs/personal-shop-guide.md)
- [内容获客（历史版本）：云端入口、咨询、跟进、成交归因与本地演示](docs/acquisition-guide.md)
- [内容获客云端发布：安全补丁、数据保留及发布验收（2026-11-13）](docs/cloud-acquisition-release-2026-11-13.md)
- [评测样本、词法基线与真实结果格式](evals/README.md)

## 当前能力与边界

已实现：多库授权检索、Embedding + Rerank、版本化索引切换、引用和安全 Markdown、单轮一个只读工具及跨轮补参、角色工具授权、持久队列与租约、trace 与供应商返回的 usage。收回知识库权限后相关历史会话也会被拦截。

当前为单实例规模的工程作品。工具注册使用 Python 进程内入口，部分工作流仍直接依赖飞书；没有通用自主规划、多租户隔离或任意 DAG 编排。角色工具授权不等于真实 ERP 行级数据授权。回答一次性返回，尚未实现供应商流式取消。详细实现与限制见交付说明。

管理员后台新增电商运营工作台：淘宝／天猫商品与 SKU 只读库存适配、公开商品链接批量采集、价格历史与人工核查。真实库存等待商家授权；公开价格支持可读取的静态结构化页面，遇到登录或动态页面会记录原因。公开练习站点的完整 HTTP 任务流程已实测，未宣称国内平台全覆盖。详见[接入、使用与验证边界](docs/commerce-guide.md)。

经营工作台进一步支持 CSV 字段映射、订单幂等更新、完整库存快照、批次撤销、7／30天销量与补货规则、负责人待办和只读 AI／MCP 查询。小红书店铺可先导入后台报表，官方接口仍待真实授权；演示数据与商家来源分开。详见[使用流程与统计口径](docs/ecommerce-operations-guide.md)。

旧版内容获客工作台（已从本地主后台下架）支持内容审核及人工发布登记、主动咨询录入、规则或显式模型分析、人工核实与跟进、唯一成交引用和订单关联，以及按确认来源复盘。提供逾期/今日/未分配/未安排队列、按咨询日期与渠道统一筛选、人工变更记录和当前筛选 CSV 导出。未知来源单独统计，订单取消或全额退款会提示复核并排除成交计数。已完成独立合成数据的页面与接口验收；真实平台接入、获客效果和模型质量仍需业务试运行验证。详见[获客演示及验收证据](docs/acquisition-guide.md)。

## 一键搬家（本机）

在「电商业务 → 一键搬家」或首页同名卡片内粘贴 1688 详情链接，设置加价与各规格库存，确认图片授权后准备复查。进度、待复查商品、缺项、保存草稿、提交审核和状态回查都在管理台内操作。Edge 专用窗口承担平台登录、商品页面填写和现场复查。服务只接受固定的本机管理端来源和管理员会话，通过受限的 `/api/migration` 接口调用原搬家引擎；不会转发管理员凭据。真实提交要求人工复查，保存与提交操作不会自动重试。

Windows 的 `start-formal.bat` 会启动本机搬家服务；已有主平台时可单独运行 `powershell -File scripts/start-qianfan.ps1`。可通过 `QIANFAN_ERP_DIR` 指定原项目目录，沿用原 Edge 配置、草稿记录和商品资料。Docker Desktop 中的后端通过 `host.docker.internal:4318` 连接宿主机；此模式面向同一台电脑上的管理员。

云端管理台显示本机执行说明。GitHub 仓库包含 Plan AI 的站内页面、接口适配和启动脚本，Windows 搬家引擎来自独立的 `qianfan-erp` 项目。

## 最快验证方式

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -X utf8 scripts/verify_clean_checkout.py
.\.venv\Scripts\python.exe -X utf8 scripts/evaluate_rag.py --split test
cd frontend
npm ci
npm run typecheck
npm test
npm run build
```

清洁验证只复制源码到临时目录，不复制 `.env`、运行数据库和上传文件。Qdrant 集成测试默认跳过；使用独立测试服务时，传入 `scripts/verify_clean_checkout.py --qdrant-url http://127.0.0.1:<port>` 即可一并验证，也可通过 `--output` 指定 JSON 报告。直接运行 pytest 时使用 `RUN_QDRANT_TEST=1` 与 `QDRANT_TEST_URL`。CI 已配置临时 Qdrant 服务；执行证据与测试边界见上方日期化报告。

初次实际部署请先配置管理员，再启动服务，步骤见 [演示指南](docs/demo-guide.md)。不要在没有管理员配置时把开发服务暴露到公网。只看界面流程可使用 `scripts/serve_synthetic_demo.py`，全部资料临时生成，不需要模型 Key。

## 项目定位

| 维度 | 当前实现 |
| --- | --- |
| 服务对象 | 普通员工使用知识问答端；管理员维护用户、知识库、模型与自动化能力 |
| AI 能力 | 文档解析、Embedding、Qdrant 向量检索、Rerank、带来源回答、图片生成与文本分析 |
| 自动化能力 | CSV 线索处理、飞书多维表格监听与回写、商品主图生成、小红书洞察 |
| 管理能力 | 用户权限、模型档案、模块启停、工作流运行、任务日志、失败降级 |
| 工程交付 | Next.js + FastAPI + SQLite + Qdrant + Docker Compose，支持迁移备份与自动化测试 |

已经落地的典型业务闭环：

```text
企业资料 -> 知识库 -> 员工授权 -> RAG 检索 -> 模型回答 -> 引用来源
CSV 询盘 -> 线索清洗 -> 客户归并 -> 飞书同步 -> 运行记录与任务日志
产品图 / 参考图 -> 描述与提示词组合 -> 图片生成 -> 资产保存 -> 飞书结果回写
小红书内容 -> TikHub 数据 -> 模型分析 -> 结构化洞察 -> 周报或飞书表格
人工审核的内容 -> 发布链接登记 -> 主动咨询 -> 分析建议与人工跟进 -> 成交核实 -> 确认来源复盘
```

## 快速导航

- [产品能力全景](#产品能力全景)
- [RAG 知识问答闭环](#rag-知识问答闭环)
- [MCP 能力管理](#mcp-能力管理)
- [商品主图生成](#商品主图生成)
- [小红书工作流](#小红书工作流)
- [架构设计](#架构设计)
- [部署与快速启动](#部署与快速启动)
- [自动化测试](#自动化测试)
- [多用户问答与安全配置](#多用户问答与安全配置)

## 产品能力全景

```mermaid
mindmap
  root((Plan AI))
    员工问答端
      统一登录
      RAG 多轮问答
      历史会话
      引用来源
    管理员后台
      用户管理
      知识库授权
      回答模型配置
      模块与运行监控
    RAG 知识库
      PDF Word TXT
      文档解析与切片
      Embedding 与 Qdrant
      Rerank 精排
    业务自动化
      CSV 线索处理
      飞书监听与回写
      商品主图生成
      小红书洞察
    平台工程
      能力注册与 MCP
      任务队列
      运行日志
      Docker 与迁移备份
```

这张图回答“平台有什么”：前台为员工提供低干扰的知识问答，后台为管理员提供知识、权限、模型和自动化能力的统一治理。

## RAG 知识问答闭环

```mermaid
mindmap
  root((企业知识问答))
    知识进入
      上传 PDF Word TXT
      解析与切片
      Embedding 向量化
      写入 Qdrant
    管理治理
      创建知识库
      配置模型档案
      为员工分配知识库
      后端强制校验权限
    员工使用
      登录问答端
      提交业务问题
      仅检索已授权知识库
      查看答案与引用
    回答链路
      向量召回
      Rerank 精排
      组装上下文
      回答模型生成
    安全与追踪
      HttpOnly Cookie
      会话归属校验
      运行与错误记录
      密钥不进入前端
```

这张图回答“RAG 怎么成为产品”：管理员决定员工可以读什么，员工无需选择知识库或模型，后端在检索和会话层同时执行权限校验。

## 功能矩阵

| 功能域 | 已实现能力 |
| --- | --- |
| 运营总览 | 今日任务、成功/部分成功/失败、平均耗时、异常模块 |
| RAG 知识库 | 多格式上传、解析切片、向量化、Rerank、答案与引用 |
| 用户与权限 | 管理员/普通用户角色、账号启停、知识库多选授权、会话隔离 |
| 模型与能力 | 模型档案、统一回答模型、模块启停、capability 映射、HTTP MCP 管理 |
| 自动化工作流 | CSV 线索、飞书监听、商品图片、小红书周报与单链接分析 |
| 电商运营 | 淘宝／天猫库存接入、SKU 查询、低库存筛选、公开竞品价格采集、历史与人工核查；真实商家待授权 |
| 可观测性 | 工作流状态、任务日志、输入输出摘要、错误与重试记录 |
| 部署维护 | Docker Compose、SQLite/Qdrant/文件卷持久化、便携备份与恢复 |

## 产品设计原则

- **能力解耦**：平台调用 `table.write`、`lead.normalize`、`customer.merge` 等能力，不把工作流绑定到单一供应商。
- **权限后置校验**：员工端不展示知识库选择器，真正的访问边界由后端依据用户授权执行。
- **失败可降级**：外部模块失败时保留本地结果，并用 `partial_success` 表达部分完成，而不是让整个流程静默失败。
- **过程可追踪**：工作流运行、任务步骤、外部调用和错误都有记录，方便排错与复盘。
- **配置与代码分离**：模型 Key、飞书凭证和业务配置保存在运行数据中，不写入 Git 仓库。

## MCP 能力管理

当前项目已经具备 MCP 管理、协议协商和员工问答工具调用闭环：

```text
MCP Server -> MCP Client -> 平台 capability -> 调用日志
```

已支持：

- 添加 HTTP MCP Server endpoint，可选 Bearer Token
- 启用 / 停用 / 删除 MCP Server
- 优先使用 MCP `2026-07-28` 的 `server/discover` 无状态协议，并自动回退兼容 `2025-06-18` 的 `initialize`
- 保存服务版本、协议模式、能力、身份信息和使用说明
- 通过 `tools/list` 发现 MCP 工具
- 将 MCP tool 映射为平台 capability
- 通过 `tools/call` 手动调用 MCP 工具
- 管理员可将映射标记为“只读”并授权员工问答自动调用
- 员工提问时由模型判断是否需要一个实时工具，工具结果会与 RAG 资料共同生成带来源回答
- `structuredContent` 和 `input_required` 结果会被保留；缺少参数时回答端会提示用户补充
- 记录 MCP 调用输入、输出、耗时、状态和错误

当前限制：

- Lite 版暂只支持 HTTP JSON-RPC MCP endpoint
- 暂不托管 stdio MCP Server 本地进程
- 员工问答自动调用目前每轮最多选择一个管理员授权的只读工具
- 写操作不会自动进入员工问答；退款、改价、删除等高风险能力需要后续增加人工审批
- MCP capability 尚未自动编排进线索、图片和小红书等固定工作流

问答中的 MCP + RAG 链路：

```text
员工问题
  -> 后端校验知识库权限
  -> 模型从管理员授权的只读 MCP 工具中判断是否需要调用
  -> MCP 查询 ERP / 飞书 / 其他实时业务数据
  -> RAG 检索制度与知识文档
  -> 模型综合工具结果与文档证据
  -> 返回答案、引用来源并记录 MCP 调用日志
```

## 商品主图生成

后台的“主图生成”页面提供第一版商品图工作流：

```text
填写商品名称 / 分类 / 提示词 / 主图比例
  ↓
创建 product_tasks 任务
  ↓
调用 image.generate
  ↓
保存 generated_assets
  ↓
记录 workflow_runs 和 task_logs
```

如果“图片生成”模块未配置真实 API，会生成一张明确标记的本地占位主图，工作流状态为 `partial_success`。这样可以先验证任务、日志、资产预览链路；配置真实图片 API 后，再生成正式主图。

图片生成模块配置项：

```text
apiKey
baseUrl
model
```

模型模块配置项：

```text
apiKey
baseUrl=https://api.siliconflow.cn/v1/chat/completions
model=Qwen/Qwen3.6-27B
authMode=bearer
providerMode=chat
```

主图详情页生成现在会先调用“模型”模块做提示词反推，再调用“图片生成”模块出图：

```text
产品图 -> image.describe -> 产品图描述
参考图 -> image.describe -> 参考图风格描述
产品图描述 + 参考图风格描述 + 主图提示词 -> prompt.compose -> 最终提示词
产品图 + 最终提示词 -> image.generate -> 主图结果
```

推荐在飞书主图详情页生成表中增加追溯字段：

```text
产品图描述
参考图风格描述
最终提示词
```

这三个字段不是生图必需字段；如果飞书表里还没创建，平台会先回写主图结果，再把追溯字段回写失败记录为 `partial_success`。

## 小红书工作流

平台现在有两条小红书流程，但入口不一样。TikHub 只负责搜索和抓取评论，DeepSeek/模型模块负责分析与总结。

第一条是“TikHub 周报”，从平台页面手动发起：

```text
关键词 / 笔记数量 / 日期范围
  -> TikHub 搜索笔记
  -> TikHub 抓取评论
  -> 模型逐篇分析
  -> 写入 ai表格
  -> 模型汇总生成 Markdown 周报
  -> 写入每周更新总结报告
```

第二条是“单条小红书链接分析”，统一走飞书监听器，不单独做后台页面和配置模块：

```text
数据表填写小红书链接和任务状态
  -> 飞书监听器扫描待处理链接
  -> 写入 task_queue 队列
  -> Worker 领取任务
  -> TikHub 抓取该链接评论
  -> 模型分析评论
  -> 写入输出表
  -> 回写数据表任务状态；任一步失败则写入失败和失败原因
```

推荐表关系：

```text
数据表 -> 输出表
ai表格 -> 每周更新总结报告
```

`数据表` 建议字段：`小红书链接`、`任务状态`、`提交人`、`优化意见`。

`输出表` 和 `ai表格` 建议字段：`原帖链接`、`参考性`、`痛点摘要`、`功效期望`、`成分态度`、`竞品情报`、`价格信号`、`研发建议`、`备注`。

使用单条链接分析时，在“飞书表配置”中把输入表登记为 `小红书链接数据表`，把结果表登记为 `小红书链接分析输出表`，然后在“飞书监听”里新增监听器，监听类型选择 `小红书链接分析`。

小红书分析和周报汇总的 system prompt 可以在“TikHub”页面的“提示词配置”里直接编辑，保存后对后续周报和单条链接分析生效。配置中心的 `TikHub` 只保存 TikHub token、请求 URL 和评论请求参数。

`每周更新总结报告` 最小字段：`标题`、`报告正文`。

## 技术栈

- 前端：Next.js、React、TypeScript
- 后端：FastAPI、Python
- 数据库：SQLite
- 部署：Docker Compose
- 集成：飞书开放 API / 飞书多维表格

## 架构设计

```mermaid
flowchart LR
  User["用户 / 运营人员"] --> UI["Next.js 控制台"]
  UI --> API["FastAPI 后端 API"]
  API --> DB["SQLite 数据库"]
  API --> WF["工作流引擎"]
  WF --> CAP["能力层 capability"]
  CAP --> FILE["file.upload 本地文件模块"]
  CAP --> LEAD["lead.normalize 线索清洗模块"]
  CAP --> CUSTOMER["customer.merge 客户归并模块"]
  CAP --> TABLE["table.write 表格写入能力"]
  CAP --> MSG["message.send 消息通知能力"]
  TABLE --> FEISHU["飞书同步模块"]
  TABLE --> LOCAL["本地数据库降级"]
  MSG --> WEBHOOK["Webhook 通知模块"]
  WF --> LOG["task_logs 全链路日志"]
  FEISHU --> MAP["external_record_mappings 去重更新映射"]
```

能力层示例：

```text
table.write -> 飞书同步模块
table.write -> 本地数据库模块
table.write -> 未来 CRM / Airtable / Notion 模块
message.send -> Webhook 通知模块
```

## 当前业务规则

- 线索明细表：一条客户咨询等于一条线索。
- 客户表：同一客户归并为一条客户记录。
- 客户 ID：优先使用联系方式；没有联系方式时使用客户名称 + 地区。
- 线索去重：来源平台 + 询盘时间 + 客户名称 + 商品标题 + 原始咨询内容。
- 一个客户可以有多条线索，客户表只汇总，不吞掉具体问题。
- 重复上传同一批 CSV 时，本地按线索去重，飞书通过 `external_record_mappings` 更新已有记录，避免重复新增。

## 工作流状态

- `success`：本地处理和飞书同步都成功。
- `partial_success`：本地处理成功，但飞书同步失败、配置缺失或模块停用；数据仍保留在本地。
- `failed`：CSV 解析、清洗、归并等核心步骤失败。

## 部署与快速启动

Windows 双击启动正式版：

```text
start-formal.bat
```

访问：

```text
http://127.0.0.1:3000
```

停止正式版：

```text
stop-formal.bat
```

命令行启动：

```powershell
cd "项目所在目录\plan"
docker compose up --build -d
```

如果 Docker 拉取镜像源超时，但本地已有镜像缓存，可以使用：

```powershell
docker compose up --build --pull never -d
```

如果需要通过 Clash 代理构建或访问飞书 API，可以先设置代理环境变量再启动。宿主机命令使用 `127.0.0.1:7897`；Docker 容器里访问宿主机代理通常使用 `host.docker.internal:7897`：

```powershell
cd "项目所在目录\plan"
$env:HTTP_PROXY="http://host.docker.internal:7897"
$env:HTTPS_PROXY="http://host.docker.internal:7897"
$env:NO_PROXY="localhost,127.0.0.1,backend,frontend"
docker compose up --build --pull never -d
```

如果 Docker 构建时仍然无法连接代理，需要在 Clash 里开启“允许局域网 / Allow LAN”，或者在 Docker Desktop 的代理设置中填写宿主机代理地址。

## 飞书配置

第一层在“配置中心”里选择“飞书同步”，只填写机器人/应用凭证：

- `appId`
- `appSecret`

第二层在“飞书监听”页里登记多维表格：

- `Base`：填写 Base 名称和 `appToken`。一个飞书应用凭证可以管理多个 Base。
- `飞书表配置`：在某个 Base 下登记 `tableId`，并选择用途，例如 `CSV 提交任务表`、`线索明细表`、`客户表`、`图片生成任务表`、`主图详情页生成表`。
- `监听器`：绑定一张任务表，选择监听类型，例如 `CSV 线索导入`、`图片生成` 或 `主图详情页生成`，再配置字段映射、状态值，并可打开/关闭轮询扫描。

当前监听采用轮询模式，不是 webhook 事件模式。打开监听后，后台会按间隔扫描已登记的任务表，只处理状态等于“待处理”的记录，并把处理结果、工作流ID、错误信息、处理时间回写到同一条记录。

线索同步目标不再写死在模块配置里，而是通过飞书表用途决定：

- 用途 `lead_detail` -> 线索明细表
- 用途 `customer` -> 客户表
- 用途 `csv_intake` -> CSV 提交任务表监听入口
- 用途 `product_task` -> 图片生成任务表监听入口
- 用途 `product_detail_task` -> 主图详情页生成表监听入口

图片生成任务表的字段名不需要固定，但需要在监听器里映射到平台字段：

- 商品名称字段
- 商品分类字段
- 产品图字段（主图详情页生成使用）
- 提示词字段
- 比例字段
- 参考图片字段
- 状态字段
- 结果字段
- 错误字段
- 工作流ID字段
- 处理时间字段

参考图片字段建议使用飞书附件/图片字段。对于普通“图片生成”监听器，参考图会作为图生图参考传给图片 API；对于“主图详情页生成”监听器，参考图会先交给“模型”模块反推出风格描述，再把产品图和最终提示词交给图片 API。结果字段建议使用飞书附件/图片字段，平台会生成图片、上传为飞书 `bitable_image`，再把 `file_token` 回写到该字段。

`主图详情页生成` 是当前新增的第一阶段工作流：读取产品图、参考图、主图提示词和主图比例，先反推产品描述与参考图风格，再生成并回写主图结果。详情页图和详情页文案会在后续阶段扩展，不影响当前主图生成闭环。

也可以通过 `.env` 注入：

```text
FEISHU_APP_ID=
FEISHU_APP_SECRET=
FEISHU_BITABLE_APP_TOKEN=
FEISHU_BITABLE_TABLE_ID=
FEISHU_CUSTOMER_TABLE_ID=
FEISHU_INTAKE_TABLE_ID=
MESSAGE_WEBHOOK_URL=
```

`.env` 里的旧字段会在启动时自动迁移成默认 Base、线索明细表、客户表和 CSV 提交任务表配置，用于兼容旧版本。

注意：不要把真实 `.env`、数据库文件或上传文件提交到 Git。

## 飞书机器人通知

通知模块可以直接使用飞书群自定义机器人：

1. 在飞书群里添加“自定义机器人”。
2. 复制机器人 webhook，格式通常类似 `https://open.feishu.cn/open-apis/bot/v2/hook/...`。
3. 在网站“功能管理”里启用“消息通知”模块。
4. 在“配置中心”选择“消息通知”，把 webhook 填到 `webhookUrl`。
5. 工作流出现 `partial_success` 或 `failed` 时，会自动发送飞书文本通知。

如果机器人开启了安全设置，建议先使用“自定义关键词”，并把关键词设置为 `AI自动化平台`。当前 Lite 版尚未实现飞书机器人签名校验。

## 演示入口

样例 CSV：

```text
samples/sample_leads.csv
```

推荐演示顺序：

1. 打开仪表盘，说明这是 AI 自动化控制台。
2. 打开功能管理，展示模块启停和健康状态。
3. 打开配置中心，说明飞书作为 `table.write` 能力提供方。
4. 上传 `samples/sample_leads.csv`。
5. 打开上传历史，查看本次上传、处理行数、飞书新增/更新结果。
6. 打开任务日志，查看 `file.upload`、`lead.normalize`、`customer.merge`、`table.write` 的调用记录。
7. 打开数据中心，展示线索和客户归并结果。
8. 启用消息通知模块并配置 webhook，展示异常结果可触发 `message.send`。
9. 停用飞书模块后再跑一次，展示 `partial_success`、本地降级和通知日志。

更完整的演示说明见 [docs/demo-guide.md](docs/demo-guide.md)。

## 项目结构

```text
backend/
  app/
    main.py              FastAPI 应用入口，只负责启动、中间件和路由挂载
    database.py          SQLite 建表、迁移、种子数据
    routers/             后台 API 路由，按 dashboard / workflows / logs / queue / data 等用途拆分
    lead_workflow.py     兼容入口，转发到 tools/lead_import
    feishu_client.py     兼容入口，转发到 tools/feishu_sync
    intake_listener.py   兼容入口，转发到 tools/feishu_intake
  tools/
    lead_import/         CSV 线索清洗、客户归并、能力调用日志
    feishu_sync/         飞书多维表格 API 客户端
    feishu_intake/       飞书 CSV 提交监听
    _template/           新工具模板
frontend/
  app/
    page.tsx             根路径入口，跳转到用户问答端
    admin/               管理员控制台路由
    chat/                普通用户知识问答路由
    login/               统一登录路由
    components/          前端通用组件，例如状态标签、空状态
    lib/                 前端通用工具，例如 API 请求、时间/状态格式化
    views/               各后台页面视图
    globals.css          控制台样式
samples/
  sample_leads.csv       演示 CSV
docs/
  demo-guide.md          演示流程
  interview-script.md    面试讲解稿
  project-highlights.md  项目亮点
```

## 核心数据表

- `modules`：功能模块表
- `capabilities`：能力表
- `module_configs`：模块配置表
- `workflows`：工作流定义表
- `workflow_runs`：工作流运行记录
- `task_logs`：单步任务日志
- `files`：文件记录
- `leads`：线索表
- `customers`：客户表
- `feishu_bases`：飞书多维表格 Base 注册表
- `feishu_tables`：飞书表配置表，记录 tableId 和业务用途
- `intake_listener_state`：飞书任务表监听器配置和状态
- `intake_runs`：每次监听扫描历史
- `intake_record_results`：每条飞书任务记录的处理结果
- `external_record_mappings`：本地记录与外部系统记录映射
- `product_tasks`：商品生成任务表
- `generated_assets`：生成资产表

## 求职展示定位

这个项目可以这样介绍：

> 我做了一个 AI 自动化控制台 Lite，用来管理可插拔的自动化工具。平台支持模块启停、配置管理、工作流运行、日志追溯、失败降级、消息通知和 Docker 部署，并实现了一个 CSV 线索清洗、客户归并、飞书同步的真实业务闭环。

更多面试表达见 [docs/interview-script.md](docs/interview-script.md)，项目亮点见 [docs/project-highlights.md](docs/project-highlights.md)。

## 工具目录长期规范

项目后续按“平台核心 + 可插拔工具”维护：

```text
backend/app/
  平台核心：API、配置、数据库、调度、日志、状态、注册中心
  兼容入口：保留旧 import，不承载具体业务实现

backend/tools/
  工具目录：每个子文件夹代表一个独立工具或工作流，真实业务代码放在这里
```

已建立的工具目录：

```text
backend/tools/lead_import/      CSV 线索清洗归并工作流
backend/tools/feishu_sync/      飞书多维表格同步能力
backend/tools/feishu_intake/    飞书 CSV 提交监听能力
backend/tools/image_generate/   图片生成能力，未配置 API 时提供本地占位降级
backend/tools/model_provider/   通用模型能力，提供 image.describe、text.generate、prompt.compose
backend/tools/product_main_image/ 商品主图生成工作流
backend/tools/knowledge_base/   PDF/Word解析、Embedding、Qdrant和Rerank检索
backend/tools/rag_chat/         知识库多轮对话与引用来源
backend/tools/_template/        新工具模板，不会被注册为真实工具
```

每个真实工具至少包含：

```text
manifest.json   工具说明、版本、类型、提供能力、依赖能力、配置项
README.md       工具用途、运行方式、删除影响
```

主系统通过 `GET /api/tools` 扫描 `backend/tools/*/manifest.json`。
新增工具时先放入独立子目录，再通过能力层接入，避免把业务逻辑继续堆进主系统文件。

## 自动化测试

本项目现在增加了 pytest，用来保护三个最核心的后台机制：

- `task_queue`：验证任务不会重复入队、领取任务会变成 running、图片和 CSV 并发上限生效、临时失败会自动回到 pending 等待重试。
- `workflow_registry`：验证工作流来自 `backend/tools/*/manifest.json`，并且工作流或模块停用后不会继续执行。
- `capability_registry`：验证 `image.generate`、`image.describe` 这类能力能找到正确工具，模块停用时会阻止调用。

本地运行：

```powershell
cd "项目所在目录\plan"
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

前端检查：

```powershell
cd "项目所在目录\plan"
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

GitHub Actions 已加入 `.github/workflows/tests.yml`。以后推送到 GitHub 或创建 PR 时，会自动安装后端依赖、运行 pytest、编译检查 `backend/`，并安装前端依赖后运行 TypeScript 检查。

## 整机迁移与配置备份

平台配置、模型 Key、飞书监听器保存在 SQLite 数据卷中，上传文件和业务生成文件保存在后端存储卷中，知识库向量保存在 Qdrant 数据卷中。不要把这些私密数据提交到 GitHub。

旧电脑在项目目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\export-portable-backup.ps1
```

迁移包会生成在 `.private_backups/`，该目录已被Git忽略。通过U盘或可信的加密传输方式把ZIP文件复制到新电脑。

当前迁移包格式为 v2，会同时包含 SQLite、普通上传文件、知识库原始文档、生成图片和 Qdrant 向量。旧版 v1 迁移包仍可导入，但旧包本身没有保存知识库原文和生成图片，只能恢复当时已打包的数据。

新电脑先克隆项目并安装Docker Desktop，然后执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\import-portable-backup.ps1 -BackupFile "D:\备份\plan-migration-日期.zip"
```

输入 `RESTORE` 确认后，脚本会一次恢复SQLite配置、上传文件、Qdrant知识库，并重新构建和启动Docker服务。迁移包包含真实密钥，即使仓库是私有的也不要上传到GitHub。

## 知识库与大模型对话

Docker Compose 会同时启动 Qdrant。知识库页面支持上传 `.pdf`、`.docx` 和 `.txt`（单文件最大30MB），处理流程为：

```text
上传文件 -> task_queue -> 解析与切片 -> Embedding -> Qdrant
用户提问 -> 向量召回20段 -> Rerank精排5段 -> 回答模型 -> 答案与引用
```

在“配置中心 -> 模型档案”中至少配置三种用途：

```text
text       最终回答模型
embedding  向量模型，例如 BAAI/bge-m3
rerank     重排模型，例如 BAAI/bge-reranker-v2-m3
```

硅基流动配置示例：

```text
baseUrl = https://api.siliconflow.cn/v1
authMode = bearer
providerMode = embeddings 或 rerank
```

Embedding和Rerank可以使用同一个硅基流动Key，但Key只保存在配置中心，不写入代码或Git。
扫描版PDF暂不支持；这类文件需要后续增加OCR。

Qdrant真实集成测试默认跳过，本地Qdrant运行后可手动执行：

```powershell
$env:RUN_QDRANT_TEST="1"
.\.venv\Scripts\python.exe -m pytest tests\test_qdrant_integration.py -q
```

## 多用户问答与安全配置

项目分为普通用户问答端和管理员后台，浏览器通过签名 HttpOnly Cookie 登录：

- `/login`：统一登录页。
- `/chat`：普通用户 RAG 问答端，只显示自己的历史对话，不展示模型和知识库选择器。
- `/admin`：管理员完整控制台。
- `/admin?view=users`：用户创建、角色、密码、启停、知识库授权和用户端回答模型配置。
- `/admin/users`：兼容旧链接，自动跳转到管理员控制台的用户管理页面。

普通用户只能访问认证和聊天 API。回答模型由管理员统一配置，每位员工可由管理员分配一个或多个可阅读知识库。员工端不提供知识库选择器，后端也会忽略普通用户提交的模型或知识库参数，只检索该员工已获授权的知识库。聊天会话和消息都绑定用户 ID，列表、详情、重命名和删除均校验会话归属与当前知识库权限。

### 面试演示数据

需要展示非空的控制台时，可以显式写入一组带 `demo_` 前缀的样例数据。它不会调用外部 API，不会写入 API Key，也不会创建待执行任务：

```bash
python -m app.demo_data seed
```

重复执行不会重复增加数据。查看数量或只清除演示数据：

```bash
python -m app.demo_data status
python -m app.demo_data clear
```

Docker 部署中使用 `docker exec plan-backend-1 python -m app.demo_data seed`。脚本会添加仪表盘运行记录、终态队列历史、业务线索、商品任务、知识库目录和管理员的示例问答历史；两个演示员工使用不可猜的随机密码，如需实际登录可由管理员在“用户管理”中重设密码。

复制环境变量模板：

```powershell
Copy-Item .env.example .env
```

生成初始管理员密码哈希（命令会安全提示输入密码）：

```powershell
python -c "from backend.app.auth import hash_password; import getpass; print(hash_password(getpass.getpass('Password: ')))"
```

生成会话签名密钥：

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

把密码哈希和会话密钥填写进 `.env`。密码哈希包含 `$`，请保留模板中的单引号：

```text
APP_LOGIN_USERNAME=admin
APP_LOGIN_PASSWORD_HASH='管理员密码哈希'
APP_SESSION_SECRET=随机会话密钥
APP_COOKIE_SECURE=true
ALLOW_LOCAL_NO_AUTH=false
CORS_ORIGINS=https://你的域名
```

然后重建并启动：

```powershell
docker compose up --build --pull never -d
```

首次启动会把环境变量中的管理员写入 SQLite 用户表。之后进入“用户管理”创建普通用户，在用户编辑弹窗中分配其可阅读知识库，并在页面顶部选择统一的用户端回答模型。建议为该模型使用单独的限额 API Key。

公网部署时让域名反向代理到前端 `3000` 端口即可。前端会通过同源 `/api` 和 `/auth` 转发到后端，不需要向公网开放 `8000` 端口。`ADMIN_TOKEN` 只用于可选的服务端脚本或运维调用，不要放入任何 `NEXT_PUBLIC_*` 环境变量。

系统默认禁止免登录管理员。未配置管理员密码哈希和会话密钥时，管理 API 会拒绝访问；只有明确的本地开发调试才可以临时设置 `ALLOW_LOCAL_NO_AUTH=true`。该开关不得用于云服务器或任何可被他人访问的环境。只有本机 HTTP 环境需要测试 Cookie 登录时，才将 `APP_COOKIE_SECURE` 临时设置为 `false`；公网 HTTPS 必须保持为 `true`。
