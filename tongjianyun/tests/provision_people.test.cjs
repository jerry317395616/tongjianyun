const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
const env = {frappe:{},module:{exports:{}}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../public/js/provision_people.js"),"utf8"),env);
const {draft,request,filtered}=env.module.exports;
const data={site_roles:["库管"],teacher:"教师",stock:"库管",sites:{s:"食堂"},warehouses:{w:"库房"},classes:{a:"一班",b:"二班"},members:{u:{version:"v"}}};
const row={key:"person",name:"演练教师",title:"教师",role:"教师",units:["3"],depts:["D"],state:"pending",action:"create",choices:[]};

test("部门含下级，学校部门筛选与钉钉筛选独立",()=>{
    const units={"2":{name:"教学"},"3":{name:"幼教",parent:"2"}};
    assert.equal(filtered([row],"pending","幼教","2","",units).length,1);
    assert.equal(filtered([row],"all","","","D",units).length,1);
    assert.equal(filtered([row],"pending","","","其他",units).length,0);
    assert.equal(filtered([row],"active","","2","",units).length,0);
});
test("多人班级须选择，岗位切换不会携带原权限",()=>{
    const d=draft(data,row);
    assert.equal(d.confirmed,false);
    assert.equal(d.classes.length,0);
    d.classes=["a"];d.role="库管";d.sites=["s"];d.warehouses=["w"];
    const req=request(data,d);
    assert.equal(req.sites[0],"s");
    assert.equal(req.warehouses[0],"w");
    assert.ok(!("classes" in req));
});
test("选择已有账号后只传关联信息",()=>{
    const d=draft(data,{...row,employee:"e",action:"link",choices:["u"]});
    const req=request(data,d);
    assert.equal(req.user_version,"v");
    for(const field of ["username","role","birth","sites","classes"])assert.ok(!(field in req));
});

test("粘贴补档按唯一姓名和部门匹配，不覆盖、不替人确认",()=>{
    const d=draft(data,row),rows=new Map([[row.key,row]]);
    const opts={genders:["Female"],departments:{D:"教学部"},today:"2026-12-25"};
    const line="演练教师\t女\t1992/3/2\t2021-09-01\t教学部";
    const fill=text=>env.module.exports.fillProfiles(text,[d],rows,opts);
    assert.equal(fill(line+"\n"+line).filled,0);
    assert.equal(fill(line.replace("3/2","2/30")).filled,0);
    assert.equal(fill(line.replace("教学部","同名部门")).filled,0);
    assert.equal(fill(line).filled,1);
    assert.equal(d.birth,"1992-03-02");
    assert.equal(d.dept,"D");
    assert.equal(d.confirmed,false);
    assert.equal(fill(line).filled,0);
});

test("按已确认的任教关系预填有效班级，保留人工确认",()=>{
    const d=draft(data,{...row,class_hints:["a","b","已停用"]});
    assert.deepEqual(Array.from(d.classes),["a","b"]);
    assert.equal(d.confirmed,false);
    const other=draft(data,{...row,role:"库管",class_hints:["a"]});
    assert.equal(other.classes.length,0);
});

test("缺人事资料只办理班级教师账号，单班园也必须核对班级",()=>{
    const one={...data,classes:{a:"一班"}};
    const d=draft(one,{...row,username:"teacher"});
    const {checkRow,delayed}=env.module.exports;
    assert.equal(checkRow(one,row,d,"setup").note,"班级");
    d.classes=["a"];
    assert.equal(delayed(one,d),true);
    assert.equal(checkRow(one,row,d,"setup").state,"ready");
    const req=request(one,d);
    assert.equal(req.later,true);
    assert.equal(req.confirmed,false);
    for(const k of ["birth","gender","joined"])assert.ok(!(k in req));
    d.role="库管";
    assert.equal(delayed(one,d),false);
    assert.equal(checkRow(one,row,d,"setup").state,"missing");
});

test("已填内容不覆盖，补齐后建档，差异须核对",()=>{
    const opts={...data,hire:true};
    const d=draft(opts,{...row,username:"teach",dept:"D",class_hints:["a"]});
    const {checkRow,mergeProfile}=env.module.exports;
    const profile={source:"钉钉",values:{gender:"Female",birth:"1991-06-15",joined:"2017-09-01",mobile:"ignore"}};
    mergeProfile(d,profile);
    assert.equal(d.mobile,undefined);
    assert.equal(checkRow(opts,row,d,"setup").note,"同步建档");
    assert.equal(request(opts,d).birth,"1991-06-15");
    d.confirmed=true;
    mergeProfile(d,{source:"钉钉",values:{birth:"1991-06-16"}});
    assert.equal(d.confirmed,false);
    assert.equal(d.birth,"1991-06-15");
    assert.equal(checkRow(opts,row,d,"setup").state,"review");
    const employee=draft(opts,{...row,employee:"x"});
    mergeProfile(employee,profile);
    assert.equal(employee.birth,undefined);
});

test("已有入职日期可继续从表格补齐其余字段",()=>{
    const d=draft(data,{...row,dept:"D"}),rows=new Map([[row.key,row]]);
    d.joined="2021-09-01";
    const opts={genders:["Female"],departments:{D:"教学部"},today:"2026-12-25"};
    const fill=text=>env.module.exports.fillProfiles(text,[d],rows,opts);
    assert.equal(fill("演练教师\t女\t1992/3/2\t2023-09-01\t教学部").filled,0);
    assert.equal(fill("演练教师\t女\t1992/3/2\t\t").filled,1);
    assert.equal(d.joined,"2021-09-01");
    assert.equal(d.later,false);
});
