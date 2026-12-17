const state = {
  token: null,
  dashboard: null,
  actionGroups: [],
  showAllActions: false,
  taskManagement: null,
  taxonomy: [],
  mock: null,
  mockIndex: 0,
  answers: {},
  answerSaveChains: new Map(),
  navigationPending: false,
  finishingMock: false,
  finishRetryAfter: 0,
  finishRetryCount: 0,
  durations: {},
  confidence: {},
  marked: {},
  questionStarted: 0,
  timer: null,
  reviews: [],
  sources: [],
  sourcesRequestSerial: 0,
  sourceFilter: "",
  questionOffset: 0,
  questionTotal: 0,
  questionsRequestSerial: 0,
  deletionPreview: null,
  sourceMetadataRef: null,
  sourceMetadataPreview: null,
  importPreview: null,
  selectedImportPaths: [],
  dropImport: null,
  dropDepth: 0,
  dropProcessing: false,
  importSourceRef: null,
  modelTask: null,
  mockExamNameRequest: 0,
  generationTask: null,
  dailyTask: null,
  dailyHistoryRequestSerial: 0,
  wrongQuestions: [],
  wrongQuestionsRequestSerial: 0,
  wrongHiddenTotal: 0,
  favorites: [],
  favoriteTotal: 0,
  favoriteAvailable: 0,
  wrongSelected: new Set(),
  wrongTask: null,
  assetCache: new Map(),
  assetPending: new Map(),
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const EXAM_TYPES = { national: "国考", provincial: "省考", xuanxiao: "选调生", linxuan: "公务员遴选", public_institution: "事业单位", other: "其他" };
const DIFFICULTY_NAMES = { easy: "基础", medium: "适中", hard: "困难" };
const GENERATION_DIFFICULTY_HINTS = {
  data_analysis: {
    easy: "直接读取或一步计算",
    medium: "两步计算、指标比较或常见口径转换",
    hard: "多指标、约两至三步综合计算",
  },
  knowledge: {
    easy: "单个明确概念、事实或原理",
    medium: "易混概念比较或原理的直接应用",
    hard: "多条件综合判断或资料内应用",
  },
};
const DAILY_DIFFICULTY_HINTS = {
  vocabulary: { easy: "明显词义或搭配差异", medium: "近义语境与自主辨析", hard: "高频误用改正与多维解释" },
  main_idea: { easy: "明显中心句与直接概括", medium: "综合信息与干扰项辨析", hard: "立场限定与陷阱拆解" },
  common_knowledge: { easy: "遮义回忆与自包含题干", medium: "易混概念与适用条件", hard: "材料内迁移与边界" },
  data_speed: { easy: "单指标与基础公式", medium: "非整百数据与规范舍入", hard: "多口径估算与误差复核" },
  logic_rules: { easy: "单一母题一步判断", medium: "条件转换与误推排雷", hard: "多约束与论证分析" },
  quantity_model: { easy: "单一模型与基本关系", medium: "设特值与建模解释", hard: "多阶段建模与代入校验" },
  shenlun_expression: { easy: "显性要点与规范表达", medium: "同义归并与动宾提炼", hard: "上位概括与适用边界" },
  policy_language: { easy: "事实定义与来源依据", medium: "问题措施目标与关键词", hard: "条件边界与严谨改写" },
};

function examName(question) {
  return question.exam_name || EXAM_TYPES[question.exam_type] || question.exam_type || "考试";
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}

function renderCommandCopy(command) {
  return `<div class="command-copy"><pre>${escapeHtml(command)}</pre><button type="button" class="secondary-button copy-command-button" aria-label="复制指令">复制指令</button></div>`;
}

function taskIntegrityNotice(task) {
  if (task.status !== "invalidated") return "";
  return `<p class="error-text">${escapeHtml(task.integrity_error || "任务结果已变化")}。请重新执行 complete 校验后再使用。</p>`;
}

async function writeClipboardText(text) {
  if (window.isSecureContext && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
    }
  }
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  textarea.setSelectionRange(0, textarea.value.length);
  let copied = false;
  try {
    copied = document.execCommand("copy");
  } catch {
  } finally {
    textarea.remove();
  }
  return copied;
}

async function copyGeneratedCommand(button) {
  if (button.disabled) return;
  const command = button.closest(".command-copy")?.querySelector("pre")?.textContent;
  if (!command) return;
  button.disabled = true;
  let copied = false;
  try {
    copied = await writeClipboardText(command);
  } catch {
  }
  button.disabled = false;
  if (!copied) {
    toast("复制失败，请手动选择命令复制", true);
    return;
  }
  button.textContent = "已复制";
  button.classList.add("copied");
  clearTimeout(button.copyTimer);
  button.copyTimer = setTimeout(() => {
    button.textContent = "复制指令";
    button.classList.remove("copied");
  }, 1600);
}

function applyTheme(theme, persist = false) {
  const selected = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = selected;
  document.documentElement.style.colorScheme = selected;
  const button = $("#theme-toggle");
  const light = selected === "light";
  button.textContent = light ? "深色模式" : "浅色模式";
  button.setAttribute("aria-pressed", String(light));
  button.setAttribute("aria-label", light ? "切换为深色主题" : "切换为浅色主题");
  button.title = light ? "当前为浅色主题，点击切换深色" : "当前为深色主题，点击切换浅色";
  if (persist) {
    try {
      localStorage.setItem("gk-coach-theme", selected);
    } catch {
    }
  }
}

function toggleTheme() {
  applyTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light", true);
}

function localDate() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

function formatDate(value) {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  return new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(parsed);
}

function percent(value) {
  return value === null || value === undefined ? "暂无" : `${Math.round(value * 100)}%`;
}

function seconds(value) {
  return value === null || value === undefined ? "暂无" : `${Math.round(value)} 秒`;
}

function taxonomyName(identifier) {
  return state.taxonomy.find((item) => item.id === identifier)?.name || identifier || "综合";
}

function originName(value) {
  return ({ genuine: "真题", simulated: "模拟题", adapted: "改编题", unknown: "来源待核实" })[value] || "题目";
}

function answerStatus(value) {
  return ({ ai_only: "AI 参考答案", unverified: "答案未核实", verified: "有来源答案" })[value] || "答案状态见交卷后";
}

async function loadRuntimeInfo() {
  try {
    const health = await api("/api/health");
    const version = String(health.plugin_version || "").trim();
    $("#app-version").textContent = version ? `· v${version}` : "";
    $("#app-version").title = version ? `当前 Web 后端版本 ${version}` : "";
  } catch {
    $("#app-version").textContent = "";
  }
}

function confidenceName(value) {
  const labels = { 1: "很不确定", 2: "不太确定", 3: "一般", 4: "比较有把握", 5: "很有把握" };
  return labels[Number(value)] ? `${Number(value)} · ${labels[Number(value)]}` : "未记录";
}

function favoriteButton(question, key = "id") {
  const active = Boolean(question.is_favorite);
  return `<button class="favorite-toggle secondary-button small ${active ? "active" : ""}" type="button" data-question-id="${escapeHtml(question[key])}" data-favorite="${active}" aria-pressed="${active}">${active ? "已收藏 · 移除" : "收藏 / 需重做"}</button>`;
}

function attemptFeedback(attempt) {
  return `<div class="attempt-feedback"><span>作答信心 <strong>${escapeHtml(confidenceName(attempt.confidence))}</strong></span><span>用时 ${escapeHtml(seconds(attempt.duration_seconds))}</span>${attempt.marked ? '<span class="marked-feedback">已标记疑问</span>' : ""}</div>`;
}

function assetReference(asset) {
  const match = /^assets\/([0-9a-f]{64}\.(?:png|jpg|jpeg|gif|webp))$/.exec(asset?.ref || "");
  return match ? match[0] : null;
}

function renderAssets(assets = [], role = null) {
  return assets.filter((asset) => !role || (asset.role || "stem") === role).map((asset) => {
    const reference = assetReference(asset);
    const alt = asset.alt || "题目配图";
    if (!reference) return `<figure class="question-asset unavailable"><span class="asset-status">图片引用不可用：${escapeHtml(alt)}</span></figure>`;
    const cached = state.assetCache.get(reference);
    return `<figure class="question-asset"><span class="asset-status ${cached ? "hidden" : ""}">正在加载图片：${escapeHtml(alt)}</span><img data-asset-ref="${escapeHtml(reference)}" alt="${escapeHtml(alt)}" decoding="async" ${cached ? `src="${cached}" class="loaded"` : ""}></figure>`;
  }).join("");
}

function renderStaticOptions(options = []) {
  return `<div class="library-options">${options.map((option) => `<div class="library-option"><b>${escapeHtml(option.key)}</b><span class="option-text">${escapeHtml(option.text || "")}</span>${renderAssets(option.assets || [])}</div>`).join("")}</div>`;
}

function renderAllAnswerVersions(item, reference) {
  const versions = item.all_answer_versions || [];
  if (versions.length <= 1) return "";
  const conflict = new Set(versions.map((answer) => JSON.stringify(answer.answer || []))).size > 1;
  const entries = versions.map((answer) => {
    const selected = reference.id && answer.id
      ? reference.id === answer.id
      : answer.version === reference.version && answer.source_ref === reference.source_ref;
    const value = (answer.answer || []).join("、") || "未核实";
    return `<div class="answer-version"><strong>${escapeHtml(value)}</strong> · ${escapeHtml(answer.answer_type || "unknown")} / ${escapeHtml(answer.version || "未标版本")}${selected ? '<span class="badge">本场判分快照</span>' : ""}<div class="answer-source">${escapeHtml(answer.source_name || "来源未知")} · ${escapeHtml(answer.source_ref || "无来源引用")}</div>${answer.explanation ? `<div class="explanation">${escapeHtml(answer.explanation)}</div>` : ""}${renderAssets(answer.assets || [], "explanation")}</div>`;
  }).join("");
  return `<details class="document-pages result-answer-versions" ${conflict ? "open" : ""}><summary>${conflict ? "发现答案冲突" : "答案版本记录"} · 共 ${versions.length} 个版本</summary><p>判分仍使用上方试卷快照；其他版本仅供核对，不自动改判。</p>${entries}</details>`;
}

function setAssetUrl(image, url) {
  const status = image.parentElement.querySelector(".asset-status");
  image.onload = () => {
    image.classList.add("loaded");
    status.classList.add("hidden");
  };
  image.onerror = () => {
    image.classList.remove("loaded");
    status.textContent = `图片加载失败：${image.alt}`;
    status.classList.remove("hidden");
  };
  image.src = url;
}

async function fetchAsset(reference) {
  const cached = state.assetCache.get(reference);
  if (cached) return cached;
  if (state.assetPending.has(reference)) return state.assetPending.get(reference);
  const promise = (async () => {
    const response = await fetch(`/api/assets/${reference.split("/").pop()}`, { headers: { "X-GK-Coach-Token": state.token } });
    if (!response.ok) {
      if (response.status === 401) showFatal("访问令牌无效，请使用完整的本机 URL 重新打开。");
      throw new Error(`图片请求失败（${response.status}）`);
    }
    const blob = await response.blob();
    if (!["image/png", "image/jpeg", "image/gif", "image/webp"].includes(blob.type) || blob.size > 10 * 1024 * 1024) throw new Error("图片类型或大小不受支持");
    const url = URL.createObjectURL(blob);
    state.assetCache.set(reference, url);
    while (state.assetCache.size > 50) {
      const [oldest, oldUrl] = state.assetCache.entries().next().value;
      state.assetCache.delete(oldest);
      URL.revokeObjectURL(oldUrl);
    }
    return url;
  })();
  state.assetPending.set(reference, promise);
  try {
    return await promise;
  } finally {
    state.assetPending.delete(reference);
  }
}

async function loadAsset(image) {
  if (!image.isConnected) return;
  const reference = image.dataset.assetRef;
  try {
    const url = await fetchAsset(reference);
    if (image.isConnected) setAssetUrl(image, url);
  } catch (error) {
    if (!image.isConnected) return;
    const status = image.parentElement.querySelector(".asset-status");
    status.textContent = `${error.message}：${image.alt}`;
    status.classList.remove("hidden");
  }
}

function hydrateAssets() {
  const queue = $$("img[data-asset-ref]").filter((image) => !image.getAttribute("src"));
  const workers = Array.from({ length: Math.min(4, queue.length) }, async () => {
    while (queue.length) await loadAsset(queue.shift());
  });
  return Promise.all(workers);
}

function toast(message, error = false) {
  const element = $("#toast");
  element.textContent = message;
  element.classList.toggle("error", error);
  element.classList.remove("hidden");
  clearTimeout(toast.timeout);
  toast.timeout = setTimeout(() => element.classList.add("hidden"), 3600);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "X-GK-Coach-Token": state.token,
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  const payload = await response.json().catch(() => ({ ok: false, error: `服务返回 ${response.status}` }));
  if (!response.ok || payload.ok === false) {
    if (response.status === 401) showFatal("访问令牌无效。请使用启动服务时打印的完整 URL 重新打开。");
    throw new Error(payload.error || `请求失败（${response.status}）`);
  }
  return payload;
}

function updateFavoriteButtons(questionId, favorite, total) {
  $$(".favorite-toggle").filter((button) => button.dataset.questionId === questionId).forEach((button) => {
    button.dataset.favorite = String(favorite);
    button.setAttribute("aria-pressed", String(favorite));
    button.classList.toggle("active", favorite);
    button.textContent = favorite ? "已收藏 · 移除" : "收藏 / 需重做";
  });
  $("#nav-favorite-count").textContent = total;
}

async function toggleFavorite(button) {
  const questionId = button.dataset.questionId;
  const favorite = button.dataset.favorite !== "true";
  button.disabled = true;
  try {
    const result = await api("/api/favorites/toggle", {
      method: "POST", body: JSON.stringify({ question_id: questionId, favorite }),
    });
    const mockItem = state.mock?.items?.find((item) => item.id === questionId);
    if (mockItem) mockItem.is_favorite = favorite;
    const wrongItem = state.wrongQuestions.find((item) => item.question_id === questionId);
    if (wrongItem) wrongItem.is_favorite = favorite;
    const favoriteItem = state.favorites.find((item) => item.id === questionId);
    if (favoriteItem) favoriteItem.is_favorite = favorite;
    updateFavoriteButtons(questionId, favorite, result.total);
    if ($("#page-favorites").classList.contains("active")) await loadFavorites();
    toast(favorite ? "已加入收藏 / 需重做；不会改变错题统计" : "已移出收藏");
  } catch (error) {
    toast(error.message, true);
  } finally {
    if (button.isConnected) button.disabled = false;
  }
}

function bindFavoriteButtons(scope = document) {
  scope.querySelectorAll(".favorite-toggle").forEach((button) => button.addEventListener("click", () => toggleFavorite(button)));
}

function showFatal(message) {
  const element = $("#fatal-error");
  element.textContent = message;
  element.classList.remove("hidden");
}

function showPage(name) {
  $$(".page").forEach((page) => page.classList.toggle("active", page.id === `page-${name}`));
  $$(".nav-button").forEach((button) => button.classList.toggle("active", button.dataset.page === name));
  if (name === "dashboard") loadDashboard();
  if (name === "review") loadReviews();
  if (name === "wrong") loadWrongQuestions();
  if (name === "favorites") loadFavorites();
  if (name === "library") {
    loadSources();
    loadQuestions();
  }
  if (name === "mock") restoreMock();
}

