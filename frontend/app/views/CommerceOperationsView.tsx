"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, ClipboardList, Database, FileUp, Loader2, Package, Plus, RefreshCw, Sparkles } from "lucide-react";
import { api, API_BASE } from "../lib/api";
import { formatTime } from "../lib/format";

const root = "/api/commerce/operations";
const kinds = { catalog: "商品与 SKU", orders: "订单明细", stock: "可用库存" };
const platforms: Record<string, string> = { xiaohongshu: "小红书", taobao: "淘宝", tmall: "天猫", other: "其他" };
const risks: Record<string, string> = { urgent: "优先核对", replenish: "建议补货", unknown: "数据不足", no_sales: "暂无有效销量", normal: "暂未触发" };
const statuses: Record<string, string> = { open: "待处理", in_progress: "处理中", resolved: "已处理", dismissed: "已忽略" };
type Kind = keyof typeof kinds;
type Source = { id: string; name: string; platform: string; currency: string; data_mode: "merchant" | "sample" };
type Item = { external_sku: string; sku: string | null; title: string; available_qty: number; incoming_qty: number; incoming_date: string | null; net_units: number; daily_units: number | null; cover_days: number | null; risk: string; suggested_qty: number | null; reason: string };
type Todo = { id: string; title: string; status: string; condition_active: number; assignee: string; due_date: string; note: string; updated_at: string; evidence: { as_of: string; sku?: string; suggested_qty?: number; reason?: string; issues?: string[] } };
type Batch = { id: string; kind: Kind; filename: string; status: string; row_count: number; committed_at: string; metadata: Record<string, string | boolean> };
type Report = { source: Source; as_of: string; window_start: string; window_end: string; lookback: number; issues: string[]; unmapped_skus: string[]; missing_stock_skus: string[]; summary: { catalog_skus: number; net_units: number; refunded_units: number; risk_skus: number; reported_paid_amount: string; amount_missing_lines: number }; items: Item[]; todos: Todo[]; imports: Batch[]; definitions: string[] };
type Perform = (label: string, work: () => Promise<void>) => Promise<void>;
type Field = { key: string; label: string; required: boolean };
type Inspection = { headers: string[]; row_count: number; fields: Field[]; suggested_mapping: Record<string, string> };
type Preview = { valid: boolean; batch_id: string | null; row_count: number; preview: Record<string, string | number | null>[]; errors: { line: number; message: string }[]; error_count: number; ignored_columns: string[] };
type Answer = { answer: string; model: string; source: { name: string; data_mode: string; as_of: string }; evidence: unknown; generated_at: string };
const dateNow = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());

