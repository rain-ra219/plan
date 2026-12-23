"use client";

import { useEffect, useRef, useState } from "react";

export function FinanceWorkspace() {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<"starting" | "loading" | "ready" | "failed">("starting");
  const frame = useRef<HTMLIFrameElement>(null);

  useEffect(() => {
    const timeout = window.setTimeout(() => setState("failed"), 15000);
    const ready = (event: MessageEvent) => {
      // A sandboxed frame has an opaque origin. Match its actual WindowProxy.
      if (!frame.current || event.source !== frame.current.contentWindow ||
          event.data !== "plan:finance:ready") return;
      window.clearTimeout(timeout);
      setState("ready");
    };
    window.addEventListener("message", ready);
    setState("loading");
    return () => {
      window.clearTimeout(timeout);
      window.removeEventListener("message", ready);
    };
  }, [attempt]);

  function reset() {
    setState("starting");
    setAttempt(n => n + 1);
  }
  return <>
    {state === "ready" ? <div style={{display:"flex",alignItems:"center",justifyContent:"space-between",gap:12,marginBottom:10}}>
      <small>切换工具时保留本页数据，退出后清除</small>
      <button className="button secondary" onClick={() => {if(window.confirm("清空当前账表与计算结果？")) reset();}}>清空账表</button>
    </div> : <div role="status" style={{padding:24,background:"white",borderRadius:12}}>
      {state === "failed" ? "工作台未就绪，请检查网络和账号权限。" : "正在准备财务工作台…"}
      {state === "failed" && <button className="button secondary" onClick={reset}>重新加载</button>}
    </div>}
    {(state === "loading" || state === "ready") && <iframe ref={frame} title="财务工作台"
      hidden={state!=="ready"} src="/api/finance/workspace" sandbox="allow-scripts allow-downloads"
      style={{width:"100%",height:"calc(100dvh - 160px)",minHeight:510,border:0}}/>}
  </>;
}
