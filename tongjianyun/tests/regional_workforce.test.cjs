const {test}=require("node:test");
const assert=require("node:assert/strict");
const {summary,matches,panel,tabs}=require("../tongjianyun_supervision/page/regional_workforce/regional_workforce.js");
const a={worker:"A",company:"甲",site:"甲一",state:"有效",alerts:[],training:"已合格",morning:"通过",noon:"—"};

test("同校多食堂按人去重且取较差状态，空名单不显示合格率",()=>{
    assert.equal(summary([]).rate,"—");
    const rows=[a,{...a,site:"甲二",state:"已过期"},{...a,company:"乙",site:"乙一",state:"即将到期"}];
    assert.deepEqual(summary(rows),{total:2,valid:1,soon:1,expired:1,missing:0,pending:0,rate:"50.0%"});
    assert.equal(summary([a,{...a,worker:"B",state:"待核对"},{...a,worker:"C",state:"未生效"}]).rate,"33.3%");
});
test("筛选区分排班预警、证照核对、检查时段与补训",()=>{
    assert.equal(matches(a,"check"),false);
    assert.equal(matches({...a,noon:"缺记录"},"check"),true);
    assert.equal(matches({...a,morning:"异常"},"check"),true);
    assert.equal(matches({...a,training:"待补训"},"training"),true);
    assert.equal(matches({...a,state:"即将到期"},"valid"),true);
    assert.equal(matches({...a,state:"未生效"},"pending"),true);
    assert.equal(matches({...a,alerts:["排班日无有效证"]},"shift"),true);
    assert.equal(matches(a,"alerts"),false);
});
test("监管页面五个入口和受限角色一致",()=>{
    const page=require("../tongjianyun_supervision/page/regional_workforce/regional_workforce.json");
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    assert.deepEqual(page.roles.map(r=>r.role),["童健云管理员","市级监管员","区县监管员","集团管理员","监管检查员"]);
    const items=nav.items.filter(r=>r.link_to===page.name);
    assert.equal(items.length,5);
    assert.deepEqual(items.map(r=>[panel([page.name,r.route]),r.label]),Object.entries(tabs));
    assert.equal(panel([page.name,"constructor"]),"");
});
