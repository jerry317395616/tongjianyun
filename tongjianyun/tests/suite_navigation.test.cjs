const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");
const script=fs.readFileSync(path.join(__dirname,"../public/js/suite_navigation.js"),"utf8");
const context={frappe:{},module:{exports:{}}};
vm.runInNewContext(script,context);
const {catalog,common,sections}=context.module.exports;
const meal="膳食与食堂", edu="Education";
const item=(label,link_to,extra={})=>({label,type:"Link",link_type:"DocType",link_to,...extra});
const route=(link,editing,shell)=>link.link_to?"/desk/"+shell+"/"+link.link_to:undefined;

test("初次配置 Flow 仅在确认后向本站提交，复用密钥时不再收集密码",async()=>{
    for(const mode of ["new","reuse"]){
        const requests=[],notices=[];
        let dialog,reloads=0,cleared=false;
        const frappe={boot:{tjy_flow_setup:mode},csrf_token:"csrf",msgprint:x=>notices.push(x),
            utils:{escape_html:String},ui:{Dialog:class {
                constructor(opts){dialog=opts;this.fields_dict={password:{set_value:v=>cleared=v===""}};}
                show(){} hide(){dialog.onhide();} disable_primary_action(){} enable_primary_action(){}
            }}};
        const ctx={frappe,location:{reload:()=>reloads++},fetch:async (url,opts)=>{
            requests.push({url,opts});
            return {ok:true,json:async()=>({message:{ready:requests.length>1,problem:"核对密钥"}})};
        }};
        vm.runInNewContext(script,ctx);
        frappe.tjySuite.configureFlow();
        assert.equal(requests.length,0);
        assert.equal(dialog.fields.some(f=>f.fieldtype==="Password"),mode==="new");
        await dialog.primary_action({password:"placeholder"});
        assert.equal(reloads,0);
        assert.deepEqual(notices,["核对密钥"]);
        const {url,opts}=requests[0];
        assert.equal(url,"/api/method/tongjianyun.flow_setup.configure");
        assert.equal(opts.method,"POST");
        assert.equal(opts.headers["X-Frappe-CSRF-Token"],"csrf");
        assert.deepEqual(JSON.parse(opts.body),mode==="new"?{password:"placeholder"}:{});
        await dialog.primary_action({password:"placeholder"});
        assert.equal(reloads,1);
        assert.ok(cleared);
    }
});

test("工作区与驾驶舱入口图标互不重复，模块图标与侧栏一致",()=>{
    const cockpit=require("../tongjianyun_cockpit/sidebar/智慧食堂驾驶舱/智慧食堂驾驶舱.json");
    const region=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    const icons=new Map(sections.map(([name,symbol])=>[name,symbol]));
    assert.equal(new Set(icons.values()).size,sections.length);
    for(const shell of [cockpit,region])assert.equal(icons.get(shell.name),shell.header_icon);
    const groups=sections.find(([name])=>name===region.name)[2].map(b=>b[3]).filter(Boolean);
    assert.equal(new Set(groups).size,groups.length);
    assert.equal(new Set(cockpit.items.map(row=>row.icon)).size,cockpit.items.length);
});

