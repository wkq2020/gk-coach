const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "..", "web", "app.js"), "utf8");

function functionSource(name) {
  const match = new RegExp(`(?:async\\s+)?function\\s+${name}\\s*\\(`).exec(source);
  assert.ok(match, `missing function ${name}`);
  const start = match.index;
  const bodyStart = source.indexOf("{", start + match[0].length - 1);
  let depth = 0;
  for (let index = bodyStart; index < source.length; index += 1) {
    if (source[index] === "{") depth += 1;
    if (source[index] === "}") depth -= 1;
    if (depth === 0) return source.slice(start, index + 1);
  }
  throw new Error(`unclosed function ${name}`);
}

function makeContext(api) {
  const container = { innerHTML: "" };
  const count = { textContent: "" };
  const context = {
    state: { dailyHistoryRequestSerial: 0 },
    document: {
      querySelector: (selector) => selector.includes("daily-type")
        ? { value: "vocabulary" }
        : { dataset: { dailyDifficulty: "medium" } },
    },
    $: (selector) => selector === "#daily-history-content" ? container : count,
    api,
    URLSearchParams,
  };
  vm.createContext(context);
  vm.runInContext([functionSource("escapeHtml"), functionSource("loadDailyHistory")].join("\n"), context);
  return { context, container, count };
}

test("refreshing an indexed daily task also reloads activity history", async () => {
  const calls = [];
  const context = {
    state: { dailyTask: { id: "daily-task" } },
    api: async () => ({ id: "daily-task", status: "completed", activity_indexed: true }),
    renderDailyTask: () => calls.push("task"),
    loadDailyHistory: async () => calls.push("history"),
    toast: () => { throw new Error("unexpected toast"); },
  };
  vm.createContext(context);
  vm.runInContext(functionSource("refreshDailyTask"), context);
  await context.refreshDailyTask();
  assert.deepEqual(calls, ["task", "history"]);
});

test("daily history request uses current filters and escapes activity content", async () => {
  const urls = [];
  const { context, container, count } = makeContext(async (url) => {
    urls.push(url);
    return {
      total: 1,
      activities: [{
        label: "<收集> & 搜集", focus: "语境 <辨析>",
        summary: "<script>alert(1)</script>", difficulty_name: "适中", completed_at: "2026-12-14T08:00:00+00:00",
      }],
    };
  });
  await context.loadDailyHistory();
  assert.ok(urls[0].includes("practice_type=vocabulary"));
  assert.ok(urls[0].includes("difficulty=medium"));
  assert.ok(urls[0].includes("limit=10"));
  assert.equal(count.textContent, "1 条记录");
  assert.ok(container.innerHTML.includes("&lt;收集&gt; &amp; 搜集"));
  assert.ok(container.innerHTML.includes("语境 &lt;辨析&gt;"));
  assert.ok(!container.innerHTML.includes("<script>"));
});

test("older history responses cannot overwrite newer filters", async () => {
  const pending = [];
  const { context, container } = makeContext((url) => new Promise((resolve) => pending.push({ url, resolve })));
  const first = context.loadDailyHistory();
  const second = context.loadDailyHistory();
  pending[1].resolve({ total: 1, activities: [{ label: "最新记录", focus: "", summary: "", difficulty_name: "适中", completed_at: "2026-12-14" }] });
  await second;
  pending[0].resolve({ total: 1, activities: [{ label: "过期记录", focus: "", summary: "", difficulty_name: "适中", completed_at: "2026-12-01" }] });
  await first;
  assert.ok(container.innerHTML.includes("最新记录"));
  assert.ok(!container.innerHTML.includes("过期记录"));
});

test("empty history explains when indexing starts", async () => {
  const { context, container, count } = makeContext(async () => ({ total: 0, activities: [] }));
  await context.loadDailyHistory();
  assert.equal(count.textContent, "0 条记录");
  assert.ok(container.innerHTML.includes("完成任务后会自动建立索引"));
});
