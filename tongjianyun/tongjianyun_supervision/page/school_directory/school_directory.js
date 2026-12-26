(() => {
    "use strict";
    const route = "school-directory";
    const tabs = {"": "学校管理", areas: "行政区划", quality: "数据完整性", sites: "校区与食堂",
                  access: "学校维护授权", logs: "学校操作日志"};
    const rights = {read:"查看", create:"建档", edit:"编辑", disable:"启停", import:"导入", export:"导出", menus:"配置本校角色菜单", staff:"人员授权与调动", workers:"工勤人员监管（只读）", health_proof:"查看健康证原件", students:"学生档案（只读）", leaves:"学生请假记录（只读）", attendance:"学生考勤与统计（只读）", leave_reason:"查看请假事由", companion:"陪餐监管（只读）", visit:"监管员本人预约陪餐", meal_media:"查看陪餐现场影像", dishes:"菜品监管（只读）", dish_cost:"查看菜品参考成本", meal_cost:"食谱成本与营养监管（含食材价格及导出）", foods:"食材库查看", food_edit:"分类与校内档案维护", food_assign:"分校下发与停用", food_nutrition:"营养资料与新品申报", food_review:"新品与营养审核", funds:"资金收支汇总", fund_detail:"收入明细与凭证核对", fund_export:"资金收入导出", expenses:"资金支出汇总", expense_detail:"支出明细", expense_proof:"支出凭证与分录核对", expense_export:"资金支出导出", inv_reports:"库存报表与出退库单查看", inv_amount:"查看库存报表金额", inv_export:"导出与打印库存报表", inv_archive:"归档库存报表", stock_funds:"库存资金汇总", stock_detail:"库存资金明细与流水", stock_export:"库存资金导出", meal_balance:"膳食经费收支平衡（含生均）", balance_export:"收支平衡专报导出", balance_basis:"经费依据登记与复核", balance_rule:"经费预警规则设置", settlements:"线上结算汇总", settle_detail:"结算明细与供应商分析", settle_proof:"结算凭证核对", settle_export:"结算报表导出与打印", video:"视频设备目录与状态", video_live:"实时视频调阅", video_manage:"摄像头档案维护", video_patrol:"视频巡查登记", video_audit:"查看全校巡查与调阅日志", bureau:"查看监管局报表", bureau_media:"预览监管报表凭证", bureau_export:"打印及导出监管报表", bureau_archive:"归档监管报表", nr_week:"查看营养餐周报", nr_month:"查看营养餐月报", nr_export:"导出及打印营养餐报表", nr_return:"退回营养餐报表", cockpit:"智慧食堂驾驶舱（只读）", complaints:"投诉记录与统计", complaint_follow:"投诉督办", complaint_review:"投诉独立复核", complaint_contact:"查看投诉人联系方式", complaint_media:"查看投诉图片", complaint_export:"导出投诉台账（脱敏）", warnings:"预警监管查看", warn_cycles:"查看预警周期", warn_people:"查看接收及发送记录", warn_edit:"维护预警规则及接收人", warn_assign:"下发预警整改", warn_review:"复核预警整改及查看凭证", ledgers:"台账监管查看", ledger_media:"台账和整改照片", ledger_assign:"下发台账整改", ledger_review:"复核台账整改", ledger_export:"导出与打印台账", alarms:"AI 报警、整改进度与统计", alarm_image:"查看抓拍和整改图片", alarm_handle:"报警核实与下发整改", alarm_review:"报警整改复核", pricing:"食材定价查看", pricing_write:"定价与发布", pricing_review:"定价审核", guide_editor:"教育局指导价发布与审核（须分人办理）", receipts:"入库单监管（只读）", receipt_amount:"查看入库单价和金额", receipt_export:"导出入库单及食材明细", tickets:"入库票证监管（含票证编号）", receipt_proof:"预览入库票证及现场照片", ticket_download:"下载入库票证及照片原件", ticket_export:"导出入库票证台账", orders:"历史采购订单监管（只读，含单价）", order_export:"导出历史订单及食材明细", vendors:"查看供应商档案与合作学校", vendor_add:"新增供应商及关联学校", vendor_edit:"修改供应商及本校合作信息", vendor_cert:"查看供应商资质", vendor_proof:"查看供应商证照原件", vendor_cert_edit:"登记及提交供应商证照", rates:"查看供应商供货价", rate_write:"申请新增与调整供货价", rate_review:"审核供货价（不能自审）", rate_export:"导出供货价", admissions:"查看准入和黑名单", admit_apply:"申请准入与变更", admit_review:"区域准入审核", admit_block:"黑名单及存量履约处置"};
    function filterRows(rows, area, status, query, areas) {
        const q = query.trim().toLowerCase();
        return rows.filter(r => (!area || areas.get(r.area)?.codes.includes(area)) &&
            (!status || (status === "missing" ? r.missing.length : status === "inactive" ? r.disabled : !r.disabled)) &&
            [r.school_name,r.school_code,r.company,r.short_name,r.authority,r.area_label].some(s=>s?.toLowerCase().includes(q)));
    }
    const canSave = row => !row.disabled && row.rights.includes(row.version ? "edit" : "create");
    const tabFor = (path,admin) => {
        const part=path[path.indexOf(route)+1] || "";
        if (!Object.hasOwn(tabs,part) || (!admin && ["access","logs"].includes(part))) return "";
        return part;
    };
    if(typeof module!=="undefined" && module.exports) module.exports={filterRows,canSave,tabFor,tabs};
    if(typeof frappe==="undefined")return;

    frappe.pages[route].on_page_load = wrapper => {
        const page = frappe.ui.make_app_page({parent:wrapper, title:"学校管理", single_column:true});
        const root=document.createElement("section");
        root.className="tjy-sd";
        page.main.empty().append(root);
        const $=q=>root.querySelector(q);
        const esc=value=>frappe.utils.escape_html(String(value??""));
        const icon=name=>frappe.utils.icon(name,"sm");
        const badge=(text,tone="")=>`<span class="sd-badge ${tone}">${esc(text)}</span>`;
        const button=(action,label,style="",symbol="",id="")=>`<button type="button" class="sd-btn ${style}" data-do="${action}" data-id="${esc(id)}">${symbol?icon(symbol):""}${esc(label)}</button>`;
        const options=(pairs,selected="",empty="")=>(empty?`<option value="">${esc(empty)}</option>`:"")+
            pairs.map(([k,v])=>`<option value="${esc(k)}" ${k===selected?"selected":""}>${esc(v)}</option>`).join("");
        const table=(columns,body,empty="暂无记录")=>`<table><thead><tr>${columns.map(v=>`<th>${esc(v)}</th>`).join("")}</tr></thead><tbody>${body||`<tr><td class="sd-blank" colspan="${columns.length}">${esc(empty)}</td></tr>`}</tbody></table>`;
        const call=async (name,args={},type="POST")=>{
            const response=await frappe.call({method:"tongjianyun.tongjianyun_supervision.directory."+name,type,args});
            if(response.exc)throw new Error("请求失败");
            return response.message;
        };
        let data,tab,areas,extra,serial=0,search="",area="",status="",offset=0,current=[],busy=false;
        const size=25;
        const rowById=id=>data?.rows.find(r=>r.key===id);
        const eventNote=note=>String(note||"").replace(/\b(read|create|edit|disable|import|export|menus|staff|workers|health_proof|students|leaves|attendance|leave_reason|companion|visit|meal_media|dishes|dish_cost|meal_cost|guide_editor|foods|food_edit|food_assign|food_nutrition|food_review|funds|fund_detail|fund_export|expenses|expense_detail|expense_proof|expense_export|inv_reports|inv_amount|inv_export|inv_archive|stock_funds|stock_detail|stock_export|meal_balance|balance_export|balance_basis|balance_rule|settlements|settle_detail|settle_proof|settle_export|video|video_live|video_manage|video_patrol|video_audit|bureau|bureau_media|bureau_export|bureau_archive|nr_week|nr_month|nr_export|nr_return|cockpit|complaints|complaint_follow|complaint_review|complaint_contact|complaint_media|complaint_export|warnings|warn_cycles|warn_people|warn_edit|warn_assign|warn_review|ledgers|ledger_media|ledger_assign|ledger_review|ledger_export|alarms|alarm_image|alarm_handle|alarm_review|pricing|pricing_write|pricing_review|receipts|receipt_amount|receipt_proof|receipt_export|tickets|ticket_download|ticket_export|orders|order_export|vendors|vendor_add|vendor_edit|vendor_cert|vendor_proof|vendor_cert_edit|rates|rate_write|rate_review|rate_export|admissions|admit_apply|admit_review|admit_block)\b/g,k=>rights[k]);
        const label=r=>`<strong>${esc(r.school_name)}</strong><small>${esc(r.school_code||"未填编码")}${!r.company?" · 待关联公司":""}</small>`;
        const state=r=>r.disabled?badge("已停用","gray"):r.version?badge("已建档"):badge("待建档","amber");
        const areaOptions=(max,min=1)=>data.areas.filter(a=>!a.disabled && a.codes.length<=max && a.codes.length>=min)
            .map(a=>[a.code,a.label]);
        const links=(r,detail=false)=>`${button("view",detail?"详情":"查看","link","",r.key)}
            ${canSave(r)?button("edit",r.version?"编辑":"建档","link","",r.key):""}`;

        async function load(){
            const stamp=++serial;
            $("dialog")?.close();
            root.innerHTML='<div class="sd-blank">正在核对学校档案…</div>';
            try {
                const result=await call("directory",{},"GET");
                if(stamp!==serial)return;
                data=result;
                tab=tabFor(frappe.get_route(),data.admin);
                if(tab==="access"||tab==="logs")extra=await call(tab==="logs"?"history":"access_list",{},"GET");
                if(stamp!==serial)return;
                areas=new Map(data.areas.map(a=>[a.code,a]));
                if(!areas.has(area))area="";
                render();
            } catch(e) {
                if(stamp===serial)root.innerHTML=`<div class="sd-blank">未能加载学校资料，请核对账号授权和行政区划。 ${button("reload","重试")}</div>`;
            }
        }
        function render(){
            const list=["","quality","sites"].includes(tab);
            const has=action=>data.admin||data.rows.some(r=>r.rights.includes(action));
            const missing=data.rows.filter(r=>r.missing.length).length;
            const count=data.rows.filter(r=>!r.disabled).length;
            const nav=Object.entries(tabs).filter(([k])=>data.admin||!["access","logs"].includes(k));
            const tools=tab==="areas"&&data.admin ? button("new-area","新增区划","primary","plus") :
                tab==="access"?button("grant","新增授权","primary","plus"):
                tab===""?(has("import")?button("template","模板")+button("import","导入","", "upload"):"")+
                    (has("export")?button("export","导出","", "download"):"")+
                    (data.admin?button("new","新增学校","primary","plus"):""):"";
            root.innerHTML=`<header class="sd-head"><nav>${nav.map(([k,v])=>button("nav",v,tab===k?"active":"","",k)).join("")}</nav>
                <div class="sd-line">${button("reload","刷新","","refresh-cw")}${tools}</div></header>
                ${list?`<div class="sd-cards">${[["","学校总数",data.rows.length,"school"],["active","启用中",count,"check-circle"],
                ["missing","待补资料",missing,"edit"],["inactive","已停用",data.rows.length-count,"pause-circle"]].map(([k,v,n,i])=>
                `<button data-do="status" data-id="${k}" class="sd-card ${status===k?"chosen":""}">${icon(i)}${v}<b>${n}</b></button>`).join("")}</div>
                <div class="sd-line sd-tools"><input type="search" name="find" value="${esc(search)}" aria-label="搜索学校" placeholder="搜索学校、编码、主管部门…">
                <select name="areaFilter" aria-label="行政区划">${options(areaOptions(4),area,"全部行政区划")}</select>
                ${button("reset","重置","link")}<span>${esc(data.role)} · ${data.admin?"本站全部学校":"已授权学校"}</span></div>`:""}
                <div class="sd-table"></div><footer class="sd-line sd-bottom"></footer>
                <input type="file" accept=".csv,text/csv" name="csv" hidden><dialog></dialog>`;
            if(list)renderRows();
            else renderOther();
        }
        function renderRows(){
            current=filterRows(data.rows,area,tab==="quality"?"missing":status,search,areas);
            if(tab==="quality"&&status&&status!=="missing")current=current.filter(r=>r.disabled===(status==="inactive"));
            if(offset>=current.length)offset=0;
            const rows=current.slice(offset,offset+size);
            const empty=!data.admin&&!data.rows.length?"暂无学校档案权限，请联系童健云管理员核对学校授权。":
                tab==="quality"?"当前范围没有待补资料。":"暂无符合条件的学校。";
            let headers,body;
            if(tab==="quality"){
                headers=["学校 / 编码","行政区划","待补项","缺少的资料","操作"];
                body=rows.map(r=>`<tr><td>${label(r)}</td><td>${esc(r.area_label||"—")}</td>
                    <td>${badge(r.missing.length+" 项","amber")}</td><td class="sd-wrap">${esc(r.missing.join("、"))}</td><td>${links(r)}</td></tr>`).join("");
            }else if(tab==="sites"){
                headers=["学校 / 编码","启用校区","启用食堂","供餐模式","操作"];
                body=rows.map(r=>`<tr><td>${label(r)}</td><td>${r.campuses.filter(c=>!c.disabled).map(c=>esc(c.title)+(c.main?"（主校区）":"")).join("<br>")||"—"}</td>
                    <td>${r.canteens.map(c=>esc(c.title)).join("<br>")||"—"}</td><td>${r.canteens.map(c=>esc(c.mode||"—")).join("<br>")||"—"}</td><td>${links(r,true)}</td></tr>`).join("");
            }else{
                headers=["学校 / 编码","行政区划","学段 / 性质","在册学生","班级","食堂","资料核对","状态","操作"];
                body=rows.map(r=>`<tr><td>${label(r)}</td><td class="sd-wrap">${esc(r.area_label||"未关联")}</td>
                    <td>${esc(r.stage||"—")}<small>${esc(r.ownership)}</small></td><td>${r.students??"—"}</td><td>${r.classes??"—"}</td>
                    <td>${r.company?r.sites:"—"}</td><td>${r.missing.length?badge("缺 "+r.missing.length+" 项","amber"):badge("已完善")}</td>
                    <td>${state(r)}</td><td>${links(r)}</td></tr>`).join("");
            }
            $(".sd-table").innerHTML=table(headers,body,empty);
            $(".sd-table").scrollTop=0;
            $(".sd-bottom").innerHTML=`共 ${current.length} 所学校<span>${Math.floor(offset/size)+1} / ${Math.max(1,Math.ceil(current.length/size))}</span>
                ${offset?button("prev","上一页"):""}${offset+size<current.length?button("next","下一页"):""}`;
        }
        function renderOther(){
            let html,note;
            if(tab==="areas"){
                note="按省级、市级、区县、乡镇街道逐级维护。已有区划代码和上级不可修改。";
                html=table(["行政区划","代码","层级","状态","操作"],data.areas.map(a=>`<tr><td style="padding-left:${12+(a.codes.length-1)*24}px">
                    ${esc(a.title)}</td><td>${esc(a.code)}</td><td>${esc(a.level)}</td><td>${a.disabled?badge("已停用","gray"):badge("启用中")}</td>
                    <td>${data.admin?button("edit-area","编辑","link","",a.code)+(a.codes.length<4&&!a.disabled?button("child","新增下级","link","",a.code):""):"—"}</td></tr>`).join(""),"暂无行政区划");
            }else if(tab==="access"){
                note="仅可为已分配学校的独立监管账号授权。撤销后保留原有看板范围。";
                html=table(["监管账号","角色","授权学校","许可操作","操作"],extra.grants.map((g,i)=>`<tr><td>${esc(g.subject)}</td>
                    <td>${esc(g.assigned_role)}</td><td>${esc(g.company)}</td><td>${esc(g.actions.split(",").map(k=>rights[k]).join("、"))}</td>
                    <td>${button("grant","调整","link","",i)}${button("revoke","撤销","danger","",i)}</td></tr>`).join(""),"暂未授予监管账号学校档案权限");
            }else{
                note="显示最近 200 条学校档案、行政区划、授权和导出记录。";
                html=table(["时间","操作人","操作","对象","变更说明"],extra.map(g=>`<tr><td>${esc(g.creation.slice(0,19))}</td>
                    <td>${esc(g.operator)}</td><td>${esc(g.event_type)}</td><td>${esc(g.target)}<small>${esc(g.company)}</small></td>
                    <td class="sd-wrap">${esc(eventNote(g.summary))}</td></tr>`).join(""));
            }
            $(".sd-table").innerHTML=html;
            $(".sd-bottom").textContent=note;
        }

        function drawer(title,body,footer,submit){
            const d=$("dialog");
            d.innerHTML=`<form><header class="sd-line"><b>${esc(title)}</b>${button("close","关闭","link","x")}</header>
                <div class="sd-body">${body}</div><footer class="sd-line">${footer}</footer></form>`;
            d.querySelector("form").onsubmit=e=>{
                e.preventDefault();
                if(submit)run(()=>submit(Object.fromEntries(new FormData(e.target))));
            };
            if(!d.open)d.showModal();
            d.querySelector(".sd-body").scrollTop=0;
        }
        const save=label=>`<button class="sd-btn primary" type="submit">${label}</button>`;
        const field=(label,control,wide=false)=>`<label class="${wide?"wide":""}">${esc(label)}${control}</label>`;
        const input=(key,value,attr="")=>`<input name="${key}" maxlength="140" value="${esc(value)}" ${attr}>`;
        function school(row={},editing=false){
            $("dialog").dataset.school=row.key||"";
            const frozen=editing?new Set(data.admin?[]:data.locked):new Set(Object.keys(data.fields));
            const available=data.rows.filter(r=>r.company&&!r.version).map(r=>[r.company,r.company]);
            const company=editing&&data.admin&&!row.company?
                `<select name="company">${options(available,"","暂不关联，先建立档案")}</select>`:
                `<strong>${esc(row.company||"未关联")}</strong>`;
            const fields=Object.entries(data.fields).map(([k,v])=>{
                const value=row[k]||"";
                let control;
                if(frozen.has(k))control=`<strong>${esc((k==="area"?row.area_label:value)||"—")}</strong>`;
                else if(k==="area")control=`<select name="area">${options(areaOptions(4,3),value,"选择区县或乡镇街道")}</select>`;
                else if(data.options[k])control=`<select name="${k}">${options(data.options[k].map(x=>[x,x]),value,"请选择")}</select>`;
                else if(k==="address")control=`<textarea maxlength="500" name="address">${esc(value)}</textarea>`;
                else control=input(k,value,k==="school_name"?"required":"");
                return field(k==="area"?"行政区划":v+(k==="school_name"&&editing?" *":""),control,["area","address"].includes(k));
            }).join("");
            const stats= row.key?`<div class="sd-note">${state(row)}　${row.company?`在册 ${row.students??"—"} 人 · ${row.classes??"—"} 个班 · ${row.employees??"—"} 名在职员工 · ${row.sites} 个食堂`:"未关联业务公司"}
                ${row.missing.length?`<small>待补充　${esc(row.missing.join("、"))}</small>`:""}</div>`:"";
            const facilities=editing?"":`
                ${row.company?`<div class="sd-line sd-related">
                    ${data.admin&&!row.disabled?button("accounts","用户与岗位","","users",row.key):""}
                    ${row.sites?button("served","核对今日供餐","","utensils",row.key):""}
                </div><small data-served aria-live="polite"></small>`:""}
                <h4>校区与食堂</h4>
                ${row.campuses.map((c,i)=>`<p>${esc(c.title)} · ${esc(c.code)} ${c.main?"主校区":""} ${c.disabled?"已停用":""}
                ${data.campus_access&&!row.disabled?button("campus","编辑校区","link","",i):""}</p>`).join("")}
                ${data.campus_access&&row.company&&!row.disabled?button("campus","新增校区","link","plus"):""}
                ${row.canteens.map(c=>`<p>${esc(c.title)}　${esc(c.mode)}　${esc([c.city,c.district].filter(Boolean).join(" / "))}
                ${data.canteen_access?button("canteen","打开食堂","link","",c.name):""}</p>`).join("")||"暂无启用食堂"}`;
            const controls=editing?button("close","取消")+save("保存档案"):
                (row.version&&row.rights.includes("disable")?button("toggle",row.disabled?"启用档案":"停用档案",row.disabled?"":"danger","",row.key):"")+
                (canSave(row)?button("edit",row.version?"编辑档案":"补充建档","primary","",row.key):"");
            drawer(!row.key?"新增学校":editing?"维护学校资料":"学校详情",
                `${stats}<h4>基础资料</h4><div class="sd-grid">${field("关联公司",company,true)}${fields}</div>
                ${editing&&data.admin?'<small>独立建档须填学校编码。关联公司后不可换绑，学校名称不会改动公司名称。</small>':""}${facilities}`,
                controls,editing?values=>mutate("save_school",{data:{key:row.key||"",version:row.version||"",...values}}):null);
        }
        async function accounts(company){
            $("dialog").close();
            await frappe.require("/assets/tongjianyun/js/regional_accounts.js?v=20261226.teachers.js");
            return frappe.tjySchoolAccounts(company,"users",load);
        }
        function campusForm(row,id){
            const old=id===""?null:row.campuses[Number(id)];
            drawer(old?"编辑校区":"新增校区",`<div class="sd-note">${esc(row.school_name)}<small>启用首个校区后，部分新业务单据将要求选择校区。</small></div>
                <div class="sd-grid">
                ${field("校区名称 *",input("title",old?.title,old?"readonly":"required"))}
                ${field("校区编码 *",input("code",old?.code,"required"))}
                ${field("校区地址",input("address",old?.address),true)}
                ${field("校区电话",input("phone",old?.phone),true)}</div>
                <label class="sd-check"><input type="checkbox" name="main" ${old?.main?"checked":""}> 主校区</label>
                ${old?`<label class="sd-check"><input type="checkbox" name="disabled" ${old.disabled?"checked":""}> 停用校区</label>`:""}`,
                button("view","返回","","",row.key)+save("保存校区"),v=>mutate("campus_save",{data:{...v,company:row.company,
                    key:old?.key||"",version:old?.version||"",main:v.main==="on",disabled:v.disabled==="on"}}));
        }
        function areaForm(code,parent=""){
            const row=areas.get(code);
            const parents=areaOptions(3);
            drawer(row?"编辑行政区划":"新增行政区划",`<div class="sd-grid">
                ${field("上级区划",`<select name="parent" ${row?"disabled":""}>${options(parents,row?.parent||parent,"无上级，建立省级区划")}</select>`,true)}
                ${field("区划代码 *",input("code",code,`required pattern="[0-9]{2,12}" placeholder="2 至 12 位数字" ${row?"readonly":""}`))}
                ${field("区划名称 *",input("title",row?.title,"required"))}</div>
                ${row?`<label class="sd-check"><input type="checkbox" name="disabled" ${row.disabled?"checked":""}> 停用区划</label>`:""}
                <small>沿用本地正式区划代码。停用前须先处理下级区划和关联学校。</small>`,
                button("close","取消")+save("保存区划"),v=>mutate("area_save",{data:{...v,parent:row?.parent||v.parent||"",
                    version:row?.version||"",disabled:v.disabled==="on"}}));
        }
        function grantForm(id){
            const old=id!==""?extra.grants[Number(id)]:null;
            const users=extra.candidates.filter(u=>!old||u.user===old.subject);
            if(!users.length)return frappe.msgprint("没有可选的独立监管账号。请先分配监管角色和学校范围，原授权仍可撤销。");
            drawer(old?"调整学校授权":"新增学校授权",`<div class="sd-grid">
                ${field("监管账号",`<select required name="user">${options(users.map(u=>[u.user,u.title+" · "+u.role+" · "+u.user]),old?.subject)}</select>`,true)}
                ${field("授权学校",'<select required name="company"></select>',true)}</div>
                <h4>允许操作</h4><div class="sd-options"></div><div class="sd-note">菜单配置和人员管理需分别勾选。“人员授权与调动”可给本校普通业务账号分配岗位、限定权限和停用账号。查看健康证原件、学生请假事由、陪餐现场影像、监管员本人预约、菜品参考成本和食谱成本监管需分别授权。</div>`,
                button("close","取消")+save("保存授权"),v=>mutate("set_access",{data:{user:v.user,company:v.company,
                    version:old?.version||"",actions:["read",...Object.keys(rights).filter(k=>k!=="read"&&v[k])]}}));
            const setChoices=()=>{
                const u=users.find(x=>x.user===$('[name="user"]').value);
                const list=data.rows.filter(r=>r.company&&u.companies.includes(r.company)&&
                    (old?r.company===old.company:!extra.grants.some(g=>g.subject===u.user&&g.company===r.company)));
                $('[name="company"]').innerHTML=options(list.map(r=>[r.company,r.school_name+" · "+r.company]),old?.company,
                    list.length?"":"没有可授权学校");
                const actions=old?.actions.split(",")||[];
                $(".sd-options").innerHTML=Object.entries(rights).map(([k,v])=>`<label class="sd-check"><input type="checkbox" name="${k}"
                    ${k==="read"||actions.includes(k)?"checked":""} ${k==="read"||(u.role==="监管检查员"&&!["workers","health_proof","students","leaves","attendance","leave_reason","companion","visit","meal_media","dishes","dish_cost","meal_cost","foods","pricing","funds","expenses","stock_funds","inv_reports","meal_balance","settlements","video","video_live","alarms","alarm_image","ledgers","ledger_media","bureau","bureau_media","nr_week","nr_month","cockpit","complaints","warnings","warn_cycles","warn_people","orders","receipts","receipt_amount","receipt_proof","tickets","vendors","vendor_cert","vendor_proof","rates","admissions"].includes(k))?"disabled":""}>${v}</label>`).join("");
                const workers=$('[name="workers"]'), proof=$('[name="health_proof"]');
                workers.onchange=()=>{proof.disabled=!workers.checked;if(proof.disabled)proof.checked=false;};
                workers.onchange();
                const leave=$('[name="leaves"]'), reason=$('[name="leave_reason"]');
                leave.onchange=()=>{reason.disabled=!leave.checked;if(reason.disabled)reason.checked=false;};
                leave.onchange();
                const companion=$('[name="companion"]');
                companion.onchange=()=>{
                    for(const name of ["visit","meal_media"]){
                        const field=$('[name="'+name+'"]');
                        field.disabled=!companion.checked;
                        if(field.disabled)field.checked=false;
                    }
                };
                companion.onchange();
                const dishes=$('[name="dishes"]'), cost=$('[name="dish_cost"]');
                dishes.onchange=()=>{cost.disabled=!dishes.checked;if(cost.disabled)cost.checked=false;};
                dishes.onchange();
                const meal=$('[name="meal_cost"]'), guide=$('[name="guide_editor"]');
                meal.onchange=()=>{
                    guide.disabled=!meal.checked||!["市级监管员","区县监管员"].includes(u.role);
                    if(guide.disabled)guide.checked=false;
                };
                meal.onchange();
                const foods=$('[name="foods"]'), nutrients=$('[name="food_nutrition"]');
                foods.onchange=nutrients.onchange=()=>{
                    for(const key of ["food_edit","food_assign","food_nutrition","food_review"]){
                        const option=$('[name="'+key+'"]');
                        option.disabled=u.role==="监管检查员"||!foods.checked||(key==="food_review"&&!nutrients.checked);
                        if(option.disabled)option.checked=false;
                    }
                };
                foods.onchange();
                const funds=$('[name="funds"]'), detail=$('[name="fund_detail"]'), fundExport=$('[name="fund_export"]');
                funds.onchange=detail.onchange=()=>{
                    detail.disabled=u.role==="监管检查员"||!funds.checked;
                    if(detail.disabled)detail.checked=false;
                    fundExport.disabled=!detail.checked;
                    if(fundExport.disabled)fundExport.checked=false;
                };
                funds.onchange();
                const expenses=$('[name="expenses"]'), spend=$('[name="expense_detail"]');
                expenses.onchange=spend.onchange=()=>{
                    spend.disabled=u.role==="监管检查员"||!expenses.checked;
                    if(spend.disabled)spend.checked=false;
                    for(const key of ["expense_proof","expense_export"]){
                        const opt=$('[name="'+key+'"]');
                        opt.disabled=!spend.checked;
                        if(opt.disabled)opt.checked=false;
                    }
                };
                expenses.onchange();
                const stockFunds=$('[name="stock_funds"]'), stockDetail=$('[name="stock_detail"]'), stockExport=$('[name="stock_export"]');
                stockFunds.onchange=stockDetail.onchange=()=>{
                    stockDetail.disabled=u.role==="监管检查员"||!stockFunds.checked;
                    if(stockDetail.disabled)stockDetail.checked=false;
                    stockExport.disabled=!stockDetail.checked;
                    if(stockExport.disabled)stockExport.checked=false;
                };
                stockFunds.onchange();
                const reports=$('[name="inv_reports"]');
                reports.onchange=()=>{
                    for(const key of ["inv_amount","inv_export","inv_archive"]){
                        const opt=$('[name="'+key+'"]');
                        opt.disabled=!reports.checked||u.role==="监管检查员";
                        if(opt.disabled)opt.checked=false;
                    }
                };
                reports.onchange();
                const settlements=$('[name="settlements"]'), settleDetail=$('[name="settle_detail"]');
                settlements.onchange=settleDetail.onchange=()=>{
                    settleDetail.disabled=!settlements.checked||u.role==="监管检查员";
                    if(settleDetail.disabled)settleDetail.checked=false;
                    for(const key of ["settle_proof","settle_export"]){
                        const opt=$('[name="'+key+'"]');
                        opt.disabled=!settleDetail.checked;
                        if(opt.disabled)opt.checked=false;
                    }
                };
                settlements.onchange();
                const video=$('[name="video"]'), live=$('[name="video_live"]');
                video.onchange=live.onchange=()=>{
                    for(const key of ["video_live","video_manage","video_patrol","video_audit"]){
                        const opt=$('[name="'+key+'"]');
                        opt.disabled=!video.checked||(key==="video_patrol"&&!live.checked)||
                            (u.role==="监管检查员"&&key!=="video_live");
                        if(opt.disabled)opt.checked=false;
                    }
                };
                video.onchange();
                const alarms=$('[name="alarms"]'), alarmImage=$('[name="alarm_image"]');
                alarms.onchange=alarmImage.onchange=()=>{
                    alarmImage.disabled=!alarms.checked;
                    if(alarmImage.disabled)alarmImage.checked=false;
                    for(const key of ["alarm_handle","alarm_review"]){
                        const opt=$('[name="'+key+'"]');
                        opt.disabled=!alarmImage.checked||u.role==="监管检查员";
                        if(opt.disabled)opt.checked=false;
                    }
                };
                alarms.onchange();
                const ledgers=$('[name="ledgers"]'), media=$('[name="ledger_media"]');
                const bureau=$('[name="bureau"]'), ledgerExport=$('[name="ledger_export"]');
                ledgers.onchange=media.onchange=bureau.onchange=ledgerExport.onchange=()=>{
                    for (const key of ["ledger_media","ledger_assign","ledger_export","ledger_review"]) {
                        const opt=$('[name="'+key+'"]');
                        opt.disabled=!ledgers.checked || (key!=="ledger_media" && u.role==="监管检查员") || (key==="ledger_review"&&!media.checked);
                        if(opt.disabled)opt.checked=false;
                    }
                    bureau.disabled=!ledgers.checked;
                    if(bureau.disabled)bureau.checked=false;
                    for(const key of ["bureau_media","bureau_export","bureau_archive"]){
                        const opt=$('[name="'+key+'"]');
                        opt.disabled=!bureau.checked || (key!=="bureau_media" && u.role==="监管检查员")
                            || (key==="bureau_media"&&!media.checked) || (key==="bureau_export"&&!ledgerExport.checked);
                        if(opt.disabled)opt.checked=false;
                    }
                };
                ledgers.onchange();
                const complaints=$('[name="complaints"]');
                complaints.onchange=()=>{
                    for(const key of ["complaint_follow","complaint_review","complaint_contact","complaint_media","complaint_export"]){
                        const opt=$('[name="'+key+'"]');
                        opt.disabled=!complaints.checked||u.role==="监管检查员";
                        if(opt.disabled)opt.checked=false;
                    }
                };
                complaints.onchange();
                const warn=$('[name="warnings"]'), cycle=$('[name="warn_cycles"]'), receiver=$('[name="warn_people"]');
                warn.onchange=cycle.onchange=receiver.onchange=()=>{
                    for(const key of ["warn_cycles","warn_people","warn_edit","warn_assign","warn_review"]){
                        const opt=$('[name="'+key+'"]');
                        opt.disabled=!warn.checked||(u.role==="监管检查员"&&!["warn_cycles","warn_people"].includes(key))||
                            (key==="warn_edit"&&!(cycle.checked&&receiver.checked));
                        if(opt.disabled)opt.checked=false;
                    }
                };
                warn.onchange();
                const nrWeek=$('[name="nr_week"]'), nrMonth=$('[name="nr_month"]');
                nrWeek.onchange=nrMonth.onchange=()=>{
                    for(const key of ["nr_export","nr_return"]){
                        const opt=$('[name="'+key+'"]');
                        opt.disabled=!(nrWeek.checked||nrMonth.checked)||u.role==="监管检查员";
                        if(opt.disabled)opt.checked=false;
                    }
                };
                nrWeek.onchange();
                const balance=$('[name="meal_balance"]');
                balance.onchange=()=>{
                    for(const key of ["balance_export","balance_basis","balance_rule"]){
                        const option=$('[name="'+key+'"]');
                        option.disabled=!balance.checked||u.role==="监管检查员"||
                            (key==="balance_rule"&&!["市级监管员","区县监管员"].includes(u.role));
                        if(option.disabled)option.checked=false;
                    }
                };
                balance.onchange();
                const pricing=$('[name="pricing"]');
                pricing.onchange=()=>{
                    for(const key of ["pricing_write","pricing_review"]){
                        const option=$('[name="'+key+'"]');
                        option.disabled=!pricing.checked||!["市级监管员","区县监管员"].includes(u.role);
                        if(option.disabled)option.checked=false;
                    }
                };
                pricing.onchange();
                const orders=$('[name="orders"]'), download=$('[name="order_export"]');
                orders.onchange=()=>{
                    download.disabled=!orders.checked||u.role==="监管检查员";
                    if(download.disabled)download.checked=false;
                };
                orders.onchange();
                const box=name=>$('.sd-options [name="'+name+'"]');
                const syncStock=()=>{
                    const read=box("receipts").checked, tickets=box("tickets").checked;
                    const allow=(field,yes)=>{
                        const el=box(field);
                        el.disabled=!yes;
                        if(!yes)el.checked=false;
                    };
                    const exportable=u.role!=="监管检查员";
                    allow("receipt_amount",read);
                    allow("receipt_export",read&&exportable);
                    allow("receipt_proof",read||tickets);
                    allow("ticket_download",box("receipt_proof").checked&&exportable);
                    allow("ticket_export",tickets&&exportable);
                };
                for(const field of ["receipts","tickets","receipt_proof"])box(field).onchange=syncStock;
                syncStock();
                const syncVendors=()=>{
                    for(const [key,parent] of [["vendor_add","vendors"],["vendor_edit","vendors"],["vendor_cert","vendors"],
                        ["vendor_proof","vendor_cert"],["vendor_cert_edit","vendor_proof"],["rates","vendors"],["rate_write","rates"],["rate_review","rates"],["rate_export","rates"],["admissions","vendors"],["admit_apply","admissions"],["admit_review","admissions"],["admit_block","admissions"]]){
                        const el=box(key);
                        el.disabled=!box(parent).checked||(u.role==="监管检查员"&&!["vendor_cert","vendor_proof","rates","admissions"].includes(key));
                        if(el.disabled)el.checked=false;
                    }
                };
                for(const k of ["vendors","vendor_cert","vendor_proof","rates","admissions"])box(k).onchange=syncVendors;
                syncVendors();
            };
            $('[name="user"]').onchange=setChoices;
            setChoices();
        }
        async function mutate(method,args){
            await call(method,args);
            $("dialog").close();
            frappe.show_alert({message:"已保存",indicator:"green"});
            await load();
        }
        function download(csv,title){
            const url=URL.createObjectURL(new Blob(["\ufeff",csv],{type:"text/csv;charset=utf-8"}));
            const link=document.createElement("a");
            link.download=title+".csv";
            link.href=url;
            link.click();
            setTimeout(()=>URL.revokeObjectURL(url),5000);
        }
        async function run(fn){
            if(busy)return;
            busy=true;
            root.setAttribute("aria-busy","true");
            try{await fn();}
            catch(e){
                let message;
                try{
                    const json=e?.responseJSON||e;
                    const msgs=JSON.parse(json._server_messages||"[]");
                    const last=msgs.at(-1);
                    message=(typeof last==="string"?JSON.parse(last):last)?.message;
                }catch{}
                if(!$("dialog")?.open)frappe.show_alert({message:esc(message||"操作未完成，请核对输入和权限。"),indicator:"orange"});
                if($("dialog")?.open){
                    const body=$(".sd-body");
                    body.querySelector(".sd-error")?.remove();
                    const p=document.createElement("p");
                    p.className="sd-error";
                    p.textContent=message||"未保存，请核对输入和权限。关闭侧栏后可查看系统提示。";
                    body.prepend(p);body.scrollTop=0;
                }
            }finally{busy=false;root.removeAttribute("aria-busy");}
        }
        root.addEventListener("click",e=>{
            const b=e.target.closest("[data-do]");
            if(!b||busy)return;
            const {do:a,id}=b.dataset;
            const row=rowById(id);
            if(a==="reload")return load();
            if(a==="nav")return frappe.set_route(route,...(id?[id]:[]));
            if(a==="close")return $("dialog").close();
            if(a==="new")return school({},true);
            if(a==="view"||a==="edit")return school(row,a==="edit");
            if(a==="accounts")return run(()=>accounts(row.company));
            if(a==="served")return run(async()=>{
                const target=$("[data-served]");
                target.textContent="正在核对日结与交接记录…";
                const r=await call("today_service",{key:id},"GET");
                target.textContent=r.servings==null?"暂无已核验供餐记录。":
                    `${r.day} · 已核验 ${r.servings} 人次 · ${r.reported} / ${r.total} 个食堂有记录`;
            });
            if(a==="campus")return campusForm(rowById($("dialog").dataset.school),id);
            if(a==="canteen"){ $("dialog").close();return frappe.set_route("Form","Tongjianyun Canteen",id); }
            if(a==="new-area"||a==="edit-area")return areaForm(id);
            if(a==="child")return areaForm("",id);
            if(a==="grant")return grantForm(id);
            if(a==="revoke"){
                const g=extra.grants[Number(id)];
                drawer("撤销学校授权",`确认撤销 ${esc(g.subject)} 对 ${esc(g.company)} 的档案权限？`,
                    button("close","取消")+save("确认撤销"),()=>mutate("set_access",{data:{user:g.subject,company:g.company,actions:[],version:g.version}}));
            }
            if(a==="toggle")drawer(row.disabled?"启用档案":"停用档案",`确认${row.disabled?"启用":"停用"}「${esc(row.school_name)}」？
                <p>此操作仅改变档案状态，保留业务数据、看板统计和账号权限。</p>`,button("close","取消")+save("确认"),
                ()=>mutate("toggle_school",{key:id,version:row.version}));
            if(a==="status"||a==="reset"){
                status=a==="reset"&&tab==="quality"?"missing":id;offset=0;
                if(a==="reset")search=area="";
                if(tab==="quality"&&status!=="missing"){tab="";return frappe.set_route(route);}
                render();
            }
            if(a==="next"||a==="prev"){offset+=a==="next"?size:-size;renderRows();}
            if(a==="template")download(data.headers.join(",")+"\r\n","学校档案导入模板");
            if(a==="import")$('[name="csv"]').click();
            if(a==="export"){
                const keys=current.filter(r=>r.rights.includes("export")).map(r=>r.key);
                if(!keys.length||keys.length>500)return frappe.msgprint("请筛选 1 至 500 所有导出权限的学校。");
                drawer("导出学校档案",`筛选结果共 ${current.length} 所，将导出其中有权限的 ${keys.length} 所。文件含联系人资料，请妥善保管。`,
                    button("close","取消")+save("导出 CSV"),async()=>{
                        download(await call("export_schools",{keys}),"学校档案");$("dialog").close();
                    });
            }
        });
        root.addEventListener("input",e=>{
            if(e.target.name==="find"){search=e.target.value;offset=0;renderRows();}
        });
        root.addEventListener("change",e=>{
            if(e.target.name==="areaFilter"){area=e.target.value;offset=0;renderRows();}
            if(e.target.name==="csv"&&e.target.files[0]){
                const file=e.target.files[0];e.target.value="";
                run(async()=>{
                    if(file.size>1500000)return frappe.msgprint("文件大小请控制在 1.5 MB 以内。");
                    const content=await file.text();
                    const stats=await call("import_schools",{content,mode:"preview"});
                    drawer("导入预览",`<p>${esc(file.name)}</p><div class="sd-note">新增 ${stats.creates} 所 · 更新 ${stats.edits} 所 · 无变化 ${stats.unchanged} 所</div>
                        <p>更新将使用表格中的内容，空白列会清空对应的选填项。</p>`,
                        button("close","取消")+save("确认导入"),()=>mutate("import_schools",{content,mode:"apply"}));
                });
            }
        });
        wrapper.refreshSchools=()=>{
            const jump=frappe.tjySuite?.takeRegional?.(route);
            if(jump){area="";search=jump.school||"";}
            offset=0;status=frappe.get_route().includes("quality")?"missing":"";
            return load();
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshSchools();
})();
