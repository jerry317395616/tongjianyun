const {test}=require("node:test");
const assert=require("node:assert/strict");
const {metrics,status,progress,panel,plus,ref,TABS}=require("../public/js/companion_visits.js");

test("跨校统计从实供要求计算，审批、签到和多人记录不增加已完成餐次",()=>{
    const counts=metrics([{required:2,done:1,unknown:0},{required:3,done:2,unknown:0}],
        [{unresolved:true},{unresolved:false}],[{status:"已通过"},{status:"已签到"},{status:"待审核"}]);
    assert.deepEqual(counts,{required:5,done:3,missing:2,unknown:0,rate:"60.0%",pending:1,issues:1});
    assert.equal(metrics([],[],[]).rate,"—");
    assert.equal(metrics([{required:2,done:1,unknown:1}],[],[]).rate,"—");
    assert.equal(status({unknown:1}),"规则待核对");
    assert.equal(status({missing:1}),"缺陪餐");
});
test("整改进度保留已销项、待复核和未发起状态",()=>{
    const issue={evaluation:"需改进",unresolved:true,findings:[]};
    assert.equal(progress(issue),"待发起整改");
    issue.findings=[{status:"待复核"}];
    assert.equal(progress(issue),"待复核");
    assert.equal(progress({...issue,unresolved:false,findings:[{status:"已销项"}]}),"已销项");
});
test("四个监管入口与学校预约页分开，门户请求不能带其他用户身份",()=>{
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    const page=require("../tongjianyun_supervision/page/regional_companions/regional_companions.json");
    const local=require("../tongjianyun_supervision/page/meal_companion_booking/meal_companion_booking.json");
    const items=nav.items.filter(r=>r.link_to===page.name);
    assert.deepEqual(items.map(r=>[panel([page.name,r.route]),r.label]),Object.entries(TABS));
    assert.ok(local.roles.some(r=>r.role==="园务负责人"));
    assert.ok(!local.roles.some(r=>["家长","市级监管员","供应商门户"].includes(r.role)));
    assert.equal(plus("2026-12-31",1),"2027-01-01");
    const input=ref("meal_parent",{site:"s",day:"2026-12-16",meal:"午餐",applicant:"other",check_code:"x",stage:"已通过"});
    assert.deepEqual(Object.keys(input),["mode","site","day","meal","version","id"]);
});
