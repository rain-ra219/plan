export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

export function apiHeaders(init?: RequestInit): Headers {
  const headers = new Headers(init?.headers);
  if (!headers.has("Content-Type") && !(init?.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  return headers;
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: "include",
    headers: apiHeaders(init)
  });
  if (!res.ok) {
    if (res.status === 401 && typeof window !== "undefined" && window.location.pathname !== "/login") {
      const next = `${window.location.pathname}${window.location.search}`;
      window.location.assign(`/login?next=${encodeURIComponent(next)}`);
    }
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `Request failed: ${res.status}`);
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json();
  if (res.status === 202 && typeof data.job_id === "string" && data.poll_url === `/api/task-queue/${data.job_id}`) {
    const deadline = Date.now() + 30 * 60 * 1000;
    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 1500));
      if (init?.signal?.aborted) throw new DOMException("Aborted", "AbortError");
      const job = await api<{ status: string; output: T; error_message?: string }>(data.poll_url, { signal: init?.signal });
      if (["success", "partial_success"].includes(job.status)) return job.output;
      if (["failed", "skipped"].includes(job.status)) throw new Error(job.error_message || "任务未完成");
    }
    throw new Error(`任务仍在执行，请在运行记录中查看：${data.job_id}`);
  }
  return data;
}
