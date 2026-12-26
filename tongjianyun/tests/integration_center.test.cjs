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
  assert.deepEqual(shell.items.map(x => [x.link_to, x.route || ""]), ["", "organization", "people", "classes", "students", "families", "tasks", "issues", "history", "dingtalk", "policy"].map(route => [key, route]));
  const env = {frappe: {}, module: {exports: {}}};
  vm.runInNewContext(read("../public/js/suite_navigation.js"), env);
  const links = sidebar => env.module.exports.catalog({"第三方集成中心": sidebar}, () => "/desk/integration-center")
    .flatMap(area => area.blocks).flatMap(group => group.rows);
  assert.equal(links(shell).length, 1);
  assert.equal(links(shell)[0].label, shell.name);
  assert.equal(links({items: []}).length, 0);
  const group = items => Array.from(env.module.exports.integrationGroups(items, i=>"/desk/"+key+"/"+(i.route||"")),b=>[b.title, b.rows.length]);
  assert.deepEqual(group(shell.items),[["首页",1],["数据管理",5],["同步管理",3],["基础设置",2]]);
  assert.deepEqual(group(shell.items.map(i=>({...i,hidden:i.route && i.route!=="dingtalk"}))),[["首页",1],["基础设置",1]]);
});

function mount(request = async () => data) {
  let route = [key], changed;
  const calls = [], wrapper = {}, page = {};
  const root = {
    querySelector() {return null;},
    addEventListener(k, callback) { this[k] = callback; },
    replaceChildren() { this.innerHTML = ""; },
  };
  const frappe = {
    pages: {[key]: page},require:async()=>{},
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
  click("go-dingtalk");
  await show();
  assert.match(root.innerHTML, /2 人共用了 ID/);
  assert.match(root.innerHTML, /1 人未填写/);
  click("home");
  await show();
  assert.match(root.innerHTML, /集成工作台/);
  assert.ok(calls.every(req => req.type === "GET" && req.method === "tongjianyun.tongjianyun_integrations.api.overview"));
  assert.equal(calls.at(-1).args.company, school);
});

test("切园和离开时丢弃过期响应", async () => {
  const pending = [];
  const {root, show, frappe} = mount(req => new Promise(resolve => pending.push([req.args.company, resolve])));
  const loading = show();
  const second = root.change({target: {tagName: "SELECT", name:"company", value: "乙园"}});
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
  assert.match(root.innerHTML, /原有考勤 ID/);
});

test("园方基础查看不出现凭据输入框和同步动作", async () => {
  const {show,click,root,calls}=mount(async()=>({...data,directory:{manager:false}}));
  await show();
  assert.doesNotMatch(root.innerHTML,/data-do="sync"/);
  click("go-dingtalk");
  await show();
  assert.doesNotMatch(root.innerHTML,/app_secret/);
  click("sync");
  assert.equal(calls.length, 2);
});

test("验证动作使用 POST 并清空密钥框，策略提示站点调度未开启", async () => {
  const directory={manager:true,revision:"version1",configured:false};
  const {show,click,root,calls}=mount(async req=>req.type==="POST"?{error:"权限不足"}:{...data,directory});
  const inputs={root:{value:"1"},app_key:{value:"unit-key"},app_secret:{value:"mock-secret"}},notice={};
  root.querySelector=key=>key===".ti-feedback"?notice:inputs[key.split('"')[1]];
  click("go-dingtalk");
  await show();
  assert.match(root.innerHTML,/type="password"/);
  await click("connect");
  assert.equal(calls.at(-1).type,"POST");
  assert.equal(calls.at(-1).args.revision,"version1");
  assert.equal(inputs.app_secret.value,"");
  assert.equal(notice.textContent,"权限不足");
  Object.assign(directory,{configured:true,schedule:"daily",hour:9,scheduler:false});
  click("go-policy");
  await show();
  assert.match(root.innerHTML,/站点调度已关闭/);
  assert.match(root.innerHTML,/value="9" selected/);
});

test("匹配页展示同一园所的数据，未确认前不会提交关联", async () => {
  const directory={manager:true,revision:"v1",configured:true,synced_at:"2026-12-24",departments:[{id:"1",name:"厨房"}],
    people:[{key:"abc",name:"<img>",departments:["1"],suggestion:"e1",reason:"仅姓名一致"}],
    employees:[{id:"e1",name:"甲",version:"v2"}]};
  const {show,click,root,calls,frappe}=mount(async()=>({...data,directory}));
  let accept;
  frappe.confirm=(msg,fn)=>{accept=fn;};
  let context;
  frappe.tjyIntegrationPeople=(_host,options)=>{context=options;};
  frappe.set_route(key,"matching");
  await show();
  assert.equal(context.filter,"unbound");
  assert.equal(context.company,school);
  assert.equal(context.directory.people[0].name,"<img>");
  context.bind("abc","e1","v2");
  assert.equal(calls.length,1);
  await accept();
  assert.equal(calls[1].args.employee,"e1");
  assert.equal(calls[1].args.employee_version,"v2");
  assert.ok(calls[1].method.endsWith(".bind"));
});