async function loadDashboard() {
  try {
    const data = await api("/api/dashboard");
    state.dashboard = data;
    renderDashboard();
  } catch (error) {
    toast(error.message, true);
  }
}

async function loadMockExamNames(preferred = "") {
  const serial = ++state.mockExamNameRequest;
  const type = $("#mock-exam-type").value;
  const label = $("#mock-exam-name-label");
  const select = $("#mock-exam-name");
  label.classList.toggle("hidden", type !== "other");
  if (type !== "other") {
    select.innerHTML = '<option value="">全部其他考试</option>';
    return;
  }
  const previous = preferred || select.value;
  select.disabled = true;
  try {
    const result = await api(`/api/exam-names?exam_type=${encodeURIComponent(type)}`);
    if (serial !== state.mockExamNameRequest) return;
    const options = ['<option value="">全部其他考试</option>', ...result.names.map((name) => `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`)];
    select.innerHTML = options.join("");
    select.value = result.names.includes(previous) ? previous : "";
  } catch (error) {
    if (serial === state.mockExamNameRequest) toast(`具体考试名称加载失败：${error.message}`, true);
  } finally {
    if (serial === state.mockExamNameRequest) select.disabled = false;
  }
}

function renderDashboard() {
  const { progress, diagnosis, due, profile, date } = state.dashboard;
  $("#current-date").textContent = new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric", weekday: "long" }).format(new Date(`${date}T00:00:00`));
  const exam = profile.exam_name || EXAM_TYPES[profile.exam_type] || profile.exam_type;
  const stage = ({ foundation: "基础阶段", practice: "强化练习", sprint: "冲刺阶段" })[profile.stage] || profile.stage;
  $("#profile-summary").textContent = `${exam}${profile.region ? ` · ${profile.region}` : ""}${profile.target_year ? ` · 目标 ${profile.target_year}` : ""}${profile.syllabus_version ? ` · 考纲 ${profile.syllabus_version}` : ""} · ${stage} · 每日 ${profile.daily_minutes} 分钟`;
  $("#mock-exam-type").value = profile.exam_type;
  loadMockExamNames(profile.exam_type === "other" ? profile.exam_name : "");
  $("#stat-mocks").textContent = progress.finished_mocks;
  $("#stat-accuracy").textContent = percent(progress.accuracy);
  $("#stat-duration").textContent = seconds(progress.average_duration_seconds);
  $("#stat-due").textContent = progress.due_reviews;
  $("#nav-due-count").textContent = progress.due_reviews;

  state.actionGroups = progress.action_groups || [];
  renderActionGroups();

  $("#weakness-list").classList.remove("loading-block");
  const weaknesses = diagnosis.top_weaknesses;
  $("#weakness-list").innerHTML = weaknesses.length ? weaknesses.map((item) => `
    <div class="weakness-item"><div class="weakness-title"><strong>${escapeHtml(taxonomyName(item.taxonomy_id))}</strong><span>优先级 ${escapeHtml(item.priority_score)}</span></div><div class="weakness-meta">${item.attempts} 次作答 · 正确率 ${percent(item.accuracy)} · 重复错误 ${item.repeat_wrong_events} 次 · 超时率 ${percent(item.timeout_rate)}<br>${escapeHtml(item.suggested_action)}</div></div>`).join("") : `
    <div class="empty-state"><strong>暂无可判定的持续薄弱点</strong>样本不足时不会武断判弱。完成更多不同题目的作答后，这里会显示正确率、重复错误、超时和趋势证据。</div>`;

  $("#recent-mocks").innerHTML = progress.mocks.length ? [...progress.mocks].reverse().map((mock) => `
    <tr><td>${escapeHtml(mock.title)}</td><td>${escapeHtml(formatDate(mock.finished_at))}</td><td>${mock.correct_count} / ${mock.scored_count}</td><td>${mock.score === null ? "未判分" : mock.score}</td></tr>`).join("") : `
    <tr><td colspan="4">还没有模考记录，第一场练习可以从 2～5 题开始。</td></tr>`;
  $("#review-total").textContent = due.total;
}

function renderActionGroups() {
  const container = $("#task-list");
  container.classList.remove("loading-block");
  const groups = state.actionGroups;
  const visible = state.showAllActions ? groups : groups.slice(0, 3);
  const typeNames = { retake: "错题重做", retest: "阶段再测", knowledge: "知识复习", practice: "针对练习", new_priority: "智能抽题" };
  container.innerHTML = visible.length ? visible.map((group) => {
    const index = groups.indexOf(group);
    const meta = group.task_type === "new_priority" ? `当前新题 ${group.unseen_count} 道 · 不足时可补充复习题` : `${typeNames[group.task_type] || "练习"} · ${group.count} 题${group.parts > 1 ? ` · 第 ${group.part}/${group.parts} 批` : ""}${group.unavailable_count ? ` · 原题已删除 ${group.unavailable_count} 道` : ""}`;
    const canStart = group.count > 0 && group.startable !== false;
    return `<div class="task-item"><span class="task-date">${escapeHtml(group.task_date.slice(5))}</span><div class="task-content"><strong>${escapeHtml(group.title)}</strong><span>${escapeHtml(meta)}</span></div><div class="task-actions">${canStart ? `<button class="task-start secondary-button small" type="button" data-action-index="${index}">开始练习</button>` : ""}${(group.unavailable_task_ids || []).length ? `<button class="task-convert secondary-button small" type="button" data-task-action="convert" data-action-index="${index}">转为同类</button>` : ""}${group.task_ids.length ? `<button class="task-edit text-button" type="button" data-task-action="edit" data-action-index="${index}">编辑</button><button class="task-delete text-button" type="button" data-task-action="delete" data-action-index="${index}">删除</button>` : ""}</div></div>`;
  }).join("") : '<div class="empty-state"><strong>当前没有可练习内容</strong>导入题库后，这里会按知识点显示错题和新题练习。</div>';
  if (groups.length > 3) {
    container.insertAdjacentHTML("beforeend", `<button id="toggle-actions" class="text-button task-toggle" type="button">${state.showAllActions ? "收起任务" : `展开其余 ${groups.length - 3} 组`}</button>`);
    $("#toggle-actions").addEventListener("click", () => {
      state.showAllActions = !state.showAllActions;
      renderActionGroups();
    });
  }
  $$("#task-list .task-start").forEach((button) => button.addEventListener("click", () => startActionGroup(Number(button.dataset.actionIndex))));
  $$("#task-list [data-task-action]").forEach((button) => button.addEventListener("click", () => openTaskManagement(state.actionGroups[Number(button.dataset.actionIndex)], button.dataset.taskAction)));
}

