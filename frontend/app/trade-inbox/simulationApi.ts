import { useEffect, useRef, useState } from "react";
import { api, apiErrorMessage, API_BASE } from "../lib/api";
import type { SalesMessage, SalesDraft } from "./SalesFlow";

export const root = "/api/chat/trade-inbox/simulation";
export type Post = SalesMessage & { seq: number; created_at: string };
export type Profile = { name: string; country: string; company: string };
export type MemoryField = "sku" | "vehicle" | "engine" | "quantity" | "destination";
export type Memory = Partial<Record<MemoryField, {value: string; origin: "buyer" | "seller"; updated_at: string; source_id?: string}>>;
export type History = Partial<Profile> & {
  items: Post[]; more: boolean; draft?: SalesDraft | null; status?: string; error?: string;
  batch_count?: number; wait_ms?: number; memory?: Memory; memory_revision?: number;
};
export type Contact = Profile & { thread: string; last_seq: number; preview: string; waiting: number; updated_at: string; created_at: string; job_status: string };
export type Inbox = { seller: string; customers: Contact[] };

export async function buyerRequest<T>(ticket: string, suffix = "", body?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${API_BASE}${root}/buyer${suffix}`, {
    method: body ? "POST" : "GET", credentials: "omit", cache: "no-store", signal,
    headers: { "X-Simulation-Link": ticket, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) throw new Error(apiErrorMessage(data, response.status));
  return data;
}

export function useSync<T>(url: string, ticket?: string) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [revision, update] = useState(0);
  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    const signal = controller.signal;
    let timer: number;
    async function load() {
      try {
        const value = ticket ? await buyerRequest<T>(ticket, "", undefined, signal) : await api<T>(url, { signal, cache: "no-store" });
        if (signal.aborted) return;
        setData(value); setError("");
      } catch (reason) {
        if (signal.aborted) return;
        setError((reason as Error).message);
      }
      timer = window.setTimeout(load, 2000);
    }
    void load();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [url, ticket, revision]);
  return { data, error, refresh: () => update(version => version + 1) };
}

export function useSubmission() {
  const pending = useRef<{ key: string; id: string } | undefined>(undefined);
  const sending = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(key: string, run: (id: string) => Promise<void>) {
    if (sending.current) return;
    if (pending.current?.key !== key) pending.current = { key, id: crypto.randomUUID() };
    sending.current = true;
    setBusy(true); setError("");
    try {
      await run(pending.current.id);
      pending.current = undefined;
    } catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); sending.current = false; }
  }
  return { busy, error, submit };
}
