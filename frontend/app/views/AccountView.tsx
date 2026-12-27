import { useEffect, useState } from "react";
import { ArrowUpRight, RefreshCw, UserRound } from "lucide-react";
import { api } from "../lib/api";
import styles from "./account.module.css";

type Tool = { key: string; name: string; state: string; detail: string; opens: number; last: string | null };
type Account = {
  username: string; role: string; department: string; created: string; lastLogin: string | null;
  checkedAt: string; requests: number | null; sessions: number; days: Record<string, number>; tools: Tool[];
};

function timestamp(value: string | null, dateOnly = false) {
  if (!value || !Number.isFinite(Date.parse(value))) return "暂无记录";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", year:"numeric", month:"2-digit", day:"2-digit",
    ...(dateOnly ? {} : {hour:"2-digit", minute:"2-digit", hour12:false})
  }).format(new Date(value));
}

export function AccountView({ open, active=true }: { open: (key: string) => void; active?: boolean }) {
  const [data, setData] = useState<Account>();
  const [revision, refresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!active) return;
    const abort = new AbortController();
    const timer=window.setTimeout(()=>{
      abort.abort();setLoading(false);setError("账号信息响应超过 12 秒，请重试。");
    },12000);
    setLoading(true);
    setError("");
    api<Account>("/api/auth/account", {signal:abort.signal})
      .then(value => { if (!abort.signal.aborted) setData(value); })
      .catch(() => { if (!abort.signal.aborted) setError("暂时无法读取账号信息，请重试。"); })
      .finally(() => { window.clearTimeout(timer);if (!abort.signal.aborted) setLoading(false); });
    return () => {window.clearTimeout(timer);abort.abort()};
  }, [revision,active]);
  const reload = <button className={styles.refresh} disabled={loading} onClick={()=>refresh(n=>n+1)}>
    <RefreshCw size={14} className={loading ? "spin" : ""}/> 刷新数据</button>;
  if (!data) return <div className={styles.card} role="status">{error || "正在读取账号信息…"} {reload}</div>;
  const days = Object.entries(data.days);
  const total = days.reduce((sum,[,n])=>sum+n,0);
  const peak = Math.max(1,...Object.values(data.days));
  const opens = data.tools.reduce((sum,t)=>sum+t.opens,0);
  return <div className={styles.account}>
    {error&&<p role="alert">{error} 当前显示上次结果。</p>}
    <section className={styles.profile}>
      <div className={styles.identity}>
        <span className={styles.avatar}><UserRound size={27}/></span>
        <div><h2>{data.username}</h2><span>{data.department} · {data.role}</span></div>
      </div>
      <div><small>账号创建日期</small><strong>{timestamp(data.created,true)}</strong></div>
      <div><small>最近登录时间</small><strong>{timestamp(data.lastLogin)}</strong></div>
      {reload}
    </section>
    {error && <p role="alert">{error}</p>}
    <section className={styles.usage}>
      <div className={styles.card}>
        <h3>我的使用数据</h3>
        <dl className={styles.numbers}>
          {[
            ["近 24 小时 AI 请求",data.requests ?? "暂不可用"],
            ["近 7 天提问",total],["保留会话",data.sessions],["工具打开次数",opens],
          ].map(([name,value])=><div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
        </dl>
        <small>AI 请求按进入额度统计的次数计算，包含问答及部分业务工具。工具打开次数从功能上线后累计，仅统计当前授权的工具。</small>
      </div>
      <div className={styles.card}>
        <h3>近 7 天提问趋势</h3>
        <div className={styles.bars}>{days.map(([date,value],i)=>
          <div key={date}><strong>{value}</strong>
            <div className={styles.track}><i style={{height:(100*value/peak)+"%"}}/></div>
            <small>{i===6?"今天":date.slice(5).replace("-","/")}</small>
          </div>)}</div>
        <small>按北京时间统计本人保存的云端提问，包含今天。本地临时技能不计入。</small>
      </div>
    </section>
    <section className={styles.card}>
      {active&&<PersonalRuns key={revision} />}
    </section>
    <section className={styles.card}>
      <div className={styles.heading}><h3>我的工具 <span>{data.tools.length}</span></h3><small>更新于 {timestamp(data.checkedAt)}</small></div>
      <p>根据账号授权和当前配置判断，不主动调用外部服务。打开次数不代表任务已完成。</p>
      <div className={styles.labels}><span>工具名称</span><span>当前状态</span><span>打开次数</span><span>最近打开</span><span/></div>
      {data.tools.map(t=>{
        const disabled = ["停用","仅本机"].includes(t.state);
        const tone = ["可用","已配置","已开放"].includes(t.state) ? styles.good : disabled ? styles.off : styles.pending;
        return <div className={styles.tool} key={t.key}>
          <div><strong>{t.name}</strong><small>{t.detail}</small></div>
          <span className={tone}>{t.state}</span>
          <span className={styles.num}>{t.key==="assistant"?"—":t.opens}<em> 次打开</em></span>
          <small className={styles.last}>{t.key==="assistant"?"按提问统计":t.last ? timestamp(t.last) : "尚未打开"}</small>
          {!disabled && <button aria-label={"打开"+t.name} onClick={()=>open(t.key)}>打开 <ArrowUpRight size={14}/></button>}
        </div>;
      })}
    </section>
  </div>;
}

type Cursor={before:string;before_id:string};
type RunPage={items:{id:string;name:string;created_at:string;ended_at:string|null;status:string;attempt_count:number}[];next:Cursor|null};
const states:Record<string,string>={success:"成功",pending:"排队中",paused:"已暂停",failed:"失败",running:"运行中",skipped:"已跳过",partial_success:"部分成功"};

function PersonalRuns(){
  const [input,setInput]=useState("");
  const [query,setQuery]=useState("");
  const [status,setStatus]=useState("");
  const [history,setHistory]=useState<Cursor[]>([]);
  const [result,setResult]=useState<RunPage>();
  const [retry,setRetry]=useState(0);
  const [failed,setFailed]=useState(false);
  useEffect(()=>{
    const abort=new AbortController();
    const timer=setTimeout(()=>{abort.abort();setFailed(true)},12000);
    const params=new URLSearchParams({page:"true",limit:"20",query,status,...history[history.length-1]});
    setResult(undefined);setFailed(false);
    api<RunPage>("/api/auth/my-runs?"+params,{signal:abort.signal})
      .then(data=>{if(!abort.signal.aborted)setResult(data)})
      .catch(()=>{if(!abort.signal.aborted)setFailed(true)})
      .finally(()=>clearTimeout(timer));
    return ()=>{clearTimeout(timer);abort.abort()};
  },[query,status,history,retry]);
  return <>
    <h3>我的后台任务</h3>
    <p>仅展示本人发起且当前仍有权限的任务。浏览器内计算不上传。</p>
    <form className={styles.heading} onSubmit={e=>{e.preventDefault();setHistory([]);setQuery(input.trim())}}>
      <input className={styles.refresh} aria-label="任务名称" placeholder="搜索任务名称" maxLength={80} value={input} onChange={e=>setInput(e.target.value)}/>
      <select aria-label="任务状态" className={styles.refresh} value={status} onChange={e=>{setHistory([]);setStatus(e.target.value);setQuery(input.trim())}}>
        <option value="">全部状态</option>
        {Object.entries(states).map(([key,label])=><option key={key} value={key}>{label}</option>)}
      </select>
      <button className={styles.refresh}>搜索</button>
    </form>
    {failed?<div role="alert">任务读取失败，请检查网络或登录状态。<button className={styles.refresh} onClick={()=>setRetry(n=>n+1)}>重试</button></div>:
      !result?<p role="status">正在读取任务…</p>:result.items.length?result.items.map(r=><div className={styles.tool} key={r.id}>
        <strong>{r.name}</strong><span>{states[r.status]||r.status}</span><span>执行 {r.attempt_count} 次</span>
        <small>创建于 {timestamp(r.created_at)}{r.ended_at&&" · 结束于 "+timestamp(r.ended_at)}</small>
      </div>):<p>暂无符合条件的任务</p>}
    {(history.length>0||result?.next)&&<div className={styles.heading}>
      <button className={styles.refresh} disabled={!history.length} onClick={()=>setHistory(h=>h.slice(0,-1))}>上一页</button>
      <small>第 {history.length+1} 页</small>
      <button className={styles.refresh} disabled={!result?.next} onClick={()=>{const next=result?.next;if(next)setHistory(h=>[...h,next])}}>下一页</button>
    </div>}
  </>
}