function openTaskManagement(group, mode) {
  state.taskManagement = { group, mode };
  const container = $("#task-management");
  const isEdit = mode === "edit";
  const isConvert = mode === "convert";
  const title = isEdit ? "编辑待办" : (isConvert ? "将失效原题转为同类练习" : "删除待办");
  const description = isEdit ? "只修改待办标题和日期，不改变题目、模考或作答记录。" : (isConvert ? `将解除 ${group.unavailable_task_ids.length} 项失效原题关联，保留知识点和日期，改用 smart 同类练习。` : `将删除 ${group.task_ids.length} 项待办，仅移除接下来要做，不删除模考、作答和错题历史。`);
  container.innerHTML = `<form id="task-management-form"><div class="task-management-heading"><strong>${title}</strong><button id="close-task-management" class="text-button" type="button">取消</button></div><p>${escapeHtml(description)}</p>${isEdit || isConvert ? `<label>任务标题<input id="manage-task-title" maxlength="200" value="${escapeHtml(group.title)}" required></label>` : ""}${isEdit ? `<label>计划日期<input id="manage-task-date" type="date" value="${escapeHtml(group.task_date)}" required></label>` : ""}${!isEdit ? '<label class="checkbox-label manage-consent"><input id="manage-confirm" type="checkbox">我已核对影响范围，确认执行</label>' : ""}<div class="task-management-actions"><button id="execute-task-management" class="${mode === "delete" ? "danger-button solid" : "primary-button"}" type="submit" ${!isEdit ? "disabled" : ""}>${isEdit ? "保存修改" : (isConvert ? "确认转换" : "确认删除")}</button></div></form>`;
  container.classList.remove("hidden");
  $("#close-task-management").addEventListener("click", closeTaskManagement);
  $("#task-management-form").addEventListener("submit", executeTaskManagement);
  if (!isEdit) $("#manage-confirm").addEventListener("change", (event) => { $("#execute-task-management").disabled = !event.target.checked; });
  container.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function closeTaskManagement() {
  state.taskManagement = null;
  $("#task-management").classList.add("hidden");
}

async function executeTaskManagement(event) {
  event.preventDefault();
  const current = state.taskManagement;
  if (!current) return;
  const { group, mode } = current;
  const button = $("#execute-task-management");
  button.disabled = true;
  const payload = { task_ids: mode === "convert" ? group.unavailable_task_ids : group.task_ids, confirmed: true };
  if (mode !== "delete") payload.title = $("#manage-task-title").value.trim();
  if (mode === "edit") payload.task_date = $("#manage-task-date").value;
  try {
    const result = await api(`/api/study-tasks/${mode}`, { method: "POST", body: JSON.stringify(payload) });
    closeTaskManagement();
    await loadDashboard();
    toast(mode === "delete" ? `已移除 ${result.deleted} 项待办` : (mode === "convert" ? `已转换 ${result.converted} 项待办` : "待办已更新"));
  } catch (error) {
    toast(error.message, true);
    button.disabled = false;
  }
}

async function startActionGroup(index) {
  const group = state.actionGroups[index];
  if (!group || !group.count) return;
  if (group.startable === false) {
    toast("原题已删除，请先删除待办或转为同类练习", true);
    return;
  }
  const button = $(`#task-list [data-action-index="${index}"]`);
  button.disabled = true;
  button.textContent = "正在组卷…";
  try {
    const payload = {
      title: group.title, count: group.count,
      time_limit_seconds: Math.max(300, group.count * 90),
      selection_strategy: group.selection_strategy || "smart",
      avoid_recent: group.avoid_recent ?? 3,
      allow_repeat: group.allow_repeat ?? true,
      study_task_ids: group.task_ids,
    };
    if (group.question_ids.length) payload.question_ids = group.question_ids;
    if (group.taxonomy_id && group.task_type !== "retest") payload.taxonomy_id = group.taxonomy_id;
    if (group.exam_type) payload.exam_type = group.exam_type;
    if (group.exam_name) payload.exam_name = group.exam_name;
    if (group.retest_of) payload.retest_of = group.retest_of;
    if (group.task_type === "retake") payload.exclude_hidden_wrong = true;
    const mock = await api("/api/mocks", { method: "POST", body: JSON.stringify(payload) });
    activateMock(mock);
    showPage("mock");
    if (mock.warnings.length) toast(mock.warnings.join("；"));
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "开始练习";
  }
}

async function loadTaxonomy() {
  const data = await api("/api/taxonomy");
  state.taxonomy = data.taxonomy;
  const options = '<option value="">全部知识点</option>' + state.taxonomy.filter((item) => item.id.startsWith("xingce")).map((item) => `
    <option value="${escapeHtml(item.id)}">${escapeHtml(item.module)} · ${escapeHtml(item.name)}</option>`).join("");
  $("#mock-taxonomy").innerHTML = options;
  $("#library-taxonomy").innerHTML = options;
  $("#wrong-taxonomy").innerHTML = options;
}

async function startMock(event) {
  event.preventDefault();
  $("#mock-error").classList.add("hidden");
  const button = $("#start-mock-button");
  button.disabled = true;
  button.textContent = "正在保存试卷快照…";
  try {
    const taxonomy = $("#mock-taxonomy").value;
    const payload = {
      title: $("#mock-name").value.trim() || "行测专项练习",
      exam_type: $("#mock-exam-type").value,
      count: Number($("#mock-count").value),
      time_limit_seconds: Number($("#mock-minutes").value) * 60,
      selection_strategy: $("#mock-strategy").value,
      avoid_recent: Number($("#mock-avoid-recent").value),
      allow_repeat: $("#mock-allow-repeat").checked,
    };
    if (taxonomy) payload.taxonomy_id = taxonomy;
    if (payload.exam_type === "other" && $("#mock-exam-name").value) payload.exam_name = $("#mock-exam-name").value;
    const mock = await api("/api/mocks", { method: "POST", body: JSON.stringify(payload) });
    activateMock(mock);
    showPage("mock");
    if (mock.warnings.length) toast(mock.warnings.join("；"));
  } catch (error) {
    $("#mock-error").textContent = error.message;
    $("#mock-error").classList.remove("hidden");
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "开始模考";
  }
}

function activateMock(mock) {
  state.mock = mock;
  state.mockIndex = 0;
  state.answers = {};
  state.answerSaveChains = new Map();
  state.navigationPending = false;
  state.finishingMock = false;
  state.durations = {};
  state.confidence = {};
  state.marked = {};
  for (const item of mock.items) {
    if (item.attempt) {
      state.answers[item.id] = item.attempt.answer || [];
      state.durations[item.id] = item.attempt.duration_seconds || 0;
      state.confidence[item.id] = item.attempt.confidence || "";
      state.marked[item.id] = Boolean(item.attempt.marked);
    }
  }
  localStorage.setItem("gk-coach-active-mock", mock.mock_id);
  $("#mock-setup").classList.add("hidden");
  $("#mock-results").classList.add("hidden");
  $("#mock-active").classList.remove("hidden");
  $("#finish-mock").disabled = false;
  $("#finish-confirm").classList.add("hidden");
  state.questionStarted = Date.now();
  renderMock();
  startTimer();
}

async function restoreMock() {
  if (state.mock) {
    if (state.mock.status === "active") renderMock();
    return;
  }
  const identifier = localStorage.getItem("gk-coach-active-mock");
  if (!identifier) return;
  try {
    const mock = await api(`/api/mocks/${identifier}`);
    if (mock.status === "active") activateMock(mock);
    else {
      state.mock = mock;
      showResults(mock);
    }
  } catch (error) {
    localStorage.removeItem("gk-coach-active-mock");
    toast(error.message, true);
  }
}

function currentItem() {
  return state.mock?.items[state.mockIndex];
}

function currentDuration(identifier) {
  return (state.durations[identifier] || 0) + Math.floor((Date.now() - state.questionStarted) / 1000);
}

function renderConfidenceSelection(value) {
  const selected = Number(value) || 0;
  $$("#answer-confidence [data-confidence]").forEach((button) => {
    const active = Number(button.dataset.confidence) === selected;
    button.classList.toggle("selected", active);
    button.setAttribute("aria-pressed", String(active));
  });
}

function renderMock() {
  if (!state.mock || state.mock.status !== "active") return;
  const item = currentItem();
  if (!item) return;
  $("#active-mock-title").textContent = state.mock.title;
  $("#question-progress").textContent = `第 ${state.mockIndex + 1} / ${state.mock.items.length} 题`;
  $("#mock-progress-bar").style.width = `${((state.mockIndex + 1) / state.mock.items.length) * 100}%`;
  $("#question-origin").textContent = originName(item.origin);
  $("#question-answer-type").textContent = answerStatus(item.answer_status);
  const primary = item.taxonomy.find((tag) => tag.is_primary) || item.taxonomy[0];
  $("#question-taxonomy").textContent = taxonomyName(primary?.taxonomy_id);
  $("#question-stem").textContent = item.stem;
  const material = $("#question-material");
  material.textContent = item.material || "";
  material.classList.toggle("hidden", !item.material);
  $("#question-material-assets").innerHTML = renderAssets(item.assets || [], "material");
  $("#question-assets").innerHTML = renderAssets(item.assets || [], "stem");
  const selected = state.answers[item.id] || [];
  $("#question-options").innerHTML = item.options.map((option) => `
    <button type="button" class="option-button ${selected.includes(option.key) ? "selected" : ""}" data-option="${escapeHtml(option.key)}"><span class="option-letter">${escapeHtml(option.key)}</span><span class="option-content"><span class="option-text">${escapeHtml(option.text || "")}</span>${renderAssets(option.assets || [])}</span></button>`).join("");
  $$("#question-options .option-button").forEach((button) => {
    button.addEventListener("click", () => selectOption(button.dataset.option));
  });
  renderConfidenceSelection(state.confidence[item.id]);
  $("#answer-marked").checked = Boolean(state.marked[item.id]);
  $("#previous-question").disabled = state.mockIndex === 0;
  $("#next-question").textContent = state.mockIndex === state.mock.items.length - 1 ? "保存作答" : "保存并下一题";
  $("#save-status").textContent = "作答会自动保存";
  hydrateAssets();
}

function syncMockControls() {
  const transitioning = state.navigationPending || state.finishingMock;
  $("#previous-question").disabled = transitioning || state.mockIndex === 0;
  $("#next-question").disabled = transitioning;
  $("#finish-mock").disabled = transitioning;
  $$("#question-options .option-button, #answer-confidence [data-confidence]").forEach((button) => { button.disabled = transitioning; });
  $("#answer-marked").disabled = transitioning;
}

async function selectOption(key) {
  if (state.navigationPending || state.finishingMock) return;
  const item = currentItem();
  const selected = new Set(state.answers[item.id] || []);
  if (item.question_type === "multiple") {
    if (selected.has(key)) selected.delete(key);
    else selected.add(key);
  } else {
    selected.clear();
    selected.add(key);
  }
  state.answers[item.id] = [...selected].sort();
  renderMock();
  await saveCurrentAnswer();
}

async function saveCurrentAnswer() {
  const item = currentItem();
  const mockId = state.mock?.mock_id;
  if (!item || !mockId) return false;
  const questionId = item.id;
  const duration = currentDuration(questionId);
  const payload = {
    question_id: questionId,
    answer: [...(state.answers[questionId] || [])],
    duration_seconds: duration,
    confidence: state.confidence[questionId] || null,
    marked: Boolean(state.marked[questionId]),
  };
  const previous = state.answerSaveChains.get(questionId) || Promise.resolve();
  const operation = previous.then(async () => {
    try {
      await api(`/api/mocks/${mockId}/answers`, { method: "POST", body: JSON.stringify(payload) });
      if (state.mock?.mock_id === mockId) {
        state.durations[questionId] = Math.max(state.durations[questionId] || 0, duration);
      }
      if (state.mock?.mock_id === mockId && currentItem()?.id === questionId) {
        state.questionStarted = Date.now();
        $("#save-status").textContent = "已保存到本地";
      }
      return true;
    } catch (error) {
      if (state.mock?.mock_id === mockId && currentItem()?.id === questionId) {
        $("#save-status").textContent = "保存失败，请重试";
      }
      toast(error.message, true);
      return false;
    }
  });
  state.answerSaveChains.set(questionId, operation);
  return operation;
}

async function moveQuestion(delta) {
  if (state.navigationPending || state.finishingMock) return;
  state.navigationPending = true;
  syncMockControls();
  try {
    if (delta > 0 && !(await saveCurrentAnswer())) return;
    const next = state.mockIndex + delta;
    if (next < 0 || next >= state.mock.items.length) {
      if (delta > 0) toast("已经是最后一题，确认后可以交卷");
      return;
    }
    state.mockIndex = next;
    state.questionStarted = Date.now();
    renderMock();
  } finally {
    state.navigationPending = false;
    syncMockControls();
  }
}

function startTimer() {
  clearInterval(state.timer);
  if (!state.mock || state.mock.status !== "active") return;
  state.finishRetryAfter = 0;
  state.finishRetryCount = 0;
  const expiry = new Date(state.mock.expires_at).getTime();
  const update = async () => {
    if (!state.mock || state.mock.status !== "active") {
      clearInterval(state.timer);
      return;
    }
    const remaining = Math.max(0, Math.floor((expiry - Date.now()) / 1000));
    const minutes = Math.floor(remaining / 60).toString().padStart(2, "0");
    const secondsPart = (remaining % 60).toString().padStart(2, "0");
    $("#mock-timer").textContent = `${minutes}:${secondsPart}`;
    $("#mock-timer").classList.toggle("warning", remaining <= 60);
    if (remaining <= 0 && !state.finishingMock && state.finishRetryCount < 3 && Date.now() >= state.finishRetryAfter) {
      await finishMock(false, true);
    }
  };
  state.timer = setInterval(update, 1000);
  void update();
}

function armFinish() {
  if (!state.mock || state.mock.status !== "active") return;
  $("#finish-mock").disabled = true;
  $("#finish-confirm").classList.remove("hidden");
  $("#confirm-finish").focus();
}

function cancelFinish() {
  $("#finish-mock").disabled = false;
  $("#finish-confirm").classList.add("hidden");
}

async function finishMock(abandoned = false, automatic = false) {
  if (!state.mock || state.mock.status !== "active" || state.finishingMock) return;
  state.finishingMock = true;
  if (!automatic) state.finishRetryCount = 0;
  state.finishRetryAfter = 0;
  cancelFinish();
  syncMockControls();
  try {
    if (!(await saveCurrentAnswer())) throw new Error("当前作答尚未保存");
    const result = await api(`/api/mocks/${state.mock.mock_id}/finish`, { method: "POST", body: JSON.stringify({ abandoned }) });
    clearInterval(state.timer);
    localStorage.removeItem("gk-coach-active-mock");
    state.mock = result;
    state.finishRetryAfter = 0;
    state.finishRetryCount = 0;
    showResults(result);
    if (result.completed_study_tasks) toast(`交卷完成，已更新 ${result.completed_study_tasks} 项学习任务`);
  } catch (error) {
    if (automatic) {
      state.finishRetryCount += 1;
      if (state.finishRetryCount >= 3) {
        state.finishRetryAfter = Number.POSITIVE_INFINITY;
        toast(`自动交卷连续失败 3 次，已停止自动重试：${error.message}；请检查本地服务后手动交卷`, true);
      } else {
        const delay = 5000 * (2 ** (state.finishRetryCount - 1));
        state.finishRetryAfter = Date.now() + delay;
        toast(`交卷未完成：${error.message}；将在 ${delay / 1000} 秒后进行第 ${state.finishRetryCount + 1} 次自动尝试`, true);
      }
    } else {
      state.finishRetryAfter = Date.now() + 5000;
      toast(`交卷未完成：${error.message}；可手动重试`, true);
    }
  } finally {
    state.finishingMock = false;
    syncMockControls();
  }
}

function showResults(mock) {
  $("#mock-setup").classList.add("hidden");
  $("#mock-active").classList.add("hidden");
  $("#mock-results").classList.remove("hidden");
  $("#result-score").textContent = mock.score === null ? "—" : mock.score;
  const selection = mock.selection || mock.filters?.selection;
  const selectionNote = selection?.strategy === "smart" ? `；新题 ${selection.selected_unseen} · 已做题 ${selection.selected_repeated}（其中错题复习 ${selection.selected_review}）` : (selection?.strategy === "random" ? "；完全随机抽题" : "");
  $("#result-summary").textContent = `答对 ${mock.correct_count} 题，共 ${mock.scored_count} 道可判分题；试卷包含 ${mock.items.length} 题${selectionNote}`;
  const lowConfidenceCorrect = mock.items.filter((item) => item.attempt?.is_correct === true && Number(item.attempt.confidence) > 0 && Number(item.attempt.confidence) <= 2).length;
  $("#result-confidence-summary").textContent = lowConfidenceCorrect
    ? `${lowConfidenceCorrect} 道低信心答对：建议收藏后重做，不会自动计入错题。`
    : "逐题结果已展示作答信心与疑问标记，可按需收藏重做。";
  const modules = Object.entries(mock.module_performance || {});
  $("#result-modules").innerHTML = modules.length ? modules.map(([identifier, item]) => `
    <div class="module-row"><strong>${escapeHtml(taxonomyName(identifier))}</strong><span>${item.correct}/${item.answered} · ${percent(item.accuracy)} · ${seconds(item.average_duration_seconds)}</span></div>`).join("") : '<div class="empty-state">没有足够的模块判分数据</div>';
  $("#result-items").innerHTML = mock.items.map((item, index) => {
    const attempt = item.attempt || {};
    const reference = item.reference_answer || {};
    const correctness = attempt.is_correct === true ? "回答正确" : attempt.is_correct === false ? "回答错误" : "未判分";
    const answer = (attempt.answer || []).join("、") || "未作答";
    const expected = (reference.answer || []).join("、") || "未核实";
    const explanation = reference.explanation || "暂无解析。可回到题目来源核对，或由 AI 明确标注后辅助分析。";
    const lowConfidence = attempt.is_correct === true && Number(attempt.confidence) > 0 && Number(attempt.confidence) <= 2;
    return `<article class="result-item panel"><div class="result-item-heading"><span class="badge">第 ${index + 1} 题 · ${escapeHtml(originName(item.origin))}</span>${favoriteButton(item)}</div><h4>${escapeHtml(item.stem)}</h4>${renderAssets(item.assets || [])}${renderStaticOptions(item.options || [])}<div class="result-answer-grid"><div class="answer-box ${attempt.is_correct === true ? "correct" : attempt.is_correct === false ? "wrong" : ""}"><span>你的作答 · ${escapeHtml(attempt.status || "未作答")} · ${escapeHtml(correctness)}</span>${escapeHtml(answer)}</div><div class="answer-box"><span>参考答案 · ${escapeHtml(reference.answer_type || "unknown")}</span>${escapeHtml(expected)}</div></div>${attemptFeedback(attempt)}${lowConfidence ? '<p class="confidence-warning">低信心答对不代表已经掌握，建议收藏后重做。</p>' : ""}<div class="explanation">${escapeHtml(explanation)}</div>${renderAssets(reference.assets || [], "explanation")}${renderAllAnswerVersions(item, reference)}</article>`;
  }).join("");
  bindFavoriteButtons($("#result-items"));
  hydrateAssets();
  state.dashboard = null;
}

async function loadReviews() {
  try {
    const data = await api("/api/reviews?limit=100");
    state.reviews = data.reviews;
    renderReviews();
  } catch (error) {
    toast(error.message, true);
  }
}

function renderReviews() {
  $("#review-total").textContent = state.reviews.length;
  $("#nav-due-count").textContent = state.reviews.length;
  $("#review-list").classList.remove("loading-block");
  $("#review-list").innerHTML = state.reviews.length ? state.reviews.map((review) => {
    const card = review.card;
    return `<article class="review-card panel"><div class="question-meta"><span class="badge">${escapeHtml(review.state)}</span><span class="question-taxonomy">原计划 ${escapeHtml(review.due_date)} · 连续 ${review.repetitions} 次</span></div><h3>${escapeHtml(card.concept)}</h3><p class="review-content">${escapeHtml(card.content)}</p>${card.pitfalls ? `<div class="review-pitfall">易错点：${escapeHtml(card.pitfalls)}</div>` : ""}<div class="review-source">来源：${escapeHtml(card.source_name)} · ${escapeHtml(card.source_ref)} · ${escapeHtml(card.license)}</div><div class="rating-row">${[["forgot", "忘记", "重新学习"], ["hard", "困难", "较短间隔"], ["good", "一般", "正常推进"], ["easy", "容易", "拉长间隔"]].map(([rating, label, note]) => `<button class="rating-button" type="button" data-card="${escapeHtml(card.id)}" data-rating="${rating}">${label}<small>${note}</small></button>`).join("")}</div></article>`;
  }).join("") : '<div class="empty-state"><strong>当前没有到期卡片</strong>可以从知识包导入卡片，或在对话中让助手把错题和时政整理成知识卡片。</div>';
  $$("#review-list .rating-button").forEach((button) => button.addEventListener("click", () => submitReview(button)));
}

async function submitReview(button) {
  button.disabled = true;
  try {
    const result = await api(`/api/reviews/${button.dataset.card}`, { method: "POST", body: JSON.stringify({ rating: button.dataset.rating, date: localDate() }) });
    toast(`已记录，下次复习：${result.schedule.due_date}`);
    await loadReviews();
    state.dashboard = null;
  } catch (error) {
    toast(error.message, true);
    button.disabled = false;
  }
}

async function loadWrongQuestions(event) {
  event?.preventDefault();
  const serial = ++state.wrongQuestionsRequestSerial;
  const parameters = new URLSearchParams({
    days: $("#wrong-days").value,
    taxonomy_id: $("#wrong-taxonomy").value,
    repeat_only: String($("#wrong-repeat").checked),
    include_hidden: String($("#wrong-show-hidden").checked),
    limit: "100",
  });
  try {
    const data = await api(`/api/wrong-questions?${parameters}`);
    if (serial !== state.wrongQuestionsRequestSerial) return;
    state.wrongQuestions = data.questions;
    state.wrongHiddenTotal = data.hidden_total;
    state.wrongSelected.clear();
    renderWrongQuestions();
    $("#wrong-total").textContent = data.total ? `共 ${data.total} 道历史错题，当前显示 ${data.returned} 道${!$("#wrong-show-hidden").checked && data.hidden_total ? ` · 已隐藏 ${data.hidden_total} 道` : ""}` : ($("#wrong-show-hidden").checked || !data.hidden_total ? "当前范围没有历史错题" : "当前范围没有可见错题 · 可勾选显示已隐藏");
  } catch (error) {
    if (serial === state.wrongQuestionsRequestSerial) toast(error.message, true);
  }
}

function updateWrongSelection() {
  $("#wrong-selected-count").textContent = `已选 ${state.wrongSelected.size} 题`;
  $("#create-wrong-task").disabled = state.wrongSelected.size === 0;
  const hiddenCount = state.wrongQuestions.filter((question) => question.is_hidden && state.wrongSelected.has(question.question_id)).length;
  const hiddenNotice = $("#wrong-hidden-selection");
  hiddenNotice.classList.toggle("hidden", hiddenCount === 0);
  hiddenNotice.textContent = hiddenCount ? `已明确选择 ${hiddenCount} 道隐藏错题；生成任务时将一并包含这些题` : "";
  const allSelected = state.wrongQuestions.length > 0 && state.wrongQuestions.every((question) => state.wrongSelected.has(question.question_id));
  $("#wrong-select-all").textContent = allSelected ? "取消全部选择" : "选择当前全部";
}

function renderWrongQuestions() {
  $("#wrong-list").classList.remove("loading-block");
  $("#wrong-list").innerHTML = state.wrongQuestions.length ? state.wrongQuestions.map((question) => {
    const primary = question.taxonomy.find((tag) => tag.is_primary) || question.taxonomy[0];
    const latest = ({ correct: "最近已答对", wrong: "最近仍答错" })[question.latest_result] || "最近未判分";
    return `<article class="wrong-question panel"><label class="wrong-select"><input type="checkbox" data-question-id="${escapeHtml(question.question_id)}" ${state.wrongSelected.has(question.question_id) ? "checked" : ""}><span>选择分析</span></label><div class="wrong-question-body"><div class="question-meta">${question.is_hidden ? '<span class="badge archived-badge">已隐藏</span>' : ""}<span class="badge">${escapeHtml(originName(question.origin))}</span><span class="badge muted">${question.wrong_attempts > 1 ? `重复错误 ${question.wrong_attempts} 次` : "错误 1 次"}</span><span class="question-taxonomy">${escapeHtml(taxonomyName(primary?.taxonomy_id))}</span></div><h3>${escapeHtml(question.stem)}</h3>${renderAssets(question.assets || [])}${renderStaticOptions(question.options || [])}<div class="wrong-evidence"><span>最近错误：你的作答 <strong>${escapeHtml(question.last_wrong_answer.join("、") || "未作答")}</strong></span><span>参考答案 <strong>${escapeHtml(question.reference_answer.join("、") || "未核实")}</strong> · ${escapeHtml(question.reference_answer_type)}</span></div><div class="wrong-history-meta"><span class="${question.latest_result === "correct" ? "recovered" : ""}">${latest}</span><span>最近错误信心 ${escapeHtml(confidenceName(question.last_wrong_confidence))}${question.last_wrong_marked ? " · 已标记疑问" : ""}</span><span>范围内答对 ${question.correct_attempts} 次 / 判分 ${question.scored_attempts} 次</span><span>${escapeHtml(formatDate(question.last_wrong_at))} · ${escapeHtml(question.last_mock_title)}</span></div><div class="question-management">${favoriteButton(question, "question_id")}<button class="wrong-visibility secondary-button small" type="button" data-question-id="${escapeHtml(question.question_id)}" data-hidden="${question.is_hidden}">${question.is_hidden ? "恢复显示" : "隐藏错题"}</button></div></div></article>`;
  }).join("") : `<div class="empty-state"><strong>${state.wrongHiddenTotal && !$("#wrong-show-hidden").checked ? "可见错题已隐藏" : "没有符合条件的历史错题"}</strong>${state.wrongHiddenTotal && !$("#wrong-show-hidden").checked ? "勾选“显示已隐藏”可查看或恢复；隐藏不影响普通抽题或成绩，错题重点待办也会隐藏。" : "只有已交卷且明确判错的作答会出现在这里；可以调整时间或知识点范围。"}</div>`;
  $$("#wrong-list input[data-question-id]").forEach((input) => input.addEventListener("change", () => {
    if (input.checked) state.wrongSelected.add(input.dataset.questionId);
    else state.wrongSelected.delete(input.dataset.questionId);
    updateWrongSelection();
  }));
  $("#wrong-select-all").disabled = state.wrongQuestions.length === 0;
  bindFavoriteButtons($("#wrong-list"));
  $$("#wrong-list .wrong-visibility").forEach((button) => button.addEventListener("click", () => setWrongQuestionHidden(button)));
  updateWrongSelection();
  hydrateAssets();
}

async function setWrongQuestionHidden(button) {
  const hidden = button.dataset.hidden !== "true";
  button.disabled = true;
  try {
    await api("/api/wrong-questions/visibility", {
      method: "POST", body: JSON.stringify({ question_id: button.dataset.questionId, hidden }),
    });
    toast(hidden ? "已退出错题重点练习；普通抽题仍允许，成绩不变" : "已恢复到错题列表和错题重点待办");
    await loadWrongQuestions();
  } catch (error) {
    toast(error.message, true);
    if (button.isConnected) button.disabled = false;
  }
}

function toggleAllWrongQuestions() {
  const allSelected = state.wrongQuestions.length > 0 && state.wrongQuestions.every((question) => state.wrongSelected.has(question.question_id));
  const ids = state.wrongQuestions.map((question) => question.question_id);
  state.wrongSelected = allSelected ? new Set() : new Set(ids.slice(0, 50));
  if (!allSelected && ids.length > 50) toast("一次最多分析 50 道题，已选择当前列表的前 50 道");
  renderWrongQuestions();
}

async function createWrongAnalysisTask(event) {
  event.preventDefault();
  if (!state.wrongSelected.size) {
    toast("请先选择至少一道历史错题", true);
    return;
  }
  if (state.wrongSelected.size > 50) {
    toast("一次最多选择 50 道历史错题，请减少选择后再生成任务", true);
    return;
  }
  const button = $("#create-wrong-task");
  button.disabled = true;
  button.textContent = "正在保存历史快照…";
  try {
    const payload = {
      question_ids: [...state.wrongSelected],
      days: Number($("#wrong-days").value),
      repeat_only: $("#wrong-repeat").checked,
      focus: $("#wrong-focus").value,
      user_context: $("#wrong-context").value.trim(),
      confirmed: $("#wrong-confirm").checked,
      include_hidden: state.wrongQuestions.some((question) => question.is_hidden && state.wrongSelected.has(question.question_id)),
    };
    const taxonomy = $("#wrong-taxonomy").value;
    if (taxonomy) payload.taxonomy_id = taxonomy;
    const task = await api("/api/wrong-analysis-tasks", { method: "POST", body: JSON.stringify(payload) });
    state.wrongTask = task;
    $("#wrong-result").classList.add("hidden");
    renderWrongTask(task);
    toast("任务包已生成，请将任务目录交给 Kimi 处理");
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.textContent = "生成分析任务包";
    updateWrongSelection();
  }
}

function renderWrongTask(task) {
  state.wrongTask = task;
  const container = $("#wrong-task-status");
  container.classList.remove("hidden");
  const statusName = ({ pending: "等待 Kimi 处理", in_progress: "Kimi 正在处理", completed: "分析结果已就绪", invalidated: "结果已变化，需重新校验" })[task.status] || task.status;
  container.innerHTML = `<div class="panel-heading"><div><p class="eyebrow">WRONG ANALYSIS TASK</p><h3>${escapeHtml(statusName)}</h3></div><span class="panel-tag">${escapeHtml(task.question_count)} 题 · ${escapeHtml(task.wrong_attempt_count)} 次错误</span></div><div class="wrong-handoff"><p>在 Kimi Code 中发送以下命令，或在消息中调用 <strong>gk-model-handoff</strong> Skill 并传入任务目录：</p>${renderCommandCopy(`/gk-coach:handoff ${task.task_dir}`)}<p>任务包包含私人作答快照，仅在当前会话按你的要求处理。模型不能修改原始记录、判分或复习计划。</p>${taskIntegrityNotice(task)}${task.multimodal_required ? `<p class="vision-note">本任务包含 ${escapeHtml(task.unique_assets)} 张不同图片。请先选择支持图像处理的模型再执行交接；不支持图像输入时，只能明确降级为文本分析。</p>` : ""}<div class="wrong-task-actions"><button id="refresh-wrong-task" class="secondary-button" type="button">刷新任务状态</button>${task.status === "completed" && task.can_use_result === true ? '<button id="view-wrong-result" class="primary-button" type="button">查看分析结果</button>' : ""}</div></div>`;
  $("#refresh-wrong-task").addEventListener("click", refreshWrongTask);
  if (task.status === "completed" && task.can_use_result === true) $("#view-wrong-result").addEventListener("click", viewWrongTaskResult);
}

async function refreshWrongTask() {
  if (!state.wrongTask) return;
  try {
    const task = await api(`/api/model-tasks/${state.wrongTask.id}`);
    renderWrongTask(task);
    if (task.status === "completed" && task.can_use_result === true) toast("分析结果已通过结构与错题覆盖校验，可以查看");
    else toast(`任务状态：${task.status}`);
  } catch (error) {
    toast(error.message, true);
  }
}

async function viewWrongTaskResult() {
  if (!state.wrongTask || state.wrongTask.status !== "completed") return;
  try {
    const result = await api(`/api/model-tasks/${state.wrongTask.id}/result`);
    $("#wrong-result-content").textContent = result.content;
    $("#wrong-result").classList.remove("hidden");
    $("#wrong-result").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    toast(error.message, true);
  }
}

async function refreshFavoriteCount() {
  try {
    const data = await api("/api/favorites?limit=1&include_archived=true");
    state.favoriteTotal = data.total;
    $("#nav-favorite-count").textContent = data.total;
  } catch (error) {
    toast(error.message, true);
  }
}

async function loadFavorites() {
  try {
    const data = await api("/api/favorites?limit=100&include_archived=true");
    state.favorites = data.questions;
    state.favoriteTotal = data.total;
    state.favoriteAvailable = data.available_count;
    renderFavorites();
  } catch (error) {
    toast(error.message, true);
  }
}

function renderFavorites() {
  $("#nav-favorite-count").textContent = state.favoriteTotal;
  $("#favorite-total").textContent = state.favoriteTotal > state.favorites.length ? `共 ${state.favoriteTotal} 道收藏 · 当前显示前 ${state.favorites.length} 道` : `共 ${state.favoriteTotal} 道收藏`;
  $("#favorite-available").textContent = state.favoriteAvailable;
  $("#start-favorite-mock").disabled = state.favoriteAvailable === 0;
  $("#favorite-list").classList.remove("loading-block");
  $("#favorite-list").innerHTML = state.favorites.length ? state.favorites.map((question) => {
    const primary = question.taxonomy.find((tag) => tag.is_primary) || question.taxonomy[0];
    const latest = question.latest_attempt;
    const latestResult = !latest ? "尚未练习" : latest.is_correct === true ? "最近答对" : latest.is_correct === false ? "最近答错" : "最近未判分";
    const lowConfidence = latest?.is_correct === true && Number(latest.confidence) > 0 && Number(latest.confidence) <= 2;
    return `<article class="favorite-question panel"><div class="question-meta">${question.archived_at ? '<span class="badge archived-badge">已删除 · 归档保留</span>' : ""}<span class="badge">${escapeHtml(originName(question.origin))}</span><span class="badge muted">${escapeHtml(answerStatus(question.answer_status))}</span>${lowConfidence ? '<span class="badge confidence-badge">低信心答对</span>' : ""}<span class="question-taxonomy">${escapeHtml(taxonomyName(primary?.taxonomy_id))}</span></div><h3>${escapeHtml(question.stem)}</h3>${renderAssets(question.assets || [])}${renderStaticOptions(question.options || [])}<div class="favorite-latest"><strong>${latestResult}</strong>${latest ? `<span>最近作答 ${escapeHtml((latest.answer || []).join("、") || "未作答")} · 信心 ${escapeHtml(confidenceName(latest.confidence))} · ${escapeHtml(seconds(latest.duration_seconds))}${latest.marked ? " · 已标记疑问" : ""}</span><span>${escapeHtml(formatDate(latest.submitted_at))} · ${escapeHtml(latest.mock_title)}</span>` : "<span>还没有作答记录</span>"}</div><div class="question-source-links">收藏于 ${escapeHtml(formatDate(question.favorite_created_at))}</div><div class="question-management"><button class="favorite-toggle danger-button" type="button" data-question-id="${escapeHtml(question.id)}" data-favorite="true" aria-pressed="true">删除收藏</button>${question.archived_at ? `<button class="favorite-restore secondary-button small" type="button" data-question-id="${escapeHtml(question.id)}">恢复后可练习</button>` : ""}</div></article>`;
  }).join("") : '<div class="empty-state"><strong>还没有收藏题</strong>在交卷结果、错题分析或题库来源中点击“收藏 / 需重做”，即可加入这里。</div>';
  bindFavoriteButtons($("#favorite-list"));
  $$("#favorite-list .favorite-restore").forEach((button) => button.addEventListener("click", async () => {
    await restoreQuestion(button.dataset.questionId);
    await loadFavorites();
  }));
  hydrateAssets();
}

async function startFavoriteMock(event) {
  event.preventDefault();
  if (!state.favoriteAvailable) {
    toast("当前没有可组卷的收藏题", true);
    return;
  }
  const button = $("#start-favorite-mock");
  button.disabled = true;
  try {
    const mock = await api("/api/mocks", {
      method: "POST",
      body: JSON.stringify({
        title: "收藏题练习", favorite_only: true,
        count: Number($("#favorite-mock-count").value),
        time_limit_seconds: Number($("#favorite-mock-minutes").value) * 60,
        selection_strategy: "smart", avoid_recent: 0, allow_repeat: true,
      }),
    });
    activateMock(mock);
    showPage("mock");
    if (mock.warnings.length) toast(mock.warnings.join("；"));
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.textContent = "开始收藏练习";
    button.disabled = state.favoriteAvailable === 0;
  }
}

async function loadSources() {
  const serial = ++state.sourcesRequestSerial;
  try {
    const query = $("#source-search").value.trim();
    const data = await api(`/api/sources?query=${encodeURIComponent(query)}&include_archived=${$("#library-show-archived").checked}`);
    if (serial !== state.sourcesRequestSerial) return;
    state.sources = data.sources;
    renderSources();
  } catch (error) {
    if (serial === state.sourcesRequestSerial) toast(error.message, true);
  }
}

function renderSources() {
  $("#source-total").textContent = `${state.sources.length} 个来源`;
  $("#source-list").classList.remove("loading-block");
  $("#source-list").innerHTML = state.sources.length ? state.sources.map((source) => {
    const counts = $("#library-show-archived").checked ? `当前 ${source.active_question_count} · 已删除 ${source.archived_question_count}` : `${source.question_count} 题 · 真题 ${source.genuine_count} · 模拟 ${source.simulated_count}`;
    return `<div class="source-item ${state.sourceFilter === source.ref ? "active" : ""}"><button class="source-select" type="button" data-source="${escapeHtml(source.ref)}"><strong>${escapeHtml(source.filename)}</strong><small>${escapeHtml(source.name)}${source.folder ? ` · ${escapeHtml(source.folder)}` : ""}</small><small class="source-counts">${counts}</small><small>${escapeHtml(formatDate(source.last_recorded_at))}</small></button>${source.active_question_count ? `<div class="source-actions"><button class="source-edit secondary-button small" type="button" data-source="${escapeHtml(source.ref)}">编辑属性</button><button class="source-delete danger-button" type="button" data-source="${escapeHtml(source.ref)}">删除来源</button></div>` : ""}</div>`;
  }).join("") : '<div class="empty-state"><strong>没有匹配的来源</strong>可以导入题库，或调整来源与删除状态筛选。</div>';
  $$("#source-list .source-select").forEach((button) => button.addEventListener("click", () => {
    state.sourceFilter = button.dataset.source;
    state.questionOffset = 0;
    renderSources();
    renderSourceFilter();
    loadQuestions();
  }));
  $$("#source-list .source-delete").forEach((button) => button.addEventListener("click", () => requestSourceDeletion(button.dataset.source)));
  $$("#source-list .source-edit").forEach((button) => button.addEventListener("click", () => openSourceMetadataEditor(button.dataset.source)));
}

function updateSourceMetadataExamName() {
  const type = $("#source-edit-exam").value;
  $("#source-edit-exam-name-label").classList.toggle("hidden", !type);
  $("#source-edit-exam-name").required = type === "other";
  if (!type) $("#source-edit-exam-name").value = "";
}

function openSourceMetadataEditor(sourceRef) {
  const source = state.sources.find((item) => item.ref === sourceRef);
  if (!source) return;
  state.sourceMetadataRef = sourceRef;
  state.sourceMetadataPreview = null;
  const form = $("#source-metadata-form");
  form.reset();
  $("#source-metadata-target").textContent = `${source.filename} · ${source.active_question_count} 道当前题 · ${source.ref}`;
  $("#source-metadata-preview").classList.add("hidden");
  form.classList.remove("hidden");
  updateSourceMetadataExamName();
}

function closeSourceMetadataEditor() {
  state.sourceMetadataRef = null;
  state.sourceMetadataPreview = null;
  $("#source-metadata-form").classList.add("hidden");
  $("#source-metadata-preview").classList.add("hidden");
}

function sourceMetadataArguments() {
  if (!state.sourceMetadataRef) throw new Error("请先选择要编辑的来源");
  const result = { source_ref: state.sourceMetadataRef };
  if ($("#source-edit-origin").value) result.origin = $("#source-edit-origin").value;
  if ($("#source-edit-exam").value) {
    result.exam_type = $("#source-edit-exam").value;
    const name = $("#source-edit-exam-name").value.trim();
    if (name) result.exam_name = name;
    if (result.exam_type === "other" && !name) throw new Error("选择其他考试类型时必须填写具体考试名称");
  }
  if (!result.origin && !result.exam_type) throw new Error("至少选择一项要修改的属性");
  return result;
}

async function previewSourceMetadata(event) {
  event.preventDefault();
  const button = $("#preview-source-metadata");
  button.disabled = true;
  button.textContent = "正在检查分类冲突…";
  try {
    const preview = await api("/api/sources/metadata/preview", { method: "POST", body: JSON.stringify(sourceMetadataArguments()) });
    state.sourceMetadataPreview = preview;
    renderSourceMetadataPreview(preview);
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "预览批量修改";
  }
}

function renderSourceMetadataPreview(preview) {
  const container = $("#source-metadata-preview");
  container.classList.remove("hidden");
  const conflicts = preview.records.filter((record) => record.status === "conflict");
  const shared = preview.records.filter((record) => record.status === "shared");
  const conflictList = conflicts.length ? `<h4>目标分类冲突</h4><ul class="error-text">${conflicts.slice(0, 20).map((record) => `<li>${escapeHtml(record.stem)}<br>目标：${escapeHtml(record.new_exam_name)}；与题目 ${escapeHtml(record.conflict_with)} 重复</li>`).join("")}</ul>` : "";
  const sharedList = shared.length ? `<details><summary>查看多来源跳过题（前 ${Math.min(shared.length, 10)} 道）</summary><ul>${shared.slice(0, 10).map((record) => `<li>${escapeHtml(record.stem)} · ${record.source_count} 个来源</li>`).join("")}</ul></details>` : "";
  container.innerHTML = `<h4>${preview.can_update ? "可以批量修改" : "暂不能批量修改"}</h4><p>来源共 ${preview.total} 道当前题：将修改 ${preview.counts.update} 道，多来源跳过 ${preview.counts.shared} 道，无需修改 ${preview.counts.unchanged} 道，分类冲突 ${preview.counts.conflict} 道；已删除题跳过 ${preview.archived} 道。</p><p>只更新题库属性，历史试卷快照和原始文件不变。</p>${conflictList}${sharedList}${preview.records_truncated ? `<p>预览明细省略 ${preview.records_truncated} 道，确认令牌仍覆盖整批。</p>` : ""}${preview.can_update ? '<div class="preview-actions"><button id="confirm-source-metadata" class="primary-button" type="button">确认批量修改</button></div>' : ""}`;
  if (preview.can_update) $("#confirm-source-metadata").addEventListener("click", confirmSourceMetadataUpdate);
}

async function confirmSourceMetadataUpdate() {
  const button = $("#confirm-source-metadata");
  button.disabled = true;
  button.textContent = "正在批量更新…";
  try {
    const payload = { ...sourceMetadataArguments(), preview_token: state.sourceMetadataPreview.preview_token, confirmed: true };
    const result = await api("/api/sources/metadata", { method: "POST", body: JSON.stringify(payload) });
    toast(`已更新 ${result.updated} 道题；多来源跳过 ${result.shared_skipped} 道`);
    closeSourceMetadataEditor();
    state.questionOffset = 0;
    await Promise.all([loadSources(), loadQuestions(), loadMockExamNames()]);
  } catch (error) {
    toast(error.message, true);
    button.disabled = false;
    button.textContent = "确认批量修改";
  }
}

function renderSourceFilter() {
  const container = $("#active-source-filter");
  container.classList.toggle("hidden", !state.sourceFilter);
  if (state.sourceFilter) container.querySelector("span").textContent = `来源文件：${state.sourceFilter}`;
}

async function loadQuestions() {
  const serial = ++state.questionsRequestSerial;
  try {
    const parameters = new URLSearchParams({
      query: $("#question-search").value.trim(),
      origin: $("#library-origin").value,
      exam_type: $("#question-exam").value,
      taxonomy_id: $("#library-taxonomy").value,
      source_ref: state.sourceFilter,
      archived_only: String($("#library-show-archived").checked),
      limit: "50",
      offset: String(state.questionOffset),
    });
    const data = await api(`/api/questions?${parameters}`);
    if (serial !== state.questionsRequestSerial) return;
    state.questionTotal = data.total;
    renderQuestions(data.questions);
    $("#question-total").textContent = data.total ? `共 ${data.total} 题 · 第 ${data.offset + 1}–${Math.min(data.offset + data.questions.length, data.total)} 题` : "共 0 题";
    const pageCount = Math.max(1, Math.ceil(data.total / 50));
    $("#question-page-number").max = pageCount;
    $("#question-page-number").value = Math.floor(data.offset / 50) + 1;
    $("#question-page-count").textContent = `/ ${pageCount} 页`;
    $("#questions-prev").disabled = data.offset === 0;
    $("#questions-next").disabled = data.offset + data.questions.length >= data.total;
  } catch (error) {
    if (serial === state.questionsRequestSerial) toast(error.message, true);
  }
}

function renderQuestions(questions) {
  $("#question-list").classList.remove("loading-block");
  $("#question-list").innerHTML = questions.length ? questions.map((question) => {
    const primary = question.taxonomy.find((tag) => tag.is_primary) || question.taxonomy[0];
    return `<article class="library-question panel"><div class="question-meta">${question.archived_at ? '<span class="badge archived-badge">已删除</span>' : ""}<span class="badge">${escapeHtml(originName(question.origin))}</span><span class="badge muted">${escapeHtml(answerStatus(question.answer_status))}</span><span class="question-taxonomy">${escapeHtml(taxonomyName(primary?.taxonomy_id))}</span></div><h3>${escapeHtml(question.stem)}</h3>${renderAssets(question.assets || [])}${renderStaticOptions(question.options || [])}<div class="answer-versions">${question.answers.length ? question.answers.map((answer) => `<div class="answer-version"><strong>${escapeHtml((answer.answer || []).join("、") || "未核实")}</strong> · ${escapeHtml(answer.answer_type)} / ${escapeHtml(answer.version)}${answer.explanation ? `<div>${escapeHtml(answer.explanation)}</div>` : ""}${renderAssets(answer.assets || [], "explanation")}<div class="answer-source">${escapeHtml(answer.source_name)} · ${escapeHtml(answer.source_ref)}${answer.credibility_note ? ` · ${escapeHtml(answer.credibility_note)}` : ""}</div></div>`).join("") : '<div class="answer-version">未核实：当前没有可靠答案记录</div>'}</div><div class="question-source-links">${escapeHtml(examName(question))} · ${escapeHtml(question.year || "年份未知")} · ${escapeHtml(question.region || "地区未知")}<br>${question.sources.map((source) => `${escapeHtml(source.name)}：${escapeHtml(source.ref)}`).join("<br>")}</div><div class="question-management">${favoriteButton(question)}${question.archived_at ? `<button class="question-restore secondary-button small" type="button" data-question-id="${escapeHtml(question.id)}">恢复到当前题库</button>` : `<button class="question-delete danger-button" type="button" data-question-id="${escapeHtml(question.id)}">删除这道题</button>`}</div></article>`;
  }).join("") : '<div class="empty-state"><strong>没有符合条件的题目</strong>可以调整筛选条件，或导入新的本地题库。</div>';
  $$("#question-list .question-delete").forEach((button) => button.addEventListener("click", () => requestQuestionDeletion(button.dataset.questionId)));
  $$("#question-list .question-restore").forEach((button) => button.addEventListener("click", () => restoreQuestion(button.dataset.questionId)));
  bindFavoriteButtons($("#question-list"));
  hydrateAssets();
}

async function requestQuestionDeletion(questionId) {
  try {
    const preview = await api("/api/deletions/questions/preview", { method: "POST", body: JSON.stringify({ question_ids: [questionId] }) });
    renderDeletionPreview(preview);
  } catch (error) {
    toast(error.message, true);
  }
}

async function requestSourceDeletion(sourceRef) {
  try {
    const preview = await api("/api/deletions/sources/preview", { method: "POST", body: JSON.stringify({ source_ref: sourceRef }) });
    renderDeletionPreview(preview);
  } catch (error) {
    toast(error.message, true);
  }
}

function renderDeletionPreview(preview) {
  state.deletionPreview = preview;
  const container = $("#deletion-preview");
  const actionNames = { delete: "物理删除", archive: "归档保留历史", unlink: "仅解除当前来源" };
  container.innerHTML = `<div class="panel-heading"><div><p class="eyebrow">DELETION REVIEW</p><h3>${preview.scope === "source" ? "按来源删除" : "删除目标题目"}</h3></div><button id="cancel-deletion-top" class="text-button" type="button">取消</button></div><div class="deletion-body"><p>${preview.scope === "source" ? `来源：<strong>${escapeHtml(preview.source_ref)}</strong><br>` : ""}共 ${preview.total} 题：物理删除 ${preview.counts.delete} · 归档 ${preview.counts.archive} · 解除来源关联 ${preview.counts.unlink}。</p><div class="deletion-warning">未被试卷、作答、任务、批注、卡片或收藏引用的题目将永久删除；已有历史或关联内容的题目只从当前题库移除，可在“只看已删除”中恢复。原始文件和图片资源不删除。</div><ol class="deletion-list">${preview.records.map((record) => `<li><strong>${escapeHtml(actionNames[record.action])}</strong> · ${escapeHtml(record.stem)}<small>${record.attempts} 次作答 · ${record.mock_items} 次试卷引用 · ${record.private_notes} 条批注 · ${record.card_links} 个卡片关联 · ${record.favorites} 个收藏 · ${record.source_count} 个来源</small></li>`).join("")}</ol>${preview.records_truncated ? `<p>仅展示前 100 题，另有 ${preview.records_truncated} 题未展开；确认操作会覆盖预览总数中的全部题目。</p>` : ""}<label class="checkbox-label deletion-consent"><input id="deletion-confirm" type="checkbox">我已核对影响范围，确认执行此次删除</label><div class="deletion-actions"><button id="cancel-deletion" class="secondary-button" type="button">取消</button><button id="execute-deletion" class="danger-button solid" type="button" disabled>确认删除</button></div></div>`;
  container.classList.remove("hidden");
  const consent = $("#deletion-confirm");
  consent.addEventListener("change", () => { $("#execute-deletion").disabled = !consent.checked; });
  $("#cancel-deletion").addEventListener("click", cancelDeletion);
  $("#cancel-deletion-top").addEventListener("click", cancelDeletion);
  $("#execute-deletion").addEventListener("click", executeDeletion);
  container.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function cancelDeletion() {
  state.deletionPreview = null;
  $("#deletion-preview").classList.add("hidden");
}

async function executeDeletion() {
  const preview = state.deletionPreview;
  if (!preview || !$("#deletion-confirm").checked) return;
  const button = $("#execute-deletion");
  button.disabled = true;
  const isSource = preview.scope === "source";
  const payload = isSource ? { source_ref: preview.source_ref } : { question_ids: preview.records.map((record) => record.question_id) };
  try {
    const result = await api(isSource ? "/api/deletions/sources" : "/api/deletions/questions", {
      method: "POST", body: JSON.stringify({ ...payload, preview_token: preview.preview_token, confirmed: true }),
    });
    toast(`处理完成：物理删除 ${result.counts.delete} · 归档 ${result.counts.archive} · 解除关联 ${result.counts.unlink}`);
    if (isSource && state.sourceFilter === preview.source_ref) state.sourceFilter = "";
    state.questionOffset = 0;
    cancelDeletion();
    await Promise.all([loadSources(), loadQuestions()]);
    state.dashboard = null;
  } catch (error) {
    toast(error.message, true);
    button.disabled = false;
  }
}

async function restoreQuestion(questionId) {
  try {
    await api(`/api/questions/${questionId}/restore`, { method: "POST", body: JSON.stringify({ confirmed: true }) });
    toast("题目已恢复到当前题库");
    state.questionOffset = 0;
    await Promise.all([loadSources(), loadQuestions()]);
  } catch (error) {
    toast(error.message, true);
  }
}

function jumpToQuestionPage(event) {
  event.preventDefault();
  const input = $("#question-page-number");
  const page = Number(input.value);
  const pageCount = Math.max(1, Math.ceil(state.questionTotal / 50));
  if (!Number.isInteger(page) || page < 1 || page > pageCount) {
    toast(`请输入 1–${pageCount} 的页码`, true);
    input.value = Math.floor(state.questionOffset / 50) + 1;
    return;
  }
  state.questionOffset = (page - 1) * 50;
  loadQuestions();
}

async function loadDailyHistory() {
  const serial = ++state.dailyHistoryRequestSerial;
  const container = $("#daily-history-content");
  const practiceType = document.querySelector('input[name="daily-type"]:checked').value;
  const difficulty = document.querySelector('button[data-daily-difficulty][aria-pressed="true"]').dataset.dailyDifficulty;
  const parameters = new URLSearchParams({ practice_type: practiceType, difficulty, limit: "10" });
  try {
    const response = await api(`/api/daily-practice-history?${parameters.toString()}`);
    if (serial !== state.dailyHistoryRequestSerial) return;
    $("#daily-history-count").textContent = `${response.total} 条记录`;
    if (!response.activities.length) {
      container.innerHTML = '<p class="muted-copy">当前类型与难度暂无活动记录，完成任务后会自动建立索引。</p>';
      return;
    }
    container.innerHTML = response.activities.map((item) => `<div class="daily-history-item"><strong>${escapeHtml(item.label)}</strong><span class="daily-history-meta">${escapeHtml(item.difficulty_name)} · ${escapeHtml(String(item.completed_at).slice(0, 10))}</span>${item.focus ? `<p>训练重点：${escapeHtml(item.focus)}</p>` : ""}${item.summary ? `<p>${escapeHtml(item.summary)}</p>` : ""}</div>`).join("");
  } catch (error) {
    if (serial !== state.dailyHistoryRequestSerial) return;
    $("#daily-history-count").textContent = "读取失败";
    container.innerHTML = `<p class="error-text">${escapeHtml(error.message)}</p>`;
  }
}

function handleDailySelectionChange() {
  updateDailyDifficultyHint();
  loadDailyHistory();
}

function updateDailyDifficultyHint() {
  const practiceType = document.querySelector('input[name="daily-type"]:checked').value;
  const difficulty = document.querySelector('button[data-daily-difficulty][aria-pressed="true"]').dataset.dailyDifficulty;
  $("#daily-difficulty-hint").textContent = DAILY_DIFFICULTY_HINTS[practiceType][difficulty];
}

function selectDailyDifficulty(difficulty) {
  if (!DIFFICULTY_NAMES[difficulty]) return;
  $$("button[data-daily-difficulty]").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.dailyDifficulty === difficulty)));
  updateDailyDifficultyHint();
}

