"use client";

import {
  PanelRight,
  ListChecks,
  Building2,
  CircleUserRound,
  Calculator,
  Bot,
  Boxes,
  Activity,
  ArrowRight,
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
import dynamic from "next/dynamic";
import { ToolBoundary } from "./ToolBoundary";

import "../views/workbench.css";
import "../chat/secretary.css";
import "../admin/sky.css";
import "../admin/interior.css";
import {useSecretary} from "../chat/useSecretary";
const Secretary = dynamic(()=>import("../chat/ChatPage"));
import { DashboardView } from "../views/DashboardView";
import { Work } from "../views/Work";
import { OrganizationView, roleTitles, type Directory } from "../views/OrganizationView";
import { api, initialAccess } from "../lib/api";
import { Products, type ProductList } from "../views/Products";

const ConfigView = dynamic(() => import("../views/ConfigView").then(m => m.ConfigView));
const KnowledgeView = dynamic(() => import("../views/KnowledgeView").then(m => m.KnowledgeView));
const McpView = dynamic(() => import("../views/McpView").then(m => m.McpView));
const ModulesView = dynamic(() => import("../views/ModulesView").then(m => m.ModulesView));
const RunsView = dynamic(() => import("../views/RunsView").then(m => m.RunsView));
const WorkflowCatalogView = dynamic(() => import("../views/RunsView").then(m => m.WorkflowCatalogView));
const AccountView = dynamic(() => import("../views/AccountView").then(m => m.AccountView));
const UserManagementView = dynamic(() => import("../views/UserManagementView").then(m => m.UserManagementView));

const DataView = dynamic(() => import("../views/DataView").then(m => m.DataView));
const IntakeListenerView = dynamic(() => import("../views/IntakeListenerView").then(m => m.IntakeListenerView));
const MainImageView = dynamic(() => import("../views/MainImageView").then(m => m.MainImageView));
const UploadView = dynamic(() => import("../views/UploadView").then(m => m.UploadView));
const FinanceWorkspace = dynamic(() => import("../views/FinanceWorkspace").then(m => m.FinanceWorkspace));
const AgentCenter = dynamic(() => import("../views/AgentCenter").then(m => m.AgentCenter));
const XhsWeeklyReportView = dynamic(() => import("../views/XhsWeeklyReportView").then(m => m.XhsWeeklyReportView));

type ViewId = "work" | "organization" | "products" | "agents" | "account" | "finance" | "dashboard" | "modules" | "mcp" | "mainImage" | "xhsReport" | "knowledge" | "configs" | "upload" | "intake" | "workflows" | "runs" | "data" | "users";

import type { Module, Capability, ToolManifest, McpServer, McpMapping, McpCallLog, Dashboard, WorkflowRun, WorkflowDefinition, TaskLog, UploadHistory, FeishuBase, FeishuTableConfig, IntakeListener, IntakeRun, QueueTask, Lead, Customer, ProductTask } from "../lib/contracts";

type NavigationItem = { id: ViewId; label: string; icon: React.ComponentType<{ size?: number }> };
type NavigationGroupId = "work" | "organization" | "agents" | "account" | "finance" | "overview" | "automation" | "knowledge" | "intake" | "system" | "business" | "users";
type NavigationGroup = {
  id: NavigationGroupId;
  label: string;
  icon: React.ComponentType<{ size?: number }>;
  items: NavigationItem[];
};

type AuthUser = {
  orgRole: keyof typeof roleTitles;
  unitId: string;
  unitName: string;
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
    id: "work", label: "任务中心", icon: ListChecks,
    items: [{id:"work", label:"任务中心", icon:ListChecks}]
  },
  {
    id: "business",
    label: "电商业务",
    icon: ShoppingBag,
    items: [
      { id: "products", label: "产品中心", icon: Boxes },
      { id: "xhsReport", label: "市场调研报告", icon: Search },
      { id: "mainImage", label: "主图详情页", icon: ImageIcon },
      { id: "upload", label: "数据清洗", icon: Upload },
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
      { id: "workflows", label: "工作流目录", icon: Workflow },
      { id: "runs", label: "运行记录", icon: Workflow }
    ]
  },
  {
    id: "intake", label: "飞书多维表格", icon: Activity,
    items: [{ id: "intake", label: "飞书多维表格", icon: Activity }]
  },
  {
    id: "knowledge", label: "知识库", icon: BookOpen,
    items: [{ id: "knowledge", label: "知识库", icon: BookOpen }]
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
    id: "organization", label: "组织管理", icon: Building2,
    items: [{id:"organization", label:"组织管理", icon:Building2}]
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
const retained = new Set<ViewId>(["account","products","finance"]);

function initialView(): ViewId {
  if (typeof window === "undefined") return "dashboard";
  const params = new URLSearchParams(window.location.search);
  const value = params.get(params.get("view")==="assistant"?"from":"view") as ViewId | null;

  return value && viewIds.has(value) ? value : "dashboard";
}

function groupsFor(user: AuthUser) {
  const access = user.access ?? {};
  return navigationGroups.map(group => ({
    ...group,
    items: group.items
      .filter(item => item.id === "account" || item.id === "work" || item.id === "dashboard" ||
        (item.id === "organization" && (user.role === "admin" || ["owner","manager"].includes(user.orgRole))) || access[item.id])
      .map(item => ({ ...item, label: item.id==="organization" && user.orgRole==="manager" ? "我的部门" : access[item.id] || item.label }))
  })).filter(group => group.items.length);
}

type Initial = {user:AuthUser; access:Record<string,string>; data?:ProductList; view:string; dashboard?:Dashboard};

function startView(user:AuthUser, access:Record<string,string>, requested:string) {
  const account = {...user, access};
  const groups = groupsFor(account);
  const views = groups.flatMap(group => group.items.map(item => item.id));
  const view = views.find(id => id === requested) ?? views[0];
  const group = groups.find(g => g.items.length > 1 && g.items.some(item => item.id === view));
  return {account, view, group:group?.id ?? null};
}

export default function ConsolePage({initial}:{initial?:Initial}) {
  const [start] = useState(() => {
    if (!initial || initial.view==="assistant") return;
    const page = startView(initial.user, initial.access, initial.view);
    if (page.view === "dashboard" || page.view === "products") return page;
  });
  const [view, setView] = useState<ViewId>(start?.view ?? "dashboard");
  const productRefresh = useRef<HTMLButtonElement>(null);
  const [mobileNav, setMobileNav] = useState(false);
  const refreshSequence = useRef(0);
  const currentView = useRef(view);
  currentView.current = view;
  const [requestedTask,setRequestedTask]=useState<{id:string}>();
  const changeView = (next: ViewId, taskId?:string) => {
    if (authUser && !groupsFor(authUser).some(g=>g.items.some(i=>i.id===next))) return;
    setMobileNav(false);
    if(secretary.mode==="full" || taskId) secretary.show("hidden",next);
    setRequestedTask(taskId ? {id:taskId} : undefined);
    if(next!==view)secretary.setProduct(undefined);
    if(next==="organization") setUnitFilter("*");
    if (next !== view) {
      const url = new URL(window.location.href);
      url.searchParams.set("view", next);
      window.history.replaceState(null, "", url);
      refreshSequence.current++;
      setNotice("");
    }
    setView(next);
  };
  const [expandedGroup, setExpandedGroup] = useState<NavigationGroupId | null>(start?.group ?? null);
  const recorded = useRef("");
  const [authUser, setAuthUser] = useState<AuthUser | null>(start?.account ?? null);
  const secretary=useSecretary(authUser?.id,view);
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
  }, [authUser, view]);
  const [unitFilter,setUnitFilter] = useState("*");
  const [directory, setDirectory] = useState<Directory | null>(null);
  const [dashboard, setDashboard] = useState<Dashboard | null>(initial?.dashboard ?? null);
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
  const [loading, setLoading] = useState(!start);
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");

  const refreshAll = async (targetView: ViewId = view) => {
    if (targetView !== currentView.current) return;
    const sequence = ++refreshSequence.current;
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
    if (targetView==="organization" || (targetView==="dashboard" && authUser?.role!=="admin")) {
      jobs.push(load<Directory>("/api/auth/organization", setDirectory));
    }
    if (targetView==="dashboard" && authUser?.role==="admin") jobs.push(load<Dashboard>("/api/dashboard?summary=true", setDashboard));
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
    if (authUser?.access?.intake && targetView === "runs") jobs.push(load<IntakeRun[]>("/api/intake/runs", setIntakeRuns));
    if (["runs"].includes(targetView)) jobs.push(load<QueueTask[]>("/api/task-queue", setTaskQueue));
    if (["data"].includes(targetView)) jobs.push(load<Lead[]>("/api/leads", setLeads));
    if (["data"].includes(targetView)) jobs.push(load<Customer[]>("/api/customers", setCustomers));
    await Promise.allSettled(jobs);
    if (sequence !== refreshSequence.current || targetView !== currentView.current) return;
    if (failures.length) setNotice(failures.join("；"));
    setLoading(false);
  };

  useEffect(() => {
    if (start) return;
    const initialize = async () => {
      try {
        const [user,access] = initial ? [initial.user,initial.access] as const : await initialAccess<AuthUser,Record<string,string>>("/api/auth/capabilities");
        const page = startView(user, access, initialView());
        setAuthUser(page.account);
        setView(page.view);
        setExpandedGroup(page.group);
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
    if (recorded.current || !initial?.dashboard || view !== "dashboard") void refreshAll(view);
    const token = authUser.id + ":" + view;
    if (recorded.current === token) return;
    recorded.current = token;
    if (view !== "dashboard" && view !== "work" && view !== "organization" && view !== "account") {
      void api("/api/auth/account/open/" + view, { method:"POST" }).catch(() => undefined);
    }
  }, [view, authUser?.id]);

  const currentTitle = (authUser && groupsFor(authUser).flatMap(group=>group.items).find(item=>item.id===view)?.label) ?? "工作台首页";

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
        const {user:me,access:next}=await api<{user:AuthUser;access:Record<string,string>}>("/api/auth/capabilities?initial=true", {signal:AbortSignal.timeout(30000)});
        if (!disposed && (me.id !== authUser.id || me.department !== authUser.department ||
            me.role !== authUser.role || me.orgRole !== authUser.orgRole || me.unitId !== authUser.unitId ||
            me.unitName !== authUser.unitName || JSON.stringify(next)!==JSON.stringify(authUser.access))) {
          setAuthUser(null);
          setWarm([]);
          window.location.reload();
        }
      } catch { if(!disposed) setNotice("暂时无法更新权限，请检查网络。"); }
      finally { checking=false; }
    };
    const timer=window.setInterval(check,30000);
    document.addEventListener("visibilitychange",check);
    const restore = (event:PageTransitionEvent) => { if (event.persisted) void check(); };
    window.addEventListener("pageshow",restore);
    return () => {
      disposed=true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange",check);
      window.removeEventListener("pageshow",restore);
    };
  }, [authUser]);
  if (!authUser) return <main style={{padding:32}}>{notice || "正在加载工作台…"}{notice&&<button className="button secondary" onClick={()=>location.reload()}>重新加载</button>}</main>;
  const roleLabel = authUser.role === "admin" ? "系统管理员" : roleTitles[authUser.orgRole] || "员工";
  function openFromAssistant(key:string, taskId?:string) {
    if(!authUser)return;
    const group=groupsFor(authUser).find(g=>g.items.some(item=>item.id===key));
    if(!group)return;
    if(secretary.mode==="dock")secretary.show("hidden",key);
    setExpandedGroup(group.items.length>1?group.id:null);
    changeView(key as ViewId,taskId);
  }
  return (
    <main className="shell plan-console" data-secretary={secretary.mode} data-view={view}>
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
          <button className="chat-launch" title="AI 小秘" aria-pressed={secretary.mode==="full"} onClick={()=>{
            setMobileNav(false);
            secretary.show(secretary.mode==="full"?"hidden":"full");
          }}>
            <span className="chat-launch-icon" aria-hidden="true"><MessageSquare size={18} /></span>
            <span>AI 小秘</span>
            {!!secretary.brief?.count && <b className="secretary-count" aria-label={secretary.brief.count+" 项待处理"}>{secretary.brief.count}</b>}
            <ArrowRight className="chat-launch-arrow" size={16} aria-hidden="true" />
          </button>
        </div>
        <nav id="console-nav" aria-label="后台功能" className={`nav-list${mobileNav ? " mobile-open" : ""}`}>
          {groupsFor(authUser).map((group) => {
            if (group.items.length === 1) {
              const item = group.items[0];
              const Icon = item.icon;
              return (
                <button
                  key={group.id} title={item.label}
                  onPointerEnter={()=>prepare(item.id)} onFocus={()=>prepare(item.id)}
                  className={secretary.mode!=="full" && view === item.id ? "nav-item nav-overview active" : "nav-item nav-overview"}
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
            const containsActiveView = secretary.mode!=="full" && group.items.some((item) => item.id === view);
            return (
              <div className="nav-section" key={group.id}>
                <button
                  title={group.label} className={`nav-group-trigger${isOpen ? " open" : ""}${containsActiveView ? " current" : ""}`}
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
                    className={secretary.mode!=="full" && view === item.id ? "nav-item active" : "nav-item"}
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
            <button className="button secondary secretary-toggle" title="侧边打开 AI 小秘" aria-label="侧边打开 AI 小秘" aria-pressed={secretary.mode==="dock"}
              onClick={()=>secretary.show(secretary.mode==="dock"?"hidden":"dock")}><PanelRight size={16}/><span>AI 小秘</span></button>
            {view !== "work" && view !== "users" && view !== "finance" && view !== "account" && view !== "agents" ? (
              <button className="button secondary" onClick={() => view === "products" ? productRefresh.current?.click() : void refreshAll()} disabled={loading}>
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

          <div key={authUser.id} className="view-stage" data-view={view}>
            {keep("account") && <div hidden={view!=="account"}><ToolBoundary><AccountView active={view==="account"} open={key => {
              if (key === "assistant") { secretary.show("full"); return; }
              const group = groupsFor(authUser).find(g => g.items.some(item => item.id === key));
              if (group) {
                setExpandedGroup(group.items.length > 1 ? group.id : null);
                changeView(key as ViewId);
              }
            }}/></ToolBoundary></div>}
            {keep("finance") && <div hidden={view!=="finance"}><ToolBoundary><FinanceWorkspace/></ToolBoundary></div>}
            {keep("products") && <div hidden={view!=="products"}><ToolBoundary><Products ask={product=>{secretary.setProduct(product);secretary.show("dock")}} refreshButton={productRefresh} initial={initial?.data} active={view==="products"} employee={authUser.role!=="admin"}/></ToolBoundary></div>}
            <ToolBoundary key={view}>
            {view === "agents" && <AgentCenter/>}
            {view === "work" && <Work requested={requestedTask}/>}
            {view === "dashboard" && <Work compact go={()=>changeView("work")}/>}
            {(view === "organization" || (view==="dashboard" && authUser.role!=="admin")) &&
              (directory ? <OrganizationView data={directory} home={view==="dashboard"} initialFilter={unitFilter} tools={authUser.access ?? {}}
                saved={next=>setDirectory(old=>old && old.version>next.version ? old : next)}
                open={(key,unit)=>{
                  if(key==="assistant"){secretary.show("full");return;}
                  const group = groupsFor(authUser).find(g=>g.items.some(i=>i.id===key));
                  if(group) {
                    changeView(key as ViewId);
                    if(unit!==undefined) setUnitFilter(unit);
                    setExpandedGroup(group.items.length>1 ? group.id : null);
                  }
                }}/> : loading && <p>正在加载组织信息…</p>)}
            {view === "dashboard" && authUser.role==="admin" && <DashboardView dashboard={dashboard} loading={loading} onOpen={(target) => {
              changeView(target);
              setExpandedGroup(navigationGroups.find(group => group.items.some(item => item.id === target))?.id ?? null);
            }} />}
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
            </ToolBoundary>
          </div>
        </div>
      </section>
      {secretary.alert && (view!=="work" || secretary.mode==="full") && <aside role="status" className="sec-alert">
        <button onClick={()=>{openFromAssistant("work",(secretary.alert!.commission?"run:":"")+secretary.alert!.id);secretary.dismiss()}}>
          <strong>AI 小秘 · {secretary.alert.overdue?"已逾期 · ":secretary.alert.soon?"24 小时内到期 · ":""}{secretary.alert.label}</strong>
          <span>{secretary.alert.title} →</span>
        </button><button aria-label="关闭提醒" onClick={secretary.dismiss}>×</button>
      </aside>}
      {secretary.mounted && <section key={authUser.id} aria-label="AI 小秘" className="secretary-region" hidden={secretary.mode==="hidden"}>
        <ToolBoundary><Secretary mode={secretary.mode} change={secretary.show} page={currentTitle} brief={secretary.brief}
          navigate={openFromAssistant} product={secretary.product} dismissProduct={()=>secretary.setProduct(undefined)}/></ToolBoundary>
      </section>}
    </main>
  );
}
