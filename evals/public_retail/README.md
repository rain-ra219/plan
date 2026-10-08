# 公开真实交易数据验证包

这组材料解决“只有合成业务记录”的缺口：用来源明确的公开交易记录验证查询、金额口径、数据质量和可追溯性。它没有把公开数据包装成合作客户，也没有宣称企业员工试用或模型质量已验证。

## 来源和署名

**Chen, D. (2015). Online Retail [Dataset]. UCI Machine Learning Repository. [DOI: 10.24432/C5BW33](https://doi.org/10.24432/C5BW33)。** 原始来源：[UCI Online Retail](https://archive.ics.uci.edu/dataset/352/online+retail)，许可：[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。项目保留署名与许可，转换说明见 `manifest.json`；使用不代表来源方认可本项目。

来源覆盖 2010—2011 年英国零售商的历史交易。数据年代较早，适合验证真实脏数据和交易查询逻辑，不能代表今天的市场规律或企业完整业务系统。原始 ZIP、转换数据库留在被 Git 忽略的 `test_outputs/public-retail/`；本目录保存可审核的小型来源记录、案例和验证结果。

## 已准备的材料

| 文件 | 用途与性质 |
| --- | --- |
| `manifest.json` | 原始 URL、许可、ZIP/XLSX SHA-256、541909 行完整导入记录、质量剖析 |
| `tool-cases.jsonl` | 61 个项目编写的查询案例；参考结果由读取原文件时独立的 Decimal 聚合计算 |
| `tool-verification.json` | 通过现有 `app.mcp_client` 调用真实本地 HTTP 服务，61/61 与参考结果一致；未调用模型 |
| `knowledge/*.txt` | 9 份可导入知识库的中文数据解释，依据原始字段与本地统计编写；**不是商家原始制度** |
| `corpus.json` | 上述知识解释的稳定证据 ID 与出处 |
| `rag-cases.jsonl` | 24 条项目编写、待业务人员复核的 RAG 案例，dev/test 各12条 |
| `lexical-baseline.json` | 词法检索基线；保留失败样例，回答和拒答质量仍为未测量 |

61 条工具案例包括：8 条普通交易单、8 条取消交易单、8 条缺失客户的交易单、24 个客户汇总、13 个月份的期间汇总。使用稳定哈希顺序选样，未按是否通过筛选；同一客户和交易可能有关联，不能作为独立随机企业样本来估计整体业务准确率。

参考答案与工具结果来自相同原始数据，这是数据核对的正常要求；两条计算路径独立：参考端对 Excel 原值用 Python Decimal 求和，执行端对 SQLite 中的百万分之一英镑整数求和。它验证选定案例的计算和传输一致性，不评价自然语言路由或最终回答。

## 数据处理选择

- 明细行不等于订单，按 `InvoiceNo` 聚合时保留全部行。
- 客户空值保持空值，不填充成虚构客户，也不把所有空值合并为同一客户。
- 完全重复行保留并计数，缺少上下文时不擅自删除。需要去重分析时应另立口径并报告差异。
- 以 C/c 开头的单号按来源定义标记取消；负数量不自动标记为退货，更不等于退款完成。
- 金额为 `Quantity × UnitPrice` 的带符号求和，明确为 GBP 记录金额；不称净利润、实收额或已退款金额。
- 每条明细带原 Excel 行号；结果带原 XLSX 哈希与出处。价格最多保留六位小数精度，超出时导入失败而非静默舍入。
- `2011-12` 是截至9日的部分月份，不能与完整11月直接做未经说明的同比/环比。
- 不把旧合成售后政策套到真实公开交易上。缺签收、政策、退款完成或库存时明确说明资料不足。

## 本地复现

应用依赖按原项目安装。仅导入 Excel 时需要 `scripts/requirements-public-data.txt` 中的可选 `openpyxl==3.1.5`；本次使用本机已有的工作区 Python 依赖，没有修改应用环境依赖。

```powershell
# 首次使用，选具备 openpyxl 的 Python；新目录可以通过 --directory 指定。
python -X utf8 scripts/prepare_public_retail.py --download
# 上一步禁止覆盖已有数据库，重复实验请使用新目录。
.\.venv\Scripts\python.exe -X utf8 scripts/build_public_retail_eval.py
.\.venv\Scripts\python.exe -X utf8 scripts/verify_public_retail.py
.\.venv\Scripts\python.exe -X utf8 -m public_retail.server
```

访问 `http://127.0.0.1:18011/`。服务只绑定本机回环地址、没有企业鉴权；定位为公开数据实验环境。不要直接用于需要员工权限的业务部署。

清洁源码测试通过合成的小型 fixture 检查金额精度、重复行、取消含义、只读数据库、参数边界、分页和实际 HTTP，不依赖大数据文件或网络下载：

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/verify_clean_checkout.py
```

词法基线可复现为：

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/evaluate_rag.py --cases evals/public_retail/rag-cases.jsonl --corpus evals/public_retail/corpus.json --split test --output test_outputs/public-retail-lexical.json
```

## 接到现有 Plan AI 的实验步骤

本地 Docker 接入使用显式覆盖文件；交易数据库以只读文件挂载，查询服务只连接 Docker 内部网络，不发布主机端口。需要事先准备数据库并配置应用的回答、Embedding、Rerank 模型。

```powershell
docker compose up -d qdrant
docker compose -f compose.yaml -f compose.public-retail.yaml up -d --build --no-deps --wait public-retail backend frontend
docker cp scripts/configure_public_retail.py plan-backend-1:/tmp/configure_public_retail.py
docker cp evals/public_retail/knowledge plan-backend-1:/tmp/public-retail-knowledge
docker exec -e PYTHONPATH=/app plan-backend-1 python /tmp/configure_public_retail.py --knowledge-dir /tmp/public-retail-knowledge
```

接入脚本调用应用现有服务方法创建/复用连接和知识库，通过原有持久队列处理文档。脚本重复执行不会重复导入相同内容。模型调用使用已有配置，导入会实际调用 Embedding 服务。

1. 在“知识库”里确认“公开历史交易数据说明”的9份 TXT 均为就绪。它们是项目编写的解释材料，不是商家原始制度。
2. 在“MCP 管理”里确认“公开历史交易 · UCI Online Retail”连接健康，地址为 `http://public-retail:18011/mcp`。这是后端容器使用的内部地址，浏览器不用访问它。
3. 四个工具配置为只读、允许聊天调用，默认仅管理员可用。普通员工需要管理员另行分配知识库和工具权限。服务本身只含公开数据，不具备 ERP 行级权限，不能拿它证明企业授权能力。
4. 用 61 个案例评价路由和参数，另用24个案例评价知识解释、引用与资料不足处理。每轮保存模型、提示词、原始文件和案例哈希；自动计算的参考结果只交给评估器，不放入模型输入。
5. 对最终答案逐条核验关键字段与引用。单独报告未完成、错误调用、错误金额、历史当实时和无依据结论。不要只导出答对的案例。

`tool-verification.json` 是独立工作台阶段的工具验证，没有调用模型。Docker 接入后的 61 条容器间查询验证见 `docs/validation/2026-10-08-public-retail-docker-tools.json`；它同样不是自然语言回答准确率。聊天页面的真实模型试用应单独保存问题、回答、工具记录和人工核对结果，不能混用这两类指标。
