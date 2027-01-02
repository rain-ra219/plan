"use client";
import {useCallback,useEffect,useRef,useState} from "react";
import {createPortal} from "react-dom";
import {ArrowLeft,ArrowRight,Check,Clock3,Download,FileText,FolderLock,Inbox,ListChecks,NotebookPen,RefreshCw,Sparkles,X} from "lucide-react";
import {api,API_BASE} from "../lib/api";
import s from "./SecretaryDesk.module.css";

const root="/api/auth/secretary";
const kinds={launch:"新品上架",writing:"综合撰稿",meeting:"会议纪要"};
type Mode=keyof typeof kinds;
type Tab="new"|"runs"|"files"|"meetings"|"templates";
const labels:Record<string,string>={published:"已发布",ready:"待确认",attention:"需要核对",queued:"待执行",working:"执行中",blocked:"已暂停",done:"已完成",partial:"部分完成",failed:"异常",cancelled:"已停止",waiting:"等待",running:"执行中",polling:"原单查询中",stopped:"已停止",skipped:"已跳过",pending:"待接单",active:"进行中",approved:"已验收",submitted:"已提交",returned:"退回修改"};
const tabs:[Tab,string,typeof Inbox][]=[["new","新委托",Sparkles],["runs","执行记录",ListChecks],["files","私人文件",FolderLock],["meetings","会议档案",NotebookPen],["templates","个人模板",FileText]];
export type Asset={submitted?:string;superseded?:boolean;id:string;needsReview?:boolean;risks?:string[];priceVersion?:number;name:string;source:string;expires:number;bytes:number;run:string;task:string;mime?:string;width?:number;height?:number};
type Step={note?:string;label:string;status:string;model?:string;providerId?:string;error?:string;tokens?:{total_tokens?:number};started?:number;ended?:number;file?:string};
type Action={position?:number;unit?:string;receiver?:string;results?:{id:string;title:string;status:string}[];title:string;owner:string;due:string;verified:boolean;quote:string;task?:string;status?:string};
type Minutes={summary:string;decisions:string[];actions:Action[];questions:string[]};
type Run={proposal?:string;id:string;limit?:number;used?:number;nextCheck?:number;formats?:string[];needsReview?:boolean;edits?:number;notice?:string;goal:string;mode:Mode;status:string;task:string;saved?:string;unread:boolean;created:number;start:number;expires:number;finished?:number;due?:number;steps:Record<string,Step>;plan?:{objective:string;actions:string[];risks:string[]};text?:string;minutes?:Minutes;checks?:string[];reason?:string;published?:string;sources:string[]};
type Practice={id:string;keyword:string;rule:string;mode:Mode;active:boolean};
type Desk={quiet:{start:number;end:number};practices:Practice[];uid:string;role:string;people:{id:string;name:string;unit:string;unitId:string}[];runs:Run[];files:Asset[];bases:Record<string,string>;templates:Record<Mode,{rule:string;active:boolean}|null>;meetings:(Minutes&{id:string;title:string;at:string;by:string;publisher?:string;version?:number;editions?:{summary:string;at:string;reason:string;version:number;decisions:string[]}[]})[]};
type Preview={changes?:{name:string;before:string;after:string}[];steps:string[];model:string;image:string;paid:number;refs:Record<string,string>;input:Record<string,unknown>};
type TaskOption={id:string;title:string;due?:string};
type Mutate=(path:string,data:object,method?:string)=>Promise<{id?:string;preview?:Preview}|undefined>;
const stamp=(time:number)=>new Date(time*1000+28800000).toISOString().slice(0,19).replace("T"," ");
const local=(v:string)=>v?v+":00+08:00":null;
const live=(r:Run)=>["working","queued"].includes(r.status);
const url=(f:Asset)=>API_BASE+root+"/files/"+f.id;

export function FilePicker({selected,change}:{selected:Asset[];change:(v:Asset[])=>void}){
  const [files,setFiles]=useState<Asset[]>([]);
  const [error,setError]=useState("");
  useEffect(()=>{api<Desk>(root+"/desk").then(d=>setFiles(d.files)).catch(e=>setError(e.message))},[]);
  if(error)return <p>{error}</p>;
  if(!files.length)return null;
  return <details><summary>从私人文件选取（已选 {selected.length}）</summary>
    <p>最多 6 件，多件按 ZIP 包交付，合计不超过 32 MB。</p>
    {files.map(f=>{const on=selected.some(x=>x.id===f.id);return <label key={f.id} className={s.pick}>
      <input type="checkbox" checked={on} disabled={f.superseded||(!on&&selected.length>=6)} onChange={()=>change(on?selected.filter(x=>x.id!==f.id):[...selected,f])}/>
      {f.name}{f.superseded?" · 已过时":""} · {stamp(f.expires).slice(5,16)} 到期</label>})}</details>
}

