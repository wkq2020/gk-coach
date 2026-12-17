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

function difficultyButtons() {
  return ["easy", "medium", "hard"].map((value) => ({
    dataset: { dailyDifficulty: value },
    attributes: { "aria-pressed": value === "medium" ? "true" : "false" },
    setAttribute(name, attributeValue) { this.attributes[name] = attributeValue; },
  }));
}

test("daily practice provides three native difficulty buttons with medium selected", () => {
  const buttons = html.match(/<button type="button" class="difficulty-choice" data-daily-difficulty=/g) || [];
  assert.equal(buttons.length, 3);
  assert.ok(html.includes('role="group" aria-label="今日学习目标难度"'));
  assert.ok(html.includes('data-daily-difficulty="easy" aria-pressed="false"'));
  assert.ok(html.includes('data-daily-difficulty="medium" aria-pressed="true"'));
  assert.ok(html.includes('data-daily-difficulty="hard" aria-pressed="false"'));
  assert.ok(!html.includes('<select id="daily-difficulty"'));
});

test("daily type labels match the web display names", () => {
  for (const name of [
    "词语与成语辨析", "阅读理解与主旨把握", "常识与政治理论储备", "资料分析速算",
    "逻辑规则与图形规律", "数量关系基础模型", "申论概括与规范表达", "时政理解与政策语言",
  ]) {
    assert.ok(html.includes(`<strong>${name}</strong>`), name);
  }
  assert.ok(!html.includes("逻辑规则与图形规律识别"));
  assert.ok(!html.includes("资料分析速算与数据敏感度"));
});

test("all eight practice types update hints for all three difficulty buttons", () => {
  const selected = { type: "vocabulary" };
  const buttons = difficultyButtons();
  const hint = { textContent: "" };
  const context = loadFunctions({
    document: {
      querySelector: (selector) => {
        if (selector.includes("daily-type")) return { value: selected.type };
        return buttons.find((button) => button.attributes["aria-pressed"] === "true");
      },
    },
    $$: () => buttons,
    $: () => hint,
  }, ["updateDailyDifficultyHint", "selectDailyDifficulty"]);
  const hints = vm.runInContext("DAILY_DIFFICULTY_HINTS", context);
  for (const type of ["vocabulary", "main_idea", "common_knowledge", "data_speed", "logic_rules", "quantity_model", "shenlun_expression", "policy_language"]) {
    selected.type = type;
    for (const difficulty of ["easy", "medium", "hard"]) {
      context.selectDailyDifficulty(difficulty);
      assert.equal(hint.textContent, hints[type][difficulty]);
      assert.ok(hint.textContent.length > 0);
    }
  }
  context.selectDailyDifficulty("hard");
  assert.equal(hint.textContent, "条件边界与严谨改写");
  assert.deepEqual(buttons.map((button) => button.attributes["aria-pressed"]), ["false", "false", "true"]);
  context.selectDailyDifficulty("expert");
  assert.deepEqual(buttons.map((button) => button.attributes["aria-pressed"]), ["false", "false", "true"]);
});

test("daily task request submits selected type, difficulty, minutes and topic", async () => {
  const button = { disabled: false, textContent: "" };
  const payloads = [];
  const context = loadFunctions({
    state: {},
    document: {
      querySelector: (selector) => selector.includes("daily-type")
        ? { value: "quantity_model" }
        : { dataset: { dailyDifficulty: "hard" } },
    },
    $: (selector) => ({
      "#create-daily-task": button,
      "#daily-minutes": { value: "10" },
      "#daily-topic": { value: "工程问题" },
      "#daily-result": { classList: { add() {} } },
    })[selector],
    api: async (url, options) => {
      assert.equal(url, "/api/daily-practice-tasks");
      payloads.push(JSON.parse(options.body));
      return { id: "daily-1" };
    },
    renderDailyTask() {},
    toast() {},
  }, ["createDailyPracticeTask"]);
  await context.createDailyPracticeTask({ preventDefault() {} });
  assert.deepEqual(payloads[0], {
    practice_type: "quantity_model", difficulty: "hard", minutes: 10,
    topic: "工程问题", confirmed: true,
  });
  assert.equal(button.disabled, false);
  assert.equal(button.textContent, "确认并开始练习");
});

test("daily task card shows saved difficulty and keeps legacy label explicit", () => {
  const container = { innerHTML: "", classList: { remove() {} } };
  const refreshButton = { addEventListener() {} };
  const context = loadFunctions({
    state: {},
    $: (selector) => selector === "#daily-task-status" ? container : refreshButton,
    refreshDailyTask() {},
    viewDailyResult() {},
  }, ["escapeHtml", "renderCommandCopy", "taskIntegrityNotice", "qualityNotice", "renderDailyTask"]);
  const task = {
    id: "daily-1", title: "今日学习", status: "pending", practice_name: "数量关系基础模型",
    difficulty: "hard", minutes: 10, task_dir: "D:\\tasks\\daily-1",
  };
  context.renderDailyTask(task);
  assert.ok(container.innerHTML.includes("数量关系基础模型 · 困难 · 约 10 分钟"));
  context.renderDailyTask({ ...task, difficulty: undefined });
  assert.ok(container.innerHTML.includes("数量关系基础模型 · 未设置 · 约 10 分钟"));
  context.renderDailyTask({
    ...task,
    quality_report: {
      status: "machine_checks_passed", arithmetic_checked: 1, logic_checked: 0,
      source_review_required: 0, near_duplicate_count: 0,
    },
  });
  assert.ok(container.innerHTML.includes("算式 1 项、逻辑 0 项通过声明模型校验"));
});
