const test = require("node:test");
const assert = require("node:assert/strict");
const ui = require("../tongjianyun_patrol/page/ai_patrol/ai_patrol.js");
const sidebar = require("../tongjianyun_patrol/sidebar/ai_智能巡检中心/ai_智能巡检中心.json");
global.frappe = { utils: { icon: (name) => '<i data-ico="' + name + '"></i>' } };
const school = {
  id: "s1",
  title: "餐厅 <b>",
  company: "测试园",
  can: { manage: true, images: true, live: true, video: true, patrol: true, handle: true },
};
const cam = {
  id: "p1",
  label: "第一路",
  zone: "备餐间",
  state: "就绪",
  scheduled: true,
  active: true,
  disabled: false,
};
const plan = {
  start: "08:00",
  end: "17:00",
  interval: 60,
  quiet: 2,
  crop: [10, 10, 90, 90],
  masks: [[20, 20, 30, 30]],
  rule_ids: [],
};
const settings = {
  config: {
    daily: 5,
    monthly: 60,
    keep_days: 2,
    repeat_minutes: 0,
    cameras: { p1: plan },
    alert_users: [],
    notify: [],
    rules: [{ title: "防护", risk: "一般", enabled: true, prompt: "<script>alert(1)</script>", id: "ppe" }],
  },
  cameras: [cam],
  recipients: [],
};
const summary = {
  done: 0,
  planned: 0,
  rate: null,
  normal: 0,
  alarms: 0,
  confirmed: 0,
  pending: 0,
  high: 0,
  closed: 0,
  false: 0,
  unknown: 0,
  errors: 0,
  held: 0,
  late: 0,
};
const data = {
  site: "s1",
  sites: [school],
  start: "2026-12-25",
  end: "2026-12-25",
  today: "2026-12-25",
  now: "2026-12-25 11:00:10",
  ready: true,
  enabled: false,
  page: 1,
  size: 20,
  rows: [],
  total: 0,
  tabs: sidebar.items.map((x) => x.route || ""),
  cameras: [],
  usage: {
    daily: 0.001,
    monthly: 0.001,
    pending: 0,
    unknown: 0,
    calls: 1,
    tokens_in: 12,
    tokens_out: 3,
    limits: { daily: 5, monthly: 60 },
  },
  analysis: { summary, days: [], schools: [], types: [], zones: [], recurring: [] },
};
test("every sidebar route renders with an empty installation", () => {
  assert.equal(new Set(data.tabs).size, 16);
  for (const item of sidebar.items) {
    const v = item.route || "";
    assert.equal(ui.tab(["ai-patrol", v]), v);
    const output = ui.render(
      { ...data, ...(["cameras", "rules", "policy", "usage", "notify"].includes(v) ? { settings } : {}) },
      v,
      {},
      4,
      0,
    );
    assert.ok(output.includes(item.label), v);
    assert.doesNotMatch(output, /<script>|<b><\/option>|undefined|NaN/);
  }
  assert.equal(ui.tab(["ai-patrol", "__proto__"]), "");
});
test("home links to synthetic tests and camera enrollment without inventing a success rate", () => {
  const html = ui.render(data, "", {}, 4, 0);
  assert.match(html, /从一次图片检测开始/);
  assert.match(html, /接入摄像头/);
  assert.match(html, /巡检正常率<\/span><strong>—/);
  assert.match(html, /data-op="manual"[^>]*disabled/);
  assert.doesNotMatch(html, /<video/);
  assert.equal(ui.percent(0), "0.0%");
  assert.ok(ui.money(0.00001234).includes("000012"));
});
test("live wall paginates, counts only scheduled points, and requires a gateway for streams", () => {
  const cameras = Array.from({ length: 11 }, (_, i) => ({ ...cam, id: "p" + i, label: "位置" + i }));
  const html = ui.render({ ...data, cameras, enabled: true }, "live", {}, 9, 0);
  assert.equal((html.match(/<video/g) || []).length, 9);
  assert.match(html, /data-op="play"[^>]*disabled/);
  assert.match(html, /data-op="switch"/);
  assert.doesNotMatch(html, /位置10/);
  const after = ui.render({ ...data, cameras, enabled: true }, "live", {}, 9, 9);
  assert.equal((after.match(/<video/g) || []).length, 2);
  const quiet = ui.render({ ...data, cameras: [{ ...cam, scheduled: false }], enabled: true }, "live", {}, 4, 0);
  assert.match(quiet, /授权|时段外/);
  assert.match(quiet, /data-op="manual"[^>]*disabled/);
});
test("image controls and alarm actions do not appear for a count-only supervisor", () => {
  const limited = { ...school, can: {} };
  const html = ui.render(
    { ...data, cameras: [cam], sites: [limited], tabs: ["", "stats", "alarms"] },
    "",
    {},
    4,
    0,
  );
  assert.doesNotMatch(html, /data-op="(manual|play)"|<video|接入摄像头/);
  const drawer = ui.alarmContent({ kind: "疑似", actions: [], images: false }, limited, data.today);
  assert.doesNotMatch(drawer, /<img|data-form="decision"|提交整改/);
});
test("model text and operator entries render as text, decisions wait for evidence", () => {
  const value = '<img src="oops" onerror="alert(1)">';
  const html = ui.taskContent(
    {
      kind: "图片测试",
      frames: [],
      checks: [],
      state: "已完成",
      costs: [],
      result: { summary: value, rounds: [[{ status: "正常", reason: value }]] },
    },
    school.can,
  );
  assert.doesNotMatch(html, /<img src=/);
  assert.match(html, /&lt;img/);
  const a = ui.alarmContent(
    { images: true, kind: value, actions: ["确认", "误报"], history: [], observations: [] },
    school,
    data.today,
  );
  assert.match(a, /data-proof="抓拍"/);
  assert.match(a, /value="确认"[^>]*disabled/);
  assert.doesNotMatch(a, /<img src=/);
});
test("ROI validation accepts Chinese separators, rejects empty and inverted areas", () => {
  assert.deepEqual(ui.parseRects("10，20，90，80；0 0 5 5"), [
    [10, 20, 90, 80],
    [0, 0, 5, 5],
  ]);
  for (const a of ["100,0,100,100", "20,1,10,8", "10,10,50", "-1,0,2,5", "0,0,99,101"])
    assert.throws(() => ui.parseRects(a));
  assert.match(ui.editPlan(cam, settings), /20,20,30,30/);
});

