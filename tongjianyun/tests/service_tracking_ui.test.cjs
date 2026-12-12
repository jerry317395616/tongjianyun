const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const test = require("node:test");
const { runInNewContext } = require("node:vm");

test("flow tracking switches from map, filters visible sources and opens the focused record",async ()=>{
    const events={}, routes=[];
    let html="", node, closed=false;
    const query={value:""}, count={};
    const panels=["编排周食谱 林老师 WEEK01","审核食谱与公示 园务负责人"].map(textContent=>({
        textContent, open:false,querySelector:()=>({focus(){},scrollIntoView(){}}),
    }));
    const work={
        querySelector(s){
            if (s==="[data-track-query]")return query;
            if (s==="[data-track-count]")return count;
            return panels[Number(s.match(/\d+/)[0])];
        },
        querySelectorAll:()=>panels,
    };
    const chips=["all","attention","late"].map(trackFilter=>({dataset:{trackFilter},setAttribute(_,v){this.pressed=v;}}));
    const box={
        0:{querySelectorAll:selector=>selector==="[data-track-filter]"?chips:[]},
        html(value){html=value;},
        find(selector){return [selector==="[data-week-work]"?work:{}];},
        on(_,selector,callback){events[selector]=callback;},
    };
    class Dialog {
        constructor(){this.fields_dict={flow:{$wrapper:box}};}
        set_secondary_action(){} set_secondary_action_label(){} show(){} hide(){closed=true;}
    }
    const steps=[
        {title:"编排周食谱",role:"保健员",status:"已送审",instruction:"核对",records:[
            {name:"WEEK01",doctype:"Task",label:"周任务",status:"已办结",actual:"2026-12-10 09:01",event:"实际完成"}],
            tracking:{task_count:1,people:["林老师"],planned:"2026-12-11",actual:"2026-12-10 09:01"}},
        {title:"审核食谱与公示",role:"园务负责人",status:"待审核",instruction:"核对",records:[
            {name:"WEEK02",doctype:"Task",label:"周任务",status:"待审核"}],
            tracking:{task_count:1,people:[],overdue:true,attention:true,focus:"WEEK02",focus_type:"Task",
                planned:"2026-12-11",reason:"请复核 <img src=x>",next_step:"审核食谱"}},
    ];
    const frappe={
        utils:{escape_html:v=>v.replaceAll("<","&lt;").replaceAll(">","&gt;")},
        ui:{Dialog}, set_route:(...args)=>routes.push(args),require:async()=>{},
        call:async()=>({message:{steps,mine:[],waiting:[],resources:[],mode:"自主经营"}}),
        tjyMealMap:{mount(_,callback){node=callback;}},
    };
    runInNewContext(readFileSync(resolve(__dirname,"../public/js/meal_service_flow.js"),"utf8"),{frappe});
    await frappe.tjyMealFlow.open({canteen:"a",week:"2026-12-14"});
    assert.equal(work.hidden,true);
    assert.match(html,/任务实际完成/);
    assert.match(html,/2026-12-10 09:01/);
    assert.match(html,/林老师/);
    assert.match(html,/经办岗位/);
    assert.match(html,/&lt;img src=x&gt;/);
    assert.doesNotMatch(html,/<img/);
    events["[data-track-filter]"]({currentTarget:chips[2]});
    assert.equal(work.hidden,false);
    assert.equal(chips[2].pressed,"true");
    assert.deepEqual(panels.map(p=>p.hidden),[true,false]);
    assert.equal(panels[1].open,true);
    query.value="WEEK01";
    events["[data-track-query]"]();
    assert.match(count.textContent,/没有匹配/);
    node("P");
    assert.equal(query.value,"");
    assert.equal(panels[0].hidden,false);
    assert.equal(panels[0].open,true);
    const id=html.match(/data-flow="(\d+)">查看待跟进原单/)[1];
    await events["[data-flow]"]({currentTarget:{dataset:{flow:id}}});
    assert.ok(closed);
    assert.deepEqual(routes,[["Form","Task","WEEK02"]]);
});
