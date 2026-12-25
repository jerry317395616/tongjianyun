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
