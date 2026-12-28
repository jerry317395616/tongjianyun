const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const pages = {
    "ai-center": "intelligence",
    "ai-patrol": "patrol",
    "ai-visual": "visual",
    "canteen-cockpit": "cockpit",
    "school-center": "school",
    "mobile-work": "mobile",
    "integration-center": "integrations",
};
const read = file => fs.readFileSync(require.resolve(file), "utf8");
const navigation = read("../public/js/suite_navigation.js");

function mount(key, schools, create = true) {
    const actions = [], buttons = {};
    let card, afterSave, reloads = 0;
    const main = {empty(){return this;}, append(node){card=node;}};
    const frappe = {
        pages:{[key]:{}}, boot:{tjy_module_setup:{pages:[key], schools, can_create:create && schools.length>0, can_read:schools.length>0}},
        utils:{escape_html:s=>s.replaceAll("<","&lt;"),icon:()=>"•"},
        ui:{make_app_page:()=>({main}),form:{on(dt, events){afterSave=events.after_save;}}},
        app:{sidebar:{}}, router:{on(){}},
        new_doc:(dt, values)=>actions.push(["new",dt,values.company]),
        set_route:(...args)=>actions.push(args),
    };
    const document = {body:{},querySelector:()=>null,createElement(tag){
        assert.equal(tag,"section");
        return {querySelector(selector){
            if(selector==="select")return schools.length>1?{value:schools[1]}:null;
            return this.innerHTML.includes(selector.slice(1,-1))?(buttons[selector]={}):null;
        }};
    }};
    const ctx = vm.createContext({frappe, document, location:{reload:()=>reloads++},
        requestAnimationFrame:()=>1, MutationObserver:class {}});
    vm.runInContext(navigation,ctx);
    const file=key.replaceAll("-","_");
    vm.runInContext(read(`../tongjianyun_${pages[key]}/page/${file}/${file}.js`),ctx);
    const wrapper={}, page=frappe.pages[key];
    page.on_page_load(wrapper);
    page.on_page_show(wrapper);
    assert.equal(actions.length,0);
    return {card,buttons,actions,frappe,afterSave,show:()=>page.on_page_show(wrapper),reloads:()=>reloads};
}

test("four empty operational pages mount only the guide, without business requests",()=>{
    for(const key of ["ai-center","ai-patrol","ai-visual","canteen-cockpit"]){
        const view=mount(key,["甲园"]);
        assert.match(view.card.innerHTML,/请先建立食堂档案/);
        view.buttons["[data-new]"].onclick();
        assert.deepEqual(view.actions,[["new","Tongjianyun Canteen","甲园"]]);
        view.afterSave({doc:{company:"甲园",disabled:1}});
        view.show();
        assert.equal(view.reloads(),0);
        view.afterSave({doc:{company:"甲园",disabled:0}});
        assert.equal(view.reloads(),0);
        view.show();
        assert.equal(view.reloads(),1);
    }
});

test("guide respects school selection, form permissions and unaffected pages",()=>{
    const view=mount("ai-visual",["<甲园>","乙园"]);
    assert.doesNotMatch(view.card.innerHTML,/<甲园>/);
    view.buttons["[data-new]"].onclick();
    view.buttons["[data-list]"].onclick();
    assert.equal(view.actions[0][2],"乙园");
    assert.equal(view.actions[1][2].company,"乙园");
    assert.equal(view.frappe.tjySuite.setupGuide(null,"school-center"),undefined);
    assert.equal(mount("ai-patrol",["甲园"],false).buttons["[data-new]"],undefined);
});

test("a site without schools directs administrators to school management first",()=>{
    for(const key of Object.keys(pages)){
        const view=mount(key,[]);
        assert.match(view.card.innerHTML,/请先设置学校/);
        assert.equal(view.buttons["[data-new]"],undefined);
        view.buttons["[data-school]"].onclick();
        assert.deepEqual(view.actions,[["school-directory"]]);
    }
});
