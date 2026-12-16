const {test}=require("node:test");
const assert=require("node:assert/strict");
const {panel,tabs,catalog,comparisons,ingredients,serving}=require("../tongjianyun_supervision/page/regional_dishes/regional_dishes.js");

function fixture(){
    const r={id:"one",company:"A",state:"已发布",code:"rice",modified:"2026-11-10"};
    const u={company:"A",code:"rice",site:"S",recipe:"one"};
    return {schools:[{id:"A"},{id:"B"}],
        items:[{code:"rice",title:"米饭"},{code:"other",title:"米饭"},{code:"site-only",title:"米饭"}],
        recipes:[r,{...r,id:"two"},{...r,id:"three",company:"B"},
            {...r,id:"four",code:"other",state:"草稿",incomplete:true}],
        usage:[{...u,actual:0},{...u,actual:5},{...u,actual:null}],external:[{company:"B",site:"T",menu:"米饭"}]};
}
test("four regional entries use one read-only page",()=>{
    for(const tab of Object.keys(tabs))assert.equal(panel(["regional-dishes",tab]),tab);
    assert.equal(panel(["regional-dishes","unknown"]),"");
});
test("catalog separates site-only items, schools and recipe versions",()=>{
    const data=fixture();
    const all=catalog(data);
    assert.deepEqual(all.totals,[2,2,3,1,1,1]);
    assert.equal(all.rows.length,3);
    assert.equal(all.rows[0].count,2);
    assert.equal(all.rows[0].history.length,3);
    assert.equal(all.rows[0].served,1);
    assert.deepEqual(all.usage.map(serving),["未供餐","已供餐","待确认"]);
    assert.equal(all.external.length,1);
    const selected=catalog(data,"A","S");
    assert.deepEqual(selected.totals,[1,1,2,1,0,0]);
    assert.equal(selected.external.length,0);
    assert.equal(catalog(data,"B").usage.length,0);
});
test("compare requires different schools, common item code and active versions",()=>{
    const data=fixture();
    assert.deepEqual([...comparisons(data).keys()],["rice"]);
    data.recipes[2].code="other";
    assert.equal(comparisons(data).size,0);
    data.recipes[3].state="已发布";
    assert.equal(comparisons(data).size,1);
    data.items[1].disabled=true;
    assert.equal(comparisons(data).size,0);
});
test("comparison combines duplicate materials in matching units without losing missing net weight",()=>{
    const base={code:"m",title:"米",unit:"Kg",gross:0.05,net:0.04};
    const rows=[...ingredients([base,{...base,unit:"Gram",gross:2,net:null},{...base,unit:"份"}]).values()];
    assert.equal(rows.length,2);
    assert.deepEqual(rows[0],{title:"米",unit:"克",gross:52,net:null});
});
