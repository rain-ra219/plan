import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("../app/lib/chatNavigation.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } });
const { refreshAfterChatSuccess } = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`);

test("a navigation refresh failure does not reject a completed chat submission", async () => {
  const notices = [];
  await assert.doesNotReject(refreshAfterChatSuccess(
    async () => { throw new Error("history endpoint unavailable"); },
    message => notices.push(message)
  ));
  assert.deepEqual(notices, ["回答已生成，会话列表刷新失败，请稍后刷新页面查看。"]);
});

test("a successful chat navigation refresh does not show a failure notice", async () => {
  let calls = 0;
  const notices = [];
  await refreshAfterChatSuccess(async () => { calls++; return []; }, message => notices.push(message));
  assert.equal(calls, 1);
  assert.deepEqual(notices, []);
});
