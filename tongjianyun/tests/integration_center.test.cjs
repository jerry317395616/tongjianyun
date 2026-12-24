const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const read = name => fs.readFileSync(path.join(__dirname, "..", "tongjianyun_integrations", name), "utf8");
const prefix = "page/integration_center/integration_center";
const key = "integration-center";
const school = "甲园 <A>";
const data = {
  schools: [school, "乙园"], company: school, checked_at: "2026-12-24 12:00:00", departments: 1,
  employees: {active: 4, mapping: {mapped: 1, missing: 1, conflicts: 2}},
};

test("集成中心独立入口与授权菜单一致，二级检查不重复展示", () => {
  const shell = JSON.parse(read("sidebar/第三方集成中心/第三方集成中心.json"));
  const page = JSON.parse(read(prefix + ".json"));
  assert.equal(page.module, shell.module);
  assert.deepEqual(page.roles.map(r => r.role), ["童健云管理员", "园务负责人", "园务经办员"]);
  assert.deepEqual(shell.items.map(x => [x.link_to, x.route || ""]), [[key, ""], [key, "dingtalk"]]);
  const env = {frappe: {}, module: {exports: {}}};
  vm.runInNewContext(read("../public/js/suite_navigation.js"), env);
  const links = sidebar => env.module.exports.catalog({"第三方集成中心": sidebar}, () => "/desk/integration-center")
    .flatMap(area => area.blocks).flatMap(group => group.rows);
  assert.equal(links(shell).length, 1);
  assert.equal(links(shell)[0].label, shell.name);
  assert.equal(links({items: []}).length, 0);
});

function mount(request = async () => data) {
  let route = [key], changed;
  const calls = [], wrapper = {}, page = {};
  const root = {
    addEventListener(k, callback) { this[k] = callback; },
    replaceChildren() { this.innerHTML = ""; },
  };
  const frappe = {
    pages: {[key]: page},
    ui: {make_app_page: () => ({main: {empty: () => ({append() {}})}})},
    get_route: () => route,
    set_route: (...args) => { route = args; changed(); },
    router: {on: (_, fn) => { changed = fn; }},
    call: async req => {
      calls.push(req);
      return {message: await request(req)};
    },
  };
  vm.runInNewContext(read(prefix + ".js"), {frappe, document: {createElement: () => root}});
  page.on_page_load(wrapper);
  return {
    root, calls, frappe, show: () => page.on_page_show(wrapper),
    click: name => root.click({target: {closest: () => ({dataset: {do: name}})}}),
  };
}

test("本地汇总与资料检查都只读，未把已填写 ID 显示为已连接", async () => {
  const {root, calls, show, click} = mount();
  await show();
  assert.match(root.innerHTML, /未接入/);
  assert.match(root.innerHTML, /25%/);
  assert.match(root.innerHTML, /甲园 &lt;A&gt;/);
  assert.doesNotMatch(root.innerHTML, /<A>/);
  click("dingtalk");
  await show();
  assert.match(root.innerHTML, /2 人共用了 ID/);
  assert.match(root.innerHTML, /1 人未填写/);
  click("home");
  await show();
  assert.match(root.innerHTML, /集成总览/);
  assert.ok(calls.every(req => req.type === "GET" && req.method === "tongjianyun.tongjianyun_integrations.api.overview"));
  assert.equal(calls.at(-1).args.company, school);
});

test("切园和离开时丢弃过期响应", async () => {
  const pending = [];
  const {root, show, frappe} = mount(req => new Promise(resolve => pending.push([req.args.company, resolve])));
  const loading = show();
  const second = root.change({target: {tagName: "SELECT", value: "乙园"}});
  assert.equal(pending[1][0], "乙园");
  pending[1][1]({...data, company: "乙园", employees: {active: 0}});
  await second;
  pending[0][1](data);
  await loading;
  assert.match(root.innerHTML, /selected value="乙园"/);
  assert.match(root.innerHTML, /暂无在职员工/);
  const late = show();
  frappe.set_route("school-center");
  pending[2][1](data);
  await late;
  assert.equal(root.innerHTML, "");
});

test("区分无权限、空园所、加载错误并支持重试", async () => {
  const states = [{...data, employees: {active: 2, notice: "当前岗位仅可查看人数汇总"}}, {company: ""}, null, data];
  const {root, show, click} = mount(async () => states.shift());
  await show();
  assert.match(root.innerHTML, /当前岗位仅可查看人数汇总/);
  await show();
  assert.match(root.innerHTML, /尚无可用园所/);
  await show();
  assert.match(root.innerHTML, /无法加载资料/);
  await click("refresh");
  assert.match(root.innerHTML, /人员映射/);
});
