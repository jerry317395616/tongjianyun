const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const mobileSource = ["workspace","scanner","planning","office","tools","assistant","mobile_work"].map((name) =>
  fs.readFileSync(path.join(__dirname, "../tongjianyun_mobile/web", name + ".js"), "utf8")
).join("\n;\n");
const schoolSource = fs.readFileSync(path.join(__dirname, "../tongjianyun_school/page/school_center/school_center.js"), "utf8");
const company = "青禾 & 北园", canteen = "C02", day = "2026-12-22", today = "2026-12-26";
const now = today + " 08:43:00";
const issue = { id: "req1", day, title: "领用", state: "待核对补录", review_issue: true, candidate:"SE-1", fields: { 库房: "原料仓", 食材: "米", 申请量: 12, 单位: "Kg" }, version:now, actions: [] };

async function mobile(row = issue) {
  const el = { setAttribute() {}, removeAttribute() {}, addEventListener() {}, dataset: { account: "actor" } };
  const location = new URL("https://example.test/mobile_work");
  const calls = [];
  const ctx = {
    URL, URLSearchParams, location, navigator: { onLine: true }, crypto: { randomUUID: () => "uuid" },
    document: { querySelector: () => el, createElement: () => el, body: { append() {} }, addEventListener() {} },
    window: { addEventListener() {}, scrollTo() {}, top: { location: {
      assign(url) { ctx.target = new URL(url, location); },
    } } },
    setInterval() {}, clearTimeout, setTimeout,
    fetch: async (url, req) => {
      assert.equal(req.method, "GET");
      const { pathname, searchParams: q } = new URL(url, location);
      const method = pathname.split(".").pop();
      calls.push(Object.fromEntries(q));
      let message;
      if (method === "options")
        message = { user: "actor", today, roles: ["库管"], schools: { [company]: { [canteen]: "第二食堂" } } };
      else if (method === "home")
        message = { actions: { dispatch: "出库办理", issue: "出库申请", orders: "采购订单" }, now,
          tasks: [{ title: "日管控待核对", kind: "daily", count: 1, duty: "食品安全员", day: today, off_service: true }], recent: [] };
      else if (method === "issue_match") {
        assert.equal(q.get("day"),day);
        assert.equal(q.get("key"),row.id);
        assert.equal(q.get("version"),row.version);
        message={entry:"SE-1",date:today};
      }
      else if (method === "panel")
        message = q.get("kind") === "dispatch" ? { now, rows: [row] }
          : q.get("key") === "history30" ? { now, order_start: "2026-11-27", rows: [{id: "PUR-1", title: "历史订单"}] }
          : { now, rows: [] };
      else assert.fail(method);
      return { ok: true, json: async () => ({message}) };
    },
  };
  vm.runInNewContext(mobileSource.slice(0, mobileSource.indexOf("  start().catch")) +
    "window.ready = start(); window.click = click;})();", ctx);
  await ctx.window.ready;
  ctx.click = (action, id) => ctx.window.click({ dataset: { do: action, id }, classList: { contains: () => false } });
  return { ctx, el, calls };
}

function legacyLink() {
  const url = new URL("https://example.test/desk/学校管理中心/school-center/stock");
  url.search = new URLSearchParams({tjy_company:company,tjy_canteen:canteen,tjy_day:day,tjy_issue:issue.id});
  return url;
}

