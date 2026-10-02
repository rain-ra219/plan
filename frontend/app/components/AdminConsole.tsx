"use client";

import {
  Activity,
  AlertTriangle,
  BookOpen,
  ChevronDown,
  Database,
  Image as ImageIcon,
  LayoutDashboard,
  Loader2,
  LogOut,
  MessageSquare,
  Plug,
  RefreshCw,
  Search,
  Server,
  Settings,
  Sparkles,
  Upload,
  Users,
  Workflow
} from "lucide-react";
import { useEffect, useState } from "react";

import { DataView } from "../views/DataView";
import { ChatView } from "../views/ChatView";
import { ConfigView } from "../views/ConfigView";
import { DashboardView } from "../views/DashboardView";
import { IntakeListenerView } from "../views/IntakeListenerView";
import { KnowledgeView } from "../views/KnowledgeView";
import { MainImageView } from "../views/MainImageView";
import { McpView } from "../views/McpView";
import { ModulesView } from "../views/ModulesView";
import { RunsView, WorkflowCatalogView } from "../views/RunsView";
import { UploadView } from "../views/UploadView";
import { UserManagementView } from "../views/UserManagementView";
import { XhsWeeklyReportView } from "../views/XhsWeeklyReportView";
import { api } from "../lib/api";

type ViewId = "dashboard" | "modules" | "mcp" | "mainImage" | "xhsReport" | "knowledge" | "chat" | "configs" | "upload" | "intake" | "workflows" | "runs" | "data" | "users";

type Module = {
  id: string;
  name: string;
  version: string;
  enabled: boolean;
  status: string;
  last_error?: string | null;
  capabilities: string[];
  manifest: { configSchema?: Record<string, string> };
};

type Capability = {
  id: number;
  name: string;
  description: string;
  provider_module_id: string;
  fallback_module_id?: string | null;
  enabled: boolean;
};

type ToolManifest = {
  id: string;
  name: string;
  version: string;
  type: string;
  enabled: boolean;
  description?: string;
  provides: string[];
  uses: string[];
  path: string;
  registryStatus: string;
  registryProblems: string[];
};

type McpServer = {
  id: string;
  name: string;
  transport: string;
  endpoint_url: string;
  auth_type: string;
  has_auth_token: boolean;
  protocol_version: string;
  protocol_mode: string;
  server_info: Record<string, unknown>;
  capabilities: Record<string, unknown>;
  instructions?: string;
  enabled: boolean;
  status: string;
  last_error?: string | null;
  last_connected_at?: string | null;
  tools: Array<{
    name: string;
    description?: string;
    inputSchema?: Record<string, unknown>;
  }>;
  created_at: string;
  updated_at: string;
};

type McpMapping = {
  id: number;
  server_id: string;
  tool_name: string;
  capability: string;
  enabled: boolean;
  chat_enabled: boolean;
  read_only: boolean;
  created_at: string;
  updated_at: string;
};

type McpCallLog = {
  id: number;
  server_id: string;
  tool_name: string;
  capability?: string | null;
  input: Record<string, unknown>;
  output: Record<string, unknown>;
  started_at: string;
  ended_at: string;
  duration_ms: number;
  status: string;
  error_message?: string | null;
};

type Dashboard = {
  todayTasks: number;
  todaySuccess: number;
  todayPartialSuccess: number;
  todayFailed: number;
  avgDurationMs: number;
  abnormalModules: Array<Record<string, unknown>>;
  recentRuns: WorkflowRun[];
  recentLogs: TaskLog[];
};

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
  workflow_id: string;
  status: string;
  started_at: string;
  ended_at?: string;
  duration_ms?: number;
  submitted_by?: string;
  note?: string;
  submission_channel?: string;
  filename: string;
  file_id?: string;
  size_bytes: number;
  rows: number;
  lead_count: number;
  customer_count: number;
  tables: Array<{
    module_id: string;
    capability: string;
    target: string;
    rows: number;
    status: string;
    duration_ms: number;
    error_message?: string;
    created?: number;
    updated?: number;
    unmapped_created?: number;
  }>;
  error_message?: string;
};

