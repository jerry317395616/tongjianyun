const {test}=require("node:test");
const assert=require("node:assert/strict");
const {panel,tabs,metrics,schoolList}=require("../tongjianyun_supervision/page/regional_students/regional_students.js");

test("学生监管四个路由归入区域监管中心，不向学校岗位开放",()=>{
    const page=require("../tongjianyun_supervision/page/regional_students/regional_students.json");
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    const links=nav.items.filter(r=>r.link_to===page.name);
    assert.equal(links.length,4);
    assert.deepEqual(links.map(r=>panel([page.name,r.route])),Object.keys(tabs));
    assert.equal(panel([page.name,"constructor"]),"");
    assert.deepEqual(page.roles.map(r=>r.role),["童健云管理员","市级监管员","区县监管员","集团管理员","监管检查员"]);
});
test("有效的零请假率与未完成点名的空出勤率有不同显示",()=>{
    const cards=metrics({total:10,leave:0,present:3,absent:0,attendance_rate:null,leave_rate:0});
    assert.equal(cards[4][1],"—");
    assert.equal(cards[5][1],"0%");
    assert.equal(metrics({attendance_rate:98.1})[4][1],"98.1%");
});
test("学校选择器只在已授权列表中按名称、行政区和编码筛选",()=>{
    const a={id:"A1",title:"甲校",area:"西区"},b={id:"B2",title:"乙校",area:"东区"};
    assert.deepEqual(schoolList([a,b]," 东区 "),[b]);
    assert.deepEqual(schoolList([a,b],"甲"),[a]);
    assert.deepEqual(schoolList([a,b],"a1"),[a]);
    assert.deepEqual(schoolList([a],"B2"),[]);
});
