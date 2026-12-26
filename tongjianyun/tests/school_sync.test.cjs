const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"), path=require("node:path"), vm=require("node:vm");
const env={frappe:{},module:{exports:{}}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../public/js/school_sync.js"),"utf8"),env);
const {choices,suggested,conflicts,options}=env.module.exports;

test("只对明确的推荐或新增提供快捷选择",()=>{
    assert.equal(suggested({status:"推荐关联",target:"小一班"}),"link:小一班");
    assert.equal(suggested({status:"待新增"}),"new");
    for(const status of ["任教变更","源端未返回","同名待核对","待转班","待确认","已关联"])
        assert.equal(suggested({status}),"");
});
test("已绑定的班级不允许直接换班或重新建班",()=>{
    assert.equal(choices({old:"甲班"},["甲班","乙班"]).map(v=>v[0]).join(","),"link:甲班,detach");
    assert.equal(choices({old:"丙班",missing:true},["甲班"]).map(v=>v[0]).join(","),"detach");
    assert.equal(conflicts({"1":"link:甲班","2":"link:甲班"}),true);
    assert.equal(conflicts({"1":"new","2":"new"}),false);
});
test("班级选项转义外部内容",()=>{
    const html=options([['"X','<img>']],"");
    assert.equal(html.includes("<img>"),false);
    assert.match(html,/&quot;X/);
});

const {filtered,retained,quickPlan}=env.module.exports;
const gradeRows=[
    {key:"1",name:"小班1班",grade:"小班",status:"推荐关联",target:"小一班",teachers:[{name:"甲老师"}]},
    {key:"2",name:"中班2班",grade:"中班",status:"待新增",standard:"中二班",original:"中班2班",teachers:[]},
    {key:"3",name:"中班3班",grade:"中班",status:"已关联",old:"中班3班",target:"中班3班",rename:"中三班",teachers:[]},
    {key:"4",name:"大班1班",grade:"大班",status:"名称或年级变更",teachers:[]},
];
test("一键同步限定筛选范围，不自动改名、转班或解除",()=>{
    assert.deepEqual({...quickPlan(gradeRows)},{"1":"link:小一班","2":"new"});
    assert.deepEqual({...quickPlan(filtered(gradeRows,{grade:"中班"}),"original")},{"2":"original"});
    assert.equal(filtered(gradeRows,{status:"待核对"})[0].key,"4");
    assert.equal(filtered(gradeRows,{search:"甲老师"})[0].key,"1");
    assert.equal(filtered(gradeRows,{search:"中二班"})[0].key,"2");
});
test("保存后仅保留仍然有效且未提交的选择",()=>{
    const pending={"1":"link:小一班","2":"new"};
    const next={local:["小一班"],rows:gradeRows};
    assert.deepEqual({...retained(gradeRows,next,pending,{"1":"link:小一班"})},{"2":"new"});
    const changed={local:[],rows:gradeRows.map(r=>({...r,standard:"中二班 · 甲园"}))};
    assert.deepEqual({...retained(gradeRows,changed,pending)},{});
});
test("进入自动读取，单行保存保留滚动和勾选，下一次保存直接使用返回的新版本",async()=>{
    const listeners={}, nodes=new Map(), calls=[], panel={};
    const host={
        isConnected:true,closest:()=>panel,setAttribute(){},querySelectorAll:()=>[],
        querySelector(s){
            if(!nodes.has(s))nodes.set(s,{classList:{toggle(){}},scrollTop:0,scrollLeft:0,removeAttribute(){}});
            return nodes.get(s);
        },
        addEventListener(k,fn){listeners[k]=fn;}
    };
    const base={year:"2026",years:{"2026":{name:"本学年"}},progress:{},groups:[],local:["小一班"],revision:"a"};
    const frappe={confirm:(_,yes)=>yes(),call:async({method,args})=>{
        const op=method.split(".").pop();
        calls.push({op,args});
        if(op==="overview")return {message:base};
        const done=op==="apply";
        const rows=gradeRows.map(r=>done&&r.key==="1"?{...r,status:"已关联",old:r.target}:r);
        return {message:{...base,rows,stamp:done?"new":"old",revision:done?"b":"a"}};
    }};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../public/js/school_sync.js"),"utf8"),{frappe});
    frappe.tjySchoolSync(host,"甲园",{title:"来源",revision:"a"},()=>assert.fail("不应重开页面"));
    await new Promise(setImmediate);
    const click=(sync,key)=>listeners.click({target:{closest:()=>({dataset:{sync,key},closest:()=>null})}});
    listeners.change({stopPropagation(){},target:{dataset:{check:"2"},checked:true,hasAttribute:()=>false}});
    host.querySelector(".sc-scroll").scrollTop=120;
    click("single","1");
    await new Promise(setImmediate);
    assert.match(host.querySelector(".sc-foot").innerHTML,/已选 1 项/);
    assert.match(host.querySelector(".sc-scroll").innerHTML,/已关联/);
    assert.equal(host.querySelector(".sc-scroll").scrollTop,120);
    click("save");
    await new Promise(setImmediate);
    assert.deepEqual(calls.map(c=>c.op),["overview","preview","apply","apply"]);
    assert.deepEqual(JSON.parse(calls[2].args.selections),{"1":"link:小一班"});
    assert.deepEqual(JSON.parse(calls[3].args.selections),{"2":"new"});
    assert.equal(calls[3].args.stamp,"new");
    assert.equal(calls[3].args.revision,"b");
    assert.equal(panel.inert,false);
});

test("学生与家长独立入口只取本地概览，不自动读取全校名册",async()=>{
    for(const mode of ["students","families"]){
        const calls=[],host={isConnected:true,closest:()=>null,setAttribute(){},querySelectorAll:()=>[],
            querySelector:()=>null,addEventListener(){}};
        const frappe={call:async req=>{
            calls.push(req);
            return {message:{year:"2026",years:{2026:{name:"测试学年"}},progress:{},groups:[{active:true,key:"k"}]}};
        }};
        vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../public/js/school_sync.js"),"utf8"),{frappe});
        frappe.tjySchoolSync(host,"甲园",{title:"来源",revision:"a"},()=>{}, {mode,year:"2026"});
        await new Promise(setImmediate);
        assert.equal(calls.length,1);
        assert.match(calls[0].method,/school_sync\.overview$/);
        assert.equal(calls[0].args.year,"2026");
        assert.match(host.innerHTML,/选择班级/);
        assert.match(host.innerHTML,mode==="students"?/按所选班级读取学生名册/:/按所选班级读取家长关联/);
    }
});
