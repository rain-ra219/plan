import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("../app/lib/api.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } });
const { api, apiErrorMessage, initialRead } = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`);

test("initial access reads are consumed once, and failed early reads retry normally", async () => {
  const original = globalThis.fetch;
  const priorWindow = globalThis.window;
  let calls = 0;
  globalThis.window = {planInitialReads: new Map([
    ["/api/auth/me", Promise.resolve(Response.json({id:"early"}))],
    ["/api/chat/access", Promise.resolve(null)]
  ])};
  globalThis.fetch = async () => Response.json({id:++calls});
  try {
    assert.deepEqual(await initialRead("/api/auth/me"), {id:"early"});
    assert.equal(calls,0);
    assert.deepEqual(await initialRead("/api/auth/me"),{id:1});
    assert.deepEqual(await initialRead("/api/chat/access"),{id:2});
    assert.deepEqual(await api("/api/auth/me"),{id:3});
  } finally {
    globalThis.fetch = original;
    if (priorWindow === undefined) delete globalThis.window;
    else globalThis.window = priorWindow;
  }
});

test("validation errors explain the field without exposing rejected values", () => {
  const result = apiErrorMessage({ detail: [{ loc: ["body", "app_secret_env"], msg: "Value error, 请填写变量名称", input: "private-secret", ctx: { error: "private-secret" } }] }, 422);
  assert.equal(result, "App Secret 变量名：请填写变量名称");
  assert.equal(apiErrorMessage({ detail: "已有任务执行中" }, 409), "已有任务执行中");
  assert.equal(apiErrorMessage({ detail: {} }, 500), "请求失败（HTTP 500）");
});

test("workflows can return accepted jobs immediately without starting an invisible poll", async () => {
  const original = globalThis.fetch;
  let calls = 0;
  const job = { job_id: "q1", poll_url: "/api/task-queue/q1", status: "pending" };
  globalThis.fetch = async () => { calls++; return new Response(JSON.stringify(job), { status: 202 }); };
  try {
    assert.deepEqual(await api("/api/workflows/lead-import/run", { method: "POST" }, { waitForJob: false }), job);
    assert.equal(calls, 1);
  } finally { globalThis.fetch = original; }
});

test("existing callers still wait for their job result", async () => {
  const originalFetch = globalThis.fetch, originalTimer = globalThis.setTimeout;
  const paths = [];
  globalThis.setTimeout = callback => { queueMicrotask(callback); return 0; };
  globalThis.fetch = async url => {
    paths.push(url);
    return paths.length === 1
      ? new Response(JSON.stringify({ job_id: "q2", poll_url: "/api/task-queue/q2" }), { status: 202 })
      : new Response(JSON.stringify({ status: "success", output: { captured: 1 } }));
  };
  try {
    assert.deepEqual(await api("/api/workflow"), { captured: 1 });
    assert.deepEqual(paths, ["/api/workflow", "/api/task-queue/q2"]);
  } finally { globalThis.fetch = originalFetch; globalThis.setTimeout = originalTimer; }
});


test("polls back off, disable cache, and stop after cancellation", async () => {
  const original = globalThis.fetch, timer = globalThis.setTimeout;
  const delays = [];
  const controller = new AbortController();
  let calls = 0;
  globalThis.setTimeout = (fn, ms) => {
    delays.push(ms);
    queueMicrotask(() => delays.length === 4 ? controller.abort() : fn());
    return 0;
  };
  globalThis.fetch = async (_, options) => {
    assert.equal(options.cache, "no-store");
    calls++;
    return new Response(JSON.stringify({ job_id:"a", poll_url:"/api/task-queue/a", status:"pending" }), {status:202});
  };
  try {
    await assert.rejects(api("/api/workflow", {signal:controller.signal}), {name:"AbortError"});
    assert.deepEqual(delays,[1000,1500,2000,2500]);
    assert.equal(calls,4);
  } finally { globalThis.fetch = original; globalThis.setTimeout = timer; }
});
