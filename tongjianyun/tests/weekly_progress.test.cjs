const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const script = fs.readFileSync(path.join(__dirname,"../public/js/weekly_progress.js"),"utf8");
function mount({teacher=false, action=false, report=false}={}) {
    const frappe = {}, calls=[];
    vm.runInNewContext(script,{frappe});
    const focus=teacher?"feedback":"request";
    const task={title:"提交申请",action:{kind:"form",name:"M",doctype:"Material Request",label:"去办理"}};
    const data={week:"2026-12-14",end:"2026-12-20",focus,nodes:[{
        key:focus,title:teacher?"进餐反馈":"采购申请",label:"待处理",state:"pending",role:"经办",
        owners:[],groups:[{tracking:{},instruction:"核对本周记录"}],issues:[],waiting:[],mine:action?[task]:[]
    }]};
    const panel={isConnected:true,closest:()=>null,querySelector:()=>({querySelector:()=>null})};
    const board={company:"School",canteen:"A",class_only:teacher,topics:report?{week:"周报"}:{},
        today:"2026-12-15",date:"2026-12-16",days:[{date:"2026-12-15"}]};
    frappe.tjyWeekProgress({panel,board,data,esc:String,icon:()=>"",act:a=>calls.push(a),openAssistant:(...a)=>calls.push(a)});
    return {html:panel.innerHTML,calls,click:name=>panel.onclick({target:{closest:()=>({dataset:{},hasAttribute:k=>k===name})}})};
}

test("仅对待我办理显示主操作，保留当前园所和食堂",async()=>{
    const {html,calls,click}=mount({action:true});
    assert.match(html,/待我处理/);
    await click("data-week-task");
    assert.equal(calls.length,1);
    assert.equal(calls[0].company,"School");
    assert.equal(calls[0].canteen,"A");
    assert.equal(calls[0].name,"M");
    assert.doesNotMatch(mount().html,/data-week-task/);
});
test("班级周进度不显示园方周报和食安入口",()=>{
    const {html}=mount({teacher:true});
    assert.match(html,/班级周进度/);
    assert.doesNotMatch(html,/周报解读|食安整改|采购申请/);
});
test("授权账号手动打开所选周的本地摘要",()=>{
    const {html,calls,click}=mount({report:true});
    assert.match(html,/周报解读/);
    assert.equal(calls.length,0);
    click("data-week-report");
    assert.deepEqual(calls,[["week","2026-12-16"]]);
});
