const test = require("node:test");
const assert = require("node:assert/strict");
const { current, filter, delta, adjust, dateAfter, history, makeLines } = require("../public/js/supply_rates.js");
const r = {
    company:"A", school:"甲校", vendor:"S", vendorName:"甲供应商", title:"番茄", code:"T01", unit:"kg",
    currency:"CNY", rate:"6", status:"已替换", start:"2026-12-01", end:"2027-01-01", cutoff:"2026-12-19"
};

test("供货价按提前失效日切换，待审不参与取价", () => {
    assert.equal(current(r,"2026-12-18"),true);
    assert.equal(current(r,"2026-12-19"),false);
    assert.equal(current({...r,status:"待审核"},"2026-12-18"),false);
    assert.equal(dateAfter("2026-12-31"),"2027-01-01");
    assert.equal(dateAfter("2028-02-28"),"2028-02-29");
});

test("趋势只包含同校同企业同币种同库存单位的同一食材", () => {
    const rows=[r,{...r,company:"B"},{...r,vendor:"B"},{...r,currency:"USD"},{...r,unit:"g"},{...r,code:"T02"}];
    assert.deepEqual(history(r,rows),[r]);
    assert.deepEqual(filter(rows,{company:"A",vendor:"S",q:"t01",day:"2026-12-18"}),[r,rows[3],rows[4]]);
    assert.deepEqual(filter(rows,{q:"甲校",day:"2026-12-19"}),[]);
});

test("批量调价预览与复制只提交必需字段", () => {
    assert.equal(adjust("6",-5,"percent"),"5.7");
    assert.equal(adjust("6",0.5,"value"),"6.5");
    assert.equal(delta("6","5"),20);
    assert.equal(delta(6,0),null);
    assert.throws(()=>adjust(6,-100,"percent"));
    assert.deepEqual(makeLines([r]),[{title:"番茄",code:"T01",unit:"kg",rate:"6"}]);
    assert.throws(()=>makeLines([r,r]));
});
