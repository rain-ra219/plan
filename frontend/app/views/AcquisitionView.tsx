"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowRight, Check, ClipboardList, Download, ExternalLink, FileText, Loader2, MessageSquare, Plus, RefreshCw, Search, Sparkles, Target, X } from "lucide-react";
import { api, API_BASE } from "../lib/api";
import { ACQUISITION_ROOT as root, acquisitionQuery, acquisitionRate, acquisitionScopeLabel, acquisitionTime, confirmations, emptyFilters, emptyScope, fetchAcquisitionCsv, isoDateTime, leadEditor, leadUpdate, outcomes, priorities, validities, validateAcquisitionScope, type AcquisitionAnalysis, type AcquisitionContent, type AcquisitionLead, type AcquisitionOverview, type AcquisitionPage, type AcquisitionScope, type Confirmation, type LeadEditor } from "../lib/acquisition";
import "./acquisition.css";

type Tab = "content" | "leads" | "review";
type Perform = (label: string, work: () => Promise<void>) => Promise<boolean>;
type ReportDirty = (key: string, value: boolean) => void;
const tabs: Record<Tab, string> = { content: "内容与来源", leads: "咨询与跟进", review: "效果复盘" };
const contentStatuses = { draft: "草稿", reviewed: "已审核", published: "已登记发布" };
const messageOf = (error: unknown) => error instanceof Error ? error.message : "操作未完成，请重试。";
const NEW = "__new__";

function useDirty(key: string, value: boolean, report: ReportDirty) {
  useEffect(() => { report(key, value); return () => report(key, false); }, [key, value, report]);
}

