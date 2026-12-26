const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

const source = ["workspace", "scanner", "tools", "assistant", "mobile_work"]
  .map((name) => fs.readFileSync(path.join(__dirname, "../web", name + ".js"), "utf8"))
  .join("\n;\n");
const company = "食堂学校",
  canteen = "一食堂",
  today = "2026-12-26",
  user = "test";
const now = today + " 10:30:00";
const review = {
  title: "申请单 R-1",
  kind: "reviews",
  key: "R-1",
  category: "issue",
  group: "出库",
  state: "待审批",
  event: "2".repeat(24),
  channel: "review",
  day: today,
};
async function mobile(query = "", extra = {}) {
  const location = new URL("https://test.invalid/mobile_work" + query);
  const el = {
    dataset: { account: user },
    setAttribute() {},
    removeAttribute() {},
    addEventListener() {},
    pins: {},
    querySelector(s) {
      return s === "#mw-pins" ? this.pins : null;
    },
    querySelectorAll() {
      return [];
    },
  };
  const calls = [],
    prompts = [];
  const desk = {
    now,
    user,
    actions: { sample: "食品留样", issue: "申请领用", inventory: "实时库存" },
    features: { scan: "扫一扫", reviews: "审批中心", today_menu: "今日食谱" },
    personal: {
      jobs: ["库管"],
      hot: ["issue", "inventory"],
      pins: [],
      channels: { review: "审批与复核" },
      muted: [],
      seen: [],
    },
    recent: [],
    tasks: [],
    ...extra,
  };
  const ctx = {
    URL,
    URLSearchParams,
    location,
    navigator: { onLine: true },
    history: { replaceState() {} },
    crypto: { randomUUID: () => "test-000-000-000" },
    document: { querySelector: () => el, createElement: () => el, body: { append() {} }, addEventListener() {} },
    window: { addEventListener() {}, scrollTo() {} },
    confirm(x) {
      prompts.push(x);
      return false;
    },
    setInterval() {},
    clearTimeout,
    setTimeout,
    fetch: async (url, req) => {
      const { pathname, searchParams: p } = new URL(url, location);
      const name = pathname.split(".").slice(-2).join(".");
      const args = Object.fromEntries(req.body || p);
      calls.push({ name, method: req.method, args });
      let message;
      if (name === "api.options")
        message = {
          user,
          roles: ["库管"],
          label: "演练员",
          today,
          schools: { [company]: { [canteen]: canteen } },
        };
      else if (name === "api.home") message = desk;
      else if (name === "workbench.feed")
        message = { now, week: {}, incomplete: [], rows: desk.features.reviews ? [review] : [] };
      else if (name === "workbench.panel") message = { now, rows: [review], incomplete: [] };
      else if (name === "reviews.detail")
        message = {
          ...review,
          rows: [],
          notes: [],
          stamp: "CHECK",
          fields: { 库房: "W" },
          choices: { return: "退回", approve: "审核通过" },
        };
      else if (name === "scanning.resolve")
        message = { title: "南瓜 <a>", state: "已识别", fields: { 名称: "南瓜" }, button: "查看库存" };
      else assert.fail(name);
      return { ok: true, json: async () => ({ message }) };
    },
  };
  vm.runInNewContext(
    source.slice(0, source.indexOf("  start().catch")) +
      "window.ready=start();window.click=click;window.ui=ui;})();",
    ctx,
  );
  await ctx.window.ready;
  await new Promise((resolve) => setImmediate(resolve));
  const click = async (action, id = "") => {
    await ctx.window.click({ dataset: { do: action, id }, classList: { contains: () => false } });
    await new Promise((resolve) => setImmediate(resolve));
  };
  return { ctx, el, calls, click, prompts };
}

test("five tabs, only available tools and meaningful role defaults", async () => {
  const { el, click, calls } = await mobile();
  for (const title of ["首页", "待办", "扫一扫", "应用", "我的", "常用功能", "申请单 R-1"])
    assert.ok(el.innerHTML.includes(title), title);
  for (const [tab, label] of [
    ["tasks", "搜索待办"],
    ["apps", "实时库存"],
    ["mine", "草稿与同步"],
    ["scan", "开启相机"],
    ["home", "当日已办"],
  ]) {
    await click("ws.tab", tab);
    assert.equal(el.dataset.page, tab);
    assert.ok(el.innerHTML.includes(label), label);
    if (tab === "apps") assert.doesNotMatch(el.innerHTML, /财务核对|采购订单/);
  }
  assert.ok(calls.every((c) => c.method === "GET"));
});

test("review opens in place, requires return reason, cancellation never writes", async () => {
  const { el, click, calls, prompts } = await mobile("?tab=tasks");
  await click("ws.row", "0");
  assert.match(el.innerHTML, /审核通过/);
  assert.equal(calls.find((c) => c.name === "reviews.detail").args.key, "R-1");
  await assert.rejects(() => click("op.decide", "return"), /请填写办理意见/);
  await click("op.decide", "approve");
  assert.match(prompts[0], /审核通过[\s\S]+一食堂[\s\S]+R-1/);
  assert.ok(calls.every((c) => c.method === "GET"));
  await click("back");
  assert.match(el.innerHTML, /待我审批/);
});

test("QR handoff is scoped, escaped and non-posting", async () => {
  const { el, calls } = await mobile("#scan=TGY-FOOD%3AABC");
  const writes = calls.filter((c) => c.method === "POST");
  assert.deepEqual(writes, [
    { name: "scanning.resolve", method: "POST", args: { company, canteen, code: "TGY-FOOD:ABC", photo: "" } },
  ]);
  assert.match(el.innerHTML, /南瓜 &lt;a&gt;/);
  assert.match(el.innerHTML, /继续扫码/);
});

test("a hidden tool or scan does not trigger data access even on direct navigation", async () => {
  const { el, calls, click } = await mobile("?open=reviews#scan=TGY-FOOD%3Ax", { features: {} });
  assert.match(el.innerHTML, /暂无扫码作业权限/);
  await click("ws.open", "reviews");
  assert.ok(calls.every((c) => ["api.options", "api.home", "workbench.feed"].includes(c.name)));
});

test("personal settings only offer active channels and available actions", async () => {
  const { el, click } = await mobile("?tab=mine");
  await click("ws.open", "settings");
  assert.match(el.innerHTML, /审批与复核/);
  assert.match(el.innerHTML, /实时库存/);
  assert.doesNotMatch(el.innerHTML, /采购订单/);
  await click("ws.pin", "inventory");
  assert.match(el.pins.innerHTML, /1 实时库存/);
});
