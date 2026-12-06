const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "..", "web", "app.js"), "utf8");
const styles = fs.readFileSync(path.join(__dirname, "..", "web", "styles.css"), "utf8");

function functionSource(name) {
  const match = new RegExp(`(?:async\\s+)?function\\s+${name}\\s*\\(`).exec(source);
  assert.ok(match, `missing function ${name}`);
  const start = match.index;
  const parametersStart = source.indexOf("(", start + match[0].length - 1);
  let parentheses = 0;
  let bodyStart = -1;
  for (let index = parametersStart; index < source.length; index += 1) {
    if (source[index] === "(") parentheses += 1;
    if (source[index] === ")") parentheses -= 1;
    if (parentheses === 0) {
      bodyStart = source.indexOf("{", index);
      break;
    }
  }
  let depth = 0;
  for (let index = bodyStart; index < source.length; index += 1) {
    if (source[index] === "{") depth += 1;
    if (source[index] === "}") depth -= 1;
    if (depth === 0) return source.slice(start, index + 1);
  }
  throw new Error(`unclosed function ${name}`);
}

function loadFunctions(context, names) {
  vm.createContext(context);
  vm.runInContext(names.map(functionSource).join("\n"), context);
  return context;
}

function preview() {
  return {
    can_import: false,
    conversion_kind: "collection_normalize",
    conversion_paths: ["bad.md"],
    file_count: 2,
    record_count: 1,
    asset_count: 0,
    new: 1,
    duplicates: 0,
    ignored_files: [],
    warnings: [],
    errors: [{ file: "bad.md", error: "<格式错误>" }],
    files: [
      { path: "bad.md", records: 0, format: "markdown", source_ref: "drop:file:bad.md" },
      { path: "good.json", records: 1, format: "json", source_ref: "drop:file:good.json" },
    ],
  };
}

test("invalid dropped batch renders an actionable conversion button", () => {
  const container = { innerHTML: "", classList: { remove() {} } };
  const button = { addEventListener(event, handler) { this.handler = handler; } };
  const createModelTask = () => {};
  const context = loadFunctions({
    state: { dropImport: { kind: "folder", arguments: { source_ref_map: {} } } },
    createModelTask,
    confirmImport() {},
    $: (selector) => ({ "#import-preview": container, "#create-ai-task": button })[selector] || { classList: { toggle() {} }, value: "review" },
  }, ["escapeHtml", "renderImportPreview"]);
  const value = preview();
  value.ignored_files = ["scan.pdf", "<扫描>.docx", "notes.txt"];
  context.renderImportPreview(value);
  assert.ok(container.innerHTML.includes("生成批量 AI 转换任务"));
  assert.ok(container.innerHTML.includes("默认仅转换 1 个存在错误的文件"));
  assert.ok(container.innerHTML.includes("其余 1 个可解析文件不会自动入库"));
  assert.ok(container.innerHTML.includes("convert-entire-batch"));
  assert.ok(container.innerHTML.includes("&lt;格式错误&gt;"));
  assert.ok(container.innerHTML.includes("检测到 2 个 DOC/DOCX/PDF"));
  assert.ok(container.innerHTML.includes("scan.pdf"));
  assert.ok(container.innerHTML.includes("&lt;扫描&gt;.docx"));
  assert.ok(container.innerHTML.includes("跳过 1 个不支持或符号链接文件"));
  assert.equal(button.handler, createModelTask);
});