async function createDailyPracticeTask(event) {
  event.preventDefault();
  const button = $("#create-daily-task");
  button.disabled = true;
  button.textContent = "正在创建练习任务…";
  try {
    const task = await api("/api/daily-practice-tasks", {
      method: "POST",
      body: JSON.stringify({
        practice_type: document.querySelector('input[name="daily-type"]:checked').value,
        difficulty: document.querySelector('button[data-daily-difficulty][aria-pressed="true"]').dataset.dailyDifficulty,
        minutes: Number($("#daily-minutes").value),
        topic: $("#daily-topic").value.trim(),
        confirmed: true,
      }),
    });
    state.dailyTask = task;
    $("#daily-result").classList.add("hidden");
    renderDailyTask(task);
    toast("练习任务已创建，请在 Kimi 中开始交互");
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "确认并开始练习";
  }
}

function qualityNotice(task) {
  const report = task.quality_report;
  if (!report) return "";
  if (report.status === "no_applicable_checks") return '<p class="quality-summary">本任务没有适用机器校验的算式或逻辑模型；题干语义与实际难度仍需人工复核。</p>';
  return `<p class="quality-summary">本地预检：算式 ${escapeHtml(report.arithmetic_checked)} 项、逻辑 ${escapeHtml(report.logic_checked)} 项通过声明模型校验；人工证据复核 ${escapeHtml(report.source_review_required)} 项；近似重复 ${escapeHtml(report.near_duplicate_count)} 组。机器通过不证明题干语义或实际难度。</p>`;
}