export function CommerceOperationsView({ refreshVersion = 0 }: { refreshVersion?: number }) {
  const [sources, setSources] = useState<Source[]>([]);
  const [sourceId, setSourceId] = useState("");
  const [lookback, setLookback] = useState(7);
  const [data, setData] = useState<Report | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const lock = useRef(false);
  const requestId = useRef(0);
  const [create, setCreate] = useState(false);
  const [name, setName] = useState("");
  const [platform, setPlatform] = useState("xiaohongshu");
  const [currency, setCurrency] = useState("CNY");
  const [pane, setPane] = useState("overview");
  const reloadSources = useCallback(async () => {
    const result = await api<Source[]>(`${root}/sources`);
    setSources(result);
    setSourceId(old => result.some(s => s.id === old) ? old : result[0]?.id || "");
  }, []);
  const reload = useCallback(async () => {
    const current = ++requestId.current;
    if (!sourceId) { setData(null); return; }
    setLoading(true);
    try {
      const result = await api<Report>(`${root}/report?source_id=${encodeURIComponent(sourceId)}&lookback=${lookback}`);
      if (current === requestId.current) setData(result);
    } finally { if (current === requestId.current) setLoading(false); }
  }, [sourceId, lookback]);
  useEffect(() => { void reloadSources().catch(e => setError(e.message)).finally(() => setLoading(false)); }, [reloadSources, refreshVersion]);
  useEffect(() => { setData(null); setError(""); setNotice(""); void reload().catch(e => setError(e.message)); return () => { requestId.current++; }; }, [reload, refreshVersion]);
  const perform: Perform = async (label, work) => {
    if (lock.current) return;
    lock.current = true; setBusy(label); setError(""); setNotice("");
    try { await work(); } catch (e) { setError(e instanceof Error ? e.message : "操作未完成，请重试"); }
    finally { lock.current = false; setBusy(""); }
  };
  const origin = sources.find(s => s.id === sourceId);
  const report = data?.source.id === sourceId && data.lookback === lookback ? data : null;
  const addSource = async (demo: boolean) => {
    const result = await api<Source>(`${root}/${demo ? "demo" : "sources"}`, { method: "POST", body: demo ? undefined : JSON.stringify({ name, platform, currency, data_mode: "merchant" }) });
    await reloadSources(); setSourceId(result.id); setName(""); setCreate(false); setPane(demo ? "overview" : "imports");
  };
  return <div className="ops-workbench">
    <section className="panel">
      <div className="panel-head"><div><h3>把店铺报表变成今天的工作</h3><span>导入数据 → 核对风险 → 分配待办 → 记录处理结果</span></div><button className="button secondary" disabled={!!busy} onClick={() => setCreate(!create)}><Plus size={16} />新建店铺来源</button></div>
      <div className="commerce-filters"><label className="ops-source-label">当前数据来源<select disabled={!!busy} value={sourceId} onChange={e => setSourceId(e.target.value)}><option value="" disabled>选择店铺来源</option>{sources.map(s => <option key={s.id} value={s.id}>{s.data_mode === "sample" ? "[演示] " : ""}{s.name} · {platforms[s.platform]}</option>)}</select></label><label>统计窗口<select disabled={!!busy} value={lookback} onChange={e => setLookback(Number(e.target.value))}><option value={7}>完整 7 天</option><option value={30}>完整 30 天</option></select></label><button className="button secondary" disabled={!!busy || !sourceId} onClick={() => void perform("refresh", async () => { await reload(); setNotice("已重新读取报表；待办需点击“更新今日待办”重新评估。"); })}><RefreshCw size={15} />刷新报表</button></div>
      {origin && <div className={`ops-source-note ${origin.data_mode === "sample" ? "sample" : ""}`}><Database size={15} /><span>{origin.data_mode === "sample" ? "合成演示数据，用于演练流程；不能代表真实经营效果。" : "商家报表来源，内容由你导入；当前通过 CSV 更新，小红书官方接口尚未连接。"}</span></div>}
      {create && <div className="commerce-form"><div className="form-grid"><label>店铺或数据范围名称<input disabled={!!busy} value={name} onChange={e => setName(e.target.value)} maxLength={100} placeholder="如：我的小红书店铺" /></label><label>平台<select disabled={!!busy} value={platform} onChange={e => setPlatform(e.target.value)}>{Object.entries(platforms).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><label>报表币种<select disabled={!!busy} value={currency} onChange={e => setCurrency(e.target.value)}>{["CNY", "USD", "GBP", "EUR", "HKD"].map(c => <option key={c}>{c}</option>)}</select></label></div><p className="commerce-muted">一个来源对应一个店铺、一种币种和一套独立库存口径。共享库存先在报表中统一核对；跨来源不会合并计算。</p><button className="button primary" disabled={!!busy || !name.trim()} onClick={() => void perform("create", () => addSource(false))}>创建空白来源</button></div>}
      {!sources.length && !loading && <div className="commerce-empty"><Database size={28} /><h3>还没有店铺数据也可以先练习</h3><p>演示包含 3 个商品、订单、库存和一条补货待办。开店后再新建自己的真实来源。</p><button className="button primary" disabled={!!busy} onClick={() => void perform("demo", () => addSource(true))}>载入独立演示数据</button></div>}
      {!!sources.length && <details className="ops-help"><summary>还没开店？用独立演示数据练习</summary><p>每次会新建一个标为“合成演示”的来源，不会写入你选中的店铺。</p><button className="button secondary" disabled={!!busy} onClick={() => void perform("demo", () => addSource(true))}>新建演示来源</button></details>}
    </section>
    {error && <div className="ops-message error" role="alert">{error}</div>}{notice && <div className="ops-message" role="status">{notice}</div>}{busy && <div className="ops-busy" role="status"><Loader2 size={15} className="spin" />正在处理，请稍候…</div>}
    {origin && <><nav className="ops-nav" aria-label="店铺报表功能">{[["overview", "经营与库存"], ["imports", "导入数据"], ["tasks", "今日待办"], ["assistant", "AI 查询"]].map(([key, label]) => <button disabled={!!busy} key={key} aria-current={pane === key ? "page" : undefined} className={pane === key ? "active" : ""} onClick={() => setPane(key)}>{label}</button>)}</nav>
      {pane === "imports" && <ImportPanel key={sourceId} sourceId={sourceId} batches={report?.imports || []} busy={!!busy} perform={perform} reload={reload} notify={setNotice} />}
      {pane !== "imports" && !report && <div className="commerce-empty">{loading ? "正在读取店铺数据…" : error ? "报表读取失败，请点击刷新重试。" : "暂无报表"}</div>}
      {report && pane === "overview" && <Overview report={report} onImport={() => setPane("imports")} onTasks={() => setPane("tasks")} />}
      {report && pane === "tasks" && <TaskPanel report={report} busy={!!busy} perform={perform} reload={reload} notify={setNotice} />}
      {report && pane === "assistant" && <Assistant key={`${sourceId}:${lookback}`} source={origin} lookback={lookback} busy={!!busy} perform={perform} />}
    </>}
  </div>;
}

function Overview({ report, onImport, onTasks }: { report: Report; onImport: () => void; onTasks: () => void }) {
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const matched = report.items.filter(i => [i.title, i.sku || "", i.external_sku].some(s => s.toLowerCase().includes(query.toLowerCase())));
  const offset = Math.min(page * 50, Math.max(0, Math.ceil(matched.length / 50) - 1) * 50);
  return <>
    <div className="commerce-metrics">
      <div><Package size={18} /><span>已映射商品</span><strong>{report.summary.catalog_skus}</strong><small>独立来源内的平台 SKU 数量</small></div>
      <div><CheckCircle2 size={18} /><span>期间有效销售件数</span><strong>{report.summary.net_units}</strong><small>已排除取消和退款件数</small></div>
      <div><AlertTriangle size={18} /><span>需要核对的 SKU</span><strong>{report.summary.risk_skus}</strong><small>仅计算数据条件足够的商品</small></div>
      <div><ClipboardList size={18} /><span>未关闭待办</span><strong>{report.todos.filter(t => ["open", "in_progress"].includes(t.status)).length}</strong><small>风险评估后由人确认处理</small></div>
    </div>
    <p className="commerce-muted">库存日期：{report.as_of} · 销量期间：{report.window_start} 至 {report.window_end} · 已退款 {report.summary.refunded_units} 件。数据来自手动导入的报表。</p>
    {!!report.issues.length && <section className="ops-issues"><h4><AlertTriangle size={17} />先核对这些数据</h4><ul>{report.issues.map(issue => <li key={issue}>{issue}</li>)}</ul>{!!report.unmapped_skus.length && <p>未映射编码：{report.unmapped_skus.join("、")}</p>}{!!report.missing_stock_skus.length && <p>缺少库存的编码：{report.missing_stock_skus.join("、")}</p>}<button className="button secondary" onClick={onImport}>去导入或修正报表</button></section>}
    <section className="panel"><div className="panel-head"><div><h3>库存风险与补货估算</h3><span>根据日均有效销量、采购交期和安全天数计算</span></div><button className="button primary" onClick={onTasks}>查看与更新待办</button></div>
      <input aria-label="搜索报表商品" value={query} onChange={e => { setQuery(e.target.value); setPage(0); }} placeholder="搜索商品名称、内部或平台 SKU" />
      <div className="table-wrap ops-table"><table><thead><tr><th>商品／SKU</th><th>可用／在途</th><th>期间销量／日均</th><th>可支撑天数</th><th>补货参考量</th><th>判断与依据</th></tr></thead><tbody>{matched.slice(offset, offset + 50).map(i => <tr key={i.external_sku}><td><strong>{i.title}</strong><small>{i.sku || "未映射"} · {i.external_sku}</small></td><td>{i.available_qty} / {i.incoming_qty}<small>{i.incoming_date ? `预计到货 ${i.incoming_date}` : "无在途到货日期"}</small></td><td>{i.net_units} / {i.daily_units ?? "—"}</td><td>{i.cover_days ?? "—"}</td><td><strong>{i.suggested_qty ?? "—"}</strong></td><td><span className={`commerce-state ${i.risk === "normal" ? "good" : ""}`}>{risks[i.risk]}</span><small>{i.reason}</small></td></tr>)}{!matched.length && <tr><td colSpan={6}>暂无匹配的库存。先导入商品、订单与可用库存报表。</td></tr>}</tbody></table></div>
      <div className="commerce-pagination"><span>共 {matched.length} 条，每页 50 条</span><button className="button secondary" disabled={!offset} onClick={() => setPage(Math.max(0, page - 1))}>上一页</button><button className="button secondary" disabled={offset + 50 >= matched.length} onClick={() => setPage(page + 1)}>下一页</button></div>
      <details className="ops-help"><summary>查看计算口径</summary><p>目标库存 = 向上取整（日均有效销量 ×（采购交期 + 安全天数））。补货参考量 = 目标库存 − 可用库存 − 目标期间内预计到货的在途量，最低为 0。到货前可能缺货时仍会提示优先核对。</p><ul>{report.definitions.map(d => <li key={d}>{d}</li>)}</ul><p>已提供的明细实付金额合计：{report.summary.reported_paid_amount} {report.source.currency}，{report.summary.amount_missing_lines} 条有效明细未提供金额。当前不计算净收入和利润。</p></details>
    </section>
  </>;
}

function ImportPanel({ sourceId, batches, busy, perform, reload, notify }: { sourceId: string; batches: Batch[]; busy: boolean; perform: Perform; reload: () => Promise<void>; notify: (message: string) => void }) {
  const [kind, setKind] = useState<Kind>("catalog");
  const [file, setFile] = useState<File | null>(null);
  const [inspection, setInspection] = useState<Inspection | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<Preview | null>(null);
  const [meta, setMeta] = useState({ period_start: "", period_end: "", complete_period: false, as_of: dateNow(), available_confirmed: false });
  const [reverting, setReverting] = useState("");
  const changeMeta = (values: Partial<typeof meta>) => { setMeta({ ...meta, ...values }); setPreview(null); };
  const choose = async (selected: File | null) => {
    setFile(selected); setInspection(null); setPreview(null); setMapping({});
    if (!selected) return;
    if (selected.size > 2 * 1024 * 1024) throw new Error("文件不能超过 2MB；请按日期拆分订单报表。");
    const form = new FormData(); form.set("file", selected); form.set("kind", kind);
    const result = await api<Inspection>(`${root}/imports/inspect`, { method: "POST", body: form });
    setInspection(result); setMapping(result.suggested_mapping);
  };
  const verify = async () => {
    if (!file) return;
    const form = new FormData(); form.set("source_id", sourceId); form.set("kind", kind); form.set("file", file); form.set("mapping", JSON.stringify(mapping)); form.set("metadata", JSON.stringify(meta));
    setPreview(null);
    setPreview(await api<Preview>(`${root}/imports/preview`, { method: "POST", body: form }));
  };
  const latest = (type: Kind) => batches.find(b => b.kind === type && b.status === "committed")?.id;
  return <>
    <section className="panel"><div className="panel-head"><div><h3>先预览，再确认入库</h3><span>支持 UTF-8／GB18030 CSV，每批最多 5,000 行、2MB</span></div><a className="button secondary" href={`${API_BASE}${root}/templates/${kind}.csv`} download>下载字段模板</a></div>
      <div className="commerce-info">建议依次导入商品与 SKU → 订单 → 可用库存。Excel 请先另存为 CSV UTF-8；编号列用文本保留前导零。仅保存映射后的业务字段，姓名、电话、收货地址等未映射列会被丢弃。模板是本平台格式，可手动对应商家后台导出的列。</div>
      <fieldset disabled={busy} className="ops-fieldset"><div className="form-grid"><label>1. 报表类型<select value={kind} onChange={e => { setKind(e.target.value as Kind); setFile(null); setInspection(null); setPreview(null); setMapping({}); }}>{Object.entries(kinds).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><label>2. 选择 CSV 文件<input key={kind} type="file" accept=".csv,text/csv" onChange={e => void perform("inspect", () => choose(e.target.files?.[0] || null))} /></label></div>
        {kind === "orders" && <><div className="form-grid"><label>报表覆盖开始日期<input type="date" value={meta.period_start} max={dateNow()} onChange={e => changeMeta({ period_start: e.target.value })} /></label><label>报表覆盖结束日期<input type="date" value={meta.period_end} max={dateNow()} onChange={e => changeMeta({ period_end: e.target.value })} /></label></div><label className="commerce-check"><input type="checkbox" checked={meta.complete_period} onChange={e => changeMeta({ complete_period: e.target.checked })} />本次报表包含所选期间所有商品的订单明细，包含取消、退款等最新状态</label><p className="commerce-muted">同一“订单编号 + 明细编号”更新为最后导入的版本。订单不会因新文件缺少某行而删除；请带上已取消明细。退款件数填写截至导出时的累计值。日期用 YYYY-MM-DD；未知状态会在预览中提示修正。</p></>}
        {kind === "stock" && <><label>库存快照日期<input type="date" value={meta.as_of} max={dateNow()} onChange={e => changeMeta({ as_of: e.target.value })} /></label><label className="commerce-check"><input type="checkbox" checked={meta.available_confirmed} onChange={e => changeMeta({ available_confirmed: e.target.checked })} />这是完整的可用库存快照，已扣除占用，每个平台 SKU 汇总为一行</label><p className="commerce-muted">每次库存导入会替换该来源的完整快照，不与旧快照相加。在途仅填写尚未入库、且未包含在可用库存中的数量。</p></>}
        {kind === "catalog" && <p className="commerce-muted">内部 SKU 是你稳定使用的商品编码；每个规格应单独编码。采购交期和安全天数由你核对填写，不由模型猜测。重复平台 SKU 更新映射。</p>}
        {inspection && <><h4>3. 对应字段（已识别 {inspection.row_count} 行）</h4><div className="form-grid">{inspection.fields.map(field => <label key={field.key}>{field.label}{field.required ? " *" : "（选填）"}<select value={mapping[field.key] || ""} onChange={e => { setMapping({ ...mapping, [field.key]: e.target.value }); setPreview(null); }}><option value="">{field.required ? "请选择对应列" : "不导入此字段"}</option>{inspection.headers.map(h => <option key={h} value={h}>{h}</option>)}</select></label>)}</div><button className="button secondary" disabled={!inspection.fields.every(f => !f.required || mapping[f.key])} onClick={() => void perform("preview", verify)}><FileUp size={16} />校验并预览</button></>}
      </fieldset>
      {preview && <div className="ops-preview"><h4>{preview.valid ? `校验通过，共 ${preview.row_count} 行` : `发现 ${preview.error_count} 处错误，请修正文件后重新上传`}</h4>{preview.errors.slice(0, 10).map((e, index) => <p className="commerce-low" key={index}>第 {e.line} 行：{e.message}</p>)}{!!preview.ignored_columns.length && <p className="commerce-muted">不保存的列：{preview.ignored_columns.join("、")}</p>}<div className="table-wrap"><table><thead><tr>{inspection?.fields.map(f => <th key={f.key}>{f.label}</th>)}</tr></thead><tbody>{preview.preview.map((row, index) => <tr key={index}>{inspection?.fields.map(f => <td key={f.key}>{row[f.key] ?? "—"}</td>)}</tr>)}</tbody></table></div><p className="commerce-muted">最多预览前 20 行。确认后才生效；预览 30 分钟有效。</p><button className="button primary" disabled={busy || !preview.valid || !preview.batch_id} onClick={() => void perform("commit", async () => { await api(`${root}/imports/${preview.batch_id}/commit`, { method: "POST" }); setPreview(null); await reload(); notify("已入库。报表已刷新，请在今日待办中重新评估风险。"); })}>4. 确认导入 {preview.row_count} 行</button></div>}
      <details className="ops-help"><summary>订单状态与金额口径</summary><p>有效状态：paid／已付款／待发货，shipped／已发货／待收货，completed／已完成／交易完成。取消：cancelled／已取消／交易关闭。未付款：unpaid／待付款。已退款件数按累计成功退款对应件数填写，申请中的退款请先人工核对。</p><p>实付金额是每条订单明细的金额，不要将订单总金额复制到每一行；单个来源只导入同一币种。退款件数不等于退款金额，系统不会用它推算净收入。</p></details>
    </section>
    <section className="panel"><div className="panel-head"><h3>导入记录</h3><span>最近 50 批，撤销只允许从同类最新一批开始</span></div><div className="table-wrap"><table><thead><tr><th>报表与文件</th><th>行数／时间</th><th>状态</th><th>操作</th></tr></thead><tbody>{batches.map(b => <tr key={b.id}><td>{kinds[b.kind]}<small>{b.filename}</small></td><td>{b.row_count}<small>{formatTime(b.committed_at)}</small></td><td>{b.status === "committed" ? "已生效" : "已撤销"}</td><td>{latest(b.kind) === b.id && (reverting === b.id ? <div className="commerce-actions"><span>撤销将恢复上一版本。</span><button className="button secondary" disabled={busy} onClick={() => void perform("revert", async () => { await api(`${root}/imports/${b.id}/revert`, { method: "POST" }); setReverting(""); await reload(); notify("批次已撤销，请重新评估今日待办。"); })}>确认撤销</button><button className="button secondary" disabled={busy} onClick={() => setReverting("")}>取消</button></div> : <button className="button secondary" disabled={busy} onClick={() => setReverting(b.id)}>撤销此批</button>)}</td></tr>)}{!batches.length && <tr><td colSpan={4}>暂无已确认的导入</td></tr>}</tbody></table></div></section>
  </>;
}

function TaskPanel({ report, busy, perform, reload, notify }: { report: Report; busy: boolean; perform: Perform; reload: () => Promise<void>; notify: (message: string) => void }) {
  const [showClosed, setShowClosed] = useState(false);
  const [count, setCount] = useState(30);
  const tasks = report.todos.filter(t => showClosed || ["open", "in_progress"].includes(t.status));
  return <section className="panel"><div className="panel-head"><div><h3>今日待办</h3><span>重复评估不会重复创建；负责人和处理状态由人维护</span></div><button className="button primary" disabled={busy} onClick={() => void perform("evaluate", async () => { const result = await api<{ created: number; active_conditions: number }>(`${root}/evaluate`, { method: "POST", body: JSON.stringify({ source_id: report.source.id, lookback: report.lookback }) }); await reload(); notify(`评估完成：新建 ${result.created} 条，当前触发 ${result.active_conditions} 条规则。`); })}><RefreshCw size={16} />更新今日待办</button></div><div className="commerce-info">导入或撤销数据后，点击上方按钮重新评估。任务的判断依据会保留库存日期；旧快照不代表当前库存。这里记录工作分配，暂不向负责人发送通知。</div><label className="commerce-check ops-task-filter"><input type="checkbox" checked={showClosed} onChange={e => setShowClosed(e.target.checked)} />同时显示已处理与已忽略（共 {report.todos.length} 条）</label>{tasks.slice(0, count).map(t => <TaskCard key={JSON.stringify(t)} task={t} busy={busy} perform={perform} reload={reload} />)}{!tasks.length && <div className="commerce-empty">当前没有待处理任务。导入数据后可更新待办查看结果。</div>}{tasks.length > count && <button className="button secondary" onClick={() => setCount(count + 30)}>再显示 30 条</button>}</section>;
}

function TaskCard({ task, busy, perform, reload }: { task: Todo; busy: boolean; perform: Perform; reload: () => Promise<void> }) {
  const [form, setForm] = useState({ status: task.status, assignee: task.assignee, due_date: task.due_date, note: task.note });
  const [events, setEvents] = useState<Array<{ id: number; actor: string; action: string; created_at: string; detail: unknown }> | null>(null);
  const actions: Record<string, string> = { created: "生成待办", updated: "人工更新", reopened: "风险再次出现，重新打开", condition_cleared: "本次规则未触发" };
  return <article className="ops-task"><div className="panel-head"><h4>{task.title}</h4><span className={`commerce-state ${task.condition_active ? "" : "good"}`}>{task.condition_active ? "上次评估仍触发" : "上次评估已不再触发"}</span></div><p className="commerce-muted">依据日期：{task.evidence.as_of} {task.evidence.sku && `· SKU ${task.evidence.sku} · 补货参考 ${task.evidence.suggested_qty ?? "—"} 件`}<br />{task.evidence.reason || task.evidence.issues?.join("；")}</p><fieldset disabled={busy} className="ops-fieldset"><div className="ops-task-fields"><label>处理状态<select value={form.status} onChange={e => setForm({ ...form, status: e.target.value })}>{Object.entries(statuses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><label>负责人<input maxLength={80} value={form.assignee} placeholder="填写姓名或岗位" onChange={e => setForm({ ...form, assignee: e.target.value })} /></label><label>到期日期<input type="date" value={form.due_date} onChange={e => setForm({ ...form, due_date: e.target.value })} /></label></div><label>处理说明（关闭任务时必填）<textarea rows={2} maxLength={500} value={form.note} placeholder="如：已联系供应商，预计周五补货；请勿填顾客隐私" onChange={e => setForm({ ...form, note: e.target.value })} /></label><div className="commerce-actions"><button className="button secondary" disabled={["resolved", "dismissed"].includes(form.status) && form.note.trim().length < 4} onClick={() => void perform("todo", async () => { await api(`${root}/todos/${task.id}`, { method: "PATCH", body: JSON.stringify(form) }); await reload(); })}>保存处理记录</button><button className="button secondary" onClick={() => void perform("history", async () => setEvents(await api(`${root}/todos/${task.id}/events`)))}>查看操作记录</button></div></fieldset>{events && <details open className="ops-help"><summary>最近操作</summary>{events.map(e => <div className="ops-event" key={e.id}><span>{formatTime(e.created_at)} · {actions[e.action] || e.action} · {e.actor}</span><pre>{JSON.stringify(e.detail, null, 2)}</pre></div>)}</details>}</article>;
}

function Assistant({ source, lookback, busy, perform }: { source: Source; lookback: number; busy: boolean; perform: Perform }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Answer | null>(null);
  return <section className="panel"><div className="panel-head"><div><h3><Sparkles size={17} /> 用店铺数据回答</h3><span>先选择查询范围，再调用只读工具，最后组织答案</span></div></div><div className="commerce-info">使用管理后台已配置的文本模型，仅查询当前来源“{source.name}”。提问后，问题和选中的业务摘要会发送给该模型服务。金额计算、库存风险和任务状态来自数据库；回答附上证据。模型不会执行采购、退款或修改库存。</div><div className="ops-suggestions">{["哪些商品需要优先核对补货？", "汇总最近 7 天销售件数和数据缺口", "目前有哪些待办还没处理？"].map(q => <button className="button secondary" disabled={busy} key={q} onClick={() => setQuestion(q)}>{q}</button>)}</div><label>你的问题<textarea disabled={busy} maxLength={2000} rows={3} value={question} placeholder="如：SKU CUP-A 为什么需要补货？" onChange={e => setQuestion(e.target.value)} /></label><button className="button primary ops-ask" disabled={busy || question.trim().length < 2} onClick={() => void perform("ask", async () => { setAnswer(null); setAnswer(await api<Answer>(`${root}/ask`, { method: "POST", body: JSON.stringify({ source_id: source.id, lookback, question }) })); })}><Sparkles size={16} />查询并解释</button>{answer && <article className="ops-answer"><p>{answer.answer}</p><footer>[1] {answer.source.name} · 库存日期 {answer.source.as_of} · {answer.source.data_mode === "sample" ? "合成演示数据" : "导入报表"}<br />使用模型：{answer.model || "配置的文本模型"} · {formatTime(answer.generated_at)}</footer><details className="ops-help"><summary>查看本次查询证据</summary><pre>{JSON.stringify(answer.evidence, null, 2)}</pre></details></article>}<details className="ops-help"><summary>管理员：通过 MCP 读取这些报表</summary><p>此工作台直接调用只读查询函数；同一查询能力也提供 MCP 接口，可在 MCP 管理中另行配置。对话页面不会自动获得访问权限。</p><p>接口：<code>/api/commerce/operations/mcp</code><br />当前来源编号：<code>{source.id}</code><br />工具：commerce_sources_list、commerce_operations_read。服务受管理员认证保护；如注册到公共对话，仅允许 admin 角色，避免暴露经营数据。</p></details></section>;
}
