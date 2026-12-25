const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  vm = require("node:vm");
const source = fs.readFileSync(require.resolve("../public/js/school_organization.js"), "utf8");

function fixture(rights, start = "tree", request = null) {
  const events = {},
    calls = [],
    host = {
      innerHTML: "",
      addEventListener(k, v) {
        events[k] = v;
      },
      removeEventListener(k) {
        delete events[k];
      },
    };
  const frappe = {};
  vm.runInNewContext(source, { frappe });
  const data = {
    departments: [
      { id: "A", title: "采购部", parent: "" },
      { id: "B", title: "<后厨>", parent: "A" },
    ],
    employees: rights.staff
      ? [
          { id: "E", name: "张某", dept: "B", status: "Active", joined: "2026-10-01" },
          { id: "F", name: "李某", dept: "", status: "Active", joined: "2026-12-01" },
        ]
      : [],
    jobs: [],
    leads: {},
    today: "2026-12-24",
    rights,
    ding: rights.integration
      ? { rows: [{ id: "1", title: "厨房", state: "待确认", suggestion: "B" }], synced: "2026-12-22" }
      : undefined,
  };
  const call = async (method, args, post) => {
    calls.push({ method, args, post });
    return request ? request(data) : method === "organization.overview" ? data : [];
  };
  const app = frappe.tjyOrganization({
    host,
    company: "甲校",
    start,
    day: data.today,
    call,
    esc: (v) => String(v ?? "").replaceAll("<", "&lt;"),
    empty: (v) => v,
  });
  const click = (org, ref) => events.click({ target: { closest: () => ({ dataset: { org, ref } }) } });
  return { app, host, events, calls, click };
}
test("只有部门读取权限时不渲染人员、写入或钉钉入口", async () => {
  const { app, host, click } = fixture({ view: true }, "staff");
  await app.load();
  assert.match(host.innerHTML, /采购部/);
  assert.doesNotMatch(host.innerHTML, /员工档案|直属人数|新增部门|员工考勤|钉钉|<后厨>/);
  await click("select", "A");
  assert.match(host.innerHTML, /&lt;后厨>/);
  assert.doesNotMatch(host.innerHTML, /编辑部门|负责人/);
});
test("选择部门筛选直属成员，未分配、出勤、记录和比对不触发写入", async () => {
  const { app, host, calls, click } = fixture({
    staff: true,
    manage: true,
    transfer: true,
    hire: true,
    attendance: true,
    integration: true,
  });
  await app.load();
  await click("select", "B");
  assert.match(host.innerHTML, /张某/);
  assert.doesNotMatch(host.innerHTML, /李某/);
  await click("detail", "history");
  assert.equal(calls.at(-1).args.department, "B");
  await click("tab", "free");
  assert.match(host.innerHTML, /李某/);
  assert.doesNotMatch(host.innerHTML, /张某/);
  await click("tab", "attendance");
  assert.match(host.innerHTML, /当日名册 2 人 · 已提交 0 人 · 仅草稿 0 人 · 未登记 2 人/);
  assert.equal(calls.at(-1).args.day, "2026-12-24");
  await click("tab", "ding");
  assert.match(host.innerHTML, /选择部门/);
  assert.match(host.innerHTML, /待确认/);
  assert.ok(calls.every((c) => !c.post && c.args.company === "甲校"));
});
test("切换学校后，前一个学校的异步响应不会覆盖新页面", async () => {
  let finish;
  const { app, host, events } = fixture(
    { view: true },
    "tree",
    (res) =>
      new Promise((resolve) => {
        finish = () => resolve(res);
      })
  );
  const loading = app.load();
  app.dispose();
  finish();
  await loading;
  assert.equal(host.innerHTML, "");
  assert.deepEqual(Object.keys(events), []);
});
