export const ACQUISITION_ROOT = "/api/acquisition";
export const priorities = { unknown: "待判断", high: "优先跟进", medium: "继续了解", low: "暂不优先" };
export const validities = { pending: "待人工确认", valid: "有效咨询", invalid: "无效咨询" };
export const outcomes = { open: "继续跟进", won: "实际成交", lost: "结束 / 未成交" };
export const confirmations = { unknown: "来源未知", pending: "待确认", confirmed: "已确认来源" };
export type Priority = keyof typeof priorities;
export type Validity = keyof typeof validities;
export type Outcome = keyof typeof outcomes;
export type Confirmation = keyof typeof confirmations;
export type AcquisitionScope = { date_from: string; date_to: string; source_platform: string };
export const emptyScope: AcquisitionScope = { date_from: "", date_to: "", source_platform: "" };
export type AcquisitionFilters = { q: string; stage: string; validity: string; priority: string; owner: string; offset: number };
export const emptyFilters: AcquisitionFilters = { q: "", stage: "all", validity: "all", priority: "all", owner: "", offset: 0 };
export type AcquisitionContent = { id: string; title: string; body: string; target_customer: string; product: string; platform: string; topic: string; status: "draft" | "reviewed" | "published"; published_url: string; source_draft_id: string | null; revision: number; created_at: string; updated_at: string; leads_count?: number; valid_count?: number; won_count?: number };
export type AcquisitionAnalysis = { id?: string; mode: "rules" | "model"; model: string; summary: string; priority: Priority; evidence: string[]; missing_info: string[]; suggested_next_step: string; suggested_reply: string; usage: Record<string, unknown>; created_at?: string };
export type AcquisitionLead = { id: string; customer_name: string; product_title: string; raw_content: string; source_platform: string; inquiry_time: string; status: string; revision: number; owner: string; next_followup_at: string | null; source_content_id: string | null; source_confirmation: Confirmation; source_note: string; summary: string; priority: Priority; validity: Validity; valid_reason: string; outcome: Outcome; outcome_note: string; deal_reference: string; order_id: string | null; is_overdue?: boolean; order_requires_review?: boolean; created_at: string; updated_at: string; followups?: { id: string; note: string; occurred_at: string; actor: string; next_followup_at: string | null }[]; analyses?: AcquisitionAnalysis[]; audit?: {id:string;changes:Record<string,{before:unknown;after:unknown}>;actor:string;created_at:string}[] };
export type AcquisitionPage = { items: AcquisitionLead[]; total: number; offset: number; limit: number; has_more: boolean };
export type AcquisitionOverview = {
  metrics: { leads_total: number; valid_total: number; valid_rate: number | null; pending_total: number; won_total: number; confirmed_source_won: number; unknown_source_won: number; overdue_count: number; today_count: number; unassigned_count: number; unscheduled_count: number; contents_total: number; published_total: number; order_review_total?: number };
  scope: { date_from: string | null; date_to: string | null; source_platform: string; timezone: string; basis: string }; platforms: string[];
  contents: AcquisitionContent[];
  published_drafts: { id: string; title: string; body: string; product_id: string; product_name: string; status: string; published_url: string }[];
  orders: { id: string; order_no: string; product_name: string; paid_amount: string; refund_amount: string; status: string; ordered_on: string }[];
  model_ready: boolean; model: string; demo_mode?: boolean;
};
export type LeadEditor = { owner: string; next_followup_at: string; source_content_id: string; source_confirmation: Confirmation; source_note: string; summary: string; priority: Priority; validity: Validity; valid_reason: string; outcome: Outcome; outcome_note: string; deal_reference: string; order_id: string };

// datetime-local values use the viewer's timezone; keep the instant across edits.
export function localDateTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (!Number.isFinite(date.valueOf())) return "";
  const p = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())}T${p(date.getHours())}:${p(date.getMinutes())}`;
}
export function isoDateTime(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  if (!Number.isFinite(date.valueOf())) throw new Error("请填写有效的日期和时间。");
  return date.toISOString();
}
export function leadEditor(lead: AcquisitionLead): LeadEditor {
  return { owner: lead.owner || "", next_followup_at: localDateTime(lead.next_followup_at), source_content_id: lead.source_content_id || "", source_confirmation: lead.source_confirmation, source_note: lead.source_note || "", summary: lead.summary || "", priority: lead.priority, validity: lead.validity, valid_reason: lead.valid_reason || "", outcome: lead.outcome, outcome_note: lead.outcome_note || "", deal_reference: lead.deal_reference || "", order_id: lead.order_id || "" };
}
export function leadUpdate(editor: LeadEditor, revision: number) {
  return { ...editor, revision, next_followup_at: editor.outcome === "open" ? isoDateTime(editor.next_followup_at) : null, source_content_id: editor.source_confirmation === "unknown" ? null : editor.source_content_id || null, order_id: editor.outcome === "won" ? editor.order_id || null : null, deal_reference: editor.outcome === "won" && !editor.order_id ? editor.deal_reference : "" };
}
export function acquisitionRate(value: number | null | undefined): string { return value == null ? "—" : `${(value * 100).toFixed(1)}%`; }
export function acquisitionTime(value: string | null | undefined): string { if (!value) return "未设置"; const time = new Date(value); return Number.isFinite(time.valueOf()) ? time.toLocaleString("zh-CN", { hour12: false }) : value; }

export function validateAcquisitionScope(scope: AcquisitionScope): void {
  for (const value of [scope.date_from, scope.date_to]) {
    if (!value) continue;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000-") || !Number.isFinite(new Date(`${value}T00:00:00Z`).valueOf()) || new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) !== value) throw new Error("咨询日期无效，请重新选择。");
  }
  if (scope.date_from && scope.date_to && scope.date_from > scope.date_to) throw new Error("开始咨询日期不能晚于结束咨询日期。");
}
export function acquisitionQuery(scope: AcquisitionScope, filters?: AcquisitionFilters, paginated = true): string {
  const params = new URLSearchParams();
  Object.entries(scope).forEach(([key, value]) => { if (value) params.set(key, value); });
  if (filters) {
    for (const key of ["q", "owner"] as const) if (filters[key]) params.set(key, filters[key]);
    for (const key of ["stage", "validity", "priority"] as const) if (filters[key] && filters[key] !== "all") params.set(key, filters[key]);
    if (paginated) { params.set("offset", String(filters.offset)); params.set("limit", "25"); }
  }
  return params.toString();
}
export function acquisitionScopeLabel(scope: AcquisitionScope): string {
  return `${scope.date_from || "不限开始"} 至 ${scope.date_to || "不限结束"} · ${scope.source_platform || "全部渠道"}`;
}
export async function fetchAcquisitionCsv(base: string, query: string): Promise<Blob> {
  const response = await fetch(`${base}${ACQUISITION_ROOT}/export.csv${query ? `?${query}` : ""}`, { credentials: "include", headers: { Accept: "text/csv" } });
  if (!response.ok) {
    if (response.status === 401) throw new Error("登录已失效，请重新登录后导出。");
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `导出未完成（HTTP ${response.status}），请检查筛选条件后重试。`);
  }
  if (!response.headers.get("Content-Type")?.toLowerCase().includes("text/csv")) throw new Error("导出返回格式不正确，未下载文件，请稍后重试。");
  return response.blob();
}
