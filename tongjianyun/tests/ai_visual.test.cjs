const test = require("node:test");
const assert = require("node:assert/strict");
const ui = require("../tongjianyun_visual/page/ai_visual/ai_visual.js");
const sidebar = require("../tongjianyun_visual/sidebar/ai_视觉核验中心/ai_视觉核验中心.json");
const page = require("../tongjianyun_visual/page/ai_visual/ai_visual.json");
global.frappe = { utils: { icon: (name) => '<svg data-icon="' + name + '"></svg>' } };
const slots = ["早餐", "早点", "午餐", "午点", "晚餐"];
const now = "2026-12-25";
const bad = '<img src=x onerror="test">';
const q = { page: 0, size: 10 };
const student = {
  scene: "班级就餐",
  day: now,
  label: bad,
  batch: "b",
  meal: "早餐",
  reported: 0,
  detected: null,
  shots: 1,
  valid: 0,
  id: "key1",
  difference: null,
  issue: true,
  can_note: true,
  can_review: false,
  history: [],
  status: "待核实",
  evidence: [],
};
const cfg = {
  staff: false,
  meal: false,
  daily: 5,
  monthly: 100,
  keep: 3,
  records: 90,
  roster: {},
  fallback: false,
  weekdays: [1],
  service_days: [1],
  samples: 3,
  interval: 3,
  spread: 1,
  cameras: {
    p: { enabled: true, scene: "班级就餐", area: [0, 0, 100, 100], masks: [[15, 0, 30, 10]], batch: "b" },
  },
  times: Object.fromEntries(slots.map((k) => [k, { enabled: true, start: "07:30", duration: 15 }])),
  min_score: 90,
  grace: 5,
  debounce: 90,
  start: "08:00",
  end: "17:00",
};
const settings = {
  cfg,
  approval: {},
  cameras: [{ id: "p", label: bad, zone: bad }],
  groups: { b: bad },
  people: [{ id: "p1", label: bad }],
};
const common = {
  site: "s",
  co: bad,
  sites: [{ id: "s", label: bad, company: bad }],
  capabilities: { staff: true, meals: true, manage: true },
  usage: {
    provider: true,
    daily: 0,
    monthly: 0,
    limits: { daily: 5, monthly: 50 },
    calls: 0,
    unknown: 0,
    held: 0,
  },
  health: {},
  now,
  first: now,
  last: now,
  rows: [student],
  summary: {},
  latest: [student],
  meals: [],
};

