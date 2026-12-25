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
