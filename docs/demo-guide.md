# 演示与首次启动

## 三分钟主线

| 时间 | 操作 | 讲解重点 |
| --- | --- | --- |
| 0:00–0:30 | 员工问答端提出退货制度问题 | 使用者和业务价值，展示引用而非罗列功能 |
| 0:30–1:10 | 展开原文，展示表格与知识片段 | 资料如何进入答案，哪些内容仍需核实 |
| 1:10–1:50 | 问“查询客户订单”，补充张三 | 只读工具、缺参状态、参数校验与业务来源 |
| 1:50–2:30 | 展示一项权限/索引失败回归 | 讲清具体问题、设计取舍与验证方式 |
| 2:30–3:00 | 展示评测目录和测试命令 | 分清合成回放、工程测试与真实模型效果 |

模拟 ERP 的业务日期固定为 **2026-07-30**，张三订单签收日期为 **2026-07-26**。演示时效判断时必须按这个业务日期，不能直接按今天推算。

## 不调用模型的本地合成回放

先安装后端开发依赖和 frontend 的 lockfile 依赖。两个终端分别运行：

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/serve_synthetic_demo.py
```

```powershell
cd frontend
$env:BACKEND_INTERNAL_URL='http://127.0.0.1:18000'
npm run dev -- --port 13000
```

访问 `http://127.0.0.1:13000/login`，临时账号 `demo_admin`，临时密码 `Demo12345!`。服务只绑定本机，数据库位于系统临时目录；关闭后清除临时环境。请勿把该脚本作为公网部署入口。

先问“标准商品多久可以退货？”，再新建会话问“查询客户订单”，填写客户姓名。回答和 ERP 数据均为固定合成内容，页面会明确说明。这个回放验证界面、状态与引用，不验证模型效果，也不启动飞书或付费模型。

## 真实服务首次启动

1. 安装 Docker Desktop 并启动 daemon。复制 `.env.example` 为 `.env`。
2. 生成初始管理员密码哈希和随机 session secret，保存在本地配置，不提交 Git。

```powershell
.\.venv\Scripts\python.exe -c "from backend.app.auth import hash_password; import getpass; print(hash_password(getpass.getpass('Password: ')))"
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

3. 填写 APP_LOGIN_PASSWORD_HASH、APP_SESSION_SECRET。哈希含 `$`，在 `.env` 中用单引号包裹。仅本机 HTTP 测试设 APP_COOKIE_SECURE=false；公网 HTTPS 保持 true。ALLOW_LOCAL_NO_AUTH 保持 false。
4. 启动 `docker compose up --build -d`。管理员首先登录，创建配置二级密码，在模型配置中配置 Chat、Embedding 和 Rerank。可以把 API Key 字段设置为 `env:MODEL_PROVIDER_KEY`，容器读取环境变量。
5. 创建知识库并上传合成/脱敏资料，等待 ready，查看片段。创建普通用户、分配知识库和默认回答模型。
6. 如需演示 MCP，登记 Compose 内的演示 ERP，发现工具，开启只读与聊天授权。普通员工调用还需勾选员工角色。真实 ERP 要另行接入实际用户身份与数据范围。
7. 真实模型调用可能产生费用，使用专门限额 Key，并明确选择何时执行。先在 dev 集校准阈值，再固定配置运行 test。

## 本轮验证命令

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/verify_clean_checkout.py
.\.venv\Scripts\python.exe -X utf8 scripts/evaluate_rag.py --split test
cd frontend
npm run typecheck
npm run build
```

需要真 Qdrant 时，将 RUN_QDRANT_TEST=1 和 QDRANT_TEST_URL 指向独立测试服务后运行 pytest。集成测试只创建并删除带 `test_` 前缀的随机集合。本轮本机没有运行真 Qdrant，CI 已加入该服务但尚未推送验证。

## 出错时如何展示

- 无资料：说明当前范围缺少证据，不临时编造答案。
- 缺参数：补充表单；如不继续，取消查询。
- 工具失败：明确提示没有取得业务结果，不让回答模型用一般制度推断实际订单状态。
- 权限收回：受影响历史会话返回 403，新建会话只使用剩余授权。
- 重建索引失败：旧索引仍可用，界面保留错误；修复配置后再重建。
- 任务租约过期：知识任务按次数恢复；外部执行结果不明确时核对业务记录/资产，不直接再生成。

trace 当前随 `/api/chat/messages` 的 `assistant_message.trace` 返回，也包含在历史消息结果里；尚未提供独立 trace 管理页面。演示时可在本机浏览器开发者工具中查看请求结果，或展示自动化测试中的结构化记录。

## 演示前检查

检查运行数据库备份、模型额度、使用的是演示资料、账号权限和固定业务日期。准备合成回放作为网络不可用时的备用，并主动说明是回放。不要展示 `.env`、真实 Key、客户记录或私人日志。
