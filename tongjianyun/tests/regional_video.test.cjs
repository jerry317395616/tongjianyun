const {test}=require("node:test");
const assert=require("node:assert/strict");
const video=require("../tongjianyun_supervision/page/regional_video/regional_video.js");
test("厨房调阅、查看状态、维护与日志入口分别授权",()=>{
    const view={video_live:true}, manage={video_manage:true}, audit={video_audit:true},巡查={video_patrol:true};
    const schools=[view,manage,audit,巡查];
    assert.deepEqual(video.allowed(schools,""),[view]);
    assert.deepEqual(video.allowed(schools,"devices"),[manage]);
    assert.deepEqual(video.allowed(schools,"patrol"),[audit,巡查]);
    assert.deepEqual(video.allowed(schools,"status"),schools);
});
test("分屏轮巡包含尾组，跳过离线、已停用和未接入通道",()=>{
    const rows=Array.from({length:19},(_,i)=>i);
    for(const n of [1,4,9,16]){
        const pages=Math.ceil(rows.length/n);
        assert.deepEqual(Array.from({length:pages},(_,i)=>video.nextGroup(rows,n,i)).flat(),rows);
        assert.deepEqual(video.nextGroup(rows,n,pages),rows.slice(0,n));
    }
    assert.deepEqual(["online","unknown","unbound","offline","disabled"].filter(state=>video.eligible({state})),["online","unknown"]);
});
test("设备和巡查链接保留子路径",()=>{
    assert.equal(video.panel(["regional-video","devices"]),"devices");
    assert.equal(video.panel(["regional-video","patrol"]),"patrol");
    assert.equal(video.panel(["regional-video","other"]),"");
});
