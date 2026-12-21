const {test}=require("node:test");
const assert=require("node:assert/strict");
const ui=require("../tongjianyun_supervision/nutrition_ui.js");
test("营养餐报表周月跨年、跨月和历史页",()=>{
    const q=ui("regional-nutrition-reports");
    assert.equal(q.current(["regional-nutrition-reports","history"]),"history");
    assert.equal(q.current(["regional-nutrition-reports","__proto__"]),"");
    assert.equal(q.shift("2026-12-28","week",1),"2027-01-04");
    assert.equal(q.shift("2024-03-01","month",-1),"2024-02-01");
    assert.equal(q.shift("2026-12-01","month",1),"2027-01-01");
});
test("报送状态与逾期、异常筛选",()=>{
    const q=ui("school-nutrition-reports");
    const row={state:"已退回",late:true,alerts:[]};
    assert(q.matches(row,"未报送")&&q.matches(row,"逾期")&&q.matches(row,"异常"));
    assert(!q.matches(row,"已报送"));
    assert(q.matches({...row,state:"待审核"},"已报送"));
    assert(q.matches({...row,state:"已公示"},"已报送"));
});