test("十一个模块只收录已有的可访问链接，禁止从星标恢复无权限页面",()=>{
    const areas=catalog({
        [meal]:{items:[item("主页",meal,{link_type:"Workspace"}),item("采购申请","MR"),
            item("采购订单","PO",{hidden:true}),item("食材询价",null)]},
        Education:{items:[item("学生请假","Student Leave Application")]},
        Accounts:{items:[item("财务","Payment Entry",{hidden:true})]},
    },route);
    assert.equal(sections.length,11);
    assert.deepEqual(Array.from(areas,x=>x.name),["我的工作台","教育教学","采购与库存"]);
    const links=common(areas,["采购经办员"],meal,["采购订单","付款记录","学生请假"]);
    assert.deepEqual(Array.from(links,x=>x.label),["我的工作台","学生请假","采购申请"]);
    assert.ok(links[1].href.includes("/Education/"));
});
test("兼岗、园务和教育入口去重，完整目录中仍保留低频功能",()=>{
    const all=sections.flatMap(x=>x[2].flatMap(b=>b[1].split(" ")));
    assert.equal(new Set(all).size,all.length);
    const areas=catalog({[meal]:{items:all.map(l=>item(l,l))}},route);
    const standard=common(areas,["园务负责人","采购经办员"],meal);
    const education=common(areas,["园务负责人"],edu);
    assert.equal(standard.length,15);
    assert.equal(new Set(standard.map(r=>r.href)).size,standard.length);
    assert.ok(!education.some(x=>x.label==="宿舍床位"));
    assert.ok(education.findIndex(x=>x.label==="班级管理")<5);
    assert.ok(areas.some(x=>x.blocks.some(b=>b.optional && b.rows.some(r=>r.label==="宿舍床位"))));
});
test("不把未授权的第三方地址或非业务链接加入入口",()=>{
    const areas=catalog({[meal]:{items:[item("学生档案","Student")]}},()=>"https://outside.invalid");
    assert.equal(areas.length,0);
});
test("区域监管独立显示，历史食堂链接和无权限的看板不重复展示",()=>{
    const nav=require("../tongjianyun_supervision/sidebar/区域监管中心/区域监管中心.json");
    const shells={[meal]:{items:[item(nav.title,"regional-supervision",{link_type:"Page"})]}};
    assert.equal(catalog(shells,route).length,0);
    shells[nav.name]={items:nav.items};
    const areas=catalog(shells,(link,edit,shell)=>route(link,edit,shell)+(link.route?"/"+link.route:""));
    assert.deepEqual(Array.from(areas,a=>a.name),["区域监管中心"]);
    const links=areas[0].blocks.find(b=>b.title==="监管看板").rows;
    assert.equal(new Set(links.map(row=>row.href)).size,2);
    const orders=areas[0].blocks.find(b=>b.title==="采购监管").rows;
    assert.equal(new Set(orders.map(row=>row.href)).size,4);
    assert.equal(orders.filter(row=>row.label==="采购监管").length,1);
    assert.ok(links.every(row=>row.shell===nav.name));
});
test("退库监管只在已提供插件的区域菜单显示，入口不传账号和筛选数据",()=>{
    const region="区域监管中心";
    const shells={[region]:{items:[item("入库单监管","regional-receipts",{link_type:"Page"})]}};
    assert.equal(catalog(shells,route)[0].blocks[0].rows.length,1);
    assert.equal(catalog({},route,true).length,0);
    const group=catalog(shells,route,true)[0].blocks[0];
    assert.equal(group.title,"库存监管");
    const row=group.rows[1];
    assert.equal(row.label,"退库单监管");
    assert.equal(row.href,"/regional-returns/");
    assert.equal(row.plugin,true);
    assert.equal(catalog({},route,true,true).length,0);
    const stock=catalog(shells,route,true,true)[0].blocks[0].rows[2];
    assert.equal(stock.label,"实时库存监管");
    assert.equal(stock.href,"/regional-returns/stock/");
    assert.equal(stock.plugin,true);
    assert.equal(catalog({},route,true,true,true).length,0);
    assert.equal(catalog(shells,route,true,true)[0].blocks[0].rows.length,3);
    const counts=catalog(shells,route,true,true,true)[0].blocks[0].rows[3];
    assert.equal(counts.label,"库存盘点监管");
    assert.equal(counts.href,"/regional-returns/counts/");
    assert.equal(counts.plugin,true);
    assert.equal(catalog({},route,true,true,true,true).length,0);
    assert.equal(catalog(shells,route,true,true,true)[0].blocks[0].rows.length,4);
    const loss=catalog(shells,route,true,true,true,true)[0].blocks[0].rows[4];
    assert.equal(loss.label,"食材损耗监管");
    assert.equal(loss.href,"/regional-returns/losses/");
    assert.equal(loss.plugin,true);
    assert.equal(catalog({},route,true,true,true,true,true).length,0);
    const inventory=catalog(shells,route,true,true,true,true,true)[0].blocks[0].rows;
    assert.equal(inventory[2].label,"出库单监管");
    assert.equal(inventory[2].href,"/regional-returns/issues/");
    assert.equal(inventory[2].plugin,true);
});

test("驾驶舱独立导航仅展示授权页面",()=>{
    const name="智慧食堂驾驶舱";
    const links=[item("驾驶舱总览","canteen-cockpit",{link_type:"Page"}),item("设备点位","canteen-cockpit",{link_type:"Page",hidden:true})];
    const areas=catalog({[name]:{items:links}},route);
    assert.deepEqual(Array.from(areas,x=>x.name),[name]);
    assert.deepEqual(Array.from(areas[0].blocks[0].rows,x=>x.label),["驾驶舱总览"]);
});

test("视觉核验每个授权入口只出现一次，影像菜单跟随权限",()=>{
    const {integrationGroups}=context.module.exports;
    const {items}=require("../tongjianyun_visual/sidebar/ai_视觉核验中心/ai_视觉核验中心.json");
    const groups=list=>integrationGroups(list,route,"AI 视觉核验中心");
    const all=groups(items).flatMap(group=>group.rows.map(row=>row.tab));
    assert.equal(all.length,items.length);
    assert.equal(new Set(all).size,items.length);
    const media=groups(items).find(group=>group.title==="影像管理");
    assert.equal(media.rows.map(row=>row.tab).join(","),"photos,videos,exceptions,storage");
    const limited=items.filter(item=>!media.rows.some(row=>row.tab===item.route));
    assert(!groups(limited).some(group=>group.title==="影像管理"));
});