type FeishuBase = {
  id: string;
  name: string;
  app_token: string;
  description?: string;
  enabled: boolean;
  created_at: string;
  updated_at: string;
};

type FeishuTableConfig = {
  id: string;
  base_id: string;
  base_name?: string;
  app_token?: string;
  name: string;
  table_id: string;
  purpose: string;
  field_mapping: Record<string, unknown>;
  created_at: string;
  updated_at: string;
};

type IntakeListener = {
  id: string;
  name: string;
  base_id?: string | null;
  table_config_id?: string | null;
  workflow_id: string;
  enabled: boolean;
  interval_seconds: number;
  status: string;
  last_scan_at?: string;
  next_scan_at?: string;
  last_error?: string;
  status_field: string;
  file_field: string;
  submitter_field: string;
  note_field: string;
  product_name_field: string;
  product_category_field: string;
  product_image_field: string;
  prompt_field: string;
  aspect_ratio_field: string;
  reference_image_field: string;
  product_description_field: string;
  reference_style_field: string;
  final_prompt_field: string;
  result_field: string;
  run_id_field: string;
  error_field: string;
  processed_at_field: string;
  pending_value: string;
  processing_value: string;
  success_value: string;
  partial_value: string;
  failed_value: string;
  table_name?: string;
  table_id?: string;
  base_name?: string;
  app_token?: string;
};

type IntakeRun = {
  id: string;
  listener_id: string;
  listener_name?: string;
  trigger_type: string;
  status: string;
  scanned_count: number;
  processed_count: number;
  success_count: number;
  partial_count: number;
  failed_count: number;
  skipped_count: number;
  error_message?: string;
  started_at: string;
  ended_at?: string;
  duration_ms?: number;
  records: Array<{
    remote_record_id: string;
    filename?: string;
    submitted_by?: string;
    note?: string;
    workflow_run_id?: string;
    status: string;
    error_message?: string;
    created_at: string;
  }>;
};

type QueueTask = {
  id: string;
  source: string;
  workflow_id: string;
  listener_id?: string | null;
  intake_run_id?: string | null;
  remote_record_id?: string | null;
  workflow_run_id?: string | null;
  status: string;
  priority: number;
  attempt_count: number;
  max_attempts: number;
  run_after?: string | null;
  created_at: string;
  updated_at: string;
  started_at?: string | null;
  ended_at?: string | null;
  error_message?: string | null;
};

type Lead = {
  id: string;
  source_platform?: string;
  inquiry_time?: string;
  customer_name?: string;
  contact_person?: string;
  region?: string;
  contact?: string;
  product_title?: string;
  quantity?: string;
  missing_info?: string;
  intent_level?: string;
  suggested_reply?: string;
  customer_id: string;
  status: string;
};

type Customer = {
  id: string;
  customer_name?: string;
  contact_person?: string;
  region?: string;
  contact?: string;
  source_platform?: string;
  lead_count: number;
  pending_count: number;
  latest_inquiry_time?: string;
  customer_status?: string;
  key_reason?: string;
  summary?: string;
};

type ProductTask = {
  id: string;
  product_name?: string;
  product_category?: string;
  prompt?: string;
  main_image_ratio?: string;
  main_image_status?: string;
  detail_page_status?: string;
  copy_status?: string;
  error_message?: string | null;
  created_at: string;
  updated_at: string;
  main_image_url?: string;
  main_image_asset?: {
    id: string;
    path: string;
    asset_type: string;
    created_at: string;
  } | null;
};

type NavigationItem = { id: ViewId; label: string; icon: React.ComponentType<{ size?: number }> };
type NavigationGroupId = "overview" | "automation" | "rag" | "system" | "business" | "users";
type NavigationGroup = {
  id: NavigationGroupId;
  label: string;
  icon: React.ComponentType<{ size?: number }>;
  items: NavigationItem[];
};

type AuthUser = {
  authenticated: boolean;
  id: string;
  username: string;
  role: "admin" | "user";
};