test("管理工作台显示本校统计，跳转指定筛选，刷新后保留操作人的选择",async()=>{
  const directory={manager:true,configured:true,revision:"v1",title:"来源 <A>"};
  const workbench={counts:{classes:12,students:230,families:401,people:56,active:3},tasks:[{action:"手动同步",state:"成功"}],
    todos:[{title:"人员待补档",count:2,panel:"provision",filter:"deferred",action:"继续办理",detail:"<外部>"}]};
  const {show,click,root,frappe,calls}=mount(async()=>({...data,directory,workbench}));
  await show();
  assert.match(root.innerHTML,/集成工作台/);
  assert.match(root.innerHTML,/230/);
  assert.match(root.innerHTML,/钉钉 <strong>56<\/strong>人/);
  assert.match(root.innerHTML,/本校在职 4 · 已开通 3/);
  assert.match(root.innerHTML,/人员待补档/);
  assert.match(root.innerHTML,/&lt;外部&gt;/);
  assert.doesNotMatch(root.innerHTML,/原有考勤 ID/);
  let options;
  frappe.tjyIntegrationPeople=(_,props)=>{options=props;};
  click("todo-0");await show();
  assert.equal(options.filter,"deferred");
  options.state.query="甲";
  await options.refresh();
  assert.equal(options.filter,"");
  assert.equal(options.state.query,"甲");
  assert.ok(calls.every(c=>c.type==="GET"));
});

test("异常页只列异常，工作台一键同步要求确认且绑定当前园所版本",async()=>{
  const directory={manager:true,configured:true,revision:"v1",title:"来源"};
  const workbench={todos:[{title:"正常待办"},{title:"异常待办",exception:true}],tasks:[]};
  const {show,click,root,frappe,calls}=mount(async()=>({...data,directory,workbench}));
  let yes;
  frappe.confirm=(message,fn)=>{assert.match(message,/不自动建档/);yes=fn;};
  click("go-issues");await show();
  assert.match(root.innerHTML,/异常待办/);assert.doesNotMatch(root.innerHTML,/正常待办/);
  click("go-tasks");await show();
  click("workflow");assert.equal(calls.length,2);
  await yes();
  assert.match(calls[2].method,/sync_workflow\.start$/);
  assert.equal(calls[2].args.company,school);
  assert.equal(calls[2].args.revision,"v1");
  click("workflow");await show();await yes();
  assert.equal(calls.filter(c=>c.type==="POST").length,1);
});

test("组织关联复用学校部门接口，未确认不写，绑定原版本",async()=>{
  const directory={manager:true,configured:true,revision:"ver",synced_at:"昨天",
    departments:[{id:"1",name:"原园",count:1},{id:"2",parent:"1",name:"测试组",count:2}],
    organization:{rows:[{id:"2",state:"待选择",parent:""}],local:[{key:"e2",label:"本园组"}],create:true}};
  const {show,click,root,frappe,calls}=mount(async()=>({...data,directory}));
  let confirm;
  frappe.confirm=(msg,fn)=>{confirm=fn;};
  const results={};
  root.querySelector=q=>q===".ti-results"?results:{value:q.includes("department-1")?"e2":""};
  click("go-organization");await show();
  assert.match(results.innerHTML,/新建并关联/);
  click("link-1");assert.equal(calls.length,1);
  await confirm();
  assert.equal(calls[1].method,"tongjianyun.tongjianyun_school.organization.associate");
  assert.deepEqual(JSON.parse(calls[1].args.data),{action:"link",id:"2",target:"e2",revision:"ver"});
});

test("学生名册和家长关联可独立进入，同园保留学年并随学校切换清空",async()=>{
  const directory={manager:true,configured:true};
  const {show,click,root,frappe}=mount(async r=>({...data,company:r.args.company||school,directory}));
  let opts;
  frappe.tjySchoolSync=(_h,_c,_d,_r,o)=>{opts=o;return {discard:fn=>fn()};};
  click("go-students");await show();
  assert.equal(opts.mode,"students");
  opts.onYear("2026-09-01");opts.navigate("families",["k1"]);await show();
  assert.equal(opts.mode,"families");
  assert.equal(opts.year,"2026-09-01");
  assert.equal(opts.keys[0],"k1");
  await root.change({target:{tagName:"SELECT",name:"company",value:"乙园"}});
  assert.equal(opts.year,"");assert.equal(opts.keys.length,0);
});
