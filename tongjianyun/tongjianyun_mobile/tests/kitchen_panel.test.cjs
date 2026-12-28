// The production panel must never include an untouched suspended meal in a save.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const js = fs.readFileSync(path.join(__dirname, "../web/tools.js"), "utf8");

function fixture() {
  const form = {}, sent = [];
  const window = { tjyMobilePlanning: () => ({}), tjyMobileOffice: () => ({}) };
  vm.runInNewContext(js, { window, navigator: { onLine: true }, confirm: () => true });
  const panel = {
    key: "day", can_write: true, version: "v", rows: [
      { title: "早餐", planned: 30, actual: null, reason: "", state: "待填报" },
      { title: "晚餐", planned: 0, actual: null, reason: "", suspended: true,
        stop_reason: "全日制园不供晚餐", state: "待确认停供" },
    ],
  };
  const state = { panel, desk: {}, kind: "kitchen", place: { company: "S", canteen: "C" },
    opt: { schools: { S: { C: "食堂" } } } };
  const tools = window.tjyMobileTools({
    get: () => state, q: (k) => form[k.split('"')[1]], e: (s) => s ?? "",
    btn: (s) => s, ws: { section: (_, body) => body }, hint: (s) => s,
    rpc: async (_, args) => { sent.push(JSON.parse(args.data)); return {}; },
    tell() {}, open() {}, changed() {}, fail(msg) { throw Error(msg); },
  });
  form["reason-1"] = { value: panel.rows[1].stop_reason };
  return { panel, tools, form, sent, save: () => tools.click("kitchen", "counts") };
}

test("save breakfast only, and require separate explicit stop", async () => {
  const { tools, panel, form, sent, save } = fixture();
  const html = tools.view("kitchen", panel);
  assert.match(html, /确认晚餐停供/);
  assert.doesNotMatch(html, /实际人数 · 计划 0 人/);
  await assert.rejects(save(), /请填写实供人数/);
  form["actual-0"] = { value: "30" };
  await save();
  assert.deepEqual(sent[0].meals, [{ slot: "早餐", actual: 30, reason: "" }]);
  delete form["actual-0"];
  form["stop-1"] = { checked: true };
  await save();
  assert.deepEqual(sent[1].meals, [{ slot: "晚餐", actual: 0, reason: "全日制园不供晚餐" }]);
});

test("conflicting confirmations and missing reasons do not submit", async () => {
  const { form, sent, save } = fixture();
  form["stop-1"] = { checked: true };
  form["reason-1"].value = "";
  await assert.rejects(save(), /停供原因/);
  form["actual-1"] = { value: "2" };
  await assert.rejects(save(), /不能同时/);
  form["stop-1"].checked = false;
  await assert.rejects(save(), /变更原因/);
  assert.equal(sent.length, 0);
  form["change-1"] = { value: "核实临时供餐" };
  await save();
  assert.deepEqual(sent[0].meals, [{ slot: "晚餐", actual: 2, reason: "核实临时供餐" }]);
});