test("preview requires image rights and a deliberate click, and renders labels as text", () => {
  const row = { id: "one", label: "<svg>", time: "2026-12-25 10:05:06", kind: "鼠患", status: "待确认" };
  const event = { ...data, rows: [row] };
  const enabled = ui.render(event, "", {}, 4, 0);
  assert.match(enabled, /data-op="preview"/);
  assert.doesNotMatch(enabled, /data:image/);
  assert.doesNotMatch(ui.render({ ...event, sites: [{ ...school, can: {} }] }, "", {}, 4, 0), /data-op="preview"/);
  const shot = ui.previewContent([row], { one: "YWJj" });
  assert.match(shot, /data:image\/jpeg;base64,YWJj/);
  assert.match(shot, /&lt;svg&gt;/);
  assert.match(ui.previewContent([row], {}), /图片暂不可用/);
});
test("expired evidence can be documented but no longer promoted from a missing photo", () => {
  const task = {
    kind: "定时",
    frames: [{ at: data.now, available: false }],
    checks: [{ id: "no_hat", title: "工作帽" }],
    state: "待核查",
    costs: [],
    result: {},
  };
  const content = ui.taskContent(task, school.can);
  assert.match(content, /提交核查/);
  assert.doesNotMatch(content, /转预警/);
  task.frames[0].available = true;
  assert.match(ui.taskContent(task, school.can), /转预警/);
});

test("operators can choose the matching photo and see the model evidence number", () => {
  const t = {
    kind: "手动",
    state: "待核查",
    costs: [],
    checks: [{ id: "no_hat", title: "工作帽" }],
    frames: [false, true, true].map((available) => ({ at: data.now, available })),
    result: { rounds: [[{ id: "no_hat", frame: 2, status: "疑似", reason: "复拍一" }]] },
  };
  const html = ui.taskContent(t, school.can);
  assert.match(html, /依据第 2 张/);
  assert.match(html, /name="frame"/);
  assert.match(html, /value="2" selected/);
  assert.doesNotMatch(html, /value="1"/);
  assert.match(html, /value="3"/);
});
