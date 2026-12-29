export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

export function apiHeaders(init?: RequestInit): Headers {
  const headers = new Headers(init?.headers);
  if (!headers.has("Content-Type") && !(init?.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  return headers;
}

export function apiErrorMessage(body: unknown, status: number): string {
  const detail = body && typeof body === "object" && "detail" in body ? body.detail : null;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const fields: Record<string, string> = { url: "商品链接", label: "商品备注", name: "名称", price: "价格", reference_price: "参考价", currency: "币种", note: "核对说明", sku_note: "规格条件", competitor_ids: "商品选择", app_key_env: "App Key 变量名", app_secret_env: "App Secret 变量名", session_env: "Session 变量名" };
    const messages = detail.slice(0, 5).map(item => {
      if (!item || typeof item.msg !== "string") return "";
      const path = Array.isArray(item.loc) ? item.loc.filter((part: unknown) => typeof part === "string" && !["body", "query", "path"].includes(part as string)) : [];
      const field = path.at(-1);
      return `${field ? `${fields[field] || field}：` : ""}${item.msg.replace(/^Value error, /, "")}`;
    }).filter(Boolean);
    if (messages.length) return messages.join("；");
  }
  return `请求失败（HTTP ${status}）`;
}

function waitForPoll(ms: number, signal?: AbortSignal | null): Promise<void> {
  return new Promise((resolve, reject) => {
    function cancel() {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", cancel);
      resolve();
    }, ms);
    if (signal?.aborted) cancel();
    else signal?.addEventListener("abort", cancel, { once: true });
  });
}

declare global {
  interface Window {
    planReadsStarted?: boolean;
    planInitialReads?: Map<string, Promise<Response | null>>;
  }
}

export function initialRead<T>(path: string, init?: RequestInit): Promise<T> {
  if (typeof window !== "undefined") window.planReadsStarted = true;
  return api<T>(path, init, {initial: true});
}

export async function initialAccess<U,A>(path:string):Promise<[U,A]> {
  const combined=path+"?initial=true";
  const signal=AbortSignal.timeout(30000);
  if (window.planInitialReads?.has(combined)) {
    const data=await initialRead<{user:U;access:A}>(combined,{signal});
    return [data.user,data.access];
  }
  return Promise.all([initialRead<U>("/api/auth/me",{signal}),initialRead<A>(path,{signal})]);
}

let navigatingToLogin = false;
export async function api<T>(path: string, init?: RequestInit, options: { waitForJob?: boolean; initial?: boolean } = {}): Promise<T> {
  const reads = options.initial && !API_BASE && typeof window !== "undefined" && !init?.method
    ? window.planInitialReads : undefined;
  const pending = reads?.get(path);
  reads?.delete(path);
  const early = pending ? await pending : null;
  const res = early ?? await fetch(`${API_BASE}${path}`, {
    cache: "no-store",
    ...init,
    credentials: "include",
    headers: apiHeaders(init)
  });
  if (!res.ok) {
    if (res.status === 401 && typeof window !== "undefined" && window.location.pathname !== "/login" && !navigatingToLogin) {
      navigatingToLogin = true;
      const next = `${window.location.pathname}${window.location.search}`;
      window.location.replace(`/login?next=${encodeURIComponent(next)}`);
    }
    const body = await res.json().catch(() => ({}));
    throw new Error(apiErrorMessage(body, res.status));
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json();
  if (options.waitForJob !== false && res.status === 202 && typeof data.job_id === "string" && data.poll_url === `/api/task-queue/${data.job_id}`) {
    const deadline = Date.now() + 30 * 60 * 1000;
    let delay = 1000;
    while (Date.now() < deadline) {
      await waitForPoll(delay, init?.signal);
      delay = Math.min(5000, delay + 500);
      if (init?.signal?.aborted) throw new DOMException("Aborted", "AbortError");
      const job = await api<{ status: string; output: T; error_message?: string }>(data.poll_url, { signal: init?.signal }, { waitForJob: false });
      if (["success", "partial_success"].includes(job.status)) return job.output;
      if (["failed", "skipped"].includes(job.status)) throw new Error(job.error_message || "任务未完成");
    }
    throw new Error(`任务仍在执行，请在运行记录中查看：${data.job_id}`);
  }
  return data;
}