test("batch task request reuses selected paths and defaults to failed files", async () => {
  const payloads = [];
  const checkbox = { checked: false };
  const button = { disabled: false, textContent: "" };
  const context = loadFunctions({
    state: {
      dropImport: null,
      selectedImportPaths: ["bad.md", "good.json"],
      importPreview: preview(),
      importSourceRef: null,
    },
    importArguments: () => ({ paths: ["bad.md", "good.json"], format: "auto", source_name: "测试", usage_note: "原创" }),
    api: async (url, options) => { payloads.push(JSON.parse(options.body)); return { id: "task" }; },
    renderModelTask() {},
    toast() {},
    $: (selector) => ({ "#create-ai-task": button, "#convert-entire-batch": checkbox })[selector],
  }, ["createModelTask"]);
  await context.createModelTask();
  assert.deepEqual(payloads[0].paths, ["bad.md", "good.json"]);
  assert.deepEqual(payloads[0].conversion_paths, ["bad.md"]);
  assert.equal(payloads[0].kind, "collection_normalize");
  assert.equal(payloads[0].title, "批量题库转换：1 个文件");
  checkbox.checked = true;
  await context.createModelTask();
  assert.deepEqual(payloads[1].conversion_paths, ["bad.md", "good.json"]);
  assert.equal(payloads[1].title, "批量题库转换：2 个文件");
});

test("batch task creation failure restores the button and reports the original error", async () => {
  const messages = [];
  const button = { disabled: false, textContent: "" };
  const context = loadFunctions({
    state: { dropImport: null, selectedImportPaths: ["bad.md", "good.json"], importPreview: preview() },
    importArguments: () => ({ paths: ["bad.md", "good.json"], format: "auto" }),
    api: async () => { throw new Error("原始创建错误"); },
    toast: (message) => messages.push(message),
    $: (selector) => selector === "#create-ai-task" ? button : { checked: false },
  }, ["createModelTask"]);
  await context.createModelTask();
  assert.deepEqual(messages, ["原始创建错误"]);
  assert.equal(button.textContent, "生成批量 AI 转换任务");
  assert.equal(button.disabled, false);
});

test("batch result enters normal preview as JSON with its derived import path", async () => {
  const elements = {
    "#import-path": { value: "" },
    "#import-format": { value: "" },
    "#import-cross-source-policy": { value: "" },
    "#import-source-name": { value: "" },
    "#import-usage": { value: "" },
    "#import-form": { classList: { remove() {} } },
  };
  let previewCalls = 0;
  const context = loadFunctions({
    state: {
      modelTask: {
        status: "completed",
        can_use_result: true,
        result_path: "D:\\task\\completed.md",
        import_path: "D:\\task\\completed.json",
        import_format: "json",
        source: { name: "批量来源", usage_note: "原创", source_ref: "drop:file:bad.md" },
      },
    },
    clearSelectedImportFiles() {},
    updateImportMode() {},
    showPage() {},
    previewImport: async () => { previewCalls += 1; },
    viewGenerationResult() {},
    Event: class {},
    $: (selector) => elements[selector],
  }, ["useModelTaskResult"]);
  await context.useModelTaskResult();
  assert.equal(elements["#import-path"].value, "D:\\task\\completed.json");
  assert.equal(elements["#import-format"].value, "json");
  assert.equal(elements["#import-source-name"].value, "批量来源");
  assert.equal(previewCalls, 1);
});


test("other exam secondary dropdown loads and restores a specific name", async () => {
  const type = { value: "other" };
  const label = { hidden: true, classList: { toggle(name, force) { label.hidden = force; } } };
  const select = { value: "", disabled: false, innerHTML: "" };
  const elements = { "#mock-exam-type": type, "#mock-exam-name-label": label, "#mock-exam-name": select };
  const context = loadFunctions({
    state: { mockExamNameRequest: 0 },
    api: async () => ({ names: ["人民银行", "军队文职", "<自定义>"] }),
    toast() {},
    $: (selector) => elements[selector],
  }, ["escapeHtml", "loadMockExamNames"]);
  await context.loadMockExamNames("军队文职");
  assert.equal(label.hidden, false);
  assert.equal(select.value, "军队文职");
  assert.equal(select.disabled, false);
  assert.ok(select.innerHTML.includes("全部其他考试"));
  assert.ok(select.innerHTML.includes("&lt;自定义&gt;"));
  type.value = "national";
  await context.loadMockExamNames();
  assert.equal(label.hidden, true);
  assert.equal(select.innerHTML, '<option value="">全部其他考试</option>');
});

