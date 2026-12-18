const {test}=require("node:test");
const assert=require("node:assert/strict");
const {indexData,project}=require("../tongjianyun_supervision/page/regional_vendors/regional_vendors.js");
const fixture={schools:[{id:"A",title:"甲校",area:"市甲"},{id:"B",title:"乙校",area:"市乙"}],
    sites:[],rows:[{id:"S",title:"绿农",categories:"蔬菜",code:"ABC",schools:[{company:"A",status:"合作中"},{company:"B",status:"已暂停"}]},
    {id:"X",title:"无关联",schools:[],disabled:true}],certificates:[{vendor:"S",company:"B",kind:"食品经营许可证",state:"即将到期"}]};
const rows=(tab,query={})=>project(fixture,indexData(fixture),tab,{q:"",...query});
test("一商一档，合作按校分列",()=>{
    assert.equal(rows("").total,2);
    assert.equal(rows("",{q:"abc"}).total,1);
    assert.equal(rows("schools").counts["合作中"],1);
    assert.equal(rows("schools",{area:"市甲"}).total,1);
    assert.equal(rows("schools",{company:"A",state:"已暂停"}).rows.length,0);
    assert.equal(rows("",{company:"A"}).rows[0].links.length,1);
});
test("资质统计只包括当前选择的学校",()=>{
    assert.equal(rows("certificates",{area:"市甲"}).total,0);
    assert.equal(rows("certificates",{q:"食品",category:"蔬菜"}).counts["即将到期"],1);
    assert.equal(rows("certificates",{company:"B",state:"已过期"}).rows.length,0);
});
test("供应商监管页面与学校采购员档案分开",()=>{
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    const page=require("../tongjianyun_supervision/page/regional_vendors/regional_vendors.json");
    assert.equal(page.module,nav.module);
    assert.equal(page.roles.length,5);
    assert.deepEqual(nav.items.filter(i=>i.link_to===page.name).map(i=>i.route||""),["","schools","admission","certificates","prices","blacklist"]);
    assert.equal(nav.items.filter(i=>i.label==="供应商采购分析").length,1);
});
