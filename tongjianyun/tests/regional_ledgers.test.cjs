const {test}=require("node:test");
const assert=require("node:assert/strict");
const {view,rate,tone,titles}=require("../tongjianyun_supervision/page/regional_ledgers/regional_ledgers.js");
const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
test("台账监管九个入口与视图一致，无效路由回到总览",()=>{
    const links=nav.items.filter(i=>i.link_to==="regional-ledgers");
    assert.equal(links.length,9);
    for(const r of links)assert.equal(titles[view([r.link_to,r.route])],r.label);
    assert.equal(view(["regional-ledgers","constructor"]),"");
});
test("台账完整率区分未供餐和零填报，缺报、已销项有独立标识",()=>{
    assert.equal(rate(null),"—");assert.equal(rate(0),"0%");assert.equal(rate(83.5),"83.5%");
    assert.equal(tone("缺报"),"red");assert.equal(tone("已销项"),"green");
});
