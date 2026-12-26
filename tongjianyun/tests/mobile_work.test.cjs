const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const project = path.resolve(__dirname, "../tongjianyun_mobile/wechat-mobile");
function mini() {
  let app, page, navigate, warning;
  const load = (name) =>
    vm.runInNewContext(fs.readFileSync(path.join(project, name), "utf8"), {
      App(value) {
        app = value;
      },
      Page(value) {
        page = value;
      },
      getApp: () => app,
      wx: {
        navigateTo({ url }) {
          navigate = url;
        },
        scanCode(o) {
          o.success({ result: app.testCode });
        },
        showToast(o) {
          warning = o.title;
        },
      },
    });
  load("app.js");
  load("pages/work/index.js");
  return {
    open(tab) {
      page.open({ currentTarget: { dataset: { tab } } });
      return navigate;
    },
    scan(code) {
      app.testCode = code;
      page.scan();
      return { navigate, warning };
    },
    portal(tab) {
      load("pages/portal/index.js");
      page.setData = (changes) => Object.assign(page.data, changes);
      page.onLoad({ tab });
      return new URL(page.data.src);
    },
  };
}
test("小程序各入口使用同一个学校作业页面", () => {
  const config = JSON.parse(fs.readFileSync(path.join(project, "app.json")));
  for (const p of config.pages)
    for (const ext of [".js", ".wxml"]) assert.ok(fs.existsSync(path.join(project, p + ext)));
  for (const tab of ["home", "mine", "stock", "photo", "safety"]) {
    const app = mini();
    assert.equal(app.open(tab), "/pages/portal/index?tab=" + tab);
    const url = app.portal(tab);
    assert.equal(url.origin, "https://child.myyr.top");
    assert.equal(url.pathname, "/mobile_work");
    assert.equal(url.searchParams.get("tab"), tab);
  }
  assert.equal(mini().portal("other").search, "?tab=home");
});
test("扫码只携带一次随货码，不自动发起入库操作", () => {
  const app = mini();
  assert.ok(app.scan("https://example.invalid/").warning);
  const code = "TGY-MEAL:abc123456789012345678909899";
  const { navigate } = app.scan(code);
  assert.equal(navigate, "/pages/portal/index?tab=stock");
  const url = app.portal("stock");
  assert.equal(url.search, "?tab=stock");
  assert.equal(new URLSearchParams(url.hash.slice(1)).get("scan"), code);
  assert.equal(app.portal("stock").hash, "");
});

test("补录出库按库房引导核对，已有明细仍可处理", () => {
  const source = fs.readFileSync(path.join(__dirname, "../tongjianyun_mobile/web/mobile_work.js"), "utf8");
  const fragment = source.slice(source.indexOf("  function cart() {"), source.indexOf("  function sourceForm() {"));
  const context = {
    kind: "out", draft: { store: "原料仓", lines: [] },
    panel: { stores: ["原料仓", "厨房仓"], issues: [] },
    desk: { actions: { issue: true, dispatch: false } },
    card: (title, body) => title + body, pick: label => label, hint: value => value, btn: title => title,
    form: (body, label) => body + label, input: label => label, foods: () => "", cartLines: () => "明细",
    proof: () => "拍照",
  };
  vm.runInNewContext(fragment, context);
  const html = context.cart();
  assert.match(html, /库房.*暂无可补录.*查看出库申请/);
  assert.doesNotMatch(html, /查看出库办理|拍照|提交补录|补录原因/);
  context.panel.issues.push({ fields: { 库房: "厨房仓" } });
  context.desk.actions.dispatch = true;
  assert.match(context.cart(), /切换库房.*查看出库办理/);
  context.draft.store = "厨房仓";
  assert.match(context.cart(), /拍照.*提交补录/);
  context.draft.lines.push({ code: "面粉" });
  context.panel.issues = [];
  assert.match(context.cart(), /已选食材 · 1明细/);
});
