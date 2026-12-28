import { useEffect, useState } from "react";
import { api } from "../lib/api";

const labels: Record<string, string> = {
  "preview-failed": "无法预览，请检查原件格式",
  "review-conflict": "审核内容有变化，请刷新核对",
  "approval-changed": "授权有变化，请重新审核",
  "parse-failed": "原件读取或解析失败",
  "storage-failed": "索引存储异常，请检查向量服务",
  "index-failed": "索引失败，请核对模型调用记录",
  "backup-verified": "备份校验通过",
  "backup-failed": "备份校验失败，请检查磁盘和数据库服务",
  "recovered": "服务已恢复",
  "restarted": "服务已重启",
  "unhealthy": "健康检查未通过",
  "429": "请求过多，请稍后再试",
  "502": "外部服务未完成请求",
  "503": "服务暂不可用"
};

type Ops = {events:{at:number;component:string;status:string;ms:number}[];freeMB:number;usedPercent:number;backupAt:number|null};

export function Operations(){
  const [data,setData]=useState<Ops>();
  const [error,setError]=useState(false);
  const [refresh,setRefresh]=useState(0);
  useEffect(()=>{
    let active=true;
    const poll=()=>api<Ops>("/api/operations",{signal:AbortSignal.timeout(10000)})
      .then(row=>{if(active){setData(row);setError(false)}})
      .catch(()=>{if(active){setData(undefined);setError(true)}});
    void poll();
    const timer=setInterval(poll,60000);
    return ()=>{active=false;clearInterval(timer)};
  },[refresh]);
  return <section className="panel ops-panel">
    <div className="panel-head"><h2>服务与异常记录</h2><button onClick={()=>setRefresh(v=>v+1)}>{error?"重试":"刷新"}</button></div>
    {error?<p role="alert">无法读取服务状态，请检查网络和管理权限。</p>:!data?<p>正在检查…</p>:<>
      <p>数据盘已用 {data.usedPercent}% · 可用 {(data.freeMB/1024).toFixed(1)} GB · 最近一次数据库备份验证 {data.backupAt?new Date(data.backupAt*1000).toLocaleString():"暂无记录"}</p>
      {(data.usedPercent>=85 || !data.backupAt || Date.now()/1000-data.backupAt>93600)&&<p role="alert" style={{color:"#a54c13"}}>{data.usedPercent>=85?"磁盘空间不足，请检查存储。 ":""}{!data.backupAt||Date.now()/1000-data.backupAt>93600?"最近 26 小时没有数据库备份验证记录。":""}</p>}
      <details><summary>最近 {data.events.length} 条启动、恢复、慢请求和异常记录</summary>
        {data.events.map((e,i)=><p key={i}>{new Date(e.at*1000).toLocaleString()} · {e.component === "knowledge" ? "知识库" : e.component} · {labels[e.status] ?? e.status} · {e.ms} ms</p>)}
      </details></>}
  </section>
}
