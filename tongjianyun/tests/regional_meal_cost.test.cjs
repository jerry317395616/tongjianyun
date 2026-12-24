const {test}=require("node:test");
const assert=require("node:assert/strict");
const {range,stats,rollup,anomaly,csvCell}=require("../tongjianyun_supervision/page/regional_meal_cost/regional_meal_cost.js");
const row={company:"A",site:"k",day:"2026-12-17",currency:"CNY",people:10,actual:10,planned:100,purchased:95,orders:2,used:110};
test("日周月边界不受时区和闰月影响",()=>{
    assert.deepEqual(range("2026-12-17","week"),["2026-12-14","2026-12-20"]);
    assert.deepEqual(range("2026-12-31","week"),["2026-12-28","2027-01-03"]);
    assert.deepEqual(range("2024-01-31","month",1),["2024-02-01","2024-02-29"]);
    assert.deepEqual(range("2026-01-01","day",-1),["2025-12-31","2025-12-31"]);
});
test("各校各食堂和币种分开汇总，每餐成本按真实总人次计算",()=>{
    const values=[row,{...row,day:"2026-12-18",people:40,planned:120,used:130,actual:30,purchased:null,orders:0}];
    const [week]=rollup(values,"week");
    assert.equal(week.average,6);
    assert.equal(week.forecast,4.4);
    assert.equal(week.purchased,95);
    assert.equal(rollup(values,"day").length,2);
    assert.equal(rollup([...values,{...row,company:"B"},{...row,site:"j"},{...row,currency:"USD"}],"month").length,4);
});
test("缺价、未核实日结和无法归属的采购行分别处理",()=>{
    let s=stats([row,{...row,planned:null,missing:2,unlinked:true}]);
    assert.equal(s.planned,null);
    assert.equal(s.purchased,null);
    assert.equal(s.delta,null);
    assert.equal(s.missing,2);
    s=stats([row,{...row,used:null,actual:null}]);
    assert.equal(s.average,null);
    assert.equal(s.used,null);
    assert.equal(s.delta,null);
    assert.equal(s.covered,1);
    assert.equal(anomaly(s,10),false);
    assert.equal(stats([{...row,used:0,actual:0}]).average,null);
    assert.equal(anomaly(stats([row]),10),true);
    assert.equal(anomaly(stats([{...row,used:90}]),10),true);
});
test("导出防止公式执行且空值不转成数字",()=>{
    assert.equal(csvCell(" =a").includes("' =a"),true);
    assert.equal(csvCell(-3),'"-3"');
    assert.equal(csvCell(null),'""');
    assert.equal(csvCell('1"2'),'"1""2"');
});
test("补价试算只补缺项，混合汇总保留审核原值且不漏算缺价日",()=>{
    const partial={...row,planned:null,missing:2,estimate:105};
    const s=stats([row,partial]);
    assert.equal(s.planned,null);
    assert.equal(s.estimate,205);
    assert.equal(s.delta,null);
    assert.equal(stats([partial,{...row,planned:null}]).estimate,null);
    assert.equal(stats([row]).estimate,null);
    assert.equal(stats([partial,{...row,invalid:true}]).estimate,null);
    assert.equal(stats([{...partial,estimate_missing:0}]).remaining,0);
});
test("四个入口使用独立权限页面",()=>{
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    assert.deepEqual(nav.items.filter(x=>x.link_to==="regional-meal-cost").map(x=>x.route||""),["menus","","nutrition","compliance","prices","monitor"]);
});
