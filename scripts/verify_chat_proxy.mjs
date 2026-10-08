/** Exercise Next's actual rewrite proxy with a response slower than its 30s default. */
import assert from "node:assert/strict";
import http from "node:http";
import { createRequire } from "node:module";
import { parse } from "node:url";
import { writeFile } from "node:fs/promises";
import config from "../frontend/next.config.mjs";

const require = createRequire(new URL("../frontend/package.json", import.meta.url));
const { proxyRequest } = require("next/dist/server/lib/router-utils/proxy-request.js");
const delayMs = 31_000;
const listen = (server) => new Promise((resolve, reject) => {
  server.once("error", reject);
  server.listen(0, "127.0.0.1", () => resolve(server.address().port));
});
const close = (server) => new Promise((resolve) => {
  server.close(resolve);
  server.closeAllConnections();
});

let responseTimer;
const upstream = http.createServer((_request, response) => {
  responseTimer = setTimeout(() => {
    response.writeHead(200, { "content-type": "application/json" });
    response.end(JSON.stringify({ answer: "delayed local test response" }));
  }, delayMs);
});
let proxy;
try {
  const upstreamPort = await listen(upstream);
  proxy = http.createServer((request, response) => {
    proxyRequest(request, response, parse(`http://127.0.0.1:${upstreamPort}/api/chat/messages`, true),
      undefined, undefined, config.experimental.proxyTimeout).catch(() => {
      if (!response.writableEnded) response.end();
    });
  });
  const proxyPort = await listen(proxy);
  const started = performance.now();
  const response = await fetch(`http://127.0.0.1:${proxyPort}/api/chat/messages`, {
    method: "POST", body: "{}", signal: AbortSignal.timeout(45_000),
  });
  assert.equal(response.status, 200, "The rewrite proxy must not discard a successful answer after 30 seconds");
  assert.deepEqual(await response.json(), { answer: "delayed local test response" });
  const report = {
    created_at: new Date().toISOString(), mode: "actual_next_rewrite_proxy_delayed_local_upstream",
    model: "not_called", next_version: require("next/package.json").version,
    delay_ms: delayMs, configured_timeout_ms: config.experimental.proxyTimeout,
    elapsed_ms: Math.round(performance.now() - started), status: response.status, passed: true,
  };
  if (process.argv[2]) await writeFile(process.argv[2], JSON.stringify(report, null, 2) + "\n");
  console.log(JSON.stringify(report, null, 2));
} finally {
  clearTimeout(responseTimer);
  if (proxy) await close(proxy);
  await close(upstream);
}
