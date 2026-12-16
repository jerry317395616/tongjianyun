const {test} = require("node:test");
const assert = require("node:assert/strict");
const {filterRows, tabFor, canSave, tabs} = require("../tongjianyun_supervision/page/school_directory/school_directory.js");
const nav = require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
const page = require("../tongjianyun_supervision/page/school_directory/school_directory.json");

test("所有学校链接可直接定位，管理标签仅管理员可用",()=>{
    const items=nav.items.filter(i=>i.link_to===page.name);
    assert.equal(items.length,6);
    for(const i of items){
        const route=[nav.title,page.name,i.route||""];
        assert.equal(tabs[tabFor(route,true)],i.label);
        if(["access","logs"].includes(i.route))assert.equal(tabFor(route,false),"");
    }
    assert.equal(tabFor([page.name,"toString"],true),"");
});
test("支持按上级行政区划检索，不漏无食堂学校",()=>{
    const areas = new Map([["3",{codes:["1","2","3"]}]]);
    const row={school_name:"甲学校",school_code:"ABC",area:"3",missing:["联系人"],disabled:false};
    const other={...row,area:"",school_name:"乙学校",disabled:true,missing:[]};
    const rows=[row,other];
    assert.deepEqual(filterRows(rows,"2","missing","abc",areas),[row]);
    assert.deepEqual(filterRows(rows,"","inactive","",areas),[other]);
    assert.deepEqual(filterRows(rows,"","","学校",areas),rows);
    assert.deepEqual(filterRows(rows,"1","active","乙",areas),[]);
});
test("建档、编辑和已停用档案分别处理",()=>{
    assert.equal(canSave({rights:["create"],version:""}),true);
    assert.equal(canSave({rights:["edit"],version:""}),false);
    assert.equal(canSave({rights:["edit"],version:"v"}),true);
    assert.equal(canSave({rights:["edit"],version:"v",disabled:true}),false);
});
