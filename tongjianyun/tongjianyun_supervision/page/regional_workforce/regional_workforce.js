(()=>{
    "use strict";
    const route="regional-workforce";
    const tabs={"":"工勤人员档案",credentials:"健康证监管",checks:"晨午检记录",training:"安全培训记录",staffing:"工勤人员配置分析"};
    const severity=["有效","即将到期","未生效","待核对","未登记","已过期"];
    const identity=r=>JSON.stringify([r.company,r.worker]);
    function worstStates(rows){
        const workers=new Map();
        for(const r of rows){
            const id=identity(r);
            if(!workers.has(id)||severity.indexOf(r.state)>severity.indexOf(workers.get(id)))workers.set(id,r.state);
        }
        return workers;
    }
    function summary(rows,workers=worstStates(rows)){
        const states=[...workers.values()];
        const count=state=>states.filter(v=>v===state).length;
        const valid=count("有效")+count("即将到期");
        return {total:states.length,valid,soon:count("即将到期"),expired:count("已过期"),missing:count("未登记"),
            pending:count("待核对")+count("未生效"),rate:states.length?(100*valid/states.length).toFixed(1)+"%":"—"};
    }
    function matches(row,key){
        if(!key)return true;
        if(key==="valid")return ["有效","即将到期"].includes(row.state);
        if(key==="pending")return ["待核对","未生效"].includes(row.state);
        if(key==="alerts")return !!row.alerts.length;
        if(key==="shift")return row.alerts.includes("排班日无有效证");
        if(key==="training")return row.training!=="已合格";
        if(key==="abnormal")return [row.morning,row.noon].includes("异常");
        if(key==="check")return [row.morning,row.noon].some(v=>["缺记录","异常"].includes(v));
        return row.state===key;
    }
    function panel(path){
        const key=path[path.indexOf(route)+1];
        return Object.hasOwn(tabs,key)?key:"";
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={summary,matches,panel,tabs};
    if(typeof frappe==="undefined")return;
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"工勤人员监管",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-wf";page.main.empty().append(root);
        const $=s=>root.querySelector(s);
        const esc=value=>frappe.utils.escape_html(String(value??""));
        const btn=(action,text,id="",cls="",disabled=false)=>`<button type="button" data-do="${action}" data-id="${esc(id)}" class="${cls}" ${disabled?"disabled":""}>${esc(text)}</button>`;
        const options=(pairs,empty,value)=>`<option value="">${esc(empty)}</option>`+pairs.map(([id,title])=>
            `<option value="${esc(id)}" ${value===id?"selected":""}>${esc(title)}</option>`).join("");
        const tag=label=>`<span class="wf-tag ${["有效","通过","已合格","合格","正常","出勤"].includes(label)?"good":
            ["已过期","异常","未通过","缺记录"].includes(label)?"bad":label==="—"?"off":"warn"}">${esc(label||"—")}</span>`;
        const table=(columns,body,empty="暂无记录")=>`<table><thead><tr>${columns.map(c=>`<th>${esc(c)}</th>`).join("")}</tr></thead>
            <tbody>${body||`<tr><td colspan="${columns.length}" class="wf-empty">${empty}</td></tr>`}</tbody></table>`;
        const rpc=async(method,args={},post=false)=>{
            const res=await frappe.call({method:"tongjianyun.tongjianyun_supervision.workforce."+method,type:post?"POST":"GET",args});
            if(res.exc)throw res;
            return res.message;
        };
        const reference=r=>({company:r.company,site:r.site,worker:r.worker});
        const scope=r=>(!school||r.company===school)&&(!site||r.site===site);
        const title=r=>schools.get(r.company)?.title||r.company;
        const siteTitle=r=>sites.get(r.site)?.title||r.site;
        const schoolCell=r=>`<b>${esc(title(r))}</b><small>${esc(siteTitle(r))}</small>`;
        const size=25;
        let model,schools,sites,tab,school="",site="",q="",status="",start=0,list=[],current,info,detailTab="",revision=0,busy=false,previewURL="";
        const destroyPreview=()=>{if(previewURL)URL.revokeObjectURL(previewURL);previewURL="";};
        function close(){
            revision++;
            destroyPreview();
            $("dialog")?.close();
            current=info=null;candidates=[];
            if($("dialog"))$("dialog").innerHTML="";
        }
        async function load(){
            close();
            const rev=revision;tab=panel(frappe.get_route());
            page.set_title?.(tabs[tab]);
            const jump=frappe.tjySuite?.takeRegional?.(route);
            if(jump){school=jump.school||"";site="";}
            status=jump?.filter||"";start=0;q="";
            root.innerHTML='<div class="wf-empty">正在核对食堂岗位和从业人员记录…</div>';
            try{
                const data=await rpc("overview");
                if(rev!==revision)return;
                model=data;schools=new Map(model.schools.map(s=>[s.id,s]));sites=new Map(model.sites.map(s=>[s.id,s]));
                if(!schools.has(school))school="";
                if(!sites.has(site))site="";
                const analytics=tab==="staffing";
                root.innerHTML=`<header><nav>${Object.entries(tabs).map(([k,v])=>btn("nav",v,k,k===tab?"on":"")).join("")}</nav>
                    <div>${btn("reload","刷新")}${btn("policy","预警设置")}${model.admin?btn("member","登记工勤人员","","primary"):""}</div></header>
                    <div class="wf-summary"></div>
                    <main><aside><h3>管辖学校 <small>${schools.size} 所</small></h3>
                    <input type="search" name="schools" placeholder="搜索学校、区划" aria-label="搜索学校或行政区划"><div class="wf-school-list"></div></aside>
                    <section class="wf-list"><div class="wf-tools"><input type="search" name="find" placeholder="${analytics?"搜索岗位、班次":"搜索姓名、部门或岗位"}" aria-label="搜索工勤人员或岗位">
                    <select name="site" aria-label="筛选食堂"></select>
                    ${analytics?"":`<select name="status" aria-label="筛选状态">${options([["alerts","全部待关注"],["shift","排班日无有效证"],["check","晨午检缺失或异常"],["abnormal","晨午检异常"],["training","培训未完成"],
                        ["valid","持证有效"],["即将到期","即将到期"],["已过期","已过期"],["未登记","健康证未登记"],["pending","待核对或未生效"]],"全部状态")}</select>`}
                    <span data-org-action></span>${btn("reset","重置","","link")}<small>${esc(model.today)} · ${model.admin?"管理员":"只读监管"}</small></div>
                    <div class="wf-table"></div><footer></footer></section></main><dialog></dialog>`;
                $("dialog").addEventListener("cancel",e=>{e.preventDefault();close();});
                if($("[name=status]"))$("[name=status]").value=status;
                renderSchools();siteFilter();render();
            }catch(e){
                if(rev===revision)root.innerHTML=`<div class="wf-empty">无法加载工勤人员资料，请核对监管授权与学校区划。${btn("reload","重试")}</div>`;
            }
        }
        function renderSchools(){
            const text=$("[name=schools]").value.toLowerCase().trim();
            const counts=new Map();
            for(const row of model.people){
                if(!counts.has(row.company))counts.set(row.company,new Set());
                counts.get(row.company).add(row.worker);
            }
            $(".wf-school-list").innerHTML=btn("school","全部学校","",!school?"on":"")+
                model.schools.filter(s=>[s.title,s.area,s.id].some(v=>v?.toLowerCase().includes(text))).map(s=>
                `<button data-do="school" data-id="${esc(s.id)}" class="${school===s.id?"on":""}">${esc(s.title)}
                <small>${esc(s.area||"区划待补")} · ${counts.get(s.id)?.size||0} 人</small></button>`).join("");
        }
        function siteFilter(){
            $("[name=site]").innerHTML=options(model.sites.filter(s=>!school||s.company===school)
                .map(s=>[s.id,school?s.title:title(s)+" · "+s.title]),"全部食堂",site);
        }
        function render(){
            const slot=$("[data-org-action]");
            if(slot)slot.innerHTML=school?btn("org","组织架构"):"";
            const analytics=tab==="staffing";
            const base=(analytics?model.analysis:model.people).filter(scope);
            const worst=analytics?null:worstStates(base);
            let cards;
            if(analytics){
                const sum=field=>base.length&&base.every(r=>r[field]!=null)?base.reduce((n,r)=>n+Number(r[field]),0):"—";
                cards=[["今日岗位班次",base.length],["要求人次",sum("required")],["排班人次",sum("scheduled")],
                    ["排班缺口",sum("gap")],["核实到岗",sum("present")],["实际缺口",sum("actual_gap")]];
            }else{
                const s=summary(base,worst);
                cards=[["工勤人员",s.total,""],["持证有效",s.valid,"valid","good"],["即将到期",s.soon,"即将到期","warn"],
                    ["已过期",s.expired,"已过期","bad"],["未登记",s.missing,"未登记","warn"],["持证率",s.rate,"","good"]];
            }
            $(".wf-summary").innerHTML=cards.map(([label,n,key,tone])=>
                `<button data-do="stat" data-id="${esc(key)}" class="${tone||""} ${key&&key===status?"on":""}" ${analytics?"disabled":""}>${label}<b>${esc(n)}</b></button>`).join("");
            list=base.filter(r=>[r.title,r.job,r.dept,r.department,r.shift,title(r),siteTitle(r)].some(v=>v?.toLowerCase().includes(q))&&
                (analytics||matches(r,status)&&(!["valid","即将到期","已过期","未登记","pending"].includes(status)||
                    r.state===worst.get(identity(r)))));
            if(start>=list.length)start=0;
            const slice=list.slice(start,start+size);
            const first=["姓名 / 岗位","学校 / 食堂"];
            let headers,body;
            if(analytics){
                headers=["学校 / 食堂","部门 / 岗位","班次","要求","排班","缺口","已到岗","实际缺口","核对情况"];
                body=slice.map(r=>`<tr><td>${schoolCell(r)}</td><td>${esc(r.department)}<small>${esc(r.job)}</small></td>
                    <td>${esc(r.shift)}</td><td>${r.required}</td><td>${r.scheduled}</td><td>${r.gap??"—"}</td>
                    <td>${r.present??"—"}</td><td>${r.actual_gap??"—"}</td><td>${tag(r.status)}</td></tr>`).join("");
            }else{
                headers=first.concat(({checks:["今日晨检","今日午检","健康证"],training:["培训状态","最近培训","健康证"],
                    credentials:["健康证状态","有效期至","未来 7 日排班"],"":["健康证状态","有效期至","安全培训"]})[tab],["提醒","操作"]);
                body=slice.map((r,i)=>{
                    const value=tab==="checks"?[tag(r.morning),tag(r.noon),tag(r.state)]:
                        tab==="training"?[tag(r.training),esc(r.trained||"—"),tag(r.state)]:
                        [tag(r.state),esc(r.expiry||"—"),tab==="credentials"?(model.roster_available===false?"未接入":r.scheduled?"有排班":"未见排班"):tag(r.training)];
                    return `<tr data-index="${i+start}"><td><b>${esc(r.title)}</b><small>${esc(r.job||r.dept||"待补岗位")}</small></td>
                        <td>${schoolCell(r)}</td>${value.map(v=>`<td>${v}</td>`).join("")}
                        <td><span class="wf-alert">${esc(r.alerts[0]||"—")}</span>${r.alerts.length>1?`<small>另有 ${r.alerts.length-1} 项</small>`:""}</td>
                        <td>${btn("detail",tab==="checks"&&model.admin?"登记 / 查看":"查看",i+start,"link")}</td></tr>`;
                }).join("");
            }
            const empty=base.length?"未找到符合条件的记录":analytics?(model.roster_available===false?"尚未接入排班与考勤，无法统计岗位缺口。":"今日暂无已提交且适用的食堂岗位配置。"):
                `<strong>当前范围暂无在岗工勤人员</strong><small>根据在职员工、岗位配置、个人健康证、培训或登记名单核对，无需登录账号。</small>
                ${model.admin?btn("member","关联在职员工","","link"):""}`;
            $(".wf-table").innerHTML=table(headers,body,empty);$(".wf-table").scrollTop=0;
            $(".wf-list footer").innerHTML=`<small>共 ${list.length} 条 · ${analytics?"缺少排班或考勤依据时显示 —":"人数按校内员工去重，跨食堂取较差状态。即将到期计入有效。"}</small>
            <div>${btn("prev","上一页","","",start===0)} ${1+Math.floor(start/size)} / ${Math.max(1,Math.ceil(list.length/size))} ${btn("next","下一页","","",start+size>=list.length)}</div>`;
        }
        function drawer(title,content,actions=""){
            destroyPreview();
            const d=$("dialog");
            d.innerHTML=`<header><strong>${esc(title)}</strong>${btn("close","关闭")}</header>
                <section class="wf-content">${content}<p class="wf-error" role="alert"></p></section>
                <footer>${actions||btn("close","知道了")}</footer>`;
            if(!d.open)d.showModal();
        }
        function warn(text){
            const node=$(".wf-error");
            if(node){node.textContent=text;node.scrollIntoView({block:"nearest"});}
        }
        const history=(cols,items)=>table(cols,items.map(row=>`<tr>${row.map(v=>`<td>${v}</td>`).join("")}</tr>`).join(""));
        function renderDetail(){
            const r=info.person;
            const modes={credentials:"健康证",checks:"晨午检",training:"培训记录",shifts:"排班考勤"};
            let html;
            if(detailTab==="credentials"){
                html=`<h4>健康证与换证记录</h4><small>仅核算已提交、在有效期内且有匹配私有原件的健康证。到期前 ${sites.get(r.site).days} 天提醒。</small>
                    ${info.certificates.map((c,i)=>`<article><b>${esc(c.kind)}　${tag(c.state)}</b>
                    <p>${esc(c.start)} 至 ${esc(c.end)}</p><small>编号 ${esc(c.number||"—")} · ${esc(c.issuer||"发证单位未填")}</small>
                    ${c.original?btn("proof","查看原件",i,"link"):""}</article>`).join("")||"<p>未登记个人健康证。</p>"}
                    ${info.proof?"":"<small>查看证件原件需要单独授权。</small>"}`;
            }else if(detailTab==="checks"){
                html=`<h4>今日检查</h4><div class="wf-pair">${["晨检","午检"].map((k,i)=>
                    `<article>${k}　${tag(i?r.noon:r.morning)} ${info.admin?btn("check","登记 / 更正",k,"link"):""}</article>`).join("")}</div>
                    <h4>近 30 天检查记录</h4>${history(["日期","时段","结果","处置"],info.checks.map(c=>[esc(c.day),esc(c.period),tag(c.outcome),esc(c.handling||"—")]))}`;
            }else if(detailTab==="training"){
                html=`<h4>安全培训 · ${tag(r.training)}</h4><small>按每个培训主题最近一次已提交的结果核对。</small>
                    ${history(["日期","主题","学时","结果"],info.training.map(t=>[esc(t.day),esc(t.topic),esc(t.hours??"—"),tag(t.result)]))}`;
            }else{
                const attendance={"Present":"出勤","Absent":"缺勤","On Leave":"请假","Half Day":"半天","Work From Home":"居家办公"};
                html=model.roster_available===false?"<p>尚未接入排班与考勤。</p>":`<h4>今日起 7 天排班</h4>${history(["日期","班次","时间","核对"],info.shifts.map(h=>[esc(h.day),esc(h.title),
                    esc(h.start+" – "+h.end),h.conflict?tag("排班冲突"):"—"]))}<h4>本校近 30 天考勤</h4>
                    ${history(["日期","班次","状态"],info.attendance.map(t=>[esc(t.day),esc(t.shift||"—"),tag(attendance[t.status]||t.status)]))}`;
            }
            const body=`<div class="wf-person"><h3>${esc(r.title)}　${tag(r.state)}</h3><p>${esc(title(r))} · ${esc(siteTitle(r))}</p>
                <p>${esc(r.dept||"部门未填")} · ${esc(r.job||"岗位未填")}</p>
                <small>员工编号 ${esc(r.number||"—")}　电话 ${esc(r.phone||"—")}　入职 ${esc(r.joined||"—")}</small>
                <small>名单依据　${esc(r.source.join("、"))}</small></div>
                ${r.alerts.length?`<p class="wf-note">${esc(r.alerts.join(" · "))}</p>`:""}
                <nav>${Object.entries(modes).map(([k,v])=>btn("mode",v,k,k===detailTab?"on":"")).join("")}</nav>${html}`;
            drawer("工勤人员详情",body,(info.admin?btn("remove","移出当前名单","","link"):"")+btn("close","完成","","primary"));
        }
        async function detail(row,mode){
            current=row;detailTab=mode;
            const rev=++revision;
            drawer("工勤人员详情","正在核对资料…");
            const result=await rpc("detail",reference(row));
            if(rev!==revision)return;
            info=result;renderDetail();
        }


        function check(period){
            const existing=info.checks.find(c=>c.day===model.today&&c.period===period);
            drawer(period+"登记",`<div class="wf-person">${esc(current.title)} · ${esc(siteTitle(current))} · ${esc(model.today)}</div>
                <label>检查结果<select name="outcome">${options(["通过","异常","未上岗"].map(v=>[v,v]),"请选择",existing?.outcome)}</select></label>
                <label data-handling>异常处置<select name="handling">${options(["已暂停上岗","已安排复核","已完成处置"].map(v=>[v,v]),"请选择处置方式",existing?.handling)}</select></label>
                <small>只登记检查结果和处置状态。更正当天同一时段的记录会保留操作日志。</small>`,
                btn("back","返回")+btn("save-check","保存检查",period,"primary"));
            const toggle=()=>{$("[data-handling]").hidden=$("[name=outcome]").value!=="异常";};
            $("[name=outcome]").onchange=toggle;toggle();
        }
        async function saveCheck(period){
            const existing=info.checks.find(c=>c.day===model.today&&c.period===period);
            const outcome=$("[name=outcome]").value;
            const handling=outcome==="异常"?$("[name=handling]").value:"";
            if(!outcome||(outcome==="异常"&&!handling))return warn("请完整选择检查结果和异常处置。");
            const data={...reference(current),day:model.today,period,outcome,handling,version:existing?.version||""};
            await rpc("record_check",{data},true);
            frappe.show_alert({message:period+"已保存",indicator:"green"});
            await load();
        }
        async function proof(i){
            const token=info.certificates[i]?.original;
            if(!token)return;
            const rev=++revision;
            drawer("健康证原件","正在核对原件授权…",btn("back","返回"));
            const file=await rpc("original",{...reference(current),token},true);
            if(rev!==revision)return;
            if(!["application/pdf","image/jpeg","image/png","image/webp"].includes(file.mime))return warn("暂不支持该格式。");
            const src=atob(file.content),bytes=new Uint8Array(src.length);
            for(let k=0;k<src.length;k++)bytes[k]=src.charCodeAt(k);
            drawer("健康证原件",`<small>本次查看已记录，请保护个人信息。</small><div class="wf-proof"></div>`,btn("back","返回详情"));
            previewURL=URL.createObjectURL(new Blob([bytes],{type:file.mime}));
            const viewer=document.createElement(file.mime==="application/pdf"?"iframe":"img");
            viewer.title="健康证原件";viewer.src=previewURL;$(".wf-proof").append(viewer);
        }
        let candidates=[];
        async function memberOptions(){
            const key=$("[name=target]").value,node=$("[name=worker]");
            const rev=++revision;candidates=[];
            node.innerHTML=options([],key?"正在核对员工…":"请先选择食堂");
            if(!key)return;
            const result=await rpc("candidates",{company:sites.get(key).company,site:key});
            if(rev!==revision)return;
            candidates=result;
            node.innerHTML=options(result.map((e,i)=>[i,[e.title,e.dept,e.job,e.number].filter(Boolean).join(" · ")]),
                result.length?"请选择在职员工":"没有可关联的在职员工");
        }
        function member(){
            const choices=model.sites.filter(s=>!school||s.company===school);
            drawer("登记工勤人员",`<label>所属食堂<select name="target">${options(choices.map(s=>[s.id,title(s)+" · "+s.title]),"请选择食堂",site||(choices.length===1?choices[0].id:""))}</select></label>
                <label>本校在职员工<select name="worker"></select></label>
                <small>从人事员工档案关联，不需要登录账号。名单为空时，请先确认已建在职员工档案，且该员工尚未纳入所选食堂。</small>
                ${model.employee_access?btn("employees","查看员工档案","","link"):""}`,btn("close","取消")+btn("add","确认关联","","primary"));
            return memberOptions();
        }
        async function changeMember(add){
            let data;
            if(add){
                const id=$("[name=target]").value;
                const e=candidates[$("[name=worker]").value];
                if(!e||!sites.has(id))return warn("请选择食堂和在职员工。");
                data={company:sites.get(id).company,site:id,worker:e.worker,version:e.version,action:"add"};
            }else{
                if(!window.confirm("确认从该食堂的当前工勤名单移出？人员、证照及其他业务记录均保留。"))return;
                data={...reference(current),version:info.version,action:"remove"};
            }
            await rpc("membership",{data},true);
            frappe.show_alert({message:"工勤名单已更新",indicator:"green"});
            await load();
        }
        function policy(){
            drawer("健康证预警设置",`<p>使用各食堂当前生效的「地方采购与财务流程」中的证照预警天数，未设置时按 30 天。提醒仅展示在本页。</p>
                ${history(["学校","食堂","提前天数"],model.sites.filter(s=>!school||s.company===school).map(s=>[esc(title(s)),esc(s.title),esc(s.days)+" 天"]))}`,
                btn("close","关闭")+(model.policy_access?btn("rules","查看流程设置","","primary"):""));
        }
        async function run(fn){
            if(busy)return;
            busy=true;root.setAttribute("aria-busy","true");
            try{await fn();}catch(e){
                let message;
                try{
                    const error=e.responseJSON||e;
                    const last=JSON.parse(error._server_messages||"[]").at(-1);
                    message=(typeof last==="string"?JSON.parse(last):last)?.message;
                }catch{}
                warn(message||"操作未完成，请检查授权与当前资料后重试。");
            }finally{busy=false;root.removeAttribute("aria-busy");}
        }
        root.addEventListener("input",e=>{
            if(e.target.name==="schools")renderSchools();
            if(e.target.name==="find"){q=e.target.value.trim().toLowerCase();start=0;render();}
        });
        root.addEventListener("change",e=>{
            const el=e.target;
            if(el.name==="site"){site=el.value;start=0;render();}
            if(el.name==="status"){status=el.value;start=0;render();}
            if(el.name==="target")memberOptions().catch(()=>warn("无法加载员工档案，请刷新重试。"));
        });
        root.addEventListener("click",e=>{
            const b=e.target.closest("button"),row=e.target.closest("[data-index]");
            if(!b&&!row)return;
            const {do:a,id}=b?.dataset||{};
            if(a==="close")return close();
            if(busy)return;
            if(a==="nav")return frappe.set_route(route,...(id?[id]:[]));
            if(a==="reload")return load();
            if(a==="org"&&school)return run(async()=>{
                const target=school, rev=revision;
                const units=await rpc("regional_organization",{company:target});
                if(rev!==revision||school!==target)return;
                const names=new Map(units.map(row=>[row.id,row.title]));
                drawer(target+" · 组织架构",history(["部门","上级部门","直属在职人数","状态"],
                    units.map(r=>[esc(r.title),esc(names.get(r.parent)||"本校"),esc(r.count),r.disabled?"已停用":"启用"])));
            });
            if(a==="school"||a==="reset"){
                school=a==="reset"?"":id;site="";status="";q="";start=0;
                $("[name=find]").value="";$("[name=schools]").value="";
                if($("[name=status]"))$("[name=status]").value="";
                if($("[name=status]"))$("[name=status]").value=status;
                renderSchools();siteFilter();render();return;
            }
            if(a==="stat"&&tab!=="staffing"){status=id;start=0;$("[name=status]").value=status;render();return;}
            if(a==="prev"||a==="next"){start+=a==="prev"?-size:size;render();return;}
            if(a==="detail"||row)return run(()=>detail(list[Number(id??row.dataset.index)],tab||"credentials"));
            if(a==="mode"){detailTab=id;return renderDetail();}
            if(a==="back")return renderDetail();
            if(a==="proof")return run(()=>proof(Number(id)));
            if(a==="member")return run(member);
            if(a==="add"||a==="remove")return run(()=>changeMember(a==="add"));
            if(a==="check")return check(id);
            if(a==="save-check")return run(()=>saveCheck(id));
            if(a==="policy")return policy();
            if(a==="rules"||a==="employees"){
                close();return frappe.set_route("List",a==="rules"?"Tongjianyun Canteen Policy":"Employee");
            }
        });
        frappe.router?.on("change",()=>{
            if(frappe.get_route()[0]!==route){
                close();
                root.replaceChildren();
                model=schools=sites=current=info=null;
                list=[];candidates=[];
            }
        });
        wrapper.refreshWorkforce=load;
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshWorkforce();
})();
