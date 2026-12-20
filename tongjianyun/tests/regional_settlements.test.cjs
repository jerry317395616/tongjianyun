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

test("school users explicitly confirm the reviewed snapshot and cannot reject without a reason",async()=>{
    let dlg,refresh,open,reloaded=0,warnings=0;
    const posted=[];
    const item={invoice:"PI-1",statement:"R1",company:"A",supplier:"S",amount:"100",currency:"CNY",token:"v1",
        actions:["审核通过","驳回"],history:[]};
    const frappe={
        session:{user:"reviewer"},user_roles:["园务负责人"],
        ui:{form:{on:(dt,h)=>refresh=h.refresh},Dialog:class{
            constructor(){dlg=this;this.fields_dict={reason:{get_value:()=>""}}}
            set_primary_action(label,fn){this.accept=fn}
            set_secondary_action_label(label){this.label=label}
            set_secondary_action(fn){this.reject=fn}
            show(){} hide(){}
        }},
        utils:{escape_html:s=>s},show_alert:()=>{},msgprint:()=>warnings++,
        confirm:(q,fn)=>{frappe.finish=fn},
        call:async r=>{if(r.type==="POST")posted.push(r.args);return {message:item}}
    };
    vm.runInNewContext(fs.readFileSync(path.join(base,"../public/js/meal_settlement.js"),"utf8"),{frappe});
    await refresh({doc:{docstatus:1,name:"PI-1"},add_custom_button:(label,fn)=>open=fn,reload_doc:()=>reloaded++});
    await open();
    assert.equal(dlg.label,"驳回");
    await dlg.reject();assert.equal(warnings,1);assert.equal(frappe.finish,undefined);
    await dlg.accept();assert.equal(posted.length,0);
    await frappe.finish();
    assert.equal(posted[0].token,"v1");assert.equal(posted[0].action,"审核通过");assert.equal(reloaded,1);
});
