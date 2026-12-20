const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const page=require("../tongjianyun_supervision/page/regional_stock_funds/regional_stock_funds.js");
test("inventory ranks signed closing balances and separates missing records",()=>{
    assert.deepEqual(page.ranked([{closing:null},{closing:-2},{closing:0},{closing:10}]).map(r=>r.closing),[10,0,-2,null]);
    assert.deepEqual(page.cards.map(r=>r[1]),["opening","inbound","outbound","closing","expiring","loss"]);
    assert.deepEqual([0,1,2,3,4,5].map(page.canList),[false,false,true,false,false,true]);
    const pts=page.trendPoints([{closing:10},{closing:0},{closing:-4}]);
    assert.ok(pts[0].y<pts[1].y&&pts[1].y<pts[2].y);
    assert.equal(page.trendPoints([{closing:0}])[0].x,440);
});
test("native stock view takes precedence over the optional external plugin",()=>{
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    const {catalog}=vm.runInNewContext(fs.readFileSync(require.resolve("../public/js/suite_navigation.js"),"utf8")+"\nmodule.exports",
        {frappe:{session:{user:"Administrator"}},module:{exports:{}}});
    const route=r=>"/desk/"+r.link_to+(r.route?"/"+r.route:"");
    const links=catalog({[nav.name]:nav},route,true,true)[0].blocks.flatMap(g=>g.rows);
    assert.equal(links.find(r=>r.label==="实时库存监管").href,"/desk/regional-stock-funds/current");
    assert.equal(links.find(r=>r.label==="库存资金监管").href,"/desk/regional-stock-funds");
});
test("both native stock views load without a plugin",()=>{
    const base=path.join(__dirname,"../tongjianyun_supervision");
    const text=fs.readFileSync(path.join(base,"page/regional_stock_funds/regional_stock_funds.js"),"utf8");
    const script=text.replace(/{% include ".*?" %}/,()=>fs.readFileSync(path.join(base,"finance_ui.js"),"utf8"));
    const handlers={};
    vm.runInNewContext(script,{frappe:{pages:{"regional-stock-funds":handlers}}});
    assert.equal(typeof handlers.on_page_show,"function");
});
