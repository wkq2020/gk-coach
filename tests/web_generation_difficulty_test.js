const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.join(__dirname, "..");
const source = fs.readFileSync(path.join(root, "web", "app.js"), "utf8");
const html = fs.readFileSync(path.join(root, "web", "index.html"), "utf8");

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

function loadFunctions(context, names) {
  const start = source.indexOf("const DIFFICULTY_NAMES");
  const end = source.indexOf("function examName", start);
  vm.createContext(context);
  vm.runInContext(source.slice(start, end) + names.map(functionSource).join("\n"), context);
  return context;
}

test("difficulty setting provides three native buttons with medium selected", () => {
  const buttons = html.match(/<button type="button" class="difficulty-choice" data-generation-difficulty=/g) || [];
  assert.equal(buttons.length, 3);
  assert.ok(html.includes('role="group" aria-label="AI 出题目标难度"'));
  assert.ok(html.includes('data-generation-difficulty="easy" aria-pressed="false"'));
  assert.ok(html.includes('data-generation-difficulty="medium" aria-pressed="true"'));
  assert.ok(html.includes('data-generation-difficulty="hard" aria-pressed="false"'));
  assert.ok(!html.includes('<select id="generation-difficulty"'));
});

test("difficulty buttons update pressed state and mode-specific hint", () => {
  const selected = { mode: "data_analysis" };
  const buttons = ["easy", "medium", "hard"].map((value) => ({
    dataset: { generationDifficulty: value },
    attributes: { "aria-pressed": value === "medium" ? "true" : "false" },
    setAttribute(name, attributeValue) { this.attributes[name] = attributeValue; },
  }));
  const hint = { textContent: "" };
  const subject = { hidden: null, classList: { toggle(name, value) { subject.hidden = value; } } };
  const context = loadFunctions({
    document: {
      querySelector: (selector) => {
        if (selector.includes("generation-mode")) return { value: selected.mode };
        return buttons.find((button) => button.attributes["aria-pressed"] === "true");
      },
    },
    $$: () => buttons,
    $: (selector) => selector === "#generation-difficulty-hint" ? hint : subject,
  }, ["updateGenerationDifficultyHint", "selectGenerationDifficulty", "updateGenerationMode"]);
  context.selectGenerationDifficulty("easy");
  context.updateGenerationMode();
  assert.equal(subject.hidden, true);
  assert.equal(hint.textContent, "直接读取或一步计算");
  context.selectGenerationDifficulty("hard");
  assert.equal(hint.textContent, "多指标、约两至三步综合计算");
  assert.deepEqual(buttons.map((button) => button.attributes["aria-pressed"]), ["false", "false", "true"]);
  selected.mode = "knowledge";
  context.updateGenerationMode();
  assert.equal(subject.hidden, false);
  assert.equal(hint.textContent, "多条件综合判断或资料内应用");
});

test("generation request submits the selected difficulty", async () => {
  const values = {
    "#generation-content": "原创资料",
    "#generation-count": "4",
    "#generation-exam-type": "national",
    "#generation-source-name": "原创来源",
    "#generation-usage": "仅限测试",
    "#generation-title": "",
    "#generation-exam-name": "",
    "#generation-subject": "history",
  };
  const button = { disabled: false, textContent: "" };
  const payloads = [];
  const context = loadFunctions({
    state: {},
    document: {
      querySelector: (selector) => selector.includes("generation-mode") ? { value: "knowledge" } : { dataset: { generationDifficulty: "hard" } },
    },
    $: (selector) => {
      if (selector === "#create-generation-task") return button;
      if (selector === "#generation-confirm") return { checked: true };
      if (selector === "#generation-result") return { classList: { add() {} } };
      return { value: values[selector] };
    },
    api: async (url, options) => {
      assert.equal(url, "/api/generation-tasks");
      payloads.push(JSON.parse(options.body));
      return { id: "task-1" };
    },
    renderGenerationTask() {},
    toast() {},
  }, ["createGenerationTask"]);
  await context.createGenerationTask({ preventDefault() {} });
  assert.equal(payloads[0].difficulty, "hard");
  assert.equal(payloads[0].mode, "knowledge");
  assert.equal(payloads[0].subject, "history");
  assert.equal(payloads[0].question_count, 4);
  assert.equal(button.disabled, false);
  assert.equal(button.textContent, "生成 AI 出题任务");
});

test("task status shows saved difficulty and supports legacy tasks", () => {
  const container = { innerHTML: "", classList: { remove() {} } };
  const refreshButton = { addEventListener() {} };
  const context = loadFunctions({
    state: {},
    $: (selector) => selector === "#generation-task-status" ? container : refreshButton,
    refreshGenerationTask() {},
    viewGenerationResult() {},
    useGeneratedQuestions() {},
  }, ["escapeHtml", "renderCommandCopy", "taskIntegrityNotice", "qualityNotice", "renderGenerationTask"]);
  const task = {
    id: "task-1", title: "原创任务", status: "pending", generation_mode: "data_analysis",
    difficulty: "hard", question_count: 5, chunks: [{}], task_dir: "D:\\tasks\\task-1",
  };
  context.renderGenerationTask(task);
  assert.ok(container.innerHTML.includes("模式：资料分析题 · 难度：困难 · 请求 5 题"));
  context.renderGenerationTask({ ...task, difficulty: undefined });
  assert.ok(container.innerHTML.includes("难度：未设置"));
  context.renderGenerationTask({
    ...task,
    quality_report: {
      status: "manual_review_required", arithmetic_checked: 2, logic_checked: 1,
      source_review_required: 1, near_duplicate_count: 0,
    },
  });
  assert.ok(container.innerHTML.includes("算式 2 项、逻辑 1 项通过声明模型校验"));
  assert.ok(container.innerHTML.includes("人工证据复核 1 项"));
  assert.ok(container.innerHTML.includes("机器通过不证明题干语义或实际难度"));
});
