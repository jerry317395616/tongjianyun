const {test}=require("node:test");
const assert=require("node:assert/strict");
const {rate,flag,pages,targets}=require("../tongjianyun_supervision/page/regional_tickets/regional_tickets.js");

test("监管入口挂在库存监管下，不复用原单权限",()=>{
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    const page=require("../tongjianyun_supervision/page/regional_tickets/regional_tickets.json");
    assert.equal(nav.module,page.module);
    assert.deepEqual(nav.items.filter(r=>r.link_to===page.name).map(r=>r.label),["入库票证监管"]);
    assert.equal(page.roles.length,5);
});
test("无适用规则不显示零分，状态和分页边界",()=>{
    assert.equal(rate({rate:null}),"—");
    assert.equal(rate({rate:0}),"0%");
    assert.equal(rate({rate:87.5}),"87.5%");
    assert.equal(flag("缺失"),"bad");
    assert.equal(flag("即将到期"),"warn");
    assert.equal(flag("已满足"),"ok");
    assert.equal(pages(0,20),1);
    assert.equal(pages(21,20),2);
});
test("切换学校隔离食堂",()=>{
    const data={schools:[{id:"A",area:"西区"},{id:"B",area:"东区"}],sites:[{id:"1",company:"A"},{id:"2",company:"B"}]};
    assert.equal(targets(data,"西区","").sites[0].id,"1");
    assert.deepEqual(targets(data,"西区","B").sites,[]);
});
