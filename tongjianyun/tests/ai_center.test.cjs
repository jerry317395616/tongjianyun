const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const code = fs.readFileSync(require.resolve("../tongjianyun_intelligence/page/ai_center/ai_center.js"), "utf8");
const menu = require("../tongjianyun_intelligence/sidebar/ai_智能管理中心/ai_智能管理中心.json");
const roles = [
  "director",
  "menu",
  "stock",
  "buyer",
  "delivery",
  "safety",
  "kitchen",
  "vision",
  "patrol",
  "funds",
  "cost",
];

function mount(tab, regional = false) {
  const root = {
    innerHTML: "",
    addEventListener(name, cb) {
      this[name] = cb;
    },
  };
  const page = {},
    wrapper = {},
    calls = [],
    errors = [];
  const data = Object.fromEntries(roles.map((k) => [k, { facts: { 待核验: 0 } }]));
  const model = {
    site: "a",
    sites: [{ id: "a", co: "示例学校", title: "食堂" }],
    tab,
    regional,
    day: "2026-12-27",
    now: "2026-12-27 08:00:00",
    flow: true,
    visual: true,
    patrol: true,
    data,
    profiles: roles.map((code) => ({ code, title: code, role: code, tests: [], tab: "" })),
    config: { disabled: [], triggers: [], enabled: false, hour: 8, limit: 1 },
    services: [],
    receipts: [],
    regions: [],
    rows: [],
    findings: [],
    library: [{ label: "<img onerror=bad>", text: "<script>" }],
  };
  const frappe = {
    pages: { "ai-center": page },
    router: { on() {}, shell_slug: (k) => k },
    utils: { escape_html: (s) => s.replaceAll("<", "&lt;"), icon: () => "" },
    ui: { make_app_page: () => ({ main: { empty: () => ({ append() {} }) } }) },
    get_route: () => ["ai-center", tab],
    set_route: (r) => calls.push(r),
    call: async (req) => {
      calls.push(req.method);
      return { message: model };
    },
  };
  vm.runInNewContext(code, {
    frappe,
    document: { createElement: () => root },
    console: { error: (e) => errors.push(e) },
  });
  page.on_page_load(wrapper);
  page.on_page_show(wrapper);
  return { root, calls, errors, frappe };
}

test("每个菜单可以独立读取，浏览不触发运行或写入", async () => {
  for (const item of menu.items) {
    const { root, calls, errors } = mount(item.route || "");
    await new Promise((resolve) => setImmediate(resolve));
    assert.deepEqual(errors, [], item.label);
    assert.ok(root.innerHTML.includes("<h2>" + item.label + "</h2>"), item.label);
    assert.doesNotMatch(root.innerHTML, /<img onerror|<script>/);
    assert.deepEqual(calls, ["tongjianyun.tongjianyun_intelligence.api.view"]);
  }
});

test("只读监管无本地检查按钮，专业跳转使用正确的模块和食堂", async () => {
  const { root, calls, frappe } = mount("risk", true);
  await new Promise((resolve) => setImmediate(resolve));
  assert.match(root.innerHTML, /授权学校巡检对比/);
  assert.doesNotMatch(root.innerHTML, /运行今日检查|本食堂定时检查/);
  root.click({ target: { closest: () => ({ dataset: { cmd: "source", id: "ai-patrol/alarms" } }) } });
  assert.equal(calls[1], "/desk/AI 智能巡检中心/ai-patrol/alarms");
  assert.equal(frappe.tjyIntelligenceSource.site, "a");
});