function renderDailyTask(task) {
  state.dailyTask = task;
  const container = $("#daily-task-status");
  container.classList.remove("hidden");
  const statusName = ({ pending: "等待 Kimi 开始", in_progress: "交互练习进行中", completed: "练习记录已校验", invalidated: "结果已变化，需重新校验" })[task.status] || task.status;
  const difficultyName = DIFFICULTY_NAMES[task.difficulty] || "未设置";
  const historyNote = task.activity_indexed
    ? `已建立 ${escapeHtml(task.activity_count)} 条活动索引，可在下方查看。`
    : Number.isInteger(task.recent_activity_count)
      ? (task.recent_activity_count ? `创建时参考了 ${escapeHtml(task.recent_activity_count)} 条近期活动，优先避免直接重复。` : "当前类型与难度暂无近期活动记录。")
      : "旧任务未提供近期避重清单。";
  container.innerHTML = `<div class="panel-heading"><div><p class="eyebrow">DAILY PRACTICE TASK</p><h3>${escapeHtml(statusName)}</h3></div><span class="panel-tag">${escapeHtml(task.practice_name)} · ${difficultyName} · 约 ${escapeHtml(task.minutes)} 分钟</span></div><div class="daily-handoff"><p>任务目录：${escapeHtml(task.task_dir)}</p><p>在 Kimi Code 中发送以下命令，或调用 <strong>gk-daily-practice</strong> Skill 并传入任务目录：</p>${renderCommandCopy(`/gk-coach:daily ${task.task_dir}`)}<p>Kimi 一次只给一个小活动，并等待你的回答。不会自动批量出题或直接修改成绩与复习排期。</p><p>${historyNote}</p>${qualityNotice(task)}${taskIntegrityNotice(task)}<div class="daily-task-actions"><button id="refresh-daily-task" class="secondary-button" type="button">刷新任务状态</button>${task.status === "completed" && task.can_use_result === true ? '<button id="view-daily-result" class="primary-button" type="button">查看练习记录</button>' : ""}</div></div>`;
  $("#refresh-daily-task").addEventListener("click", refreshDailyTask);
  if (task.status === "completed" && task.can_use_result === true) $("#view-daily-result").addEventListener("click", viewDailyResult);
}