test("source metadata arguments support partial edits and validate other names", () => {
  const elements = {
    "#source-edit-origin": { value: "genuine" },
    "#source-edit-exam": { value: "other" },
    "#source-edit-exam-name": { value: "" },
  };
  const context = loadFunctions({
    state: { sourceMetadataRef: "drop:file:bank.json" },
    $: (selector) => elements[selector],
  }, ["sourceMetadataArguments"]);
  assert.throws(() => context.sourceMetadataArguments(), /具体考试名称/);
  elements["#source-edit-exam-name"].value = "军队文职";
  assert.deepEqual(JSON.parse(JSON.stringify(context.sourceMetadataArguments())), {
    source_ref: "drop:file:bank.json", origin: "genuine", exam_type: "other", exam_name: "军队文职",
  });
  elements["#source-edit-exam"].value = "";
  elements["#source-edit-exam-name"].value = "";
  assert.deepEqual(JSON.parse(JSON.stringify(context.sourceMetadataArguments())), { source_ref: "drop:file:bank.json", origin: "genuine" });
});


test("mock setup keeps the left intro top-aligned when optional fields change height", () => {
  const rule = styles.match(/\.setup-layout\s*\{[^}]*\}/)?.[0] || "";
  assert.ok(rule.includes("align-items: start"));
  assert.ok(!rule.includes("align-items: center"));
});


test("wrong question visibility only calls the reversible visibility endpoint", async () => {
  const calls = [];
  const messages = [];
  let reloads = 0;
  const button = { dataset: { questionId: "question-1", hidden: "false" }, disabled: false, isConnected: true };
  const context = loadFunctions({
    api: async (url, options) => { calls.push({ url, body: JSON.parse(options.body) }); return { ok: true }; },
    toast: (message) => messages.push(message),
    loadWrongQuestions: async () => { reloads += 1; },
  }, ["setWrongQuestionHidden"]);
  await context.setWrongQuestionHidden(button);
  button.dataset.hidden = "true";
  await context.setWrongQuestionHidden(button);
  assert.deepEqual(calls, [
    { url: "/api/wrong-questions/visibility", body: { question_id: "question-1", hidden: true } },
    { url: "/api/wrong-questions/visibility", body: { question_id: "question-1", hidden: false } },
  ]);
  assert.equal(reloads, 2);
  assert.ok(messages[0].includes("普通抽题仍允许"));
});

test("source loading ignores an older response that arrives last", async () => {
  const pending = [];
  const rendered = [];
  const state = { sourcesRequestSerial: 0, sources: [] };
  const context = loadFunctions({
    state,
    api: () => new Promise((resolve) => pending.push(resolve)),
    renderSources: () => rendered.push(state.sources[0]),
    toast() {},
    $: () => ({ value: "", checked: false }),
  }, ["loadSources"]);
  const first = context.loadSources();
  const second = context.loadSources();
  pending[1]({ sources: ["new"] });
  await second;
  pending[0]({ sources: ["old"] });
  await first;
  assert.deepEqual(rendered, ["new"]);
  assert.deepEqual(state.sources, ["new"]);
});

test("drop recursion stops at the file limit instead of reading the entire tree", async () => {
  let reads = 0;
  const entries = Array.from({ length: 1102 }, (_, index) => ({
    isFile: true,
    name: `${index}.json`,
    file(resolve) {
      reads += 1;
      resolve({ size: 1 });
    },
  }));
  const records = [];
  const context = loadFunctions({
    readDirectoryEntries: async () => entries,
  }, ["collectDropEntry"]);
  await assert.rejects(context.collectDropEntry({ isDirectory: true, name: "bank" }, "", records), /已停止读取/);
  assert.equal(reads, 1101);
  assert.equal(records.length, 1100);
});

test("directory level drop errors never render the random staging path", () => {
  const container = { innerHTML: "", classList: { remove() {} } };
  const context = loadFunctions({
    state: { dropImport: { kind: "folder", arguments: { path: "random-staging/content", source_ref_map: {} } } },
    createModelTask() {},
    confirmImport() {},
    $: (selector) => selector === "#import-preview" ? container : { addEventListener() {}, classList: { toggle() {} }, value: "review" },
  }, ["escapeHtml", "renderImportPreview"]);
  const value = preview();
  value.errors = [{ file: "random-staging/content", error: "目录级错误" }];
  context.renderImportPreview(value);
  assert.ok(container.innerHTML.includes("拖入文件夹"));
  assert.ok(!container.innerHTML.includes("random-staging"));
});


