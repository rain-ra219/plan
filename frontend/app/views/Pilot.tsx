import {useEffect,useState} from "react";
import {api} from "../lib/api";
import type {Task} from "./Work";
import s from "./Work.module.css";

type Measure={task:string;phase:string;category:string;difficulty:string;minutes:number;rework:number;overhead:number;nudges:number;cost:number|null;firstSeconds:number|null;ai:string};
type Total={days:number;people:number;count:number;due:number;minutes:number;approved:number;avg:number|null;cost:number|null;first:number;fast:number;ai:number;autonomous:number};
type Report={baseline:Total;trial:Total};
type Data={mine:Measure[];report?:Report;groups:Record<string,Report>};
type Policy={paused:boolean;version:number;cap:number;used:number};
const url="/api/auth/work/pilot";
const defaults:Measure={task:"",phase:"trial",category:"文案",difficulty:"普通",minutes:1,overhead:0,rework:0,nudges:0,cost:null,firstSeconds:null,ai:"无委托"};
export function Pilot({items,admin}:{items:Task[];admin:boolean}){
  const [data,setData]=useState<Data>();
  const [p,setP]=useState<Policy>();
  const [m,setM]=useState(defaults);
  const [group,setGroup]=useState("");
  const [info,setInfo]=useState("");
  const [busy,setBusy]=useState(false);
  const report=(group?data?.groups[group]:null)||data?.report;
  const eligible=items.filter(t=>t.mine&&!t.direct&&!t.children.length);
  async function load(){
    try{setData(await api<Data>(url));if(admin)setP(await api<Policy>(url+"/policy"))}
    catch(e){setInfo(e instanceof Error?e.message:"读取失败")}
  }
  useEffect(()=>{void load()},[admin]);
  async function send(action:string){
    setBusy(true);setInfo("");
    try{
      if(action==="policy"){
        if(!confirm("确认更新工作室策略？暂停会中断现有自动委托，已发送的请求可能计费。"))return;
        await api(url+"/policy",{method:"POST",body:JSON.stringify(p)});
      }else if(action==="delete"){
        await api(url+"/"+m.task,{method:"DELETE"});setM(defaults)
      }else{
        if(!confirm("同意将这项任务的工时和体验数据用于团队汇总？不会提交私稿。"))return;
        await api(url,{method:"POST",body:JSON.stringify({...m,consent:true})});
      }
      await load();setInfo("已更新");
    }catch(e){setInfo(e instanceof Error?e.message:"保存失败")}
    finally{setBusy(false)}
  }
  return <div className={s.stack}>
    <p>自愿记录组织任务。按任务去重，重填会更新原样本。主管只能看到范围内的汇总。失败、返工、接入和维护工时都计入。</p>
    {report&&<Setup/>}
    {report&&<>
      <select aria-label="试点任务分组" value={group} onChange={e=>setGroup(e.target.value)}><option value="">全部任务类型</option>{Object.keys(data?.groups||{}).map(x=><option key={x}>{x}</option>)}</select>
      <div className={s.filters}>{(["baseline","trial"] as const).map(k=>{const t=report[k];return <div className={s.box} key={k}>
        <b>{k==="trial"?"试用期":"原流程基线"} · {t.count} 项</b>
        <p>{t.people} 人，{t.days} 个记录日，已到期 {t.due} 项，验收 {t.approved} 项</p>
        <p>合格每件 {t.avg??"—"} 分钟，合计 {t.minutes} 分钟<br/>费用合计 {t.cost===null?"待核对":t.cost+" 元"}</p>
        <p>自报按约且无需催办 {t.autonomous} / {t.ai}<br/>首次委托三分钟内完成 {t.fast} / {t.first} 人</p>
      </div>})}</div>
      {group&&!!report.baseline.avg&&!!report.trial.avg&&<div className={s.notice}>同组每件净人工用时变化 {((report.trial.avg/report.baseline.avg-1)*100).toFixed(1)}%</div>}
      <p>建议覆盖 10 人、5 个基线工作日、10 个试用工作日及 30 项到期任务。低样本和自报数据需人工复核。</p>
    </>}
    {p&&<details className={s.box}><summary>管理员执行开关与调用上限</summary>
      <label>工作室每日生成次数（0 为不另设上限）<input type="number" min="0" max="10000" value={p.cap} onChange={e=>setP({...p,cap:Number(e.target.value)})}/></label>
      <p>今日已预占 {p.used} 次。含不确定的请求，不含查单和本地核价。</p>
      <label className={s.check}><input type="checkbox" checked={p.paused} onChange={e=>setP({...p,paused:e.target.checked})}/>暂停工作室新委托及后续自动执行，保留档案、下载和到期清理</label>
      <button disabled={busy} onClick={()=>send("policy")}>保存执行策略</button></details>}
    {!!eligible.length&&<label>我的任务<select value={m.task} onChange={e=>setM(data?.mine.find(x=>x.task===e.target.value)||{...defaults,task:e.target.value})}><option value="">选择要记录的任务</option>{eligible.map(t=><option key={t.id} value={t.id}>{t.title}</option>)}</select></label>}
    {m.task&&<>
    <div className={s.filters}>
      <label>阶段<select value={m.phase} onChange={e=>setM({...m,phase:e.target.value})}><option value="baseline">基线</option><option value="trial">试用</option></select></label>
      <label>类型<select value={m.category} onChange={e=>setM({...m,category:e.target.value})}>{["文案","报价","设计","会议","培训","其他"].map(x=><option key={x}>{x}</option>)}</select></label>
      <label>难度<select value={m.difficulty} onChange={e=>setM({...m,difficulty:e.target.value})}><option>普通</option><option>复杂</option></select></label>
      <label>AI 交付<select value={m.ai} onChange={e=>setM({...m,ai:e.target.value})}>{["无委托","按约可用","逾期或不可用","尚未到期"].map(x=><option key={x}>{x}</option>)}</select></label>
    </div>
    <div className={s.filters}>{([["minutes","交代、制作和核对（分钟）"],["rework","返工和打断（分钟）"],["overhead","接入维护分摊（分钟）"],["nudges","催办次数"],["cost","模型及存储费用（元，选填）"],["firstSeconds","本人首次委托（秒，选填）"]] as const).map(([k,label])=><label key={k}>{label}<input type="number" min="0" value={m[k]??""} onChange={e=>setM({...m,[k]:e.target.value?Number(e.target.value):null})}/></label>)}</div>
    <div className={s.actions}><button disabled={busy} className={s.primary} onClick={()=>send("save")}>自愿提交样本</button>{data?.mine.some(x=>x.task===m.task)&&<button disabled={busy} onClick={()=>send("delete")}>撤销样本</button>}</div>
    </>}
    {info&&<p role="status">{info}</p>}
  </div>
}
type Unit={id:string;name:string;people:number;manager:string;practice?:{role:string;rules:string;version:number}};
function Setup(){
  const [units,setUnits]=useState<Unit[]>([]);
  const [key,setKey]=useState("");
  const [role,setRole]=useState("");
  const [examples,setExamples]=useState(["","",""]);
  const [correction,setCorrection]=useState("");
  const [rules,setRules]=useState("");
  const [version,setVersion]=useState(0);
  const [info,setInfo]=useState("");
  const [busy,setBusy]=useState(false);
  async function load(){
    try{setUnits(await api<Unit[]>(url+"/setup"))}catch{setInfo("读取失败")}
  }
  useEffect(()=>{void load()},[]);
  async function apply(save:boolean){
    if(save&&!confirm("将此职责和规则用于部门后续委托？原样例不会保存，规则会在预览里供员工核对。"))return;
    setBusy(true);
    try{
      const data=await api<{rules:string;version:number}>(url+"/setup",{method:"POST",body:JSON.stringify({unit:key,role,rules,version,confirm:save,...(save?{}:{examples,correction})})});
      setRules(data.rules);setVersion(data.version);setInfo(save?"部门规则已生效":"已提取可复用做法，请核对后保存");
      if(save){setExamples(["","",""]);setCorrection("");await load()}
    }catch(e){setInfo(e instanceof Error?e.message:"操作失败")}
    finally{setBusy(false)}
  }
  return <details className={s.box}><summary>接入新团队与校准工作标准</summary>
    <div className={s.stack}>
    <p>先在组织管理中核对负责人，并在智能体与授权中检查资料和工具。这里的规则不改变权限。</p>
    <label>部门<select value={key} onChange={e=>{const u=units.find(x=>x.id===e.target.value);setKey(e.target.value);setRole(u?.practice?.role||"");setRules(u?.practice?.rules||"");setVersion(u?.practice?.version||0);setExamples(["","",""]);setCorrection("");setInfo("")}}>
      <option value="">选择部门</option>{units.map(u=><option key={u.id} value={u.id}>{u.name} · {u.people} 人 · {u.manager||"尚无部长"}</option>)}</select></label>
    {key&&<><label>部门职责<input value={role} maxLength={140} onChange={e=>setRole(e.target.value)}/></label>
    <p>可选填三份认可成品的脱敏结构与一次返工原因，按重复出现的结构提取建议。无样例时可直接填写规则。</p>
    {examples.map((x,i)=><label key={i}>样例 {i+1}<textarea rows={2} maxLength={2500} value={x} onChange={e=>setExamples(examples.map((v,j)=>j===i?e.target.value:v))}/></label>)}
    <label>返工原因<textarea rows={2} value={correction} maxLength={1600} onChange={e=>setCorrection(e.target.value)}/></label>
    <button disabled={busy||role.trim().length<2} onClick={()=>apply(false)}>本地提炼建议</button>
    <label>通用工作规则<textarea value={rules} maxLength={1200} rows={4} onChange={e=>setRules(e.target.value)}/></label>
    <button className={s.primary} disabled={busy||!rules.trim()||role.trim().length<2} onClick={()=>apply(true)}>保存部门标准</button></>}
    {info&&<p role="status">{info}</p>}
    </div></details>
}
