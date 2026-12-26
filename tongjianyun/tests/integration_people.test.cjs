const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
const script = fs.readFileSync(path.join(__dirname,"../public/js/integration_people.js"),"utf8");
function setup(call) {
  const env={frappe:{call},module:{exports:{}}};
  vm.runInNewContext(script,env);
  return {...env.module.exports,render:env.frappe.tjyIntegrationPeople};
}
function fixture() {
  const company="示例园";
  const p={key:"sample",title:"教师",name:"示例人员",departments:["child"],reason:"未找到匹配",suggestion:""};
  const u={key:p.key,name:p.name,role:"teacher",roles:[],action:"create",state:"pending",
    bound:false,employee:"",username:"teacher1",class_hints:["class"]};
  const directory={manager:true,configured:true,title:"来源",can_provision:true,synced_at:"2026-01-01",
    revision:"r1",people:[p],employees:[{id:"employee",name:"本园员工",version:"v1",taken:false}],
    departments:[{id:"root",name:"本园"},{id:"child",name:"教学部",parent:"root"}]};
  const workspace={synced:true,company,revision:directory.revision,people:[u],roles:{teacher:"教师"},classes:{class:"一班"}};
  return {company,p,u,directory,workspace};
}

test("仅合并同校同一版本的人员与员工档案，拒绝按姓名拼接",()=>{
  const {company,p,u,directory:d,workspace:w}=fixture(), {roster}=setup();
  assert.equal(roster(company,d,w).people.size,1);
  for (const patch of [{company:"其他园"},{revision:"旧版本"},{synced:false},
    {people:[{...u,key:"同名不同人"}]},{people:[u,u]},{people:[{...u,bound:true}]}]) {
    assert.equal(roster(company,d,{...w,...patch}),null);
  }
  p.suggestion="employee";
  u.employee=p.suggestion;
  u.version="old";
  assert.equal(roster(company,d,w),null);
  u.version="v1";
  assert.equal(roster(company,d,w).people.get(p.key).emp.name,"本园员工");
});

test("同名、仅姓名一致和离职疑项不能批量开通或自动关联",()=>{
  const {company,p,u,directory:d,workspace:w}=fixture(), {roster,details}=setup();
  Object.assign(p,{suggestion:"employee",reason:"仅姓名一致"});
  Object.assign(u,{employee:p.suggestion,version:"v1",state:"review"});
  let model=roster(company,d,w);
  assert.equal(model.people.get(p.key).bulk,false);
  const card=()=>details(model.people.get(p.key),{company,directory:d},model,w,false);
  assert.doesNotMatch(card(),/value="employee" selected/);
  p.reason="手机号一致";
  d.people.push({...p,key:"second"});
  w.people.push({...u,key:"second"});
  model=roster(company,d,w);
  assert.match(card(),/同名人员/);
  assert.doesNotMatch(card(),/value="employee" selected/);
  d.employees[0].taken=true;
  p.absent=true;
  model=roster(company,d,w);
  assert.equal(model.people.get(p.key).editable,false);
  assert.doesNotMatch(card(),/value="employee"/);
});

test("部门含下级，状态导入重置旧条件，岗位与班级建议可检索",()=>{
  const {company,p,u,directory:d,workspace:w}=fixture(), {roster,reset,matches,states,matching}=setup();
  const model=roster(company,d,w), row=model.people.get(p.key);
  const state={page:3,top:20,role:"old",query:"old",unit:"old"};
  reset(state,"deferred",states);
  assert.equal(state.status,"deferred");
  assert.equal(state.page,1);
  assert.equal(state.top,0);
  for (const query of ["教学部","TEACHER1","一班","示例人员"]) {
    assert.ok(matches(row,{...state,query,unit:"root",role:"teacher"},model.units));
  }
  assert.equal(matches(row,{...state,link:"bound"},model.units),false);
  assert.equal(matches(row,{...state,role:"other"},model.units),false);
  reset(state,"pending",matching);
  assert.equal(state.status,"unbound");
  for (const status of Object.keys(states).slice(1)) {
    u.state=status;
    assert.equal(roster(company,d,w).people.get(p.key).status,status);
  }
});

test("表格和抽屉仅显示允许字段，姓名与部门均转义，无账号权限不显示账号资料",()=>{
  const {company,p,u,directory:d,workspace:w}=fixture(), {roster,details,tableRow}=setup();
  p.name=u.name="<script>";
  d.departments[1].name="<img>";
  p.mobile="private-mobile";
  u.choices=["private-email"];
  w.members={"private-email":{}};
  for (const accounts of [true,false]) {
    d.can_provision=accounts;
    const workspace=accounts?w:null;
    const model=roster(company,d,workspace), row=model.people.get(p.key);
    const html=tableRow(row,accounts,false,false)+details(row,{company,directory:d},model,workspace,false);
    assert.doesNotMatch(html,/<script>|<img>|private-mobile|private-email/);
    assert.match(html,/&lt;script&gt;/);
    assert.match(html,/&lt;img&gt;/);
    assert.equal(html.includes("teacher1"),accounts);
    assert.equal(html.includes('data-person="open"'),accounts);
  }
});

