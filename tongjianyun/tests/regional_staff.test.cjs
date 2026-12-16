const {test}=require("node:test");
const assert=require("node:assert/strict");
const {filtered,visibleMenus,problems,batchRows,state,editable}=require("../tongjianyun_supervision/page/regional_staff/regional_staff.js");
const a={user:"A",company:"甲",title:"甲老师",roles:["采购经办员"],enabled:true,period:"有效",issues:[],sites:["A1"],classes:[],warehouses:[]};
const b={...a,user:"B",company:"乙",title:"乙老师",sites:[],issues:["未指定食堂"]};

test("按学校、岗位和待核对项筛选，停用和保护账号不能授权",()=>{
    assert.deepEqual(filtered([a,b],"乙",{text:"老师",role:"采购经办员"},"checks"),[b]);
    assert.deepEqual(filtered([a,b],"甲",{text:""},"checks"),[]);
    assert.equal(state({...a,user:""}),"待开户");
    assert.ok(!editable({...b,locked:true}));
    assert.ok(!editable({...b,departed:true}));
});
test("批量增加只按学校补缺失范围，禁止带入来源学校的班级和食堂",()=>{
    const options=new Map([["甲",{sites:["new"],classes:["A2"]}],["乙",{sites:["B1"],classes:["B2"]}]]);
    const changes=batchRows([a,b],["班级教师"],options);
    assert.equal(changes[0].sites,undefined);
    assert.deepEqual(changes[0].classes,["A2"]);
    assert.deepEqual(changes[1].classes,["B2"]);
    assert.deepEqual(changes[1].sites,["B1"]);
});
test("兼岗菜单取仍可用的职责，冲突需要单独处理",()=>{
    const menus=[{key:"order",roles:["采购经办员","会计"]}];
    const model={menus,restrictions:[{company:"甲",role:"采购经办员",denied:["order"]}]};
    assert.deepEqual(visibleMenus(model,"甲",a.roles),[]);
    assert.deepEqual(visibleMenus(model,"乙",b.roles),menus);
    assert.deepEqual(visibleMenus(model,"甲",[...a.roles,"会计"]),menus);
    assert.deepEqual(problems([[["会计"],["出纳"],"会计与出纳"]],["会计","出纳"]),["会计与出纳"]);
});
test("独立监管授权不包含检查员、校内人员及门户身份",()=>{
    const page=require("../tongjianyun_supervision/page/regional_staff/regional_staff.json");
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    assert.deepEqual(page.roles.map(r=>r.role),["童健云管理员","市级监管员","区县监管员","集团管理员"]);
    assert.deepEqual(nav.items.filter(r=>r.link_to===page.name).map(r=>r.route||""),["","checks","handover"]);
});
