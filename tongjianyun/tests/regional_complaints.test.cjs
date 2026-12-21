const {test}=require("node:test");
const assert=require("node:assert/strict");
const ui=require("../tongjianyun_supervision/complaint_ui.js");
const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
const {tasks}=require("../tongjianyun_supervision/page/regional_home/regional_home.js");

test("监管入口与学校办理分开，未知路由降级为记录",()=>{
    const {titles,viewOf}=ui("regional-complaints");
    const links=nav.items.filter(r=>r.link_to==="regional-complaints");
    assert.equal(links.length,3);
    links.forEach(r=>assert.equal(titles[viewOf([r.link_to,r.route])],r.label));
    assert.equal(viewOf(["regional-complaints","constructor"]),"");
    assert.deepEqual(Object.values(ui("school-complaints").titles),["本校投诉办理"]);
});
test("办结逾期与在办超期分开，空分母和文本安全显示",()=>{
    const {dueText,labelRate,escape}=ui("regional-complaints");
    assert.equal(dueText({late:true,days:2}),"已逾期 2 天");
    assert.equal(dueText({closed:"2026-12-02",days:1}),"超期 1 天办结");
    assert.equal(labelRate(null),"—");
    assert.equal(labelRate(0),"0%");
    assert.equal(escape('<p a="1">&'),"&lt;p a=&quot;1&quot;&gt;&amp;");
});
test("首页投诉风险和待办分开下钻",()=>{
    const rows=tasks([{title:"甲",complaints:{late:1,pending:2}}],0,true);
    assert.deepEqual(rows.map(r=>[r.n,r.filter]),[[1,"逾期未结"],[2,"期限内未结"]]);
});

test("Frappe 展开后的学校和监管页面脚本均可执行",()=>{
    const fs = require("node:fs");
    const vm = require("node:vm");
    for(const name of ["school-complaints","regional-complaints","school-warnings","regional-warnings","regional-nutrition-reports","school-nutrition-reports"]){
        const folder=name.replaceAll("-","_");
        const source=fs.readFileSync(require.resolve("../tongjianyun_supervision/page/"+folder+"/"+folder+".js"),"utf8");
        const script=source.replace(/\{% include "tongjianyun\/tongjianyun_supervision\/(\w+.js)" %\}/g,
            (_,file)=>fs.readFileSync(require.resolve("../tongjianyun_supervision/"+file),"utf8"));
        const page={};
        vm.runInNewContext(script,{frappe:{pages:{[name]:page}}});
        assert.equal(typeof page.on_page_load,"function");
        assert.equal(typeof page.on_page_show,"function");
    }
});
