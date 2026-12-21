const {test}=require("node:test");
const assert=require("node:assert/strict");
const ui=require("../tongjianyun_supervision/warning_ui.js");
const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
test("预警监管入口覆盖总览、记录、周期、接收、发送、整改和分析",()=>{
    const {current,titles}=ui("regional-warnings");
    const links=nav.items.filter(i=>i.link_to==="regional-warnings");
    assert.equal(links.length,7);
    for(const row of links)assert.equal(titles[current([row.link_to,row.route])],row.label);
    assert.equal(current(["regional-warnings","constructor"]),"");
});
test("学校设置仅提供周期和接收，重复周期零表示不重复",()=>{
    const {current,titles,interval,tone}=ui("school-warnings");
    assert.deepEqual(Object.keys(titles),["cycles","receivers"]);
    assert.equal(current(["school-warnings","messages"]),"cycles");
    assert.equal(interval(0),"不重复");
    assert.equal(tone("高"),"red");
    assert.equal(tone("已销项"),"green");
});
