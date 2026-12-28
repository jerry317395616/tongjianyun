/* Project the current user's Frappe links into work areas. The native tree remains intact. */
(() => {
    "use strict";
    const MOBILE="移动工作台", INTEGRATIONS="第三方集成中心", PATROL="AI 智能巡检中心", VISUAL="AI 视觉核验中心", AI="AI 智能管理中心";
    const MEAL="膳食与食堂", EDU="Education", REGION="区域监管中心", COCKPIT="智慧食堂驾驶舱";
    const WORK="我的工作台", SCHOOL="园务管理", CLASS="教育教学", FOOD="膳食管理",
        STOCK="采购与库存", SAFE="食品安全", STAFF="人事管理", FIN="财务与资产", BI="经营分析";
    const sections=[
        [WORK,"house",[
            ["今日工作","我的工作台 学校管理中心 教育主页 第三方集成中心 移动工作台 视觉核验中心"],
        ]],
        [SCHOOL,"school",[
            ["学籍与班级","学生档案 班级管理 监护人 学生日志 学生报告生成工具 学生及监护人联系方式"],
            ["招生入园","招生计划 招生申请 招生登记 课程报名"],
            ["园历与设置","学年 学期 教育设置"],
            ["园区与场地","校区 楼栋 楼层 教室 设施 教室预约"],
            ["住宿管理","宿舍楼 宿舍房间 宿舍床位 住宿分配 宿舍入住统计",true],
            ["典礼与活动","典礼 典礼报名 典礼资料 典礼资料类型",true],
            ["学籍分类","入学年份 学生类别 学生语言 学生院舍",true],
        ]],
        [CLASS,"book-open",[
            ["班级考勤","批量录入考勤 学生考勤记录 学生请假 学生月度考勤表 学生缺勤报表 按班级统计考勤"],
            ["课程与排课","教师 课程 科目 教学计划 科目排课 批量排课工具"],
            ["选科与培养","培养项目 学生选科 培养层级 学习领域 专业方向 技能类型 技能等级",true],
            ["考核与成绩","考核计划 考核组 考核类型 考核项目类型 批量录入考核结果 考核结果 成绩册 评分模板 评分等级",true],
            ["考核统计","考核计划进度 按课程统计考核 考核统计 最终考核成绩 成绩册统计",true],
            ["在线课程与测验","课程主题 教学文章 课程学习记录 题库 测验 测验记录",true],
        ]],
        [FOOD,"chef-hat",[
            ["膳食计划","学期膳食项目 每周膳食任务"],
            ["食谱管理","自定义周食谱 周食谱报表 食谱分析 食谱公示 本校膳食参考"],
            ["今日供餐","逐餐供餐与日结 到园成品交接 班级进餐反馈 陪餐预约与审核 陪餐登记与评价"],
            ["特殊膳食","特殊膳食安排 特殊餐交接"],
            ["菜品与食材","标准菜品库 标准菜品配方审核 标准食材库 本校食材库 配餐推荐规则"],
        ]],
        [STOCK,"truck",[
            ["需求与下单","采购申请 食材询价 供应商报价审核 采购订单 供应商档案 本校供应商准入 本校供货价"],
            ["配送与验收","供应商配送批次 食材扫码验收 采购收货记录"],
            ["库存管理","实时库存与效期 食材批次流转 食堂盘点报表"],
        ]],
        [SAFE,"clipboard-check",[
            ["现场检查","食品留样 食品安全检查 智能巡检中心 专项台账填报 本校预警设置"],
            ["异常与整改","监管数据质量 监管整改 家长膳食意见 本校投诉办理"],
            ["资质与证照","食堂资质与场所档案 食堂证照与健康证 食堂证照到期提醒 从业人员培训记录"],
        ]],
        [STAFF,"users",[
            ["人员与岗位","员工档案 部门 职务 食堂岗位配置 人员配置分析"],
            ["排班与出勤","班次类型 排班安排 员工打卡 员工考勤 员工请假"],
            ["薪资","薪资处理 工资单"],
        ]],
        [FIN,"wallet",[
            ["学生收费","收费计划 收费安排 收费单 缴费记录 学生收费汇总 按培养项目统计收费"],
            ["收费设置","收费方案 收费类别 收费标准"],
            ["供应商结算","供应商对账单 供应商对账与结算 采购发票 付款记录"],
            ["会计与规则","食堂会计凭证申请 食堂账务记录 会计凭证 地方采购与财务流程"],
            ["资产管理","资产档案 资产调拨 资产维修 资产分类"],
        ]],
        [BI,"chart-bar",[
            ["供餐质量","膳食台账 膳食质量指标 本校营养餐报表"],
            ["采购与消耗","食材采购与消耗分析 食材采购报表"],
            ["经营与收支","食堂经营报表 食堂收支报表"],
        ]],
        [COCKPIT,"gauge",[["智慧食堂","驾驶舱总览 组织机构 食安公示 智慧台账 食材溯源 带量营养 AI抓拍 厨房环境 设备点位"]]],
        [REGION,"shield-check",[
            ["首页","监管首页"],
            ["监管看板","数据概览 数据运行",false,"chart-bar"],
            ["学校管理","学校管理 行政区划 校区与食堂 数据完整性",false,"school"],
            ["人员与权限","人员与角色管理 角色与菜单权限 人员权限检查 调动与交接 学校维护授权",false,"shield-user"],
            ["工勤人员监管","工勤人员档案 健康证监管 晨午检记录 安全培训记录 工勤人员配置分析",false,"users"],
            ["学生监管","辖区学生档案 学生请假记录 辖区学生考勤 出勤统计分析",false,"graduation-cap"],
            ["陪餐监管","陪餐记录 陪餐预约 陪餐执行分析 陪餐异常与整改",false,"utensils"],
            ["菜品监管","学校菜品档案 菜品配方监管 菜品使用分析 菜品对比分析",false,"soup"],
            ["营养膳食监管","学校食谱监管 食谱成本分析 营养分析 营养达标分析 教育局价格指导",false,"salad"],
            ["采购监管","采购监管 历史采购订单 采购价格监测 食材采购比价",false,"shopping-cart"],
            ["食材监管","食材分类管理 区域食材库 学校食材管理 食材营养素管理 新品审批 食材定价管理",false,"tag"],
            ["监管局报表","监管局报表总览 留样记录表 洗消间消毒记录表 从业人员晨午检记录表 安全培训记录表 食品添加剂使用记录表 餐厨废弃物处理记录表 废油脂处理记录表 日管控记录表 周排查记录表 月调度记录表 报表完整性分析 监管报表归档",false,"clipboard-list"],
            ["营养餐报表","报表监管总览 周营养餐入出库表 月结算公示表 报表报送与审核 历史报表查询",false,"file-chart-column"],
            ["投诉监管","投诉记录 投诉督办 投诉统计分析",false,"messages-square"],
            ["预警监管","预警监管总览 学校预警记录 预警周期配置 预警接收配置 预警发送记录 预警处理与整改 预警统计分析",false,"bell"],
            ["台账监管","台账监管总览 学校综合台账 食品安全台账 采购与库存台账 营养与供餐台账 人员健康台账 财务收支台账 台账完整性检查 台账异常与整改",false,"book-open"],
            ["明厨亮灶","实时视频监控 摄像头管理 设备运行状态 视频巡查记录 AI违规报警 违规整改跟踪 AI报警统计分析",false,"video"],
            ["资金监管","资金收支总览 资金收入监管 资金支出监管 库存资金监管 膳食经费收支平衡 线上结算监管",false,"wallet"],
            ["库存报表","库存报表总览 入库明细表 入库汇总表 出库明细表 出库汇总表 退库明细表 退库汇总表 进销存汇总表 出入库综合分析",false,"layers"],
            ["库存监管","入库单监管 入库票证监管 退库单监管 出库单监管 实时库存监管 库存盘点监管 食材损耗监管",false,"warehouse"],
            ["供应商监管","辖区供应商档案 合作学校管理 供应商准入管理 供应商资质 供应商供货价 供应商黑名单 供应商采购分析",false,"truck"],
            ["系统管理","学校操作日志",false,"settings"],
        ]],
    ];
    const native={
        "HR Setup":{Employee:"员工档案",Department:"部门",Designation:"职务"},
        "Shift & Attendance":{"Shift Type":"班次类型","Shift Assignment":"排班安排","Employee Checkin":"员工打卡",Attendance:"员工考勤"},
        Leaves:{"Leave Application":"员工请假"},Payroll:{"Salary Slip":"工资单","Payroll Entry":"薪资处理"},
        Buying:{Supplier:"供应商档案"},Stock:{"Purchase Receipt":"采购收货记录"},
        Assets:{Asset:"资产档案","Asset Movement":"资产调拨","Asset Repair":"资产维修","Asset Category":"资产分类"},
        Accounts:{"Purchase Invoice":"采购发票","Payment Entry":"付款记录","Journal Entry":"会计凭证"},
    };
    const schoolKeys="学生档案 班级管理 学年 学期 招生申请 招生登记 监护人 批量录入考勤 学生考勤记录 学生请假 课程 教师 收费单 缴费记录";
    const management="学期膳食项目 每周膳食任务 自定义周食谱 采购申请 供应商报价审核 采购订单 逐餐供餐与日结 学生档案 班级管理 监管整改 食堂证照与健康证 供应商对账单 膳食台账 食堂经营报表";
    const priorities={
        "童健云管理员":management,"园务负责人":management,"System Manager":management,
        "食品安全员":"食品安全检查 监管整改 食堂证照与健康证 从业人员培训记录 食品留样",
        "教务主任":"学生档案 班级管理 招生登记 招生申请 学年 学期 课程",
        "园务经办员":"资产档案 资产调拨 资产维修",
        "出纳":"采购发票 付款记录 供应商对账单",
        "保健与食品安全员":"自定义周食谱 食谱公示 特殊膳食安排 每周膳食任务 食品留样 食品安全检查 监管整改 食堂证照与健康证 标准菜品库 标准食材库 食谱分析 家长膳食意见",
        "采购经办员":"采购申请 食材询价 供应商报价审核 采购订单 供应商配送批次 食材扫码验收 实时库存与效期 供应商档案 食材采购报表 每周膳食任务",
        "现场验收员":"供应商配送批次 食材扫码验收 到园成品交接 实时库存与效期 食材批次流转 食堂盘点报表 采购订单 监管整改",
        "库存主管":"食材扫码验收 实时库存与效期 食堂盘点报表 食材批次流转 供应商配送批次 采购订单 食材采购与消耗分析 逐餐供餐与日结",
        "厨房经办员":"逐餐供餐与日结 食品留样 特殊餐交接 陪餐登记与评价 食品安全检查 每周膳食任务 周食谱报表 实时库存与效期",
        "班级教师":"批量录入考勤 学生考勤记录 学生请假 班级进餐反馈 特殊餐交接 学生档案 班级管理 食谱公示",
        "财务经办员":"供应商对账单 供应商对账与结算 食堂会计凭证申请 食堂账务记录 食堂收支报表 采购发票 付款记录 收费单 缴费记录 资产档案",
    };
    const esc=value=>frappe.utils.escape_html(String(value??""));
    const icon=name=>frappe.utils.icon(name,"sm");
    const sessionKey=()=> "tjy:nav:v1:"+frappe.session.user;
    const preference=(key,fallback)=>{try{return JSON.parse(localStorage.getItem(sessionKey()+key))??fallback;}catch{return fallback;}};
    function remember(key,value){try{localStorage.setItem(sessionKey()+key,JSON.stringify(value));}catch{}}
    const returnsPath="/regional-returns/";
    let returnsAvailable=false,returnsChecked=false,stockAvailable=false,countsAvailable=false,lossesAvailable=false,issuesAvailable=false;
    function catalog(shells,route,returnsEnabled=false,stockEnabled=false,countsEnabled=false,lossesEnabled=false,issuesEnabled=false){
        const links=new Map();
        const org=shells["学校管理中心"]?.items?.find(r=>!r.hidden&&r.link_to==="school-center"&&r.route==="people");
        for(const shell of [MEAL,EDU,REGION,COCKPIT,PATROL,VISUAL,AI,MOBILE,"学校管理中心","第三方集成中心",...Object.keys(native)]){
            for(const item of shells[shell]?.items||[]){
                if(item.hidden||item.type!=="Link")continue;
                if(["meal-companion-booking","school-meal-reference","school-supply-rates","school-admissions","school-ledgers","school-complaints","school-warnings","school-nutrition-reports","school-foods"].includes(item.link_to) && shell!==MEAL)continue;
                if(["regional-home","regional-supervision","school-directory","school-role-menus","regional-staff","regional-workforce","regional-students","regional-companions","regional-dishes","regional-meal-cost","regional-pricing","regional-foods","regional-orders","regional-funds","regional-expenses","regional-stock-funds","regional-meal-balance","regional-settlements","regional-video","regional-alarms","regional-ledgers","regional-complaints","regional-warnings","regional-inventory","regional-bureau","regional-nutrition-reports","regional-receipts","regional-tickets","regional-vendors"].includes(item.link_to)&&shell!==REGION)continue;
                if(item.link_to==="school-directory"&&["access","logs"].includes(item.route)
                    &&frappe.session?.user!=="Administrator"&&!frappe.user_roles?.includes("童健云管理员"))continue;
                let label=item.label;


                if(native[shell]){
                    if(item.link_type!=="DocType")continue;
                    label=native[shell][item.link_to];
                    if(!label)continue;
                }
                if(item.link_type==="Workspace" && item.link_to===shell)label=shell===MEAL?WORK:"教育主页";
                if(shell===MOBILE){
                    if(item.link_to!=="mobile-work"||item.route)continue;
                    label=MOBILE;
                }
                if(shell===AI){
                    if(item.link_to!=="ai-center"||item.route)continue;
                    label="智能管理中心";
                }
                if(shell===VISUAL){
                    if(item.link_to!=="ai-visual"||item.route)continue;
                    label="视觉核验中心";
                }
                if(shell===PATROL){
                    if(item.link_to!=="ai-patrol"||item.route)continue;
                    label="智能巡检中心";
                }
                if(shell==="第三方集成中心"){
                    if(item.link_to!=="integration-center"||item.route)continue;
                    label=shell;
                }
                if(shell==="学校管理中心"){
                    if(item.link_to!=="school-center"||item.route)continue;
                    label="学校管理中心";
                }
                if(!label||links.has(label))continue;
                if(org && item.link_type==="DocType" && item.link_to==="Department"){
                    const href=route(org,false,"学校管理中心");
                    if(typeof href==="string" && href.startsWith("/desk/"))links.set(label,{label,href,shell:"学校管理中心",target:"school-center",tab:"people"});
                    continue;
                }
                const href=route(item,false,shell);
                if(typeof href!=="string"||!href.startsWith("/desk/"))continue;
                links.set(label,{label,href,shell,target:item.link_to,tab:item.route||""});
            }
        }
        // The independent plugin owns its login and grants. This link carries no identity or filters.
        if(returnsEnabled&&[...links.values()].some(link=>link.shell===REGION)){
            if(!links.has("退库单监管"))links.set("退库单监管",{label:"退库单监管",shell:REGION,href:returnsPath,plugin:true});
            if(issuesEnabled&&!links.has("出库单监管"))links.set("出库单监管",{label:"出库单监管",shell:REGION,href:returnsPath+"issues/",plugin:true});
            if(stockEnabled&&!links.has("实时库存监管"))links.set("实时库存监管",{label:"实时库存监管",shell:REGION,href:returnsPath+"stock/",plugin:true});
            if(countsEnabled)links.set("库存盘点监管",{label:"库存盘点监管",shell:REGION,href:returnsPath+"counts/",plugin:true});
            if(lossesEnabled)links.set("食材损耗监管",{label:"食材损耗监管",shell:REGION,href:returnsPath+"losses/",plugin:true});
        }
        // Show any site-added links in this same catalog, with their native permission checks.
        const known=new Set(sections.flatMap(([, ,blocks])=>blocks.flatMap(([,items])=>items.split(" "))));
        const custom=[...links.values()].filter(link=>!known.has(link.label)&&link.shell!==REGION);
        const areas=sections.map(([name,symbol,blocks])=>({
            name,symbol,blocks:blocks.map(([title,labels,optional,icon])=>({
                title,optional,icon,rows:labels.split(" ").map(label=>links.get(label)).filter(Boolean),
            })).filter(group=>group.rows.length),
        })).filter(area=>area.blocks.length);
        const extra=[...links.values()].filter(link=>link.shell===REGION&&!known.has(link.label));
        if(extra.length){
            let region=areas.find(a=>a.name===REGION);
            if(!region){region={name:REGION,symbol:"shield-check",blocks:[]};areas.push(region);}
            region.blocks.push({title:"其他功能",icon:"layout-grid",rows:extra});
        }
        if(custom.length && areas[0])areas[0].blocks.push({title:"园所自定义",rows:custom});
        return areas;
    }
    function common(areas,roles,shell,pinned=[]){
        const list=areas.flatMap(a=>a.blocks.flatMap(b=>b.rows));
        const byName=new Map(list.map(x=>[x.label,x]));
        const sources=Object.entries(priorities).filter(([role])=>roles.includes(role)).map(([,v])=>v.split(" "));
        if(!sources.length)sources.push(management.split(" "));
        const queue=shell===EDU?schoolKeys.split(" "):[];
        for(let i=0;i<Math.max(...sources.map(s=>s.length));i++)for(const s of sources)if(s[i])queue.push(s[i]);
        const result=new Set([WORK,"学校管理中心",...(shell===EDU?["教育主页"]:[]),...pinned,...queue]);
        return [...result].map(label=>byName.get(label)).filter(Boolean).slice(0,15);
    }
    let binding, surface, stateKey, activeModal, listener, lastItems;
    function grouped(){
        const areas=catalog(frappe.boot.module_sidebars,frappe.ui.sidebar_item.get_route,returnsAvailable,stockAvailable,countsAvailable,lossesAvailable,issuesAvailable);
        if(!frappe.model?.can_read?.("Item")){
            for(const area of areas)for(const section of area.blocks){
                section.rows=section.rows.filter(row=>row.label!=="标准食材库");
            }
        }
        for(const area of areas)area.blocks=area.blocks.filter(section=>section.rows.length);
        return areas.filter(area=>area.blocks.length);
    }
    function roles(){
        const rs=frappe.user_roles||[];
        return frappe.session.user==="Administrator"?["System Manager"]:rs;
    }
    function inHome(){
        return binding && binding.user===frappe.session.user && binding.host.isConnected &&
            binding.host.getClientRects().length && !binding.host.hasAttribute("aria-busy");
    }
    function controls(areas){
        if(!inHome())return;
        const {board,open}=binding;
        const add=(area,group,label,key,kind)=>{
            const entry=areas.find(a=>a.name===area);
            if(!entry)return;
            let block=entry.blocks.find(b=>b.title===group);
            if(!block){block={title:group,rows:[]};entry.blocks.push(block);}
            block.rows.push({label,run:()=>open(kind,key)});
        };
        if(board.can_manage_accounts)areas.push({name:"系统管理",symbol:"settings",blocks:[{title:"本园管理",
            rows:[["用户管理","users"],["岗位与权限","positions"],["权限检查","review"],["离职交接","handover"],["操作日志","history"]]
                .map(([label,key])=>({label,run:()=>open("accounts",key)}))}]});
        if(board.can_review_roles)add(SCHOOL,"园历与设置","岗位与权限管理","roles","desk");
        if(board.opening||board.coverage?.length)add(WORK,"今日工作","开园与岗位检查","opening","desk");
        if(board.canteen&&!board.class_only)add(FOOD,"膳食计划","供餐全流程","flow","desk");
        for(const [key,area,title] of [["readiness",FOOD,"今日供餐"],["station",FOOD,"今日供餐"],["issues",SAFE,"异常与整改"],
            ["forecast",STOCK,"需求与下单"],["settlement",FIN,"供应商结算"],["director",BI,"经营概览"]]){
            if(board.controls?.[key])add(area,title,board.controls[key],key,"control");
        }
        for(const [key,label] of Object.entries(board.topics||{}))add(WORK,"园务助手",label,key,"topic");
    }
    function selected(link){
        if((link.shell===REGION||link.shell===INTEGRATIONS||link.shell===PATROL||link.shell===VISUAL||link.shell===AI||link.shell===MOBILE)&&link.target){
            const path=frappe.get_route();
            const i=path.indexOf(link.target);
            if(i!==-1){
                const tab=path[i+1]||"";
                return (link.shell===INTEGRATIONS&&tab==="matching"?"people":tab)===link.tab;
            }
        }
        const url=new URL(link.href,location.origin);
        const normalize=p=>{try{return decodeURI(p);}catch{return p;}};
        const path=normalize(location.pathname).replace(/\/$/,"");
        const expected=normalize(url.pathname);
        if(path!==expected && (link.shell===REGION||link.label===WORK||link.label==="教育主页"||!path.startsWith(expected+"/")))return false;
        const current=new URLSearchParams(location.search);
        if(link.target==="Item"||link.label==="标准食材库")return current.get("layout")===url.searchParams.get("layout");
        return true;
    }
    function linkHTML(link,css=""){
        return `<a class="ts-link ${css}" href="${esc(link.href)}"${selected(link)?' aria-current="page"':""}>${esc(link.label)}</a>`;
    }
    function modal(initial){
        if(activeModal?.open)return;
        const areas=grouped();controls(areas);
        const box=document.createElement("dialog");
        box.className="ts-window";box.setAttribute("aria-label","全部功能");
        activeModal=box;
        let current=areas.find(x=>x.name===initial)||areas[0];
        if(!current)return;
        box.innerHTML=`<header><h2>${icon("layout-grid")} 全部功能</h2>
            <label>${icon("search")}<input type="search" aria-label="搜索功能" placeholder="查找功能或业务组"></label>
            <button type="button" aria-label="关闭" data-exit>×</button></header>
            <div class="ts-body"><nav aria-label="业务模块"></nav><section aria-live="polite"></section></div>
            <footer><span data-hint></span><button type="button" data-restore>恢复默认常用</button></footer>`;
        const $=q=>box.querySelector(q), input=$("input");
        const refresh=()=>{
            const term=input.value.trim().toLowerCase(), pins=getPins();
            $("nav").innerHTML=areas.map((a,i)=>`<button type="button" data-area="${i}" aria-pressed="${!term&&a===current}">${icon(a.symbol)}${esc(a.name)}</button>`).join("");
            let n=0;const parts=[];
            areas.forEach((a,i)=>{
                if(!term&&a!==current)return;
                a.blocks.forEach(({title,optional,rows},j)=>{
                    const found=rows.filter(r=>!term||[a.name,title,r.label,r.target].join(" ").toLowerCase().includes(term));
                    if(!found.length)return;
                    n+=found.length;
                    const cards=found.map(row=>{
                        const id=[i,j,rows.indexOf(row)].join("-"),on=pins.includes(row.label);
                        return `<div class="ts-unit">${row.href?linkHTML(row):`<button type="button" class="ts-run" data-run="${id}">${esc(row.label)}${icon("chevron-right")}</button>`}
                         ${row.href&&![WORK,"教育主页"].includes(row.label)?`<button class="ts-pin" type="button" aria-pressed="${on}" aria-label="${on?"取消常用":"设为常用"}·${esc(row.label)}" data-pin="${id}" title="${on?"取消常用":"设为常用"}">${on?"★":"☆"}</button>`:""}</div>`;
                    }).join("");
                    const heading=esc((term?a.name+" / ":"")+title);
                    const grid=`<div class="ts-cards">${cards}</div>`;
                    parts.push(optional&&!term?`<details><summary>${heading} · 按需使用</summary>${grid}</details>`:
                        `<div class="ts-part"><h3>${heading}</h3>${grid}</div>`);
                });
            });
            $("section").innerHTML=parts.join("")||'<p class="ts-none">未找到当前岗位可用的功能</p>';
            $("[data-hint]").textContent=`${n} 项 · 点星标固定到常用（${pins.length}/8）`;
        };
        function locate(id){
            const [i,j,k]=id.split("-").map(Number);
            return areas[i].blocks[j].rows[k];
        }
        input.oninput=()=>{refresh();$("section").scrollTop=0;};
        box.addEventListener("click",e=>{
            const item=e.target.closest("button,a");
            if(!item)return;
            const d=item.dataset;
            if(item.tagName==="A" && window.innerWidth<=992)e.stopPropagation();
            if(item.tagName==="A"||"exit" in d)return box.close();
            if("run" in d){box.close();if(inHome())locate(d.run).run();return;}
            if("area" in d){
                input.value="";current=areas[Number(d.area)];refresh();$("section").scrollTop=0;
                $(`[data-area="${d.area}"]`).focus();return;
            }
            const expanded=[...box.querySelectorAll("details")].map(t=>t.open);
            const offset=$("section").scrollTop;
            if("pin" in d){
                const {label}=locate(d.pin), old=getPins();
                if(old.length>=8&&!old.includes(label)){$("[data-hint]").textContent="已固定 8 项，请先取消一个星标。";return;}
                remember(":pins",old.includes(label)?old.filter(x=>x!==label):[...old,label]);
            } else if("restore" in d)remember(":pins",[]);
            else return;
            refresh();box.querySelectorAll("details").forEach((t,i)=>{t.open=expanded[i];});
            $("section").scrollTop=offset;
            if("pin" in d)$(`[data-pin="${d.pin}"]`)?.focus({preventScroll:true});
            mount(true);
        });
        box.onclose=()=>{box.remove();if(activeModal===box)activeModal=null;};
        document.body.append(box);refresh();box.showModal();
        if(!frappe.is_mobile())input.focus();
    }
    function getPins(){
        const pins=preference(":pins",[]);
        return Array.isArray(pins)?pins.filter(x=>typeof x==="string").slice(0,8):[];
    }
    const aliases={
        "辖区供应商档案":"供应商档案","数据运行":"运行看板","采购监管":"采购看板","学校管理":"学校档案","调动与交接":"人员调动与交接",
        "工勤人员配置分析":"人员配置分析","辖区学生档案":"学生档案","学生请假记录":"请假记录",
        "辖区学生考勤":"考勤记录","出勤统计分析":"出勤分析","陪餐异常与整改":"异常与整改",
        "学校菜品档案":"菜品档案","菜品配方监管":"配方监管","菜品使用分析":"使用分析",
        "菜品对比分析":"跨校对比","学校操作日志":"操作日志",
    };
    const regionLabel=label=>Object.hasOwn(aliases,label)?aliases[label]:label;
    function regionGroups(blocks,query){
        const words=query.trim().toLowerCase().split(/\s+/);
        return blocks.map(block=>({...block,rows:block.rows.filter(row=>{
            const text=[block.title,row.label,regionLabel(row.label)].join(" ").toLowerCase();
            return words.every(word=>text.includes(word));
        })})).filter(block=>block.rows.length);
    }
    function integrationGroups(items,route,shell=INTEGRATIONS){
        const groups=shell===MOBILE?[
            ["首页","house",[""]],
            ["手机使用","smartphone",["access","work","shortcuts"]],
            ["岗位与权限","shield-check",["roles","permissions","messages"]],
            ["作业管理","clipboard-list",["operations","sync","devices"]],
        ]:shell===AI?[
            ["首页","house",[""]],
            ["数字员工","bot",["agents","abilities","tasks","runs"]],
            ["智能决策","chart-bar",["scenario","menu","stock","cost"]],
            ["综合监管","shield-check",["check","funds","risk","trace","report"]],
            ["知识与学习","book-open",["knowledge","experience","feedback"]],
            ["自动化管理","timer",["scenes","schedule","rules"]],
            ["系统管理","settings",["services","tools","usage","audit"]],
        ]:shell===VISUAL?[
            ["首页","house",[""]],
            ["采集终端","smartphone",["phone","devices","online","captures"]],
            ["教职工考勤","user-check",["staff","events","staff-issues","month"]],
            ["影像管理","film",["photos","videos","exceptions","storage"]],
            ["就餐人数核验","utensils",["meals","classes","slots","gaps"]],
            ["异常处理","clipboard-check",["pending","history"]],
            ["统计分析","chart-bar",["staff-stats","meal-stats","accuracy","usage"]],
            ["基础设置","settings",["cameras","zones","rules","schedule","privacy"]],
        ]:shell===PATROL?[
            ["首页","house",[""]],
            ["智能巡检","scan",["live","records","tasks","test"]],
            ["预警处置","bell",["alarms","follow","false"]],
            ["统计分析","chart-bar",["stats","risk","reports"]],
            ["巡检设置","settings",["cameras","rules","policy","notify","usage"]],
        ]:[
            ["首页","house",[""]],
            ["数据管理","users",["organization","people","classes","students","families"]],
            ["同步管理","refresh-cw",["tasks","issues","history"]],
            ["基础设置","settings",["dingtalk","policy"]],
        ];
        const rows=new Map();
        for(const item of items||[]){
            if(item.hidden||item.type!=="Link"||item.link_to!==(shell===MOBILE?"mobile-work":shell===AI?"ai-center":shell===VISUAL?"ai-visual":shell===PATROL?"ai-patrol":"integration-center"))continue;
            const href=route(item,false,shell);
            if(typeof href!=="string"||!href.startsWith("/desk/"))continue;
            const tab=item.route||"";
            rows.set(tab,{href,tab,label:tab==="dingtalk"&&!items.some(i=>i.route==="policy"&&!i.hidden)?"本园资料检查":item.label,shell,target:item.link_to});
        }
        return groups.map(([title,icon,tabs])=>({title,icon,rows:tabs.map(tab=>rows.get(tab)).filter(Boolean)}))
            .filter(g=>g.rows.length);
    }
    function mountGroups(blocks,shell){
        const integration=shell!==REGION,patrol=shell===PATROL,visual=shell===VISUAL,mobile=shell===MOBILE;
        const node=surface;
        const current=blocks.find(b=>b.rows.some(selected));
        const home=current?.title==="首页";
        const pref=shell===AI?":ai":mobile?":mobile":visual?":visual":patrol?":patrol":integration?":integration":":region";
        const saved=preference(pref,null);
        const restored=saved?.path===location.pathname?saved.title:"";
        let expanded=home?(integration?blocks.find(b=>b.title!=="首页")?.title:restored):current?.title||restored;
        node.classList.add("ts-compact");
        node.innerHTML=`<label class="ts-search">${icon("search")}<input type="search" autocomplete="off"
            aria-label="搜索${shell===AI?"智能管理":mobile?"移动工作台":visual?"视觉核验":patrol?"智能巡检":integration?"第三方集成":"区域监管"}功能" placeholder="搜索功能"></label><nav aria-label="${shell===AI?"智能管理":mobile?"移动工作台":visual?"视觉核验":patrol?"智能巡检":integration?"第三方集成":"区域监管"}导航"></nav>`;
        const input=node.querySelector("input"),nav=node.querySelector("nav");
        const link=(r,top=false)=>`<a href="${esc(r.href)}" class="ts-link${top?" ts-home":""}"
            ${selected(r)?'aria-current="page"':""}>${top?icon("house"):""}<span>${esc(regionLabel(r.label))}</span></a>`;
        function render(){
            const searching=!!input.value.trim();
            nav.innerHTML=regionGroups(blocks,input.value).map(b=>{
                if(b.title==="首页")return b.rows.map(r=>link(r,true)).join("");
                const isOpen=searching||b.title===expanded;
                const id="ts-reg-"+blocks.findIndex(g=>g.title===b.title);
                const label=icon(b.icon)+`<span>${esc(b.title)}</span>`;
                const heading=searching?`<h4>${label}</h4>`:
                    `<button type="button" data-group="${esc(b.title)}" aria-expanded="${isOpen}" aria-controls="${id}">
                     ${label}${icon(isOpen?"chevron-down":"chevron-right")}</button>`;
                return `${heading}<div class="ts-sub" id="${id}" ${isOpen?"":"hidden"}>${b.rows.map(r=>link(r)).join("")}</div>`;
            }).join("")||'<p class="ts-no-match" role="status">未找到可用功能</p>';
        }
        input.oninput=render;
        input.onkeydown=e=>{
            if(e.key==="Escape"){input.value="";render();e.stopPropagation();}
            if(e.key==="Enter"&&!e.isComposing){e.preventDefault();nav.querySelector("a")?.click();}
        };
        nav.onclick=e=>{
            const group=e.target.closest("[data-group]");
            if(group){
                const title=group.dataset.group;
                expanded=expanded===title?"":title;
                remember(pref,{path:location.pathname,title:expanded});render();
                [...nav.querySelectorAll("button")].find(b=>b.dataset.group===title)?.focus({preventScroll:true});
            }else if(e.target.closest("a")&&input.value){
                input.value="";
                // Keep the anchor alive until Desk has handled its delegated click.
                requestAnimationFrame(()=>{if(node.isConnected&&node.contains(nav))render();});
            }
        };
        render();
        nav.querySelector("[aria-current]")?.scrollIntoView({block:"nearest"});
    }
    function mount(force=false){
        const sidebar=frappe.app?.sidebar;
        const shell=sidebar?.current_module;
        const target=document.querySelector(".body-sidebar-top > .sidebar-items");
        if(!target||![MEAL,EDU,REGION,INTEGRATIONS,PATROL,VISUAL,AI,MOBILE].includes(shell)||!frappe.ui.sidebar_item?.get_route||
           sidebar.edit_mode||target.closest(".editing")||
           (shell===EDU && !roles().some(r=>priorities[r]) && frappe.session.user!=="Administrator")){
            surface?.remove();surface=null;return;
        }
        const all=frappe.boot.module_sidebars;
        const key=[shell,location.pathname,location.search,frappe.session.user,
            (shell===REGION||shell===INTEGRATIONS||shell===PATROL||shell===VISUAL||shell===AI||shell===MOBILE)?frappe.get_route().join("/"):""].join("|");
        if(!force&&surface?.isConnected&&surface.nextElementSibling===target&&stateKey===key&&lastItems===all)return;
        const areas=grouped();
        const region=areas.find(a=>a.name===REGION);
        if(shell===REGION&&region&&!returnsChecked){
            returnsChecked=true;
            fetch(returnsPath,{method:"HEAD",credentials:"omit",redirect:"error",referrerPolicy:"no-referrer"})
                .then(response=>{
                    if(response.status===204&&response.headers.get("X-TJY-Plugin")==="regional-returns"){
                        returnsAvailable=true;
                        stockAvailable=response.headers.get("X-TJY-Stock")==="1";
                        countsAvailable=response.headers.get("X-TJY-Counts")==="1";
                        lossesAvailable=response.headers.get("X-TJY-Losses")==="1";
                        issuesAvailable=response.headers.get("X-TJY-Issues")==="1";
                        mount(true);
                    }
                }).catch(()=>{}); // Do not show a broken entry when the plugin is not installed.
        }
        const links=(shell===INTEGRATIONS||shell===PATROL||shell===VISUAL||shell===AI||shell===MOBILE)?integrationGroups(all[shell]?.items,frappe.ui.sidebar_item.get_route,shell)
            :shell===REGION?region?.blocks||[]:common(areas,roles(),shell,getPins());
        if(!links.length){surface?.remove();surface=null;return;}
        stateKey=key;lastItems=all;
        if(!surface?.isConnected||surface.nextElementSibling!==target){
            surface?.remove();surface=document.createElement("div");surface.className="ts-side";
            target.before(surface);
        }
        // Keep native Desk navigation on compact screens before the sidebar closes.
        surface.onclick=event=>{
            if(window.innerWidth<=992 && event.target.closest?.("a.ts-link"))event.stopPropagation();
        };
        const groupedMenu=shell===REGION||shell===INTEGRATIONS||shell===PATROL||shell===VISUAL||shell===AI||shell===MOBILE;
        surface.classList.toggle("ts-region",groupedMenu);
        surface.classList.toggle("ts-integrations",shell===INTEGRATIONS||shell===MOBILE||shell===VISUAL||shell===AI);
        if(groupedMenu)return mountGroups(links,shell);
        const section=areas.find(a=>a.blocks.some(b=>b.rows.some(selected)));
        const area=section?.name||(shell===EDU?SCHOOL:WORK);
        surface.classList.add("ts-compact");
        const other=section?.blocks.find(b=>b.rows.some(selected));
        const peers=other?.rows.filter(r=>!links.includes(r))||[];
        const rows=list=>list.map(r=>linkHTML(r)).join("");
        surface.innerHTML=`<div class="ts-bar"><button type="button" data-all>${icon("layout-grid")}全部功能</button>
          </div>
          ${binding?.board.can_manage_accounts&&binding.user===frappe.session.user&&binding.host.isConnected?`<div class="ts-bar"><button type="button" data-school-admin>${icon("users")}系统管理</button></div>`:""}
          <nav aria-label="常用功能">
          ${peers.length?`<h4>${esc(other.title)}</h4>${rows(peers)}`:""}
          <h4>常用</h4>${rows(links)}</nav>`;
        surface.querySelector("[data-all]").onclick=()=>modal(area);
        const admin=surface.querySelector("[data-school-admin]");
        if(admin)admin.onclick=()=>{if(inHome())binding.open("accounts","users");};
    }
    function schedule(){
        if(listener)return;
        listener=requestAnimationFrame(()=>{listener=null;mount();});
    }
    function restrictedRoute(path,hidden,ingredient){
        if(!Array.isArray(path)||!hidden?.length)return false;
        const [kind,entity]=path;
        if(["List","Form","Tree","Kanban","Calendar"].includes(kind)){
            if(entity==="Item" && kind==="List" && ingredient)return hidden.includes("Library:Ingredient");
            // Individual Item documents are scoped by their stored dish and ingredient markers.
            if(entity==="Item" && kind==="Form")return false;
            return hidden.includes("DocType:"+entity);
        }
        if(["query-report","report"].includes(kind))return hidden.includes("Report:"+entity);
        return hidden.includes("Page:"+kind);
    }
    function checkMenuRoute(){
        const hidden=frappe.boot?.tjy_hidden_menus;
        if(!hidden?.length)return;
        const query=new URLSearchParams(location.search);
        const ingredient=query.get("custom_tjy_standard_ingredient")==="1"||
            Number(frappe.route_options?.custom_tjy_standard_ingredient)===1;
        if(!restrictedRoute(frappe.get_route(),hidden,ingredient))return;
        frappe.show_alert({message:"当前学校的岗位菜单未开放此功能。",indicator:"orange"});
        frappe.set_route("Workspaces",MEAL);
    }
    function configureFlow(){
        const mode=frappe.boot?.tjy_flow_setup;
        if(!mode)return;
        if(mode==="provider"){
            return frappe.msgprint({
                title:"检查 DeepSeek 服务商",
                message:"已有服务商处于停用状态或使用其他地址。请核对服务商档案，确认使用 https://api.deepseek.com 后启用并刷新页面。原有设置不会被自动替换。",
                primary_action:{label:"查看服务商",action:()=>frappe.set_route("Form","Flow Provider","deepseek")},
            });
        }
        const reuse=mode==="reuse";
        const dialog=new frappe.ui.Dialog({
            title:"配置童健云 Flow",
            fields:[
                {fieldtype:"HTML",options:`<p>DeepSeek · deepseek-flash</p>
                    <p>${reuse?"使用站点已保存的 DeepSeek 密钥。":"密钥将保存在站点的 Flow 服务商密码字段。"}仅向 api.deepseek.com 请求模型列表进行验证。</p>
                    <p>启用后，内部岗位可从左侧 Dock 打开业务助手。家长和供应商仅使用各自门户的解读功能。使用模型会按服务商规则计费。</p>`},
                ...(reuse?[]:[{fieldname:"password",fieldtype:"Password",label:"DeepSeek API Key",reqd:1}]),
            ],
            primary_action_label:"验证并启用",
            async primary_action(values){
                dialog.disable_primary_action();
                try{
                    // Keep credentials out of the generic RPC client's argument history and diagnostics.
                    const response=await fetch("/api/method/tongjianyun.flow_setup.configure",{
                        method:"POST",credentials:"same-origin",redirect:"error",cache:"no-store",
                        headers:{"Content-Type":"application/json","X-Frappe-CSRF-Token":frappe.csrf_token},
                        body:JSON.stringify(reuse?{}:{password:values.password.trim()}),
                    });
                    if(!response.ok)return frappe.msgprint("未能启用 Flow，请刷新页面后核对系统权限和服务商配置。");
                    const {message}=await response.json();
                    if(!message?.ready)return frappe.msgprint(esc(message?.problem||"未能验证 DeepSeek 服务。"));
                    dialog.hide();
                    location.reload();
                }catch{
                    frappe.msgprint("未收到配置结果，请刷新页面确认状态。");
                }finally{
                    dialog.enable_primary_action();
                }
            },
            onhide(){dialog.fields_dict.password?.set_value("");},
        });
        dialog.fields_dict.password?.$input?.attr("autocomplete","new-password");
        dialog.show();
    }
    // The server only publishes these pages when an administrator has no usable scope.
    // Leave normal page initialization (including timers, camera access and RPCs) dormant.
    let canteenSaved=false;
    function setupGuide(page,key){
        const guide=frappe.boot?.tjy_module_setup;
        if(!guide?.pages.includes(key))return;
        const messages={
            "canteen-cockpit":["gauge","查看就餐人数、经费和设备运行情况"],
            "ai-patrol":["scan","配置巡检点位、检查规则和预警处理人"],
            "ai-visual":["scan-eye","配置核验点位、人员授权和采集时段"],
            "ai-center":["bot","查看经营分析、风险提醒和智能任务"],
            "mobile-work":["smartphone","设置移动工作台和岗位入口"],
            "school-center":["graduation-cap","管理部门、教职工和学生"],
            "integration-center":["puzzle","配置钉钉接入和同步范围"],
        };
        const [symbol,benefit]=messages[key];
        const schools=guide.schools, hasSchool=schools.length>0;
        const dt="Tongjianyun Canteen";
        const needsCanteen=["canteen-cockpit","ai-center","ai-patrol","ai-visual"].includes(key);
        const step=hasSchool?"启用食堂":needsCanteen?"关联学校并启用食堂":"在学校管理中关联并启用学校";
        const card=document.createElement("section");
        card.className="ts-setup";
        const choose=schools.length>1?`<label>所属学校<select>${schools.map(s=>`<option value="${esc(s)}">${esc(s)}</option>`).join("")}</select></label>`:
            hasSchool?`<strong>${esc(schools[0])}</strong>`:"";
        card.innerHTML=`<div class="ts-setup-icon">${icon(symbol)}</div>
            <h2>${hasSchool?"请先建立食堂档案":"请先设置学校"}</h2>
            <p>${step}后，即可${benefit}。</p>
            ${choose}
            <div class="ts-setup-actions">
                ${!hasSchool?'<button type="button" data-school>前往学校管理</button>':
                    guide.can_create?'<button type="button" data-new>建立食堂档案</button>':""}
                ${guide.can_read?'<button type="button" data-list>查看已有档案</button>':""}
                <button type="button" data-check>重新检查</button>
            </div>
            <small>${guide.can_read?"已有食堂可在档案中检查启用状态。":"设置完成后，请重新检查。"}</small>`;
        const company=()=>card.querySelector("select")?.value||schools[0];
        const bind=(selector,action)=>{
            const button=card.querySelector(selector);
            if(button)button.onclick=action;
        };
        bind("[data-school]",()=>frappe.set_route("school-directory"));
        bind("[data-new]",()=>frappe.new_doc(dt,{company:company()}));
        bind("[data-list]",()=>frappe.set_route("List",dt,{company:company()}));
        bind("[data-check]",()=>location.reload());
        page.main.empty().append(card);
        // Refresh the boot menus on return, without interrupting an in-progress form.
        return ()=>{if(canteenSaved)location.reload();};
    }
    function setup(){
        if(!frappe.router||!frappe.boot||!document.body)return;
        const guide=frappe.boot.tjy_module_setup;
        if(guide?.schools.length){
            frappe.ui.form.on("Tongjianyun Canteen",{after_save(frm){
                if(!Number(frm.doc.disabled)&&guide.schools.includes(frm.doc.company))canteenSaved=true;
            }});
        }
        frappe.router.on("change",()=>{
            activeModal?.close();
            checkMenuRoute();
            schedule();
        });
        checkMenuRoute();
        const observer=new MutationObserver(records=>{
            if(records.some(r=>r.target.closest?.(".body-sidebar")&&!r.target.closest(".ts-side")))schedule();
        });
        const sidebar=document.querySelector(".body-sidebar-container");
        if(sidebar)observer.observe(sidebar,{childList:true,subtree:true});
        schedule();
    }
    async function explain(canteen,report,live){
        const {topic,date,fingerprint}=report;
        const rpc=async (method,args)=>(await frappe.call({
            type:"POST",method:"tongjianyun.canteen_ops.flow_assistant."+method,args,
        })).message;
        let data=await rpc("generate",{canteen,topic,date,fingerprint});
        for(let i=0;i<45&&data.status==="Running"&&live();i++){
            await new Promise(done=>setTimeout(done,i<5?1000:2000));
            if(!live())return data;
            data=await rpc("result",{run:data.run});
        }
        return data;
    }
    // Drill-down filters live only for the chosen destination, never in shared storage.
    let jump;
    function regionalJump(label,filters){
        const row=frappe.tjySuite.regionalLinks().find(r=>r.label===label);
        if(!row)return;
        if(row.plugin)return location.assign(row.href);
        jump={target:row.target,tab:row.tab,user:frappe.session.user,filters,until:Date.now()+30000};
        return frappe.set_route([row.target,...(row.tab?[row.tab]:[])]);
    }
    function takeRegional(target){
        const request=jump;
        jump=null;
        const route=frappe.get_route(),index=route.indexOf(target);
        if(request?.target===target&&index!==-1&&(route[index+1]||"")===request.tab&&
           request.user===frappe.session.user&&request.until>Date.now())return request.filters;
    }
    frappe.tjySuite={
        regionalJump,takeRegional,setupGuide,configureFlow,
        schoolLinks:()=>grouped().flatMap(a=>a.blocks.flatMap(b=>b.rows)).filter(r=>r.shell!==REGION&&!r.plugin),
        explain,
        regionalLinks:()=>grouped().find(area=>area.name===REGION)?.blocks.flatMap(b=>b.rows)||[],
        open:modal,bind:context=>{binding=context;mount(true);},
    };
    if(typeof module!=="undefined"&&module.exports)module.exports={catalog,common,sections,restrictedRoute,regionGroups,regionLabel,integrationGroups};
    if(typeof document!=="undefined"){
        if(frappe.app?.sidebar)setup();
        else $(document).one("app_ready",setup);
    }
})();