function hostStub() {
  const nodes=new Map();
  const host={isConnected:true,querySelector(q) {
    if (!nodes.has(q)) nodes.set(q,{querySelectorAll:()=>[],showModal(){this.open=true;},close(){this.open=false;}});
    return nodes.get(q);
  }};
  const click=(person,key="")=>host.onclick({target:{closest:()=>({dataset:{person,key}})}});
  return {host,click,get:host.querySelector};
}

test("没有开通权限时不读取工作区，手动关联必须带本园档案版本",async()=>{
  const {company,directory,p}=fixture(),{host,click,get}=hostStub();
  let calls=0, binding;
  const {render}=setup(async()=>{calls++;});
  directory.can_provision=false;
  await render(host,{company,directory,bind:(...args)=>{binding=args;}});
  assert.equal(calls,0);
  assert.doesNotMatch(host.innerHTML,/人员快速开通/);
  click("detail",p.key);
  get('[name="tip-employee"]').value="employee";
  click("bind",p.key);
  assert.deepEqual(binding,[p.key,"employee","v1"]);
  directory.manager=false;
  directory.can_provision=true;
  await render(host,{company,directory});
  assert.equal(calls,0);
  assert.match(host.innerHTML,/无本园通讯录管理权限/);
});

test("按校读取本地工作区，保留筛选和表格滚动，快捷操作仅传快照键",async()=>{
  const {company,directory,workspace,p}=fixture(),{host,click,get}=hostStub();
  const calls=[],opened=[],state={};
  const {render}=setup(async request=>{calls.push(request);return {message:workspace};});
  const data={company,directory,state,open:keys=>opened.push(Array.from(keys))};
  await render(host,{...data,filter:"pending"});
  assert.equal(calls[0].type,"POST");
  assert.match(calls[0].method,/provisioning\.workspace$/);
  assert.equal(calls[0].args.company,company);
  get('[name="tip-query"]').oninput({target:{value:"教学"}});
  const list=get(".tip-list");
  list.scrollTop=72;list.scrollLeft=12;list.onscroll();
  await render(host,data);
  assert.equal(state.top,72);
  assert.equal(state.left,12);
  assert.equal(state.status,"pending");
  assert.match(host.innerHTML,/value="教学"/);
  click("open",p.key);
  click("quick");
  assert.deepEqual(opened,[[p.key],[]]);
  directory.busy=true;
  await render(host,data);
  click("open",p.key);
  assert.equal(opened.length,2);
});

test("切校、离开后丢弃迟到的工作区响应，资料变动时提示刷新",async()=>{
  const {company,directory,workspace}=fixture(),{host}=hostStub();
  const pending=[];
  const {render}=setup(()=>new Promise(resolve=>pending.push(resolve)));
  const first=render(host,{company,directory});
  const second=render(host,{company:"其他园",directory});
  pending[1]({message:workspace});
  await second;
  assert.match(host.innerHTML,/刷新资料/);
  pending[0]({message:workspace});
  await first;
  assert.match(host.innerHTML,/刷新资料/);
  const third=render(host,{company,directory});
  host.isConnected=false;
  pending[2]({message:workspace});
  await third;
  assert.doesNotMatch(host.innerHTML,/人员快速开通/);
});

test("跨页批量只选择可办理人员，切换筛选时清除隐藏的选择",async()=>{
  const {company,directory,workspace,p,u}=fixture(), {host,click,get}=hostStub();
  p.reason="同名待核对";
  u.state="review";
  for (let i=1;i<=22;i++) {
    const entry={key:"k"+i,name:"人员"+i};
    directory.people.push({...p,...entry,reason:"未找到匹配"});
    workspace.people.push({...u,...entry,state:"pending"});
  }
  const opened=[];
  const {render}=setup(async()=>({message:workspace}));
  await render(host,{company,directory,open:keys=>opened.push(Array.from(keys))});
  const all=()=>get(".tip-list").onchange({target:{matches:()=>true,dataset:{},checked:true}});
  all();
  click("next");
  all();
  click("batch");
  assert.equal(opened[0].length,22);
  assert.ok(!opened[0].includes(p.key));
  click("tab","review");
  click("batch");
  assert.equal(opened.length,1);
  assert.equal(get(".tip-selected").hidden,true);
});
