const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync(require.resolve("../public/js/operations_center.js"), "utf8");

test("异常中心默认显示工作台未完成数，已销项可另查，厨房提醒直达未结日", async () => {
  const rows = [
    {title: "厨房日结与领用", state: "需处理", action: {name: "day-24", label: "核对日结"}},
    {title: "待复核问题", state: "待复核", finding: "R1"},
    {title: "历史记录", state: "已销项", finding: "R2"},
  ];
  const data = {rows, date: "2026-12-25"};
  const list = {}, search = {value: ""}, body = {replaceChildren() {}};
  const root = {querySelector: s => s === "input" ? search : list, querySelectorAll: () => []};
  const controls = {"input": {value: data.date}, ".oc-body": body, "[role=status]": {}, "[data-close]": {}, "[data-reload]": {}};
  const box = {
    querySelector: s => controls[s], setAttribute() {}, removeAttribute() {},
    showModal() { this.open = true; }, close() { this.open = false; },
  };
  const document = {querySelector: () => null, createElement: k => k === "dialog" ? box : root, body: {append() {}}};
  const frappe = {call: async req => {
    assert.equal(req.args.date, data.date);
    assert.equal(req.args.canteen, "T");
    return {message: data};
  }};
  vm.runInNewContext(code, {document, frappe});
  let opened;
  await frappe.tjyOperations.open({view: "issues", date: data.date, site: "校内", canteen: "T",
    controls: {issues: "异常中心"}, act: action => { opened = action; }});
  assert.match(root.innerHTML, /待跟进及未销项共 2 项（含整改 1 项）/);
  assert.match(list.innerHTML, /厨房日结与领用/);
  assert.doesNotMatch(list.innerHTML, /历史记录/);
  const click = dataset => root.onclick({target: {closest: () => ({dataset})}});
  await click({filter: "已销项"});
  assert.match(list.innerHTML, /历史记录/);
  await click({filter: "未完成"});
  await click({source: "0"});
  assert.equal(opened.name, "day-24");
  assert.equal(box.open, false);
});
