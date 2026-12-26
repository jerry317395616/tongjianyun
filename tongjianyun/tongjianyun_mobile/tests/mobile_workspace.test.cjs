const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

const source = ["workspace", "scanner", "planning", "office", "tools", "assistant", "mobile_work"]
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
async function mobile(query = "", extra = {}, panels = {}) {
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
      else if (name === "workbench.panel")
        message = panels[args.key || args.kind] || { now, rows: [review], incomplete: [] };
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

test("weekly public preview is scoped, escaped and requires an explicit public confirmation", async () => {
  const panel = {
    stamp: "v",
    editable: true,
    can_publish: true,
    name: "PV",
    start: "2026-12-21",
    meals: [{ date: "2026-12-21", slot: "早餐", menu: "<b>米粥</b>" }],
    extras: {
      daily: { "2026-12-21": [{ title: "钙", value: 14, unit: "mg", estimated: true }] },
      images: { "2026-12-21|早餐": { food: "https://foreign.example/food.png" } },
    },
  };
  const { el, click, calls, prompts } = await mobile(
    "",
    { features: { publication: "食谱公示", today_menu: "今日食谱" } },
    { publication: panel },
  );
  await click("ws.open", "publication");
  assert.match(el.innerHTML, /&lt;b&gt;米粥/);
  assert.match(el.innerHTML, /钙 14 mg（估算）/);
  assert.doesNotMatch(el.innerHTML, /foreign\.example/);
  await assert.rejects(() => click("op.plan-publish"), /勾选确认/);
  await click("op.plan-save");
  assert.match(prompts[0], /仅保存公示草稿/);
  assert.ok(calls.every((c) => c.method === "GET"));
});

test("a previously converted RFQ cannot display the create-order action", async () => {
  const { ctx } = await mobile();
  const panel = {
    stamp: "v",
    name: "RFQ",
    quotes: [],
    lines: [],
    orders: ["PO"],
    preview: { orders: [], rows: 5, past_due: 1 },
    award: "B",
    today,
  };
  const render = (p) => ctx.window.ui.tools.view("supply", p);
  assert.doesNotMatch(render(panel), /生成采购订单草稿/);
  const html = render({ ...panel, orders: [] });
  assert.match(html, /已确认到货日/);
  assert.match(html, /生成采购订单草稿/);
  assert.match(html, /min="2026-12-26"/);
});

test("hands off procurement to an authorized buyer without sending the RFQ", async () => {
  const { el, click, calls } = await mobile(
    "",
    { features: { supply: "采购与配送" } },
    {
      supply: { rows: [{ open_key: "dispatch/D", title: "待询价" }] },
      "dispatch/D": {
        editor: "dispatch",
        request: "R",
        name: "D",
        stamp: "V",
        title: "食材",
        today,
        lines: [{ title: "米", qty: 1, unit: "kg" }],
        vendors: { V1: "供应商 <a>" },
      },
    },
  );
  await click("ws.open", "supply");
  await click("op.row", "0");
  assert.match(el.innerHTML, /保存询价草稿/);
  assert.match(el.innerHTML, /供应商 &lt;a&gt;/);
  assert.doesNotMatch(el.innerHTML, /开放门户报价/);
  await assert.rejects(() => click("op.plan-create"), /截止时间/);
  assert.ok(calls.every((c) => c.method === "GET"));
});

test("finance and employee editors require the displayed basis and a valid choice", async () => {
  const { ctx, click, el, calls, prompts } = await mobile(
    "",
    { features: { funds: "财务核对", staff: "人员" } },
    {
      funds: { rows: [{ title: "A", open_key: "new/s" }] },
      "new/s": {
        editor: "settlement",
        stamp: "s",
        supplier: "A",
        period: "2026-12",
        eligible: true,
        lines: [{ item_name: "米", quantity: 4, uom: "Kg", purchase_receipt: "R" }],
      },
      staff: { hire: true, rows: [] },
      hire: {
        editor: "hire",
        stamp: "v",
        person: {},
        today,
        depts: { D: "教务" },
        jobs: {},
        genders: { F: "女" },
      },
    },
  );
  await click("ws.open", "funds");
  await click("op.row", "0");
  assert.match(el.innerHTML, /生成对账草稿/);
  await click("op.office-reconcile");
  assert.match(prompts[0], /从 1 行验收记录生成对账草稿/);
  await click("back");
  await click("back");
  await click("ws.open", "staff");
  await click("op.office-add");
  assert.match(el.innerHTML, /不开通账号/);
  await assert.rejects(() => click("op.office-person"), /请选择所属部门/);
  assert.doesNotMatch(ctx.window.ui.tools.view("staff", { rows: [], hire: false }), /新增在职员工/);
  assert.ok(calls.every((c) => c.method === "GET"));
});

test("a foreign school QR never triggers the scanner and future plans return to today", async () => {
  const wrong = await mobile("?company=foreign#scan=TGY-FOOD%3AX");
  assert.ok(!wrong.calls.some((x) => x.name === "scanning.resolve"));
  const { ctx, click, calls } = await mobile("", { features: { nutrition: "营养分析" } });
  const ui = ctx.window.ui;
  await ui.open("nutrition", "", { day: "2026-12-28" });
  assert.equal(ui.get().place.day, "2026-12-28");
  await click("back");
  assert.equal(ui.get().place.day, today);
  assert.ok(calls.every((x) => x.method === "GET"));
});

test("desktop events match the latest scoped inbox before opening, never deciding a review", async () => {
  const link = (task, school = company) =>
    "?" + new URLSearchParams({ company: school, canteen, tab: "tasks", task });
  const active = await mobile(link(review.event));
  assert.match(active.el.innerHTML, /审核通过/);
  assert.equal(active.calls.filter((c) => c.name === "workbench.feed").length, 1);
  assert.equal(active.calls.find((c) => c.name === "reviews.detail").args.key, "R-1");
  assert.ok(active.calls.every((c) => c.method === "GET"));
  for (const stale of [
    link("1".repeat(24)),
    link(review.event, "别校"),
    link("R-1"),
    "?tab=tasks&task=" + review.event,
  ]) {
    const { calls, el } = await mobile(stale);
    assert.equal(el.dataset.page, "tasks");
    assert.ok(!calls.some((c) => c.name === "reviews.detail"));
    assert.ok(calls.every((c) => c.method === "GET"));
  }
});

test("a dated task restores the original business date even after switching between planning screens", async () => {
  const original = "2026-12-25",
    monday = "2026-12-21";
  const { ctx, click, calls } = await mobile(
    "?day=" + original,
    { features: { publication: "食谱公示", nutrition: "营养分析" } },
    { publication: { meals: [], start: monday } },
  );
  const ui = ctx.window.ui;
  await ui.ws.rowClick({ kind: "publication", day: monday }, false);
  assert.equal(ui.get().place.day, monday);
  await ui.open("nutrition", "", { day: "2026-12-28" });
  assert.equal(ui.get().place.day, "2026-12-28");
  await click("back");
  assert.equal(ui.get().place.day, original);
  assert.equal(ui.get().tab, "home");
  await click("ws.today");
  assert.equal(ui.get().place.day, today);
  assert.ok(calls.every((c) => c.method === "GET"));
});

test("overnight workbench follows site date without changing explicit history or an open form", async () => {
  const tomorrow = "2026-12-27",
    nextClock = tomorrow + " 00:01:00";
  const current = await mobile();
  const ui = current.ctx.window.ui;
  await ui.open("today_menu");
  Object.assign(ui.get().desk, { now: nextClock, date: tomorrow });
  await ui.reload();
  assert.equal(ui.get().place.day, today);
  await current.click("back");
  assert.equal(ui.get().place.day, tomorrow);
  assert.equal(ui.get().opt.today, tomorrow);
  assert.equal(current.calls.filter((x) => x.name === "workbench.feed").at(-1).args.day, tomorrow);
  const original = "2026-12-22";
  const archive = await mobile("?day=" + original, { now: nextClock, date: original });
  assert.equal(archive.ctx.window.ui.get().place.day, original);
  assert.equal(archive.ctx.window.ui.get().opt.today, tomorrow);
  assert.equal(archive.calls.find((x) => x.name === "api.home").args.day, original);
});