function Assets({files,mutate}:{files:Asset[];mutate?:Mutate}){
  return <div className={s.assets}>{files.map(f=><div key={f.id} className={s.asset}>
    {f.mime?<a href={url(f)+"?preview=true"} target="_blank" rel="noreferrer"><img src={url(f)+"?preview=true"} alt={f.name}/></a>:<FileText size={30}/>}
    <strong>{f.name}{f.submitted?" · 已提交":""}{f.superseded?" · 已过时":""}</strong><small>{f.width?f.width+" × "+f.height+" · ":""}{Math.ceil(f.bytes/1024)} KB · {f.source}</small>
    <small>{stamp(f.expires)} 到期</small><div className={s.row}>
      <a href={url(f)} download><Download size={15}/>下载</a>
      {mutate&&<button onClick={()=>{if(confirm("删除私人文件后无法恢复。正式提交的副本仍会保留。"))void mutate("/files/"+f.id,{},"DELETE")}}>删除</button>}
    </div></div>)}</div>
}

function NewOrder({initial,initialTask,sourceSession,autoPlan,desk,tasks,mutate,show}:{sourceSession:string;autoPlan:boolean;initialTask:string;initial:string;desk:Desk;tasks:TaskOption[];mutate:Mutate;show:(v:string)=>void}){
  const [mode,setMode]=useState<Mode>(/会议|纪要/.test(initial)?"meeting":/上架|新品|主图|详情页/.test(initial)?"launch":"writing");
  const [goal,setGoal]=useState(initial);
  const [sku,setSku]=useState(initial.match(/\b\d{3}-\d{3,5}\b/)?.[0]||"");
  const [demo,setDemo]=useState(/虚拟/.test(initial));
  const [hero,setHero]=useState(/主图/.test(initial));
  const [detail,setDetail]=useState(/详情/.test(initial));
  const [task,setTask]=useState(initialTask);
  const [quote,setQuote]=useState(!!initialTask&&/报价|核价/.test(initial));
  const [improve,setImprove]=useState(false);
  const [followPrice,setFollowPrice]=useState(true);
  const [pdf,setPdf]=useState(/单页|pdf/i.test(initial));
  const [slides,setSlides]=useState(/培训|演示|ppt/i.test(initial));
  const [readError,setReadError]=useState("");
  const [reading,setReading]=useState(false);
  const [advice,setAdvice]=useState<{steps:string[];notes:string[];missing:string[]}>();
  const once=useRef(false);
  async function understand(){
    if(!goal.trim())return;
    setReading(true);setReadError("");
    try{
      const a=await api<{mode:Mode;quote:boolean;hero:boolean;detail:boolean;pdf:boolean;slides:boolean;due:string;sku:string;demo:boolean;base:string;keyword:string;notes:string[];steps:string[];missing:string[]}>(root+"/understand",{method:"POST",body:JSON.stringify({goal,task})});
      setAdvice(a);setMode(a.mode);setHero(a.hero);setDetail(a.detail);setSlides(a.slides);setPdf(a.pdf);setQuote(a.quote);
      if(a.due)setDue(a.due);
      if(a.sku){setDemo(a.demo);setSku(a.sku)}
      if(a.base){setBase(a.base);setKeyword(a.keyword)}
    }catch(e){setReadError(e instanceof Error?e.message:"读取任务失败")}
    finally{setReading(false)}
  }
  useEffect(()=>{if(!once.current&&autoPlan&&initial){once.current=true;void understand()}},[]);
  const match=desk.practices.filter(x=>x.mode===mode&&x.active&&goal.includes(x.keyword)).sort((a,b)=>b.keyword.length-a.keyword.length)[0]||desk.templates[mode];
  const taskDeadline=tasks.find(t=>t.id===task)?.due;
  const localQuote=quote&&!!task&&mode!=="meeting";
  const [material,setMaterial]=useState("");
  const [base,setBase]=useState("");
  const [keyword,setKeyword]=useState("");
  const [start,setStart]=useState("");
  const [due,setDue]=useState(()=>{
    const m=initial.match(/明天(?:早上|上午|下午)?(\d{1,2}|[八九十])点/);
    if(!m)return "";
    const hour=({"八":8,"九":9,"十":10} as Record<string,number>)[m[1]]||Number(m[1]);
    return stamp(Date.now()/1000+86400).slice(0,10)+"T"+String(hour+(m[0].includes("下午")&&hour<12?12:0)).padStart(2,"0")+":00";
  });
  const [plan,setPlan]=useState<Preview>();
  const [consent,setConsent]=useState(false);
  const [nonce,setNonce]=useState(()=>crypto.randomUUID());
  async function send(){
    const input={nonce,goal,sourceSession,mode:localQuote?"writing":mode,material:localQuote?"":material,task:mode==="meeting"?"":task,sku:mode==="meeting"||localQuote?"":sku,demo,base:localQuote?"":base,keyword,
      improve:!localQuote&&mode!=="meeting"&&improve,formats:mode==="meeting"?[]:localQuote?["xlsx"]:[...(pdf?["pdf"]:[]),...(slides?["pptx"]:[])],followPrice:localQuote&&followPrice,
      hero:mode==="launch"&&!localQuote&&hero,detail:mode==="launch"&&!localQuote&&detail,start:local(start),due:local(due)};
    const reply=await mutate("/runs",plan?{...plan.input,expected:plan,consent}:input);
    if(reply?.preview)setPlan(reply.preview);
    if(reply?.id)show(reply.id);
  }
  if(plan)return <div className={s.stack}>
    <h3>核对委托与费用</h3><strong>{goal}</strong>
    <div className={s.note}>预计最多 {plan.paid} 次付费请求 · {plan.model}{plan.image&&" / "+plan.image}<br/>
    {start?start.replace("T"," ")+" 开始":"立即开始"}{!!plan.input.due&&" · "+String(plan.input.due).slice(0,16).replace("T"," ")+" 前交付"}（北京时间）</div>
    {Array.isArray(plan.input.formats)&&plan.input.formats.length>0&&<b>另存文件　{plan.input.formats.join(" / ").toUpperCase()}</b>}
    <ol>{plan.steps.map(x=><li key={x}>{x}</li>)}</ol>
    {Object.entries(plan.refs).map(([k,v])=><div key={k}><b>{k}</b><pre>{v}</pre></div>)}
    {task&&mode!=="meeting"&&<p>未接单时将一并接单。成稿会保存到原任务私人版本，正式提交仍由你确认。</p>}
    <label className={s.check}><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>{plan.paid?"允许按以上范围发送资料，按实际模型调用计费。":"仅本地核算，不发送给模型。"}{hero&&detail&&mode==="launch"?"详情图将使用本次主图作为参考。":""}不调用市场调研。</label>
    <div className={s.row}><button onClick={()=>{setPlan(undefined);setConsent(false);setNonce(crypto.randomUUID())}}><ArrowLeft size={15}/>修改</button>
      <button className={s.primary} disabled={!consent} onClick={send}>确认并执行 <ArrowRight size={15}/></button></div>
  </div>;
  return <div className={s.stack}>
    <div className={s.row}>{(Object.keys(kinds) as Mode[]).map(k=><button key={k} aria-pressed={mode===k} onClick={()=>setMode(k)}>{kinds[k]}</button>)}</div>
    <label>工作目标<textarea value={goal} onChange={e=>{setGoal(e.target.value);setAdvice(undefined)}} rows={2} maxLength={1000} placeholder="准备新品上架文案、主图及详情页，核对容量与用法"/></label>
    <button disabled={reading||!goal.trim()} onClick={understand}>{reading?"正在核对资料…":"按目标安排工作"}</button>
    {advice&&<div className={s.note}><b>我会这样做</b><ol>{advice.steps.map(x=><li key={x}>{x}</li>)}</ol>{advice.notes.map(x=><p key={x}>{x}</p>)}{advice.missing.map(x=><strong key={x}>{x}</strong>)}</div>}
    {mode!=="meeting"&&<>
      {tasks.length>0&&<label>关联任务<select value={task} onChange={e=>setTask(e.target.value)}><option value="">单独委托</option>{tasks.map(t=><option key={t.id} value={t.id}>{t.title}</option>)}</select></label>}
      {task&&<><div className={s.note}>原任务要求将自动带入。截止 {taskDeadline?.slice(0,16).replace("T"," ")||"以服务器核对为准"}，期望交付留空即沿用。</div>
        <label className={s.check}><input type="checkbox" checked={quote} onChange={e=>setQuote(e.target.checked)}/>按核准价格制作 Excel 报价表（本地计算）</label></>}
      {localQuote?<label className={s.check}><input type="checkbox" checked={followPrice} onChange={e=>setFollowPrice(e.target.checked)}/>交付前核准价有变时自动重算，缺少核准价时等待并跟进</label>:<div className={s.grid}><label>产品 SKU（可选）<input value={sku} placeholder="例如 001-300" onChange={e=>setSku(e.target.value)}/></label>
        <label>资料来源<select value={demo?"demo":"live"} onChange={e=>setDemo(e.target.value==="demo")}><option value="live">已发布产品</option><option value="demo">虚拟产品</option></select></label></div>}
    </>}
    {!localQuote&&mode!=="meeting"&&<><div className={s.row}><strong>另存格式</strong>
    <label className={s.check}><input type="checkbox" checked={pdf} onChange={e=>setPdf(e.target.checked)}/>PDF</label>
    <label className={s.check}><input type="checkbox" checked={slides} onChange={e=>setSlides(e.target.checked)}/>培训 PPT</label>
    </div><label className={s.check}><input type="checkbox" checked={improve} onChange={e=>setImprove(e.target.checked)}/>初检发现篇幅或宣传依据问题时，允许额外修订一次</label></>}
    {!localQuote&&mode==="launch"&&<div className={s.row}><strong>另需制作</strong>
      <label className={s.check}><input type="checkbox" checked={hero} onChange={e=>setHero(e.target.checked)}/>商品主图</label>
      <label className={s.check}><input type="checkbox" checked={detail} onChange={e=>setDetail(e.target.checked)}/>详情长图</label></div>}
    {!localQuote&&<>
    <label>{mode==="meeting"?"会议原文":"补充资料（可选）"}<textarea rows={mode==="meeting"?6:3} value={material} maxLength={12000} onChange={e=>setMaterial(e.target.value)} placeholder="只填写可外发的资料。先预览，再决定是否付费执行。"/></label>
    <label>导入本地资料（Word、PDF、TXT 或 CSV）<input type="file" accept=".txt,.docx,.pdf,.md,.csv" disabled={reading} onChange={async e=>{
      const file=e.target.files?.[0];if(!file)return; e.target.value="";
      setReading(true);setReadError("");try{const body=new FormData();body.set("file",file);
        const d=await api<{text:string}>(root+"/read-document",{method:"POST",body});
        const next=[material,d.text].filter(Boolean).join("\n");if(next.length>12000)throw Error("合并后超过 12000 字");setMaterial(next);
      }catch(e){setReadError(e instanceof Error?e.message:"读取失败")}finally{setReading(false)}
    }}/></label>{readError&&<p role="alert">{readError}</p>}
    {!!Object.keys(desk.bases).length&&<div className={s.grid}><label>知识库<select value={base} onChange={e=>setBase(e.target.value)}><option value="">不引用</option>{Object.entries(desk.bases).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
      {base&&<label>检索词<input value={keyword} onChange={e=>setKeyword(e.target.value)}/></label>}</div>}
    </>}
    <div className={s.grid}><label>预约开始（北京时间）<input type="datetime-local" value={start} onChange={e=>setStart(e.target.value)}/></label>
      <label>期望交付（北京时间）<input type="datetime-local" value={due} onChange={e=>setDue(e.target.value)}/></label></div>
    <small>留空立即执行。服务器运行期间，关闭浏览器仍会继续。执行记录保留七天，文件从生成时单独计时。</small>
    {!localQuote&&match?.active&&<div className={s.note}>已应用个人模板 · {match.rule}</div>}
    <button className={s.primary} disabled={reading||goal.trim().length<2||(mode==="meeting"&&!material.trim())||!!(base&&!keyword.trim())} onClick={send}>预览委托 <ArrowRight size={15}/></button>
  </div>
}

function Templates({desk,mutate}:{desk:Desk;mutate:Mutate}){
  const [mode,setMode]=useState<Mode>("launch");
  const [rule,setRule]=useState(desk.templates.launch?.rule||"");
  const [id,setId]=useState("");
  const [keyword,setKeyword]=useState("");
  const [quiet,setQuiet]=useState(desk.quiet);
  const current=id?desk.practices.find(r=>r.id===id):keyword?null:desk.templates[mode];
  const [notice,setNotice]=useState("");
  async function act(action:string){
    if(action==="delete"&&!confirm("永久删除这条个人模板？"))return;
    if(action==="save"&&current&&current.rule!==rule&&!confirm("旧规则："+current.rule+"\n新规则："+rule+"\n确认替换？"))return;
    if(await mutate("/preference",{mode,action,rule,keyword,id})){
      if(action==="delete"){setRule("");setId("");setKeyword("")}
      setNotice(action==="delete"?"模板已删除":action==="disable"?"已停用":"已保存并启用");
    }
  }
  return <div className={s.stack}>
    <h3>我的长期工作习惯</h3><p>只保存你明确填写的规则。同类委托将自动套用，预览时可以核对。请勿写入临时报价或客户隐私。</p>
    <label>工作类型<select value={mode} onChange={e=>{const k=e.target.value as Mode;setMode(k);setId("");setKeyword("");setRule(desk.templates[k]?.rule||"");setNotice("")}}>
      {(Object.keys(kinds) as Mode[]).map(k=><option key={k} value={k}>{kinds[k]}</option>)}</select></label>
    <div className={s.row}><button onClick={()=>{setId("");setKeyword("");setRule(desk.templates[mode]?.rule||"");setNotice("")}}>类型默认</button>
    {desk.practices.filter(x=>x.mode===mode).map(x=><button aria-pressed={x.id===id} key={x.id} onClick={()=>{setId(x.id);setKeyword(x.keyword);setRule(x.rule);setNotice("")}}>{x.keyword}{x.active?"":"（停用）"}</button>)}
    <button onClick={()=>{setId("");setKeyword("");setRule("");setNotice("")}}>新增规则</button></div>
    <label>匹配关键词（留空设置类型默认）<input value={keyword} maxLength={24} onChange={e=>setKeyword(e.target.value)}/></label>
    <label>工作规则<textarea value={rule} maxLength={1200} rows={5} onChange={e=>setRule(e.target.value)} placeholder="先写一句结论，再列出三个卖点。数字只使用原始资料，结尾标注待核实项。"/></label>
    <div className={s.row}><button className={s.primary} disabled={!rule.trim()} onClick={()=>act("save")}>保存并启用</button>
      {current&&<><button onClick={()=>act(current.active?"disable":"enable")}>{current.active?"停用":"恢复"}</button><button onClick={()=>act("delete")}>永久删除</button></>}</div>
    <details className={s.card}><summary>站内免打扰（北京时间）</summary>
      <p>静默期间不弹窗，仍保留未读记录。开始和结束相同表示关闭。</p>
      <div className={s.grid}>{(["start","end"] as const).map(k=><label key={k}>{k==="start"?"开始":"结束"}<select value={quiet[k]} onChange={e=>setQuiet({...quiet,[k]:Number(e.target.value)})}>{Array.from({length:24},(_,n)=><option key={n} value={n}>{n} 时</option>)}</select></label>)}</div>
      <button onClick={async()=>{try{await api("/api/auth/work/pilot/quiet",{method:"POST",body:JSON.stringify(quiet)});window.dispatchEvent(new Event("plan:work-changed"));setNotice("已保存免打扰时段")}catch{setNotice("保存失败")}}}>保存免打扰</button></details>
    {notice&&<p className={s.note}>{notice}</p>}
  </div>
}

function Publish({run,desk,mutate,done}:{run:Run;desk:Desk;mutate:Mutate;done:()=>void}){
  const m=run.minutes!;
  const [title,setTitle]=useState(run.goal.slice(0,70));
  const [summary,setSummary]=useState(m.summary);
  const [decisions,setDecisions]=useState(m.decisions.join("\n"));
  const [audience,setAudience]=useState<string[]>([]);
  const [actions,setActions]=useState(m.actions.map((a,index)=>({index,title:a.title.slice(0,100),assignee:desk.people.find(p=>p.name===a.owner)?.id||"",due:"",include:false,criteria:"",receiver:desk.uid,shareMinutes:false,copyUnit:""})));
  const update=(i:number,fields:Partial<typeof actions[number]>)=>setActions(actions.map((a,j)=>j===i?{...a,...fields}:a));
  const recipients=desk.people.filter(p=>p.id===desk.uid||audience.includes(p.id)||actions.some(a=>a.include&&a.shareMinutes&&a.assignee===p.id));
  const issue=actions.filter(a=>a.include);
  async function send(){
    if(!confirm("发布给 "+recipients.map(p=>p.name).join("、")+" 并派发 "+issue.length+" 项任务？"))return;
    if(await mutate("/runs/"+run.id+"/publish",{title,summary,decisions:decisions.split("\n").filter(x=>x.trim()),audience,confirm:true,
      actions:issue.map(a=>({index:a.index,title:a.title,assignee:a.assignee,due:local(a.due),shareMinutes:a.shareMinutes,receiver:a.receiver,criteria:a.criteria,copyUnit:a.copyUnit}))}))done();
  }
  return <div className={s.stack}><h3>审核纪要与派发</h3>
    <label>会议标题<input value={title} onChange={e=>setTitle(e.target.value)} maxLength={100}/></label>
    <label>纪要摘要<textarea rows={3} value={summary} onChange={e=>setSummary(e.target.value)}/></label>
    <label>正式决定（每行一条）<textarea rows={3} value={decisions} onChange={e=>setDecisions(e.target.value)}/></label>
    {!!m.questions.length&&<p>待核实 · {m.questions.join("；")}</p>}
    {m.actions.map((a,i)=><div className={s.card} key={i}>
      <label className={s.check}><input type="checkbox" disabled={!a.verified} checked={actions[i].include} onChange={e=>update(i,{include:e.target.checked})}/>{a.title}</label>
      <p>{a.verified?"已核对原话"+(a.position?" · 第 "+a.position+" 字起":""):"未匹配原文，不能派发"} · {a.quote}</p><small>建议 · {a.owner}　{a.due}</small>
      {actions[i].include&&<><label>任务标题<input value={actions[i].title} maxLength={100} onChange={e=>update(i,{title:e.target.value})}/></label>
        <div className={s.grid}><label>负责人<select value={actions[i].assignee} onChange={e=>update(i,{assignee:e.target.value})}><option value="">请选择</option>{desk.people.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        <label>验收人<select value={actions[i].receiver} onChange={e=>update(i,{receiver:e.target.value})}>{desk.people.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        <label>交付抄送部门<select value={actions[i].copyUnit} onChange={e=>update(i,{copyUnit:e.target.value})}><option value="">不抄送</option>{[...new Map(desk.people.filter(p=>p.unitId).map(p=>[p.unitId,p.unit]))].map(([id,n])=><option key={id} value={id}>{n}</option>)}</select></label>
        <label>截止时间（北京时间）<input type="datetime-local" value={actions[i].due} onChange={e=>update(i,{due:e.target.value})}/></label></div>
        <label>交付标准<textarea value={actions[i].criteria} rows={2} maxLength={1400} onChange={e=>update(i,{criteria:e.target.value})}/></label>
        <label className={s.check}><input type="checkbox" checked={actions[i].shareMinutes} onChange={e=>update(i,{shareMinutes:e.target.checked})}/>同时允许负责人阅读整份纪要</label></>}
    </div>)}
    <details><summary>添加纪要查阅人</summary>{desk.people.filter(p=>p.id!==desk.uid).map(p=><label className={s.check} key={p.id}><input type="checkbox" checked={audience.includes(p.id)} onChange={e=>setAudience(e.target.checked?[...audience,p.id]:audience.filter(x=>x!==p.id))}/>{p.name}</label>)}</details>
    <p>长期归档给 {recipients.map(p=>p.name).join("、")}，包含已选行动项的原话。未选事项和原始记录不会发布。</p>
    <button className={s.primary} disabled={issue.some(a=>!a.assignee||!a.due||!a.title.trim())||!title.trim()||!summary.trim()} onClick={send}>确认发布并派发 {issue.length} 项任务</button>
  </div>
}

function CopyEditor({run,mutate}:{run:Run;mutate:Mutate}){
  const [value,setValue]=useState(run.text||"");
  const [editing,setEditing]=useState(false);
  return <div className={s.stack}>
    <div className={s.between}><h3>成稿{run.edits?" · 人工修订 "+run.edits:""}</h3>
    {!editing&&!live(run)&&<button onClick={()=>setEditing(true)}>修改并复核</button>}</div>
    {editing?<><label>修订文案<textarea rows={7} value={value} maxLength={30000} onChange={e=>setValue(e.target.value)}/></label>
      <small>共 {value.replace(/\s/g,"").length} 字（不计空白）。另存 Word，不调用模型，保留原文件。</small>
      <div className={s.row}><button onClick={()=>{setValue(run.text||"");setEditing(false)}}>取消</button><button className={s.primary} disabled={!value.trim()||value.trim()===run.text} onClick={async()=>{
        if(await mutate("/runs/"+run.id+"/revise",{text:value,revision:run.edits||0}))setEditing(false);
      }}>保存并重新检查</button></div></>:<pre>{run.text}</pre>}
  </div>
}

export function SecretaryDesk({initial="",tasks,close,open,first="new",initialRun="",initialTask="",autoPlan=false,sourceSession=""}:{sourceSession?:string;autoPlan?:boolean;initialTask?:string;initialRun?:string;initial?:string;tasks:TaskOption[];close:()=>void;open:(id:string)=>void;first?:Tab}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [tab,setTab]=useState<Tab>(first);
  const [data,setData]=useState<Desk>();
  const [id,setId]=useState(initialRun);
  const [search,setSearch]=useState("");
  const [diff,setDiff]=useState<Preview>();
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const seq=useRef(0);
  const reload=useCallback(async()=>{
    const n=++seq.current;
    try{const d=await api<Desk>(root+"/desk");if(n===seq.current)setData(d)}
    catch(e){if(n===seq.current)setError(e instanceof Error?e.message:"读取失败")}
  },[]);
  useEffect(()=>{const d=dialog.current!;d.showModal();void reload();
    const timer=setInterval(()=>{if(!document.hidden)void reload()},4000);
    return ()=>{clearInterval(timer);seq.current++;d.close()};
  },[reload]);
  const mutate:Mutate=async(path,payload,method="POST")=>{
    if(busy)return;
    setBusy(true);setError("");
    try{
      const out=await api<{id?:string;preview?:Preview}>(root+path,{method,body:method==="DELETE"?undefined:payload instanceof FormData?payload:JSON.stringify(payload)});
      if(!out.preview){await reload();window.dispatchEvent(new Event("plan:work-changed"))}
      return out;
    }catch(e){setError(e instanceof Error?e.message:"操作失败")}
    finally{setBusy(false)}
  };
  const nav=(next:Tab,run="")=>{setTab(next);setId(run);setDiff(undefined);setSearch("");setError("");dialog.current?.scrollTo(0,0)};
  const r=data?.runs.find(x=>x.id===id);
  const unread=data?.runs.filter(x=>x.unread).length||0;
  const status=(v:string)=><span className={s.state} data-value={v}>{labels[v]||v}</span>;
  const control=async(action:string)=>{
    if(!r)return;
    if(action==="delete"&&!confirm("永久移除本次委托、输入和关联私人文件？已存回任务的版本和正式档案将保留。"))return;
    if(action==="cancel"&&!confirm("停止后续步骤？已发出的模型请求仍可能计费。"))return;
    if(await mutate("/runs/"+r.id,{action})&&action==="delete")nav("runs");
  };
  return createPortal(<dialog className={s.desk} ref={dialog} aria-label="小秘工作室" onCancel={e=>{e.preventDefault();if(!busy)close()}}>
    <header><h2><Sparkles size={20}/>小秘工作室</h2><div className={s.row}>
      <button aria-label="刷新工作室" onClick={()=>{setError("");void reload()}}><RefreshCw size={16}/></button>
      <button aria-label="关闭工作室" disabled={busy} onClick={close}><X size={17}/></button></div></header>
    <nav>{tabs.map(([k,label,Icon])=><button key={k} disabled={busy} aria-pressed={tab===k} onClick={()=>nav(k)}><Icon size={15}/>{label}{k==="runs"&&unread>0?" "+unread:""}</button>)}</nav>
    {error&&<div role="alert" className={s.error}>{error}</div>}
    {!data?<p>正在读取工作室…</p>:<fieldset disabled={busy}>
      {tab==="new"&&<NewOrder sourceSession={sourceSession} autoPlan={autoPlan} initialTask={initialTask} initial={initial} desk={data} tasks={tasks} mutate={mutate} show={key=>nav("runs",key)}/>}
      {tab==="templates"&&<Templates desk={data} mutate={mutate}/>}
      {tab==="files"&&<>
        <div className={s.between}><h3>我的七天文件 · {data.files.length}</h3>
        <label className={s.upload}>上传私人文件<input type="file" accept=".docx,.xlsx,.pptx,.pdf,.png,.webp,.jpg,.jpeg,.txt,.csv,.zip,.md" onChange={e=>{
          const file=e.target.files?.[0];if(!file)return;const body=new FormData();body.set("file",file);void mutate("/files",body);e.target.value="";
        }}/></label></div>
        <p>每个文件最多 12 MB，满 168 小时自动到期。可在任务提交前选择，正式副本单独保留。</p>
        <input type="search" aria-label="搜索私人文件" placeholder="文件名、类型、来源、到期日期" value={search} onChange={e=>setSearch(e.target.value)}/>
        <Assets files={data.files.filter(f=>(f.name+f.source+stamp(f.expires)).toLowerCase().includes(search.trim().toLowerCase()))} mutate={mutate}/>
      </>}
      {tab==="meetings"&&<>
        <h3>已发布的会议纪要</h3>
        {!data.meetings.length&&<p>目前没有你可以查看的纪要。新建会议委托后，可从执行记录审核发布。</p>}
        <input type="search" aria-label="搜索会议" placeholder="按日期、部门、负责人、决定或关联任务查找" value={search} onChange={e=>setSearch(e.target.value)}/>
        {data.meetings.filter(m=>[m.title,m.summary,m.at,m.by,...m.decisions,...m.actions.flatMap(a=>[a.title,a.owner,a.unit,a.task])].join(" ").includes(search.trim())).map(m=><div key={m.id} className={s.card}><strong>{m.title}</strong><small>{m.by} · {m.at.slice(0,16).replace("T"," ")}</small>
          {m.publisher===data.uid&&<button onClick={async()=>{const summary=prompt("修订纪要摘要",m.summary);if(!summary)return;const decisions=prompt("每行一项决定，已派任务须另行协调变更",m.decisions.join("\n"));if(decisions===null)return;const reason=prompt("修订原因");if(reason)await mutate("/minutes/"+m.id+"/amend",{version:m.version,summary,decisions:decisions.split("\n").filter(Boolean),reason})}}>修订纪要 · v{m.version}</button>}
          {!!m.editions?.length&&<details><summary>历次版本 · 已派任务未自动改写</summary>{m.editions.map(v=><pre key={v.version}>v{v.version} · {v.reason}{"\n"}{v.summary}{"\n"}{v.decisions.join("\n")}</pre>)}</details>}
          <p>{m.summary}</p>{m.decisions.map((v,i)=><div key={i}>• {v}</div>)}
          {m.actions.map((a,i)=><div key={i}><div className={s.between}><b>{a.title} · {a.owner}</b>{a.task&&<button onClick={()=>open(a.task!)}>{labels[a.status||""]||"查看任务"} <ArrowRight size={14}/></button>}</div>
          <small>{a.unit}　{a.receiver&&"验收人 "+a.receiver}　</small>
          {a.results?.map(c=><button key={c.id} onClick={()=>open(c.id)}>{c.title} · {labels[c.status]||c.status}</button>)}
          <small>{a.due.slice(0,16).replace("T"," ")} 截止 · 原话「{a.quote}」</small></div>)}</div>)}
      </>}
      {tab==="runs"&&(!r?<><h3>我的委托 · {data.runs.length}</h3>
        <p>关闭浏览器仍会执行。异常或结果未知的付费步骤不会自动重新提交。</p>
        {data.runs.map(x=><button key={x.id} className={s.line} onClick={()=>nav("runs",x.id)}>
          <div><strong>{x.unread?"● ":""}{x.goal}</strong><small>{kinds[x.mode]} · {stamp(x.created)}{x.due?" · "+(x.due*1000<Date.now()&&live(x)?"已超时":"期望 "+stamp(x.due)):""}</small></div>{status(x.status==="done"?(x.published?"published":"ready"):x.status)}</button>)}</>:
        <>
          <div className={s.between}><button onClick={()=>nav("runs")}><ArrowLeft size={14}/>所有委托</button>
            <div className={s.row}>{status(r.status==="done"?(r.published?"published":"ready"):r.status)}{r.unread&&<button onClick={()=>control("read")}>标为已读</button>}</div></div>
          <h3>{r.goal}</h3>
          <small><Clock3 size={14}/> {stamp(r.start)} 开始 {r.due&&" · 期望 "+stamp(r.due)} · {stamp(r.expires)} 到期</small>
          <small>本次已占用 {r.used??0} / {r.limit??"—"} 次生成额度 · 本地处理不计费{r.nextCheck&&live(r)&&" · 下次检查 "+stamp(r.nextCheck)}</small>
          {r.notice&&<div className={s.note}>{r.notice}</div>}
          {r.reason&&<div className={s.note}>{r.reason}</div>}
          <div className={s.card}>{Object.entries(r.steps).map(([k,v])=><div key={k} className={s.step}>
            <div className={s.between}><strong>{v.label}</strong>{status(v.status)}</div>{v.note&&<small>{v.note}</small>}
            {v.started&&<small>{stamp(v.started).slice(11)}{v.ended&&" – "+stamp(v.ended).slice(11)} {v.model&&" · "+v.model}{v.tokens?.total_tokens?" · "+v.tokens.total_tokens+" tokens":""}</small>}
            {v.providerId&&<small>服务商任务号　{v.providerId}</small>}
            {v.error&&<p className={s.error}>{v.error}</p>}
          </div>)}</div>
          {r.plan&&<details open><summary>执行计划 · {r.plan.objective}</summary>
            <ol>{r.plan.actions.map((v,i)=><li key={i}>{v}</li>)}</ol>
            {r.plan.risks.length>0&&<p>待核实 · {r.plan.risks.join(" / ")}</p>}</details>}
          {!!r.sources.length&&<small>使用资料 · {r.sources.join(" / ")}</small>}
          {r.checks&&<div className={r.needsReview?s.warning:s.note}>{r.needsReview&&<b>需要核对　</b>}{r.checks.join(" · ")}</div>}
          {r.saved&&<button className={s.primary} onClick={()=>open(r.saved!)}>查看原任务与私稿 <ArrowRight size={15}/></button>}
          <Assets files={data.files.filter(f=>f.run===id)}/>
          {r.text&&(r.steps.quote?<pre>{r.text}</pre>:<CopyEditor key={r.id} run={r} mutate={mutate}/>)}
          {!live(r)&&!r.published&&r.status!=="cancelled"&&<div className={s.stack}>
            <button onClick={async()=>{const reply=await mutate("/runs/"+r.id+"/recheck",{});setDiff(reply?.preview)}}>核对最新资料与重做范围</button>
            {diff&&<div className={s.card}>{diff.changes?.map(c=><div key={c.name}><b>{c.name}</b><pre>原　{c.before}{"\n"}新　{c.after}</pre></div>)}
              <p>{diff.steps.join(" → ")} · 最多新增 {diff.paid} 次付费生成</p>
              <button className={s.primary} onClick={async()=>{if(await mutate("/runs/"+r.id+"/recheck",{expected:diff,consent:true}))setDiff(undefined)}}>接受新版并继续</button></div>}
          </div>}
          {r.proposal&&!live(r)&&!r.steps.quote&&!!(r.minutes||r.text)&&<details className={s.card}><summary>以后照这个做</summary>
            <p>从这份成果提取了以下做法。只会保存你确认的规则，不保存原稿和产品数据。</p><pre>{r.proposal}</pre>
            <button onClick={async()=>{const keyword=prompt("用什么关键词匹配这条规则？","");if(!keyword?.trim())return;
              const rule=prompt("请核对长期保存的做法，可直接修改。",r.proposal);if(!rule?.trim())return;
              const old=data.practices.find(p=>p.mode===r.mode&&p.keyword===keyword);
              if(old&&!confirm("现有规则："+old.rule+"\n替换为："+rule+"？"))return;
              if(await mutate("/preference",{mode:r.mode,action:"save",keyword,rule,id:old?.id||""}))nav("templates");
            }}>核对并保存做法</button>
          </details>}
          {r.minutes&&(r.published?<button onClick={()=>nav("meetings")}><Check size={16}/>已发布，查看会议档案</button>:data.role!=="employee"&&!live(r)?
            <Publish key={r.id} run={r} desk={data} mutate={mutate} done={()=>nav("meetings")}/>:<pre>{[r.minutes.summary,...r.minutes.decisions,...r.minutes.actions.map(a=>a.title+" · "+a.owner),...r.minutes.questions].join("\n")}</pre>)}
          <div className={s.row}>{live(r)?<button onClick={()=>control("cancel")}>停止后续执行</button>:<>
            {r.status==="blocked"&&<button onClick={()=>control("resume")}>重新核验并继续</button>}
            <button onClick={()=>control("delete")}>删除私人委托</button></>}</div>
        </>)}
    </fieldset>}
  </dialog>,document.body)
}
