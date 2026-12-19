const {test}=require("node:test");
const assert=require("node:assert/strict");
const {match,summary,duplicates,pickSchools}=require("../public/js/regional_foods.js");
const item={code:"F1",title:"大米",group:"稻米",folder:"R",enabled:true,details:{display_name:"粳米"},aliases:"白米\n稻 米",status:"已匹配"};
test("食材查重和校内检索支持别名、全角字符及分类",()=>{
    const parents=new Map([["稻米","谷类"]]);
    for(const q of ["大米","白米","粳 米","Ｆ１"])assert.ok(match(item,q,"启用","p:谷类",parents));
    assert.ok(duplicates([item]," 稻米"));
    assert.ok(!match(item,"","","g:其他",parents));
    assert.ok(match(item,"","","f:R",parents));
});
test("启停和营养待补数分开统计",()=>{
    assert.deepEqual(summary([item,{...item,enabled:false,status:"缺少数据"}]),{enabled:1,disabled:1,missing:1});
});
test("按行政区划只选择有分配权的学校",()=>{
    const a={rights:["foods","food_assign"],areas:["city","county"]},b={rights:["foods"],areas:["city","county"]},c={rights:["food_assign"],areas:["city"]};
    assert.deepEqual(pickSchools([a,b,c],"city"),[a,c]);
    assert.deepEqual(pickSchools([a,b,c],"county"),[a]);
});
