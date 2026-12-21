const {test}=require("node:test");
const assert=require("node:assert/strict");
const {totals,tasks,ranking}=require("../tongjianyun_supervision/page/regional_home/regional_home.js");
const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
const page=require("../tongjianyun_supervision/page/regional_home/regional_home.json");
const {regionGroups,catalog,regionLabel}=require("node:vm").runInNewContext(
    require("node:fs").readFileSync(require.resolve("../public/js/suite_navigation.js"),"utf8")+"\nmodule.exports",
    {frappe:{session:{user:"Administrator"}},module:{exports:{}}});
const route=r=>"/desk/"+r.link_to+(r.route?"/"+r.route:"");
const groups=items=>catalog({[nav.name]:{items}},route)[0].blocks;
test("监管首页是模块入口，原看板独立保留，分组覆盖全部可见路径",()=>{
    assert.equal(nav.items[0].link_to,page.name);
    assert.equal(page.module,nav.module);
    const all=groups(nav.items);
    assert.equal(all.length,22);
    assert.deepEqual([...all.find(g=>g.title==="投诉监管").rows].map(r=>r.label),["投诉记录","投诉督办","投诉统计分析"]);
    assert.deepEqual([...all.find(g=>g.title==="库存报表").rows].map(r=>r.label),["库存报表总览","入库明细表","入库汇总表","出库明细表","出库汇总表","退库明细表","退库汇总表","进销存汇总表","出入库综合分析"]);
    assert.deepEqual([...all.find(g=>g.title==="监管局报表").rows].map(r=>r.label),["监管局报表总览","留样记录表","洗消间消毒记录表","从业人员晨午检记录表","安全培训记录表","食品添加剂使用记录表","餐厨废弃物处理记录表","废油脂处理记录表","日管控记录表","周排查记录表","月调度记录表","报表完整性分析","监管报表归档"]);
    assert.deepEqual([...all.find(g=>g.title==="营养餐报表").rows].map(r=>r.label),["报表监管总览","周营养餐入出库表","月结算公示表","报表报送与审核","历史报表查询"]);
    assert.deepEqual([...all.find(g=>g.title==="明厨亮灶").rows].map(r=>r.label),["实时视频监控","摄像头管理","设备运行状态","视频巡查记录","AI违规报警","违规整改跟踪","AI报警统计分析"]);
    assert.deepEqual([...all.find(g=>g.title==="资金监管").rows].map(r=>r.label),["资金收支总览","资金收入监管","资金支出监管","库存资金监管","膳食经费收支平衡","线上结算监管"]);
    assert.deepEqual([...all.find(g=>g.title==="食材监管").rows].map(r=>r.label),["食材分类管理","区域食材库","学校食材管理","食材营养素管理","新品审批","食材定价管理"]);
    assert.deepEqual([...all.find(g=>g.title==="库存监管").rows].map(r=>r.label),["入库单监管","入库票证监管","退库单监管","出库单监管","实时库存监管"]);
    assert.deepEqual([...all.find(g=>g.title==="采购监管").rows].map(r=>regionLabel(r.label)),
        ["采购看板","历史采购订单","采购价格监测","食材采购比价"]);
    assert.deepEqual([...all.find(g=>g.title==="供应商监管").rows].map(r=>regionLabel(r.label)),
        ["供应商档案","合作学校管理","供应商准入管理","供应商资质","供应商供货价","供应商黑名单","供应商采购分析"]);
    assert.equal(new Set(all.flatMap(g=>g.rows.map(r=>r.href))).size,nav.items.length);
    assert.equal(regionLabel("菜品对比分析"),"跨校对比");
    assert.equal(regionGroups(all,"菜品 跨校")[0].rows[0].label,"菜品对比分析");
    assert.equal(regionGroups(all,"菜品配方监管")[0].rows.length,1);
});
test("搜索保留自定义入口，不还原被隐藏的分组",()=>{
    const all=groups([...nav.items.map(r=>({...r,hidden:r.link_to==="regional-dishes"})),
        {link_type:"Page",link_to:"extra-reg",type:"Link",label:"扩展监管"}]);
    assert.equal(regionGroups(all,"菜品").length,0);
    assert.equal(regionGroups(all,"扩展")[0].title,"其他功能");
});
const school={title:"甲",company:"a",people:null,students:null,workers:null,visits:null,sites:2,
    complete:7,expected:3,closed:0,missing:2,issues:0,resolved:0,pending:0,late:0,samples:0};
test("未核实的供餐和未授权专项不报零，不进入无分母排名",()=>{
    const agg=totals([school]);
    assert.equal(agg.people,null);
    assert.equal(agg.workers,null);
    assert.equal(agg.students,null);
    assert.equal(ranking([school],"resolved",11).length,0);
    assert.equal(ranking([school],"closed",11)[0].rate,0);
    assert.equal(ranking([{...school,complete:null}],"quality",11).length,0);
});
test("逾期事项与今日待办分开，留样和陪餐按餐次核对",()=>{
    const result=tasks([{...school,pending:3,late:1,samples:1,visits:{required:5,done:3,pending:1}}],11,true);
    const count=label=>result.find(t=>t.label.includes(label)).n;
    assert.equal(count("档案"),4);
    assert.equal(count("逾期未核实"),2);
    assert.equal(count("今日待核实"),1);
    assert.equal(count("待补陪餐"),2);
    assert.equal(count("整改待跟进"),2);
    assert.equal(count("留样"),1);
    assert.equal(count("待审核"),1);
});
test("多校排名按比例排序，统计覆盖学校和实供人次",()=>{
    const other={...school,people:80,students:20,closed:3,workers:{count:2},title:"乙"};
    assert.equal(ranking([school,other],"closed",11)[0].school.title,"乙");
    const summary=totals([school,other]);
    assert.equal(summary.people,80);
    assert.equal(summary.serving,1);
    assert.equal(summary.enrolled,1);
    assert.equal(summary.workerSchools,1);
});
