import type { ProductTask } from "../lib/contracts";
import { Image as ImageIcon, Loader2, RefreshCw, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { CatalogPicker, catalogPhoto, photoData } from "./ProductMedia";
import { DetailCard, DetailForm } from "./DetailPage";
import { API_BASE, api } from "../lib/api";
import { EmptyLine } from "../components/EmptyLine";
import { StatusBadge } from "../components/StatusBadge";
import { formatTime, shortId } from "../lib/format";

export function MainImageView({
  tasks,
  busy,
  setBusy,
  setNotice,
  refreshAll,
  readOnly = false
}: {
  tasks: ProductTask[];
  busy: string;
  setBusy: (value: string) => void;
  setNotice: (value: string) => void;
  refreshAll: () => Promise<void>;
  readOnly?: boolean;
}) {
  const [keyword,setKeyword]=useState("");
  const visibleTasks=tasks.filter(t=>[t.product_name,t.product_category,t.prompt].join(" ").toLowerCase().includes(keyword.trim().toLowerCase()));
  const [productName, setProductName] = useState("");
  const [productCategory, setProductCategory] = useState("");
  const [ratio, setRatio] = useState("1:1");
  const [resolution, setResolution] = useState("1k");
  const [dimensions, setDimensions] = useState<Record<string, string>>({});
  const [prompt, setPrompt] = useState("");
  const [editing,setEditing]=useState(false);
  const [detail,setDetail]=useState(false);
  const [detailOpened,setDetailOpened]=useState(false);
  const [photo,setPhoto]=useState("");
  const [styles,setStyles]=useState<string[]>([]);
  const [reading,setReading]=useState(false);
  const readPhoto=async (get:()=>Promise<string>,style=false)=>{
    setReading(true);
    try {
      const url=await get();
      if(style)setStyles(prev=>[...prev,url].slice(0,4));
      else setPhoto(url);
    } catch(e){setNotice((e as Error).message)}
    finally{setReading(false)}
  };
  const generating = busy === "main-image-generate" || tasks.some(
    task => busy === task.id || ["running", "pending"].includes(task.main_image_status ?? "")
  );
  useEffect(() => {
    if (!generating) return;
    const timer = window.setTimeout(() => void refreshAll(), 4000);
    return () => window.clearTimeout(timer);
  }, [generating, tasks, refreshAll]);

  const generate = async () => {
    if (!productName.trim()) {
      setNotice("请填写商品名称");
      return;
    }
    setBusy("main-image-generate");
    try {
      const result = await api<{ task: ProductTask; workflow: Record<string, unknown> }>("/api/product-tasks/main-image", {
        method: "POST",
        body: JSON.stringify({
          product_name: productName,
          product_category: productCategory,
          main_image_ratio: ratio,
          main_image_resolution: resolution,
          ...(editing ? {product_image:photo,style_images:styles}:{}),
          prompt
        })
      });
      setNotice(result.workflow.status === "success" ? "主图生成完成" : "已生成占位主图，请配置图片 API 后生成真实主图");
      setProductName("");
      setProductCategory("");
      setPrompt("");
      setStyles([]);setPhoto("");
      await refreshAll();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "主图生成失败");
      await refreshAll();
    } finally {
      setBusy("");
    }
  };

  const rerun = async (task: ProductTask) => {
    setBusy(task.id);
    try {
      await api(`/api/product-tasks/${task.id}/generate-main-image`, { method: "POST" });
      await refreshAll();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "重新生成失败");
      await refreshAll();
    } finally {
      setBusy("");
    }
  };

  const deleteTask = async (task: ProductTask) => {
    const kind = task.detail ? "详情页" : "主图";
    const confirmed = window.confirm(`删除${kind}任务「${task.product_name || task.id}」？生成图片文件也会一起删除，运行记录会保留。`);
    if (!confirmed) return;
    setBusy(`delete-${task.id}`);
    try {
      await api(`/api/product-tasks/${task.id}`, { method: "DELETE" });
      setNotice(kind+"任务已删除");
      await refreshAll();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "删除任务失败");
    } finally {
      setBusy("");
    }
  };

  return (
    <div className="stack">
      {!readOnly ? <section className="panel">
        <div className="panel-head">
          <div className="media-modes image-tabs">
            <button aria-pressed={!detail} onClick={()=>setDetail(false)}>主图</button>
            <button aria-pressed={detail} onClick={()=>{setDetailOpened(true);setDetail(true)}}>详情页</button>
          </div>
          <span>{detail?"整套生成 · 分屏审稿":"一键生成主图"}</span>
        </div>
        <div hidden={!detail}>
          {detailOpened&&<DetailForm {...{busy,setBusy,setNotice,refreshAll}}/>}
        </div>
        <div hidden={detail}>
        <div className="media-modes">
          {["文生图","图生图"].map((t,i)=><button key={t} aria-pressed={editing===!!i} disabled={!!busy||reading} onClick={()=>setEditing(!!i)}>{t}</button>)}
        </div>
        {editing && <fieldset className="media-box" disabled={reading||!!busy}>
          <CatalogPicker onPick={p=>{setProductName(p.name);setProductCategory(p.category);setPhoto("");void readPhoto(()=>catalogPhoto(p.sku))}}/>
          <label className="field"><span>商品原图 · 必填</span><input type="file" accept="image/jpeg,image/png,image/webp" onChange={e=>{const f=e.target.files?.[0];if(f)void readPhoto(()=>photoData(f));e.target.value=""}}/></label>
          <label className="field"><span>风格参考 · 选填，最多 4 张</span><input type="file" disabled={styles.length>=4} accept="image/jpeg,image/png,image/webp" multiple onChange={async e=>{
            const files=Array.from(e.target.files||[]).slice(0,4-styles.length);e.target.value="";
            for(const f of files)await readPhoto(()=>photoData(f),true);
          }}/></label>
          <div className="media-strip">
            {[photo,...styles].map((url,i)=>url&&<button key={i} onClick={()=>i?setStyles(styles.filter((_,k)=>k!==i-1)):setPhoto("")} title="移除"><img src={url} alt={i?"风格参考":"商品原图"}/>{i?"参考 "+i:"商品"} ×</button>)}
            <small>{reading?"正在读取图片…":"提交后图片会发送到已配置的生图服务。以商品原图为主体，参考图仅借鉴构图与光影。"}</small>
          </div>
        </fieldset>}
        <div className="main-image-form">
          <label className="field">
            <span>商品名称</span>
            <input value={productName} onChange={(event) => setProductName(event.target.value)} placeholder="例如 便携式咖啡机" />
          </label>
          <label className="field">
            <span>商品分类</span>
            <input value={productCategory} onChange={(event) => setProductCategory(event.target.value)} placeholder="例如 小家电 / 户外用品" />
          </label>
          <label className="field">
            <span>主图比例</span>
            <select value={ratio} onChange={(event) => setRatio(event.target.value)}>
              <option value="1:1">1:1</option>
              <option value="4:3">4:3</option>
              <option value="3:4">3:4</option>
              <option value="16:9">16:9</option>
            </select>
          </label>
          <label className="field">
            <span>分辨率</span>
            <select value={resolution} onChange={(event) => setResolution(event.target.value)}>
              <option value="1k">1K</option>
              <option value="2k">2K</option>
              <option value="4k">4K</option>
            </select>
          </label>
          <label className="field main-image-prompt">
            <span>生成提示词</span>
            <textarea
              value={prompt}
              onChange={(event) => setPrompt(event.target.value)}
              placeholder="例如 白底电商主图，突出产品质感，柔和自然阴影，适合跨境平台展示"
            />
          </label>
          <button className="button primary fit" onClick={generate} disabled={!!busy || reading || (editing&&!photo)}>
            {busy === "main-image-generate" ? <Loader2 className="spin" size={16} /> : <ImageIcon size={16} />}
            一键生成主图
          </button>
        </div>
        </div>
      </section> : null}

      <section className="panel">
        <div className="panel-head">
          <h2>历史记录</h2>
          <span>{visibleTasks.length} / {tasks.length}</span><input type="search" aria-label="搜索生成记录" placeholder="商品名称、分类或提示词" value={keyword} onChange={e=>setKeyword(e.target.value)}/>
        </div>
        {visibleTasks.length ? (
          <div className="product-task-grid">
            {visibleTasks.map((task) => task.detail ? (
              <DetailCard key={task.id} {...{task,readOnly,busy,setBusy,setNotice,refreshAll}} remove={()=>void deleteTask(task)}/>
            ) : (
              <article className="product-task-card" key={task.id}>
                <div className="product-image-preview">
                  {task.main_image_url ? (
                    <a href={`${API_BASE}${task.main_image_url}`} target="_blank" rel="noreferrer" title="查看原图">
                      <img src={`${API_BASE}${task.main_image_url}`} alt={task.product_name || "主图"}
                        onLoad={({ currentTarget }) => {
                          const size = `${currentTarget.naturalWidth} × ${currentTarget.naturalHeight} px`;
                          const url = task.main_image_url;
                          if (url) setDimensions(previous => ({ ...previous, [url]: size }));
                        }} />
                    </a>
                  ) : (
                    <ImageIcon size={42} />
                  )}
                </div>
                <div className="product-task-body">
                  <div className="tool-card-head">
                    <div>
                      <strong>{task.product_name || "-"}</strong>
                      <span>{task.product_category || "未填写分类"}</span>
                    </div>
                    <StatusBadge status={busy === task.id ? "running" : task.main_image_status || "unknown"} />
                  </div>
                  {task.prompt && <details><summary>查看提示词</summary><p>{task.prompt}</p></details>}
                  <div className="tool-meta">
                    <span>主图</span>
                    <span>{task.main_image_ratio || "1:1"}</span>
                    {!!task.has_reference && <span>图生图</span>}
                    {task.main_image_resolution && <span>{task.main_image_resolution.toUpperCase()}</span>}
                    {task.main_image_url && dimensions[task.main_image_url] && <span>{dimensions[task.main_image_url]}</span>}
                    <span>{formatTime(task.updated_at)}</span>
                    <span>{shortId(task.id)}</span>
                  </div>
                  {task.error_message && busy !== task.id ? <p className="error-text">{task.error_message}</p> : null}
                  {!readOnly ? <div className="action-row">
                    <button className="button secondary fit" onClick={() => rerun(task)} disabled={!!busy || ["pending", "running"].includes(task.main_image_status ?? "")}>
                      {busy === task.id ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
                      重新生成
                    </button>
                    <button className="button danger fit" onClick={() => deleteTask(task)} disabled={busy === task.id || busy === `delete-${task.id}`}>
                      {busy === `delete-${task.id}` ? <Loader2 className="spin" size={16} /> : <Trash2 size={16} />}
                      删除
                    </button>
                  </div> : null}
                </div>
              </article>
            ))}
          </div>
        ) : (
          <EmptyLine text={keyword?"没有匹配的生成记录":"暂无生成记录"} />
        )}
      </section>
    </div>
  );
}