async function refreshDailyTask() {
  if (!state.dailyTask) return;
  try {
    const task = await api(`/api/model-tasks/${state.dailyTask.id}`);
    renderDailyTask(task);
    if (task.activity_indexed) await loadDailyHistory();
  } catch (error) {
    toast(error.message, true);
  }
}

async function viewDailyResult() {
  if (!state.dailyTask || state.dailyTask.status !== "completed") return;
  try {
    const result = await api(`/api/model-tasks/${state.dailyTask.id}/result`);
    $("#daily-result-content").textContent = result.content;
    $("#daily-result").classList.remove("hidden");
    $("#daily-result").scrollIntoView({ behavior: "smooth", block: "start" });
    await loadDailyHistory();
  } catch (error) {
    toast(error.message, true);
  }
}

function updateGenerationDifficultyHint() {
  const mode = document.querySelector('input[name="generation-mode"]:checked').value;
  const difficulty = document.querySelector('button[data-generation-difficulty][aria-pressed="true"]').dataset.generationDifficulty;
  $("#generation-difficulty-hint").textContent = GENERATION_DIFFICULTY_HINTS[mode][difficulty];
}

function selectGenerationDifficulty(difficulty) {
  if (!DIFFICULTY_NAMES[difficulty]) return;
  $$("button[data-generation-difficulty]").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.generationDifficulty === difficulty)));
  updateGenerationDifficultyHint();
}

function updateGenerationMode() {
  const mode = document.querySelector('input[name="generation-mode"]:checked').value;
  $("#generation-subject-field").classList.toggle("hidden", mode !== "knowledge");
  updateGenerationDifficultyHint();
}

function updateGenerationCharacterCount() {
  $("#generation-char-count").textContent = `${$("#generation-content").value.length} / 200000 字符`;
}

async function createGenerationTask(event) {
  event.preventDefault();
  const button = $("#create-generation-task");
  button.disabled = true;
  button.textContent = "正在创建任务包…";
  const mode = document.querySelector('input[name="generation-mode"]:checked').value;
  const payload = {
    content: $("#generation-content").value,
    mode,
    question_count: Number($("#generation-count").value),
    difficulty: document.querySelector('button[data-generation-difficulty][aria-pressed="true"]').dataset.generationDifficulty,
    exam_type: $("#generation-exam-type").value,
    source_name: $("#generation-source-name").value.trim(),
    usage_note: $("#generation-usage").value.trim(),
    confirmed: $("#generation-confirm").checked,
  };
  if (mode === "knowledge") payload.subject = $("#generation-subject").value;
  for (const [key, selector] of [["title", "#generation-title"], ["exam_name", "#generation-exam-name"]]) {
    const value = $(selector).value.trim();
    if (value) payload[key] = value;
  }
  try {
    const task = await api("/api/generation-tasks", { method: "POST", body: JSON.stringify(payload) });
    state.generationTask = task;
    $("#generation-result").classList.add("hidden");
    renderGenerationTask(task);
    toast("出题任务已创建，请将任务目录交给 Kimi 处理");
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "生成 AI 出题任务";
  }
}

function renderGenerationTask(task) {
  state.generationTask = task;
  const container = $("#generation-task-status");
  container.classList.remove("hidden");
  const statusName = ({ pending: "等待 Kimi 处理", in_progress: "Kimi 正在处理", completed: "结果已通过契约校验", invalidated: "结果已变化，需重新校验" })[task.status] || task.status;
  const modeName = task.generation_mode === "data_analysis" ? "资料分析题" : "知识考点题";
  const difficultyName = DIFFICULTY_NAMES[task.difficulty] || "未设置";
  const settings = `<p>模式：${modeName} · 难度：${difficultyName} · 请求 ${escapeHtml(task.question_count)} 题 · ${task.chunks.length} 个资料片段。</p>`;
  const outcome = task.can_use_result === true && task.generation_outcome === "ready"
    ? `<p>已生成 ${escapeHtml(task.generated_question_count)} 道候选题。请查看内容，确认事实、计算、难度依据和答案后再导入。</p>`
    : task.generation_outcome === "insufficient"
      ? "<p>资料不足以按所选题量和目标难度可靠出题。请查看缺失信息和补充建议，不会强行凑题或静默降低难度。</p>"
      : "";
  container.innerHTML = `<div class="panel-heading"><div><p class="eyebrow">QUESTION GENERATION TASK</p><h3>${escapeHtml(statusName)}</h3></div><span class="panel-tag">${escapeHtml(task.title)}</span></div><div class="generation-handoff"><p>任务目录：${escapeHtml(task.task_dir)}</p><p>在 Kimi Code 中发送以下命令，或调用 <strong>gk-question-generator</strong> Skill 并传入任务目录：</p>${renderCommandCopy(`/gk-coach:generate ${task.task_dir}`)}<p>Web 不调用模型 API。模型必须同时生成 completed.md 和 evidence.json，不能直接写题库。</p>${settings}${outcome}${qualityNotice(task)}${taskIntegrityNotice(task)}<div class="generation-task-actions"><button id="refresh-generation-task" class="secondary-button" type="button">刷新任务状态</button>${task.status === "completed" && task.can_use_result === true ? '<button id="view-generation-result" class="secondary-button" type="button">查看生成内容</button>' : ""}${task.can_use_result === true && task.generation_outcome === "ready" ? '<button id="use-generated-questions" class="primary-button" type="button">预览并导入题目</button>' : ""}</div></div>`;
  $("#refresh-generation-task").addEventListener("click", refreshGenerationTask);
  if (task.status === "completed" && task.can_use_result === true) $("#view-generation-result").addEventListener("click", viewGenerationResult);
  if (task.can_use_result === true && task.generation_outcome === "ready") $("#use-generated-questions").addEventListener("click", useGeneratedQuestions);
}

async function refreshGenerationTask() {
  if (!state.generationTask) return;
  try {
    const task = await api(`/api/model-tasks/${state.generationTask.id}`);
    renderGenerationTask(task);
    if (task.generation_outcome === "insufficient") await viewGenerationResult();
  } catch (error) {
    toast(error.message, true);
  }
}

async function viewGenerationResult() {
  if (!state.generationTask || state.generationTask.status !== "completed") return;
  try {
    const result = await api(`/api/model-tasks/${state.generationTask.id}/result`);
    $("#generation-result-content").textContent = result.content;
    $("#generation-result").classList.remove("hidden");
    $("#generation-result").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    toast(error.message, true);
  }
}

async function useGeneratedQuestions() {
  if (!state.generationTask || state.generationTask.status !== "completed" || state.generationTask.can_use_result !== true || state.generationTask.generation_outcome !== "ready") {
    toast("任务结果已变化，请先重新执行 complete 校验", true);
    return;
  }
  state.modelTask = state.generationTask;
  await useModelTaskResult();
}

function renderSelectedImportFiles() {
  const container = $("#import-selected-files");
  const dropped = state.dropImport;
  const paths = dropped ? dropped.files : state.selectedImportPaths;
  container.classList.toggle("hidden", !paths.length);
  if (!paths.length) {
    container.innerHTML = "";
    return;
  }
  const heading = dropped
    ? (dropped.kind === "folder" ? `已暂存拖入文件夹（${paths.length} 个文件）` : `已暂存拖入的 ${paths.length} 个文件`)
    : `已通过资源管理器选择 ${paths.length} 个文件`;
  container.innerHTML = `<div class="selected-import-heading"><strong>${escapeHtml(heading)}</strong><button id="clear-import-files" class="text-button" type="button">清除选择</button></div><ul>${paths.map((path) => `<li>${escapeHtml(path)}</li>`).join("")}</ul>`;
  $("#clear-import-files").addEventListener("click", clearSelectedImportFiles);
}

function clearSelectedImportFiles() {
  const dropped = state.dropImport;
  state.selectedImportPaths = [];
  state.dropImport = null;
  renderSelectedImportFiles();
  updateImportMode();
  if (dropped) {
    discardDroppedImport(dropped).catch((error) => toast(`暂存清理失败：${error.message}`, true));
  }
}

async function chooseImportFiles() {
  return chooseLocalImport("files");
}

async function chooseImportFolder() {
  return chooseLocalImport("folder");
}

async function chooseLocalImport(selection) {
  const fileButton = $("#select-import-files");
  const folderButton = $("#select-import-folder");
  const button = selection === "folder" ? folderButton : fileButton;
  fileButton.disabled = true;
  folderButton.disabled = true;
  button.textContent = selection === "folder" ? "等待选择文件夹…" : "等待选择文件…";
  try {
    const endpoint = selection === "folder" ? "/api/system/select-folder" : "/api/system/select-files";
    const result = await api(endpoint, { method: "POST", body: "{}" });
    if (result.cancelled) {
      toast(selection === "folder" ? "未选择文件夹" : "未选择文件");
      return;
    }
    if (state.dropImport) clearSelectedImportFiles();
    state.selectedImportPaths = selection === "folder" ? [] : result.paths;
    state.importSourceRef = null;
    state.importPreview = null;
    $("#import-cross-source-policy").value = "review";
    $("#import-path").value = selection === "folder" ? result.paths[0] : "";
    $("#import-format").value = "auto";
    $("#import-preview").classList.add("hidden");
    renderSelectedImportFiles();
    updateImportMode();
    toast(selection === "folder" ? "已选择题库文件夹，请检查并预览" : `已选择 ${result.paths.length} 个文件，请检查并预览`);
  } catch (error) {
    toast(error.message, true);
  } finally {
    fileButton.disabled = false;
    folderButton.disabled = false;
    fileButton.textContent = "选择文件…";
    folderButton.textContent = "选择文件夹…";
  }
}

async function discardDroppedImport(batch) {
  if (!batch?.batch_id) return;
  await api(`/api/import-staging/${batch.batch_id}/discard`, { method: "POST", body: "{}" });
}

function readDirectoryEntries(directory) {
  return new Promise((resolve, reject) => {
    const reader = directory.createReader();
    const entries = [];
    const read = () => reader.readEntries((batch) => {
      if (!batch.length) {
        resolve(entries);
        return;
      }
      entries.push(...batch);
      read();
    }, reject);
    read();
  });
}

async function collectDropEntry(entry, parentPath = "", records = [], budget = null, depth = 0) {
  if (depth > 32) throw new Error("拖入文件夹的嵌套层级不能超过 32 层");
  const limits = budget || { files: 0, bytes: 0 };
  const path = parentPath ? `${parentPath}/${entry.name}` : entry.name;
  if (entry.isFile) {
    const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
    limits.files += 1;
    limits.bytes += file.size;
    if (limits.files > 1100 || limits.bytes > 50 * 1024 * 1024) {
      throw new Error("拖入内容最多 1100 个文件、总计 50 MB，已停止读取");
    }
    records.push({ file, path });
  } else if (entry.isDirectory) {
    const children = await readDirectoryEntries(entry);
    for (const child of children) await collectDropEntry(child, path, records, limits, depth + 1);
  }
  return records;
}

function dropHasSuffix(path, suffixes) {
  const lower = path.toLowerCase();
  return suffixes.some((suffix) => lower.endsWith(suffix));
}

function setDropProcessing(processing, title = "拖入多个文件或一个文件夹到这里", detail = "保留目录和图片；仅本地暂存，检查后仍需确认导入") {
  state.dropProcessing = processing;
  $("#import-drop-zone").setAttribute("aria-busy", String(processing));
  $("#drop-zone-title").textContent = title;
  $("#drop-zone-detail").textContent = detail;
  $("#select-import-files").disabled = processing;
  $("#select-import-folder").disabled = processing;
  $("#preview-import").disabled = processing;
  $("#import-path").readOnly = processing;
}

