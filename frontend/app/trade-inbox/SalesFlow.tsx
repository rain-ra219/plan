import { ArrowDownToLine, ArrowUpRight, BookOpen, Check, Database, MessageSquare, Sparkles, TextSearch } from "lucide-react";

export type SalesSource = { kind: string; filename: string; sku: string; text: string; matched: boolean };
export type SalesDraft = { text: string; model: string; context_count: number; sources: SalesSource[]; summary?: string; batch_count?: number; memory_keys?: string[] };
export type SalesMessage = { id: string; role: "customer" | "salesperson"; content: string; draft?: SalesDraft | null };
export type SalesPhase = "receiving" | "processing" | "replying" | null;

type Props = {
  customer?: SalesMessage;
  phase: SalesPhase;
  responded: boolean;
  copied: boolean;
  dual?: boolean;
  batchCount?: number;
  collecting?: boolean;
};

export default function SalesFlow({ customer, phase, responded, copied, dual = false, batchCount, collecting }: Props) {
  const draft = customer?.draft;
  const steps = [
    {
      title: dual ? "收件与建档" : "接收询盘",
      icon: MessageSquare,
      description: dual ? "首次询盘自动建档，后续消息归入同一客户。" : "客户发来消息，平台保存至当前会话。",
      status: phase === "receiving" ? "正在收件" : customer ? "已接收" : "待收件",
      tone: phase === "receiving" ? "active" : customer ? "done" : "idle",
      result: batchCount && batchCount > 1 ? `本组合并 ${batchCount} 条，最新消息：${customer?.content}` : customer?.content,
    },
    {
      title: dual ? "合并消息与记忆" : "读取会话",
      icon: TextSearch,
      description: dual ? "停顿 5 秒或累计 20 秒后，结合近期对话和客户记忆处理。" : "AI 结合前文确认型号、数量和本轮问题。",
      status: collecting ? "等待补充" : draft ? "已读取" : responded ? "人工回复" : phase === "processing" ? "处理中" : "待处理",
      tone: draft ? "done" : phase === "processing" ? "active" : "idle",
      result: draft?.batch_count ? `本组 ${draft.batch_count} 条 · 历史 ${draft.context_count - draft.batch_count} 条 · 参考 ${draft.memory_keys?.length ?? 0} 项记忆` : draft ? draft.summary || `本轮读取了 ${draft.context_count} 条会话消息。` : undefined,
    },
    {
      title: "查询业务资料",
      icon: Database,
      description: "从数据库核对库存，从知识库核对适配和发货规则。",
      status: draft ? (draft.sources.length ? "已查询" : "无需查询") : responded ? "已跳过" : "待查询",
      tone: draft ? "done" : "idle",
      result: draft?.sources.length ? `执行了 ${draft.sources.length} 项查询，命中 ${draft.sources.filter(source => source.matched).length} 项。` : undefined,
    },
    {
      title: "拟稿与人工确认",
      icon: ArrowDownToLine,
      description: dual ? "业务员核对并确认发送，买家窗口收到回复。" : "AI 整合结果，业务员核对后复制回复正文。",
      status: responded ? (dual ? "已发给模拟买家" : "已加入会话") : copied ? "已复制" : draft ? "可核对" : "待拟稿",
      tone: responded || copied ? "done" : draft ? "active" : "idle",
      result: draft?.model ? `拟稿模型 ${draft.model}` : undefined,
    },
  ];

  return (
    <section className="sales-flow" id="sales-workflow" aria-labelledby="sales-workflow-heading">
      <header className="sales-flow-header">
        <div>
          <h2 id="sales-workflow-heading">从客户询盘到回复</h2>
          <p>发送一条消息，查看这次处理的每个环节。</p>
        </div>
        <a className="sales-link" href="#sales-workspace">返回会话 <ArrowUpRight size={14} /></a>
      </header>
      <ol className="sales-flow-steps" aria-label="询盘处理流程">
        {steps.map(({ title, icon: Icon, description, status, tone, result }, index) => (
          <li key={title} className="sales-flow-step">
            <div className="sales-step-top">
              <span className="sales-step-icon"><Icon size={17} /></span>
              <span className="sales-step-order">0{index + 1}</span>
            </div>
            <h3>{title}</h3>
            <p>{description}</p>
            <div className="sales-step-result">
              <span className={`sales-status ${tone}`}>{tone === "done" ? <Check size={12} /> : <i />}{status}</span>
              {result && <small>{result}</small>}
            </div>
          </li>
        ))}
      </ol>
      {draft && draft.sources.length > 0 && (
        <div className="sales-evidence" id="sales-evidence">
          <h3><Sparkles size={16} /> 本次查询依据</h3>
          <ul>
            {draft.sources.map(source => (
              <li key={`${source.kind}/${source.filename}`}>
                <div className="sales-evidence-type">
                  {source.kind === "数据库" ? <Database size={15} /> : <BookOpen size={15} />}
                  {source.kind}{source.sku && ` · ${source.sku}`}
                </div>
                <strong>{source.filename}</strong>
                <p>{source.text}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