test("expired mock waits for the retry delay after a failed finish", async () => {
  let interval;
  let finishes = 0;
  const timer = { textContent: "", classList: { toggle() {} } };
  const state = {
    timer: null,
    mock: { status: "active", expires_at: new Date(Date.now() - 1000).toISOString() },
    finishingMock: false,
    finishRetryAfter: 0,
    finishRetryCount: 0,
  };
  const context = loadFunctions({
    state,
    setInterval(callback) { interval = callback; return 1; },
    clearInterval() {},
    finishMock: async () => { finishes += 1; },
    $: () => timer,
  }, ["startTimer"]);
  context.startTimer();
  await Promise.resolve();
  assert.equal(finishes, 1);
  state.finishRetryAfter = Date.now() + 5000;
  await interval();
  assert.equal(finishes, 1);
  state.finishRetryAfter = 0;
  await interval();
  assert.equal(finishes, 2);
  assert.equal(timer.textContent, "00:00");
  state.finishRetryCount = 3;
  await interval();
  assert.equal(finishes, 2);
});

test("wrong question loading ignores stale filter responses", async () => {
  const pending = [];
  const rendered = [];
  const state = {
    wrongQuestionsRequestSerial: 0,
    wrongQuestions: [],
    wrongHiddenTotal: 0,
    wrongSelected: new Set(),
  };
  const elements = {
    "#wrong-days": { value: "0" },
    "#wrong-taxonomy": { value: "" },
    "#wrong-repeat": { checked: false },
    "#wrong-show-hidden": { checked: false },
    "#wrong-total": { textContent: "" },
  };
  const context = loadFunctions({
    state,
    URLSearchParams,
    api: () => new Promise((resolve) => pending.push(resolve)),
    renderWrongQuestions: () => rendered.push(state.wrongQuestions[0]),
    toast() {},
    $: (selector) => elements[selector],
  }, ["loadWrongQuestions"]);
  const first = context.loadWrongQuestions();
  const second = context.loadWrongQuestions();
  pending[1]({ questions: ["new"], hidden_total: 0, total: 1, returned: 1 });
  await second;
  pending[0]({ questions: ["old"], hidden_total: 0, total: 1, returned: 1 });
  await first;
  assert.deepEqual(rendered, ["new"]);
  assert.deepEqual(state.wrongQuestions, ["new"]);
});


test("cross source duplicates require an explicit merge or separate choice", () => {
  const container = { innerHTML: "", classList: { remove() {} } };
  const label = { classList: { toggle(name, force) { label.hidden = force; } } };
  const select = { value: "review" };
  const context = loadFunctions({
    state: { dropImport: null },
    createModelTask() {},
    confirmImport() {},
    $: (selector) => ({
      "#import-preview": container,
      "#import-cross-source-label": label,
      "#import-cross-source-policy": select,
    })[selector] || { addEventListener() {} },
  }, ["escapeHtml", "originName", "renderImportPreview"]);
  const value = preview();
  value.cross_source_duplicate_policy = "review";
  value.cross_source_duplicates = [{
    current: { exam_name: "省考", origin: "simulated" },
    incoming: { exam_name: "国考", origin: "simulated" },
    action: "review",
  }];
  value.errors = [{ file: "new.json", error: "发现跨来源同内容题" }];
  context.renderImportPreview(value);
  assert.equal(label.hidden, false);
  assert.ok(container.innerHTML.includes("跨来源同内容候选 1 项"));
  assert.ok(container.innerHTML.includes("请先在上方选择"));
  assert.ok(!container.innerHTML.includes("confirm-import"));
  assert.ok(!container.innerHTML.includes("生成批量 AI 转换任务"));
});