async function handleImportDrop(event) {
  event.preventDefault();
  if (state.dropProcessing) return;
  let batchId = null;
  setDropProcessing(true, "正在读取拖入内容…", "请保持当前页面打开");
  try {
    const transfer = event.dataTransfer;
    const items = [...(transfer?.items || [])];
    let entries = [];
    if (items.length && typeof items[0].webkitGetAsEntry === "function") {
      entries = items.map((item) => item.webkitGetAsEntry()).filter(Boolean);
    }
    let records = [];
    let kind = "files";
    const budget = { files: 0, bytes: 0 };
    if (entries.some((entry) => entry.isDirectory)) {
      if (entries.length !== 1 || !entries[0].isDirectory) {
        throw new Error("请单独拖入一个文件夹，或仅拖入多个文件；不要混合或同时拖入多个文件夹");
      }
      kind = "folder";
      records = await collectDropEntry(entries[0], "", records, budget);
    } else if (entries.length) {
      for (const entry of entries) await collectDropEntry(entry, "", records, budget);
    } else {
      records = [...(transfer?.files || [])].map((file) => ({ file, path: file.name }));
    }
    if (!records.length) throw new Error("没有读取到拖入文件");
    const documentSuffixes = [".doc", ".docx", ".pdf"];
    const documents = records.filter((item) => dropHasSuffix(item.path, documentSuffixes));
    let ignored = 0;
    if (kind !== "folder" && documents.length) {
      if (records.length !== 1) throw new Error("DOC/DOCX/PDF 请单独拖入，不能与其他文件混合");
      kind = "document";
    } else {
      const supported = [".json", ".jsonl", ".csv", ".md", ".png", ".jpg", ".jpeg", ".gif", ".webp"];
      const filtered = records.filter((item) => dropHasSuffix(item.path, supported));
      ignored = records.length - filtered.length;
      records = filtered;
    }
    if (records.length > 1100 || records.reduce((total, item) => total + item.file.size, 0) > 50 * 1024 * 1024) {
      throw new Error("拖入内容最多 1100 个文件、总计 50 MB");
    }
    if (records.some((item) => dropHasSuffix(item.path, [".png", ".jpg", ".jpeg", ".gif", ".webp"]) && item.file.size > 10 * 1024 * 1024)) {
      throw new Error("单张拖入图片不能超过 10 MB");
    }
    if (kind !== "document" && !records.some((item) => dropHasSuffix(item.path, [".json", ".jsonl", ".csv", ".md"]))) {
      if (documents.length) throw new Error("检测到 DOC/DOCX/PDF 文档；这些文件需单独拖入并生成 AI 转换任务，不能随文件夹批量转换");
      throw new Error("拖入内容没有可导入的 JSON、JSONL、CSV 或 Markdown 题库");
    }
    clearSelectedImportFiles();
    const started = await api("/api/import-staging", { method: "POST", body: JSON.stringify({ kind }) });
    batchId = started.batch_id;
    for (let index = 0; index < records.length; index += 1) {
      const item = records[index];
      setDropProcessing(true, `正在本地暂存 ${index + 1}/${records.length}`, item.path);
      await api(`/api/import-staging/${batchId}/files?path=${encodeURIComponent(item.path)}`, {
        method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: item.file,
      });
    }
    const completed = await api(`/api/import-staging/${batchId}/complete`, { method: "POST", body: "{}" });
    state.dropImport = completed;
    state.selectedImportPaths = [];
    state.importSourceRef = null;
    state.importPreview = null;
    $("#import-cross-source-policy").value = "review";
    $("#import-path").value = "";
    $("#import-format").value = "auto";
    renderSelectedImportFiles();
    updateImportMode();
    setDropProcessing(false);
    if (ignored) toast(`已跳过 ${ignored} 个不支持的文件`);
    await previewImport(new Event("submit"));
  } catch (error) {
    if (batchId) {
      try {
        await api(`/api/import-staging/${batchId}/discard`, { method: "POST", body: "{}" });
      } catch {
      }
    }
    toast(error.message, true);
  } finally {
    setDropProcessing(false);
  }
}

function bindImportDrop() {
  const zone = $("#import-drop-zone");
  zone.addEventListener("dragenter", (event) => {
    event.preventDefault();
    if (state.dropProcessing) return;
    state.dropDepth += 1;
    zone.classList.add("dragging");
  });
  zone.addEventListener("dragover", (event) => {
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
  });
  zone.addEventListener("dragleave", () => {
    state.dropDepth = Math.max(0, state.dropDepth - 1);
    if (!state.dropDepth) zone.classList.remove("dragging");
  });
  zone.addEventListener("drop", (event) => {
    state.dropDepth = 0;
    zone.classList.remove("dragging");
    handleImportDrop(event);
  });
  document.addEventListener("dragover", (event) => {
    if ([...(event.dataTransfer?.types || [])].includes("Files")) event.preventDefault();
  });
  document.addEventListener("drop", (event) => {
    if (!zone.contains(event.target)) event.preventDefault();
  });
}

function importArguments() {
  const argumentsValue = {
    format: $("#import-format").value,
    source_name: $("#import-source-name").value.trim(),
    usage_note: $("#import-usage").value.trim(),
    allow_redistribution: $("#import-allow").checked,
    classification_policy: $("#import-classification-policy").value,
    cross_source_duplicate_policy: $("#import-cross-source-policy").value,
  };
  if (state.dropImport) Object.assign(argumentsValue, state.dropImport.arguments);
  else if (state.selectedImportPaths.length) argumentsValue.paths = [...state.selectedImportPaths];
  else argumentsValue.path = $("#import-path").value.trim();
  const license = $("#import-license").value.trim();
  if (license) argumentsValue.license = license;
  if (state.importSourceRef) argumentsValue.source_ref = state.importSourceRef;
  return argumentsValue;
}

function updateImportMode() {
  const multi = state.selectedImportPaths.length > 1 || Boolean(state.dropImport && state.dropImport.kind !== "document");
  if (multi) $("#import-format").value = "auto";
  $("#import-format").disabled = multi;
  $("#import-path").placeholder = state.dropImport ? "正在使用拖入的暂存内容；手动输入将清除选择" : (state.selectedImportPaths.length ? "正在使用上方所选文件；手动输入将清除选择" : "D:\\exam\\questions，也可点击右侧选择文件");
  const format = $("#import-format").value;
  const path = state.dropImport?.arguments.path || state.selectedImportPaths[0] || $("#import-path").value.trim();
  const markdown = !state.dropImport && !multi && (format === "markdown" || (format === "auto" && (!path || /\.(md|markdown|txt)$/i.test(path))));
  $("#preprocess-markdown").classList.toggle("hidden", !markdown);
}

async function preprocessMarkdown() {
  const path = state.dropImport?.arguments.path || state.selectedImportPaths[0] || $("#import-path").value.trim();
  if (!path) {
    toast("请先输入要预处理的 Markdown 文件路径", true);
    return;
  }
  const button = $("#preprocess-markdown");
  button.disabled = true;
  button.textContent = "正在预处理…";
  try {
    const report = await api("/api/markdown/preprocess", { method: "POST", body: JSON.stringify({ path }) });
    const container = $("#import-preview");
    container.classList.remove("hidden");
    container.innerHTML = `<h4>预处理完成</h4><p>共 ${report.total} 题，规则解析完成 ${report.ready} 题，待复核 ${report.needs_review} 题。原文件未修改。</p><p>输出目录：${escapeHtml(report.output_dir)}</p>${report.warnings.length ? `<ul>${report.warnings.slice(0, 10).map((item) => `<li>第 ${item.source_line} 行：${escapeHtml(item.messages.join("；"))}</li>`).join("")}</ul>` : ""}${report.ready ? "<p>已填入 normalized.md 路径，请继续“检查并预览”后再确认导入。</p>" : "<p>没有可直接导入的记录，请使用 gk-markdown-normalizer Skill 复核 candidates.json。</p>"}`;
    if (report.ready) {
      clearSelectedImportFiles();
      state.importSourceRef = path;
      $("#import-path").value = report.normalized_path;
      $("#import-format").value = "markdown";
      updateImportMode();
      toast("候选文件已生成，请继续检查并预览");
    } else {
      toast("规则无法完整解析，请使用预处理 Skill 复核", true);
    }
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "预处理 Markdown";
  }
}

async function previewImport(event) {
  event.preventDefault();
  const button = $("#preview-import");
  button.disabled = true;
  button.textContent = "正在检查文件…";
  try {
    const preview = await api("/api/imports/preview", { method: "POST", body: JSON.stringify(importArguments()) });
    state.importPreview = preview;
    renderImportPreview(preview);
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "检查并预览";
  }
}

function renderDocumentPreview(preview) {
  const report = preview.document;
  const container = $("#import-preview");
  const kindNames = { word: "DOCX 文档", legacy_word: "老式 DOC 文档", text: "文本型 PDF", scanned: "纯图片/扫描型 PDF", mixed: "混合型 PDF" };
  const pageNames = { text: "文本页", scanned: "扫描页", mixed: "混合页", blank: "空白页" };
  const summary = report.format === "pdf"
    ? `共 ${report.page_count} 页 · 文本页 ${report.text_pages} · 扫描页 ${report.scanned_pages} · 混合页 ${report.mixed_pages} · 需图像复核 ${report.visual_pages} 页`
    : report.format === "doc"
      ? "创建任务时通过本机 Word 或 LibreOffice 转换，不上传原文件"
      : `提取 ${report.text_characters} 个字符 · ${report.image_occurrences} 处图片`;
  const pages = (report.pages || []).map((page) => `<li>第 ${page.page} 页 · ${pageNames[page.kind] || escapeHtml(page.kind)} · 可提取字符 ${page.text_characters} · 图像覆盖 ${Math.round(page.image_coverage * 100)}%${page.needs_ocr ? " · 需要 OCR" : ""}${page.needs_visual_review ? " · 需看图复核" : ""}</li>`).join("");
  const warnings = (report.warnings || []).map((warning) => `<li>${escapeHtml(warning)}</li>`).join("");
  container.classList.remove("hidden");
  container.innerHTML = `<h4>${escapeHtml(kindNames[report.document_kind] || "文档")} · 需要转换</h4><p>${summary}</p><p>本地解析不会直接写题库。请生成模型转换任务，完成后再回到这里预览并确认。</p>${report.ocr_required ? '<p class="error-text">检测到需要 OCR 的页面，必须选择支持图像处理的模型；图表数字、几何连线和复杂表格仍需人工复核。</p>' : ""}${warnings ? `<ul>${warnings}</ul>` : ""}${pages ? `<details class="document-pages"><summary>查看逐页检测结果</summary><ul>${pages}</ul></details>` : ""}<p>页型依据可提取文本与图像覆盖比例判断，不等同于文件是否可编辑的绝对结论。</p><div class="preview-actions"><button id="create-ai-task" class="secondary-button" type="button">生成 AI 转换任务</button></div>`;
  $("#create-ai-task").addEventListener("click", createModelTask);
}

