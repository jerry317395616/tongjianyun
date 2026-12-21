const {test}=require("node:test");
const assert=require("node:assert/strict");
const {dates,summary,short}=require("../tongjianyun_supervision/page/regional_bureau/regional_bureau.js");
const menu=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");

test("监管报表快捷日期按自然周且不含未来日期",()=>{
    assert.deepEqual(dates("2027-01-03","week"),{start:"2026-12-28",end:"2027-01-03"});
    assert.deepEqual(dates("2026-12-21","previous"),{start:"2026-12-14",end:"2026-12-20"});
    assert.deepEqual(dates("2026-12-21","month"),{start:"2026-12-01",end:"2026-12-21"});
});
test("只展示有权限的统计，十类明细均可直达",()=>{
    assert.equal(summary(null),"未授权");
    assert.equal(summary({due:0,count:0}),"—");
    assert.equal(summary({due:3,filled:1,count:6}),"1/3");
    assert.equal(summary({due:0,count:2}),"2 行");
    assert.deepEqual(menu.items.filter(r=>r.link_to==="regional-bureau").map(r=>r.route||""),["",...Object.keys(short),"completeness","archives"]);
});
