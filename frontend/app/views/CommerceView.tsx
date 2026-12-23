"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowDownUp, CheckCircle2, ExternalLink, History, Loader2, Package, Plus, RefreshCw, Store, X } from "lucide-react";
import { api } from "../lib/api";
import { formatTime } from "../lib/format";
import { CommerceOperationsView } from "./CommerceOperationsView";

type Shop = { id: string; name: string; platform: string; app_key_env: string; app_secret_env: string; session_env: string; enabled: number; snapshot_id: string | null; last_sync_at: string | null; last_status: string; last_error: string; credentials: { configured: boolean; missing: string[] } };
type Observation = { id: string; checked_at: string; status: string; title: string; price: string | null; low_price: string | null; high_price: string | null; currency: string; price_type: string; source_url: string; note: string; sku_note: string; stale: boolean; evidence: { method?: string; html_sha256?: string; excerpt?: string } };
type Competitor = { id: string; label: string; url: string; platform: string; sku_note: string; reference_price: string | null; currency: string; comparable: number; enabled: number; latest: Observation | null; last_success: Observation | null; difference: string | null; comparison_reason: string };
type Job = { id: string; workflow_id: string; status: string; error_message?: string; created_at: string };
type Overview = { shops: Shop[]; competitors: Competitor[]; jobs: Job[] };
type SubmittedJob = { job_id: string; status: string; poll_url: string };
type Inventory = { shop: Shop; total: number; offset: number; rows: Array<{ item_id: string; sku_id: string; title: string; outer_id: string; properties: string; quantity: number | null; price: string | null; listing_status: string; level: string }> };
const labels: Record<string, string> = { ok: "已采集", range: "价格区间", manual: "人工记录", pending: "排队中", running: "执行中", success: "成功", partial_success: "部分成功", failed: "失败", not_connected: "尚未同步", login_required: "需要登录", restricted: "访问受限", robots_denied: "站点不允许采集", robots_unavailable: "规则不可核查", network_error: "网络异常", not_found: "未发现公开价格", ambiguous: "需核对商品", unavailable: "页面不可用", unsupported: "暂不支持", rate_limited: "需降低频率", blocked_url: "链接被拒绝", invalid_data: "数据无效", not_run: "等待重试", error: "采集异常", too_large: "页面过大" };
const blankShop = { name: "", platform: "taobao", app_key_env: "TAOBAO_APP_KEY", app_secret_env: "TAOBAO_APP_SECRET", session_env: "TAOBAO_SHOP_SESSION" };
const blankProduct = { label: "", url: "", sku_note: "", reference_price: "", currency: "CNY", comparable: false };
const practiceUrl = "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html";

function State({ value }: { value: string }) {
  return <span className={`commerce-state ${["ok", "success", "manual"].includes(value) ? "good" : ["running", "pending"].includes(value) ? "working" : ""}`}>{labels[value] || value}</span>;
}
function Price({ value }: { value: Observation | null }) {
  if (!value) return <span className="commerce-muted">尚无记录</span>;
  return <strong className="commerce-price">{value.price !== null ? `${value.currency} ${value.price}` : value.low_price !== null ? `${value.currency} ${value.low_price} – ${value.high_price}` : "—"}</strong>;
}

