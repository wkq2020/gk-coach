const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.join(__dirname, "..");
const earlySource = fs.readFileSync(path.join(root, "web", "theme.js"), "utf8");
const appSource = fs.readFileSync(path.join(root, "web", "app.js"), "utf8");

function earlyContext(saved = null) {
  const context = {
    localStorage: { getItem: () => saved },
    document: { documentElement: { dataset: {}, style: {} } },
  };
  vm.createContext(context);
  vm.runInContext(earlySource, context);
  return context;
}

function functionSource(name) {
  const match = new RegExp(`function\\s+${name}\\s*\\(`).exec(appSource);
  assert.ok(match);
  const bodyStart = appSource.indexOf("{", match.index + match[0].length - 1);
  let depth = 0;
  for (let index = bodyStart; index < appSource.length; index += 1) {
    if (appSource[index] === "{") depth += 1;
    if (appSource[index] === "}") depth -= 1;
    if (depth === 0) return appSource.slice(match.index, index + 1);
  }
  throw new Error("unclosed function");
}

function appContext() {
  const values = {};
  const button = {
    textContent: "浅色模式",
    attributes: {},
    setAttribute(name, value) { this.attributes[name] = value; },
  };
  const context = {
    document: { documentElement: { dataset: { theme: "dark" }, style: {} } },
    localStorage: { setItem: (key, value) => { values[key] = value; } },
    $: () => button,
    button,
    values,
  };
  vm.createContext(context);
  vm.runInContext([functionSource("applyTheme"), functionSource("toggleTheme")].join("\n"), context);
  return context;
}

test("early theme defaults to dark", () => {
  const context = earlyContext();
  assert.equal(context.document.documentElement.dataset.theme, "dark");
  assert.equal(context.document.documentElement.style.colorScheme, "dark");
});

test("early theme restores saved light preference", () => {
  const context = earlyContext("light");
  assert.equal(context.document.documentElement.dataset.theme, "light");
  assert.equal(context.document.documentElement.style.colorScheme, "light");
});

test("invalid saved theme falls back to dark", () => {
  const context = earlyContext("blue");
  assert.equal(context.document.documentElement.dataset.theme, "dark");
});

test("theme toggle updates accessible state and persists both directions", () => {
  const context = appContext();
  context.applyTheme("light", true);
  assert.equal(context.document.documentElement.dataset.theme, "light");
  assert.equal(context.button.textContent, "深色模式");
  assert.equal(context.button.attributes["aria-pressed"], "true");
  assert.equal(context.values["gk-coach-theme"], "light");
  context.toggleTheme();
  assert.equal(context.document.documentElement.dataset.theme, "dark");
  assert.equal(context.button.textContent, "浅色模式");
  assert.equal(context.values["gk-coach-theme"], "dark");
  context.toggleTheme();
  assert.equal(context.document.documentElement.dataset.theme, "light");
});

test("light theme variables replace hardcoded control surfaces", () => {
  const styles = fs.readFileSync(path.join(root, "web", "styles.css"), "utf8");
  assert.ok(styles.includes(':root[data-theme="light"]'));
  assert.ok(!styles.includes("background: #0f1815;"));
  assert.ok(styles.includes("background: var(--field);"));
  assert.ok(styles.includes("background: #fff;"));
});
