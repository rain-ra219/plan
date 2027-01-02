"use client";

import "./chat.css";
import {SecretaryDesk} from "../views/SecretaryDesk";
import {Delegate} from "./Delegate";
import type {Brief, ProductHint, SecretaryProps} from "./useSecretary";
import dynamic from "next/dynamic";
import {
  BookOpen,
  History, ListChecks, Maximize2, PanelRight,

  Copy,

  Loader2,

  MessageSquarePlus,
  MoreHorizontal,
  Search,
  Send,
  Sparkles,
  Trash2,
  UserRound,
  X
} from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";

import {ConversationActions} from "./ConversationActions";
import { API_BASE, api, initialAccess } from "../lib/api";
import { refreshAfterChatSuccess } from "../lib/chatNavigation";
import type { ToolField } from "../components/ChatContent";

const Showcase = dynamic(() => import("./Showcase"));
const ChatContent = lazy(() => import("../components/ChatContent").then(m => ({default:m.ChatContent})));
const ToolInputForm = dynamic(() => import("../components/ChatContent").then(m => m.ToolInputForm));

function PlainText({text}:{text:string}) {
  return <div style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{text}</div>;
}


import {ActionCard, Identity, type AuthUser, type ReadTool, type ChatAccess, type Proposal} from "./AssistantPanel";

