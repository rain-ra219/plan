import { Activity } from "lucide-react";
import { EmptyLine } from "../components/EmptyLine";
import { StatusBadge } from "../components/StatusBadge";
import { shortId, statusLabel, workflowTitle } from "../lib/format";

type Module = {
  id: string;
  name: string;
  enabled: boolean;
  status: string;
};

type Dashboard = {
  todayTasks: number;
  todaySuccess: number;
  todayPartialSuccess: number;
  todayFailed: number;
  avgDurationMs: number;
  abnormalModules: Array<Record<string, unknown>>;
  recentRuns: Array<{
    id: string;
    workflow_id: string;
    status: string;
    duration_ms?: number;
  }>;
};

export function DashboardView({ dashboard }: { dashboard: Dashboard | null }) {
  const metrics = [
    { label: "今日任务数", value: dashboard?.todayTasks ?? 0 },
    { label: "成功数", value: dashboard?.todaySuccess ?? 0 },
    { label: "部分成功", value: dashboard?.todayPartialSuccess ?? 0 },
    { label: "失败数", value: dashboard?.todayFailed ?? 0 },
    { label: "平均耗时", value: `${dashboard?.avgDurationMs ?? 0} ms` }
  ];
  const abnormalModules = (dashboard?.abnormalModules ?? []) as Module[];

  return (
    <div className="stack">
      <section className="metric-grid">
        {metrics.map((metric) => (
          <article className="metric-card" key={metric.label}>
            <span>{metric.label}</span>
            <strong>{metric.value}</strong>
          </article>
        ))}
      </section>
      <section className="split-grid">
        <div className="panel">
          <div className="panel-head">
            <h2>异常模块</h2>
            <span>{dashboard?.abnormalModules.length ?? 0}</span>
          </div>
          <div className="list-block">
            {abnormalModules.length ? (
              abnormalModules.map((item) => (
                <div className="list-row" key={item.id}>
                  <span>{item.name}</span>
                  <StatusBadge status={item.status} />
                </div>
              ))
            ) : (
              <EmptyLine text="暂无异常模块" />
            )}
          </div>
        </div>
        <div className="panel">
          <div className="panel-head">
            <h2>最近任务</h2>
            <Activity size={17} />
          </div>
          <CompactTable
            columns={["任务", "运行ID", "状态", "耗时"]}
            rows={(dashboard?.recentRuns ?? []).map((run) => [
              workflowTitle(run.workflow_id),
              shortId(run.id),
              statusLabel(run.status),
              `${run.duration_ms ?? 0} ms`
            ])}
          />
        </div>
      </section>
    </div>
  );
}

function CompactTable({ columns, rows }: { columns: string[]; rows: string[][] }) {
  if (!rows.length) return <EmptyLine text="暂无记录" />;
  return (
    <div className="compact-table">
      <div className="compact-head">
        {columns.map((column) => (
          <span key={column}>{column}</span>
        ))}
      </div>
      {rows.map((row, index) => (
        <div className="compact-row" key={`${row.join("-")}-${index}`}>
          {row.map((cell, cellIndex) => (
            <span key={`${cell}-${cellIndex}`}>{cell}</span>
          ))}
        </div>
      ))}
    </div>
  );
}
