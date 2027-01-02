import {useCallback, useEffect, useRef, useState} from "react";
import {api} from "../lib/api";

type Reminder={id:string;commission?:boolean; title:string; label:string; due:string; overdue:boolean; soon:boolean; revision:number; linkable:boolean};
const marker=(r:Reminder)=>[r.id,r.revision,r.label,r.soon,r.overdue].join("|");
export type Brief = {
  quiet?:boolean;
  commissions?:{unread:number;active:number;origins?:{id:string;session:string;status:string}[]};
  role:"admin"|"owner"|"manager"|"employee";
  unit:string;
  alerts:Reminder[];
  assignments:{id:string;title:string}[];
  count:number;
  running:number;
  items:Reminder[];
};
export type Mode = "full" | "dock" | "hidden";
export type ProductHint = {sku:string; demo:boolean; name:string};
export type SecretaryProps = {
  mode:Mode;
  change:(mode:Mode)=>void;
  brief?:Brief;
  page:string;
  navigate:(key:string,task?:string)=>void;
  product?:ProductHint;
  dismissProduct:()=>void;
};

export function useSecretary(uid:string|undefined,view:string) {
  const [mode,setMode]=useState<Mode>("hidden");
  const [mounted,setMounted]=useState(false);
  const [brief,setBrief]=useState<Brief>();
  const [alert,setAlert]=useState<Reminder>();
  const [product,setProduct]=useState<ProductHint>();
  const trigger=useRef<HTMLElement|null>(null);
  const show=useCallback((next:Mode, origin=view)=>{
    if(next!=="hidden"){
      if(mode==="hidden") trigger.current=document.activeElement as HTMLElement;
      setMounted(true);
    } else if(mode!=="hidden"){
      requestAnimationFrame(()=>trigger.current?.focus({preventScroll:true}));
    }
    setMode(next);
    const url=new URL(location.href);
    url.searchParams.delete("sku");
    url.searchParams.delete("internalSku");
    url.searchParams.set("view",next==="full"?"assistant":origin);
    if(next==="full" && origin!=="dashboard") url.searchParams.set("from",origin);
    else url.searchParams.delete("from");
    history.replaceState(null,"",url);
  },[mode,view]);
  useEffect(()=>{
    if(!uid)return;
    const url=new URL(location.href);
    if(url.searchParams.get("view")==="assistant"){
      setMounted(true);
      setMode("full");
    }
    let disposed=false, seq=0;
    let seen:Set<string>|undefined;
    setAlert(undefined);
    setBrief(undefined);
    async function check(){
      if(document.hidden)return;
      const current=++seq;
      try{
        const result=await api<Brief>("/api/auth/work/brief",{signal:AbortSignal.timeout(15000)});
        if(!disposed && current===seq){
          setBrief(result);
          const alerts=result.quiet?[]:(result.alerts||[]);
          const fresh=seen && alerts.find(r=>!seen!.has(marker(r)));
          seen=new Set(alerts.map(marker));
          setAlert(old=>fresh || (old && seen?.has(marker(old))?old:undefined));
        }
      }catch{if(!disposed && current===seq)setBrief(undefined)}
    }
    void check();
    const timer=window.setInterval(check,20000);
    window.addEventListener("plan:work-changed",check);
    document.addEventListener("visibilitychange",check);
    return ()=>{
      disposed=true;
      window.clearInterval(timer);
      window.removeEventListener("plan:work-changed",check);
      document.removeEventListener("visibilitychange",check);
    };
  },[uid]);
  useEffect(()=>{
    if(!alert)return;
    const timer=window.setTimeout(()=>setAlert(undefined),12000);
    return ()=>window.clearTimeout(timer);
  },[alert]);
  return {mode, mounted, brief, show, product, setProduct, alert, dismiss:()=>setAlert(undefined)};
}
