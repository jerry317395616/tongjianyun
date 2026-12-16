const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm"),fs=require("node:fs"),path=require("node:path");
const {draft,payload}=require("../tongjianyun_supervision/page/school_role_menus/school_role_menus.js");
const model={
    menus:[{key:"a",label:"采购申请",roles:["采购","园长"]},{key:"b",label:"采购订单",roles:["采购"]},
        {key:"c",label:"资金",roles:["会计"]}],
    saved:[{school:"甲",role:"采购",version:"1",denied:["a"]},
        {school:"乙",role:"园长",version:"2",denied:["a"]}]
};
test("默认继承角色，未授权项不进入可选范围",()=>{
    const d=draft(model,"采购",["乙"],new Map());
    assert.equal(d.dirty.length,0);
    assert.deepEqual([...d.enabled],[["a",1],["b",1]]);
    assert.equal(d.rows[0].version,"");
});
test("混合配置只调整本次选择，保留各校其他关闭项和版本",()=>{
    const d=draft(model,"采购",["甲","乙"],new Map([["b",false]]));
    assert.equal(d.enabled.get("a"),1);
    assert.equal(d.dirty.length,2);
    assert.deepEqual(payload("采购",d.dirty),{role:"采购",versions:{甲:"1",乙:""},denied:{甲:["a","b"],乙:["b"]}});
    assert.deepEqual(d.dirty.map(r=>r.removed),[["采购订单"],["采购订单"]]);
    assert.deepEqual(draft(model,"采购",["甲","乙"],new Map([["a",true]])).dirty.map(r=>r.id),["甲"]);
});
test("监管中心有独立管理入口，未给普通和检查岗位配置权限",()=>{
    const page=require("../tongjianyun_supervision/page/school_role_menus/school_role_menus.json");
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    assert.equal(nav.items.find(r=>r.link_to===page.name).label,"角色与菜单权限");
    assert.deepEqual(page.roles.map(r=>r.role),["童健云管理员","市级监管员","区县监管员","集团管理员"]);
});
test("直达菜单检查覆盖单据、报表和独立页面，菜品与食材区分处理",()=>{
    const context={frappe:{},module:{exports:{}}};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../public/js/suite_navigation.js"),"utf-8"),context);
    const {restrictedRoute:blocked}=context.module.exports;
    const hidden=["DocType:Material Request","Report:ABC","Page:meal-quote-review","DocType:Item"];
    assert.ok(blocked(["List","Material Request"],hidden));
    assert.ok(blocked(["Form","Material Request","1"],hidden));
    assert.ok(blocked(["query-report","ABC"],hidden));
    assert.ok(blocked(["meal-quote-review"],hidden));
    assert.ok(blocked(["List","Item"],hidden));
    assert.ok(!blocked(["List","Item"],hidden,true));
    assert.ok(!blocked(["List","Purchase Order"],hidden));
    assert.ok(!blocked(["Form","Student"],[]));
});
