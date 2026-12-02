import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("../app/lib/acquisition.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } });
const { localDateTime, isoDateTime, leadUpdate, acquisitionRate, acquisitionQuery, validateAcquisitionScope, fetchAcquisitionCsv, emptyScope, emptyFilters } = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`);

test("local follow-up editing preserves the original instant across timezones", () => {
  for (const instant of ["2026-11-13T09:30:00Z", "2026-11-13T08:45:00+08:00"]) {
    assert.equal(isoDateTime(localDateTime(instant)), new Date(instant).toISOString());
  }
  assert.equal(isoDateTime(""), null);
  assert.throws(() => isoDateTime("not-a-date"), /有效/);
});

test("unknown source cannot accidentally retain a previous content assignment", () => {
  const update = leadUpdate({ source_confirmation: "unknown", source_content_id: "old-content", next_followup_at: "", outcome: "open", order_id: "", deal_reference: "" }, 4);
  assert.equal(update.source_content_id, null);
  assert.equal(update.source_confirmation, "unknown");
  assert.equal(update.revision, 4);
});

test("closed outcomes clear future reminders and order choice does not send a competing reference", () => {
  for (const outcome of ["won", "lost"]) {
    const update = leadUpdate({ source_confirmation: "confirmed", source_content_id: "post", next_followup_at: "2026-11-20T14:30", outcome, order_id: "order-1", deal_reference: "stale-external-reference" }, 7);
    assert.equal(update.next_followup_at, null);
    assert.equal(update.order_id, outcome === "won" ? "order-1" : null);
    assert.equal(update.deal_reference, "");
    assert.equal(update.source_content_id, "post");
  }
});

test("no-denominator conversion rate remains unknown instead of an invented zero", () => {
  assert.equal(acquisitionRate(null), "—");
  assert.equal(acquisitionRate(undefined), "—");
  assert.equal(acquisitionRate(0), "0.0%");
  assert.equal(acquisitionRate(0.125), "12.5%");
});

test("date scope rejects reversed or invalid dates before querying", () => {
  assert.doesNotThrow(() => validateAcquisitionScope({ date_from: "2026-11-01", date_to: "2026-11-13", source_platform: "小红书" }));
  assert.doesNotThrow(() => validateAcquisitionScope(emptyScope));
  for (const scope of [{ date_from: "2026-11-14", date_to: "2026-11-13" }, { date_from: "2026-02-30" }, { date_to: "0000-01-01" }]) {
    assert.throws(() => validateAcquisitionScope({ ...emptyScope, ...scope }), /日期/);
  }
});

test("export shares all applied filters with the list but never exports only one page", () => {
  const scope = { date_from: "2026-11-01", date_to: "2026-11-13", source_platform: "小红书" };
  const filters = { ...emptyFilters, q: "库存", owner: "小林", stage: "today", validity: "valid", priority: "high", offset: 25 };
  const list = new URLSearchParams(acquisitionQuery(scope, filters));
  const exported = new URLSearchParams(acquisitionQuery(scope, filters, false));
  assert.equal(list.get("offset"), "25");
  assert.equal(exported.has("offset"), false);
  assert.equal(exported.has("limit"), false);
  for (const [key, value] of exported.entries()) assert.equal(list.get(key), value);
  assert.equal(exported.get("source_platform"), "小红书");
  assert.equal(exported.get("owner"), "小林");
});

test("literal all searches and owners are preserved while enum all means unrestricted", () => {
  const query = new URLSearchParams(acquisitionQuery(emptyScope, { ...emptyFilters, q: "all", owner: "all" }, false));
  assert.equal(query.get("q"), "all");
  assert.equal(query.get("owner"), "all");
  assert.equal(query.has("stage"), false);
  assert.equal(query.has("validity"), false);
  assert.equal(query.has("priority"), false);
  assert.equal(query.has("date_from"), false);
});

test("CSV download uses authentication and only accepts a successful CSV body", async () => {
  const original = globalThis.fetch;
  let seen;
  globalThis.fetch = async (url, options) => { seen = { url, options }; return new Response("\ufeff客户,状态\n样例,待处理", { headers: { "Content-Type": "text/csv; charset=utf-8" } }); };
  try {
    const blob = await fetchAcquisitionCsv("", "stage=today&owner=all");
    assert.equal(seen.url, "/api/acquisition/export.csv?stage=today&owner=all");
    assert.equal(seen.options.credentials, "include");
    assert.match(await blob.text(), /客户,状态/);
    globalThis.fetch = async () => new Response(JSON.stringify({ detail: "超过10000条，请缩小范围" }), { status: 422, headers: { "Content-Type": "application/json" } });
    await assert.rejects(fetchAcquisitionCsv("", ""), /超过10000/);
    globalThis.fetch = async () => new Response("<html>login</html>", { headers: { "Content-Type": "text/html" } });
    await assert.rejects(fetchAcquisitionCsv("", ""), /格式/);
    globalThis.fetch = async () => new Response("{}", { status: 401 });
    await assert.rejects(fetchAcquisitionCsv("", ""), /登录已失效/);
  } finally { globalThis.fetch = original; }
});