function renderImportPreview(preview) {
  if (preview.document) {
    renderDocumentPreview(preview);
    return;
  }
  const container = $("#import-preview");
  container.classList.remove("hidden");
  const failedCount = preview.conversion_paths?.length || preview.file_count;
  const validCount = Math.max(0, preview.file_count - failedCount);
  const batch = preview.conversion_kind === "collection_normalize";
  const classificationChanges = preview.classification_changes || [];
  const crossSourceDuplicates = preview.cross_source_duplicates || [];
  $("#import-cross-source-label").classList.toggle("hidden", crossSourceDuplicates.length === 0);
  if (!crossSourceDuplicates.length) $("#import-cross-source-policy").value = "review";
  const crossSourceNotice = crossSourceDuplicates.length ? `<details class="document-pages"><summary>跨来源同内容候选 ${crossSourceDuplicates.length} 项</summary><ul>${crossSourceDuplicates.slice(0, 20).map((change) => `<li>题库：${escapeHtml(change.current?.exam_name || "当前题")} / ${escapeHtml(originName(change.current?.origin))}；文件：${escapeHtml(change.incoming?.exam_name || "新题")} / ${escapeHtml(originName(change.incoming?.origin))}</li>`).join("")}</ul></details>` : "";
  const classificationNotice = classificationChanges.length ? `<details class="document-pages"><summary>${preview.classification_policy === "use_file" ? "将采用文件分类" : "将保留题库分类"} ${classificationChanges.length} 题</summary><ul>${classificationChanges.slice(0, 20).map((change) => `<li>${escapeHtml(change.current.exam_name)} / ${escapeHtml(originName(change.current.origin))} → 文件：${escapeHtml(change.incoming.exam_name)} / ${escapeHtml(originName(change.incoming.origin))}</li>`).join("")}</ul>${classificationChanges.length > 20 ? `<p>仅展开前 20 题，确认令牌仍覆盖全部 ${classificationChanges.length} 题。</p>` : ""}</details>` : "";
  const action = preview.can_import
    ? '<div class="preview-actions"><button id="confirm-import" class="primary-button" type="button">确认导入</button></div>'
    : crossSourceDuplicates.length && preview.cross_source_duplicate_policy === "review"
      ? '<p>请先在上方选择“合并到唯一候选题”或“明确保留两题”，再重新检查并预览。</p>'
    : preview.conversion_kind
      ? `<p>${batch ? `默认仅转换 ${failedCount} 个存在错误的文件` : "可将当前文件交给模型转换"}；模型结果通过校验后仍需预览并确认导入。${batch && validCount ? `其余 ${validCount} 个可解析文件不会自动入库。` : ""}</p>${batch && validCount ? `<label class="checkbox-label"><input id="convert-entire-batch" type="checkbox">同时转换其余 ${validCount} 个可解析文件（整批转换）</label>` : ""}<div class="preview-actions"><button id="create-ai-task" class="secondary-button" type="button">${batch ? "生成批量 AI 转换任务" : "生成 AI 转换任务"}</button></div>`
      : "<p>当前内容无法生成转换任务，请根据具体错误修正后重试。</p>";
  const originalPath = (path, sourceRef = null) => {
    if (!state.dropImport) return path;
    if (path === state.dropImport.arguments.path) return state.dropImport.kind === "folder" ? "拖入文件夹" : "拖入文件批次";
    const reference = sourceRef || state.dropImport.arguments.source_ref_map?.[path] || state.dropImport.arguments.source_ref;
    return reference ? reference.replace(/^drop:[^:]+:/, "") : "拖入内容";
  };
  const displayFiles = preview.files.map((file) => ({ ...file, path: originalPath(file.path, file.source_ref) }));
  const ignoredDocuments = preview.ignored_files.filter((file) => /\.(doc|docx|pdf)$/i.test(file));
  const otherIgnoredCount = preview.ignored_files.length - ignoredDocuments.length;
  const documentNotice = ignoredDocuments.length ? `<details class="document-pages"><summary>检测到 ${ignoredDocuments.length} 个 DOC/DOCX/PDF，未加入批量导入；需单独转换</summary><p>请单独选择其中一个文件生成 AI 转换任务；扫描页需要支持图像处理的模型。</p><ul>${ignoredDocuments.map((file) => `<li>${escapeHtml(file)}</li>`).join("")}</ul></details>` : "";
  container.innerHTML = `<h4>${preview.can_import ? "可以导入" : "暂不能导入"}</h4><p>${state.dropImport ? (state.dropImport.kind === "folder" ? "拖入文件夹" : "拖入文件") : (preview.is_directory ? "文件夹" : (preview.is_multi_file ? "多文件" : "单文件"))} · ${preview.file_count} 个文件 · ${preview.record_count} 条有效题目 · ${preview.asset_count || 0} 张图片 · 新增 ${preview.new} · 重复 ${preview.duplicates}</p>${otherIgnoredCount ? `<p>跳过 ${otherIgnoredCount} 个不支持或符号链接文件</p>` : ""}${documentNotice}${preview.warnings?.length ? `<ul>${preview.warnings.map((warning) => `<li>${escapeHtml(warning)}</li>`).join("")}</ul>` : ""}${classificationNotice}${crossSourceNotice}${preview.errors.length ? `<ul class="error-text">${preview.errors.map((error) => `<li>${escapeHtml(originalPath(error.file))}${error.index !== undefined ? ` #${error.index}` : ""}：${escapeHtml(error.error)}</li>`).join("")}</ul>` : ""}<ul>${displayFiles.map((file) => `<li>${escapeHtml(file.path)} · ${file.records} 题 · ${escapeHtml(file.format)}</li>`).join("")}</ul>${action}`;
  if (preview.can_import) $("#confirm-import").addEventListener("click", confirmImport);
  else if (preview.conversion_kind) $("#create-ai-task").addEventListener("click", createModelTask);
}

async function createModelTask() {
  const button = $("#create-ai-task");
  button.disabled = true;
  button.textContent = "正在创建任务包…";
  try {
    const path = state.dropImport?.arguments.path || state.selectedImportPaths[0] || $("#import-path").value.trim();
    const filename = path.split(/[\\/]/).pop();
    const formatName = filename.includes(".") ? filename.split(".").pop().toLowerCase() : $("#import-format").value;
    const kind = state.importPreview?.conversion_kind || (({ json: "structured_normalize", jsonl: "structured_normalize", csv: "structured_normalize", doc: "document_normalize", docx: "document_normalize", pdf: "document_normalize" })[formatName] || "markdown_normalize");
    const batch = kind === "collection_normalize";
    const entire = batch && $("#convert-entire-batch")?.checked;
    const conversionCount = entire ? state.importPreview.file_count : state.importPreview?.conversion_paths?.length || 0;
    const formatLabels = { markdown: "Markdown", md: "Markdown", json: "JSON", jsonl: "JSONL", csv: "CSV", doc: "DOC", docx: "DOCX", pdf: "PDF" };
    const payload = {
      ...importArguments(), kind, title: batch ? `批量题库转换：${conversionCount} 个文件` : `${formatLabels[formatName] || "文档"} 转换：${filename}`,
      errors: state.importPreview?.errors || [],
    };
    if (batch) {
      payload.conversion_paths = entire ? state.importPreview.files.map((file) => file.path) : state.importPreview.conversion_paths;
    } else if (state.selectedImportPaths.length === 1) {
      payload.path = path;
      delete payload.paths;
    }
    const task = await api("/api/model-tasks", { method: "POST", body: JSON.stringify(payload) });
    state.modelTask = task;
    renderModelTask(task);
    if (state.dropImport) {
      const dropped = state.dropImport;
      state.dropImport = null;
      renderSelectedImportFiles();
      updateImportMode();
      discardDroppedImport(dropped).catch((error) => toast(`暂存清理失败：${error.message}`, true));
    }
  } catch (error) {
    toast(error.message, true);
    button.disabled = false;
    button.textContent = state.importPreview?.conversion_kind === "collection_normalize" ? "生成批量 AI 转换任务" : "生成 AI 转换任务";
  }
}

function renderModelTask(task) {
  state.modelTask = task;
  const container = $("#import-preview");
  container.classList.remove("hidden");
  const statusName = ({ pending: "等待 Kimi 处理", in_progress: "Kimi 正在处理", completed: "结果已通过契约校验", invalidated: "结果已变化，需重新校验" })[task.status] || task.status;
  const documentSummary = task.document ? `<p>${escapeHtml(String(task.document.format).toUpperCase())} · 提取 ${escapeHtml(task.document.text_characters)} 个字符${task.document.page_count ? ` · ${escapeHtml(task.document.page_count)} 页，其中扫描页 ${escapeHtml(task.document.scanned_pages)} 页` : ""}。</p>` : "";
  const batch = task.kind === "collection_normalize";
  const summary = task.conversion_summary;
  const batchSummary = batch ? `<p>批量来源 ${task.source_count} 个文件${summary ? ` · 已转换 ${escapeHtml(summary.converted_sources)} 个 · 无题目 ${escapeHtml(summary.empty_sources)} 个 · 候选题 ${escapeHtml(summary.question_count)} 道` : ""}。</p><p>逐文件状态：${escapeHtml(task.source_results_path || "source-results.json")}</p>` : "";
  const noQuestions = task.conversion_outcome === "no_questions";
  const incomplete = batch && task.incomplete_asset_sources?.length ? `<p class="error-text">以下来源无法预解析图片清单，需人工复核图片是否完整：${escapeHtml(task.incomplete_asset_sources.join("、"))}</p>` : "";
  const vision = task.multimodal_required ? `<p class="error-text">本任务包含文档图片或 PDF 页面图像，请选择支持图像处理的模型并实际读取。逐图核对记录：${escapeHtml(task.visual_review_path || "visual-review.md")}</p>` : "";
  container.innerHTML = `<h4>${batch ? "批量 AI 转换任务" : "AI 转换任务"} · ${escapeHtml(statusName)}</h4><p>任务目录：${escapeHtml(task.task_dir)}</p><p>不调用 Web 模型 API。模型只生成候选结果，不能直接入库。</p><p>在 Kimi Code 中发送以下命令，或调用 <strong>gk-model-handoff</strong> Skill：</p>${renderCommandCopy(`/gk-coach:handoff ${task.task_dir}`)}${taskIntegrityNotice(task)}${documentSummary}${batchSummary}${incomplete}${vision}${noQuestions ? '<p class="error-text">所有来源均确认没有可提取题目，请查看逐文件原因；本任务没有可导入结果。</p>' : ""}<p>任务共 ${task.chunks.length} 个片段，原始文件保持不变。</p><div class="preview-actions"><button id="refresh-model-task" class="secondary-button" type="button">刷新任务状态</button>${task.status === "completed" && task.can_use_result === true && !noQuestions ? '<button id="use-model-result" class="primary-button" type="button">使用转换结果</button>' : ""}</div>`;
  $("#refresh-model-task").addEventListener("click", refreshModelTask);
  if (task.status === "completed" && task.can_use_result === true && !noQuestions) $("#use-model-result").addEventListener("click", useModelTaskResult);
}

async function refreshModelTask() {
  if (!state.modelTask) return;
  try {
    const task = await api(`/api/model-tasks/${state.modelTask.id}`);
    renderModelTask(task);
  } catch (error) {
    toast(error.message, true);
  }
}

async function useModelTaskResult() {
  if (!state.modelTask?.result_path) return;
  if (state.modelTask.status !== "completed" || state.modelTask.can_use_result !== true) {
    toast("任务结果已变化，请先重新执行 complete 校验", true);
    return;
  }
  if (state.modelTask.generation_outcome === "insufficient") {
    state.generationTask = state.modelTask;
    await viewGenerationResult();
    return;
  }
  clearSelectedImportFiles();
  state.importSourceRef = state.modelTask.source_ref || state.modelTask.source?.source_ref || state.modelTask.source?.path || null;
  if (state.modelTask.source?.name) $("#import-source-name").value = state.modelTask.source.name;
  if (state.modelTask.source?.usage_note) $("#import-usage").value = state.modelTask.source.usage_note;
  $("#import-path").value = state.modelTask.import_path || state.modelTask.result_path;
  $("#import-format").value = state.modelTask.import_format || "markdown";
  $("#import-cross-source-policy").value = "review";
  state.importPreview = null;
  updateImportMode();
  showPage("library");
  $("#import-form").classList.remove("hidden");
  await previewImport(new Event("submit"));
}

async function confirmImport() {
  const button = $("#confirm-import");
  button.disabled = true;
  button.textContent = "正在导入…";
  try {
    const payload = { ...importArguments(), preview_token: state.importPreview.preview_token, confirmed: true };
    const result = await api("/api/imports", { method: "POST", body: JSON.stringify(payload) });
    const preserved = result.classification_preserved?.length || 0;
    const updated = result.classification_updated?.length || 0;
    const merged = result.cross_source_merged?.length || 0;
    const separated = result.cross_source_separated?.length || 0;
    toast(`导入完成：新增 ${result.imported} 题，重复 ${result.duplicates} 题${preserved ? `，保留分类 ${preserved} 题` : ""}${updated ? `，采用文件分类 ${updated} 题` : ""}${merged ? `，跨来源合并 ${merged} 题` : ""}${separated ? `，明确保留独立题 ${separated} 项` : ""}`);
    $("#import-cross-source-policy").value = "review";
    if (state.dropImport) clearSelectedImportFiles();
    state.sourceFilter = "";
    state.questionOffset = 0;
    await Promise.all([loadSources(), loadQuestions()]);
    $("#import-preview").classList.add("hidden");
  } catch (error) {
    toast(error.message, true);
    button.disabled = false;
    button.textContent = "确认导入";
  }
}

function resetMock() {
  clearInterval(state.timer);
  state.mock = null;
  localStorage.removeItem("gk-coach-active-mock");
  $("#mock-results").classList.add("hidden");
  $("#mock-active").classList.add("hidden");
  $("#mock-setup").classList.remove("hidden");
}

async function initialize() {
  applyTheme(document.documentElement.dataset.theme);
  const parameters = new URLSearchParams(location.search);
  const token = parameters.get("token") || sessionStorage.getItem("gk-coach-dashboard-token");
  if (!token) {
    showFatal("缺少本机访问令牌。请从终端复制启动服务时输出的完整 URL。");
    return;
  }
  state.token = token;
  sessionStorage.setItem("gk-coach-dashboard-token", token);
  history.replaceState(null, "", location.pathname);
  $("#theme-toggle").addEventListener("click", toggleTheme);
  $$("[data-page]").forEach((button) => button.addEventListener("click", () => showPage(button.dataset.page)));
  $("#daily-form").addEventListener("submit", createDailyPracticeTask);
  $$("input[name='daily-type']").forEach((input) => input.addEventListener("change", handleDailySelectionChange));
  $$("button[data-daily-difficulty]").forEach((button) => button.addEventListener("click", () => {
    selectDailyDifficulty(button.dataset.dailyDifficulty);
    loadDailyHistory();
  }));
  $("#generation-form").addEventListener("submit", createGenerationTask);
  $$("input[name='generation-mode']").forEach((input) => input.addEventListener("change", updateGenerationMode));
  $$("button[data-generation-difficulty]").forEach((button) => button.addEventListener("click", () => selectGenerationDifficulty(button.dataset.generationDifficulty)));
  $("#generation-content").addEventListener("input", updateGenerationCharacterCount);
  $("#mock-form").addEventListener("submit", startMock);
  $("#mock-exam-type").addEventListener("change", () => loadMockExamNames());
  $("#previous-question").addEventListener("click", () => moveQuestion(-1));
  $("#next-question").addEventListener("click", () => moveQuestion(1));
  document.addEventListener("click", (event) => {
    const button = event.target.closest(".copy-command-button");
    if (button) copyGeneratedCommand(button);
  });
  document.addEventListener("click", (event) => {
    if (event.target.closest("#finish-mock")) armFinish();
    if (event.target.closest("#confirm-finish")) finishMock(false);
    if (event.target.closest("#cancel-finish")) cancelFinish();
  });
  $("#new-mock").addEventListener("click", resetMock);
  $("#refresh-reviews").addEventListener("click", loadReviews);
  $("#wrong-filters").addEventListener("submit", loadWrongQuestions);
  $("#wrong-show-hidden").addEventListener("change", loadWrongQuestions);
  $("#wrong-select-all").addEventListener("click", toggleAllWrongQuestions);
  $("#wrong-task-form").addEventListener("submit", createWrongAnalysisTask);
  $("#favorite-mock-form").addEventListener("submit", startFavoriteMock);
  bindImportDrop();
  $("#toggle-import").addEventListener("click", () => $("#import-form").classList.toggle("hidden"));
  $("#close-import").addEventListener("click", () => $("#import-form").classList.add("hidden"));
  $("#source-metadata-form").addEventListener("submit", previewSourceMetadata);
  $("#close-source-metadata").addEventListener("click", closeSourceMetadataEditor);
  $("#source-edit-exam").addEventListener("change", () => {
    updateSourceMetadataExamName();
    state.sourceMetadataPreview = null;
    $("#source-metadata-preview").classList.add("hidden");
  });
  ["#source-edit-origin", "#source-edit-exam-name"].forEach((selector) => $(selector).addEventListener("input", () => {
    state.sourceMetadataPreview = null;
    $("#source-metadata-preview").classList.add("hidden");
  }));
  $("#import-form").addEventListener("submit", previewImport);
  $("#select-import-files").addEventListener("click", chooseImportFiles);
  $("#select-import-folder").addEventListener("click", chooseImportFolder);
  $("#import-path").addEventListener("input", () => {
    $("#import-cross-source-policy").value = "review";
    clearSelectedImportFiles();
    state.importSourceRef = null;
    updateImportMode();
  });
  $("#import-format").addEventListener("change", updateImportMode);
  ["#import-classification-policy", "#import-cross-source-policy"].forEach((selector) => $(selector).addEventListener("change", () => {
    if (!state.importPreview) return;
    state.importPreview = null;
    $("#import-preview").classList.add("hidden");
    toast("导入处理方式已变化，请重新检查并预览");
  }));
  $("#preprocess-markdown").addEventListener("click", preprocessMarkdown);
  $("#apply-question-filters").addEventListener("click", () => {
    state.questionOffset = 0;
    loadQuestions();
  });
  $("#question-page-form").addEventListener("submit", jumpToQuestionPage);
  $("#library-show-archived").addEventListener("change", () => {
    state.questionOffset = 0;
    loadSources();
    loadQuestions();
  });
  $("#question-search").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      state.questionOffset = 0;
      loadQuestions();
    }
  });
  $("#source-search").addEventListener("input", () => {
    clearTimeout(state.sourceSearchTimer);
    state.sourceSearchTimer = setTimeout(loadSources, 250);
  });
  $("#clear-source-filter").addEventListener("click", () => {
    state.sourceFilter = "";
    state.questionOffset = 0;
    renderSources();
    renderSourceFilter();
    loadQuestions();
  });
  $("#questions-prev").addEventListener("click", () => {
    state.questionOffset = Math.max(0, state.questionOffset - 50);
    loadQuestions();
  });
  $("#questions-next").addEventListener("click", () => {
    if (state.questionOffset + 50 < state.questionTotal) {
      state.questionOffset += 50;
      loadQuestions();
    }
  });
  $("#answer-confidence").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-confidence]");
    if (!button) return;
    const item = currentItem();
    if (!item) return;
    const value = Number(button.dataset.confidence);
    state.confidence[item.id] = Number(state.confidence[item.id]) === value ? "" : value;
    renderConfidenceSelection(state.confidence[item.id]);
    saveCurrentAnswer();
  });
  $("#answer-marked").addEventListener("change", (event) => {
    const item = currentItem();
    if (!item) return;
    state.marked[item.id] = event.target.checked;
    saveCurrentAnswer();
  });
  updateImportMode();
  updateDailyDifficultyHint();
  updateGenerationMode();
  updateGenerationCharacterCount();
  try {
    await Promise.all([loadDashboard(), loadTaxonomy(), refreshFavoriteCount(), loadDailyHistory(), loadRuntimeInfo()]);
    await restoreMock();
  } catch (error) {
    showFatal(error.message);
  }
}

window.addEventListener("beforeunload", () => {
  for (const url of state.assetCache.values()) URL.revokeObjectURL(url);
});

initialize();
