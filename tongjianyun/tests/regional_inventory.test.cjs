const {test}=require("node:test");
const assert=require("node:assert/strict");
const {dates,hasFlows,target}=require("../tongjianyun_supervision/page/regional_inventory/regional_inventory.js");
const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
const {catalog}=require("node:vm").runInNewContext(require("node:fs").readFileSync(
    require.resolve("../public/js/suite_navigation.js"),"utf8")+"\nmodule.exports",
    {frappe:{session:{user:"Administrator"}},module:{exports:{}}});

test("库存报表自然日范围和流水筛选",()=>{
    assert.deepEqual(dates("2026-01-01","previous"),{start:"2025-12-22",end:"2025-12-28"});
    assert.deepEqual(dates("2024-02-29","year"),{start:"2024-01-01",end:"2024-02-29"});
    assert.equal(hasFlows("returned_summary"),true);
    assert.equal(hasFlows("balance"),false);
    const q=target("balance",{number:"STK",supplier:"S",site:"食堂",label:"退货"});
    assert.equal(q.site,"食堂");assert.equal(q.number+q.supplier+q.label,"");
});
test("原生出退库入口优先于旧插件，九个报表均可直达",()=>{
    const groups=catalog({[nav.name]:nav},r=>"/desk/"+r.link_to+(r.route?"/"+r.route:""),true,true,true,true,true)[0].blocks;
    assert.equal(groups.find(g=>g.title==="库存报表").rows.length,9);
    for(const label of ["出库单监管","退库单监管"]){
        const r=groups.find(g=>g.title==="库存监管").rows.find(t=>t.label===label);
        assert.match(r.href,/^\/desk\/regional-inventory\/(issues|returns)$/);
    }
});
