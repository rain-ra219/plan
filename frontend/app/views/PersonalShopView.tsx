"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { ArrowRight, Check, ChevronDown, ClipboardList, Download, FileText, ImagePlus, Loader2, Package, Plus, RefreshCw, Search, Sparkles, Wallet, X } from "lucide-react";
import { api, API_BASE, apiErrorMessage, apiHeaders } from "../lib/api";
import { formatTime } from "../lib/format";
import { PERSONAL_SHOP_ROOT as root, assetKinds, downloadShopFile, draftKinds, draftStatuses, emptyOrder, emptyProduct, expenseCategories, orderInput, orderIssues, orderStatuses, productInput, productStatuses, safeShopFilename, shopFileSize, shopMoney, shopToday, type DraftKind, type ProductInput, type ShopAsset, type ShopDetail, type ShopDraft, type ShopExpense, type ShopOrder, type ShopOrderInput, type ShopOverview, type ShopProduct, type ShopImages, type ShopImageTask } from "../lib/personalShop";
import "./personal-shop.css";

type Perform = (label: string, work: () => Promise<void>) => Promise<boolean>;
type DirtyReporter = (key: string, dirty: boolean) => void;
const NEW = "__new__";
const panes = { product: "商品资料", costs: "成本与订单", content: "内容发布", review: "复盘" };
type Pane = keyof typeof panes;
const messageOf = (error: unknown) => error instanceof Error ? error.message : "操作未完成，请重试。";

function useDirtyFlag(key: string, dirty: boolean, report: DirtyReporter) {
  useEffect(() => { report(key, dirty); return () => report(key, false); }, [key, dirty, report]);
}
async function authenticatedFile(path: string): Promise<Blob> {
  const response = await fetch(`${API_BASE}${path}`, { credentials: "include", headers: apiHeaders() });
  if (!response.ok) throw new Error(apiErrorMessage(await response.json().catch(() => ({})), response.status));
  return response.blob();
}

