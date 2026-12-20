const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const base=path.join(__dirname,"../tongjianyun_supervision");
const file=path.join(base,"page/regional_settlements/regional_settlements.js");
const p=require(file);
test("settlement rankings separate empty schools, no activity and partial progress",()=>{
    assert.deepEqual(p.rank([{title:"A",amount:null},{title:"B",amount:0},{title:"C",amount:700}]).map(r=>r.title),["C","B","A"]);
    assert.equal(p.rate(0),"0.0%");assert.equal(p.rate(null),"—");
    assert.equal(p.rate(55.18),"55.2%");
});
test("summary only hides supplier names, records and exception details",()=>{
    assert.deepEqual([0,1,2,3,4].filter(i=>p.showTab(i,0)),[0,3]);
    assert.deepEqual([0,1,2,3,4].filter(i=>p.showTab(i,1)),[0,1,2,3,4]);
});
test("Desk registers both the regional page and school invoice action",()=>{
    const script=fs.readFileSync(file,"utf8").replace(/{% include ".*?" %}/,()=>fs.readFileSync(path.join(base,"finance_ui.js"),"utf8"));
    const h={};let form;
    const frappe={pages:{"regional-settlements":h},ui:{form:{on:(name,methods)=>{assert.equal(name,"Purchase Invoice");form=methods;}}}};
    vm.runInNewContext(script,{frappe});
    vm.runInNewContext(fs.readFileSync(path.join(base,"../public/js/meal_settlement.js"),"utf8"),{frappe});
    assert.equal(typeof h.on_page_show,"function");assert.equal(typeof form.refresh,"function");
});