const navigationGroups: NavigationGroup[] = [
  {
    id: "overview",
    label: "概览",
    icon: LayoutDashboard,
    items: [{ id: "dashboard", label: "运营总览", icon: LayoutDashboard }]
  },
  {
    id: "automation",
    label: "自动化",
    icon: Workflow,
    items: [
      { id: "intake", label: "飞书自动化", icon: Activity },
      { id: "workflows", label: "工作流目录", icon: Workflow },
      { id: "runs", label: "运行记录", icon: Workflow }
    ]
  },
  {
    id: "rag",
    label: "RAG 知识库",
    icon: BookOpen,
    items: [
      { id: "knowledge", label: "知识库", icon: BookOpen },
      { id: "chat", label: "知识库问答", icon: MessageSquare }
    ]
  },
  {
    id: "system",
    label: "系统管理",
    icon: Settings,
    items: [
      { id: "modules", label: "功能模块", icon: Plug },
      { id: "mcp", label: "MCP 管理", icon: Server },
      { id: "configs", label: "配置中心", icon: Settings }
    ]
  },
  {
    id: "business",
    label: "业务测试",
    icon: Search,
    items: [
      { id: "xhsReport", label: "小红书洞察", icon: Search },
      { id: "mainImage", label: "商品图片生成", icon: ImageIcon },
      { id: "upload", label: "CSV 线索处理", icon: Upload },
      { id: "data", label: "业务数据", icon: Database }
    ]
  },
  {
    id: "users",
    label: "用户管理",
    icon: Users,
    items: [{ id: "users", label: "用户管理", icon: Users }]
  }
];

const navigation = navigationGroups.flatMap((group) => group.items);
const viewIds = new Set<ViewId>(navigation.map((item) => item.id));

function initialView(): ViewId {
  if (typeof window === "undefined") return "dashboard";
  const value = new URLSearchParams(window.location.search).get("view") as ViewId | null;
  return value && viewIds.has(value) ? value : "dashboard";
}

