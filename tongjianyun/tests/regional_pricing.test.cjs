const {test}=require("node:test");
const assert=require("node:assert/strict");
const {metrics,adjust,shift,trend,matches}=require("../tongjianyun_supervision/page/regional_pricing/regional_pricing.js");
const data={today:"2026-12-30",catalog:[{code:"A"},{code:"B"}],schools:[{id:"1",orders:true},{id:"2",orders:false}],
    sheets:[{state:"生效中",end:"2027-01-06",schools:["1","2"],items:[{code:"A"}]},
        {state:"待审核",schools:["2"],items:[{code:"B"}]}],exceptions:[{school:"1",order:"PO"},{school:"1",order:"PO"}]};
test("跨校定价食材、异常订单去重，到期提醒跨年，不显示无权订单",()=>{
    assert.deepEqual(metrics(data,""),[1,1,1,1,1,1]);
    assert.deepEqual(metrics(data,"1"),[1,1,1,1,0,1]);
    assert.deepEqual(metrics(data,"2"),[1,1,1,1,1,"—"]);
    assert.equal(shift("2028-02-28",1),"2028-02-29");
});
test("比例和金额调价保留六位小数，禁止无效结果",()=>{
    assert.equal(adjust("4.5","比例","-5"),"4.275");
    assert.equal(adjust("2.000001","金额","0.5"),"2.500001");
    for(const x of ["","-101","NaN","Infinity"])assert.equal(adjust(5,"比例",x),null);
    assert.equal(adjust(1,"金额","-1"),null);
});
test("历史走势不混用学校、模式、币种、单位或未发布版本",()=>{
    const r={stage:"已发布",schools:["1"],mode:"指导价",currency:"CNY",start:"2026-01-01",end:"2026-01-31",
        items:[{code:"A",unit:"kg",rate:"4"}]};
    const rows=[r,{...r,schools:["2"]},{...r,mode:"最高限价"},{...r,currency:"USD"},{...r,start:"2027-01-01"},
        {...r,stage:"待审核"},{...r,items:[{code:"A",unit:"g",rate:"5"}]}];
    assert.deepEqual(trend(rows,"A","1","指导价","kg","CNY"),[{price:4,day:r.start}]);
    assert.ok(matches({title:"大米",code:"AA",category:"谷类"},"aa","谷类"));
    assert.ok(!matches({title:"大米",code:"AA",category:"谷类"},"大米","水产"));
});
