"use client";

import {
  CircleUserRound,
  Calculator,
  Bot,
  Boxes,
  Activity,
  ArrowRight,
  ArrowRightLeft,
  Menu,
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
  ShoppingBag,
  Upload,
  Users,
  Workflow
} from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { MigrationView } from "../views/MigrationView";
import { DataView } from "../views/DataView";
import { ChatView } from "../views/ChatView";
import { ConfigView } from "../views/ConfigView";
import { SupportView } from "../views/SupportView";
import TradeInbox from "../trade-inbox/TradeInbox";
import { AcquisitionView } from "../views/AcquisitionView";
import { PersonalShopView } from "../views/PersonalShopView";
import { CommerceView } from "../views/CommerceView";
import "../views/workbench.css";
import { DashboardView } from "../views/DashboardView";
import { IntakeListenerView } from "../views/IntakeListenerView";
import { KnowledgeView } from "../views/KnowledgeView";
import { MainImageView } from "../views/MainImageView";
import { McpView } from "../views/McpView";
import { ModulesView } from "../views/ModulesView";
import { RunsView, WorkflowCatalogView } from "../views/RunsView";
import { UploadView } from "../views/UploadView";
import { AccountView } from "../views/AccountView";
import { FinanceWorkspace } from "../views/FinanceWorkspace";
import { AgentCenter } from "../views/AgentCenter";
import { Products } from "../views/Products";
import { UserManagementView } from "../views/UserManagementView";
import { XhsWeeklyReportView } from "../views/XhsWeeklyReportView";
import { api } from "../lib/api";

type ViewId = "products" | "agents" | "account" | "finance" | "migration" | "acquisition" | "personalShop" | "support" | "tradeInbox" | "dashboard" | "commerce" | "modules" | "mcp" | "mainImage" | "xhsReport" | "knowledge" | "chat" | "configs" | "upload" | "intake" | "workflows" | "runs" | "data" | "users";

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
  reportDate: string;
  waitingSupport: number;
  timedRuns: number;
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
type NavigationGroupId = "agents" | "account" | "finance" | "overview" | "automation" | "rag" | "system" | "business" | "users";
type NavigationGroup = {
  id: NavigationGroupId;
  label: string;
  icon: React.ComponentType<{ size?: number }>;
  items: NavigationItem[];
};

type AuthUser = {
  access?: Record<string,string>;
  department: "commerce" | "finance" | "hr" | "";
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
    items: [{ id: "dashboard", label: "工作台首页", icon: LayoutDashboard }]
  },
  {
    id: "business",
    label: "电商业务",
    icon: ShoppingBag,
    items: [
      { id: "products", label: "产品中心", icon: Boxes },
      { id: "acquisition", label: "内容获客", icon: Activity },
      { id: "personalShop", label: "个人店试款", icon: ShoppingBag },
      { id: "migration", label: "一键搬家", icon: ArrowRightLeft },
      { id: "tradeInbox", label: "AI 智能客服", icon: MessageSquare },
      { id: "support", label: "模拟店铺接待", icon: MessageSquare },
      { id: "commerce", label: "电商运营", icon: ShoppingBag },
      { id: "xhsReport", label: "小红书洞察", icon: Search },
      { id: "mainImage", label: "商品图片生成", icon: ImageIcon },
      { id: "upload", label: "CSV 线索处理", icon: Upload },
      { id: "data", label: "业务数据", icon: Database }
    ]
  },
  {
    id: "finance", label: "财务工具", icon: Calculator,
    items: [{id:"finance",label:"财务工具",icon:Calculator}]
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
    label: "知识与问答",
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
    id: "users",
    label: "用户管理",
    icon: Users,
    items: [{ id: "users", label: "用户管理", icon: Users }]
  },
  {
    id: "agents", label: "智能体与授权", icon: Bot,
    items: [{id:"agents",label:"智能体与授权",icon:Bot}]
  },
  {
    id: "account", label: "账号信息", icon: CircleUserRound,
    items: [{id:"account",label:"账号信息",icon:CircleUserRound}]
  }
];

const navigation = navigationGroups.flatMap((group) => group.items);
const viewIds = new Set<ViewId>(navigation.map((item) => item.id));
const retained = new Set<ViewId>(["account","products","finance","commerce","migration","support"]);

