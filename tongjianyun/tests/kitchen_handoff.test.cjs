const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

function setup() {
    const ui = {created: [], prompts: [], warnings: [], status: 0, events: {}, dialogs: []};
    const frappe = {
        realtime: {on: (event, fn) => {ui.events[event] = fn;}},
        db: {get_value: async (type, name) => {
            assert.equal(type, "Meal Kitchen Day");
            assert.equal(name,"PREV");
            return {message:{docstatus:ui.status}};
        }},
        datetime: {now_datetime: () => "2026-12-25 10:00:00"},
        utils: {escape_html:String},
        ui: {form:{on: (type, handlers) => {ui[type] = handlers;}}},
        prompt: (fields, done) => {ui.prompts.push({fields,done});},
        new_doc: (type, defaults, make) => {const doc={}; make(doc); ui.created.push({type, doc});},
        msgprint: s => ui.warnings.push(s),
    };
    const document = {
        hidden:false, querySelectorAll: () => ui.dialogs, addEventListener: (name,fn) => {ui.events[name] = fn;},
    };
    const ctx = vm.createContext({frappe,document, __: String, console,
        setInterval: (fn, ms) => {ui.tick = fn; assert.equal(ms,30000);return 1;},
        clearInterval: () => {ui.tick=null;}});
    for (const name of ["kitchen_context", "kitchen_stock_entry"]) {
        vm.runInContext(fs.readFileSync(path.join(__dirname, "../public/js", name+".js"), "utf8"),ctx);
    }
    return Object.assign(ui, {frappe,document,host:{isConnected:true,getClientRects:()=>[1],contains:()=>true}});
}

test("补录须填写实际时间，多来源先选食堂餐次，不写入未来记录", () => {
    const ui = setup(), create = ui.frappe.tjyNewSample;
    const source = {canteen:"C", company:"园", meal_day:"PREV", meal_type:"早餐", dish:"RICE"};
    create("2026-12-24",[source]);
    const first = ui.prompts[0];
    assert.match(first.fields[0].options,/2026-12-24.*早餐.*PREV/);
    first.done({at:"24:02"});
    create("2026-12-26",[source]);
    assert.equal(ui.created.length,0);
    first.done({at:"08:12"});
    assert.deepEqual(ui.created[0].doc,{...source,meal_date:"2026-12-24",sampled_at:"2026-12-24 08:12:00"});
    create("2026-12-25",[source,{canteen:"B",meal_type:"午餐",external_handover:"H"}]);
    const second = ui.prompts[1];
    second.done({});
    assert.equal(ui.created.length,1);
    second.done({source:"2"});
    assert.deepEqual(ui.created[1].doc,{canteen:"B",meal_type:"午餐",external_handover:"H",
        meal_date:"2026-12-25",sampled_at:"2026-12-25 10:00:00"});
});

const settle = () => new Promise(resolve => setImmediate(resolve));
test("实时事件只触发复查，其他弹窗和正在输入的表单保持原样", async () => {
    const ui = setup();
    let reloads = 0;
    ui.frappe.tjyKitchenWatch(ui.host,"PREV",() => {reloads++;});
    ui.events.list_update({doctype:"Meal Kitchen Day"});
    await settle();
    assert.equal(reloads,0);
    ui.status=1;
    ui.dialogs = [{contains:()=>false}];
    ui.tick();
    await settle();
    assert.equal(reloads,0);
    ui.dialogs = [{contains:host=>host===ui.host}];
    ui.document.activeElement = {matches:()=>true};
    ui.tick();
    await settle();
    assert.equal(reloads,0);
    ui.document.activeElement = null;
    ui.events.visibilitychange();
    await settle();
    assert.equal(reloads,1);
    assert.equal(ui.tick,null);
});

test("只收起执行受限的厨房草稿提交按钮，恢复时不覆盖未保存的修改", async () => {
    const ui=setup(), buttons=[];
    let cleared=0, dirty=false, loaded=0;
    const frm = {doc:{name:"STE",docstatus:0,custom_meal_kitchen_day:"DAY",__onload:{}},
        wrapper:ui.host,page:{clear_primary_action:()=>cleared++},toolbar:{get_action_status:()=>"Submit"},
        is_new:()=>false, is_dirty:()=>dirty, layout:{}, set_intro(){},
        reload_doc:()=>{loaded++;},add_custom_button:label=>buttons.push(label)};
    const refresh = ui["Stock Entry"].refresh;
    refresh(frm);
    assert.equal(cleared,0);
    frm.doc.__onload.tjy_stock_hold={message:"前一天未结",previous:true,day_name:"PREV"};
    refresh(frm);
    assert.equal(cleared,1);
    assert.deepEqual(buttons,["核对未结日期","重新核对条件"]);
    dirty=true;
    ui.status=1;
    ui.tick();
    await settle();
    assert.equal(loaded,0);
    dirty=false;
    ui.tick();
    await settle();
    assert.equal(loaded,1);
    assert.equal(ui.tick,null);
    frm.doc.docstatus=1;
    refresh(frm);
    assert.equal(cleared,1);
});

test("原生领用草稿携带原单入口，返回只重读一次并保留未保存内容", () => {
    const ui=setup(), buttons={}, routes=[];
    let loaded=0, dirty=false;
    const hold={message:"前日有 16 项余料待实盘",previous:true,day_name:"PREV"};
    const frm={doc:{name:"STE",company:"School",docstatus:0,custom_meal_kitchen_day:"DAY",__onload:{tjy_stock_hold:hold}},
        wrapper:ui.host,page:{clear_primary_action(){}},toolbar:{get_action_status:()=>"Submit"},
        is_new:()=>false, is_dirty:()=>dirty, layout:{}, set_intro:msg=>assert.match(msg,/16 项余料待实盘/),
        reload_doc:()=>{loaded++;},add_custom_button:(label,cb)=>{buttons[label]=cb;}};
    ui.frappe.set_route=(...args)=>routes.push(args);
    const refresh=ui["Stock Entry"].refresh;
    refresh(frm);
    buttons["核对未结日期"]();
    assert.deepEqual(routes,[["Form","Meal Kitchen Day","PREV"]]);
    assert.equal(ui.frappe.tjyKitchenOpen.returnTo.name,"STE");
    assert.equal(ui.frappe.tjyKitchenOpen.returnTo.company,"School");
    assert.equal(ui.frappe.tjyKitchenOpen.returnTo.stock,true);
    ui.frappe.tjyKitchenReturnStock="STE";
    refresh(frm);
    refresh(frm);
    assert.equal(loaded,1);
    ui.frappe.tjyKitchenReturnStock="STE";
    dirty=true;
    refresh(frm);
    assert.equal(loaded,1);
});
