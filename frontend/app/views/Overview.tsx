import {useState} from "react";
import {ArrowUpRight,CalendarDays,CheckCheck,ChevronLeft,ChevronRight,Clock3,History,Inbox,ListChecks,Search,Sparkles} from "lucide-react";
import type {Board,Task} from "./Work";
import {jobLabels} from "./TaskActions";
import "./overview.css";

const dayMs=86400000;
const localDay=()=>new Date(Date.now()+8*3600000).toISOString().slice(0,10);
const shift=(date:string,n:number)=>new Date(Date.parse(date)+dayMs*n).toISOString().slice(0,10);
const weekDay=(date:string)=>"日一二三四五六"[new Date(date).getUTCDay()];
const dateLabel=(d:string)=>Number(d.slice(5,7))+" 月 "+Number(d.slice(8))+" 日";
const format=(d:string)=>d?d.slice(5,16).replace("T"," "):"无期限";
const colors=["#76baff","#a9a0fb","#61cfbb","#d5deeb"];
const groups=["办理中","待验收","已验收","已取消"];
function group(t:Task){return ["submitted","collected"].includes(t.status)?1:t.status==="approved"?2:t.status==="cancelled"?3:0}

export function Overview({board,label,open,all,lists,studio,history,expiring}:{
 board:Board;label:(t:Task)=>string;open:(id:string)=>void;all:()=>void;lists:Task[][];studio:(run?:string)=>void;history:()=>void;expiring:number;
}){
 const {items,jobs=[]}=board;
 const today=localDay();
 const [chosen,setChosen]=useState("");
 const day=chosen||today;
 const [query,setQuery]=useState("");
 const [tab,setTab]=useState(-1);
 const [kind,setKind]=useState(-1);
 const [range,setRange]=useState(7);
 const [upcoming,setUpcoming]=useState(()=>!items.some(t=>t.due.startsWith(today)&&group(t)===0));
 const days=Array.from({length:7},(_,i)=>shift(day,i-3));
 const dates=Array.from({length:range},(_,i)=>shift(today,i-range+1));
 const delivered=items.flatMap(t=>t.versions.filter(v=>v.author===board.me.id&&!v.withdrawn).map(v=>v.at.slice(0,10)));
 const counts=dates.map(d=>delivered.filter(x=>x===d).length);
 const max=Math.max(4,Math.ceil(Math.max(...counts)/4)*4);
 const totals=groups.map((_,i)=>items.filter(t=>group(t)===i).length);
 const schedule=items.filter(t=>t.due&&group(t)===0).sort((a,b)=>a.due.localeCompare(b.due));
 const agenda=schedule.filter(t=>upcoming?t.due.slice(0,10)>=day:t.due.startsWith(day));
 const personal=new Set([0,2,7,8].flatMap(i=>lists[i]));
 const rows=(tab===-1?[...items.filter(t=>personal.has(t)),...items.filter(t=>!personal.has(t))]:lists[tab])
   .filter(t=>(kind<0||group(t)===kind)&&[t.title,t.person,t.unitName].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
 const chips=[{i:0,name:"待处理",Icon:ListChecks},{i:1,name:"AI 执行中",Icon:Sparkles},{i:2,name:"待我确认",Icon:CheckCheck}];
 const reset=()=>{setTab(-1);setKind(-1);setQuery("")};
 return <div className="sky-home">
   <div className="sky-main">
    <div className="sky-head"><h2>工作概览</h2><div className="sky-actions">
      <button onClick={history}><History size={15}/>我的七天历史{expiring>0&&" · "+expiring+" 稿临期"}</button>
      <button className="sky-ai" onClick={()=>studio()}><Sparkles size={16}/>小秘工作室{board.unread?" · "+board.unread:""}</button>
    </div></div>
    <div className="sky-plots">
      <section><div className="sky-head"><h3>我的交付</h3><select aria-label="交付统计周期" value={range} onChange={e=>setRange(+e.target.value)}><option value={7}>近 7 天</option><option value={14}>近 14 天</option></select></div>
       <div className="sky-total"><b>{counts.reduce((a,b)=>a+b,0)}</b> 版正式交付</div>
       <div className="sky-bars">{[0,1,2,3,4].map(i=><span key={i} style={{bottom:i*25+"%"}}>{max*i/4}</span>)}
        {dates.map((d,i)=><div key={d} tabIndex={0} aria-label={dateLabel(d)+"交付 "+counts[i]+" 版"} data-tip={d.slice(5)+" · "+counts[i]+" 版"}>
          <i style={{height:counts[i]/max*100+"%",animationDelay:i*32+"ms"}}/>
          <small>{range===7?"周"+weekDay(d):+d.slice(-2)}</small>
        </div>)}
       </div>
      </section>
      <section><div className="sky-head"><h3>任务分布</h3><button onClick={all}>任务中心 <ArrowUpRight size={14}/></button></div>
        <div className="sky-ring"><div><svg viewBox="0 0 120 120" aria-hidden="true">
          <circle cx="60" cy="60" r="51" stroke="#e7ebf4" strokeWidth="13" fill="none"/>
          {totals.map((n,i)=>n>0&&<circle key={i} cx="60" cy="60" r="51" pathLength="100" stroke={colors[i]} strokeWidth="14" fill="none" strokeDasharray={Math.max(.2,n/items.length*100-(n===items.length?0:.8))+" 100"} strokeDashoffset={-totals.slice(0,i).reduce((a,b)=>a+b,0)/items.length*100}/>)}
        </svg><strong>{items.length}<small>全部任务</small></strong></div>
          <div>{groups.map((g,i)=><button key={g} aria-pressed={kind===i} onClick={()=>{setTab(-1);setKind(kind===i?-1:i)}}><i style={{background:colors[i]}}/>{g}<b>{totals[i]}</b></button>)}</div>
        </div>
      </section>
    </div>
    <div className="sky-chips">{chips.map(({i,name,Icon})=><button key={name} aria-pressed={tab===i} onClick={()=>{setKind(-1);setTab(tab===i?-1:i)}}><Icon size={20}/><span><b>{lists[i].length}</b>{name}</span></button>)}</div>
    <div className="sky-head sky-tasks"><h2>{tab===-1&&kind<0&&!query?"今日待处理":"任务列表"}</h2><label><Search size={16}/><input type="search" aria-label="搜索任务或负责人" placeholder="搜索任务或负责人" value={query} onChange={e=>setQuery(e.target.value)}/></label></div>
    <div className="sky-tabs">{[[-1,"全部任务"],[7,"待提交"],[8,"需决定"],[4,"待我验收"]].map(([i,n])=><button key={i} aria-pressed={tab===i&&kind<0} onClick={()=>{setKind(-1);setTab(+i)}}>{n} {lists[i===-1?6:+i].length}</button>)}{(kind>=0||[0,1,2].includes(tab))&&<button onClick={reset}>{kind>=0?groups[kind]:chips[tab].name} ×</button>}</div>
    <div className="sky-table" key={tab+":"+kind}>
      <div><span>任务名称</span><span>负责人</span><span>截止时间</span><span>状态</span></div>
      {rows.slice(0,8).map(t=><button key={t.id} onClick={()=>open(t.id)}><strong>{t.title}</strong><span>{t.person}</span><span>{format(t.due)}</span><em data-tone={group(t)}>{label(t)}</em></button>)}
      {!rows.length&&<div className="sky-empty"><Inbox size={23}/>{items.length?"没有符合条件的任务":"暂无任务"}{items.length>0&&<button onClick={reset}>清除筛选</button>}</div>}
      {rows.length>8&&<button className="sky-more" onClick={all}>进入任务中心查看全部 <ChevronRight size={14}/></button>}
    </div>
   </div>
   <aside className="sky-agenda">
    <div className="sky-head"><h2>工作日程</h2><button onClick={()=>{setChosen("");setUpcoming(false)}}>今天</button></div>
    <div className="sky-head sky-month"><strong>{dateLabel(day)} · 周{weekDay(day)}</strong>
      <div className="sky-actions">{[-1,1].map(n=><button key={n} aria-label={n<0?"上一周":"下一周"} onClick={()=>{setChosen(shift(day,n*7));setUpcoming(false)}}>{n<0?<ChevronLeft size={16}/>:<ChevronRight size={16}/>}</button>)}</div>
    </div>
    <div className="sky-days">{days.map(d=><button key={d} aria-pressed={day===d} aria-label={dateLabel(d)} onClick={()=>{setChosen(d);setUpcoming(false)}}>{weekDay(d)}<b>{+d.slice(-2)}</b>{schedule.some(t=>t.due.startsWith(d))&&<i/>}</button>)}</div>
    <div className="sky-switch"><button aria-pressed={!upcoming} onClick={()=>setUpcoming(false)}>当天截止</button><button aria-pressed={upcoming} onClick={()=>setUpcoming(true)}>后续日程</button></div>
    <div className="sky-events" key={day+upcoming}>{agenda.map(t=><button key={t.id} onClick={()=>open(t.id)}><b>{t.title}</b><small><Clock3 size={13}/>{format(t.due)} 截止</small><span>{t.person}<em>{label(t)}</em></span></button>)}
    {!agenda.length&&<div className="sky-empty"><CalendarDays size={22}/>暂无到期任务{schedule.some(t=>t.due>day)&&<button onClick={()=>setUpcoming(true)}>查看后续日程</button>}</div>}</div>
    <h3><Sparkles size={16}/> 小秘在跟进</h3>
    <div className="sky-events">{jobs.map(j=><button key={j.id} onClick={()=>studio(j.id)}><b>{j.title}</b><small>{jobLabels[j.status]}</small>{j.notice&&<small>{j.notice}</small>}</button>)}
    {!jobs.length&&<button onClick={()=>studio()}><b>查看小秘工作室 ↗</b><small>暂无进行中的委托</small></button>}</div>
    {!!(board.night||board.expiringFiles||board.urgent)&&<p>昨夜完成 {board.night||0} 项 · 需处理 {board.urgent||0} 项 · 即将到期 {board.expiringFiles||0} 份文件</p>}
   </aside>
 </div>
}
