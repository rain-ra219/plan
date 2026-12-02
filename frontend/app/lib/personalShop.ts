export const PERSONAL_SHOP_ROOT = "/api/personal-shop";

export type ProductStatus = "draft" | "testing" | "paused";
export type ProductInput = {
  name: string; sku: string; source_url: string; supplier: string; variant: string;
  category: string; material: string; dimensions: string; package_contents: string;
  facts: string; fulfillment: "self" | "dropship" | "undecided"; lead_days: number | null;
  after_sales: string; material_permission: "unknown" | "confirmed";
  purchase_price: string | null; sale_price: string | null; packaging_cost: string | null;
  shipping_cost: string | null; trial_budget: string | null; status: ProductStatus;
};
export type ShopProduct = ProductInput & { id: string; revision: number; created_at: string; updated_at: string; readiness?: string[] };
export type ShopExpense = { id: string; product_id: string; category: "sample" | "content" | "promotion" | "other"; amount: string; note: string; spent_on: string; created_at?: string };
export type ShopOrderInput = {
  order_no: string; quantity: number; paid_amount: string; refund_amount: string; cost_amount: string | null;
  status: "pending" | "shipped" | "completed" | "cancelled";
  issue: "none" | "refund" | "damage" | "reship"; note: string; ordered_on: string; tracking_no: string;
};
export type ShopOrder = ShopOrderInput & { id: string; product_id: string; created_at?: string; updated_at?: string };
export type DraftKind = "listing" | "note" | "faq";
export type ShopDraft = {
  id: string; product_id: string; kind: DraftKind; mode: "template" | "ai"; angle: string;
  title: string; body: string; status: "draft" | "approved" | "published"; stale: boolean;
  published_url: string; model_name: string; product_revision: number; created_at: string; updated_at: string;
};
export type ShopObservation = { id: string; product_id: string; observed_on: string; impressions: number | null; product_visits: number | null; note: string };
export type ShopReview = {
  net_receipts: string; known_order_contribution: string; missing_cost_orders: number;
  trial_expenses: string; recorded_net_cash_flow: string | null; orders_count: number; pending_count: number;
  issue_count: number; refund_total: string; units_sold: number; evidence_notes: string[];
  latest_observation?: ShopObservation | null;
  todos?: { order_id: string; order_no: string; kind: string; message: string }[];
};
export type ShopDetail = { product: ShopProduct; expenses: ShopExpense[]; orders: ShopOrder[]; drafts: ShopDraft[]; review: ShopReview; observations?: ShopObservation[] };
export type ShopOverview = {
  products: ShopProduct[]; model_ready: boolean; model_name: string;
  summary: { products_count: number; testing_count: number; pending_orders: number; issue_orders: number; trial_expenses: string; net_receipts: string; missing_cost_orders: number };
};
export type ShopAsset = { id: string; product_id: string; filename: string; kind: "photo" | "live" | "reference"; label: string; content_type: string; size_bytes: number; created_at: string; url: string };
export type ShopImageTask = { id: string; source_asset_id: string; task_id: string; product_revision: number; created_at: string; status: string; error_message: string | null; asset_id: string | null };
export type ShopImages = { ready: boolean; tasks: ShopImageTask[] };

export const productStatuses: Record<ProductStatus, string> = { draft: "准备中", testing: "试卖中", paused: "已暂停" };
export const expenseCategories: Record<ShopExpense["category"], string> = { sample: "拿样", content: "拍摄与内容", promotion: "推广", other: "其他" };
export const orderStatuses: Record<ShopOrderInput["status"], string> = { pending: "待发货", shipped: "已发货", completed: "已完成", cancelled: "已取消" };
export const orderIssues: Record<ShopOrderInput["issue"], string> = { none: "无异常", refund: "退款", damage: "破损", reship: "补发" };
export const draftKinds: Record<DraftKind, string> = { listing: "上架资料", note: "日常笔记", faq: "客服问答" };
export const draftStatuses: Record<ShopDraft["status"], string> = { draft: "待核对", approved: "已核对", published: "已手动发布" };
export const assetKinds: Record<ShopAsset["kind"], string> = { photo: "实拍原图", live: "Live 素材", reference: "参考资料" };

export function shopToday(): string {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
  const read = (type: string) => parts.find(part => part.type === type)?.value || "";
  return `${read("year")}-${read("month")}-${read("day")}`;
}
export function emptyProduct(): ProductInput {
  return { name: "", sku: "", source_url: "", supplier: "", variant: "", category: "", material: "", dimensions: "", package_contents: "", facts: "", fulfillment: "undecided", lead_days: null, after_sales: "", material_permission: "unknown", purchase_price: null, sale_price: null, packaging_cost: null, shipping_cost: null, trial_budget: null, status: "draft" };
}
export function productInput(product: ShopProduct): ProductInput {
  return Object.fromEntries(Object.keys(emptyProduct()).map(key => [key, product[key as keyof ProductInput]])) as ProductInput;
}
export function emptyOrder(): ShopOrderInput {
  return { order_no: "", quantity: 1, paid_amount: "", refund_amount: "0", cost_amount: null, status: "pending", issue: "none", note: "", ordered_on: shopToday(), tracking_no: "" };
}
export function orderInput(order: ShopOrder): ShopOrderInput {
  return Object.fromEntries(Object.keys(emptyOrder()).map(key => [key, order[key as keyof ShopOrderInput]])) as ShopOrderInput;
}
export function shopMoney(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "待填";
  const number = Number(value);
  return Number.isFinite(number) ? `¥${number.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : "待核对";
}
export function shopFileSize(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}
export function downloadShopFile(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url; anchor.download = name; document.body.appendChild(anchor); anchor.click(); anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export function safeShopFilename(value: string): string { return value.replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_").slice(0, 80) || "商品"; }
