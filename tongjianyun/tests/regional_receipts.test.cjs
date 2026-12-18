const {test}=require("node:test");
const assert=require("node:assert/strict");
const {match,targets,pages}=require("../tongjianyun_supervision/page/regional_receipts/regional_receipts.js");

test("入库单挂在区域监管中心，监管角色复用，入口唯一",()=>{
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    const page=require("../tongjianyun_supervision/page/regional_receipts/regional_receipts.json");
    const orders=require("../tongjianyun_supervision/page/regional_orders/regional_orders.json");
    assert.equal(page.module,nav.module);
    assert.deepEqual(page.roles,orders.roles);
    assert.deepEqual(nav.items.filter(r=>r.link_to===page.name).map(r=>r.label),["入库单监管"]);
});
test("区划和学校只联动辖区食堂",()=>{
    const data={schools:[{id:"A",area:"甲区"},{id:"B",area:"乙区"}],
        sites:[{id:"a",company:"A"},{id:"b",company:"B"}]};
    assert.deepEqual(targets(data,"甲区","").sites,[data.sites[0]]);
    assert.deepEqual(targets(data,"甲区","B").sites,[]);
    assert.equal(targets(data,"","B").sites[0].id,"b");
});
test("同食材可逐批查找并匹配订单号、批号、追溯码",()=>{
    const rows=[{title:"米",order:"PO1",lots:[{batch:"LX1"}]},{title:"米",order:"PO2",lots:[{trace:"T2"}]}];
    assert.equal(match(rows," 米 ").length,2);
    for(const q of ["po2","t2"])assert.deepEqual(match(rows,q),[rows[1]]);
    assert.deepEqual(match(rows,"LX1"),[rows[0]]);
    assert.equal(pages(0,20),1);
    assert.equal(pages(21,20),2);
});
