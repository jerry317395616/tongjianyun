const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"),vm=require("node:vm");
const path=require.resolve("../tongjianyun_supervision/page/regional_alarms/regional_alarms.js");
const page=require(path);
test("三类报警菜单、误报和复核提示",()=>{
    assert.equal(page.tab(["regional-alarms","tracking"]),"tracking");
    assert.equal(page.tab(["regional-alarms","analysis"]),"analysis");
    assert.equal(page.tab(["regional-alarms","bad"]),"");
    for(const a of ["误报","通过","退回"])assert.equal(page.needsNote(a),true);
    assert.equal(page.rate(null),"—");assert.equal(page.rate(0),"0.0%");
    assert.equal(page.color("高风险"),"red");
});
test("注册原生区域报警页面",()=>{
    const handlers={};
    vm.runInNewContext(fs.readFileSync(path,"utf8"),{frappe:{pages:{"regional-alarms":handlers}}});
    assert.equal(typeof handlers.on_page_show,"function");
});
