const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const view=require("../tongjianyun_supervision/page/regional_expenses/regional_expenses.js");

test("spending cards separate accrual, paid, food, other expenses and unpaid invoices",()=>{
    assert.deepEqual(view.indicators({expense:130,paid:70,food:80,other:50,open:230,issues:3},true).map(x=>x[1]),
        ["130.00","70.00","80.00","50.00","230.00","3 笔"]);
    assert.ok(view.indicators({issues:0},false).every(x=>x[1]==="—"));
    assert.deepEqual(view.rankings([{expense:null},{expense:-2},{expense:0},{expense:10}]).map(r=>r.expense),[10,0,-2,null]);
});
test("Desk pages work with the shared controller included and without Node globals",()=>{
    for (const key of ["regional_funds","regional_expenses"]){
        const route=key.replace("_","-");
        const base=path.join(__dirname,"../tongjianyun_supervision");
        const text=fs.readFileSync(path.join(base,"page",key,key+".js"),"utf8");
        const script=text.replace(/{% include ".*?" %}/,()=>fs.readFileSync(path.join(base,"finance_ui.js"),"utf8"));
        const page={};
        vm.runInNewContext(script,{frappe:{pages:{[route]:page}}});
        assert.equal(typeof page.on_page_show,"function");
    }
});
