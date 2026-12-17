const assert = require("node:assert/strict");
const test = require("node:test");
const {schoolRow,compare,purchases,tabFor,tabRoute,subFor}=require("../tongjianyun_supervision/page/regional_supervision/regional_supervision.js");
test("监管看板及采购分析菜单双向定位，旧地址仍然打开概览",()=>{
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    const page=require("../tongjianyun_supervision/page/regional_supervision/regional_supervision.json");
    assert.equal(nav.module,page.module);
    assert.equal(nav.title,"区域监管中心");
    assert.deepEqual(nav.items.filter(i=>i.link_to===page.name).map(i=>i.label),["数据概览","数据运行","采购监管","食材采购比价","供应商采购分析"]);
    nav.items.filter(i=>i.link_to===page.name).forEach((item,i)=>{
        const path=[item.link_to,item.route].filter(Boolean);
        assert.equal(item.link_type,"Page");
        assert.equal(item.link_to,page.name);
        if(i>2){
            assert.equal(tabFor(path),2);
            assert.equal(subFor([nav.title,...path]),i-2);
            return;
        }
        assert.deepEqual(tabRoute(i),path);
        assert.equal(tabFor(path),i);
        assert.equal(tabFor([nav.title,...path]),i);
    });
    assert.equal(tabFor(["regional-supervision"]),0);
    assert.equal(tabFor(["regional-supervision","unknown"]),0);
});
const base={name:"甲",currency:"CNY",sites:[],purchases:[],prices:[]};
const site={menus:1,approved:1,published:1,expected:1,closed:1,meals:3,sampled:3,actual:75,
    food_cost:150,findings:[],notes:[],nutrition:[82],orders:1,received:1,drafts:0,due:1,
    on_time:1,inspected:1,accepted:1};
test("缺数据不能被评为正常或视为零金额和零实供",()=>{
    const s=schoolRow(base);
    assert.equal(s.status,"暂无记录");
    for(const k of ["actual","amount","nutrition","sampleRate","cost"])assert.equal(s[k],null);
    assert.equal(purchases([s]).onTime,null);
    assert.equal(purchases([s]).pass,null);
    assert.equal(compare([s]).length,0);
});
test("多食堂按餐次加权，部分缺账不推算每餐成本，未销项有优先级",()=>{
    const s=schoolRow({...base,sites:[site,{...site,meals:1,sampled:0,actual:10,food_cost:null,
        findings:[{late:true}],nutrition:[]}]});
    assert.equal(s.sampleRate,75);
    assert.equal(s.nutrition,82);
    assert.equal(s.cost,null);
    assert.equal(s.status,"已逾期");
    assert.equal(s.pending,1);
    assert.equal(s.actual,85);
    assert.equal(schoolRow({...base,sites:[site]}).status,"已记录");
    assert.equal(schoolRow({...base,sites:[{...site,received:0}]}).status,"待跟进");
    assert.equal(schoolRow({...base,sites:[{...site,actual:0}]}).actual,0);
});
test("价格剔除本校并按其他学校采购量加权，单位、编码、币种均须相同",()=>{
    function price(name,value,qty,unit="Kg",currency="CNY",code="X"){
        return {...base,name,currency,prices:[{title:"土豆",code,unit,value,qty}]};
    }
    const rows=compare([price("乙",6,2),price("甲",16,1),price("丙",18,6),price("丁",10,2,"斤"),
        price("戊",2,3,"Kg","USD"),price("己",2,3,"Kg","CNY","Y")]);
    assert.equal(rows[0].school,"甲");
    assert.equal(rows[0].peer,3);
    assert.equal(rows.find(r=>r.school==="乙").peer,34/7);
    assert.equal(rows.filter(r=>r.high).length,1);
    assert.equal(rows.filter(r=>r.peer===null).length,3);
    assert.equal(compare([price("乙",5,1),price("甲",6,1)])[0].high,false);
});
test("金额、供应商、下单趋势与订单覆盖率使用相同筛选范围",()=>{
    const p=purchases([schoolRow({...base,sites:[site],purchases:[
        {date:"2026-12-10",code:"A",amount:7,inquiry:true,confirmed:false},
        {date:"2026-12-09",code:"B",amount:6,inquiry:false,confirmed:true},
        {date:"2026-12-10",code:"A",amount:2,inquiry:true,confirmed:true}
    ]})]);
    assert.equal(p.amount,15);
    assert.equal(p.vendors[0].amount,9);
    assert.deepEqual(p.days,[["2026-12-09",6],["2026-12-10",9]]);
    assert.equal(p.inquiry,200/3);
    assert.equal(p.confirmed,200/3);
    assert.equal(p.onTime,100);
    assert.equal(p.pass,100);
});