async function school(target, { stock = true, candidate = "SE-1" } = {}) {
  const page = {}, wrapper = {}, calls = [], alerts = [], nodes = {};
  const el = {
    addEventListener() {},
    querySelector: (key) => key.startsWith("[data-") ? nodes[key] ??= {} : null,
    append(dialog) { nodes.dialog = dialog; },
  };
  const window = { location: target, history: { replaceState(_state, _title, url) { nodes.cleaned = url; } } };
  const frappe = {
    pages: { "school-center": page }, router: { on() {} },
    get_route: () => ["school-center", "stock"], show_alert: (msg) => alerts.push(msg),
    ui: { make_app_page: () => ({ main: { empty: () => ({ append() {} }) } }) },
    call: async (req) => {
      assert.equal(req.type, "GET");
      calls.push(req.args);
      if (req.method.endsWith(".options")) return {message: {today, schools: [
        {name: "默认学校", sites:[{name: "C01"}]}, {name: company, sites:[{name:"C00"}, {name:canteen}]},
      ]}};
      if (req.method.endsWith(".dashboard")) return {message: {
        now, areas: [{key: "stock", title: "库存管理", links: []}], reports: {},
        registers: { issue: {area: "stock", fields: [], label: "出库申请", stock} },
      }};
      assert.equal(req.method, "tongjianyun.tongjianyun_school.registers.read");
      return {message: {options: {}, rows: ["req2", "req1"].map((key) => ({
        key, day, state: "已审核", version: now, history: [], values: {}, stock_status: "待核对补录", candidate,
      }))}};
    },
  };
  vm.runInNewContext(schoolSource, { URLSearchParams, window, frappe, document: {
    createElement: (tag) => tag === "dialog" ? { showModal() {}, addEventListener() {} } : el,
  }});
  page.on_page_load(wrapper);
  await page.on_page_show(wrapper);
  return { el, nodes, calls, alerts };
}

test("历史补录只能定位同校食堂的原申请，日期取申请日，不自动关联或出库", async () => {
  const { ctx, el } = await mobile();
  assert.match(el.innerHTML, /2026-12-26 · 食品安全员 · 园历未排餐/);
  await ctx.click("open", "dispatch");
  assert.match(el.innerHTML, /核对原申请/);
  assert.doesNotMatch(el.innerHTML, /确认出库/);
  await ctx.click("review-issue", "0");
  assert.equal(ctx.target,undefined);
  assert.match(el.innerHTML,/核对历史补录/);
  assert.match(el.innerHTML,/匹配凭证 SE-1/);
  assert.doesNotMatch(el.innerHTML,/确认出库|实际出库量/);
  const {calls, nodes} = await school(legacyLink());
  assert.equal(calls[1].company, company);
  assert.equal(calls[1].canteen, canteen);
  assert.equal(calls[2].start, day);
  assert.equal(calls[2].end, day);
  assert.equal(calls[2].kind, "issue");
  assert.match(nodes.dialog.innerHTML, /出库申请 · req1/);
  assert.match(nodes.dialog.innerHTML, /核对并关联/);
  assert.doesNotMatch(nodes.dialog.innerHTML, /生成出库草稿/);
  assert.doesNotMatch(nodes.cleaned, /tjy_issue/);
});

test("跨校、越权、状态变更和不存在的申请都不能直接打开", async () => {
  const {ctx} = await mobile();
  await ctx.click("open", "dispatch");
  await ctx.click("review-issue", "0");
  assert.equal(ctx.target,undefined);
  ctx.target = legacyLink();
  const denied = await school(ctx.target, {stock:false});
  assert.equal(denied.calls.length, 2);
  const changed = await school(ctx.target, {candidate:""});
  assert.ok(!changed.nodes.dialog && changed.alerts.length);
  ctx.target.searchParams.set("tjy_issue", "req-other");
  assert.equal((await school(ctx.target)).nodes.dialog, undefined);
  ctx.target.searchParams.set("tjy_canteen", "C01");
  assert.equal((await school(ctx.target)).calls.length, 1);
  const blocked = await mobile({...issue, review_issue:false});
  await blocked.ctx.click("open", "dispatch");
  assert.doesNotMatch(blocked.el.innerHTML, /核对原申请|确认出库/);
});

test("订单空态说明日期口径，可直接切到近30天并在原范围返回", async () => {
  const {ctx, el, calls} = await mobile();
  await ctx.click("open", "orders");
  assert.match(el.innerHTML, /此前未收齐的有效订单/);
  assert.match(el.innerHTML, /可查看近30天/);
  await ctx.click("order-period","history30");
  assert.match(el.innerHTML, /2026-11-27 至 2026-12-26/);
  assert.match(el.innerHTML, /PUR-1/);
  assert.equal(calls.at(-1).canteen, canteen);
  assert.equal(calls.at(-1).company, company);
  await ctx.click("back");
  assert.match(el.innerHTML, /可查看近30天/);
});
