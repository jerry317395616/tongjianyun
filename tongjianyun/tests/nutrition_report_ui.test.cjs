const {readFileSync}=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const assert=require("node:assert/strict");
const {test}=require("node:test");
const code=readFileSync(path.join(__dirname,"../tongjianyun/report/weekly_recipe_nutrition_analysis/weekly_recipe_nutrition_analysis.js"),"utf8");
const name="Weekly Recipe Nutrition Analysis";

async function setup(flow) {
    const buttons={}, calls=[];
    const report={page:{set_title(){},add_inner_button(label,fn){buttons[label]=fn;}},
        get_filter_value:k=>k==="week_name"?"W-1":"", $report:{hide(){}}};
    const frappe={boot:{tjy_nutrition:{flow}},query_reports:{},router:{on(){}},get_route:()=>["query-report",name],
        model:{can_export:()=>false,can_print:()=>false},utils:{escape_html:String},
        call:async opts=>{calls.push(opts);return {message:{}};},require:async()=>{},tjy_food_nutrition:{week(){}}};
    vm.runInNewContext(code,{frappe,__:s=>s,window:{addEventListener(){}}});
    const cfg=frappe.query_reports[name];
    await cfg.onload(report);
    cfg.after_refresh(report);
    return {report,buttons,calls,cfg};
}

test("报表只使用营养档案及有权限的 Flow 入口",async()=>{
    const {buttons,calls}=await setup(false);
    assert.deepEqual(Object.keys(buttons),["周食谱表","营养档案明细"]);
    await buttons["营养档案明细"]();
    assert.match(calls[0].method,/calculate_profiles$/);
    assert.equal(calls[0].args.week_name,"W-1");
});
test("周次已变化时丢弃上次的助手预览",async()=>{
    const {buttons,calls,cfg,report}=await setup(true);
    const pending=buttons["园务助手解读"]();
    cfg.after_refresh(report);
    await pending;
    assert.equal(calls.length,1);
    assert.match(calls[0].method,/flow_preview$/);
});