export default function ConsolePage() {
  const [view, setView] = useState<ViewId>("dashboard");
  const [expandedGroup, setExpandedGroup] = useState<NavigationGroupId | null>(null);
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [modules, setModules] = useState<Module[]>([]);
  const [capabilities, setCapabilities] = useState<Capability[]>([]);
  const [tools, setTools] = useState<ToolManifest[]>([]);
  const [mcpServers, setMcpServers] = useState<McpServer[]>([]);
  const [mcpMappings, setMcpMappings] = useState<McpMapping[]>([]);
  const [mcpLogs, setMcpLogs] = useState<McpCallLog[]>([]);
  const [productTasks, setProductTasks] = useState<ProductTask[]>([]);
  const [workflows, setWorkflows] = useState<WorkflowDefinition[]>([]);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [logs, setLogs] = useState<TaskLog[]>([]);
  const [uploadHistory, setUploadHistory] = useState<UploadHistory[]>([]);
  const [feishuBases, setFeishuBases] = useState<FeishuBase[]>([]);
  const [feishuTables, setFeishuTables] = useState<FeishuTableConfig[]>([]);
  const [intakeListeners, setIntakeListeners] = useState<IntakeListener[]>([]);
  const [intakeRuns, setIntakeRuns] = useState<IntakeRun[]>([]);
  const [taskQueue, setTaskQueue] = useState<QueueTask[]>([]);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");

  const refreshAll = async (targetView: ViewId = view) => {
    setLoading(true);
    const failures: string[] = [];
    const load = async <T,>(path: string, set: (data: T) => void) => {
      try { set(await api<T>(path)); }
      catch (error) { failures.push(`${path}: ${error instanceof Error ? error.message : "加载失败"}`); }
    };
    const jobs: Promise<void>[] = [];
    if (["dashboard"].includes(targetView)) jobs.push(load<Dashboard>("/api/dashboard", setDashboard));
    if (["modules", "configs"].includes(targetView)) jobs.push(load<Module[]>("/api/modules", setModules));
    if (["modules"].includes(targetView)) jobs.push(load<Capability[]>("/api/capabilities", setCapabilities));
    if (["modules"].includes(targetView)) jobs.push(load<ToolManifest[]>("/api/tools", setTools));
    if (["mcp"].includes(targetView)) jobs.push(load<McpServer[]>("/api/mcp/servers", setMcpServers));
    if (["mcp"].includes(targetView)) jobs.push(load<McpMapping[]>("/api/mcp/mappings", setMcpMappings));
    if (["mcp"].includes(targetView)) jobs.push(load<McpCallLog[]>("/api/mcp/call-logs", setMcpLogs));
    if (["mainImage"].includes(targetView)) jobs.push(load<ProductTask[]>("/api/product-tasks", setProductTasks));
    if (["workflows"].includes(targetView)) jobs.push(load<WorkflowDefinition[]>("/api/workflows", setWorkflows));
    if (["runs", "xhsReport"].includes(targetView)) jobs.push(load<WorkflowRun[]>("/api/workflow-runs", setRuns));
    if (["runs", "xhsReport"].includes(targetView)) jobs.push(load<TaskLog[]>("/api/task-logs", setLogs));
    if (["runs"].includes(targetView)) jobs.push(load<UploadHistory[]>("/api/upload-history", setUploadHistory));
    if (["intake"].includes(targetView)) jobs.push(load<FeishuBase[]>("/api/feishu/bases", setFeishuBases));
    if (["intake"].includes(targetView)) jobs.push(load<FeishuTableConfig[]>("/api/feishu/tables", setFeishuTables));
    if (["intake"].includes(targetView)) jobs.push(load<IntakeListener[]>("/api/intake/listeners", setIntakeListeners));
    if (["runs"].includes(targetView)) jobs.push(load<IntakeRun[]>("/api/intake/runs", setIntakeRuns));
    if (["runs"].includes(targetView)) jobs.push(load<QueueTask[]>("/api/task-queue", setTaskQueue));
    if (["data"].includes(targetView)) jobs.push(load<Lead[]>("/api/leads", setLeads));
    if (["data"].includes(targetView)) jobs.push(load<Customer[]>("/api/customers", setCustomers));
    await Promise.allSettled(jobs);
    if (failures.length) setNotice(failures.join("；"));
    setLoading(false);
  };

  useEffect(() => {
    const initialize = async () => {
      try {
        const user = await api<AuthUser>("/api/auth/me");
        if (user.role !== "admin") {
          window.location.replace("/chat");
          return;
        }
        const requestedView = initialView();
        const activeGroup = navigationGroups.find((group) => group.items.length > 1 && group.items.some((item) => item.id === requestedView));
        setAuthUser(user);
        setView(requestedView);
        setExpandedGroup(activeGroup?.id ?? null);
        setLoading(false);
      } catch (error) {
        setNotice(error instanceof Error ? error.message : "登录状态加载失败");
        setLoading(false);
      }
    };
    void initialize();
  }, []);

  useEffect(() => {
    if (authUser) void refreshAll(view);
  }, [view, authUser?.id]);

  const currentTitle = navigation.find((item) => item.id === view)?.label ?? "仪表盘";

  const logout = async () => {
    await api("/api/auth/logout", { method: "POST" }).catch(() => null);
    window.location.assign("/login");
  };

  return (
    <main className="shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><Sparkles size={18} /></div>
          <div>
            <strong>Plan AI</strong>
            <span>Admin Console</span>
          </div>
        </div>
        <nav className="nav-list">
          {navigationGroups.map((group) => {
            if (group.items.length === 1) {
              const item = group.items[0];
              const Icon = item.icon;
              return (
                <button
                  key={group.id}
                  className={view === item.id ? "nav-item nav-overview active" : "nav-item nav-overview"}
                  onClick={() => {
                    setView(item.id);
                    setExpandedGroup(null);
                  }}
                >
                  <Icon size={18} />
                  <span>{item.label}</span>
                </button>
              );
            }

            const GroupIcon = group.icon;
            const isOpen = expandedGroup === group.id;
            const containsActiveView = group.items.some((item) => item.id === view);
            return (
              <div className="nav-section" key={group.id}>
                <button
                  className={`nav-group-trigger${isOpen ? " open" : ""}${containsActiveView ? " current" : ""}`}
                  onClick={() => setExpandedGroup(isOpen ? null : group.id)}
                  aria-expanded={isOpen}
                  aria-controls={`nav-group-${group.id}`}
                >
                  <GroupIcon size={18} />
                  <span>{group.label}</span>
                  <ChevronDown className="nav-chevron" size={16} />
                </button>
                <div
                  className={isOpen ? "nav-submenu open" : "nav-submenu"}
                  id={`nav-group-${group.id}`}
                  aria-hidden={!isOpen}
                >
                  <div className="nav-submenu-inner">
                    {group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.id}
                    className={view === item.id ? "nav-item active" : "nav-item"}
                    onClick={() => setView(item.id)}
                    tabIndex={isOpen ? 0 : -1}
                  >
                    <Icon size={17} />
                    <span>{item.label}</span>
                  </button>
                );
                    })}
                  </div>
                </div>
              </div>
            );
          })}
        </nav>
        <div className="sidebar-account-links">
          <a href="/chat"><MessageSquare size={17} /><span>用户端问答</span></a>
        </div>
      </aside>

      <section className="workspace">
        <header className="topbar">
          <h1>{currentTitle}</h1>
          <div className="topbar-actions">
            {view !== "users" ? (
              <button className="button secondary" onClick={() => refreshAll()} disabled={loading}>
                {loading ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
                刷新
              </button>
            ) : null}
            <div className="user-profile">
              <div className="user-profile-copy">
                <strong>{authUser?.username || "管理员"}</strong>
                <span>Administrator</span>
              </div>
              <div className="avatar">{(authUser?.username || "管").slice(0, 1).toUpperCase()}</div>
            </div>
            <button className="icon-button" onClick={logout} title="退出登录"><LogOut size={16} /></button>
          </div>
        </header>

        <div className="workspace-body">
          {notice ? (
            <div className="notice">
              <AlertTriangle size={16} />
              <span>{notice}</span>
              <button onClick={() => setNotice("")}>关闭</button>
            </div>
          ) : null}

          <div className="view-stage" key={view}>
            {view === "dashboard" && <DashboardView dashboard={dashboard} />}
            {view === "users" && <UserManagementView />}
            {view === "modules" && (
              <ModulesView modules={modules} capabilities={capabilities} tools={tools} busy={busy} setBusy={setBusy} refreshAll={refreshAll} setNotice={setNotice} />
            )}
            {view === "mcp" && (
              <McpView
                servers={mcpServers}
                mappings={mcpMappings}
                logs={mcpLogs}
                busy={busy}
                setBusy={setBusy}
                setNotice={setNotice}
                refreshAll={refreshAll}
              />
            )}
            {view === "mainImage" && (
              <MainImageView
                tasks={productTasks}
                busy={busy}
                setBusy={setBusy}
                setNotice={setNotice}
                refreshAll={refreshAll}
                readOnly={false}
              />
            )}
            {view === "xhsReport" && (
              <XhsWeeklyReportView
                runs={runs}
                logs={logs}
                busy={busy}
                setBusy={setBusy}
                setNotice={setNotice}
                refreshAll={refreshAll}
                readOnly={false}
              />
            )}
            {view === "knowledge" && <KnowledgeView setNotice={setNotice} readOnly={false} />}
            {view === "chat" && <ChatView setNotice={setNotice} readOnly={false} />}
            {view === "configs" && <ConfigView modules={modules} setNotice={setNotice} refreshAll={refreshAll} />}
            {view === "upload" && <UploadView setNotice={setNotice} setBusy={setBusy} busy={busy} refreshAll={refreshAll} readOnly={false} />}
            {view === "intake" && (
              <IntakeListenerView
                bases={feishuBases}
                tables={feishuTables}
                listeners={intakeListeners}
                setNotice={setNotice}
                setBusy={setBusy}
                busy={busy}
                refreshAll={refreshAll}
              />
            )}
            {view === "workflows" && <WorkflowCatalogView workflows={workflows} />}
            {view === "runs" && (
              <RunsView
                runs={runs}
                logs={logs}
                uploadHistory={uploadHistory}
                intakeRuns={intakeRuns}
                queue={taskQueue}
              />
            )}
            {view === "data" && <DataView leads={leads} customers={customers} />}
          </div>
        </div>
      </section>
    </main>
  );
}
