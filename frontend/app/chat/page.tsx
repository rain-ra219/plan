"use client";

import {
  BookOpen,
  ChevronDown,
  Copy,
  ExternalLink,
  Loader2,
  LogOut,
  Menu,
  MessageSquarePlus,
  MoreHorizontal,
  Search,
  Send,
  Sparkles,
  Trash2,
  UserRound,
  X
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import {ConversationActions} from "./ConversationActions";
import { api } from "../lib/api";
import { refreshAfterChatSuccess } from "../lib/chatNavigation";
import { ChatContent, ToolField, ToolInputForm } from "../components/ChatContent";


type AuthUser = { department?: string; id: string; username: string; role: "admin" | "user"; avatar?: string };
type ChatSession = {
  id: string;
  title: string;
  knowledge_base_name?: string;
  message_count?: number;
  created_at: string;
  updated_at: string;
};
type Source = { filename: string; page: number; text: string; rerank_score?: number; source_type?: string; status?: string; input_fields?: ToolField[] };
type ProductContext = {owner:string;version:number;enterpriseVersion:number;guideVersion:number;code:string;sku:string;pendingImage?:boolean;imageVersion?:number};
type LoadedGuide = {key:string;version:number;title:string;steps:string[]};
type Step = {kind:string;label:string;ms:number};
type ReadTool = {server:string;name:string;label:string;fields:string[]};
type Intent={key:string;name:string;reasons:string[]};
type Choice = {label:string;text:string};
type ChatMessage = {
  choices?:Choice[];
  intent?:Intent[];
  guides?:LoadedGuide[];
  steps?: Step[];
  plain?: boolean;
  id: string;
  role: "user" | "assistant";
  content: string;
  sources: Source[];
  created_at: string;
};
type ChatResponse = { session: ChatSession; user_message: ChatMessage; assistant_message: ChatMessage };
type Agent = {extras?:string[];enterpriseName:string;enterpriseVersion:number;name:string; version:number; cloud:boolean; planning?:boolean; mcp?:ReadTool[]; tools:{key:string;name:string;skill:string;example?:string}[]};
type ChatAccess = {
  agent?:Agent;
  hasKnowledgeBaseAccess: boolean;
  knowledgeBaseCount: number;
  knowledgeBaseNames: string[];
  modelConfigured: boolean;
};

const suggestions = [
  "这套知识库主要包含哪些内容？",
  "请提炼资料中最重要的三条信息",
  "根据现有资料给我一个简明结论"
];

function sessionGroup(value: string): string {
  const date = new Date(value);
  const now = new Date();
  const days = Math.floor((now.getTime() - date.getTime()) / 86_400_000);
  if (days <= 0) return "今天";
  if (days <= 7) return "7 天内";
  if (days <= 30) return "30 天内";
  return "更早";
}

export default function PublicChatPage() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [access, setAccess] = useState<ChatAccess | null>(null);
  const [planning,setPlanning]=useState(false);
  const [cloud,setCloud]=useState(false);
  const [remote,setRemote]=useState<ReadTool>();
  const productContext = useRef<ProductContext | null>(null);
  const [shortcut,setShortcut]=useState<{key:string;name:string}>();
  const agent=access?.agent;
  const [opening,setOpening]=useState(false);
  const [failedSession,setFailedSession]=useState<ChatSession>();
  const canAsk=!opening && !failedSession && (!!agent || !!(access?.hasKnowledgeBaseAccess && access.modelConfigured));
  const [restricted,setRestricted]=useState(false);
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [sessionId, setSessionId] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [content, setContent] = useState("");
  const [pendingQuestion, setPendingQuestion] = useState("");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [notice, setNotice] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const requestVersion = useRef(0);

  type Cursor={before:string; before_id:string};
  const [next,setNext]=useState<Cursor|null>(null);
  const [historyBusy,setHistoryBusy]=useState(false);
  const [historyError,setHistoryError]=useState("");
  const [initError,setInitError]=useState(false);
  const historyVersion=useRef(0);
  const currentSearch=useRef("");
  const restoreKey=user ? "plan:last:"+user.id : "";
  const restored=useRef(false);
  const filteredSessions=sessions;
  const groupedSessions = useMemo(() => {
    const groups = new Map<string, ChatSession[]>();
    filteredSessions.forEach((session) => {
      const key = sessionGroup(session.updated_at);
      groups.set(key, [...(groups.get(key) || []), session]);
    });
    return groups;
  }, [filteredSessions]);

  const loadSessions = async (cursor?:Cursor|null) => {
    const token=++historyVersion.current;
    const params={q:currentSearch.current.trim(),...cursor};
    setHistoryBusy(true);
    setHistoryError("");
    try {
      const data=await api<{items:ChatSession[];next:Cursor|null;restricted?:boolean}>("/api/chat/sessions/search",{method:"POST",body:JSON.stringify(params),signal:AbortSignal.timeout(15000)});
      if(token!==historyVersion.current)return;
      setRestricted(old=>Boolean(data.restricted)||(Boolean(cursor)&&old));
      setSessions(old=>cursor ? [...old,...data.items.filter(item=>!old.some(prev=>prev.id===item.id))] : data.items);
      setNext(data.next);
    } catch {
      if(token===historyVersion.current){
        if(!cursor){setSessions([]);setNext(null)}
        setHistoryError("历史记录暂时无法加载");
      }
    } finally {if(token===historyVersion.current)setHistoryBusy(false)}
  };

  useEffect(()=>{
    if(!user)return;
    currentSearch.current=search;
    setRestricted(false);setSessions([]);setNext(null);setHistoryBusy(true);setHistoryError("");
    const timer=setTimeout(()=>void loadSessions(),search?280:0);
    return ()=>{clearTimeout(timer); historyVersion.current++};
  },[search,user]);

  useEffect(() => {
    let active=true;
    const get=<T,>(path:string)=>api<T>(path,{signal:AbortSignal.timeout(15000)});
    Promise.all([get<AuthUser>("/api/auth/me"), get<ChatAccess>("/api/chat/access")])
      .then(([currentUser, chatAccess]) => {
        if(!active)return;
        setUser(currentUser);
        setAccess(chatAccess);
        const internal=new URLSearchParams(location.search).get("internalSku");
        if(internal&&/^[a-zA-Z0-9._-]{1,48}$/.test(internal))setContent("查内部产品 "+internal);
        const sku=new URLSearchParams(location.search).get("sku");
        if (sku && /^\d{3}-[A-Z0-9]+$/.test(sku)) setContent("请查询虚拟产品 "+sku+" 的规格和注意事项");
      })
      .catch(()=>{if(active)setInitError(true)})
      .finally(()=>{if(active)setLoading(false)});
    return ()=>{active=false};
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [messages, pendingQuestion, sending]);

  useEffect(() => {
    if(!user || !access) return;
    let disposed=false, checking=false;
    const recheck=async()=>{
      if(document.hidden || checking) return;
      checking=true;
      try {
        const [me,next]=await Promise.all([api<AuthUser>("/api/auth/me"),api<ChatAccess>("/api/chat/access")]);
        if(!disposed && (me.id!==user.id || me.department!==user.department || me.role!==user.role ||
            JSON.stringify(next)!==JSON.stringify(access))){
          requestVersion.current++;
          productContext.current=null;
          setMessages([]);
          setAccess(null);
          window.location.reload();
        }
      } catch { if(!disposed) setNotice("未能更新助手授权，请检查连接"); }
      finally {checking=false;}
    };
    document.addEventListener("visibilitychange",recheck);
    window.addEventListener("pageshow",recheck);
    const timer=window.setInterval(recheck,30000);
    return ()=>{
      disposed=true;
      document.removeEventListener("visibilitychange",recheck);
      window.removeEventListener("pageshow",recheck);
      window.clearInterval(timer);
    };
  },[user,access]);

  function remember(id:string){
    if(!restoreKey)return;
    try {if(id)sessionStorage.setItem(restoreKey,id);else sessionStorage.removeItem(restoreKey)}catch{}
  }
  const newChat = () => {
    remember("");
    setFailedSession(undefined);setOpening(false);setNotice("");
    productContext.current=null;
    setRemote(undefined);
    setShortcut(undefined);setCloud(false);setPlanning(false);
    requestVersion.current++;
    setSending(false);
    setSessionId("");
    setMessages([]);
    setContent("");
    setPendingQuestion("");
    setSidebarOpen(false);
  };

  const openSession = async (session: ChatSession) => {
    productContext.current=null;
    setRemote(undefined);
    setShortcut(undefined);setCloud(false);setPlanning(false);
    const version = ++requestVersion.current;
    setSending(false);
    setPendingQuestion("");
    setMessages([]);
    setSessionId("");setOpening(true);setFailedSession(undefined);setNotice("");setContent("");
    try {
      const result = await api<ChatMessage[]>("/api/chat/sessions/"+encodeURIComponent(session.id)+"/messages",{signal:AbortSignal.timeout(15000)});
      if(version!==requestVersion.current)return;
      setSessionId(session.id);setMessages(result);remember(session.id);setSidebarOpen(false);
    } catch (error) {
      if(version!==requestVersion.current)return;
      remember("");setFailedSession(session);
      setNotice(error instanceof Error ? error.message : "对话记录加载失败");
    } finally {if(version===requestVersion.current)setOpening(false)}
  };

  useEffect(()=>{
    if(!restoreKey||restored.current)return;
    restored.current=true;
    if(["sku","internalSku"].some(key=>new URLSearchParams(location.search).has(key)))return;
    let id:string|null=null;
    try{id=sessionStorage.getItem(restoreKey)}catch{}
    if(id)void openSession({id,title:"知识问答",created_at:"",updated_at:""});
  },[restoreKey]);

  const send = async (value = content, toolInputs?: Record<string, unknown>, cancelTool = false) => {
    const question = value.trim();
    if (!question || sending || !canAsk) return;
    let mcp;
    if(remote){
      try{
        const args=JSON.parse(question);
        if(!args || typeof args!=="object" || Array.isArray(args)) throw new Error();
        mcp={server:remote.server,name:remote.name,arguments:args,confirmed:true};
      } catch {
        setNotice("请填写 JSON 对象。无需参数时填写 {}。");
        return;
      }
      if(!window.confirm("将所填参数发送至只读工具 "+remote.label+"，不发送给模型。确认查询？"))return;
    }
    if (agent && (planning || cloud) && !window.confirm(cloud ? "本次将发送问题、相关对话、检索内容和获准工具结果到已配置的模型服务。请确认均为公开或虚拟数据。" : "本次将发送问题、岗位指令与授权技能说明到已配置的模型服务。请确认只包含公开或虚拟内容。")) return;
    if(agent && !cloud && sessionId && !window.confirm("本地技能将开启临时对话，已保存的问答仍可从历史中打开。继续吗？"))return;
    const version = ++requestVersion.current;
    setSending(true);
    setPendingQuestion(question);
    setContent("");
    setNotice("");
    try {
      setShortcut(undefined);
      setPlanning(false);
      if(agent && !cloud){
        const reply=await api<{answer:string;plain?:boolean;choices?:Choice[];intent?:Intent[];tool?:{key:string;name:string};context?:ProductContext;steps:Step[];guides?:LoadedGuide[]}>("/api/chat/agent",{
          method:"POST",body:JSON.stringify({content:mcp?"只读查询":question,planning,context:productContext.current,mcp})
        });
        if(version!==requestVersion.current)return;
        productContext.current=reply.context??null;
        setRemote(undefined);
        const created_at=new Date().toISOString();
        setMessages(old=>[...(sessionId?[]:old),
          {id:"q"+version,role:"user",content:remote?"查询 "+remote.label:question,sources:[],created_at},
          {id:"a"+version,role:"assistant",content:reply.answer,choices:reply.choices,intent:reply.intent,steps:reply.steps,guides:reply.guides,plain:!!remote||reply.plain,sources:[],created_at}]);
        remember("");setSessionId("");setShortcut(reply.tool);return;
      }
      setCloud(false);
      productContext.current=null;
      const result = await api<ChatResponse>("/api/chat/messages", {
        method: "POST",
        body: JSON.stringify({ content: question, sessionId, toolInputs, cancelTool, cloudConsent:cloud })
      });
      if (version !== requestVersion.current) return;
      remember(result.session.id);setSessionId(result.session.id);
      setMessages((current) => [...(sessionId?current:[]), result.user_message, result.assistant_message]);
      await refreshAfterChatSuccess(loadSessions, (message) => {
        if (version === requestVersion.current) setNotice(message);
      });
    } catch (error) {
      if (version !== requestVersion.current) return;
      setNotice(error instanceof TypeError ? "网络中断，请先查看历史确认是否生成，避免重复提交。" : error instanceof Error ? error.message : "回答生成失败");
      setContent(question);
    } finally {
      if (version === requestVersion.current) {
        setPendingQuestion("");
        setSending(false);
      }
    }
  };

  const renameSession = async (session: ChatSession) => {
    const title = window.prompt("修改对话名称", session.title)?.trim();
    if (!title || title === session.title) return;
    try {
      await api(`/api/chat/sessions/${session.id}`, { method: "PUT", body: JSON.stringify({ title }) });
      await loadSessions();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "重命名失败");
    }
  };

  const removeSession = async (session: ChatSession) => {
    if (!window.confirm(`确定删除“${session.title}”吗？`)) return;
    try {
      await api(`/api/chat/sessions/${session.id}`, { method: "DELETE" });
      if (session.id === sessionId) newChat();
      await loadSessions();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "删除失败");
    }
  };

  const logout = async () => {
    remember("");
    await api("/api/auth/logout", { method: "POST" }).catch(() => null);
    window.location.assign("/login");
  };

  const copyAnswer = async (message: ChatMessage) => {
    await navigator.clipboard.writeText(message.content);
    setNotice("回答已复制");
  };

  return (
    <main className="public-chat-shell">
      <aside className={sidebarOpen ? "public-chat-sidebar open" : "public-chat-sidebar"}>
        <div className="public-chat-brand">
          <div className="brand-mark"><Sparkles size={17} /></div>
          <div><strong>Plan AI</strong><span>Knowledge Assistant</span></div>
          <button className="mobile-close" onClick={() => setSidebarOpen(false)}><X size={18} /></button>
        </div>
        <button className="new-chat-button" onClick={newChat}><MessageSquarePlus size={17} />新建对话</button>
        <label className="chat-search"><Search size={15} /><input value={search} onChange={(event) => setSearch(event.target.value)} maxLength={120} placeholder="搜索全部历史标题" /></label>
        <div className="public-session-groups">
          {restricted&&!search.trim()&&<p role="status" style={{fontSize:12,padding:10}}>部分历史因权限或资料版本变化暂不可见。请联系管理员核对授权和原文版本，再刷新列表。</p>}
          {loading || historyBusy ? <div className="session-loading"><Loader2 className="spin" size={16} />加载对话</div> : null}
          {["今天", "7 天内", "30 天内", "更早"].map((group) => {
            const items = groupedSessions.get(group) || [];
            if (!items.length) return null;
            return (
              <section className="public-session-group" key={group}>
                <h3>{group}</h3>
                {items.map((session) => (
                  <div className={session.id === sessionId ? "public-session active" : "public-session"} key={session.id}>
                    <button onClick={() => openSession(session)}><span>{session.title}</span></button>
                    <div className="session-actions">
                      <button title="重命名" onClick={() => renameSession(session)}><MoreHorizontal size={15} /></button>
                      <button title="删除" onClick={() => removeSession(session)}><Trash2 size={14} /></button>
                    </div>
                  </div>
                ))}
              </section>
            );
          })}
          {historyError && <div role="alert" className="session-empty">{historyError} <button onClick={()=>void loadSessions(next)}>重试</button></div>}
          {!historyBusy&&!historyError&&next&&<button className="history-more" onClick={()=>void loadSessions(next)}>加载更早的对话</button>}
          {!loading && user && !historyBusy && !historyError && !filteredSessions.length && <div className="session-empty">{search?"没有匹配的标题":"还没有已保存的对话"}</div>}
        </div>
        <div className="public-account">
          <button onClick={() => setAccountOpen((value) => !value)}>
            <span className="public-avatar"><UserRound size={16} /></span>
            <span><strong>{user?.username || "用户"}</strong><small>{user?.role === "admin" ? "管理员" : "知识库用户"}</small></span>
            <ChevronDown size={15} />
          </button>
          {accountOpen ? (
            <div className="account-popover">
              {user?.role === "admin" ? <a href="/admin"><ExternalLink size={15} />管理后台</a> : null}
              {(user?.department || user?.role === "admin") && <a href="/admin?view=account"><UserRound size={15}/>账号信息</a>}
              <button onClick={logout}><LogOut size={15} />退出登录</button>
            </div>
          ) : null}
        </div>
      </aside>

      {sidebarOpen ? <button className="sidebar-backdrop" onClick={() => setSidebarOpen(false)} aria-label="关闭侧边栏" /> : null}

      <section className="public-chat-main">
        <header className="public-chat-topbar">
          <button className="mobile-menu" onClick={() => setSidebarOpen(true)}><Menu size={19} /></button>
          <div>
            <strong>{sessionId ? sessions.find((item) => item.id === sessionId)?.title || "知识问答" : "新对话"}</strong>
            <span className={access && !agent && !access.hasKnowledgeBaseAccess ? "disconnected" : ""}>
              <i />
              {!access
                ? "正在检查知识库权限"
                : access.hasKnowledgeBaseAccess
                ? `已连接 ${access.knowledgeBaseCount} 个知识库`
                : agent ? "部门技能已就绪" : "管理员尚未分配知识库"}
            </span>
          </div>
          <div className="public-top-actions">
            {(user?.role === "admin" || agent?.tools.some(t=>t.key==="tradeInbox")) && <a href="/trade-inbox">AI 智能客服</a>}
            {user?.department && <a href="/admin">部门工作台</a>}
            {user?.role === "admin" ? <a href="/admin">管理后台<ExternalLink size={14} /></a> : null}
          </div>
        </header>

        {initError&&<div className="public-notice" role="alert">账号或权限加载失败，已暂停问答。<button onClick={()=>location.reload()}>重新加载</button></div>}
        {opening&&<div className="public-notice">正在核对权限并恢复对话…</div>}
        {failedSession&&<div className="public-notice"><button onClick={()=>void openSession(failedSession)}>重试读取对话</button><button onClick={newChat}>新建对话</button></div>}
        {notice ? <div className="public-notice"><span>{notice}</span><button onClick={() => setNotice("")}><X size={14} /></button></div> : null}

        <div className={messages.length || pendingQuestion ? "public-chat-content has-messages" : "public-chat-content"}>
          {!messages.length && !pendingQuestion ? (
            <section className="chat-welcome">
              <div className="welcome-icon"><Sparkles size={23} /></div>
              <p className="eyebrow">{agent?agent.name+" · 岗位 V"+agent.version:"KNOWLEDGE ASSISTANT"}</p>
              <h1>{agent?.enterpriseName || agent?.name || "今天想查询什么？"}</h1>
              <p className="welcome-subtitle">{agent ? "企业 V"+agent.enterpriseVersion+" · 已按你的岗位装配 "+agent.tools.length+" 项技能。选择示例填入问题，核对后发送。":"我会根据问题查询已授权的文档或业务数据，并为关键结论标注来源。"}</p>
              <div className="suggestion-grid">
                {agent ? agent.tools.map(t=><button key={t.key} disabled={!canAsk||!!remote} onClick={()=>{
                  setContent(t.example||t.name);setCloud(false);setPlanning(false);
                  document.querySelector<HTMLTextAreaElement>(".public-chat-shell textarea")?.focus();
                }}><span>{t.name}<small style={{display:"block",fontWeight:400,marginTop:4}}>{t.example}</small></span></button>)
                : suggestions.map(item => <button onClick={() => send(item)} disabled={!canAsk} key={item}><span>{item}</span><Send size={14} /></button>)}
              </div>
            </section>
          ) : (
            <div className="public-messages">
              {messages.map((message) => (
                <article className={`public-message ${message.role}`} key={message.id}>
                  <div className="message-identity">{message.role === "assistant" ? <Sparkles size={16} /> : <UserRound size={16} />}</div>
                  <div className="message-content">
                    <div className="message-label">{message.role === "assistant" ? agent ? agent.enterpriseName+" · "+agent.name : "Plan AI" : user?.username || "我"}</div>
                    {!!message.steps?.length && <details style={{color:"#49617c",fontSize:13,marginBottom:8}}>
                      <summary style={{cursor:"pointer"}}>{message.steps.length} 步 · {message.steps.map(s=>s.label).join(" → ")}</summary>
                      <ol>{message.steps.map((s,i)=><li key={i}>{s.label} · {s.ms} ms</li>)}</ol>
                    </details>}
                    {message.plain ? <div style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{message.content}</div> : <ChatContent content={message.content} messageId={message.id} />}
                    {!!message.choices?.length && message===messages[messages.length-1] && !remote && !cloud && !planning &&
                      <div className="sku-options" aria-label="选择具体规格">
                        {message.choices.map(choice=><button type="button" key={choice.text} disabled={sending||!canAsk}
                          onClick={()=>void send(choice.text)}>{choice.label}</button>)}
                      </div>}
                    {message.guides?.map(g=><details key={g.key} className="skill-guide">
                      <summary>操作手册 · {g.title}　V{g.version}</summary>
                      <ol>{g.steps.map((step,i)=><li key={i}>{step}</li>)}</ol>
                    </details>)}
                    {message === messages[messages.length - 1] ? message.sources?.filter((source) => source.status === "input_required" && source.input_fields).map((source, index) => <ToolInputForm key={index} fields={source.input_fields!} disabled={sending} onSubmit={(values) => void send("已补充查询参数", values)} onCancel={() => void send("取消工具查询", undefined, true)} />) : null}
                    {!!message.intent?.length&&<details><summary>为什么选择这些技能？</summary>
                      {message.intent.map(i=><div key={i.key}>{i.name} · {i.reasons.join("、")}</div>)}
                    </details>}
                    {message.role==="assistant"&&message===messages[messages.length-1]&&sessionId&&agent?.cloud&&!!agent.extras?.length&&!sending&&
                      <ConversationActions key={message.id} keys={agent.extras} version={agent.enterpriseVersion} session={sessionId} last={message.id} fill={q=>{setContent(q);setCloud(true);setPlanning(false);setRemote(undefined)}}/>}
                    {message.role === "assistant" ? <button className="copy-answer" onClick={() => copyAnswer(message)}><Copy size={14} />复制</button> : null}
                    {message.sources?.length ? (
                      <div className="public-sources">
                        <strong><BookOpen size={14} />引用来源 · {message.sources.length}</strong>
                        {message.sources.map((source, index) => (
                          <details key={`${message.id}-${index}`} id={`source-${message.id}-${index + 1}`}>
                            <summary><span>[{index + 1}] {source.filename}</span><small>{source.source_type === "mcp" ? "业务工具" : source.filename.toLowerCase().endsWith(".pdf") ? `第 ${source.page} 页` : "文本片段"}</small></summary>
                            <p>{source.text}</p>
                          </details>
                        ))}
                      </div>
                    ) : null}
                  </div>
                </article>
              ))}
              {pendingQuestion ? (
                <>
                  <article className="public-message user pending"><div className="message-identity"><UserRound size={16} /></div><div className="message-content"><div className="message-label">{user?.username || "我"}</div><p>{pendingQuestion}</p></div></article>
                  <article className="public-message assistant pending"><div className="message-identity"><Sparkles size={16} /></div><div className="message-content"><div className="message-label">Plan AI</div><div className="thinking-line"><span /><span /><span />正在分析问题并查询相关信息</div></div></article>
                </>
              ) : null}
              <div ref={endRef} />
            </div>
          )}
        </div>

        <footer className="public-composer-wrap">
          {shortcut&&<a style={{display:"block",color:"#1256ae",marginBottom:8}} href={"/admin?view="+encodeURIComponent(shortcut.key)}>打开{shortcut.name} →</a>}
          {agent && <div style={{marginBottom:8,fontSize:13,color:"#385778"}}>{agent.name} · {cloud?"云端问答会保存，临时对话不会随问题上传。":"本地技能仅本页可见，刷新或切换后清空。"}请勿填入敏感资料。
            {!!agent.mcp?.length && !planning && !cloud && <div>
              <select aria-label="只读查询" disabled={sending} value={remote?agent.mcp.indexOf(remote):""} onChange={e=>setRemote(e.target.value===""?undefined:agent.mcp?.[Number(e.target.value)])}>
                <option value="">部门技能</option>
                {agent.mcp.map((t,i)=><option key={i} value={i}>只读 · {t.label}</option>)}
              </select>
              {remote && <span> 参数填 JSON 对象 · {remote.fields.join("、")||"无参数时填 {}"}</span>}
            </div>}
            {agent.planning&&!cloud&&!remote&&<label><input type="checkbox" checked={planning} onChange={e=>setPlanning(e.target.checked)}/> 本次允许模型选择技能，仅发送公开问题与技能说明</label>}
            {agent.cloud&&!planning&&!remote&&<label><input type="checkbox" checked={cloud} onChange={e=>setCloud(e.target.checked)}/> 本次允许云端问答，仅发送已审核资料和公开问题</label>}
          </div>}
          <div className="public-composer">
            <textarea
              maxLength={8000}
              value={content}
              onChange={(event) => setContent(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void send();
                }
              }}
              placeholder={agent ? "输入岗位问题或工具名称…" : !access ? "正在检查访问权限" : !access.hasKnowledgeBaseAccess ? "管理员尚未分配知识库，请联系管理员" : !access.modelConfigured ? "管理员尚未配置回答模型" : "输入问题，Enter 发送，Shift + Enter 换行"}
              rows={1}
              disabled={sending || !canAsk}
            />
            <button onClick={() => send()} disabled={!content.trim() || sending || !canAsk} title="发送">{sending ? <Loader2 className="spin" size={17} /> : <Send size={17} />}</button>
          </div>
          <p>AI 回答可能存在偏差，重要信息请结合引用原文核实。</p>
        </footer>
      </section>
    </main>
  );
}