function initialView(): ViewId {
  if (typeof window === "undefined") return "dashboard";
  const value = new URLSearchParams(window.location.search).get("view") as ViewId | null;
  if ((value === "personalShop" || value === "acquisition") && value === process.env.NEXT_PUBLIC_LEGACY_PREVIEW) return value;

  return value && viewIds.has(value) ? value : "dashboard";
}

function groupsFor(user: AuthUser) {
  if (user.role === "admin") return navigationGroups;
  const id = { commerce:"business", finance:"finance", hr:"users", "":"" }[user.department];
  return navigationGroups.filter(group => group.id === id || group.id === "account")
    .map(g=>({...g,items:g.items.filter(t=>t.id==="account"||user.access?.[t.id])
      .map(t=>({...t,label:user.access?.[t.id]||t.label}))})).filter(g=>g.items.length);
}

export default function ConsolePage() {
  const [view, setView] = useState<ViewId>("dashboard");
  const [personalShopDirty, setPersonalShopDirty] = useState(false);
  const [acquisitionDirty, setAcquisitionDirty] = useState(false);
  const [pendingShopView, setPendingShopView] = useState<ViewId | null>(null);
  const [mobileNav, setMobileNav] = useState(false);
  const [supportFilter, setSupportFilter] = useState<"all" | "waiting">("all");
  const refreshSequence = useRef(0);
  const currentView = useRef(view);
  currentView.current = view;
  const changeView = (next: ViewId, waitingOnly = false) => {
    if (authUser && !groupsFor(authUser).some(g=>g.items.some(i=>i.id===next))) return;
    setMobileNav(false);
    if (next === "support") setSupportFilter(waitingOnly ? "waiting" : "all");
    if (next !== view && ((view === "personalShop" && personalShopDirty) || (view === "acquisition" && acquisitionDirty))) { setPendingShopView(next); return; }
    if (next !== view) {
      refreshSequence.current++;
      setNotice("");
    }
    setView(next);
  };
  const [expandedGroup, setExpandedGroup] = useState<NavigationGroupId | null>(null);
  const recorded = useRef("");
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [warm, setWarm] = useState<ViewId[]>([]);
  const permittedViews = authUser ? groupsFor(authUser).flatMap(g=>g.items.map(i=>i.id)) : [];
  const keep = (id:ViewId) => permittedViews.includes(id) && (view === id || warm.includes(id));
  const prepare = (id: ViewId) => {
    if (!retained.has(id) || !permittedViews.includes(id)) return;
    setWarm(old => old.includes(id) ? old : [...old, id]);
  };
  useEffect(() => {
    if (!authUser) return;
    prepare(view);
    const timer = window.setTimeout(() => {
      prepare("products");
      prepare("finance");
    }, 450);
    return () => window.clearTimeout(timer);
  }, [authUser, view]);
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
  const [commerceRefreshVersion, setCommerceRefreshVersion] = useState(0);

  const refreshAll = async (targetView: ViewId = view) => {
    if (targetView !== currentView.current) return;
    const sequence = ++refreshSequence.current;
    if (["migration", "commerce", "personalShop", "acquisition"].includes(targetView)) setCommerceRefreshVersion(value => value + 1);
    setLoading(true);
    const failures: string[] = [];
    const load = async <T,>(path: string, set: (data: T) => void) => {
      try {
        const result = await api<T>(path);
        if (sequence === refreshSequence.current) set(result);
      }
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
    if (authUser?.role === "admin" && ["runs", "xhsReport"].includes(targetView)) jobs.push(load<WorkflowRun[]>("/api/workflow-runs", setRuns));
    if (authUser?.role === "admin" && ["runs", "xhsReport"].includes(targetView)) jobs.push(load<TaskLog[]>("/api/task-logs", setLogs));
    if (["runs"].includes(targetView)) jobs.push(load<UploadHistory[]>("/api/upload-history", setUploadHistory));
    if (["intake"].includes(targetView)) jobs.push(load<FeishuBase[]>("/api/feishu/bases", setFeishuBases));
    if (["intake"].includes(targetView)) jobs.push(load<FeishuTableConfig[]>("/api/feishu/tables", setFeishuTables));
    if (["intake"].includes(targetView)) jobs.push(load<IntakeListener[]>("/api/intake/listeners", setIntakeListeners));
    if (["runs"].includes(targetView)) jobs.push(load<IntakeRun[]>("/api/intake/runs", setIntakeRuns));
    if (["runs"].includes(targetView)) jobs.push(load<QueueTask[]>("/api/task-queue", setTaskQueue));
    if (["data"].includes(targetView)) jobs.push(load<Lead[]>("/api/leads", setLeads));
    if (["data"].includes(targetView)) jobs.push(load<Customer[]>("/api/customers", setCustomers));
    await Promise.allSettled(jobs);
    if (sequence !== refreshSequence.current || targetView !== currentView.current) return;
    if (failures.length) setNotice(failures.join("；"));
    setLoading(false);
  };

  useEffect(() => {
    const initialize = async () => {
      try {
        const [user,access] = await Promise.all([api<AuthUser>("/api/auth/me"),api<Record<string,string>>("/api/auth/capabilities")]);
        if (user.role !== "admin" && !user.department) {
          window.location.replace("/chat");
          return;
        }
        user.access = access;
        const views = groupsFor(user).flatMap(group => group.items.map(item=>item.id));
        const requestedView = views.includes(initialView()) ? initialView() :
          user.department === "commerce" && views.includes("commerce") ? "commerce" : views[0];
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
    if (!authUser) return;
    setNotice("");
    void refreshAll(view);
    const token = authUser.id + ":" + view;
    if (recorded.current === token) return;
    recorded.current = token;
    if (view !== "dashboard" && view !== "account") {
      void api("/api/auth/account/open/" + view, { method:"POST" }).catch(() => undefined);
    }
  }, [view, authUser?.id]);

  const currentTitle = navigation.find((item) => item.id === view)?.label ?? "仪表盘";

  const logout = async () => {
    setAuthUser(null);
    setWarm([]);
    await api("/api/auth/logout", { method: "POST" }).catch(() => null);
    window.location.assign("/login");
  };

  useEffect(() => {
    if (!authUser) return;
    let checking=false, disposed=false;
    const check = async () => {
      if (document.hidden || checking) return;
      checking=true;
      try {
        const [me,next]=await Promise.all([api<AuthUser>("/api/auth/me"),api<Record<string,string>>("/api/auth/capabilities")]);
        if (!disposed && (me.id !== authUser.id || me.department !== authUser.department ||
            me.role !== authUser.role || JSON.stringify(next)!==JSON.stringify(authUser.access))) {
          setAuthUser(null);
          setWarm([]);
          window.location.reload();
        }
      } catch { if(!disposed) setNotice("暂时无法更新权限，请检查网络。"); }
      finally { checking=false; }
    };
    const timer=window.setInterval(check,30000);
    document.addEventListener("visibilitychange",check);
    window.addEventListener("pageshow",check);
    return () => {
      disposed=true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange",check);
      window.removeEventListener("pageshow",check);
    };
  }, [authUser]);
  if (!authUser) return <main style={{padding:32}}>{notice || "正在加载工作台…"}{notice&&<button className="button secondary" onClick={()=>location.reload()}>重新加载</button>}</main>;
  const roleLabel = authUser.role === "admin" ? "管理员" : {commerce:"电商部",finance:"财务部",hr:"人事部","":"员工"}[authUser.department];
  return (
    <main className="shell plan-console">
      {pendingShopView && <div className="ps-leave-overlay"><section role="alertdialog" aria-modal="true" aria-labelledby="ps-leave-title" className="ps-leave-dialog"><h2 id="ps-leave-title">还有未保存的填写内容</h2><p>离开{view === "acquisition" ? "内容获客" : "个人店试款"}会丢失未保存的内容；已经提交的任务会继续执行。</p><div><button autoFocus className="ps-button ps-primary" onClick={() => setPendingShopView(null)}>留下继续填写</button><button className="ps-button" onClick={() => { setView(pendingShopView); setPendingShopView(null); }}>放弃填写并离开</button></div></section></div>}
      <aside className="sidebar">
        <div className="sidebar-intro">
          <div className="brand">
            <div className="brand-mark"><Sparkles size={18} /></div>
            <div>
              <strong>Plan AI</strong>
              <span>{roleLabel}工作台</span>
            </div>
          </div>
          <button className="nav-mobile-toggle" aria-label="功能导航" aria-controls="console-nav" aria-expanded={mobileNav} onClick={() => setMobileNav(!mobileNav)}><Menu size={20} /></button>
          <a className="chat-launch" href="/chat">
            <span className="chat-launch-icon" aria-hidden="true"><MessageSquare size={18} /></span>
            <span>{authUser.department?"部门智能助手":"用户端问答"}</span>
            <ArrowRight className="chat-launch-arrow" size={16} aria-hidden="true" />
          </a>
        </div>
        <nav id="console-nav" aria-label="后台功能" className={`nav-list${mobileNav ? " mobile-open" : ""}`}>
          {groupsFor(authUser).map((group) => {
            if (group.items.length === 1) {
              const item = group.items[0];
              const Icon = item.icon;
              return (
                <button
                  key={group.id}
                  onPointerEnter={()=>prepare(item.id)} onFocus={()=>prepare(item.id)}
                  className={view === item.id ? "nav-item nav-overview active" : "nav-item nav-overview"}
                  onClick={() => {
                    changeView(item.id);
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
                    onPointerEnter={()=>prepare(item.id)} onFocus={()=>prepare(item.id)}
                    className={view === item.id ? "nav-item active" : "nav-item"}
                    onClick={() => changeView(item.id)}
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
      </aside>

      <section className="workspace">
        <header className="topbar">
          <h1>{currentTitle}</h1>
          <div className="topbar-actions">
            {view !== "users" && view !== "finance" && view !== "account" && view !== "agents" ? (
              <button className="button secondary" onClick={() => refreshAll()} disabled={loading}>
                {loading ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
                刷新
              </button>
            ) : null}
            <div className="user-profile">
              <div className="user-profile-copy">
                <strong>{authUser?.username || "管理员"}</strong>
                <span>{roleLabel}</span>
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

          <div key={authUser.id} className="view-stage">
            {keep("account") && <div hidden={view!=="account"}><AccountView active={view==="account"} open={key => {
              if (key === "assistant") { window.location.assign("/chat"); return; }
              const group = groupsFor(authUser).find(g => g.items.some(item => item.id === key));
              if (group) {
                setExpandedGroup(group.items.length > 1 ? group.id : null);
                changeView(key as ViewId);
              }
            }}/></div>}
            {keep("finance") && <div hidden={view!=="finance"}><FinanceWorkspace/></div>}
            {keep("products") && <div hidden={view!=="products"}><Products active={view==="products"} employee={authUser.role!=="admin"}/></div>}
            {view === "agents" && <AgentCenter/>}
            {keep("migration") && <div hidden={view!=="migration"}><MigrationView visible={view==="migration"} refreshVersion={commerceRefreshVersion} /></div>}
            {view === "personalShop" && <PersonalShopView onDirtyChange={setPersonalShopDirty} refreshVersion={commerceRefreshVersion} />}
            {view === "acquisition" && <AcquisitionView onDirtyChange={setAcquisitionDirty} refreshVersion={commerceRefreshVersion} />}
            {keep("support") && <div hidden={view!=="support"}><SupportView visible={view==="support"} initialFilter={supportFilter} /></div>}
            {view === "tradeInbox" && <TradeInbox embedded />}
            {view === "dashboard" && <DashboardView dashboard={dashboard} loading={loading} onOpen={(target, waitingOnly) => {
              changeView(target, waitingOnly);
              setExpandedGroup(navigationGroups.find(group => group.items.some(item => item.id === target))?.id ?? null);
            }} />}
            {keep("commerce") && <div hidden={view!=="commerce"}><CommerceView visible={view==="commerce"} canConnect={authUser.role === "admin"} setNotice={setNotice} refreshVersion={commerceRefreshVersion} /></div>}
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
              <XhsWeeklyReportView canConfigure={authUser.role === "admin"}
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
                admin={authUser?.role==="admin"}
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