test("导航、路由、页面权限一致", () => {
  assert.equal(page.name, "ai-visual");
  assert(!page.roles.some((r) => ["All", "Guest", "家长"].includes(r.role)));
  assert.equal(ui.ROUTES.length, 28);
  assert.deepEqual(
    ui.ROUTES.map((r) => r.slice(0, 2)),
    sidebar.items.map((r) => [r.route || "", r.label]),
  );
  assert.equal(new Set(ui.ROUTES.map((r) => r[0])).size, 28);
});
test("所有视图渲染受限内容且编码动态文字", () => {
  for (const [tab, title] of ui.ROUTES) {
    const d = { ...common, tab };
    if (["devices", "captures", "phone", "online"].includes(tab))
      d.terminal = {
        devices: [{ id: bad, label: bad }],
        records: [{ device: bad, state: bad }],
        patrol: true,
      };
    if (["cameras", "zones", "rules", "schedule", "privacy"].includes(tab)) d.settings = settings;
    const html =
      ui.controls(d, now) +
      ui.body(d, q) +
      (d.terminal || d.settings || tab === "accuracy" ? "" : ui.table(d, d.rows, q));
    assert(html.includes(title), tab);
    assert(!html.includes(bad), tab);
    assert(!html.includes('type="file"'));
    assert(!html.includes('type="password"'));
  }
});
test("无管理权限的工作台不显示设备、费用和员工入口", () => {
  const d = { ...common, tab: "", capabilities: { meals: true } };
  const html = ui.body(d, q);
  for (const tab of ["rules", "cameras", "privacy", "usage", "staff", "events"])
    assert(!html.includes('data-arg="' + tab + '"'));
  assert(html.includes('data-arg="classes"'));
});
test("空白工作台仅在存在可见数据时提供最近日期", () => {
  const d = { ...common, tab: "", rows: [], latest: [], recent: "2026-12-22" };
  assert(ui.body(d, q).includes("查看最近记录 · 12-22"));
  assert(!ui.body({ ...d, recent: null }, q).includes('data-act="recent"'));
});
test("跨日下钻展示起止日期，单日导出也保留日期", () => {
  for (const tab of ["staff", "meals"]) {
    const d = { ...common, tab, first: "2026-12-21" };
    assert(ui.controls(d, now).includes("结束日期"));
    assert(ui.table(d, d.rows, q).includes("日期"));
    assert(!ui.controls({ ...d, first: now }, now).includes("结束日期"));
    assert(ui.exportCSV({ ...d, first: now }, d.rows).includes("2026-12-25"));
  }
});
test("只看本班的教师可以补充说明，不能直接改人数", () => {
  const form = ui.reviewForm(student);
  assert(form.includes("提交说明"));
  assert(!form.includes('name="count"'));
  assert(form.includes("教师反馈</dt><dd>0"));
  assert(form.includes("视觉人数</dt><dd>—"));
  assert(!form.includes(bad));
  assert(!form.includes("重新采样"));
  assert(ui.reviewForm({ ...student, can_review: true }).includes('name="count"'));
  assert(
    !ui.reviewForm({ ...student, can_review: true, action: "确认人数", final: 0 }).includes('name="count"'),
  );
});
test("启用检查分别指出网关、授权、班次和单向通道的缺口", () => {
  const d = { ...common, tab: "privacy", settings };
  const html = ui.body(d, q);
  assert(html.includes("启用前检查"));
  assert(html.includes("1 个点位缺少采集账号绑定"));
  assert(html.includes("授权 0/1 人"));
  assert(html.includes("已关联 1 个班级"));
  const staff = { ...cfg, cameras: { p: { scene: "教职工", enabled: true, direction: "入岗" } } };
  const h = ui.body({ ...d, settings: { ...settings, cfg: staff } }, q);
  assert(h.includes("缺少另一方向"));
});
test("查看到离岗依据、纠正通行时不呈现照片和未授权档案", () => {
  const pass = { ...student, scene: "通行", choices: [{ label: bad, id: "e" }], can_review: true };
  const form = ui.reviewForm(pass);
  assert(form.includes("确认通行"));
  assert(!form.includes("<img "));
  assert(!form.includes(bad));
  const daily = ui.reviewForm({ ...student, scene: "教职工", can_review: true, evidence: [pass] });
  assert(daily.includes("核对通行"));
  assert(daily.includes("确认考勤"));
});
test("筛选与导出只包含当前可见行，防止表格公式注入", () => {
  const values = [
    { ...student, label: " =2+3" },
    { ...student, batch: "other", meal: "午餐", label: "别班" },
  ];
  const rows = ui.filterRows(values, { batch: "b", search: "2+3", meal: "早餐" });
  assert.equal(rows.length, 1);
  const csv = ui.exportCSV({ tab: "meals" }, rows);
  assert(csv.startsWith("\uFEFF"));
  assert(csv.includes("' =2+3"));
  assert(!csv.includes("别班"));
  assert(!csv.includes("null"));
  assert(csv.includes('"0"'));
});
test("日期范围支持闰月、跨年、截止今天", () => {
  assert.deepEqual(ui.monthRange("2024-02", now), ["2024-02-01", "2024-02-29"]);
  assert.deepEqual(ui.monthRange("2026-12", now), ["2026-12-01", now]);
  assert.equal(ui.day("2026-12-31", 1), "2027-01-01");
});
test("百分比区域不可越界或为空", () => {
  assert.deepEqual(ui.box([35, 10, 65, 80]), [35, 10, 65, 80]);
  for (const b of [
    [1, 1, 100, 10],
    [0, 0, 0, 10],
    [10.7, 10, 3, 4],
  ])
    assert.throws(() => ui.box(b));
});

test("影像按需加载，管理页及通行抽屉不内嵌内容，转义授权名单", () => {
  const row = {
    ...student,
    scene: "通行",
    id: "eid",
    source: "source",
    label: bad,
    choices: [],
    can_review: true,
    media: { photo: "2026-12-26 00:00", video: "2026-12-26 00:00" },
  };
  const view = ui.table({ ...common, tab: "events" }, [row], q) + ui.reviewForm(row);
  assert.match(view, /show-video/);
  assert.match(view, /show-photo/);
  assert.doesNotMatch(view, /base64/);
  assert(!view.includes(bad));
  const policy = { mode: "video", automatic: true, photo: 2, video: 1 };
  const html = ui.body(
    {
      ...common,
      tab: "storage",
      storage: {
        policy,
        ready: { ...policy, missing: 1 },
        people: [{ label: bad, id: "p" }],
        supported: true,
        stats: { photo: 2, video: 1 },
        size: 50,
      },
    },
    q,
  );
  assert.match(html, /1 人未覆盖/);
  assert.match(html, /登记单独授权/);
  assert(!html.includes(bad));
});
