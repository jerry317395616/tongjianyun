const test=require("node:test");
const assert=require("node:assert/strict");
const {matchLines,pageCount,percent}=require("../tongjianyun_supervision/page/regional_orders/regional_orders.js");

test("历史订单只挂在区域监管中心，监管角色与监管看板一致",()=>{
    const page=require("../tongjianyun_supervision/page/regional_orders/regional_orders.json");
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    const board=require("../tongjianyun_supervision/page/regional_supervision/regional_supervision.json");
    assert.equal(page.module,nav.module);
    assert.deepEqual(new Set(page.roles.map(r=>r.role)),new Set(board.roles.map(r=>r.role)));
    assert.deepEqual(nav.items.filter(r=>r.link_to===page.name).map(r=>r.label),["历史采购订单"]);
});

test("按食材字样与异常交叉筛选，并保留同食材不同批次",()=>{
    const rows=[{title:"大米",code:"R-1",price_status:"正常"},{title:"大米",code:"R-1",price_status:"预警"},
        {title:"大米",code:"R-1",overdue:true},{title:"蔬菜",result:"拒收"},{title:"水果",returned:1}];
    assert.deepEqual(matchLines(rows," r-1 ",true),rows.slice(1,3));
    assert.equal(matchLines(rows,"米",false).length,3);
    assert.equal(matchLines(rows,"",true).length,4);
});
test("入库进度和分页边界",()=>{
    assert.equal(pageCount(0,20),1);
    assert.equal(pageCount(21,20),2);
    assert.equal(percent(null),0);
    assert.equal(percent(100.3),100);
});