test("automatic finish stops after three failed attempts", async () => {
  const messages = [];
  const state = {
    mock: { mock_id: "mock-1", status: "active" },
    finishingMock: false,
    finishRetryAfter: 0,
    finishRetryCount: 0,
  };
  const context = loadFunctions({
    state,
    saveCurrentAnswer: async () => true,
    api: async () => { throw new Error("服务不可用"); },
    cancelFinish() {},
    syncMockControls() {},
    clearInterval() {},
    toast: (message) => messages.push(message),
  }, ["finishMock"]);
  await context.finishMock(false, true);
  assert.equal(state.finishRetryCount, 1);
  await context.finishMock(false, true);
  assert.equal(state.finishRetryCount, 2);
  await context.finishMock(false, true);
  assert.equal(state.finishRetryCount, 3);
  assert.equal(state.finishRetryAfter, Number.POSITIVE_INFINITY);
  assert.equal(messages.length, 3);
  assert.ok(messages[2].includes("已停止自动重试"));
  assert.equal(state.finishingMock, false);
});


test("invalidated model results cannot enter the normal import preview", async () => {
  const messages = [];
  const context = loadFunctions({
    state: { modelTask: { status: "invalidated", can_use_result: false, result_path: "D:\\task\\completed.md" } },
    toast: (message) => messages.push(message),
  }, ["useModelTaskResult"]);
  await context.useModelTaskResult();
  assert.equal(messages.length, 1);
  assert.ok(messages[0].includes("重新执行 complete"));
});


test("mock results render every conflicting answer and identify the judging snapshot", () => {
  const context = loadFunctions({}, ["escapeHtml", "renderAssets", "renderAllAnswerVersions"]);
  const item = { all_answer_versions: [
    { id: "answer-a", answer: ["A"], answer_type: "official", version: "v1", source_name: "<官方>", source_ref: "source:a", explanation: "官方解析" },
    { id: "answer-b", answer: ["B"], answer_type: "institution", version: "v2", source_name: "机构", source_ref: "source:b", explanation: "机构解析" },
  ] };
  const html = context.renderAllAnswerVersions(item, item.all_answer_versions[0]);
  assert.ok(html.includes("发现答案冲突"));
  assert.ok(html.includes("A"));
  assert.ok(html.includes("B"));
  assert.ok(html.includes("机构解析"));
  assert.ok(html.includes("&lt;官方&gt;"));
  assert.ok(!html.includes("<官方>"));
  assert.equal(html.split("本场判分快照").length - 1, 1);
  assert.equal(context.renderAllAnswerVersions({ all_answer_versions: [item.all_answer_versions[0]] }, item.all_answer_versions[0]), "");
});


test("invalidated task refresh uses real api parsing and renders the integrity reason", async () => {
  const container = { innerHTML: "", classList: { remove() {} } };
  const refresh = { addEventListener() {} };
  const messages = [];
  const payload = {
    ok: true,
    id: "task-invalidated",
    kind: "markdown_normalize",
    status: "invalidated",
    can_use_result: false,
    integrity_error: "completed.md 在完成校验后发生变化",
    conversion_outcome: "invalidated",
    task_dir: "D:\\task",
    result_path: "D:\\task\\completed.md",
    chunks: [],
  };
  const state = { token: "test-token", modelTask: { id: payload.id } };
  const context = loadFunctions({
    state,
    fetch: async () => ({ ok: true, status: 200, json: async () => payload }),
    toast: (message) => messages.push(message),
    $: (selector) => selector === "#import-preview" ? container : refresh,
  }, ["escapeHtml", "renderCommandCopy", "taskIntegrityNotice", "api", "renderModelTask", "refreshModelTask"]);
  await context.refreshModelTask();
  assert.equal(messages.length, 0);
  assert.equal(state.modelTask.status, "invalidated");
  assert.ok(container.innerHTML.includes("completed.md 在完成校验后发生变化"));
  assert.ok(container.innerHTML.includes("重新执行 complete"));
  assert.ok(!container.innerHTML.includes("use-model-result"));
});
