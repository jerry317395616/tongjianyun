const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const school = path.resolve(__dirname, "../tongjianyun_school");
const source = fs.readFileSync(path.join(school, "page/school_center/school_center.js"), "utf8");
const sidebar = JSON.parse(
  fs.readFileSync(path.join(school, "sidebar/学校管理中心/学校管理中心.json"), "utf8")
);

test("独立模块的入口与分组保持一致", () => {
  assert.equal(new Set(sidebar.items.map((x) => x.route || "home")).size, 13);
  assert.ok(sidebar.items.every((x) => x.link_to === "school-center" && x.link_type === "Page"));
  const env = { frappe: {}, module: { exports: {} } };
  vm.runInNewContext(fs.readFileSync(path.join(school, "../public/js/suite_navigation.js"), "utf8"), env);
  const { catalog, common } = env.module.exports;
  const sections = catalog({ 学校管理中心: sidebar }, () => "/desk/school-center");
  assert.deepEqual(
    Array.from(common(sections, [], "学校管理中心"), (x) => x.label),
    ["学校管理中心"]
  );
});

async function mount(section, model, extra = {}) {
  const root = {
    events: {},
    innerHTML: "",
    querySelector: () => null,
    addEventListener(k, fn) {
      this.events[k] = fn;
    },
  };
  const page = {},
    wrapper = {},
    calls = [];
  const frappe = {
    pages: { "school-center": page },
    ui: { make_app_page: () => ({ main: { empty: () => ({ append() {} }) } }) },
    router: { on() {} },
    get_route: () => ["school-center", section],
    tjySuite: {
      schoolLinks: () => [
        { label: "采购订单", href: "/desk/purchase-order" },
        { label: "采购申请", href: "https://invalid.example" },
      ],
    },
    call: async (req) => {
      calls.push(req);
      return {
        message: req.method.endsWith(".options")
          ? { schools: [{ name: "甲校", sites: [{ name: "K", label: "一食堂" }] }], today: "2026-12-18" }
          : model,
      };
    },
    ...extra,
  };
  vm.runInNewContext(source, { frappe, document: { createElement: () => root }, window: {} });
  page.on_page_load(wrapper);
  await page.on_page_show(wrapper);
  return { root, calls };
}
test("默认学校和食堂由授权结果确定，外部地址、未授权工作区和未授权链接不显示", async () => {
  const { root, calls } = await mount("people", {
    areas: [{ key: "home", title: "学校工作台", links: ["采购申请", "采购订单"] }],
    registers: {},
    reports: {},
    safety: [],
    nodes: [],
    todos: [{ title: "<img onerror=bad>", detail: "处理事项" }],
    waiting: [],
    completed: [],
    days: [],
    now: "2026-12-18 11:58:00",
  });
  assert.equal(calls[1].args.company, "甲校");
  assert.equal(calls[1].args.canteen, "K");
  assert.equal(calls[1].type, "GET");
  assert.match(root.innerHTML, /学校工作台/);
  assert.match(root.innerHTML, /&lt;img/);
  assert.match(root.innerHTML, /\/desk\/purchase-order/);
  assert.doesNotMatch(root.innerHTML, /<img|invalid.example|用户管理|采购申请/);
});

test("学校基础管理的部门入口保留学校上下文，权限不足时也不回退至人事应用", async () => {
  for (const view of [true, false]) {
    const { root } = await mount(
      "profile",
      {
        areas: [{ key: "profile", title: "学校基础管理", links: ["部门"] }],
        organization: { view },
        registers: {},
        reports: {},
        now: "2026-12-24 08:00:00",
      },
      { tjySuite: { schoolLinks: () => [{ label: "部门", href: "/desk/hrms/department" }] } }
    );
    assert.equal(root.innerHTML.includes("部门 · 组织架构"), view);
    assert.doesNotMatch(root.innerHTML, /hrms/);
  }
});

test("组织与人员收起低频操作，保留学校选择与用户管理", async () => {
  let school;
  const { root } = await mount(
    "people",
    {
      areas: [{ key: "people", title: "组织与人员", links: [] }],
      accounts: true,
      organization: { view: true },
      registers: {},
      reports: {},
      now: "2026-12-24 08:00:00",
    },
    {
      require: async () => {},
      tjyOrganization: ({ company }) => ({
        async load() {
          school = company;
        },
      }),
    }
  );
  assert.equal(school, "甲校");
  assert.match(root.innerHTML, /选择学校/);
  assert.match(root.innerHTML, /用户管理/);
  assert.match(root.innerHTML, /更多设置/);
  assert.match(root.innerHTML, /so-more" hidden/);
  assert.doesNotMatch(root.innerHTML, /业务日期|选择食堂|<nav/);
});

test("学校逾期数字与任务日期只计算已过截止日且轮到本人处理的记录", async () => {
  const {root} = await mount("home", {
    areas:[{key:"home",title:"学校工作台",links:[]}],registers:{},reports:{},safety:[],nodes:[],
    days:[],waiting:[],completed:[],now:"2026-12-19 00:05:00",
    todos:[
      {title:"昨日待日结",date:"2026-12-18",deadline:true,waiting:false},
      {title:"等复核",date:"2026-12-17",deadline:true,waiting:true},
      {title:"本周备料",date:"2026-12-15",deadline:false},
      {title:"今日待办",date:"2026-12-19",deadline:true}
    ]
  });
  assert.match(root.innerHTML, /已逾期<\/span><b>1<\/b>/);
  assert.match(root.innerHTML, /逾期 1/);
  assert.equal((root.innerHTML.match(/class="warn">12-/g)||[]).length,1);
});
