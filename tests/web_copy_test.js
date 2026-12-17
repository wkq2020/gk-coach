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

function makeContext() {
  const textarea = {
    value: "",
    style: {},
    removed: false,
    setAttribute() {},
    select() {},
    setSelectionRange() {},
    remove() { this.removed = true; },
  };
  const context = {
    window: { isSecureContext: false },
    navigator: {},
    document: {
      createElement: () => textarea,
      body: { appendChild() {} },
      execCommand: () => false,
    },
    toast() {},
    setTimeout: () => 1,
    clearTimeout() {},
    __textarea: textarea,
  };
  vm.createContext(context);
  const names = ["escapeHtml", "renderCommandCopy", "writeClipboardText", "copyGeneratedCommand"];
  vm.runInContext(names.map(functionSource).join("\n"), context);
  return context;
}

function makeButton(command) {
  const classes = new Set();
  return {
    disabled: false,
    textContent: "复制指令",
    classes,
    classList: {
      add: (name) => classes.add(name),
      remove: (name) => classes.delete(name),
    },
    closest: () => ({ querySelector: () => ({ textContent: command }) }),
  };
}

test("footer shows the backend version without adding markup", async () => {
  const element = { textContent: "", title: "" };
  const context = {
    $: (selector) => selector === "#app-version" ? element : null,
    api: async (url) => {
      assert.equal(url, "/api/health");
      return { plugin_version: "0.24.0" };
    },
  };
  vm.createContext(context);
  vm.runInContext(functionSource("loadRuntimeInfo"), context);
  await context.loadRuntimeInfo();
  assert.equal(element.textContent, "· v0.24.0");
  assert.equal(element.title, "当前 Web 后端版本 0.24.0");
});

test("footer stays blank when runtime information is unavailable", async () => {
  const element = { textContent: "", title: "" };
  const context = {
    $: () => element,
    api: async () => { throw new Error("unavailable"); },
  };
  vm.createContext(context);
  vm.runInContext(functionSource("loadRuntimeInfo"), context);
  await context.loadRuntimeInfo();
  assert.equal(element.textContent, "");
});

test("command component escapes text and includes a copy button", () => {
  const context = makeContext();
  const html = context.renderCommandCopy('/gk-coach:handoff "中文" & <tag>');
  assert.ok(html.includes("copy-command-button"));
  assert.ok(html.includes("aria-label=\"复制指令\""));
  assert.ok(html.includes("&quot;中文&quot; &amp; &lt;tag&gt;"));
  assert.ok(!html.includes("<tag>"));
});

test("copy button writes the exact displayed command with Clipboard API", async () => {
  const context = makeContext();
  const written = [];
  context.window.isSecureContext = true;
  context.navigator.clipboard = { writeText: async (text) => written.push(text) };
  const command = "/gk-coach:generate D:\\资料 库\\任务&1";
  const button = makeButton(command);
  await context.copyGeneratedCommand(button);
  assert.deepEqual(written, [command]);
  assert.equal(button.textContent, "已复制");
  assert.equal(button.disabled, false);
  assert.ok(button.classes.has("copied"));
});

test("fallback copy is used when Clipboard API rejects", async () => {
  const context = makeContext();
  const attempted = [];
  context.window.isSecureContext = true;
  context.navigator.clipboard = { writeText: async () => { throw new Error("denied"); } };
  context.document.execCommand = (command) => {
    attempted.push(command);
    return true;
  };
  const command = "/gk-coach:daily D:\\任务目录";
  const button = makeButton(command);
  await context.copyGeneratedCommand(button);
  assert.deepEqual(attempted, ["copy"]);
  assert.equal(context.__textarea.value, command);
  assert.equal(context.__textarea.removed, true);
  assert.equal(button.textContent, "已复制");
});

test("failed copy reports an error without claiming success", async () => {
  const context = makeContext();
  const messages = [];
  context.toast = (message, isError) => messages.push({ message, isError });
  const button = makeButton("/gk-coach:handoff D:\\task");
  await context.copyGeneratedCommand(button);
  assert.equal(button.textContent, "复制指令");
  assert.equal(button.disabled, false);
  assert.equal(messages.length, 1);
  assert.equal(messages[0].isError, true);
});


test("action groups preserve other exam names and full retest scopes", async () => {
  const payloads = [];
  const messages = [];
  const button = { disabled: false, textContent: "开始练习" };
  const groups = [{
    title: "新题优先", task_type: "new_priority", count: 2, question_ids: [], task_ids: [],
    exam_type: "other", exam_name: "目标考试",
  }, {
    title: "混合卷再测", task_type: "retest", count: 2, question_ids: ["q1", "q2"], task_ids: ["t1"],
    taxonomy_id: "xingce.data.growth", retest_of: "original",
  }];
  const context = {
    state: { actionGroups: groups },
    $: () => button,
    api: async (url, options) => {
      assert.equal(url, "/api/mocks");
      payloads.push(JSON.parse(options.body));
      return { items: [], warnings: ["保留完整原卷"] };
    },
    activateMock() {}, showPage() {}, toast(message) { messages.push(message); },
  };
  vm.createContext(context);
  vm.runInContext(functionSource("startActionGroup"), context);
  await context.startActionGroup(0);
  await context.startActionGroup(1);
  assert.equal(payloads[0].exam_name, "目标考试");
  assert.equal(payloads[1].question_ids.length, 2);
  assert.equal("taxonomy_id" in payloads[1], false);
  assert.equal(payloads[1].retest_of, "original");
  assert.equal(messages.length, 2);
});

test("wrong question select-all caps analysis selection at fifty", () => {
  const messages = [];
  const context = {
    state: {
      wrongQuestions: Array.from({ length: 60 }, (_, index) => ({ question_id: `q${index}` })),
      wrongSelected: new Set(),
    },
    renderWrongQuestions() {}, toast(message) { messages.push(message); },
  };
  vm.createContext(context);
  vm.runInContext(functionSource("toggleAllWrongQuestions"), context);
  context.toggleAllWrongQuestions();
  assert.equal(context.state.wrongSelected.size, 50);
  assert.equal(messages.length, 1);
  assert.ok(messages[0].includes("50"));
});
