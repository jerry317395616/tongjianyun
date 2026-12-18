const test=require("node:test");
const assert=require("node:assert/strict");
const {filter,matches,options}=require("../public/js/admissions.js");
const row={company:"A",vendor:"V",scope:"蔬菜",title:"甲企业",school:"甲校",area:"城区",status:"已准入",pending:"待区域审核",operation:"续期",actions:["通过","退回","驳回"],options:[],history:[]};
test("审核中仍保留原准入状态，学校和供货范围可组合筛选",()=>{
    for(const state of ["待我审核","待审批","已准入"])assert.ok(matches(row,state));
    const found=filter([row,{...row,company:"B"}],{q:"蔬菜",area:"城区",company:"A"});
    assert.deepEqual(found,[row]);
    assert.deepEqual(filter(found,{q:"",blacklist:true}),[]);
    assert.equal(filter([{...row,history:[{op:"解除黑名单"}]}],{q:"",blacklist:true}).length,1);
});
test("区域批量审批不能混合企业、审批阶段或业务",()=>{
    assert.deepEqual(options([row,{...row,company:"B"}]),row.actions);
    for(const change of [{operation:"清退"},{pending:"待学校审核"},{vendor:"other"},{actions:[]}]){
        assert.deepEqual(options([row,{...row,...change}]),[]);
    }
});