type ChatSession = {
  sample?: ChatMessage[];
  id: string;
  title: string;
  knowledge_base_name?: string;
  message_count?: number;
  created_at: string;
  updated_at: string;
};
type Source = { filename: string; page: number; text: string; rerank_score?: number; source_type?: string; status?: string; input_fields?: ToolField[] };
type ProductContext = {age?:number;owner:string;version:number;enterpriseVersion:number;guideVersion:number;code:string;sku:string;pendingImage?:boolean;imageVersion?:number};
type LoadedGuide = {key:string;version:number;title:string;steps:string[]};
type Step = {kind:string;label:string;ms:number};
type Intent={key:string;name:string;reasons:string[]};
type Choice = {label:string;text:string};
type ChatMessage = {
  imageUrl?:string;
  downloadUrl?:string;
  action?:Proposal;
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
const suggestions = [
  "这套知识库主要包含哪些内容？",
  "请提炼资料中最重要的三条信息",
  "根据现有资料给我一个简明结论"
];

function sessionGroup(value: string, at?:number): string {
  const date = new Date(value);
  const now = at ? new Date(at) : new Date();
  const days = Math.floor((now.getTime() - date.getTime()) / 86_400_000);
  if (days <= 0) return "今天";
  if (days <= 7) return "7 天内";
  if (days <= 30) return "30 天内";
  return "更早";
}

type Cursor={before:string; before_id:string};
type Page={items:ChatSession[];next:Cursor|null;restricted?:boolean};
export default function Secretary({mode,change,brief,page,navigate,product,dismissProduct}:SecretaryProps) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [access, setAccess] = useState<ChatAccess | null>(null);
  const [planning,setPlanning]=useState(false);
  const [cloud,setCloud]=useState(false);
  const [remote,setRemote]=useState<ReadTool>();
  const [showcase,setShowcase]=useState(false);
  const productContext = useRef<ProductContext | null>(null);
  const [shortcut,setShortcut]=useState<{key:string;name:string}>();
  const agent=access?.agent;
  const [studio,setStudio]=useState<{initial:string;first:"new"|"runs";run?:string}>();
  const [delegate,setDelegate]=useState<string>();
  const [jobProduct,setJobProduct]=useState<ProductHint>();
  const usesInput=useRef(false);
  const productAccess=user?.role==="admin"||!!agent?.tools.some(t=>t.key==="products");
  function startJob(text:string){
    usesInput.current=!!content.trim();
    const goal=text.trim();
    if(/上架|图文组合|会议纪要|会议行动项|明天.*点|明早|跨夜|渠道单页|销售培训|制作报价表|制作报价单/.test(goal)){
      setStudio({initial:goal,first:"new"});return;
    }
    if(/^(?:请|帮我|请帮我)?(?:整理|生成|制作|写一份|整理一份|生成一份)?(?:我的|个人)?工作简报[。！!]?$/.test(goal))setDelegate("个人工作简报");
    else if(/^(?:请|帮我|请帮我)?(?:整理|生成|制作|写一份|整理一份|生成一份)?(?:公司|部门|团队)任务简报[。！!]?$/.test(goal))setDelegate("团队任务简报");
    else setDelegate(goal);
  }
  const [opening,setOpening]=useState(false);
  const [failedSession,setFailedSession]=useState<ChatSession>();
  const imageAllowed = user?.role==="admin" || ["products","mainImage"].every(key=>agent?.tools.some(t=>t.key===key));
  const wantsImage = (text:string)=>imageAllowed && !remote && !cloud && !planning &&
    /主图|商品图|产品图|生图|生成.{0,35}图片/.test(text) && /做|生成|制作|绘制|画|出图|生图|设计|拍一张|来一张|我要一张/.test(text) &&
    !/不要(?!加|写|出现|文字|水印|有|放)|别做|先别|取消|暂不|不需要|不用|不生成|不做|怎么|如何|能否|能不能|可以吗|教程|提示词|[?？]/.test(text);
  const imagePending = useRef(false);
  const canAsk=!opening && !failedSession && !!user && !!access;
  const canUseTools=canAsk && (!!agent || user?.role==="admin" || !!(access?.hasKnowledgeBaseAccess && access.modelConfigured));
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
  const input=useRef<HTMLTextAreaElement>(null);
  useEffect(()=>{
    if(mode==="hidden") {setSidebarOpen(false);setShowcase(false);return}
    if(!loading) input.current?.focus({preventScroll:true});
  },[mode,loading,product]);
  function applyHint(text:string){
    if(content.trim() && content!==text && !window.confirm("替换当前未发送的输入内容？"))return;
    productContext.current=null;
    fillSkill(text);
  }
  const endRef = useRef<HTMLDivElement>(null);
  const requestVersion = useRef(0);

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
      const data=await api<Page>("/api/chat/sessions/search",{method:"POST",body:JSON.stringify(params),signal:AbortSignal.timeout(30000)});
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
    initialAccess<AuthUser,ChatAccess>("/api/chat/access")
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
    if(mode!=="hidden")endRef.current?.scrollIntoView({block:"end"});
  }, [messages, pendingQuestion, sending, mode]);

  useEffect(() => {
    if(!user || !access) return;
    let disposed=false, checking=false;
    const recheck=async()=>{
      if(document.hidden || checking) return;
      checking=true;
      try {
        const {user:me,access:next}=await api<{user:AuthUser;access:ChatAccess}>("/api/chat/access?initial=true", {signal:AbortSignal.timeout(30000)});
        if(!disposed && (me.id!==user.id || me.username!==user.username || me.department!==user.department || me.role!==user.role || me.unitName!==user.unitName || me.orgRole!==user.orgRole ||
            JSON.stringify(next)!==JSON.stringify(access))){
          requestVersion.current++;
          productContext.current=null;
          setMessages([]);setSessions([]);setUser(null);
          setAccess(null);
          window.location.reload();
        }
      } catch { if(!disposed) setNotice("未能更新助手授权，请检查连接"); }
      finally {checking=false;}
    };
    document.addEventListener("visibilitychange",recheck);
    const restore = (event:PageTransitionEvent) => { if (event.persisted) void recheck(); };
    window.addEventListener("pageshow",restore);
    const timer=window.setInterval(recheck,30000);
    return ()=>{
      disposed=true;
      document.removeEventListener("visibilitychange",recheck);
      window.removeEventListener("pageshow",restore);
      window.clearInterval(timer);
    };
  },[user,access]);

  function fillSkill(question:string) {
    setContent(question);setCloud(false);setPlanning(false);setRemote(undefined);
    input.current?.focus();
  }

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
      const result = session.sample ?? await api<ChatMessage[]>("/api/chat/sessions/"+encodeURIComponent(session.id)+"/messages",{signal:AbortSignal.timeout(30000)});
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
    if(id)void openSession(sessions.find(s=>s.id===id)??{id,title:"知识问答",created_at:"",updated_at:""});
  },[restoreKey]);

  const send = async (value = content, toolInputs?: Record<string, unknown>, cancelTool = false) => {
    const question = value.trim();
    if (!question || sending || !canAsk) return;
    if(!remote&&!planning&&!cloud&&!toolInputs&&!cancelTool&&/上架|图文组合|会议纪要|会议行动项|明天.*点|明早|跨夜|渠道单页|销售培训|制作报价表|制作报价单/.test(question)){
      setStudio({initial:question,first:"new"});return;
    }
    const query=user?.role==="admin" && !remote && !planning && !cloud && !toolInputs && !cancelTool &&
      question.match(/^(?:请)?(?:查|查询|整理)(内部|虚拟)产品\s+([a-zA-Z0-9._-]+)(?:\s*的规格和注意事项)?[。！!]?$/);
    if(query){
      usesInput.current=true;
      setJobProduct({sku:query[2],demo:query[1]==="虚拟",name:""});
      setDelegate("产品资料卡");return;
    }
    if(!remote && !planning && !cloud && !toolInputs && !cancelTool && !wantsImage(question) &&
      (/^(?:请|帮我|请帮我)?(?:整理|生成|制作|写一份|整理一份|生成一份)?(?:(?:我的|个人)?工作简报|(?:公司|部门|团队)任务简报)[。！!]?$/.test(question) ||
      /^(?:委托小秘|交给小秘|请帮我写|帮我撰写|帮我起草|帮我写)/.test(question))){
      startJob(question);return;
    }
    const localBrief=!remote && !planning && !cloud && !toolInputs && !cancelTool &&
      /^(?:请|帮我|小秘[，,]?)?(?:看看|查一下|查看|列出|查询)?(?:我|我的)?(?:今天|今日)?(?:有什么|有哪些|有啥|的)?(?:待办|待处理|任务|工作安排)(?:事项|任务|清单|列表)?[？?。！!]*$/.test(question.replace(/\s/g,""));
    if(localBrief){
      if(sessionId && !window.confirm("将打开临时待办查询，原对话可在历史中找回。继续吗？"))return;
      const version=++requestVersion.current;
      setSending(true);setNotice("");
      try{
        const data=await api<Brief>("/api/auth/work/brief",{signal:AbortSignal.timeout(15000)});
        if(version!==requestVersion.current)return;
        const created_at=new Date().toISOString();
        const lines=data.items.map(t=>(t.overdue?"已逾期 · ":"")+t.label+"　"+t.title+(t.due?"　"+t.due.slice(5,16).replace("T"," ")+" 截止":""));
        const summary="你有 "+data.count+" 项待处理，AI 正在办理 "+data.running+" 项。";
        if(data.count>lines.length)lines.push("更多事项可在任务中心查看。");
        setMessages(old=>[...(sessionId?[]:old),
          {id:"q"+version,role:"user",content:question,sources:[],created_at},
          {id:"a"+version,role:"assistant",plain:true,content:[summary,...lines].join("\n"),sources:[],created_at}]);
        remember("");setSessionId("");setContent("");productContext.current=null;
        setShortcut({key:"work",name:"任务中心"});
      }catch{setNotice("暂时无法读取待办，请稍后再试。")}
      finally{if(version===requestVersion.current)setSending(false)}
      return;
    }
    if(!canUseTools){setNotice("你可以查询我的待办。知识问答还需管理员配置知识库和回答模型。");return;}
    const generate=wantsImage(question);
    if(generate && imagePending.current){setNotice("上一张图片仍在生成中，请稍候。");return;}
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
    if(agent && !cloud && !generate && sessionId && !window.confirm("本地技能将开启临时对话，已保存的问答仍可从历史中打开。继续吗？"))return;
    const version = ++requestVersion.current;
    setSending(true);
    setPendingQuestion(question);
    setContent("");
    setNotice("");
    try {
      setShortcut(undefined);
      setPlanning(false);
      if(generate){
        imagePending.current=true;
        const imageRequestId=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join("");
        const result=await api<{answer?:string;choices?:Choice[];task?:{main_image_url:string;product_name:string};workflow?:{source:string}}>(
          "/api/chat/agent",{method:"POST",body:JSON.stringify({content:question,imageRequestId})});
        if(version!==requestVersion.current)return;
        const url=result.workflow?.source==="api"?result.task?.main_image_url:undefined;
        const imageUrl=url?.startsWith("/api/generated-assets/")?API_BASE+url:undefined;
        const created_at=new Date().toISOString();
        setMessages(old=>[...old,
          {id:"q"+version,role:"user",content:question,sources:[],created_at},
          {id:"a"+version,role:"assistant",imageUrl,plain:true,choices:result.choices,
           content:imageUrl?result.task!.product_name+" 的主图已生成。":result.answer||"未获得真实图片，请检查生图服务。",sources:[],created_at}]);
        productContext.current=null;
        return;
      }
      if(agent && !cloud){
        const reply=await api<{answer:string;action?:Proposal;plain?:boolean;choices?:Choice[];intent?:Intent[];tool?:{key:string;name:string};context?:ProductContext;steps:Step[];guides?:LoadedGuide[]}>("/api/chat/agent",{
          method:"POST",body:JSON.stringify({content:mcp?"只读查询":question,planning,context:productContext.current,mcp})
        });
        if(version!==requestVersion.current)return;
        productContext.current=reply.context??null;
        setRemote(undefined);
        const created_at=new Date().toISOString();
        setMessages(old=>[...(sessionId?[]:old),
          {id:"q"+version,role:"user",content:remote?"查询 "+remote.label:question,sources:[],created_at},
          {id:"a"+version,role:"assistant",content:reply.answer,action:reply.action,choices:reply.choices,intent:reply.intent,steps:reply.steps,guides:reply.guides,plain:!!remote||reply.plain,sources:[],created_at}]);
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
      setNotice(error instanceof TypeError ? "网络中断，请先查看任务记录或对话历史，避免重复提交。" : error instanceof Error ? error.message : "回答生成失败");
      setContent(question);
    } finally {
      if(generate)imagePending.current=false;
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

  const copyAnswer = async (message: ChatMessage) => {
    await navigator.clipboard.writeText(message.content);
    setNotice("回答已复制");
  };

  return (
    <div className="public-chat-shell" onKeyDown={e=>{
      if(e.key!=="Escape" || e.defaultPrevented || showcase || delegate!==undefined)return;
      if(sidebarOpen)setSidebarOpen(false);
      else if(mode==="dock")change("hidden");
    }}>
      <aside hidden={!sidebarOpen} className={sidebarOpen ? "public-chat-sidebar open" : "public-chat-sidebar"}>
        <div className="public-chat-brand">
          <div className="brand-mark"><Sparkles size={17} /></div>
          <div><strong>历史对话</strong><span>新建会话逐条保留 7 天，旧会话沿用原规则</span></div>
          <button aria-label="关闭历史对话" className="mobile-close" onClick={() => setSidebarOpen(false)}><X size={18} /></button>
        </div>
        <button className="new-chat-button" disabled={sending} onClick={newChat}><MessageSquarePlus size={17} />新建对话</button>
        <label className="chat-search"><Search size={15} /><input value={search} onChange={(event) => setSearch(event.target.value)} maxLength={120} placeholder="搜索全部历史标题" /></label>
        <div className="public-session-groups">
          {restricted&&!search.trim()&&<details style={{fontSize:12,padding:10}}><summary>部分历史因权限或资料版本变化暂不可见</summary>请联系管理员核对授权和原文版本，再刷新列表。</details>}
          {loading || historyBusy ? <div className="session-loading"><Loader2 className="spin" size={16} />加载对话</div> : null}
          {["今天", "7 天内", "30 天内", "更早"].map((group) => {
            const items = groupedSessions.get(group) || [];
            if (!items.length) return null;
            return (
              <section className="public-session-group" key={group}>
                <h3>{group}</h3>
                {items.map((session) => (
                  <div className={session.id === sessionId ? "public-session active" : "public-session"} key={session.id}>
                    <button disabled={sending} onClick={() => openSession(session)}><span>{session.title}</span></button>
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
      </aside>

      {sidebarOpen ? <button className="sidebar-backdrop" onClick={() => setSidebarOpen(false)} aria-label="关闭侧边栏" /> : null}

      <section className="public-chat-main">
        <header className="public-chat-topbar">
          <button className="sec-control" title="历史对话" aria-label="历史对话" aria-expanded={sidebarOpen} onClick={()=>setSidebarOpen(!sidebarOpen)}><History size={18}/></button>
          <div className="sec-title">
            <strong>{sessionId ? sessions.find(item=>item.id===sessionId)?.title || "AI 小秘" : "AI 小秘"}</strong>
            <span>{!access?"检查授权中":agent?agent.name:access.hasKnowledgeBaseAccess?"已连接 "+access.knowledgeBaseCount+" 个知识库":"个人工作助手"}</span>
          </div>
          <div className="public-top-actions">
            {user && access && <Identity user={user} access={access} fill={fillSkill} navigate={navigate}/>}
            {(user?.role==="admin" || user?.department==="commerce") && <>
              <button className="sec-control sec-demo" onClick={()=>setShowcase(true)}>协同演示</button>
              {showcase&&<Showcase key={user.id} close={()=>setShowcase(false)} allowModel={user.role==="admin"||!!agent?.planning}/>}
            </>}
            <button className="sec-control" title="新建对话" aria-label="新建对话" disabled={sending} onClick={newChat}><MessageSquarePlus size={17}/></button>
            <button className="sec-control" aria-label={mode==="dock"?"展开 AI 小秘":"侧边显示"} title={mode==="dock"?"展开 AI 小秘":"侧边显示"} onClick={()=>change(mode==="dock"?"full":"dock")}>
              {mode==="dock"?<Maximize2 size={16}/>:<PanelRight size={16}/>}
            </button>
            <button className="sec-control" title="返回工作台" aria-label="关闭 AI 小秘" onClick={()=>change("hidden")}><X size={18}/></button>
          </div>
        </header>

        {studio&&mode!=="hidden"&&<SecretaryDesk sourceSession={sessionId} initialRun={studio.run} initial={studio.initial} autoPlan={!!studio.initial} first={studio.first} tasks={brief?.assignments||[]} close={()=>setStudio(undefined)} open={id=>{setStudio(undefined);navigate("work",id)}}/>}
        {delegate!==undefined && mode!=="hidden" && <Delegate initial={delegate} brief={brief} product={jobProduct||product} products={productAccess}
          close={()=>{setDelegate(undefined);setJobProduct(undefined);usesInput.current=false}} open={id=>{
            setDelegate(undefined);setJobProduct(undefined);
            if(usesInput.current){setContent("");productContext.current=null;usesInput.current=false}
            navigate("work",id);
          }}/>}
        <div className="sec-notices">
        {sessionId&&brief?.commissions?.origins?.filter(r=>r.session===sessionId).map(r=><button key={r.id} className="sec-control" onClick={()=>setStudio({first:"runs",initial:"",run:r.id})}>本对话的委托 · {r.status==="done"?"查看成果":r.status==="working"?"执行中":r.status==="queued"?"待执行":"查看进度"} →</button>)}
        {initError&&<div className="public-notice" role="alert">账号或权限加载失败，已暂停问答。<button onClick={()=>location.reload()}>重新加载</button></div>}
        {opening&&<div className="public-notice">正在核对权限并恢复对话…</div>}
        {failedSession&&<div className="public-notice"><button onClick={()=>void openSession(failedSession)}>重试读取对话</button><button onClick={newChat}>新建对话</button></div>}
        {notice ? <div className="public-notice"><span>{notice}</span><button onClick={() => setNotice("")}><X size={14} /></button></div> : null}

        {mode==="dock" && <div className="sec-context"><span>当前页面 · {page}</span>
          <button onClick={()=>navigate("work")}>任务中心 {brief?.count||""} →</button>
        </div>}
        {product && <div className="sec-subject">
          <div><strong>{product.name}</strong><small> SKU {product.sku}</small><button aria-label="移除商品" onClick={dismissProduct}><X size={14}/></button></div>
          {productAccess && <button disabled={sending||opening} onClick={()=>setDelegate("产品资料卡")}>整理产品资料卡</button>}
          {agent && <button disabled={sending||opening} onClick={()=>applyHint(product.demo?"请查询虚拟产品 "+product.sku+" 的规格和注意事项":"查内部产品 "+product.sku)}>填入规格查询</button>}
          {imageAllowed && !product.demo && <button disabled={sending||opening} onClick={()=>applyHint("请为商品 "+product.sku+" 生成一张主图，白底，突出商品质感")}>填入主图需求</button>}
        </div>}
        </div>

        <div className={messages.length || pendingQuestion ? "public-chat-content has-messages" : "public-chat-content"}>
          {!messages.length && !pendingQuestion ? (
            <section className="chat-welcome">
              <div className="welcome-icon"><Sparkles size={23} /></div>
              <h1>{user?.username ? user.username+"，今天先做什么？" : "今天先做什么？"}</h1>
              <p className="welcome-subtitle">{agent ? "可以直接说工作需求，或选择下方已授权的技能。" : "可以委托我整理工作简报、撰写私稿，也可以查询已授权的资料。"}</p>
              {brief && <div className="sec-brief">
                <button onClick={()=>navigate("work")}><span><ListChecks size={16}/>待处理 <b>{brief.count}</b>{!!brief.running && "　AI 执行中 "+brief.running}</span><span>任务中心 →</span></button>
                {brief.items.map(item=><button key={item.id} onClick={()=>navigate("work",item.id)}>
                  <span>{item.title}</span><small className={item.overdue?"sec-late":""}>{item.overdue?"逾期 · ":""}{item.label}</small>
                </button>)}
              </div>}
              <div className="suggestion-grid">
                {user?.role==="admin" ? <>
                  <button className="sec-entry" disabled={sending} onClick={()=>setDelegate("团队任务简报")}><span><b>汇总公司进度</b>查逾期、临期和待验收任务</span><ListChecks size={17}/></button>
                  <button className="sec-entry" disabled={sending} onClick={()=>setDelegate("产品资料卡")}><span><b>整理产品资料</b>按 SKU 核对规格和用法</span><BookOpen size={17}/></button>
                  <button className="sec-entry" disabled={sending} onClick={()=>setStudio({initial:"请将会议记录整理成决议、负责人和截止时间，缺失信息注明待核实。",first:"new"})}><span><b>整理会议纪要</b>提炼决议、负责人和期限</span><Sparkles size={17}/></button>
                </> : agent ? agent.tools.map(t=><button key={t.key} disabled={!canAsk||!!remote} onClick={()=>fillSkill(t.example||t.name)}><span>{t.name}<small style={{display:"block",fontWeight:400,marginTop:4}}>{t.example}</small></span></button>)
                : canUseTools && suggestions.map(item => <button onClick={() => fillSkill(item)} disabled={!canUseTools} key={item}><span>{item}</span><Send size={14} /></button>)}
              </div>
              <div className="sec-links">
                <button disabled={!canAsk} onClick={()=>fillSkill("我今天有哪些待办？")}><ListChecks size={14}/>查我的待办</button>
                {user?.role==="admin" && [["products","产品中心"],["mainImage","主图详情页"],["organization","组织管理"]].map(([key,label])=>
                  <button key={key} onClick={()=>navigate(key)}>{label} →</button>)}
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
                    {message.plain ? <PlainText text={message.content}/> :
                      <Suspense fallback={<PlainText text={message.content}/>}>
                        <ChatContent content={message.content} messageId={message.id} />
                      </Suspense>}
                    {message.imageUrl&&<div className="generated-result"><img src={message.imageUrl.startsWith("/api/chat/") ? API_BASE+message.imageUrl : message.imageUrl} alt="商品主图预览"/><a download href={message.downloadUrl?API_BASE+message.downloadUrl:message.imageUrl}>下载原图</a></div>}
                    {!!message.choices?.length && message===messages[messages.length-1] && !remote && !cloud && !planning &&
                      <div className="sku-options" aria-label="选择具体规格">
                        {message.choices.map(choice=><button type="button" key={choice.text} disabled={sending||!canAsk}
                          onClick={()=>void send(choice.text)}>{choice.label}</button>)}
                      </div>}
                    {message.action && <ActionCard plan={message.action} active={message===messages[messages.length-1]}
                      disabled={sending||!canAsk||!!remote||cloud||planning}/>}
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
                  <article className="public-message assistant pending"><div className="message-identity"><Sparkles size={16} /></div><div className="message-content"><div className="message-label">Plan AI</div><div className="thinking-line"><span /><span /><span />{wantsImage(pendingQuestion)?"正在核对商品资料和原图，调用生图工具…":"正在分析问题并查询相关信息"}</div></div></article>
                </>
              ) : null}
              <div ref={endRef} />
            </div>
          )}
        </div>

        <footer className="public-composer-wrap">
          <div className="sec-commission">
            <button disabled={sending||!user} onClick={()=>setStudio({initial:content.trim(),first:"new"})}><Sparkles size={14}/>自主委托</button>
            <button disabled={sending||!user} onClick={()=>setStudio({initial:"",first:"runs"})}>执行记录{brief?.commissions?.unread?" · "+brief.commissions.unread+" 未读":brief?.commissions?.active?" · "+brief.commissions.active+" 项进行中":""}</button>
            <button disabled={sending||!user} onClick={()=>startJob(content||"个人工作简报")}><Sparkles size={14}/>委托小秘</button>
            {brief && brief.role!=="employee" && <button disabled={sending} onClick={()=>setDelegate("团队任务简报")}>{brief.role==="manager"?"部门":"公司"}任务简报</button>}
            <button disabled={sending||!user} onClick={()=>{usesInput.current=!!content.trim();setDelegate(content.trim())}}>撰写私稿</button>
          </div>
          {shortcut&&<button className="sec-control" onClick={()=>navigate(shortcut.key)}>打开{shortcut.name} →</button>}
          {agent && <div style={{marginBottom:8,fontSize:13,color:"#385778"}}>{agent.name} · {cloud?"新建云端会话逐条保留 7 天，临时对话不会随问题上传。":"本地对话仅本次使用，刷新或新建对话后清空。"}请勿填入敏感资料。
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
          {wantsImage(content)&&<small>发送后将使用商品原图和本次描述直接生图，可能产生费用。图片保存在我的图片任务中。</small>}
          <div className="public-composer">
            <textarea
              ref={input}
              maxLength={8000}
              value={content}
              onChange={(event) => setContent(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  void send();
                }
              }}
              placeholder={imageAllowed ? "输入工作需求，例如帮我制作某款商品的主图…" : agent ? "输入工作需求，例如查询物流或核对收款…" : !access ? "正在检查访问权限" : !canUseTools ? "输入「我的待办」查询任务" : "输入问题，Enter 发送，Shift + Enter 换行"}
              rows={1}
              disabled={sending || !canAsk}
            />
            <button onClick={() => send()} disabled={!content.trim() || sending || !canAsk} title={wantsImage(content)?"发送并生图":"发送"}>{sending ? <Loader2 className="spin" size={17} /> : wantsImage(content)?"生图":<Send size={17} />}</button>
          </div>
          <p>AI 回答可能存在偏差，重要信息请结合引用原文核实。</p>
        </footer>
      </section>
    </div>
  );
}
