const assert=require("node:assert/strict");
const test=require("node:test");
const view=require("../tongjianyun_supervision/page/regional_funds/regional_funds.js");

test("periods use the site day and Monday across months",()=>{
    assert.deepEqual(view.period("2026-02-01","week",[]),{start:"2026-01-26",end:"2026-02-01",grain:"day"});
    assert.equal(view.period("2024-02-29","month",[]).start,"2024-02-01");
    assert.equal(view.period("2026-12-19","year",[]).grain,"month");
    assert.deepEqual(view.period("2026-12-19","term-0",[{start:"2026-09-01",end:"2027-01-12"}]),
        {start:"2026-09-01",end:"2027-01-12",grain:"week"});
});
test("missing amounts never display as zero or outrank reversals",()=>{
    assert.equal(view.money(null),"—");
    assert.equal(view.money(0),"0.00");
    assert.equal(view.share(null,125),"—");
    assert.equal(view.share(15,0),"—");
    assert.equal(view.percent(-10),"-10.0%");
    assert.deepEqual(view.rankings([{income:null},{income:-4},{income:0}]).map(s=>s.income),[0,-4,null]);
});
test("the two views keep accruals, receipts and classified amounts separate",()=>{
    const d={summary:{income:100,received:60,open:40,refund:5,expense:45,balance:55,net:55},
        categories:[{title:"学生伙食费",income:65},{title:"财政补助",income:25},{title:"其他收入",income:0}]};
    assert.deepEqual(view.indicators(d,true).map(k=>k[1]),[100,60,65,25,0,40]);
    assert.deepEqual(view.indicators(d,false).map(k=>k[1]),[100,45,55,60,5,55]);
});