export function PersonalShopView({ refreshVersion = 0, onDirtyChange }: { refreshVersion?: number; onDirtyChange?: (value: boolean) => void }) {
  const [overview, setOverview] = useState<ShopOverview | null>(null);
  const [selected, setSelected] = useState("");
  const [detail, setDetail] = useState<ShopDetail | null>(null);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, localNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [dirty, setDirty] = useState(false);
  const [newDirtyMap, setNewDirtyMap] = useState<Record<string, boolean>>({});
  const lock = useRef(false);
  const overviewRequest = useRef(0);
  const detailRequest = useRef(0);
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const notify = useCallback((value: string) => { localNotice(value); }, []);
  const reloadOverview = useCallback(async () => {
    const request = ++overviewRequest.current;
    const result = await api<ShopOverview>(`${root}/overview`);
    if (request !== overviewRequest.current) return;
    setOverview(result);
    setSelected(current => current === NEW || result.products.some(product => product.id === current) ? current : result.products[0]?.id || "");
  }, []);
  const reloadDetail = useCallback(async (id: string) => {
    const request = ++detailRequest.current;
    if (!id || id === NEW) return;
    setDetailLoading(true);
    try {
      const result = await api<ShopDetail>(`${root}/products/${encodeURIComponent(id)}`);
      if (request === detailRequest.current && selectedRef.current === id) setDetail(result);
    } finally { if (request === detailRequest.current) setDetailLoading(false); }
  }, []);
  useEffect(() => {
    setLoading(true);
    void reloadOverview().catch(error => setError(messageOf(error))).finally(() => setLoading(false));
    return () => { overviewRequest.current++; };
  }, [reloadOverview, refreshVersion]);
  useEffect(() => {
    setDetail(null); setError(""); setDirty(false); setDetailLoading(false);
    void reloadDetail(selected).catch(error => setError(messageOf(error)));
    return () => { detailRequest.current++; };
  }, [selected, reloadDetail]);
  useEffect(() => {
    if (!dirty) return;
    const guard = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [dirty]);
  useEffect(() => { onDirtyChange?.(dirty || !!busy); return () => onDirtyChange?.(false); }, [dirty, busy, onDirtyChange]);
  useEffect(() => { if (selected === NEW) setDirty(Object.values(newDirtyMap).some(Boolean)); }, [selected, newDirtyMap]);
  const perform = useCallback<Perform>(async (label, work) => {
    if (lock.current) return false;
    lock.current = true; setBusy(label); setError(""); localNotice("");
    try { await work(); return true; }
    catch (error) { setError(messageOf(error)); return false; }
    finally { lock.current = false; setBusy(""); }
  }, []);
  const select = (id: string) => {
    if (busy || id === selected) return;
    if (dirty && !window.confirm("当前还有未保存的填写内容。切换商品会放弃这些修改，仍要切换吗？")) return;
    setSelected(id); localNotice("");
  };
  const reload = useCallback(async () => {
    const id = selectedRef.current;
    await Promise.all([reloadOverview(), id && id !== NEW ? reloadDetail(id) : Promise.resolve()]);
  }, [reloadDetail, reloadOverview]);
  const products = useMemo(() => (overview?.products || []).filter(product =>
    (filter === "all" || product.status === filter) && [product.name, product.sku, product.supplier, product.variant].some(value => (value || "").toLowerCase().includes(query.trim().toLowerCase()))
  ), [overview, query, filter]);
  const current = detail?.product.id === selected ? detail : null;
  const createReporter = useCallback<DirtyReporter>((key, value) => setNewDirtyMap(current => current[key] === value ? current : { ...current, [key]: value }), []);

  return <div className="ps-workbench">
    <section className="ps-hero">
      <div className="ps-hero-copy"><span className="ps-eyebrow"><span />个人店 · 小成本试款</span><h2>先让一款商品，走完一次小试卖。</h2><p>把货源、实拍、内容和每笔花费放在一起，知道下一步做什么。</p><div className="ps-hero-steps"><span><b>01</b>录入真实资料</span><ArrowRight size={13} /><span><b>02</b>准备素材与内容</span><ArrowRight size={13} /><span><b>03</b>记订单，做复盘</span></div></div>
      <button className="ps-button ps-primary" disabled={!!busy} onClick={() => select(NEW)}><Plus size={17} />录入商品</button>
    </section>
    <div className="ps-summary" aria-label="试卖概况"><Metric label="准备与试卖商品" value={overview?.summary.products_count ?? "—"} hint={`${overview?.summary.testing_count ?? 0} 款试卖中`} icon={<Package size={18} />} /><Metric label="待发货订单" value={overview?.summary.pending_orders ?? "—"} hint="按手动记录的最新状态" icon={<ClipboardList size={18} />} /><Metric label="需要处理的售后" value={overview?.summary.issue_orders ?? "—"} hint="破损、退款与补发记录" icon={<FileText size={18} />} /><Metric label="已记录试款支出" value={overview ? shopMoney(overview.summary.trial_expenses) : "—"} hint="拿样、内容、推广等实际花费" icon={<Wallet size={18} />} /></div>
    {error && <div className="ps-message ps-error" role="alert"><span>{error}</span><button aria-label="关闭错误提示" onClick={() => setError("")}><X size={16} /></button></div>}
    {notice && <div className="ps-message" role="status"><Check size={16} /><span>{notice}</span></div>}
    {busy && <div className="ps-working" role="status"><Loader2 className="spin" size={15} />{busy}…请稍候，填写内容会保留。</div>}
    <div className="ps-layout">
      <aside className="ps-catalog">
        <div className="ps-section-head"><h3>我的商品 <span>{overview?.products.length ?? 0}</span></h3><button className="ps-icon-button" title="刷新商品列表" aria-label="刷新商品列表" disabled={!!busy || loading} onClick={() => void perform("刷新商品列表", reloadOverview)}><RefreshCw size={16} /></button></div>
        <label className="ps-search"><Search size={16} /><input aria-label="搜索商品" value={query} onChange={event => setQuery(event.target.value)} placeholder="名称、编码或供应商" /></label>
        <select className="ps-filter" aria-label="筛选商品状态" value={filter} onChange={event => setFilter(event.target.value)}><option value="all">全部状态</option>{Object.entries(productStatuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
        <div className="ps-product-list">{loading && !overview ? <div className="ps-small-empty"><Loader2 className="spin" size={20} />读取商品中</div> : products.map(product => <button key={product.id} disabled={!!busy} className={`ps-product-item ${selected === product.id ? "active" : ""}`} onClick={() => select(product.id)}><span className="ps-product-monogram"><Package size={20} /></span><span className="ps-product-copy"><strong>{product.name}</strong><span>{product.variant || product.sku || "规格待补充"}</span><small><i className={`ps-dot ${product.status}`} />{productStatuses[product.status]}<em>{shopMoney(product.sale_price)}</em></small></span></button>)}{!loading && !products.length && <div className="ps-small-empty">{overview?.products.length ? "没有找到匹配的商品" : "还没有商品，从一款开始就好。"}</div>}</div>
        <button className="ps-button ps-add" disabled={!!busy} onClick={() => select(NEW)}><Plus size={16} />新增一款商品</button><p className="ps-local-note">本地试款记录 · 平台订单与发布手动维护</p>
      </aside>
      <main className="ps-main">
        {selected === NEW ? <section className="ps-card"><div className="ps-section-head"><div><span className="ps-eyebrow">第一步</span><h3>先录入一款你准备试卖的商品</h3><p>只填名称也能保存。拿样后，再补实测资料和实际成本。</p></div></div><ProductEditor product={null} busy={!!busy} perform={perform} reportDirty={createReporter} onSave={async input => { const result = await api<ShopProduct>(`${root}/products`, { method: "POST", body: JSON.stringify(input) }); setDirty(false); setSelected(result.id); await reloadOverview(); notify("商品已保存。下一步补充实拍素材，再准备第一篇内容。"); return result; }} /></section>
          : !selected && !loading ? <section className="ps-first-empty"><span className="ps-empty-icon"><Package size={34} strokeWidth={1.4} /></span><span className="ps-eyebrow">从这里开始</span><h3>第一步，录入商品。</h3><p>把 1688 货源链接和真实商品资料记下来。<br />这一款的素材、支出和试卖结果，会在这里慢慢积累。</p><button className="ps-button ps-primary" onClick={() => select(NEW)}><Plus size={17} />录入第一款商品</button><div className="ps-empty-foot">先做一款，先记真实数据。</div></section>
            : current ? <ProductWorkspace key={selected} detail={current} modelReady={overview?.model_ready || false} modelName={overview?.model_name || ""} busy={!!busy} perform={perform} reload={reload} notify={notify} onDirty={setDirty} />
              : <section className="ps-card ps-loading">{detailLoading || loading ? <><Loader2 size={24} className="spin" /><p>正在读取商品资料…</p></> : <><p>商品资料暂未读取成功，填写其他商品前可先重试。</p><button className="ps-button" disabled={!!busy || !selected} onClick={() => void perform("读取商品", () => reloadDetail(selected))}><RefreshCw size={16} />重新读取</button></>}</section>}
      </main>
    </div>
  </div>;
}

function Metric({ label, value, hint, icon }: { label: string; value: string | number; hint: string; icon?: React.ReactNode }) {
  return <div className="ps-metric"><span>{icon}{label}</span><strong>{value}</strong><small>{hint}</small></div>;
}

function ProductEditor({ product, busy, perform, reportDirty, onSave }: { product: ShopProduct | null; busy: boolean; perform: Perform; reportDirty: DirtyReporter; onSave: (input: ProductInput) => Promise<ShopProduct> }) {
  const [form, setForm] = useState<ProductInput>(() => product ? productInput(product) : emptyProduct());
  const [baseline, setBaseline] = useState(() => JSON.stringify(form));
  const dirty = JSON.stringify(form) !== baseline;
  useDirtyFlag("product", dirty, reportDirty);
  const update = <K extends keyof ProductInput>(key: K, value: ProductInput[K]) => setForm(current => ({ ...current, [key]: value }));
  const text = (key: keyof ProductInput, label: string, placeholder = "", wide = false) => <label className={wide ? "ps-wide" : ""} key={key}>{label}<input value={String(form[key] ?? "")} onChange={event => update(key, event.target.value as never)} placeholder={placeholder} maxLength={{ source_url: 2000, supplier: 120, sku: 80, variant: 200, category: 80, material: 200, dimensions: 200 }[key as string] || 200} /></label>;
  const area = (key: "facts" | "after_sales" | "package_contents", label: string, placeholder: string) => <label className="ps-wide">{label}<textarea rows={3} value={form[key]} maxLength={{ facts: 4000, after_sales: 2000, package_contents: 500 }[key]} onChange={event => update(key, event.target.value)} placeholder={placeholder} /></label>;
  const amount = (key: "purchase_price" | "sale_price" | "packaging_cost" | "shipping_cost" | "trial_budget", label: string) => <label key={key}>{label}（元）<input type="number" min="0" step="0.01" inputMode="decimal" value={form[key] ?? ""} placeholder="未知可留空" onChange={event => update(key, event.target.value === "" ? null : event.target.value)} /></label>;
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    await perform("保存商品资料", async () => { const saved = await onSave(form); const next = productInput(saved); setForm(next); setBaseline(JSON.stringify(next)); });
  };
  return <form className="ps-form" onSubmit={event => void submit(event)}><fieldset disabled={busy}>
    <SupplierImport busy={busy} perform={perform} reportDirty={reportDirty} onApply={fields => setForm(current => {
      const next = { ...current };
      for (const [key, value] of Object.entries(fields)) {
        if (key in next && (next[key as keyof ProductInput] === "" || next[key as keyof ProductInput] === null)) Object.assign(next, { [key]: value });
      }
      return next;
    })} />
    <div className="ps-form-grid"><label className="ps-wide">商品名称 <span className="ps-required">*</span><input required maxLength={120} value={form.name} onChange={event => update("name", event.target.value)} placeholder="填写你的真实商品名称" /></label>{text("source_url", "1688 / 货源链接", "粘贴商品来源链接，暂不自动抓取", true)}{text("supplier", "供应商", "店铺或厂家名称")}{text("sku", "自己的商品编码", "选填，方便记订单")}{text("variant", "当前规格 / 款式", "同一规格单独记录更好核算")}{text("category", "商品类别", "按实际商品填写")}<label>试款状态<select value={form.status} onChange={event => update("status", event.target.value as ProductInput["status"])}>{Object.entries(productStatuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label><label>供货方式<select value={form.fulfillment} onChange={event => update("fulfillment", event.target.value as ProductInput["fulfillment"])}><option value="undecided">还未确定</option><option value="self">自己备货发货</option><option value="dropship">供应商一件代发</option></select></label></div>
    <details className="ps-form-details" open={!!product}><summary>补充商品事实与售后约定<ChevronDown size={15} /></summary><div className="ps-form-grid">{text("material", "实际材质", "只填已核实信息")}{text("dimensions", "尺寸 / 容量", "注明实测或供应商标注")}{area("package_contents", "包装内包含什么", "商品、配件、数量等；不确定的先留空")}{area("facts", "已经核实的特点与注意事项", "写明信息来源；釉色、开片、耐热性等请逐项核实")}
    <label>预计备货 / 发货天数<input type="number" min="0" max="365" step="1" value={form.lead_days ?? ""} placeholder="未确认留空" onChange={event => update("lead_days", event.target.value === "" ? null : Number(event.target.value))} /></label><label>供应商素材使用许可<select value={form.material_permission} onChange={event => update("material_permission", event.target.value as ProductInput["material_permission"])}><option value="unknown">还未确认</option><option value="confirmed">已与权利方确认</option></select></label>{area("after_sales", "破损、退货、补发的处理约定", "记录已确认的供应商约定；不要在未确认前对顾客作保证")}</div></details>
    <details className="ps-form-details"><summary>填写价格与试款预算<ChevronDown size={15} /></summary><p className="ps-muted">这里是单件计划成本。实际支出和订单成本在“成本与订单”单独记账。</p><div className="ps-form-grid ps-three">{amount("purchase_price", "单件进货价")}{amount("sale_price", "计划售价")}{amount("packaging_cost", "单件包装费")}{amount("shipping_cost", "预计单件运费")}{amount("trial_budget", "本款试款预算")}</div></details>
    <div className="ps-form-footer"><span>{dirty ? "有未保存的填写内容" : product ? "已保存的商品资料" : "未知信息可留空，之后继续补充"}</span><div>{dirty && <button className="ps-button" type="button" onClick={() => setForm(JSON.parse(baseline) as ProductInput)}>还原填写</button>}<button className="ps-button ps-primary" type="submit" disabled={!form.name.trim() || (!!product && !dirty)}><Check size={16} />{product ? "保存商品资料" : "保存这款商品"}</button></div></div>
  </fieldset></form>;
}

const importLabels: Partial<Record<keyof ProductInput, string>> = { name: "商品名称", sku: "商品编码", source_url: "货源链接", supplier: "供应商", variant: "规格", category: "类别", material: "材质", dimensions: "尺寸", package_contents: "包装内容", facts: "商品事实", after_sales: "售后", purchase_price: "单件进货价", sale_price: "计划售价", packaging_cost: "包装费", shipping_cost: "运费", trial_budget: "试款预算", lead_days: "交期" };
type ImportPreview = { fields: Partial<ProductInput>; unparsed: string[]; warnings: string[] };
function SupplierImport({ busy, perform, reportDirty, onApply }: { busy: boolean; perform: Perform; reportDirty: DirtyReporter; onApply: (fields: Partial<ProductInput>) => void }) {
  const [text, setText] = useState("");
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [applied, setApplied] = useState(false);
  useDirtyFlag("supplier-import", !!text && !applied, reportDirty);
  return <details className="ps-form-details ps-import"><summary>粘贴供应商资料，辅助填写<ChevronDown size={15} /></summary><p className="ps-muted">从 1688 或供应商资料复制后，整理成“材质：陶瓷”这样的逐行标签。先预览，再填入空白字段；已有内容保留。</p><label>供应商原始资料<textarea rows={6} maxLength={30000} value={text} placeholder={"商品名称：\n供应商：\n规格：\n材质：\n尺寸：\n拿货价：\n售后："} onChange={event => { setText(event.target.value); setPreview(null); setApplied(false); }} /></label><div className="ps-actions"><button type="button" className="ps-button" disabled={busy || !text.trim()} onClick={() => void perform("识别粘贴资料", async () => { setPreview(await api<ImportPreview>(`${root}/import-preview`, { method: "POST", body: JSON.stringify({ text }) })); setApplied(false); })}>预览识别结果</button>{text && <button type="button" className="ps-button" onClick={() => { setText(""); setPreview(null); setApplied(false); }}>清空粘贴内容</button>}</div>{preview && <div className="ps-import-result"><div className="ps-table-wrap"><table className="ps-table"><thead><tr><th>可填写字段</th><th>识别内容（待核对）</th></tr></thead><tbody>{Object.entries(preview.fields).map(([key, value]) => <tr key={key}><td>{importLabels[key as keyof ProductInput] || key}</td><td>{String(value)}</td></tr>)}{!Object.keys(preview.fields).length && <tr><td colSpan={2}>未识别到明确字段，请按上方标签整理后重试。</td></tr>}</tbody></table></div>{preview.warnings.map((warning, index) => <p className="ps-muted" key={index}>{warning}</p>)}{!!preview.unparsed.length && <details><summary>仍需人工核对的原文（{preview.unparsed.length} 行）</summary><pre>{preview.unparsed.join("\n")}</pre></details>}<div className="ps-actions"><button type="button" className="ps-button ps-primary" disabled={busy || applied || !Object.keys(preview.fields).length} onClick={() => { onApply(preview.fields); setApplied(true); }}>填入空白字段</button><span className="ps-muted">{applied ? "已辅助填写。核对表单后点击保存商品。" : "本次识别不会联网、保存商品或上架。"}</span></div></div>}</details>;
}

function ProductWorkspace({ detail, modelReady, modelName, busy, perform, reload, notify, onDirty }: { detail: ShopDetail; modelReady: boolean; modelName: string; busy: boolean; perform: Perform; reload: () => Promise<void>; notify: (value: string) => void; onDirty: (value: boolean) => void }) {
  const [pane, setPane] = useState<Pane>("product");
  const [dirtyMap, setDirtyMap] = useState<Record<string, boolean>>({});
  const reportDirty = useCallback<DirtyReporter>((key, value) => setDirtyMap(current => current[key] === value ? current : { ...current, [key]: value }), []);
  useEffect(() => { onDirty(Object.values(dirtyMap).some(Boolean)); }, [dirtyMap, onDirty]);
  const product = detail.product;
  return <>
    <header className="ps-product-header"><div><span className={`ps-tag ${product.status}`}>{productStatuses[product.status]}</span><h3>{product.name}</h3><p>{[product.variant, product.supplier].filter(Boolean).join(" · ") || "补齐实物与供应商资料，再开始试卖。"}</p></div><button className="ps-button" disabled={busy} onClick={() => void perform("导出本款资料", async () => { downloadShopFile(await authenticatedFile(`${root}/products/${product.id}/export`), `${safeShopFilename(product.name)}-试款资料.md`); notify("已导出本款资料，可核对后手动使用。"); })}><Download size={15} />导出资料</button></header>
    <nav className="ps-tabs" aria-label="商品工作区">{Object.entries(panes).map(([key, label]) => <button key={key} aria-current={pane === key ? "page" : undefined} className={pane === key ? "active" : ""} onClick={() => setPane(key as Pane)}>{label}{key === "costs" && detail.review.pending_count > 0 && <span>{detail.review.pending_count}</span>}</button>)}</nav>
    {pane === "product" && !!product.readiness?.length && <div className="ps-help ps-warm"><strong>准备上架前，先补齐这些资料</strong><p>{product.readiness.join("；")}。</p></div>}
    {pane === "costs" && !!detail.review.todos?.length && <section className="ps-help"><strong>按订单记录，需要继续处理</strong><ul>{detail.review.todos.map((todo, index) => <li key={`${todo.order_id}-${index}`}>{todo.order_no}：{todo.message}</li>)}</ul></section>}
    <div hidden={pane !== "product"}><section className="ps-card"><div className="ps-section-head"><div><h3>把事实记清楚</h3><p>内容草稿只使用这里保存的资料。资料更新后，旧草稿需要重新核对。</p></div></div><ProductEditor product={product} busy={busy} perform={perform} reportDirty={reportDirty} onSave={async input => { const saved = await api<ShopProduct>(`${root}/products/${product.id}`, { method: "PUT", body: JSON.stringify(input) }); await reload(); notify("商品资料已保存。若已有草稿，请核对是否需要更新。"); return saved; }} /></section><AssetPanel product={product} busy={busy} perform={perform} notify={notify} reportDirty={reportDirty} /></div>
    <div hidden={pane !== "costs"}><CostsPanel detail={detail} busy={busy} perform={perform} reload={reload} notify={notify} reportDirty={reportDirty} /></div>
    <div hidden={pane !== "content"}><ContentPanel detail={detail} modelReady={modelReady} modelName={modelName} busy={busy} perform={perform} reload={reload} notify={notify} reportDirty={reportDirty} /></div>
    <div hidden={pane !== "review"}><ReviewPanel detail={detail} busy={busy} perform={perform} reload={reload} notify={notify} reportDirty={reportDirty} /></div>
  </>;
}

function AssetPanel({ product, busy, perform, notify, reportDirty }: { product: ShopProduct; busy: boolean; perform: Perform; notify: (value: string) => void; reportDirty: DirtyReporter }) {
  const [assets, setAssets] = useState<ShopAsset[]>([]);
  const [files, setFiles] = useState<File[]>([]);
  const [kind, setKind] = useState<ShopAsset["kind"]>("photo");
  const [label, setLabel] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [sceneAssetId, setSceneAssetId] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const request = useRef(0);
  useDirtyFlag("assets", files.length > 0 || !!label, reportDirty);
  const reload = useCallback(async () => {
    const current = ++request.current;
    const result = await api<ShopAsset[]>(`${root}/products/${product.id}/assets`);
    if (current === request.current) setAssets(result);
  }, [product.id]);
  useEffect(() => { void reload().catch(error => setError(messageOf(error))).finally(() => setLoading(false)); return () => { request.current++; }; }, [reload]);
  const upload = async () => {
    const remaining = [...files];
    const success = await perform("保存原始素材", async () => {
      setError("");
      for (const file of files) {
        const data = new FormData(); data.append("file", file); data.append("kind", kind); data.append("label", label);
        const asset = await api<ShopAsset>(`${root}/products/${product.id}/assets`, { method: "POST", body: data });
        setAssets(current => [asset, ...current.filter(item => item.id !== asset.id)]);
        remaining.shift(); setFiles([...remaining]);
      }
      setLabel(""); if (fileInput.current) fileInput.current.value = "";
      notify("原始素材已保存。图片和视频各自保留，不会自动合成 Live。");
    });
    if (!success) setError("未完成的文件仍保留在待上传列表，可重试。已成功保存的文件不会重复上传。");
  };
  return <section className="ps-card"><div className="ps-section-head"><div><h3><ImagePlus size={18} />实拍与 Live 原始素材</h3><p>先保留商品本来的样子，再考虑场景图。</p></div><span className="ps-count">{assets.length} 个文件</span></div><div className="ps-help">Live 的照片与配套视频请一并选择、分别保存；这里保存原件，不会把普通照片变成 Live。AI 场景图需核对商品釉色、比例与细节。</div><fieldset className="ps-fieldset" disabled={busy}><div className="ps-form-grid"><label>素材种类<select value={kind} onChange={event => setKind(event.target.value as ShopAsset["kind"])}>{Object.entries(assetKinds).map(([value, title]) => <option key={value} value={value}>{title}</option>)}</select></label><label>这批素材说明<input value={label} maxLength={100} placeholder="选填，如实测尺寸、杯口细节" onChange={event => setLabel(event.target.value)} /></label><label className="ps-wide ps-upload"><ImagePlus size={23} /><span>选择手机实拍图片或视频</span><small>支持 JPG / PNG / WebP / HEIC / HEIF / MOV / MP4，单个不超过 40MB</small><input ref={fileInput} type="file" multiple accept=".jpg,.jpeg,.png,.webp,.heic,.heif,.mov,.mp4" onChange={event => setFiles(Array.from(event.target.files || []))} /></label></div>{!!files.length && <p className="ps-muted">待保存：{files.map(file => `${file.name}（${shopFileSize(file.size)}）`).join("、")}</p>}<div className="ps-actions"><button className="ps-button ps-primary" disabled={!files.length} onClick={() => void upload()}><Plus size={16} />保存 {files.length || ""} 个原始文件</button>{!!files.length && <button className="ps-button" onClick={() => { setFiles([]); if (fileInput.current) fileInput.current.value = ""; }}>清空待上传</button>}</div></fieldset>{error && <p className="ps-inline-error" role="alert">{error}</p>}<div className="ps-asset-list">{assets.map(asset => <div className="ps-asset" key={asset.id}><span className="ps-asset-icon"><FileText size={18} /></span><div><strong>{asset.filename}</strong><small>{assetKinds[asset.kind]} · {shopFileSize(asset.size_bytes)}{asset.label ? ` · ${asset.label}` : ""}</small></div>{canUseScenePhoto(asset) && <button className="ps-button ps-compact" disabled={busy} onClick={() => setSceneAssetId(asset.id)}>用此实拍生成场景图</button>}<button className="ps-icon-button" title={`下载 ${asset.filename}`} aria-label={`下载 ${asset.filename}`} disabled={busy} onClick={() => void perform("下载素材", async () => downloadShopFile(await authenticatedFile(`${root}/assets/${asset.id}/file`), asset.filename))}><Download size={17} /></button></div>)}{!assets.length && <p className="ps-muted">{loading ? "正在读取素材…" : "还没有素材。先拍清尺寸、釉面和使用比例，就有了第一组素材。"}</p>}</div><ScenePanel product={product} assets={assets} selectedAssetId={sceneAssetId} onSelectAsset={setSceneAssetId} busy={busy} perform={perform} notify={notify} reportDirty={reportDirty} /></section>;
}

const canUseScenePhoto = (asset: ShopAsset) => asset.kind === "photo" && ["image/jpeg", "image/png", "image/webp"].includes(asset.content_type) && asset.size_bytes <= 8 * 1024 * 1024;
const imageStatuses: Record<string, string> = { pending: "等待处理", running: "正在生成", success: "已生成 · 待对照核对", partial_success: "部分完成 · 请核对原因", failed: "生成失败", skipped: "未执行" };

function ScenePanel({ product, assets, selectedAssetId, onSelectAsset, busy, perform, notify, reportDirty }: { product: ShopProduct; assets: ShopAsset[]; selectedAssetId: string; onSelectAsset: (value: string) => void; busy: boolean; perform: Perform; notify: (value: string) => void; reportDirty: DirtyReporter }) {
  const [images, setImages] = useState<ShopImages | null>(null);
  const [error, setError] = useState("");
  const [scene, setScene] = useState("");
  const [previewId, setPreviewId] = useState("");
  const request = useRef(0);
  useDirtyFlag("scene", !!scene, reportDirty);
  const eligible = assets.filter(canUseScenePhoto);
  const source = eligible.find(asset => asset.id === selectedAssetId);
  const hasActive = images?.tasks.some(task => ["pending", "running"].includes(task.status)) || false;
  const reloadImages = useCallback(async () => {
    const current = ++request.current;
    const result = await api<ShopImages>(`${root}/products/${product.id}/images`);
    if (current === request.current) { setImages(result); setError(""); }
  }, [product.id]);
  useEffect(() => { void reloadImages().catch(error => setError(messageOf(error))); return () => { request.current++; }; }, [reloadImages]);
  const generate = async () => {
    if (!source || !images?.ready || scene.trim().length < 2) return;
    const success = await perform("根据实拍生成场景图", async () => {
      await api(`${root}/products/${product.id}/images`, { method: "POST", body: JSON.stringify({ asset_id: source.id, scene, aspect_ratio: "3:4" }) }, { waitForJob: false });
      setScene("");
    });
    await reloadImages().catch(error => setError(messageOf(error)));
    if (success) notify("图片任务已提交。稍后刷新下方任务状态，完成后对照实拍核对成图。");
  };
  return <div className="ps-scene-panel"><div className="ps-section-head"><div><h3><Sparkles size={17} />用真实商品，准备一张场景图</h3><p>仅使用本款实拍照片作为主体；成图需要人工对照确认。</p></div><button className="ps-icon-button" title="刷新图片服务与任务状态" aria-label="刷新图片服务与任务状态" disabled={busy} onClick={() => void perform("刷新图片任务", reloadImages)}><RefreshCw size={16} /></button></div><fieldset className="ps-fieldset" disabled={busy}><div className="ps-form-grid"><label className="ps-wide">主体实拍<select value={source?.id || ""} onChange={event => onSelectAsset(event.target.value)}><option value="">选择 JPG / PNG / WebP 实拍（不超过 8MB）</option>{eligible.map(asset => <option key={asset.id} value={asset.id}>{asset.filename}{asset.label ? ` · ${asset.label}` : ""}</option>)}</select></label><label className="ps-wide">希望放入什么场景<textarea rows={2} maxLength={1000} value={scene} onChange={event => setScene(event.target.value)} placeholder="描述背景、家具、光线与构图；不要要求改变商品材质、颜色、器型或配件" /></label></div><div className="ps-actions"><button className="ps-button ps-primary" disabled={!source || !images?.ready || scene.trim().length < 2 || hasActive} onClick={() => void generate()}><Sparkles size={16} />生成 3:4 场景图</button><span className="ps-muted">按配置计费，点击才生成。</span></div></fieldset><p className="ps-muted ps-ai-note">{images?.ready ? "点击后，选中实拍和场景描述会发送给已配置的图片服务。保留真实商品细节是生成要求，并不保证每次输出完全一致。" : "尚未确认可用图片服务，当前无法生成；请在配置中心配置后刷新。"}{hasActive ? "本款已有任务在执行，完成后刷新状态。" : ""}</p>{error && <p className="ps-inline-error" role="alert">{error}</p>}
    {!!images?.tasks.length && <div className="ps-scene-tasks">{images.tasks.map(task => <article className="ps-scene-task" key={task.id}><div className="ps-section-head"><div><strong>{imageStatuses[task.status] || task.status}</strong><p>{formatTime(task.created_at)} · {assets.find(asset => asset.id === task.source_asset_id)?.filename || "关联实拍"}</p></div>{task.asset_id && <button className="ps-button ps-compact" disabled={busy} onClick={() => setPreviewId(previewId === task.id ? "" : task.id)}>{previewId === task.id ? "收起对照" : "与实拍对照"}</button>}</div>{task.error_message && <p className="ps-inline-error">{task.error_message}</p>}{task.product_revision !== product.revision && <p className="ps-inline-error">生成后商品资料有更新，请重新核对这张图是否仍适用。</p>}{previewId === task.id && task.asset_id && <SceneComparison task={task} productName={product.name} />}{task.asset_id && <div className="ps-actions"><button className="ps-button ps-compact" disabled={busy} onClick={() => void perform("下载待核对场景图", async () => downloadShopFile(await authenticatedFile(`/api/generated-assets/${task.asset_id}/file`), `${safeShopFilename(product.name)}-场景图-${task.id.slice(0, 6)}.png`))}><Download size={14} />下载成图（待核对）</button></div>}</article>)}</div>}<p className="ps-muted ps-ai-note">发布前对照原图核对釉色、比例、开片、杯口与配件；实拍首图不能替后续失真图背书。这里不会自动审核或发布图片。</p></div>;
}

function SceneComparison({ task, productName }: { task: ShopImageTask; productName: string }) {
  const [urls, setUrls] = useState<string[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const created: string[] = [];
    void Promise.all([authenticatedFile(`${root}/assets/${task.source_asset_id}/file`), authenticatedFile(`/api/generated-assets/${task.asset_id}/file`)]).then(blobs => {
      if (!active) return;
      created.push(...blobs.map(blob => URL.createObjectURL(blob))); setUrls(created);
    }).catch(error => { if (active) setError(messageOf(error)); });
    return () => { active = false; created.forEach(url => URL.revokeObjectURL(url)); };
  }, [task.asset_id, task.source_asset_id]);
  if (error) return <p className="ps-inline-error">对照图片暂未读取：{error}</p>;
  if (urls.length !== 2) return <p className="ps-muted">正在读取原图与成图…</p>;
  return <div className="ps-image-comparison"><figure><img src={urls[0]} alt={`${productName}原始实拍`} /><figcaption>原始实拍</figcaption></figure><figure><img src={urls[1]} alt={`${productName}AI场景图，需人工核对`} /><figcaption>AI 场景图 · 待核对</figcaption></figure></div>;
}

function CostsPanel({ detail, busy, perform, reload, notify, reportDirty }: PanelProps) {
  const product = detail.product;
  const [expense, setExpense] = useState({ category: "sample" as ShopExpense["category"], amount: "", note: "", spent_on: shopToday() });
  const [expenseEditingId, setExpenseEditingId] = useState("");
  const [expenseBaseline, setExpenseBaseline] = useState(() => JSON.stringify(expense));
  const [order, setOrder] = useState<ShopOrderInput>(emptyOrder);
  const [editingId, setEditingId] = useState("");
  const [orderBaseline, setOrderBaseline] = useState(() => JSON.stringify(order));
  const orderDirty = JSON.stringify(order) !== orderBaseline;
  const expenseDirty = JSON.stringify(expense) !== expenseBaseline;
  useDirtyFlag("expense", expenseDirty, reportDirty);
  useDirtyFlag("order", orderDirty, reportDirty);
  const editOrder = (record: ShopOrder) => {
    if (orderDirty && !window.confirm("订单表单还有未保存的内容。放弃后编辑另一笔订单吗？")) return;
    const next = orderInput(record); setEditingId(record.id); setOrder(next); setOrderBaseline(JSON.stringify(next));
  };
  const resetOrder = () => { const next = emptyOrder(); setEditingId(""); setOrder(next); setOrderBaseline(JSON.stringify(next)); };
  const resetExpense = () => { const next = { category: "sample" as ShopExpense["category"], amount: "", note: "", spent_on: shopToday() }; setExpenseEditingId(""); setExpense(next); setExpenseBaseline(JSON.stringify(next)); };
  const editExpense = (record: ShopExpense) => {
    if (expenseDirty && !window.confirm("支出表单还有未保存的内容。放弃后修改这笔支出吗？")) return;
    const next = { category: record.category, amount: record.amount, note: record.note, spent_on: record.spent_on }; setExpenseEditingId(record.id); setExpense(next); setExpenseBaseline(JSON.stringify(next));
  };
  const saveExpense = async (event: FormEvent) => {
    event.preventDefault();
    const success = await perform(expenseEditingId ? "修正实际支出" : "记录实际支出", async () => { await api(expenseEditingId ? `${root}/expenses/${expenseEditingId}` : `${root}/products/${product.id}/expenses`, { method: expenseEditingId ? "PUT" : "POST", body: JSON.stringify(expense) }); });
    if (success) { resetExpense(); await perform("刷新支出记录", reload); notify("支出已保存。拿样等试款支出与订单成本请避免重复记账。"); }
  };
  const saveOrder = async (event: FormEvent) => {
    event.preventDefault();
    const success = await perform(editingId ? "更新订单" : "记录订单", async () => { await api(editingId ? `${root}/orders/${editingId}` : `${root}/products/${product.id}/orders`, { method: editingId ? "PUT" : "POST", body: JSON.stringify(order) }); });
    if (success) { resetOrder(); await perform("刷新订单记录", reload); notify("订单已保存。实际退款、补发和成本变化，请继续更新这一笔。"); }
  };
  return <>
    <div className="ps-mini-metrics"><Metric label="单件计划进价" value={shopMoney(product.purchase_price)} hint="商品资料中的计划值" /><Metric label="计划售价" value={shopMoney(product.sale_price)} hint="不代表订单实际收入" /><Metric label="试款预算" value={shopMoney(product.trial_budget)} hint="拿样与内容等试款支出预算" /></div>
    <section className="ps-card"><div className="ps-section-head"><div><h3>{expenseEditingId ? "修正这一笔支出" : "先记钱花在哪里"}</h3><p>记录本款拿样、拍摄、推广等实际花费。</p></div></div><form className="ps-form" onSubmit={event => void saveExpense(event)}><fieldset disabled={busy}><div className="ps-form-grid ps-three"><label>支出类别<select value={expense.category} onChange={event => setExpense({ ...expense, category: event.target.value as ShopExpense["category"] })}>{Object.entries(expenseCategories).map(([value, title]) => <option key={value} value={value}>{title}</option>)}</select></label><label>实际金额（元）<input required type="number" min="0" step="0.01" value={expense.amount} onChange={event => setExpense({ ...expense, amount: event.target.value })} placeholder="填写实际支出" /></label><label>发生日期<input required type="date" value={expense.spent_on} onChange={event => setExpense({ ...expense, spent_on: event.target.value })} /></label><label className="ps-wide">支出说明<input maxLength={1000} value={expense.note} onChange={event => setExpense({ ...expense, note: event.target.value })} placeholder="如：这一款的拿样费、拍摄道具；未花的钱不用记" /></label></div><div className="ps-actions"><button className="ps-button ps-primary" type="submit" disabled={!expense.amount}><Plus size={16} />{expenseEditingId ? "保存支出修正" : "记一笔支出"}</button>{expenseEditingId && <button className="ps-button" type="button" onClick={() => { if (!expenseDirty || window.confirm("放弃这笔支出的未保存修改？")) resetExpense(); }}>结束编辑</button>}</div></fieldset></form>
    {detail.expenses.length ? <div className="ps-record-list">{detail.expenses.map(record => <div className="ps-record" key={record.id}><div><strong>{expenseCategories[record.category]}</strong><small>{record.spent_on}{record.note ? ` · ${record.note}` : ""}</small></div><b>{shopMoney(record.amount)}</b><button className="ps-button ps-compact" disabled={busy} onClick={() => editExpense(record)}>修改支出</button></div>)}</div> : <p className="ps-muted ps-empty-line">尚无实际支出。已经花的钱再记，预算不计作支出。</p>}</section>
    <section className="ps-card"><div className="ps-section-head"><div><h3>{editingId ? "更新这一笔订单" : "有真实订单，再记一笔"}</h3><p>以平台实际金额为准，不需要录入顾客地址或联系方式。</p></div>{editingId && <button className="ps-button" disabled={busy} onClick={() => { if (!orderDirty || window.confirm("放弃这笔订单的未保存修改？")) resetOrder(); }}>结束编辑</button>}</div><form className="ps-form" onSubmit={event => void saveOrder(event)}><fieldset disabled={busy}><div className="ps-form-grid ps-three"><label>订单编号<input required maxLength={100} value={order.order_no} onChange={event => setOrder({ ...order, order_no: event.target.value })} placeholder="使用平台订单编号" /></label><label>商品件数<input required type="number" min="1" max="100000" step="1" value={order.quantity} onChange={event => setOrder({ ...order, quantity: Number(event.target.value) })} /></label><label>下单日期<input required type="date" value={order.ordered_on} onChange={event => setOrder({ ...order, ordered_on: event.target.value })} /></label><label>整笔实付金额（元）<input required min="0" step="0.01" type="number" value={order.paid_amount} onChange={event => setOrder({ ...order, paid_amount: event.target.value })} placeholder="本笔实收，非商品单价" /></label><label>累计成功退款（元）<input required min="0" step="0.01" type="number" value={order.refund_amount} onChange={event => setOrder({ ...order, refund_amount: event.target.value })} /></label><label>整笔实际成本（元）<input min="0" step="0.01" type="number" value={order.cost_amount ?? ""} onChange={event => setOrder({ ...order, cost_amount: event.target.value || null })} placeholder="未核实留空，勿当作 0" /></label><label>订单状态<select value={order.status} onChange={event => setOrder({ ...order, status: event.target.value as ShopOrderInput["status"] })}>{Object.entries(orderStatuses).map(([value, title]) => <option key={value} value={value}>{title}</option>)}</select></label><label>售后情况<select value={order.issue} onChange={event => setOrder({ ...order, issue: event.target.value as ShopOrderInput["issue"] })}>{Object.entries(orderIssues).map(([value, title]) => <option key={value} value={value}>{title}</option>)}</select></label><label>物流单号<input value={order.tracking_no} maxLength={100} onChange={event => setOrder({ ...order, tracking_no: event.target.value })} placeholder="选填" /></label><label className="ps-wide">订单与售后备注<textarea rows={2} maxLength={1000} value={order.note} onChange={event => setOrder({ ...order, note: event.target.value })} placeholder="记录发货、破损、退款或补发进度，不填顾客隐私" /></label></div><p className="ps-muted">实际成本包含这笔订单的进货、包装、运费、平台费用及补发等已核实成本。它不会自动套用商品计划价，也不应与拿样支出重复计算。</p><div className="ps-actions"><button className="ps-button ps-primary" type="submit" disabled={!order.order_no.trim() || order.paid_amount === "" || (!!editingId && !orderDirty)}><Check size={16} />{editingId ? "保存订单更新" : "保存订单"}</button>{!editingId && orderDirty && <button className="ps-button" type="button" onClick={resetOrder}>清空填写</button>}</div></fieldset></form></section>
    <section className="ps-card"><div className="ps-section-head"><h3>订单记录</h3><span className="ps-count">{detail.orders.length} 笔</span></div><div className="ps-table-wrap"><table className="ps-table"><thead><tr><th>订单 / 日期</th><th>实付 / 退款</th><th>成本</th><th>状态 / 售后</th><th>操作</th></tr></thead><tbody>{detail.orders.map(record => <tr key={record.id}><td><strong>{record.order_no}</strong><small>{record.ordered_on} · {record.quantity} 件</small></td><td>{shopMoney(record.paid_amount)}<small>退款 {shopMoney(record.refund_amount)}</small></td><td>{shopMoney(record.cost_amount)}</td><td>{orderStatuses[record.status]}<small className={record.issue !== "none" ? "ps-inline-error" : ""}>{orderIssues[record.issue]}</small></td><td><button className="ps-button ps-compact" disabled={busy} onClick={() => editOrder(record)}>更新</button></td></tr>)}{!detail.orders.length && <tr><td colSpan={5}>还没有订单记录。有第一笔真实订单时，再回来记录。</td></tr>}</tbody></table></div></section>
  </>;
}

type PanelProps = { detail: ShopDetail; busy: boolean; perform: Perform; reload: () => Promise<void>; notify: (value: string) => void; reportDirty: DirtyReporter };

function ContentPanel({ detail, modelReady, modelName, busy, perform, reload, notify, reportDirty }: PanelProps & { modelReady: boolean; modelName: string }) {
  const [kind, setKind] = useState<DraftKind>("listing");
  const [angle, setAngle] = useState("");
  const product = detail.product;
  useDirtyFlag("content-angle", !!angle, reportDirty);
  const generate = async (mode: "template" | "ai") => {
    const success = await perform(mode === "ai" ? "调用配置的文本模型" : "生成基础草稿", async () => { await api(`${root}/products/${product.id}/drafts`, { method: "POST", body: JSON.stringify({ kind, mode, angle }) }); });
    if (success) { setAngle(""); await perform("读取新草稿", reload); notify(mode === "ai" ? "AI 草稿已保存。请逐项核实事实、授权和平台要求后再使用。" : "基础草稿已生成，没有调用 AI。补齐待确认项后再发布。"); }
  };
  return <>
    <section className="ps-card"><div className="ps-section-head"><div><h3>把一款商品，整理成可用内容</h3><p>先生成草稿，核对后手动复制到平台发布。</p></div><span className="ps-tag">手动发布</span></div><div className="ps-content-types">{Object.entries(draftKinds).map(([value, title]) => <button key={value} disabled={busy} className={kind === value ? "active" : ""} onClick={() => setKind(value as DraftKind)}><FileText size={17} /><strong>{title}</strong><small>{value === "listing" ? "商品介绍与信息核对" : value === "note" ? "选一个真实购前问题" : "faq" === value ? "常见问题与回复底稿" : ""}</small></button>)}</div><label className="ps-field-label">这次想说清楚什么（选填）<textarea rows={2} maxLength={500} disabled={busy} value={angle} onChange={event => setAngle(event.target.value)} placeholder="如：说明真实尺寸与摆放比例；只写你能证实的内容" /></label><div className="ps-actions"><button className="ps-button ps-primary" disabled={busy} onClick={() => void generate("template")}><FileText size={16} />生成基础草稿（不调用 AI）</button><button className="ps-button" disabled={busy || !modelReady} title={!modelReady ? "请先在模型配置中设置可用文本模型" : "点击后将商品资料发送给已配置的模型服务"} onClick={() => void generate("ai")}><Sparkles size={16} />AI 策划草稿（调用模型）</button></div><p className="ps-muted ps-ai-note">{modelReady ? `AI 使用已配置文本模型${modelName ? `：${modelName}` : ""}，仅点击时调用，可能产生模型费用；会发送本款商品资料与本次方向。` : "尚未配置可用文本模型。基础草稿可直接使用，不产生 AI 调用。"}</p></section>
    <details className="ps-card ps-shot-guide"><summary><ImagePlus size={18} />实拍首图 + AI 场景：这组图怎么准备<ChevronDown size={15} /></summary><ol><li><b>实拍首图 / Live：</b>让人看见真实商品与使用场景，保存手机原件。</li><li><b>细节实拍：</b>釉面、开片、杯口、底部等影响购买判断的细节。</li><li><b>比例实拍：</b>实测尺寸、手持或真实家具旁的大小对照。</li><li><b>场景辅助：</b>使用原商品图，仅替换背景；商品主体、颜色与比例保持真实。</li><li><b>第二种搭配：</b>仍使用同一真实商品，核对搭配是否改变了消费者判断。</li></ol><p className="ps-muted">这里提供准备清单，不代表已生成图片。实拍首图不能为后续失真图片背书；AI 场景按平台适用要求标识。</p></details>
    <div className="ps-section-head ps-draft-heading"><h3>已保存草稿</h3><span className="ps-count">{detail.drafts.length} 份</span></div>{!detail.drafts.length && <section className="ps-card ps-content-empty"><FileText size={27} /><h4>先整理一份上架资料</h4><p>完成后再用同一份真实资料，准备笔记和客服问答。</p></section>}{detail.drafts.map(draft => <DraftEditor key={draft.id} draft={draft} busy={busy} perform={perform} reload={reload} notify={notify} reportDirty={reportDirty} />)}
  </>;
}

function DraftEditor({ draft, busy, perform, reload, notify, reportDirty }: { draft: ShopDraft; busy: boolean; perform: Perform; reload: () => Promise<void>; notify: (value: string) => void; reportDirty: DirtyReporter }) {
  const initial = { title: draft.title, body: draft.body };
  const [form, setForm] = useState(initial);
  const [record, setRecord] = useState(draft);
  const [publishedUrl, setPublishedUrl] = useState(draft.published_url || "");
  const [baseline, setBaseline] = useState(() => JSON.stringify(initial));
  const contentDirty = JSON.stringify(form) !== baseline;
  const dirty = contentDirty || publishedUrl !== (record.published_url || "");
  useDirtyFlag(`draft:${draft.id}`, dirty, reportDirty);
  const save = async (event: FormEvent) => {
    event.preventDefault();
    const success = await perform("保存草稿修改", async () => { const result = await api<ShopDraft>(`${root}/drafts/${draft.id}`, { method: "PUT", body: JSON.stringify({ ...form, status: "draft" }) }); const next = { title: result.title, body: result.body }; setForm(next); setBaseline(JSON.stringify(next)); setRecord(result); setPublishedUrl(""); });
    if (success) { await perform("刷新草稿", reload); notify("正文已保存为待核对。请完成事实核对后，再单独标记已核对。"); }
  };
  const mark = async (status: "approved" | "published") => {
    const success = await perform(status === "approved" ? "记录人工核对" : "登记实际发布", async () => {
      if (status === "published" && !publishedUrl.trim().startsWith("https://")) throw new Error("请回填实际发布的 HTTPS 链接。");
      const result = await api<ShopDraft>(`${root}/drafts/${draft.id}`, { method: "PUT", body: JSON.stringify({ status, ...(status === "published" ? { published_url: publishedUrl } : {}) }) });
      setRecord(result); setPublishedUrl(result.published_url || "");
    });
    if (success) { await perform("刷新草稿状态", reload); notify(status === "approved" ? "已记为人工核对通过。手动发布后，回来填写实际链接。" : "已登记手动发布。本系统未执行平台发布，也未核验链接内容。"); }
  };
  return <section className="ps-card ps-draft"><div className="ps-section-head"><div className="ps-draft-label"><span className="ps-tag">{draftKinds[draft.kind]}</span><span>{draft.mode === "ai" ? `AI · ${draft.model_name || "配置的模型"}` : "基础草稿 · 未调用 AI"}</span></div><span className="ps-tag">{record.status === "published" ? "人工登记已发布" : draftStatuses[record.status]}</span></div><p className="ps-muted ps-draft-process">保存正文 → 人工核对 → 手动发布后回填链接 · {formatTime(draft.created_at)}</p>{draft.stale && <div className="ps-help ps-warm">商品资料已有更新，旧草稿已失效。请在上方重新生成，再核对新草稿。</div>}<form className="ps-form" onSubmit={event => void save(event)}><fieldset disabled={busy}><label>标题<input required value={form.title} maxLength={200} onChange={event => setForm({ ...form, title: event.target.value })} /></label><label>正文<textarea required className="ps-draft-body" rows={10} maxLength={15000} value={form.body} onChange={event => setForm({ ...form, body: event.target.value })} /></label><div className="ps-form-footer"><span>{contentDirty ? "正文有修改，保存后需重新核对" : "正文已保存"}</span><div><button className="ps-button" type="button" disabled={draft.stale} onClick={() => void perform("复制草稿", async () => { await navigator.clipboard.writeText(`${form.title}\n\n${form.body}`); notify("草稿已复制。请在平台手动发布并选择对应商品。"); })}>复制标题与正文</button><button className="ps-button ps-primary" type="submit" disabled={!contentDirty || draft.stale}><Check size={16} />保存正文修改</button></div></div><div className="ps-draft-review"><p className="ps-muted">确认规格、素材许可、售后约定与平台要求后，再标记；系统不会替你审核。</p><div className="ps-actions"><button className="ps-button" type="button" disabled={contentDirty || draft.stale || record.status !== "draft"} onClick={() => void mark("approved")}><Check size={15} />我已核对这些内容</button></div>{record.status !== "draft" && <><label>实际发布的笔记 / 商品链接<input type="url" maxLength={2000} value={publishedUrl} onChange={event => setPublishedUrl(event.target.value)} placeholder="登记发布必填：实际 HTTPS 链接" /></label><div className="ps-actions"><button className="ps-button" type="button" disabled={contentDirty || draft.stale || !publishedUrl.trim() || (record.status === "published" && publishedUrl === record.published_url)} onClick={() => void mark("published")}>登记手动发布</button></div></>}</div></fieldset></form></section>;
}

function ReviewPanel({ detail, busy, perform, reload, notify, reportDirty }: PanelProps) {
  const review = detail.review;
  const [observation, setObservation] = useState({ observed_on: shopToday(), impressions: "", product_visits: "", note: "" });
  useDirtyFlag("observation", !!observation.impressions || !!observation.product_visits || !!observation.note, reportDirty);
  const save = async (event: FormEvent) => {
    event.preventDefault();
    const success = await perform("记录本次观察", async () => { await api(`${root}/products/${detail.product.id}/observations`, { method: "POST", body: JSON.stringify({ ...observation, impressions: observation.impressions === "" ? null : Number(observation.impressions), product_visits: observation.product_visits === "" ? null : Number(observation.product_visits) }) }); });
    if (success) { setObservation({ observed_on: shopToday(), impressions: "", product_visits: "", note: "" }); await perform("刷新观察记录", reload); notify("观察已记录。继续结合咨询、订单和成本判断是否值得下一轮试卖。"); }
  };
  return <>
    <div className="ps-mini-metrics"><Metric label="订单净实收" value={shopMoney(review.net_receipts)} hint={`累计退款 ${shopMoney(review.refund_total)}`} /><Metric label="已知订单贡献" value={shopMoney(review.known_order_contribution)} hint={`另有 ${review.missing_cost_orders} 笔订单成本待核实`} /><Metric label="已记录收支差" value={shopMoney(review.recorded_net_cash_flow)} hint="已知订单贡献再扣试款支出" /></div>
    <section className="ps-card"><div className="ps-section-head"><div><h3>先看这次试款的事实</h3><p>还没记全的数据，保留为未知。</p></div></div><div className="ps-review-facts"><div><strong>{review.orders_count}</strong><span>订单记录</span></div><div><strong>{review.units_sold}</strong><span>登记件数（不含取消）</span></div><div><strong>{review.pending_count}</strong><span>待发货</span></div><div><strong>{review.issue_count}</strong><span>售后记录</span></div></div><div className="ps-help">已记录收支差不是完整利润：未核实成本、人工、税费等可能尚未计入。曝光和访问由你记录，不能单独证明需求。</div>{review.evidence_notes?.length > 0 && <details className="ps-form-details"><summary>查看统计口径与数据范围<ChevronDown size={15} /></summary><ul className="ps-evidence">{review.evidence_notes.map((note, index) => <li key={index}>{note}</li>)}</ul></details>}<p className="ps-muted">本款实际试款支出 {shopMoney(review.trial_expenses)}{detail.product.trial_budget !== null ? `，计划预算 ${shopMoney(detail.product.trial_budget)}` : "，尚未填写试款预算"}。下一轮继续或暂停，由你结合投入与反馈决定。</p></section>
    <section className="ps-card"><div className="ps-section-head"><div><h3>留下一次观察</h3><p>从平台抄录同一范围的数据，并记下顾客具体问了什么。</p></div></div><form className="ps-form" onSubmit={event => void save(event)}><fieldset disabled={busy}><div className="ps-form-grid ps-three"><label>观察日期<input required type="date" value={observation.observed_on} onChange={event => setObservation({ ...observation, observed_on: event.target.value })} /></label><label>曝光量<input type="number" min="0" step="1" value={observation.impressions} onChange={event => setObservation({ ...observation, impressions: event.target.value })} placeholder="不知道就留空" /></label><label>商品访问量<input type="number" min="0" step="1" value={observation.product_visits} onChange={event => setObservation({ ...observation, product_visits: event.target.value })} placeholder="同一观察范围" /></label><label className="ps-wide">这次学到什么 / 下一步<textarea rows={4} maxLength={1000} value={observation.note} onChange={event => setObservation({ ...observation, note: event.target.value })} placeholder="注明数据覆盖的日期和内容范围；记录具体购前咨询、未下单原因、售后问题，以及下一次只改哪一点" /></label></div><div className="ps-actions"><button className="ps-button ps-primary" type="submit" disabled={!observation.note.trim() && observation.impressions === "" && observation.product_visits === ""}><Plus size={16} />保存观察</button></div></fieldset></form><div className="ps-observations">{(detail.observations || []).map(record => <article key={record.id}><div><strong>{record.observed_on}</strong><span>曝光 {record.impressions ?? "未知"} · 商品访问 {record.product_visits ?? "未知"}</span></div>{record.note && <p>{record.note}</p>}</article>)}{!detail.observations?.length && <p className="ps-muted ps-empty-line">还没有观察记录。先写一条真实反馈，比填满所有数字更有用。</p>}</div></section>
  </>;
}

export default PersonalShopView;