export function AcquisitionView({ refreshVersion = 0, onDirtyChange }: { refreshVersion?: number; onDirtyChange?: (value: boolean) => void }) {
  const [tab, setTab] = useState<Tab>("content");
  const [overview, setOverview] = useState<AcquisitionOverview | null>(null);
  const [demoMode, setDemoMode] = useState(false);
  const [page, setPage] = useState<AcquisitionPage | null>(null);
  const [selected, setSelected] = useState("");
  const [detail, setDetail] = useState<AcquisitionLead | null>(null);
  const [contentId, setContentId] = useState(NEW);
  const [showInquiry, setShowInquiry] = useState(false);
  const [filters, setFilters] = useState({ ...emptyFilters });
  const [scope, setScope] = useState({ ...emptyScope });
  const [scopeDraft, setScopeDraft] = useState({ ...emptyScope });
  const [ownerSearch, setOwnerSearch] = useState("");
  const [search, setSearch] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [loading, setLoading] = useState(true);
  const [leadLoading, setLeadLoading] = useState(false);
  const [editorEpoch, setEditorEpoch] = useState(0);
  const [dirtyMap, setDirtyMap] = useState<Record<string, boolean>>({});
  const dirty = Object.values(dirtyMap).some(Boolean);
  const dirtyRef = useRef(dirty); dirtyRef.current = dirty;
  const selectedRef = useRef(selected); selectedRef.current = selected;
  const filterRef = useRef(filters); filterRef.current = filters;
  const scopeRef = useRef(scope); scopeRef.current = scope;
  const overviewRequest = useRef(0), pageRequest = useRef(0), detailRequest = useRef(0), lock = useRef(false);
  const reportDirty = useCallback<ReportDirty>((key, value) => setDirtyMap(current => current[key] === value ? current : { ...current, [key]: value }), []);
  const reloadOverview = useCallback(async () => {
    const request = ++overviewRequest.current;
    const key = acquisitionQuery(scopeRef.current);
    try {
      const result = await api<AcquisitionOverview>(`${root}/overview${key ? `?${key}` : ""}`);
      if (request === overviewRequest.current && key === acquisitionQuery(scopeRef.current)) { setOverview(result); setDemoMode(!!result.demo_mode); }
    } catch (error) { if (request === overviewRequest.current && key === acquisitionQuery(scopeRef.current)) throw error; }
  }, []);
  const reloadPage = useCallback(async () => {
    const request = ++pageRequest.current;
    const key = acquisitionQuery(scopeRef.current, filterRef.current);
    try {
      const result = await api<AcquisitionPage>(`${root}/leads?${key}`);
      if (request === pageRequest.current && key === acquisitionQuery(scopeRef.current, filterRef.current)) setPage(result);
    } catch (error) { if (request === pageRequest.current && key === acquisitionQuery(scopeRef.current, filterRef.current)) throw error; }
  }, []);
  const reloadDetail = useCallback(async (id: string) => {
    const request = ++detailRequest.current;
    if (!id) return;
    setLeadLoading(true);
    try {
      const result = await api<AcquisitionLead>(`${root}/leads/${encodeURIComponent(id)}`);
      if (request === detailRequest.current && selectedRef.current === id) setDetail(result);
    } catch (error) { if (request === detailRequest.current && selectedRef.current === id) throw error;
    } finally { if (request === detailRequest.current) setLeadLoading(false); }
  }, []);
  const refresh = useCallback(async () => {
    await Promise.all([reloadOverview(), reloadPage(), selectedRef.current ? reloadDetail(selectedRef.current) : Promise.resolve()]);
  }, [reloadOverview, reloadPage, reloadDetail]);
  const refreshAfterSave = useCallback(async () => {
    try { await Promise.all([reloadOverview(), reloadPage()]); }
    catch { setNotice("操作已保存，列表刷新未完成；可稍后点击刷新。请勿重复提交。"); }
  }, [reloadOverview, reloadPage]);
  const perform = useCallback<Perform>(async (label, work) => {
    if (lock.current) return false;
    lock.current = true; setBusy(label); setError(""); setNotice("");
    try { await work(); return true; }
    catch (error) { setError(messageOf(error)); return false; }
    finally { lock.current = false; setBusy(""); }
  }, []);
  useEffect(() => {
    if (dirtyRef.current) { setNotice("表单还有未保存的内容，已保留填写。保存或放弃后，再刷新数据。"); return; }
    setLoading(true);
    void refresh().catch(error => setError(messageOf(error))).finally(() => setLoading(false));
  }, [refreshVersion, scope, refresh]);
  useEffect(() => {
    void reloadPage().catch(error => setError(messageOf(error)));
    return () => { pageRequest.current++; };
  }, [filters, reloadPage]);
  useEffect(() => {
    setDetail(null);
    if (selected) void reloadDetail(selected).catch(error => setError(messageOf(error)));
    return () => { detailRequest.current++; };
  }, [selected, reloadDetail]);
  useEffect(() => () => { overviewRequest.current++; pageRequest.current++; detailRequest.current++; }, []);
  useEffect(() => { onDirtyChange?.(dirty || !!busy); return () => onDirtyChange?.(false); }, [dirty, busy, onDirtyChange]);
  useEffect(() => {
    if (!dirty) return;
    const guard = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [dirty]);
  const allowLeave = () => !busy && (!dirty || window.confirm("还有未保存的内容。放弃填写并切换吗？"));
  function switchTab(next: Tab) {
    if (next === tab || !allowLeave()) return;
    setDirtyMap({}); setEditorEpoch(value => value + 1); setTab(next); setShowInquiry(false);
  }
  function selectLead(id: string) {
    if (id === selected || !allowLeave()) return;
    selectedRef.current = id; setDirtyMap({}); setSelected(id); setShowInquiry(false); setError("");
  }
  function selectContent(id: string) {
    if (id === contentId || !allowLeave()) return;
    setDirtyMap({}); setContentId(id); setEditorEpoch(value => value + 1); setError("");
  }
  function changeFilter(change: Partial<typeof filters>) {
    const next = { ...filterRef.current, ...change, offset: change.offset ?? 0 };
    filterRef.current = next; pageRequest.current++; setPage(null); setFilters(next);
  }
  function applyScope(next: AcquisitionScope) {
    if (busy) return;
    try { validateAcquisitionScope(next); } catch (error) { setError(messageOf(error)); return; }
    if (dirtyRef.current) { setNotice("先保存或放弃当前填写，再应用统计范围；未保存的内容已保留。"); return; }
    scopeRef.current = { ...next }; setScopeDraft({ ...next });
    overviewRequest.current++; pageRequest.current++; detailRequest.current++;
    setScope({ ...next }); setOverview(null); setPage(null); setSelected(""); selectedRef.current = ""; setDetail(null); setError("");
    const nextFilters = { ...filterRef.current, offset: 0 }; filterRef.current = nextFilters; setFilters(nextFilters);
  }
  function openQueue(stage: string) {
    if (busy) return;
    changeFilter({ stage, q: "", validity: "all", priority: "all", owner: "" }); setSearch(""); setOwnerSearch("");
  }
  async function downloadCsv() {
    await perform("导出当前筛选", async () => {
      const blob = await fetchAcquisitionCsv(API_BASE, acquisitionQuery(scopeRef.current, filterRef.current, false));
      const url = URL.createObjectURL(blob), link = document.createElement("a");
      try { link.href = url; link.download = "acquisition-leads.csv"; document.body.appendChild(link); link.click(); }
      finally { link.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000); }
      setNotice("当前筛选结果已导出。包含所有匹配页，最多 10,000 条。");
    });
  }
  const current = detail?.id === selected ? detail : null;
  const metrics = overview?.metrics;

  return <div className="acq-workbench">
    <section className="acq-hero"><div><span className="acq-eyebrow"><Target size={14} /> 内容获客工作台</span><h2>让一次主动咨询，有人跟进、有结果可查。</h2><p>从内容到咨询，再到人工确认的结果。先走完一个渠道的业务流程。</p><div className="acq-steps"><span>审核内容</span><ArrowRight size={13} /><span>登记咨询</span><ArrowRight size={13} /><span>人工跟进</span><ArrowRight size={13} /><span>复盘来源</span></div></div><button className="acq-button" disabled={!!busy || loading} onClick={() => {
      if (!allowLeave()) return;
      setDirtyMap({}); setEditorEpoch(value => value + 1);
      void perform("刷新数据", refresh);
    }}><RefreshCw size={16} />刷新</button></section>
    {demoMode ? <div className="acq-demo-banner"><strong>合成演示</strong>内容、客户及结果均为样例，不代表真实发布或成交。</div> : <p className="acq-muted">主动咨询 → 人工跟进。内容发布及消息发送由你在原平台完成。</p>}
    <section className="acq-card acq-scope"><div className="acq-section-heading"><div><h3>咨询范围</h3><p className="acq-muted">按咨询发生日期筛选，使用北京时间、包含起止当天。统计这批咨询的当前结果，非期间成交；内容档案篇数保持全量。</p></div></div><form onSubmit={event => { event.preventDefault(); applyScope(scopeDraft); }}><label>开始咨询日期<input type="date" value={scopeDraft.date_from} onChange={event => setScopeDraft(current => ({ ...current, date_from: event.target.value }))} /></label><label>结束咨询日期<input type="date" value={scopeDraft.date_to} onChange={event => setScopeDraft(current => ({ ...current, date_to: event.target.value }))} /></label><label>咨询渠道<select value={scopeDraft.source_platform} onChange={event => setScopeDraft(current => ({ ...current, source_platform: event.target.value }))}><option value="">全部渠道</option>{Array.from(new Set([...(overview?.platforms || []), scopeDraft.source_platform].filter(Boolean))).map(platform => <option key={platform} value={platform}>{platform}</option>)}</select></label><button className="acq-button acq-primary" type="submit" disabled={!!busy}>应用范围</button><button className="acq-button" type="button" disabled={!!busy} onClick={() => applyScope({ ...emptyScope })}>重置范围</button></form><p className="acq-scope-current" role="status">当前应用：{acquisitionScopeLabel(scope)}{loading ? " · 正在读取…" : ""}</p></section>
    <div className="acq-metrics"><Metric label="范围内咨询" value={metrics?.leads_total} hint="按咨询发生日期、渠道去重统计" /><Metric label="人工确认有效" value={metrics?.valid_total} hint={`有效率 ${acquisitionRate(metrics?.valid_rate)} · 范围内咨询为分母`} /><Metric label="到期未跟进" value={metrics?.overdue_count} hint="范围内继续跟进且已过计划时间" /><Metric label="当前有效成交" value={metrics?.won_total} hint={`确认来源 ${metrics?.confirmed_source_won ?? 0} · 未确认来源 ${metrics?.unknown_source_won ?? 0}`} /></div>
    {!!metrics?.order_review_total && <div className="acq-message acq-error" role="status">{metrics.order_review_total} 条成交关联订单已取消或全额退款，需要人工复核，暂不计入成交数。</div>}
    {error && <div className="acq-message acq-error" role="alert"><span>{error} {error.includes("版本") || error.includes("修改") ? "填写内容已保留。可先复制内容，再刷新核对最新记录。" : ""}</span><button aria-label="关闭错误提示" onClick={() => setError("")}><X size={15} /></button></div>}
    {notice && <div className="acq-message" role="status"><Check size={16} /><span>{notice}</span></div>}
    {busy && <div className="acq-working" role="status"><Loader2 size={16} className="spin" />{busy}…</div>}
    <div className="acq-tabs" role="tablist" aria-label="获客流程">{Object.entries(tabs).map(([key, label], index) => <button key={key} role="tab" aria-selected={tab === key} aria-controls={`acq-panel-${key}`} id={`acq-tab-${key}`} className={tab === key ? "active" : ""} disabled={!!busy} onClick={() => switchTab(key as Tab)}><span>0{index + 1}</span>{label}</button>)}</div>

    {tab === "content" && <section role="tabpanel" id="acq-panel-content" aria-labelledby="acq-tab-content" className="acq-content-layout">
      <aside className="acq-card acq-catalog"><div className="acq-section-heading"><h3><FileText size={17} />内容档案</h3><button className="acq-icon-button" aria-label="新建获客内容" disabled={!!busy} onClick={() => selectContent(NEW)}><Plus size={18} /></button></div><p className="acq-muted">记录经过审核的内容及实际发布链接，为咨询来源提供依据。</p><div className="acq-record-list">{overview?.contents.map(content => <button key={content.id} className={`acq-record ${content.id === contentId ? "selected" : ""}`} disabled={!!busy} onClick={() => selectContent(content.id)}><strong>{content.title}</strong><span>{content.platform || "渠道待填"} · {contentStatuses[content.status]}</span><small>确认来源咨询 {content.leads_count ?? 0} · 成交 {content.won_count ?? 0}</small></button>)}{!overview?.contents.length && <div className="acq-empty-small">还没有内容。从一篇能说明产品价值的内容开始。</div>}</div><button className="acq-button acq-add" disabled={!!busy} onClick={() => selectContent(NEW)}><Plus size={15} />新建内容</button></aside>
      <ContentEditor key={`${contentId}-${editorEpoch}`} content={overview?.contents.find(content => content.id === contentId) || null} drafts={overview?.published_drafts || []} busy={!!busy} reportDirty={reportDirty} perform={perform} onSaved={async content => { setOverview(current => current ? { ...current, contents: current.contents.some(item => item.id === content.id) ? current.contents.map(item => item.id === content.id ? { ...item, ...content } : item) : [content, ...current.contents] } : current); setContentId(content.id); setNotice(content.status === "published" ? "实际发布链接已登记。可以关联收到的主动咨询。" : content.status === "reviewed" ? "审核已确认。人工发布后，可在这里登记链接。" : "内容已保存。审核后，可登记实际发布链接。"); await refreshAfterSave(); }} />
    </section>}

    {tab === "leads" && <section role="tabpanel" id="acq-panel-leads" aria-labelledby="acq-tab-leads">
      <div className="acq-section-heading"><div><h3>主动咨询与人工跟进</h3><p className="acq-muted">已有 CSV 线索也会出现在这里。新增咨询只保存到本地，不会自动发送飞书或客户消息。</p></div><div className="acq-header-actions"><button className="acq-button" disabled={!!busy || !page} onClick={() => void downloadCsv()}><Download size={15} />导出当前筛选</button><button className="acq-button acq-primary" disabled={!!busy} onClick={() => { if (!allowLeave()) return; setDirtyMap({}); setEditorEpoch(value => value + 1); setShowInquiry(value => !value); }}><Plus size={16} />{showInquiry ? "收起登记" : "登记主动咨询"}</button></div></div>
      <div className="acq-queues" aria-label="跟进工作队列">{[{ stage: "overdue", label: "逾期待跟进", count: metrics?.overdue_count }, { stage: "today", label: "今日计划", count: metrics?.today_count }, { stage: "unassigned", label: "尚未分配", count: metrics?.unassigned_count }, { stage: "unscheduled", label: "尚未安排", count: metrics?.unscheduled_count }].map(queue => <button key={queue.stage} disabled={!!busy} className={filters.stage === queue.stage ? "active" : ""} onClick={() => openQueue(queue.stage)}><span>{queue.label}</span><strong>{queue.count ?? "—"}</strong></button>)}</div><p className="acq-muted acq-queue-note">队列数量遵循上方咨询范围。今日计划包含今天已逾期事项，可能与逾期队列重叠；这里只提示待办，不发送通知。</p>
      {showInquiry && <InquiryEditor key={editorEpoch} contents={overview?.contents || []} reportDirty={reportDirty} busy={!!busy} perform={perform} onSaved={async result => { selectedRef.current = result.id; setSelected(result.id); setShowInquiry(false); setNotice(result.duplicate ? "该咨询已存在，已打开原记录。" : "咨询已保存，可以开始人工确认与跟进。"); await refreshAfterSave(); }} />}
      <div className="acq-lead-layout"><aside className="acq-card acq-catalog">
        <form className="acq-search" onSubmit={event => { event.preventDefault(); changeFilter({ q: search.trim(), owner: ownerSearch.trim() }); }}><Search size={15} /><input aria-label="搜索咨询" value={search} onChange={event => setSearch(event.target.value)} placeholder="客户、产品或咨询内容" maxLength={100} /><button aria-label="提交咨询搜索" type="submit">搜索</button></form>
        <form className="acq-owner-filter" onSubmit={event => { event.preventDefault(); changeFilter({ owner: ownerSearch.trim(), q: search.trim() }); }}><label>负责人（精确匹配）<input maxLength={100} value={ownerSearch} onChange={event => setOwnerSearch(event.target.value)} placeholder="留空查看全部负责人" /></label><button className="acq-button" type="submit" disabled={!!busy}>筛选</button></form>
        <div className="acq-filters"><label>跟进结果<select value={filters.stage} onChange={event => changeFilter({ stage: event.target.value })}><option value="all">全部结果</option><option value="open">继续跟进</option><option value="overdue">逾期待跟进</option><option value="today">今日计划</option><option value="unassigned">尚未分配</option><option value="unscheduled">尚未安排</option><option value="won">实际成交</option><option value="lost">结束 / 未成交</option></select></label><label>有效性<select value={filters.validity} onChange={event => changeFilter({ validity: event.target.value })}><option value="all">全部有效性</option>{Object.entries(validities).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label><label>优先级<select value={filters.priority} onChange={event => changeFilter({ priority: event.target.value })}><option value="all">全部优先级</option>{Object.entries(priorities).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label></div>
        <div className="acq-filter-status"><span>{filters.owner ? `负责人：${filters.owner}` : "全部负责人"}{filters.q ? ` · 搜索：${filters.q}` : ""}</span><button disabled={!!busy} onClick={() => { setSearch(""); setOwnerSearch(""); changeFilter({ ...emptyFilters }); }}>重置列表筛选</button></div>
        <div className="acq-record-list">{page?.items.map(lead => <button key={lead.id} disabled={!!busy} className={`acq-record ${lead.id === selected ? "selected" : ""}`} onClick={() => selectLead(lead.id)}><span className="acq-record-heading"><strong>{lead.customer_name || "未署名咨询"}</strong><span className={`acq-badge ${lead.priority}`}>{priorities[lead.priority]}</span></span><p>{lead.raw_content}</p><span>{lead.owner || "尚未分配"} · {outcomes[lead.outcome]}</span><small>{confirmations[lead.source_confirmation]} · {validities[lead.validity]}</small><span className={`acq-due ${lead.is_overdue ? "overdue" : ""}`}>{lead.is_overdue && <b>已逾期</b>}下次：{acquisitionTime(lead.next_followup_at)}</span></button>)}{!page?.items.length && <div className="acq-empty-small">{!page ? "正在读取咨询…" : "当前条件下没有咨询。可重置列表筛选或登记主动咨询。"}</div>}</div>
        <div className="acq-pagination"><button className="acq-button" disabled={!!busy || !page || page.offset === 0} onClick={() => changeFilter({ offset: Math.max(0, filters.offset - 25) })}>上一页</button><span>第 {Math.floor(filters.offset / 25) + 1} 页<br />共 {page?.total ?? "—"} 条</span><button className="acq-button" disabled={!!busy || !page?.has_more} onClick={() => changeFilter({ offset: filters.offset + 25 })}>下一页</button></div></aside>
        <main className="acq-lead-main">{leadLoading ? <div className="acq-card acq-empty"><Loader2 className="spin" size={25} /><p>读取咨询详情…</p></div> : current ? <LeadDetail key={`${current.id}-${editorEpoch}`} lead={current} overview={overview} reportDirty={reportDirty} busy={!!busy} perform={perform} onSaved={async result => { if (selectedRef.current === result.id) setDetail(result); setNotice("记录已保存。"); await refreshAfterSave(); }} /> : <div className="acq-card acq-empty"><MessageSquare size={36} /><h3>选择一条咨询，开始跟进</h3><p>先看原文，再确认需求、来源和下一步。</p></div>}</main>
      </div>
    </section>}
    {tab === "review" && <section role="tabpanel" id="acq-panel-review" aria-labelledby="acq-tab-review"><Review overview={overview} /></section>}
  </div>;
}

function Metric({ label, value, hint }: { label: string; value: number | undefined; hint: string }) { return <div className="acq-metric"><span>{label}</span><strong>{value ?? "—"}</strong><small>{hint}</small></div>; }

const emptyContent = { title: "", body: "", target_customer: "", product: "", platform: "小红书", topic: "", source_draft_id: "" };
function contentEditor(content: AcquisitionContent | null) { return content ? { title: content.title, body: content.body, target_customer: content.target_customer, product: content.product, platform: content.platform, topic: content.topic, source_draft_id: content.source_draft_id || "" } : { ...emptyContent }; }

function ContentEditor({ content, drafts, busy, reportDirty, perform, onSaved }: { content: AcquisitionContent | null; drafts: AcquisitionOverview["published_drafts"]; busy: boolean; reportDirty: ReportDirty; perform: Perform; onSaved: (content: AcquisitionContent) => Promise<void> }) {
  const [record, setRecord] = useState(content);
  const [values, setValues] = useState(() => contentEditor(content));
  const [baseline, setBaseline] = useState(() => contentEditor(content));
  const [url, setUrl] = useState(content?.published_url || "");
  const [draftId, setDraftId] = useState("");
  const dirty = JSON.stringify(values) !== JSON.stringify(baseline) || url !== (record?.published_url || "");
  useDirty("content", dirty, reportDirty);
  useEffect(() => { if (!dirty && content && content.revision > (record?.revision ?? 0)) { setRecord(content); setValues(contentEditor(content)); setBaseline(contentEditor(content)); setUrl(content.published_url); } }, [content, dirty, record?.revision]);
  function update(key: keyof typeof values, value: string) { setValues(current => ({ ...current, [key]: value })); }
  async function save(event: FormEvent) {
    event.preventDefault();
    await perform("保存内容", async () => {
      const { source_draft_id, ...editable } = values;
      const payload = record ? { revision: record.revision, ...editable } : { ...editable, source_draft_id: source_draft_id || null };
      const result = await api<AcquisitionContent>(`${root}/contents${record ? `/${record.id}` : ""}`, { method: record ? "PATCH" : "POST", body: JSON.stringify(payload) });
      setRecord(result); setValues(contentEditor(result)); setBaseline(contentEditor(result)); setUrl(result.published_url); await onSaved(result);
    });
  }
  async function act(status: "reviewed" | "published") {
    if (!record) return;
    await perform(status === "reviewed" ? "确认内容审核" : "登记实际发布", async () => {
      const result = await api<AcquisitionContent>(`${root}/contents/${record.id}`, { method: "PATCH", body: JSON.stringify({ revision: record.revision, status, ...(status === "published" ? { published_url: url.trim() } : {}) }) });
      setRecord(result); setUrl(result.published_url); await onSaved(result);
    });
  }
  const fieldsDirty = JSON.stringify(values) !== JSON.stringify(baseline);
  const published = record?.status === "published";
  return <section className="acq-card"><div className="acq-section-heading"><div><h3>{record ? "内容资料与发布记录" : "准备第一篇获客内容"}</h3><p className="acq-muted">明确面向谁、解决什么问题。内容编辑后需要重新审核。</p></div>{record && <span className="acq-badge">{contentStatuses[record.status]}</span>}</div>
    {!record && drafts.length > 0 && <div className="acq-import"><label>复用个人店已审核草稿<select value={draftId} onChange={event => setDraftId(event.target.value)}><option value="">选择一篇草稿</option>{drafts.map(draft => <option key={draft.id} value={draft.id}>{draft.product_name} · {draft.title}</option>)}</select></label><button className="acq-button" disabled={busy || !draftId} onClick={() => { const draft = drafts.find(item => item.id === draftId); if (draft) setValues(current => ({ ...current, title: draft.title, body: draft.body, product: draft.product_name, source_draft_id: draft.id })); }}>带入草稿</button><small>保留来源，导入后在此确认本次内容与目标客户。</small></div>}
    <form className="acq-form" onSubmit={save}><fieldset disabled={busy || published}><div className="acq-form-grid"><label className="acq-wide">内容标题<input required maxLength={200} value={values.title} onChange={event => update("title", event.target.value)} placeholder="例如：每天看库存，为什么还是会断货？" /></label><label>目标客户<input maxLength={500} value={values.target_customer} onChange={event => update("target_customer", event.target.value)} placeholder="例如：使用 Excel 管理库存的商家" /></label><label>对应产品 / 服务<input maxLength={200} value={values.product} onChange={event => update("product", event.target.value)} placeholder="例如：库存风险分析工作台" /></label><label>发布渠道<input required maxLength={80} value={values.platform} onChange={event => update("platform", event.target.value)} /></label><label>内容主题<input maxLength={200} value={values.topic} onChange={event => update("topic", event.target.value)} placeholder="例如：库存管理 / 缺货风险" /></label><label className="acq-wide">内容正文<textarea required rows={9} maxLength={12000} value={values.body} onChange={event => update("body", event.target.value)} placeholder="只写有依据的功能和事实。价格、效果及服务承诺请核实后填写。" /></label></div>{!published && <div className="acq-actions"><button className="acq-button acq-primary" type="submit" disabled={busy || !values.title.trim() || !values.body.trim()}><Check size={15} />保存内容</button>{record?.status === "draft" && <button type="button" className="acq-button" disabled={busy || fieldsDirty} onClick={() => void act("reviewed")}>确认审核通过</button>}{fieldsDirty && record && <small>先保存修改，再重新审核。</small>}</div>}</fieldset>{published && <p className="acq-muted">发布档案已锁定以保留来源依据。需要调整内容时，请新建一篇记录。</p>}</form>
    {record && <div className="acq-publish"><h4>实际发布记录</h4><p className="acq-muted">请人工发布后填写链接。本页的登记操作只更新记录。</p>{record.status === "published" ? <a href={record.published_url} target="_blank" rel="noreferrer">查看已登记内容 <ExternalLink size={13} /></a> : <><label>实际发布链接<input type="url" maxLength={2000} value={url} disabled={busy} onChange={event => setUrl(event.target.value)} placeholder="https://…" /></label><button className="acq-button" disabled={busy || record.status !== "reviewed" || fieldsDirty || !url.trim()} onClick={() => void act("published")}>登记已发布</button>{record.status !== "reviewed" && <small>完成内容审核后，才能登记发布。</small>}</>}</div>}
  </section>;
}

function InquiryEditor({ contents, busy, perform, reportDirty, onSaved }: { contents: AcquisitionContent[]; busy: boolean; perform: Perform; reportDirty: ReportDirty; onSaved: (lead: AcquisitionLead & { duplicate?: boolean }) => Promise<void> }) {
  const empty = { customer_name: "", source_platform: "小红书", inquiry_time: "", product_title: "", raw_content: "", source_content_id: "", source_confirmation: "unknown" as Confirmation, source_note: "" };
  const [values, setValues] = useState(empty);
  const request = useRef<{ serialized: string; id: string } | null>(null);
  useDirty("inquiry", JSON.stringify(values) !== JSON.stringify(empty), reportDirty);
  const update = (key: keyof typeof values, value: string) => setValues(current => ({ ...current, [key]: value }));
  async function submit(event: FormEvent) {
    event.preventDefault();
    await perform("登记主动咨询", async () => {
      const payload = { ...values, inquiry_time: isoDateTime(values.inquiry_time), source_content_id: values.source_confirmation === "unknown" ? null : values.source_content_id || null };
      const serialized = JSON.stringify(payload);
      if (request.current?.serialized !== serialized) request.current = { serialized, id: crypto.randomUUID() };
      const result = await api<AcquisitionLead & { duplicate?: boolean }>(`${root}/inquiries`, { method: "POST", body: JSON.stringify({ ...payload, request_id: request.current.id }) });
      request.current = null; setValues(empty); await onSaved(result);
    });
  }
  return <section className="acq-card acq-inquiry"><div className="acq-section-heading"><h3>登记主动咨询</h3><span className="acq-badge">人工录入</span></div><p className="acq-muted">使用自有账号收到的主动咨询或已获准使用的询盘。来源不确定时选“来源未知”。</p><form className="acq-form" onSubmit={submit}><fieldset disabled={busy}><div className="acq-form-grid"><label>客户称呼<input required maxLength={120} value={values.customer_name} onChange={event => update("customer_name", event.target.value)} /></label><label>来源平台<input required maxLength={80} value={values.source_platform} onChange={event => update("source_platform", event.target.value)} /></label><label>咨询时间<input type="datetime-local" required value={values.inquiry_time} onChange={event => update("inquiry_time", event.target.value)} /></label><label>咨询产品 / 服务<input maxLength={200} value={values.product_title} onChange={event => update("product_title", event.target.value)} /></label><label className="acq-wide">咨询原文<textarea rows={4} required maxLength={8000} value={values.raw_content} onChange={event => update("raw_content", event.target.value)} placeholder="保留客户原话；保存后原文不随摘要编辑而改变。" /></label><label>来源确认<select value={values.source_confirmation} onChange={event => update("source_confirmation", event.target.value)}>{Object.entries(confirmations).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><label>对应内容<select disabled={values.source_confirmation === "unknown"} value={values.source_content_id} onChange={event => update("source_content_id", event.target.value)}><option value="">尚未关联</option>{contents.filter(content => content.status === "published").map(content => <option key={content.id} value={content.id}>{content.title}</option>)}</select></label><label className="acq-wide">来源依据<textarea rows={2} maxLength={2000} value={values.source_note} onChange={event => update("source_note", event.target.value)} placeholder="例如：客户明确说从哪篇内容看到；无法核实请标待确认。" /></label></div><div className="acq-actions"><button className="acq-button acq-primary" type="submit" disabled={busy || !values.raw_content.trim()}>保存咨询</button><small>重复提交同一登记请求不会新增一条咨询。</small></div></fieldset></form></section>;
}

function LeadDetail({ lead, overview, busy, perform, reportDirty, onSaved }: { lead: AcquisitionLead; overview: AcquisitionOverview | null; busy: boolean; perform: Perform; reportDirty: ReportDirty; onSaved: (lead: AcquisitionLead) => Promise<void> }) {
  const [values, setValues] = useState(() => leadEditor(lead));
  const [baseline, setBaseline] = useState(() => leadEditor(lead));
  const [revision, setRevision] = useState(lead.revision);
  const [note, setNote] = useState("");
  const [nextTime, setNextTime] = useState("");
  const dirty = JSON.stringify(values) !== JSON.stringify(baseline);
  useDirty("lead", dirty || !!note || !!nextTime, reportDirty);
  useEffect(() => {
    if (!dirty && lead.revision > revision) { setValues(leadEditor(lead)); setBaseline(leadEditor(lead)); setRevision(lead.revision); }
  }, [lead, revision, dirty]);
  const update = (key: keyof LeadEditor, value: string) => setValues(current => ({ ...current, [key]: value,
    ...(key === "outcome" && value !== "open" ? { next_followup_at: "" } : {}),
    ...(key === "outcome" && value !== "won" ? { order_id: "", deal_reference: "" } : {}),
    ...(key === "order_id" && value ? { deal_reference: "" } : {})
  }));
  async function accept(result: AcquisitionLead) { setValues(leadEditor(result)); setBaseline(leadEditor(result)); setRevision(result.revision); await onSaved(result); }
  async function save(event: FormEvent) {
    event.preventDefault();
    await perform("保存跟进信息", async () => { await accept(await api<AcquisitionLead>(`${root}/leads/${lead.id}`, { method: "PATCH", body: JSON.stringify(leadUpdate(values, revision)) })); });
  }
  async function analyze(mode: "rules" | "model") {
    await perform(mode === "model" ? "生成 AI 分析建议" : "生成规则分析建议", async () => {
      await accept(await api<AcquisitionLead>(`${root}/leads/${lead.id}/analyze`, { method: "POST", body: JSON.stringify({ revision, mode }) }));
    });
  }
  async function addFollowup(event: FormEvent) {
    event.preventDefault();
    await perform("保存跟进记录", async () => {
      const result = await api<AcquisitionLead>(`${root}/leads/${lead.id}/followups`, { method: "POST", body: JSON.stringify({ revision, note: note.trim(), ...(nextTime ? { next_followup_at: isoDateTime(nextTime) } : {}) }) });
      setNote(""); setNextTime(""); await accept(result);
    });
  }
  const analysis = lead.analyses?.[0];
  const stale = lead.revision !== revision;
  return <>
    <section className="acq-card"><div className="acq-section-heading"><div><h3>{lead.customer_name || "未署名咨询"}</h3><p className="acq-muted">{lead.source_platform} · {acquisitionTime(lead.inquiry_time)} · {lead.product_title || "产品未填写"}</p></div><span className="acq-badge">{outcomes[lead.outcome]}</span></div><div className="acq-original"><span>咨询原文 · 保留原始输入</span><p>{lead.raw_content || "此条历史线索没有咨询原文。"}</p></div>
      {lead.order_requires_review && <div className="acq-message acq-error" role="status">关联订单已取消或全额退款，请人工复核成交结果。历史记录保留，当前已从成交统计中排除。</div>}
      <div className="acq-analysis-heading"><h4><Sparkles size={16} />分析建议</h4><div className="acq-actions"><button className="acq-button" disabled={busy || dirty || !!note || !!nextTime || stale} onClick={() => void analyze("rules")}>规则整理</button><button className="acq-button" disabled={busy || dirty || !!note || !!nextTime || stale || !overview?.model_ready || overview.demo_mode} onClick={() => void analyze("model")}><Sparkles size={14} />使用已配置模型分析</button></div></div><p className="acq-muted">规则整理不调用模型。模型分析会使用配置中的服务处理这条咨询；请先保存人工修改。建议不会自动确认来源或登记成交。</p>{overview?.demo_mode ? <p className="acq-muted">合成演示仅使用规则整理，已停用真实模型调用。</p> : !overview?.model_ready && <p className="acq-muted">尚未配置文本模型，可先使用规则整理或人工填写。</p>}
      {analysis ? <AnalysisCard analysis={analysis} busy={busy} onAdopt={() => setValues(current => ({ ...current, summary: analysis.summary, priority: analysis.priority }))} /> : <div className="acq-empty-small">还没有分析记录。可以先整理原文，再由人确认。</div>}
      {(lead.analyses?.length || 0) > 1 && <details className="acq-history"><summary>查看其他分析记录（{lead.analyses!.length - 1}）</summary>{lead.analyses!.slice(1).map((item, index) => <AnalysisCard key={item.id || index} analysis={item} busy={busy} />)}</details>}
    </section>
    <section className="acq-card"><div className="acq-section-heading"><div><h3><ClipboardList size={17} />人工确认与下一步</h3><p className="acq-muted">将建议核对后保存。优先级是跟进顺序，不代表成交概率。</p></div>{dirty && <span className="acq-badge pending">未保存</span>}</div>{stale && <div className="acq-message acq-error">记录已在其他位置更新。当前填写已保留；请复制需要保留的内容，刷新后重新核对。</div>}
      <form className="acq-form" onSubmit={save}><fieldset disabled={busy}><div className="acq-form-grid"><label className="acq-wide">需求摘要<textarea rows={3} maxLength={3000} value={values.summary} onChange={event => update("summary", event.target.value)} /></label><label>跟进优先级<select value={values.priority} onChange={event => update("priority", event.target.value)}>{Object.entries(priorities).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><label>人工确认有效性<select value={values.validity} onChange={event => update("validity", event.target.value)}>{Object.entries(validities).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><label className="acq-wide">有效性判断依据<input maxLength={1000} value={values.valid_reason} onChange={event => update("valid_reason", event.target.value)} placeholder="例如：有明确使用场景，且属于当前可提供的服务范围" /></label><label>负责人<input maxLength={100} value={values.owner} onChange={event => update("owner", event.target.value)} placeholder="填写负责跟进的人" /></label><label>下次跟进时间<input type="datetime-local" value={values.next_followup_at} onChange={event => update("next_followup_at", event.target.value)} /></label></div>
        <div className="acq-form-section"><h4>内容来源</h4><div className="acq-form-grid"><label>来源确认<select value={values.source_confirmation} onChange={event => update("source_confirmation", event.target.value)}>{Object.entries(confirmations).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><label>对应已发布内容<select disabled={values.source_confirmation === "unknown"} value={values.source_content_id} onChange={event => update("source_content_id", event.target.value)}><option value="">尚未关联</option>{overview?.contents.filter(content => content.status === "published").map(content => <option key={content.id} value={content.id}>{content.title}</option>)}</select></label><label className="acq-wide">来源证据<textarea rows={2} maxLength={2000} value={values.source_note} onChange={event => update("source_note", event.target.value)} placeholder="客户说明、表单来源记录等；不要根据内容相似度猜测来源。" /></label></div></div>
        <div className="acq-form-section"><h4>跟进结果</h4><div className="acq-form-grid"><label>当前结果<select value={values.outcome} onChange={event => update("outcome", event.target.value)}>{Object.entries(outcomes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><label>已有个人店订单（可选）<select value={values.order_id} onChange={event => update("order_id", event.target.value)}><option value="">不关联已有订单</option>{overview?.orders.map(order => <option key={order.id} value={order.id}>{order.order_no} · {order.product_name} · ¥{order.paid_amount}</option>)}</select></label><label className="acq-wide">成交凭据编号 / 可核查参考<input maxLength={200} value={values.deal_reference} onChange={event => update("deal_reference", event.target.value)} placeholder="外部订单或合同编号；关联已有订单时可以不填" /></label><label className="acq-wide">结果说明<textarea rows={2} maxLength={2000} value={values.outcome_note} onChange={event => update("outcome_note", event.target.value)} placeholder="成交：说明依据；未成交：记录原因；继续跟进：记录当前进度。" /></label></div><p className="acq-muted">登记成交需先人工确认有效，并填写结果依据及唯一成交参考或关联订单。来源未知的成交会单独统计。</p></div>
        <div className="acq-actions"><button className="acq-button acq-primary" disabled={busy || stale} type="submit">保存人工确认</button><small>当前版本 {revision} · 下次跟进 {acquisitionTime(lead.next_followup_at)}</small></div></fieldset></form>
    </section>
    <section className="acq-card"><div className="acq-section-heading"><div><h3>跟进记录</h3><p className="acq-muted">记录已发生的沟通、核实结果与下一步。保存后保留历史。</p></div></div><form className="acq-form" onSubmit={addFollowup}><fieldset disabled={busy || dirty || stale || lead.outcome !== "open"}><label>本次跟进内容<textarea rows={3} required maxLength={3000} value={note} onChange={event => setNote(event.target.value)} placeholder="例如：已确认报表字段，客户希望周五看演示。" /></label><div className="acq-followup-next"><label>更新下次跟进时间（可选）<input type="datetime-local" value={nextTime} onChange={event => setNextTime(event.target.value)} /></label><button className="acq-button" type="submit" disabled={busy || dirty || stale || lead.outcome !== "open" || !note.trim()}>保存跟进记录</button></div>{lead.outcome !== "open" ? <p className="acq-muted">此咨询已结束跟进。需要追加沟通时，请先将上方结果改为“继续跟进”并保存。</p> : dirty && <p className="acq-muted">请先保存上方人工确认信息，再登记本次跟进。</p>}</fieldset></form><ol className="acq-timeline">{lead.followups?.map(item => <li key={item.id}><p>{item.note}</p><small>{acquisitionTime(item.occurred_at)} · {item.actor || "人工记录"}</small>{item.next_followup_at && <small>下次跟进：{acquisitionTime(item.next_followup_at)}</small>}</li>)}{!lead.followups?.length && <li className="acq-muted">还没有跟进记录。</li>}</ol></section>
    <AuditHistory lead={lead} contents={overview?.contents || []} />
  </>;
}

function AnalysisCard({ analysis, onAdopt, busy }: { analysis: AcquisitionAnalysis; onAdopt?: () => void; busy: boolean }) {
  return <div className="acq-analysis"><div className="acq-section-heading"><strong>{analysis.mode === "model" ? `AI 建议 · ${analysis.model}` : "规则整理 · 基线"}</strong><span className={`acq-badge ${analysis.priority}`}>{priorities[analysis.priority]}</span></div><p>{analysis.summary}</p><dl><dt>原文依据</dt><dd>{analysis.evidence.length ? analysis.evidence.map((item, index) => <blockquote key={index}>{item}</blockquote>) : "原文信息不足"}</dd><dt>还需了解</dt><dd>{analysis.missing_info.join("；") || "请继续人工核实"}</dd><dt>建议下一步</dt><dd>{analysis.suggested_next_step}</dd><dt>回复草稿</dt><dd>{analysis.suggested_reply || "请由负责人核实后回复。"}</dd></dl><div className="acq-actions">{onAdopt && <button className="acq-button" disabled={busy} onClick={onAdopt}>采用摘要与优先级，再编辑</button>}<small>{analysis.created_at && acquisitionTime(analysis.created_at)} · 未向客户发送</small></div></div>;
}

const auditLabels: Record<string, string> = { owner: "负责人", next_followup_at: "下次跟进", source_content_id: "来源内容", source_confirmation: "来源确认", source_note: "来源依据", summary: "需求摘要", priority: "跟进优先级", validity: "有效性", valid_reason: "有效性依据", outcome: "跟进结果", outcome_note: "结果说明", deal_reference: "成交参考", order_id: "关联订单" };
function AuditHistory({ lead, contents }: { lead: AcquisitionLead; contents: AcquisitionContent[] }) {
  const entries = (lead.audit || []).filter(entry => Object.keys(entry.changes).some(key => auditLabels[key]));
  function valueOf(key: string, value: unknown): string {
    if (value == null || value === "") return "未填写";
    if (typeof value !== "string") return "已记录";
    const dictionary: Record<string, Record<string, string>> = { priority: priorities, validity: validities, outcome: outcomes, source_confirmation: confirmations };
    if (dictionary[key]) return dictionary[key][value] || "已记录";
    if (key === "next_followup_at") return acquisitionTime(value);
    if (key === "source_content_id") return contents.find(content => content.id === value)?.title || "已登记内容";
    if (key === "order_id") return "已关联订单";
    return value;
  }
  return <details className="acq-card acq-audit"><summary>人工状态变更记录 · 最近 {entries.length} 次</summary><p className="acq-muted">保存每次人工确认前后的值，便于核对跟进与归因。自动分析建议另存于分析记录。</p><ul>{entries.map(entry => <li key={entry.id}><small>{acquisitionTime(entry.created_at)} · 管理员操作</small><dl>{Object.entries(entry.changes).filter(([key]) => auditLabels[key]).map(([key, change]) => <div className="acq-audit-change" key={key}><dt>{auditLabels[key]}</dt><dd><span>{valueOf(key, change.before)}</span> → {valueOf(key, change.after)}</dd></div>)}</dl></li>)}</ul>{!entries.length && <div className="acq-empty-small">还没有人工状态变更记录。</div>}</details>;
}

function Review({ overview }: { overview: AcquisitionOverview | null }) {
  const metrics = overview?.metrics;
  return <div className="acq-review"><section className="acq-card"><div className="acq-section-heading"><div><h3>先核对数量，再看来源</h3><p className="acq-muted">遵循上方咨询日期与渠道范围，统计这批咨询当前的确认结果，不是这段时间发生的成交。有效性和来源由人确认。</p></div></div><div className="acq-review-numbers"><div><span>去重后的咨询</span><strong>{metrics?.leads_total ?? "—"}</strong></div><ArrowRight size={18} /><div><span>人工确认有效</span><strong>{metrics?.valid_total ?? "—"}</strong></div><ArrowRight size={18} /><div><span>实际成交记录</span><strong>{metrics?.won_total ?? "—"}</strong></div></div><div className="acq-review-explain"><p><strong>有效线索率 {acquisitionRate(metrics?.valid_rate)}</strong> = 人工确认有效 {metrics?.valid_total ?? 0} ÷ 去重咨询 {metrics?.leads_total ?? 0}；待确认有效性 {metrics?.pending_total ?? 0}。</p><p><strong>确认来源成交 {metrics?.confirmed_source_won ?? 0}</strong>；未确认来源成交 {metrics?.unknown_source_won ?? 0}。没有来源证据时保持未知。</p><p>这些数量不等于新增客户数或收入。当前未核算推广、内容制作及模型成本，因此不展示 ROI。</p></div></section><section className="acq-card"><div className="acq-section-heading"><div><h3>内容来源复盘</h3><p className="acq-muted">档案保持全量；咨询、有效与成交数量仅计入当前范围且已人工确认来源的咨询。同一成交凭据不能重复分配。</p></div><span className="acq-badge">全量已发布 {metrics?.published_total ?? 0} 篇</span></div><div className="acq-table-scroll"><table className="acq-table"><thead><tr><th>内容 / 渠道</th><th>状态</th><th>确认来源咨询</th><th>其中有效</th><th>其中成交</th></tr></thead><tbody>{overview?.contents.map(content => <tr key={content.id}><td><strong>{content.title}</strong><small>{content.platform} · {content.topic || "主题待填"}</small>{content.published_url && <a href={content.published_url} target="_blank" rel="noreferrer">查看内容 <ExternalLink size={12} /></a>}</td><td>{contentStatuses[content.status]}</td><td>{content.leads_count ?? 0}</td><td>{content.valid_count ?? 0}</td><td>{content.won_count ?? 0}</td></tr>)}</tbody></table></div>{!overview?.contents.length && <div className="acq-empty-small">登记内容、确认咨询来源后，这里会显示可核对的结果。</div>}</section><section className="acq-card"><h3>第一次验收，可以完成这五步</h3><ol className="acq-checklist"><li>保存一篇内容，人工审核，并登记实际发布链接。</li><li>登记一条主动咨询，保留原文与来源依据。</li><li>生成规则或 AI 建议，人工确认摘要和有效性。</li><li>分配负责人，保存一次跟进和下次动作。</li><li>登记结果，回看确认来源与未知来源的统计。</li></ol><p className="acq-muted">合成数据可以验证流程；真实获客效果需要实际咨询和采用记录支持。</p></section></div>;
}
