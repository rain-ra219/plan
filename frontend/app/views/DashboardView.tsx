import { ArrowRight, ArrowUpRight, BookOpen, Boxes, CalendarDays, CircleAlert, Clock3, Headset, ArrowRightLeft, ListChecks, MessagesSquare, PackageOpen, Plug, Workflow } from "lucide-react";
import { formatTime, statusLabel, workflowTitle } from "../lib/format";

type Destination = "migration" | "support" | "modules" | "runs" | "commerce" | "knowledge" | "workflows";
type Dashboard = {
  reportDate: string; waitingSupport: number; timedRuns: number; todayTasks: number;
  todaySuccess: number; todayPartialSuccess: number; todayFailed: number; avgDurationMs: number;
  abnormalModules: Array<Record<string, unknown>>;
  recentRuns: { id: string; workflow_id: string; status: string; started_at: string; duration_ms?: number | null }[];
};
const shortcuts = [
  { view: "commerce", label: "电商运营", detail: "库存、补货与竞品价格", icon: Boxes, color: "teal" },
  { view: "migration", label: "一键搬家", detail: "1688 商品搬到千帆", icon: ArrowRightLeft, color: "purple" },
  { view: "knowledge", label: "企业知识库", detail: "维护文档与问答依据", icon: BookOpen, color: "blue" },
  { view: "workflows", label: "自动化工作流", detail: "查看流程与执行步骤", icon: Workflow, color: "orange" }
] as const;
function duration(ms: number | null | undefined) {
  if (ms == null) return "—";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toLocaleString("zh-CN", { maximumFractionDigits: 1 })} 秒`;
}
export function DashboardView({ dashboard: d, loading, onOpen }: {
  dashboard: Dashboard | null; loading: boolean; onOpen: (view: Destination, waitingOnly?: boolean) => void;
}) {
  const modules = d?.abnormalModules ?? [];
  const unavailable = loading ? "正在读取…" : "数据暂不可用";
  return <div className="ops-home">
    <div className="ops-heading"><h2>运营工作台</h2>{d?.reportDate && <time dateTime={d.reportDate}><CalendarDays size={16} />{d.reportDate.replaceAll("-", ".")}</time>}</div>
    <div className="ops-priority">
      <section className="ops-queue"><div className="ops-queue-art" aria-hidden="true"><MessagesSquare size={122} strokeWidth={1} /></div>
        <h3><Headset size={18} /> 客服接待</h3>
        <div className="ops-count"><strong>{d?.waitingSupport ?? "—"}</strong><span>条会话等待人工接待</span></div>
        <button onClick={() => onOpen("support", !!d?.waitingSupport)}>{d?.waitingSupport ? "处理待接待会话" : "进入客服工作台"}<ArrowRight size={16} /></button>
      </section>
      <section className="ops-card ops-attention"><h3>需要关注</h3>
        <button onClick={() => onOpen("modules")}><span className="ops-icon orange"><Plug /></span><span><b>模块状态</b><small>{modules.length ? modules.map(m => String(m.name)).join("、") : d ? "启用的模块暂无异常" : unavailable}</small></span><strong>{d ? modules.length : "—"}</strong><ArrowUpRight size={15} /></button>
        <button onClick={() => onOpen("runs")}><span className="ops-icon rose"><CircleAlert /></span><span><b>今日失败任务</b><small>到运行记录查看执行详情</small></span><strong>{d?.todayFailed ?? "—"}</strong><ArrowUpRight size={15} /></button>
      </section>
    </div>
    <section><div className="ops-section-head"><h3>常用工作区</h3></div><div className="ops-shortcuts">{shortcuts.map(({ view, label, detail, icon: Icon, color }) => {
        const content = <><span className={`ops-icon ${color}`}><Icon /></span><span><b>{label}</b><small>{detail}</small></span><ArrowUpRight className="ops-shortcut-arrow" size={15} /></>;
        return <button key={view} className="ops-shortcut" onClick={() => onOpen(view)}>{content}</button>;
      })}</div></section>
    <div className="ops-bottom"><section className="ops-card ops-runs"><div className="ops-section-head"><h3>最近任务</h3><button className="ops-link" onClick={() => onOpen("runs")}>全部记录 <ArrowRight size={14} /></button></div>
      {d?.recentRuns.length ? <div className="ops-table-wrap"><table><thead><tr><th>任务名称</th><th>开始时间</th><th>状态</th><th>耗时</th></tr></thead><tbody>{d.recentRuns.map(run => <tr key={run.id}><td title={run.id}>{workflowTitle(run.workflow_id)}</td><td>{formatTime(run.started_at).slice(0,16)}</td><td><span className={`ops-state ${run.status}`}>{statusLabel(run.status)}</span></td><td>{duration(run.duration_ms)}</td></tr>)}</tbody></table></div> : <div className="ops-empty"><PackageOpen size={24} />{d ? "还没有工作流运行记录" : unavailable}</div>}
    </section><section className="ops-card ops-summary"><h3>今日运行概况</h3><div className="ops-total"><ListChecks size={18} /><span>运行任务</span><strong>{d?.todayTasks ?? "—"}</strong></div>
      <dl>{[["成功",d?.todaySuccess,"success"],["部分成功",d?.todayPartialSuccess,"partial_success"],["失败",d?.todayFailed,"failed"]].map(([label,count,state]) => <div key={label}><dt><i className={`ops-dot ${state}`} />{label}</dt><dd>{count ?? "—"}</dd></div>)}</dl>
      <div className="ops-duration"><Clock3 size={15} />平均耗时<strong>{d?.timedRuns ? duration(d.avgDurationMs) : "—"}</strong></div>
    </section></div>
  </div>;
}
