const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const page=require("../tongjianyun_supervision/page/regional_meal_balance/regional_meal_balance.js");
const rows=[
    {title:"甲",balance:null,issues_text:["待核对"],flags:[]},
    {title:"乙",balance:-25,issues_text:[],flags:["赤字"]},
    {title:"丙",balance:0,issues_text:[],flags:[]}
];
test("balance ranks negative results before unreported data and keeps zero visible",()=>{
    assert.deepEqual(page.rank(rows,"balance").map(r=>r.title),["丙","乙","甲"]);
    assert.equal(page.amount(rows[2],"balance"),"0.00");
    assert.equal(page.amount(rows[0],"balance"),"—");
    assert.equal(page.amount({rate:-2.3},"rate"),"-2.30%");
});
test("missing information and deficits have distinct filters",()=>{
    assert.deepEqual(page.displayRows(rows,"gap",""),[rows[0]]);
    assert.deepEqual(page.displayRows(rows,"flag","赤字"),[rows[1]]);
    assert.deepEqual(page.displayRows(rows,"loss",""),[rows[1]]);
});
test("native balance page loads with the finance controls",()=>{
    const base=path.join(__dirname,"../tongjianyun_supervision");
    const text=fs.readFileSync(path.join(base,"page/regional_meal_balance/regional_meal_balance.js"),"utf8");
    const script=text.replace(/{% include ".*?" %}/,()=>fs.readFileSync(path.join(base,"finance_ui.js"),"utf8"));
    const handlers={};
    vm.runInNewContext(script,{frappe:{pages:{"regional-meal-balance":handlers}}});
    assert.equal(typeof handlers.on_page_show,"function");
});