export function CommerceView({ setNotice, canConnect = true, refreshVersion = 0, visible=true }: { visible?:boolean; canConnect?: boolean; setNotice: (value: string) => void; refreshVersion?: number }) {
  const [tab, setTab] = useState<"operations" | "prices" | "inventory" | "connections">("operations");
  const [operationsRefresh, setOperationsRefresh] = useState(0);
  const [data, setData] = useState<Overview>({ shops: [], competitors: [], jobs: [] });
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [shopForm, setShopForm] = useState(blankShop);
  const [editingShop, setEditingShop] = useState("");
  const [productForm, setProductForm] = useState(blankProduct);
  const [editingProduct, setEditingProduct] = useState("");
  const [showProductForm, setShowProductForm] = useState(false);
  const [batchLinks, setBatchLinks] = useState("");
  const [shopId, setShopId] = useState("");
  const [query, setQuery] = useState("");
  const [lowOnly, setLowOnly] = useState(false);
  const [stockResult, setStockResult] = useState<{ key: string; value: Inventory } | null>(null);
  const [stockLoading, setStockLoading] = useState(false);
  const [stockError, setStockError] = useState("");
  const stockRequest = useRef<AbortController | null>(null);
  const overviewRequest = useRef(0);
  const actionRunning = useRef(false);
  const [historyProduct, setHistoryProduct] = useState<Competitor | null>(null);
  const [history, setHistory] = useState<Observation[]>([]);
  const [manual, setManual] = useState({ price: "", currency: "CNY", note: "" });
  const reload = useCallback(async () => {
    const request = ++overviewRequest.current;
    const result = await api<Overview>("/api/commerce/overview");
    if (request === overviewRequest.current) { setData(result); setLoading(false); }
  }, []);
  const active = data.jobs.some(j => ["pending", "running"].includes(j.status));
  const selectedShop = data.shops.find(s => s.id === shopId);
  const stockKey = JSON.stringify([shopId, query, lowOnly, selectedShop?.snapshot_id, selectedShop?.last_status, selectedShop?.last_error, selectedShop?.last_sync_at]);
  const stock = stockResult?.key === stockKey ? stockResult.value : null;
  const loadStock = useCallback(async (offset = 0) => {
    stockRequest.current?.abort();
    if (!shopId) return;
    const controller = new AbortController();
    stockRequest.current = controller;
    setStockLoading(true); setStockError("");
    try {
      const result = await api<Inventory>(`/api/commerce/shops/${shopId}/inventory?q=${encodeURIComponent(query)}&offset=${offset}${lowOnly ? "&low_stock=10" : ""}`, { signal: controller.signal });
      if (!controller.signal.aborted) setStockResult({ key: stockKey, value: result });
    } catch (e) {
      if (!controller.signal.aborted) setStockError(e instanceof Error ? e.message : "库存读取失败，请重试");
    } finally {
      if (!controller.signal.aborted) setStockLoading(false);
    }
  }, [shopId, query, lowOnly, stockKey]);

  useEffect(() => { if(visible) void reload().catch(e => { setNotice(String(e.message)); setLoading(false); }); }, [visible, refreshVersion, reload, setNotice]);
  useEffect(() => {
    if (!visible) return;
    const timer = setInterval(() => { void reload().catch(e => setNotice(e.message)); }, active ? 3000 : 60000);
    return () => clearInterval(timer);
  }, [visible, active, reload, setNotice]);
  useEffect(() => { if (!shopId && data.shops[0]) setShopId(data.shops[0].id); }, [data.shops, shopId]);
  useEffect(() => { if(visible) void loadStock(); return () => stockRequest.current?.abort(); }, [visible,loadStock]);

  const action = async (name: string, fn: () => Promise<void>) => {
    if (actionRunning.current) return;
    actionRunning.current = true;
    setBusy(name);
    try { await fn(); } catch (e) { setNotice(e instanceof Error ? e.message : "操作失败"); }
    finally { await reload().catch(e => setNotice(e.message)); setBusy(""); actionRunning.current = false; }
  };
  const capture = (ids: string[]) => action("capture", async () => {
    await api<SubmittedJob>("/api/commerce/prices/capture", { method: "POST", body: JSON.stringify({ competitor_ids: ids }) }, { waitForJob: false });
    setNotice(`已提交 ${ids.length} 个商品的采集任务，结果和最近任务会自动更新。`);
  });
  const sync = (id: string) => action(id, async () => {
    await api<SubmittedJob>(`/api/commerce/shops/${id}/sync`, { method: "POST" }, { waitForJob: false });
    setNotice("库存同步任务已提交，完成后会自动更新快照。可以继续查看价格记录。");
  });
  const saveProduct = () => action("product", async () => {
    await api(`/api/commerce/competitors${editingProduct ? `/${editingProduct}` : ""}`, { method: editingProduct ? "PUT" : "POST", body: JSON.stringify({ ...productForm, reference_price: productForm.reference_price || null }) });
    setProductForm(blankProduct); setEditingProduct(""); setShowProductForm(false); setNotice("商品链接已保存，点击一键采集获取价格。");
  });
  const addBatch = () => action("batch", async () => {
    const urls = [...new Set(batchLinks.split(/\r?\n/).map(v => v.trim()).filter(Boolean))];
    if (!urls.length || urls.length > 10) throw new Error("每次添加1至10个链接，每行一个。");
    let count = 0;
    const errors: string[] = [];
    const remaining: string[] = [];
    for (const url of urls) {
      try {
        const parsed = new URL(url);
        await api("/api/commerce/competitors", { method: "POST", body: JSON.stringify({ label: `${parsed.hostname} · ${parsed.searchParams.get("id") || parsed.pathname.split("/").filter(Boolean).pop() || "商品"}`.slice(0, 150), url }) });
        count++;
      } catch (e) { remaining.push(url); errors.push(e instanceof Error ? e.message : "链接无效"); }
    }
    setBatchLinks(remaining.join("\n")); setNotice(`保存 ${count}/${urls.length} 个链接。${errors.length ? `未保存的链接已保留。${errors.join("；")}` : "请选择商品后采集。"}`);
  });
  const openHistory = (product: Competitor) => action("history", async () => {
    setHistory(await api<Observation[]>(`/api/commerce/competitors/${product.id}/history`));
    setHistoryProduct(product); setManual({ price: "", currency: product.currency, note: "" });
  });
  const enabled = data.competitors.filter(p => p.enabled);
  const selectedIds = selected.filter(id => enabled.some(p => p.id === id));

  return <div className="commerce-view">
    <section className="commerce-hero">
      <div><span className="commerce-eyebrow">COMMERCE OPERATIONS</span><h2>从店铺数据，到每日行动</h2><p>导入经营报表、核对库存风险、跟进待办，也能查询店铺库存与竞品公开价格。</p></div>
      <button className="button secondary" disabled={!!busy} onClick={() => void action("refresh", async () => { if (tab === "operations") setOperationsRefresh(value => value + 1); else await loadStock(); })}><RefreshCw size={16} />刷新数据</button>
    </section>
    {tab !== "operations" && <div className="commerce-metrics">
      <div><Store size={19} /><span>店铺连接</span><strong>{data.shops.length}</strong><small>{data.shops.filter(s => s.credentials.configured).length} 个已配置凭据</small></div>
      <div><Package size={19} /><span>竞品清单</span><strong>{enabled.length}</strong><small>每批最多采集10个链接</small></div>
      <div><CheckCircle2 size={19} /><span>24小时内采集</span><strong>{enabled.filter(p => p.latest && !p.latest.stale && p.latest.price_type !== "practice" && ["ok", "range"].includes(p.latest.status)).length}</strong><small>练习与人工记录不计入</small></div>
      <div><ArrowDownUp size={19} /><span>可比较商品</span><strong>{enabled.filter(p => p.difference !== null).length}</strong><small>需核对规格、币种和条件</small></div>
    </div>}
    <div className="commerce-tabs" role="tablist" aria-label="电商运营功能">
      {([["operations", "经营工作台"], ["prices", "竞品价格"], ["inventory", "店铺库存"], ["connections", "店铺接入"]] as const).filter(([id]) => canConnect || id !== "connections").map(([id, name]) => <button key={id} role="tab" aria-selected={tab === id} className={tab === id ? "active" : ""} onClick={() => setTab(id)}>{name}</button>)}
    </div>
    {tab === "operations" ? <CommerceOperationsView refreshVersion={refreshVersion + operationsRefresh} /> : loading ? <div className="commerce-empty"><Loader2 size={22} />正在读取电商工作台…</div> : <>
      {tab === "prices" && <>
        <div className="commerce-info">支持读取公开 HTML 中的商品价格；淘宝、天猫、京东等链接可能要求登录或动态加载。无法取得价格时会说明原因，可打开原页核对并记录。采集结果不代表券后价或最终结算价。</div>
        <section className="panel">
          <div className="panel-head"><div><h3>竞品清单</h3><span>保留来源、采集时间与价格口径</span></div><div className="commerce-actions">
            <button className="button secondary" onClick={() => { setEditingProduct(""); setProductForm(blankProduct); setShowProductForm(!showProductForm); }}><Plus size={16} />添加商品</button>
            <button className="button primary" disabled={!!busy || active || !selectedIds.length || selectedIds.length > 10} onClick={() => void capture(selectedIds)}>{busy === "capture" ? <Loader2 size={16} className="spin" /> : <RefreshCw size={16} />}一键采集{selectedIds.length ? `（${selectedIds.length}）` : ""}</button>
          </div></div>
          {showProductForm && <div className="commerce-form">
            <h4>{editingProduct ? "编辑比较信息" : "添加商品链接"}</h4>
            <div className="form-grid">
              <label>商品备注<input value={productForm.label} onChange={e => setProductForm({ ...productForm, label: e.target.value })} placeholder="如：A品牌洗衣液 2kg" /></label>
              <label>公开商品链接<input value={productForm.url} disabled={!!editingProduct} onChange={e => setProductForm({ ...productForm, url: e.target.value })} placeholder="https://…" /></label>
              <label>规格与优惠条件<input value={productForm.sku_note} onChange={e => setProductForm({ ...productForm, sku_note: e.target.value })} placeholder="包装、容量、型号、是否需会员或领券" /></label>
              <label>我的参考价<div className="commerce-inline"><input type="number" min="0" step="0.01" value={productForm.reference_price} onChange={e => setProductForm({ ...productForm, reference_price: e.target.value })} placeholder="选填" /><select aria-label="参考价币种" value={productForm.currency} onChange={e => setProductForm({ ...productForm, currency: e.target.value })}><option>CNY</option><option>USD</option><option>GBP</option><option>EUR</option></select></div></label>
            </div>
            <label className="commerce-check"><input type="checkbox" checked={productForm.comparable} onChange={e => setProductForm({ ...productForm, comparable: e.target.checked })} />我已核对规格和价格条件一致，允许计算差价</label>
            <button className="button primary" disabled={!!busy || !productForm.label || !productForm.url} onClick={() => void saveProduct()}>保存商品</button>
            {!editingProduct && <details className="commerce-batch"><summary>批量添加链接</summary><label>每行一个链接，最多10个<textarea rows={4} value={batchLinks} onChange={e => setBatchLinks(e.target.value)} placeholder="https://商品链接一&#10;https://商品链接二" /></label><button className="button secondary" disabled={!!busy || !batchLinks.trim()} onClick={() => void addBatch()}>保存这些链接</button></details>}
          </div>}
          {!data.competitors.length ? <div className="commerce-empty"><Package size={30} /><h3>添加第一个竞品，开始记录价格</h3><p>粘贴完整商品详情链接，选择商品后点击“一键采集”。</p><button className="button secondary" disabled={!!busy} onClick={() => void action("practice", async () => { await api("/api/commerce/competitors", { method: "POST", body: JSON.stringify({ label: "公开采集练习 · A Light in the Attic", url: practiceUrl, currency: "GBP", sku_note: "Books to Scrape 练习网站，非真实竞品" }) }); setNotice("已添加公开练习页面；选中后可测试采价流程。"); })}>添加公开练习商品</button><small>练习网站数据单独标注，不代表淘宝或天猫采集成功。</small></div> : <div className="table-wrap"><table className="commerce-table"><thead><tr>
            <th><input aria-label="选择前10个启用商品" type="checkbox" checked={enabled.length > 0 && enabled.slice(0, 10).every(p => selectedIds.includes(p.id))} onChange={e => setSelected(e.target.checked ? enabled.slice(0, 10).map(p => p.id) : [])} /></th><th>商品与来源</th><th>最近价格</th><th>状态／时间</th><th>参考价／差价</th><th>操作</th>
          </tr></thead><tbody>{data.competitors.map(product => <tr key={product.id} className={product.enabled ? "" : "commerce-disabled"}>
            <td><input aria-label={`选择 ${product.label}`} type="checkbox" disabled={!product.enabled || (!selectedIds.includes(product.id) && selectedIds.length >= 10)} checked={selectedIds.includes(product.id)} onChange={e => setSelected(e.target.checked ? [...selectedIds, product.id] : selectedIds.filter(id => id !== product.id))} /></td>
            <td><strong>{product.label}</strong><small>{product.sku_note || "尚未核对规格"}</small><a href={product.url} target="_blank" rel="noreferrer">{product.platform} · 查看原页 <ExternalLink size={12} /></a></td>
            <td><Price value={product.latest} />{product.latest && !["ok", "range", "manual"].includes(product.latest.status) && product.last_success && <small>上次成功：{product.last_success.currency} {product.last_success.price || `${product.last_success.low_price}–${product.last_success.high_price}`}<br />{formatTime(product.last_success.checked_at)}（历史值）</small>}<small>{product.latest?.price_type === "practice" ? "公开练习价格" : product.latest?.price_type === "manual" ? "人工核对记录" : product.latest?.price_type === "range" ? "多个报价／规格，未计算差价" : "公开展示价"}</small></td>
            <td>{product.latest ? <><State value={product.latest.status} />{product.latest.stale && ["ok", "range", "manual"].includes(product.latest.status) && <small className="commerce-low">历史报价，需重新核对</small>}<small>{formatTime(product.latest.checked_at)}</small><small className="commerce-note">{product.latest.note}</small></> : <span className="commerce-muted">尚未采集</span>}</td>
            <td>{product.reference_price !== null ? `${product.currency} ${product.reference_price}` : "未设置"}<small>{product.difference !== null ? `竞品 − 参考价：${Number(product.difference) > 0 ? "+" : ""}${product.difference}` : product.comparison_reason}</small></td>
            <td><div className="commerce-row-actions"><button onClick={() => void openHistory(product)}><History size={14} />历史／记录</button><button onClick={() => { setEditingProduct(product.id); setProductForm({ label: product.label, url: product.url, sku_note: product.sku_note, reference_price: product.reference_price || "", currency: product.currency, comparable: !!product.comparable }); setShowProductForm(true); }}>编辑</button><button disabled={!!busy} onClick={() => void action(product.id, async () => { await api(`/api/commerce/competitors/${product.id}`, { method: "PATCH", body: JSON.stringify({ enabled: !product.enabled }) }); })}>{product.enabled ? "停用" : "启用"}</button></div></td>
          </tr>)}</tbody></table></div>}
        </section>
      </>}
      {tab === "inventory" && <>
        <div className="commerce-info">读取已授权店铺的商品／SKU 数量快照。“在仓库”表示未上架商品，不代表仓库实物库存、锁定库存或可用库存；真实仓储数据需接 ERP／WMS。</div>
        <section className="panel"><div className="panel-head"><h3>库存快照</h3><button className="button primary" disabled={!!busy || active || !data.shops.find(s => s.id === shopId)?.credentials.configured || !data.shops.find(s => s.id === shopId)?.enabled} onClick={() => void sync(shopId)}><RefreshCw size={16} />同步店铺库存</button></div>
          {data.shops.length ? <><div className="commerce-filters"><select aria-label="选择店铺" value={shopId} onChange={e => setShopId(e.target.value)}>{data.shops.map(shop => <option key={shop.id} value={shop.id}>{shop.name}</option>)}</select><input aria-label="筛选库存" value={query} onChange={e => setQuery(e.target.value)} placeholder="商品名称、ID、商家编码或规格" /><label className="commerce-check"><input type="checkbox" checked={lowOnly} onChange={e => setLowOnly(e.target.checked)} />数量 ≤ 10</label></div>
            <p className="commerce-muted">上次成功：{selectedShop?.last_sync_at ? formatTime(selectedShop.last_sync_at) : "暂无"} · 本次状态：{labels[selectedShop?.last_status || "not_connected"] || selectedShop?.last_status} {selectedShop?.last_error && `· ${selectedShop.last_error}`}</p>
            {stockError ? <div className="commerce-empty" role="alert"><p>{stockError}</p><button className="button secondary" onClick={() => void loadStock()}>重试读取</button></div> : stockLoading || !stock ? <div className="commerce-empty" role="status"><Loader2 size={22} />正在读取库存…</div> : !stock.shop.snapshot_id ? <div className="commerce-empty"><Package size={30} /><h3>等待商家授权和首次同步</h3><p>先在“店铺接入”配置连接。凭据齐全后，点击同步读取真实店铺数据。</p><button className="button secondary" onClick={() => setTab("connections")}>查看接入配置</button></div> : <><div className="table-wrap"><table><thead><tr><th>商品</th><th>SKU／商家编码</th><th>规格</th><th>数量</th><th>标价（CNY）</th><th>上架状态</th></tr></thead><tbody>{stock.rows.length === 0 && <tr><td colSpan={6}>当前筛选条件下没有商品记录。</td></tr>}{stock.rows.map(row => <tr key={`${row.item_id}-${row.sku_id}`}><td>{row.title}<small>{row.item_id}</small></td><td>{row.sku_id || "商品级"}<small>{row.outer_id || "无商家编码"}</small></td><td>{row.properties || "—"}</td><td><strong className={row.quantity !== null && row.quantity <= 10 ? "commerce-low" : ""}>{row.quantity ?? "未知"}</strong></td><td>{row.price ?? "未知"}</td><td>{row.listing_status === "onsale" ? "出售中" : "在仓库／未上架"}</td></tr>)}</tbody></table></div><div className="commerce-pagination"><span>共 {stock.total} 条 · 当前 {stock.offset + (stock.rows.length ? 1 : 0)}–{stock.offset + stock.rows.length}</span><button className="button secondary" disabled={stockLoading || stock.offset === 0} onClick={() => void action("page", () => loadStock(Math.max(0, stock.offset - 100)))}>上一页</button><button className="button secondary" disabled={stockLoading || stock.offset + stock.rows.length >= stock.total} onClick={() => void action("page", () => loadStock(stock.offset + 100))}>下一页</button></div></>}
          </> : <div className="commerce-empty"><Store size={30} /><h3>尚未连接店铺</h3><p>支持淘宝／天猫官方开放平台商品与 SKU 读取接口。</p>{canConnect ? <button className="button primary" onClick={() => setTab("connections")}>添加店铺连接</button> : <p>请联系管理员添加店铺连接。</p>}</div>}
        </section>
      </>}
      {tab === "connections" && <div className="commerce-connect-grid">
        <section className="panel"><div className="panel-head"><h3>{editingShop ? "编辑店铺连接" : "添加店铺连接"}</h3></div><div className="commerce-info">需要已获接口权限的开放平台应用和商家授权 Session。此处仅保存环境变量名称；实际凭据由管理员在服务器配置。尚未配置时不会生成模拟库存。</div><div className="form-grid single">
          <label>店铺名称<input value={shopForm.name} onChange={e => setShopForm({ ...shopForm, name: e.target.value })} placeholder="如：品牌旗舰店" /></label>
          <label>平台<select value={shopForm.platform} onChange={e => setShopForm({ ...shopForm, platform: e.target.value })}><option value="taobao">淘宝</option><option value="tmall">天猫</option></select></label>
          {([["app_key_env", "App Key 环境变量"], ["app_secret_env", "App Secret 环境变量"], ["session_env", "店铺 Session 环境变量"]] as const).map(([key, label]) => <label key={key}>{label}<input value={shopForm[key]} onChange={e => setShopForm({ ...shopForm, [key]: e.target.value })} autoComplete="off" /></label>)}
          <div className="commerce-actions"><button className="button primary" disabled={!!busy || !shopForm.name} onClick={() => void action("shop", async () => { await api(`/api/commerce/shops${editingShop ? `/${editingShop}` : ""}`, { method: editingShop ? "PUT" : "POST", body: JSON.stringify(shopForm) }); setShopForm(blankShop); setEditingShop(""); setNotice("连接已保存，请配置对应环境变量后同步。"); })}>保存连接</button>{editingShop && <button className="button secondary" onClick={() => { setEditingShop(""); setShopForm(blankShop); }}>取消编辑</button>}</div>
        </div></section>
        <section className="panel"><div className="panel-head"><h3>已保存店铺</h3><span>{data.shops.length} 个</span></div>{!data.shops.length && <div className="commerce-empty">保存连接后，可在这里查看授权配置状态。</div>}{data.shops.map(shop => <article className="commerce-shop" key={shop.id}><div><h4>{shop.name}</h4><span>{shop.platform === "tmall" ? "天猫" : "淘宝"} · {shop.enabled ? "已启用" : "已停用"}</span></div><span className={`commerce-state ${shop.credentials.configured && shop.last_status === "success" ? "good" : ""}`}>{shop.credentials.configured ? shop.last_status === "success" ? "已成功读取店铺" : shop.last_status === "failed" ? "同步失败，请查看原因" : "凭据已配置，待同步验证" : "等待商家授权"}</span>{shop.credentials.missing.length > 0 && <small>待配置：{shop.credentials.missing.join("、")}</small>}{shop.last_error && <p className="commerce-low">{shop.last_error}</p>}<div className="commerce-actions"><button className="button secondary" disabled={!!busy} onClick={() => { setEditingShop(shop.id); setShopForm({ name: shop.name, platform: shop.platform, app_key_env: shop.app_key_env, app_secret_env: shop.app_secret_env, session_env: shop.session_env }); }}>编辑</button><button className="button secondary" disabled={!!busy} onClick={() => void action(shop.id, async () => { await api(`/api/commerce/shops/${shop.id}`, { method: "PATCH", body: JSON.stringify({ enabled: !shop.enabled }) }); })}>{shop.enabled ? "停用" : "启用"}</button></div></article>)}</section>
      </div>}
      {data.jobs.length > 0 && <section className="panel"><div className="panel-head"><h3>最近任务</h3><span>任务在服务端执行，刷新页面后仍可查看</span></div><div className="commerce-job-list">{data.jobs.slice(0, 5).map(job => <div key={job.id}><strong>{job.workflow_id === "commerce-price-capture" ? "竞品价格采集" : "库存同步"}</strong><State value={job.status} /><span>{formatTime(job.created_at)}</span><small>{job.error_message || job.id}</small></div>)}</div></section>}
    </>}
    {historyProduct && <div className="commerce-modal-backdrop"><section className="commerce-modal" role="dialog" aria-modal="true" aria-label="商品价格历史"><div className="panel-head"><div><h3>{historyProduct.label}</h3><span>最近50次采集与人工核对记录</span></div><button className="icon-button" aria-label="关闭价格历史" onClick={() => setHistoryProduct(null)}><X size={18} /></button></div><a href={historyProduct.url} target="_blank" rel="noreferrer">打开商品原页 <ExternalLink size={13} /></a>
      <div className="commerce-form"><h4>人工核对价格</h4><p className="commerce-muted">自动采集受限时，核对原页后记录；会明确标注为人工来源。</p><div className="form-grid"><label>价格<input type="number" min="0" step="0.01" value={manual.price} onChange={e => setManual({ ...manual, price: e.target.value })} /></label><label>币种<select value={manual.currency} onChange={e => setManual({ ...manual, currency: e.target.value })}><option>CNY</option><option>USD</option><option>GBP</option><option>EUR</option></select></label></div><label>核对说明<input value={manual.note} onChange={e => setManual({ ...manual, note: e.target.value })} placeholder="注明所选规格、优惠条件、观察时间等" /></label><button className="button secondary" disabled={!!busy || !manual.price || manual.note.trim().length < 4 || !historyProduct.enabled} onClick={() => void action("manual", async () => { await api(`/api/commerce/competitors/${historyProduct.id}/manual-price`, { method: "POST", body: JSON.stringify(manual) }); setHistory(await api<Observation[]>(`/api/commerce/competitors/${historyProduct.id}/history`)); setManual({ ...manual, price: "", note: "" }); setNotice("人工核对记录已保存。"); })}>保存人工记录</button></div>
      {!history.length && <div className="commerce-empty">暂无价格历史</div>}{history.map(item => <article key={item.id} className="commerce-history"><div><State value={item.status} /><Price value={item} /><span>{formatTime(item.checked_at)}</span></div><p>{item.note}</p><small>记录时的规格：{item.sku_note || "未记录，请核对"}{item.stale ? " · 历史报价" : ""}</small>{item.evidence.excerpt && <blockquote>{item.evidence.excerpt}</blockquote>}<small>来源：{item.evidence.method || "未取得价格"}{item.evidence.html_sha256 ? ` · 页面指纹 ${item.evidence.html_sha256.slice(0, 16)}…` : ""}</small></article>)}
    </section></div>}
  </div>;
}
