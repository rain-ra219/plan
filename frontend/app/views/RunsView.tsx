import {api} from "../lib/api";
import { AlertTriangle, BookOpen, Database, FileSpreadsheet, Image as ImageIcon, Link2, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { EmptyLine } from "../components/EmptyLine";
import { StatusBadge } from "../components/StatusBadge";
import { formatBytes, formatTime, shortId, workflowTitle } from "../lib/format";

type WorkflowRun = {
  id: string;
  workflow_id: string;
  status: string;
  input_summary?: string;
  output_summary?: string;
  started_at: string;
  ended_at?: string;
  duration_ms?: number;
  error_message?: string;
};

type WorkflowDefinition = {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  definition: {
    steps?: Array<{
      capability: string;
      module: string;
      target?: string;
    }>;
  };
};

type TaskLog = {
  id: number;
  task_id: string;
  workflow_id: string;
  workflow_run_id: string;
  module_id: string;
  capability: string;
  input_summary?: string;
  output_summary?: string;
  started_at: string;
  ended_at: string;
  duration_ms: number;
  status: string;
  error_message?: string;
  retry_count: number;
};

type UploadHistory = {
  workflow_run_id: string;
  submitted_by?: string;
  note?: string;
  submission_channel?: string;
  filename: string;
  size_bytes: number;
  rows: number;
  lead_count: number;
  customer_count: number;
};

type IntakeRun = {
  id: string;
  listener_id: string;
  listener_name?: string;
  trigger_type: string;
  scanned_count: number;
  processed_count: number;
  records: Array<{
    remote_record_id: string;
    filename?: string;
    submitted_by?: string;
    note?: string;
    workflow_run_id?: string;
  }>;
};

type QueueTask = {
  id: string;
  source: string;
  workflow_id: string;
  workflow_run_id?: string | null;
  status: string;
  attempt_count: number;
  max_attempts: number;
  run_after?: string | null;
  created_at: string;
  error_message?: string | null;
};

type WorkflowStepTemplate = {
  id: string;
  label: string;
  module_id?: string;
  capability?: string;
  target?: string;
  optional?: boolean;
};

type WorkflowNodeView = {
  id: string;
  label: string;
  status: string;
  module_id: string;
  capability: string;
  started_at?: string;
  ended_at?: string;
  duration_ms?: number;
  input_summary?: string;
  output_summary?: string;
  error_message?: string;
  retry_count: number;
  task_id?: string;
  log_id?: number;
  optional?: boolean;
};

const workflowStepTemplates: Record<string, WorkflowStepTemplate[]> = {
  "lead-import-to-feishu": [
    { id: "file-upload", label: "文件上传", module_id: "local-file-store", capability: "file.upload" },
    { id: "lead-normalize", label: "线索清洗", module_id: "lead-cleaner", capability: "lead.normalize" },
    { id: "customer-merge", label: "客户归并", module_id: "customer-merge", capability: "customer.merge" },
    { id: "lead-table-write", label: "写入线索明细表", module_id: "feishu-sync", capability: "table.write", target: "线索" },
    { id: "customer-table-write", label: "写入客户表", module_id: "feishu-sync", capability: "table.write", target: "客户" },
    { id: "message-notify", label: "异常通知", module_id: "message-notifier", capability: "message.send", optional: true }
  ],
  "product-main-image": [
    { id: "image-generate", label: "生成主图", module_id: "image-generator", capability: "image.generate" },
    { id: "asset-save", label: "保存生成资产", module_id: "image-generator", capability: "file.upload", optional: true }
  ],
  "product-main-detail": [
    { id: "product-image-describe", label: "产品图反推", module_id: "model-provider", capability: "image.describe", target: "产品图" },
    { id: "reference-style-describe", label: "参考图反推", module_id: "model-provider", capability: "image.describe", target: "参考图" },
    { id: "prompt-compose", label: "最终提示词", module_id: "model-provider", capability: "prompt.compose", target: "最终提示词" },
    { id: "image-generate", label: "生成主图", module_id: "image-generator", capability: "image.generate" },
    { id: "asset-save", label: "保存生成资产", module_id: "image-generator", capability: "file.upload", optional: true }
  ]
};

const workflowCards: Record<
  string,
  {
    icon: typeof Database;
    trigger: string;
    condition: string;
    execution: string;
    failure: string;
  }
> = {
  "lead-import-to-feishu": {
    icon: FileSpreadsheet,
    trigger: "飞书多维表格 / 控制台上传",
    condition: "CSV 附件不为空；飞书任务状态为“待处理”",
    execution: "线索清洗、客户归并与幂等同步",
    failure: "本地数据保留，标记部分成功并记录错误"
  },
  "product-main-image": {
    icon: ImageIcon,
    trigger: "控制台 / 飞书多维表格",
    condition: "商品名称与生成提示词已填写",
    execution: "创建任务、模型生图与资产保存",
    failure: "单任务隔离，保留错误并支持重新生成"
  },
  "product-main-detail": {
    icon: ImageIcon,
    trigger: "飞书多维表格记录变更",
    condition: "产品图不为空；任务状态为“待处理”",
    execution: "双图理解、提示词组合与图片生成",
    failure: "错误回写原记录，不影响其他任务"
  },
  "xhs-weekly-report": {
    icon: Search,
    trigger: "控制台手动触发",
    condition: "关键词不为空；TikHub 与模型已配置",
    execution: "评论采集、证据分析与报告聚合",
    failure: "保留已完成步骤，记录失败原因与部分结果"
  },
  "xhs-link-analysis": {
    icon: Link2,
    trigger: "飞书多维表格记录变更",
    condition: "小红书链接不为空；状态为“待处理”",
    execution: "评论抓取、单篇洞察与结果回写",
    failure: "错误写回原记录并允许再次处理"
  },
  "knowledge-document-ingest": {
    icon: BookOpen,
    trigger: "知识库文件上传",
    condition: "PDF/Word 文件有效；向量模型已配置",
    execution: "文档解析、切片、向量化并写入 Qdrant",
    failure: "只标记当前文档失败，不影响已有知识库"
  }
};

const stepLabels: Record<string, string> = {
  "file.upload": "文件保存",
  "lead.normalize": "线索清洗",
  "customer.merge": "客户归并",
  "table.read": "读取任务",
  "table.write": "结果写入",
  "table.update": "状态回写",
  "image.describe": "图片理解",
  "prompt.compose": "提示词组合",
  "image.generate": "模型生图",
  "xhs.search": "搜索笔记",
  "xhs.comments": "抓取评论",
  "xhs.link.comments": "读取评论",
  "text.generate": "模型分析",
  "report.generate": "报告生成",
  "document.parse": "文档解析",
  "text.embed": "文本向量化",
  "knowledge.ingest": "写入知识库"
};

const workflowOrder = [
  "xhs-weekly-report",
  "xhs-link-analysis",
  "product-main-detail",
  "product-main-image",
  "lead-import-to-feishu",
  "knowledge-document-ingest"
];

export function WorkflowCatalogView({ workflows }: { workflows: WorkflowDefinition[] }) {
  return (
    <div className="stack">
      <section className="workflow-catalog">
        <div className="section-intro">
          <div>
            <h2>工作流目录</h2>
            <p>查看每条自动化的触发方式、处理步骤和异常策略。</p>
          </div>
          <span>{workflows.length} 条工作流</span>
        </div>
        <div className="workflow-card-list">
          {[...workflows]
            .sort((left, right) => workflowOrder.indexOf(left.id) - workflowOrder.indexOf(right.id))
            .map((workflow) => (
              <WorkflowCatalogCard key={workflow.id} workflow={workflow} />
            ))}
        </div>
      </section>
    </div>
  );
}

type Ops = {events:{at:number;component:string;status:string;ms:number}[];freeMB:number;usedPercent:number;backupAt:number|null};

function Operations(){
  const [data,setData]=useState<Ops>();
  const [error,setError]=useState(false);
  const [refresh,setRefresh]=useState(0);
  useEffect(()=>{
    let active=true;
    const poll=()=>api<Ops>("/api/operations",{signal:AbortSignal.timeout(10000)})
      .then(row=>{if(active){setData(row);setError(false)}})
      .catch(()=>{if(active){setData(undefined);setError(true)}});
    void poll();
    const timer=setInterval(poll,60000);
    return ()=>{active=false;clearInterval(timer)};
  },[refresh]);
  return <section className="panel ops-panel">
    <div className="panel-head"><h2>服务与异常记录</h2><button onClick={()=>setRefresh(v=>v+1)}>{error?"重试":"刷新"}</button></div>
    {error?<p role="alert">无法读取服务状态，请检查网络和管理权限。</p>:!data?<p>正在检查…</p>:<>
      <p>数据盘已用 {data.usedPercent}% · 可用 {(data.freeMB/1024).toFixed(1)} GB · 最近一次数据库备份验证 {data.backupAt?new Date(data.backupAt*1000).toLocaleString():"暂无记录"}</p>
      {(data.usedPercent>=85 || !data.backupAt || Date.now()/1000-data.backupAt>93600)&&<p role="alert" style={{color:"#a54c13"}}>{data.usedPercent>=85?"磁盘空间不足，请检查存储。 ":""}{!data.backupAt||Date.now()/1000-data.backupAt>93600?"最近 26 小时没有数据库备份验证记录。":""}</p>}
      <details><summary>最近 {data.events.length} 条启动、恢复、慢请求和异常记录</summary>
        {data.events.map((e,i)=><p key={i}>{new Date(e.at*1000).toLocaleString()} · {e.component} · {e.status} · {e.ms} ms</p>)}
      </details></>}
  </section>
}

export function RunsView({
  admin,
  runs,
  logs,
  uploadHistory,
  intakeRuns,
  queue
}: {
  admin?:boolean;
  runs: WorkflowRun[];
  logs: TaskLog[];
  uploadHistory: UploadHistory[];
  intakeRuns: IntakeRun[];
  queue: QueueTask[];
}) {
  const [controlMessage,setControlMessage]=useState("");
  const [controlling,setControlling]=useState(false);
  async function control(id:string,action:string){
    if(action==="cancel"&&!confirm("确认取消这个暂停中的任务？"))return;
    setControlling(true);
    try{
      await api("/api/task-queue/"+id+"/control?action="+action,{method:"POST"});
      window.location.reload();
    }catch(e){setControlMessage((e as Error).message);setControlling(false)}
  }
  const [selectedRunId, setSelectedRunId] = useState("");
  const [selectedNodeId, setSelectedNodeId] = useState("");
  const selectedRun = runs.find((run) => run.id === selectedRunId) ?? runs[0];
  const nodes = selectedRun ? buildWorkflowNodes(selectedRun, logs) : [];
  const selectedNode = nodes.find((node) => node.id === selectedNodeId) ?? nodes[0];
  const selectedUpload = uploadHistory.find((item) => item.workflow_run_id === selectedRun?.id);
  const selectedQueueTask = queue.find((task) => task.workflow_run_id === selectedRun?.id);
  const selectedIntakeRun = intakeRuns.find((run) =>
    run.records.some((record) => record.workflow_run_id === selectedRun?.id)
  );
  const selectedIntakeRecord = selectedIntakeRun?.records.find(
    (record) => record.workflow_run_id === selectedRun?.id
  );
  const pendingQueue = queue.filter((task) => !task.workflow_run_id && task.status !== "success");
  const hasBusinessContext = Boolean(selectedUpload || selectedQueueTask || selectedIntakeRun);

  useEffect(() => {
    if (!selectedRunId && runs[0]?.id) {
      setSelectedRunId(runs[0].id);
    }
  }, [runs, selectedRunId]);

  useEffect(() => {
    if (nodes[0]?.id && !nodes.some((node) => node.id === selectedNodeId)) {
      setSelectedNodeId(nodes[0].id);
    }
  }, [nodes, selectedNodeId]);

  return (
    <div className="stack run-page">
      {admin&&<Operations/>}
      <section className="panel run-history">
        <div className="panel-head">
          <h2>历史运行记录</h2>
          <span>{runs.length}</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>运行ID</th>
                <th>工作流</th>
                <th>状态</th>
                <th>开始时间</th>
                <th>耗时</th>
                <th>输出摘要</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr className={selectedRun?.id === run.id ? "selected-row" : ""} key={run.id} onClick={() => setSelectedRunId(run.id)}>
                  <td>{shortId(run.id)}</td>
                  <td>{workflowTitle(run.workflow_id)}</td>
                  <td>
                    <StatusBadge status={run.status} />
                  </td>
                  <td>{formatTime(run.started_at)}</td>
                  <td>{run.duration_ms ?? 0} ms</td>
                  <td className="summary-cell">{runResultLabel(run)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {pendingQueue.length ? (
        <section className="panel run-queue">
          <div className="panel-head">
            <div>
              <h2>待处理与异常队列</h2>
              <span>仅首次执行前可暂停，恢复时会复查发起人权限和任务输入。</span>{controlMessage&&<p role="alert">{controlMessage}</p>}
            </div>
            <span>{pendingQueue.length}</span>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>任务ID</th>
                  <th>来源</th>
                  <th>工作流</th>
                  <th>状态</th>
                  <th>尝试</th>
                  <th>创建时间</th>
                  <th>下次重试</th>
                  <th>错误</th>
                </tr>
              </thead>
              <tbody>
                {pendingQueue.map((task) => (
                  <tr key={task.id}>
                    <td>{shortId(task.id)}</td>
                    <td>{queueSourceLabel(task.source)}</td>
                    <td>{workflowTitle(task.workflow_id)}</td>
                    <td><StatusBadge status={task.status} />
                      {admin&&task.source==="admin"&&task.attempt_count===0&&(
                        task.status==="pending"?<button disabled={controlling} onClick={()=>control(task.id,"pause")}>暂停</button>:
                        task.status==="paused"?<><button disabled={controlling} onClick={()=>control(task.id,"resume")}>继续</button>
                        <button disabled={controlling} onClick={()=>control(task.id,"cancel")}>取消</button></>:null)}
                    </td>
                    <td>{task.attempt_count} / {task.max_attempts}</td>
                    <td>{formatTime(task.created_at)}</td>
                    <td>{formatTime(task.run_after ?? undefined)}</td>
                    <td className="summary-cell">{task.error_message || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {selectedRun ? (
        <section className="panel run-detail">
          <div className="panel-head">
            <div>
              <h2>执行过程</h2>
              <span>{shortId(selectedRun.id)} · {workflowTitle(selectedRun.workflow_id)}</span>
            </div>
            <StatusBadge status={selectedRun.status} />
          </div>

          <div className="run-summary-grid">
            <div>
              <span>开始时间</span>
              <strong>{formatTime(selectedRun.started_at)}</strong>
            </div>
            <div>
              <span>结束时间</span>
              <strong>{formatTime(selectedRun.ended_at)}</strong>
            </div>
            <div>
              <span>总耗时</span>
              <strong>{selectedRun.duration_ms ?? 0} ms</strong>
            </div>
            <div>
              <span>节点数</span>
              <strong>{nodes.filter((node) => node.status !== "not_run").length} / {nodes.length}</strong>
            </div>
          </div>

          <div className="node-summary-grid">
            <div>
              <strong>运行输入</strong>
              <pre>{formatSummaryBlock(selectedRun.input_summary)}</pre>
            </div>
            <div>
              <strong>运行输出</strong>
              <pre>{formatSummaryBlock(selectedRun.output_summary || selectedRun.error_message)}</pre>
            </div>
          </div>

          {hasBusinessContext ? (
            <>
              <div className="helper-block">
                <strong>业务上下文</strong>
                <span>上传信息、飞书触发和队列调度已合并到当前运行，不再拆成独立历史页面。</span>
              </div>
              <div className="run-summary-grid">
                <ContextItem
                  label="触发来源"
                  value={queueSourceLabel(selectedQueueTask?.source || selectedUpload?.submission_channel || selectedIntakeRun?.trigger_type || "")}
                />
                <ContextItem
                  label="输入内容"
                  value={selectedUpload?.filename || selectedIntakeRecord?.filename || "-"}
                />
                <ContextItem
                  label="提交人"
                  value={selectedUpload?.submitted_by || selectedIntakeRecord?.submitted_by || "-"}
                />
                <ContextItem
                  label="文件大小"
                  value={selectedUpload ? formatBytes(selectedUpload.size_bytes) : "-"}
                />
                <ContextItem
                  label="处理结果"
                  value={selectedUpload ? `${selectedUpload.rows} 行 · ${selectedUpload.lead_count} 条线索 · ${selectedUpload.customer_count} 位客户` : "-"}
                />
                <ContextItem
                  label="监听器"
                  value={selectedIntakeRun ? `${selectedIntakeRun.listener_name || selectedIntakeRun.listener_id} · ${selectedIntakeRun.trigger_type === "auto" ? "自动" : "手动"}` : "-"}
                />
                <ContextItem
                  label="扫描结果"
                  value={selectedIntakeRun ? `${selectedIntakeRun.scanned_count} 条扫描 · ${selectedIntakeRun.processed_count} 条处理` : "-"}
                />
                <ContextItem
                  label="队列尝试"
                  value={selectedQueueTask ? `${selectedQueueTask.attempt_count} / ${selectedQueueTask.max_attempts}` : "-"}
                />
              </div>
              {(selectedUpload?.note || selectedIntakeRecord?.note || selectedQueueTask?.error_message) ? (
                <div className="helper-block">
                  <strong>备注与异常</strong>
                  <span>{selectedUpload?.note || selectedIntakeRecord?.note || selectedQueueTask?.error_message}</span>
                </div>
              ) : null}
            </>
          ) : null}

          <div className="workflow-run-layout">
            <div className="workflow-node-list">
              {nodes.length ? (
                nodes.map((node, index) => (
                  <button
                    className={
                      selectedNode?.id === node.id
                        ? `workflow-node selected ${node.status.replace(/_/g, "-")}`
                        : `workflow-node ${node.status.replace(/_/g, "-")}`
                    }
                    key={node.id}
                    onClick={() => setSelectedNodeId(node.id)}
                  >
                    <span className="node-index">{index + 1}</span>
                    <span className="node-main">
                      <strong>{node.label}</strong>
                      <em>{node.module_id || "-"} · {node.capability || "-"}</em>
                    </span>
                    <StatusBadge status={node.status} />
                  </button>
                ))
              ) : (
                <EmptyLine text="这次运行还没有节点日志" />
              )}
            </div>

            <div className="workflow-node-detail">
              {selectedNode ? (
                <>
                  <div className="node-detail-head">
                    <div>
                      <h3>{selectedNode.label}</h3>
                      <span>{selectedNode.task_id ? shortId(selectedNode.task_id) : selectedNode.id}</span>
                    </div>
                    <StatusBadge status={selectedNode.status} />
                  </div>
                  <div className="node-detail-grid">
                    <DetailItem label="模块" value={selectedNode.module_id || "-"} />
                    <DetailItem label="能力" value={selectedNode.capability || "-"} />
                    <DetailItem label="耗时" value={`${selectedNode.duration_ms ?? 0} ms`} />
                    <DetailItem label="重试" value={`${selectedNode.retry_count}`} />
                    <DetailItem label="开始" value={formatTime(selectedNode.started_at)} />
                    <DetailItem label="结束" value={formatTime(selectedNode.ended_at)} />
                  </div>
                  {selectedNode.error_message ? (
                    <div className="node-error">
                      <AlertTriangle size={16} />
                      <span>{selectedNode.error_message}</span>
                    </div>
                  ) : null}
                  <div className="node-summary-grid">
                    <div>
                      <strong>输入摘要</strong>
                      <pre>{formatSummaryBlock(selectedNode.input_summary)}</pre>
                    </div>
                    <div>
                      <strong>输出摘要</strong>
                      <pre>{formatSummaryBlock(selectedNode.output_summary)}</pre>
                    </div>
                  </div>
                </>
              ) : (
                <EmptyLine text="请选择一个节点" />
              )}
            </div>
          </div>
        </section>
      ) : (
        <section className="panel run-detail">
          <EmptyLine text="暂无工作流运行记录" />
        </section>
      )}
    </div>
  );
}

function WorkflowCatalogCard({ workflow }: { workflow: WorkflowDefinition }) {
  const metadata = workflowCards[workflow.id] ?? {
    icon: Database,
    trigger: "系统或人工触发",
    condition: "满足工作流输入要求",
    execution: "按定义顺序执行工作流步骤",
    failure: "记录错误并隔离当前任务"
  };
  const Icon = metadata.icon;
  const steps = workflow.definition.steps ?? [];

  return (
    <article className="workflow-catalog-card">
      <header className="workflow-card-head">
        <div className="workflow-card-identity">
          <span className="workflow-card-icon"><Icon size={22} /></span>
          <div>
            <div className="workflow-title-row">
              <h3>{workflow.name}</h3>
              <span className={workflow.enabled ? "workflow-availability ready" : "workflow-availability disabled"}>
                {workflow.enabled ? "可运行" : "已停用"}
              </span>
            </div>
            <p>{workflow.description}</p>
          </div>
        </div>
        <div className="workflow-trigger">
          <span>触发方式</span>
          <strong>{metadata.trigger}</strong>
        </div>
      </header>

      <div className="workflow-step-track">
        {steps.map((step, index) => (
          <div className="workflow-catalog-step" key={`${workflow.id}-${step.capability}-${index}`}>
            <span className="workflow-step-number">{String(index + 1).padStart(2, "0")}</span>
            <strong>{stepLabels[step.capability] ?? step.capability}</strong>
            <em>{stepDescription(step)}</em>
          </div>
        ))}
      </div>

      <footer className="workflow-strategy-grid">
        <Strategy label="触发条件" value={metadata.condition} />
        <Strategy label="执行策略" value={metadata.execution} />
        <Strategy label="异常策略" value={metadata.failure} />
      </footer>
    </article>
  );
}

function stepDescription(step: { capability: string; module: string; target?: string }) {
  if (step.target) return step.target;
  const descriptions: Record<string, string> = {
    "file.upload": "保存输入与生成结果",
    "lead.normalize": "统一字段和业务规则",
    "customer.merge": "按客户维度去重归并",
    "image.generate": "根据提示词生成图片",
    "document.parse": "提取 PDF / Word 内容",
    "text.embed": "生成语义向量",
    "knowledge.ingest": "保存文档切片与向量"
  };
  return descriptions[step.capability] ?? step.module;
}

function Strategy({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function DetailItem({ label, value }: { label: string; value: string }) {
  return (
    <div className="detail-item">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function ContextItem({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function queueSourceLabel(source: string) {
  if (source.startsWith("feishu-listener:")) return "飞书监听";
  const labels: Record<string, string> = {
    feishu: "飞书监听",
    feishu_intake: "飞书监听",
    intake: "飞书监听",
    knowledge: "知识库上传",
    upload: "控制台上传",
    demo: "演示数据",
    auto: "飞书自动扫描",
    manual: "手动扫描"
  };
  return labels[source] || source || "-";
}

function buildWorkflowNodes(run: WorkflowRun, logs: TaskLog[]): WorkflowNodeView[] {
  const runLogs = logs
    .filter((log) => log.workflow_run_id === run.id)
    .sort((left, right) => left.id - right.id);
  const template = workflowStepTemplates[run.workflow_id];
  if (!template) {
    return runLogs.map((log) => taskLogToNode(log));
  }

  const usedLogIndexes = new Set<number>();
  const templateNodes = template.map((step) => {
    const logIndex = runLogs.findIndex((log, index) => !usedLogIndexes.has(index) && matchesWorkflowStep(log, step));
    if (logIndex >= 0) {
      usedLogIndexes.add(logIndex);
      return taskLogToNode(runLogs[logIndex], step);
    }
    return emptyWorkflowNode(step);
  });
  const extraNodes = runLogs
    .filter((_, index) => !usedLogIndexes.has(index))
    .map((log) => taskLogToNode(log));
  return [...templateNodes, ...extraNodes];
}

function matchesWorkflowStep(log: TaskLog, step: WorkflowStepTemplate) {
  if (step.module_id && log.module_id !== step.module_id) return false;
  if (step.capability && log.capability !== step.capability) return false;
  if (step.target && !summaryText(log).includes(step.target)) return false;
  return true;
}

function taskLogToNode(log: TaskLog, step?: WorkflowStepTemplate): WorkflowNodeView {
  return {
    id: step?.id ?? `log-${log.id}`,
    label: step?.label ?? nodeLabelForLog(log),
    module_id: log.module_id,
    capability: log.capability,
    status: log.status,
    started_at: log.started_at,
    ended_at: log.ended_at,
    duration_ms: log.duration_ms,
    input_summary: log.input_summary,
    output_summary: log.output_summary,
    error_message: log.error_message,
    retry_count: log.retry_count,
    task_id: log.task_id,
    log_id: log.id,
    optional: step?.optional
  };
}

function emptyWorkflowNode(step: WorkflowStepTemplate): WorkflowNodeView {
  return {
    id: step.id,
    label: step.label,
    module_id: step.module_id ?? "",
    capability: step.capability ?? "",
    status: step.optional ? "skipped" : "not_run",
    retry_count: 0,
    optional: step.optional
  };
}

function nodeLabelForLog(log: TaskLog) {
  if (log.capability === "table.write") {
    const text = summaryText(log);
    if (text.includes("客户")) return "写入客户表";
    if (text.includes("线索")) return "写入线索明细表";
    return "写入表格";
  }
  if (log.capability === "image.describe") {
    const text = summaryText(log);
    if (text.includes("参考")) return "参考图反推";
    return "产品图反推";
  }
  return log.capability || log.module_id;
}

function summaryText(log: TaskLog) {
  return `${log.input_summary || ""} ${log.output_summary || ""}`;
}

function parseSummary(value?: string) {
  if (!value) return null;
  try {
    return JSON.parse(value);
  } catch {
    return value;
  }
}

function compactSummary(value?: string) {
  const parsed = parseSummary(value);
  const text = typeof parsed === "string" ? parsed : JSON.stringify(parsed);
  if (!text || text === "null") return "-";
  return text.length > 180 ? `${text.slice(0, 180)}...` : text;
}

function runResultLabel(run: WorkflowRun) {
  if (run.status === "failed") return compactSummary(run.error_message || "运行失败");
  if (run.status === "partial_success") return "部分完成，点击查看详情";
  if (run.status === "running") return "运行中，点击查看进度";
  return "已完成，点击查看详情";
}

function formatSummaryBlock(value?: string) {
  const parsed = parseSummary(value);
  if (!parsed) return "-";
  const text = typeof parsed === "string" ? parsed : JSON.stringify(parsed, null, 2);
  return text.length > 1800 ? `${text.slice(0, 1800)}...` : text;
}
