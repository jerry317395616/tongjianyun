const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const test = require("node:test");
const { runInNewContext } = require("node:vm");

const dates = ["2026-12-14", "2026-12-15"];
const keys = dates.map(d => d+"|午餐");
const part = (i,n) => keys[i]+"|主食|"+n;
function fixture(gaps=false) {
    const requests = [], events = {}, notices = [];
    let confirm = false, markup = "", finished = false;
    const element = {
        appendTo(){return this;}, remove(){return this;}, addClass(){return this;},
        html(){return this;}, text(){return this;}, prop(){return this;}, attr(){return this;}, removeAttr(){return this;},
        find(selector){return selector === ".rec-body" ? {...element, html(v){markup=v;return this;}} : this;},
        on(type, selector, f){events[type] = f || selector;return this;},
    };
    const config = {slots:["午餐"]};
    function preview(args) {
        function cells(prefix) {
            const rows = dates.flatMap((date,i) => ["早餐","早点","午餐","午点","晚餐"].map(slot => ({
                key:date+"|"+slot, day:date, slot, status:slot==="午餐"?"可填入":"已编排",
                menu:slot==="午餐"?"":"牛奶",
                dishes:slot!=="午餐"?[]:[0,1].map(n => {
                    const id = part(i,n), pinned = args.overrides[id], omit = args.optimization.avoid[id];
                    const bom = pinned || prefix+i+n+(omit?"new":"");
                    return {part:id,category:"主食",selected:{bom,label:bom,reason:"候选"},choices:[]};
                }),
            })));
            if (gaps) for (const r of rows.filter(r => r.slot==="晚餐")) {
                Object.assign(r,{status:"待补充",menu:"",dishes:[{category:"汤羹",selected:null,choices:[]}]});
            }
            return rows;
        }
        const summary = {repeated:0,overlap:null,meals:12,cost:null,energy:156.3,protein:4.2,estimated:true,
            ingredients:10,shortage:null,near:[],preferred:["<img>"]};
        return {days:dates,cells:cells("A"),can_fill:true,known_site:true,special_days:[],modified:"original",
            alternatives:[{mode:"rotation",title:"菜品轮换",summary},{mode:"supply",title:"备料与预算",summary,cells:cells("B")}]};
    }
    const frappe = {
        utils:{escape_html:v=>v.replaceAll("<","&lt;").replaceAll(">","&gt;"),icon:()=>""},
        async call({method,args}) {
            const action = method.split(".").at(-1);
            requests.push({action,args:structuredClone(args)});
            if (action==="settings") return {message:{config,active:config,version:2,manage:true}};
            if (action==="preview") return {message:preview(args)};
            assert.equal(action, "apply");
            return {message:{count:2}};
        },
        confirm(_,yes,no){if(confirm)yes();else no();}, show_alert(v){notices.push(v);},
    };
    runInNewContext(readFileSync(resolve(__dirname,"../public/js/menu_rule_editor.js"),"utf8"),{frappe,$:()=>element});
    const start = frappe.tjyMenuRuleEditor(element,{week:"W",company:"园",tab:"preview",key:keys[0],
        async finish(value){finished=value;}});
    return {start, requests, notices, approve(){confirm=true;}, done:()=>finished, html:()=>markup,
        click:(action,val)=>events.click.call({dataset:{action,val}}),
        input:(pref,value)=>events.input.call({dataset:{pref},value})};
}

test("comparison, manual choice, a locked serving and a local reroll keep other meals intact", async ()=>{
    const view = fixture();
    await view.start();
    assert.match(view.html(),/智能试排/);
    assert.match(view.html(),/价格待补/);
    assert.match(view.html(),/含估算/);
    assert.doesNotMatch(view.html(),/<img>/);
    assert.match(view.html(),/保留原餐/);
    await view.click("plan","supply");
    await view.click("lock","1");
    await view.click("plan","rotation");
    assert.match(view.notices.at(-1), /已锁定/);
    await view.click("reroll-meal");
    const last = view.requests.at(-1);
    assert.equal(last.action, "preview");
    assert.deepEqual(last.args.optimization.avoid,{[part(0,0)]:"B00"});
    assert.deepEqual(last.args.overrides,{[part(0,1)]:"B01",[part(1,0)]:"B10",[part(1,1)]:"B11"});
    await view.click("apply");
    assert.equal(view.requests.at(-1).action,"preview");
    view.approve();
    await view.click("apply");
    const write = view.requests.at(-1);
    assert.equal(write.action,"apply");
    assert.deepEqual(write.args.selected,{[keys[0]]:["B00new","B01"],[keys[1]]:["B10","B11"]});
    assert.equal(write.args.overrides[part(0,0)],"B00new");
    assert.equal(write.args.modified,"original");
    assert.equal(write.args.version,2);
    assert.ok(view.done());
});

test("preview groups absent recipes by meal and offers a direct link", async ()=>{
    const view=fixture(true);
    await view.start();
    assert.match(view.html(),/晚餐缺汤羹 · 2 餐/);
    await view.click("gap",dates[0]+"|晚餐");
    assert.match(view.html(),/缺少适龄配方/);
    assert.ok(!view.requests.some(r=>r.action==="apply"));
});

test("edits must be previewed before filling a single draft meal",async ()=>{
    const view=fixture();
    await view.start();
    view.approve();
    view.input("budget","7.50");
    view.input("seasonal","南瓜");
    view.input("local","稻米");
    await view.click("one");
    assert.equal(view.requests.length,2);
    await view.click("optimize");
    assert.deepEqual(view.requests.at(-1).args.optimization,{budget:"7.50",seasonal:"南瓜",local:"稻米",avoid:{}});
    await view.click("one");
    const write=view.requests.at(-1);
    assert.equal(write.action,"apply");
    assert.deepEqual(write.args.selected,{[keys[0]]:["A00","A01"]});
    assert.equal(write.args.optimization,undefined);
    assert.equal(write.args.activate_config,undefined);
});
