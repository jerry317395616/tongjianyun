(()=>{
    "use strict";
    const route="regional-students";
    const tabs={"":"学生档案",leaves:"学生请假记录",attendance:"学生考勤记录",analysis:"出勤统计分析"};
    function panel(path){
        const key=path[path.indexOf(route)+1];
        return Object.hasOwn(tabs,key)?key:"";
    }
    function metrics(s){
        const percent=n=>n==null?"—":n+"%";
        return [["在册学生",s.total,""],["出勤人数",s.present,"出勤"],["整日请假",s.leave,"整日请假"],
            ["点名缺勤",s.absent,"缺勤"],["出勤率",percent(s.attendance_rate),""],["请假率",percent(s.leave_rate),""]];
    }
    function schoolList(items,text){
        const key=text.trim().toLowerCase();
        return items.filter(s=>[s.title,s.area,s.id].some(v=>v?.toLowerCase().includes(key)));
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={panel,tabs,metrics,schoolList};
    if(typeof frappe==="undefined")return;
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"学生监管",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-pupils";page.main.empty().append(root);
        const $=q=>root.querySelector(q);
        const esc=value=>frappe.utils.escape_html(String(value??"—"));
        const button=(action,label,id="",cls="",disabled=false)=>`<button type="button" data-action="${action}"
            data-id="${esc(id)}" class="${cls}" ${disabled?"disabled":""}>${esc(label)}</button>`;
        const tag=v=>v?`<span class="p-tag ${["在册","出勤","按出勤处理"].includes(v)?"ok":
            ["缺勤","待核对"].includes(v)?"bad":"warn"}">${esc(v)}</span>`:"—";
        const options=(pairs,label,current)=>`<option value="">${esc(label)}</option>`+
            pairs.map(([id,title])=>`<option value="${esc(id)}" ${id===current?"selected":""}>${esc(title)}</option>`).join("");
        const table=(head,body,empty="暂无记录")=>`<table><thead><tr>${head.map(k=>`<th>${esc(k)}</th>`).join("")}</tr></thead>
            <tbody>${body||`<tr><td class="p-empty" colspan="${head.length}">${esc(empty)}</td></tr>`}</tbody></table>`;
        const cells=values=>values.map(value=>`<td>${value}</td>`).join("");
        const schoolName=id=>schools.get(id)?.title||id;
        const groupName=id=>batches.get(id)?.title||id;
        const companyCell=r=>`<strong>${esc(schoolName(r.company))}</strong><small>${esc(groupName(r.batch))}</small>`;
        const percent=n=>n==null?"—":esc(n)+"%";
        const rpc=async(method,args)=>{
            const response=await frappe.call({method:"tongjianyun.tongjianyun_supervision.students."+method,
                args,type:method==="reason"?"POST":"GET"});
            if(response.exc)throw response;
            return response.message;
        };
        let model,schools,batches,state,local="",revision=0,timer,request,history;
        function close(){
            revision++;
            const d=$("dialog");
            if(d){d.close();d.replaceChildren();}
            request=history=null;
        }
        function clear(){
            clearTimeout(timer);close();root.replaceChildren();model=schools=batches=null;
        }
        function renderSchools(){
            $(".p-schools").innerHTML=button("school","全部授权学校","",state.company?"":"on")+
                schoolList(model.schools,local).map(s=>`<button data-action="school" data-id="${esc(s.id)}" class="${state.company===s.id?"on":""}">
                ${esc(s.title)}<small>${esc(s.area||"区划待补")}</small></button>`).join("");
        }
        function render(){
            const m=model,view=state.view,analysis=view==="analysis",leave=view==="leaves";
            const statuses=analysis?["预警"]:leave?["整日请假","课次请假","按出勤处理","扣减备餐"]:
                [...(m.stats.present!=null?["出勤","缺勤","请假","未点名","仅课次","待核对"]:[]),...(m.stats.leave!=null?["整日请假"]:[])];
            page.set_title?.(tabs[view]);
            root.innerHTML=`<header><nav>${m.tabs.map(k=>button("nav",tabs[k],k,view===k?"on":"")).join("")}</nav>
                <div>${button("step","‹",-1)}<input aria-label="核对日期" type="date" name="day" value="${esc(m.day)}">
                ${button("step","›",1)}${button("today","今天")}${button("refresh","刷新")}</div></header>
                <div class="p-summary">${metrics(m.stats).map(([label,n,key])=>`<button data-action="stat" data-id="${key}"
                    class="${key&&key===state.status?"on":""}" ${!statuses.includes(key)?"disabled":""}>${label}<b>${esc(n)}</b></button>`).join("")}</div>
                <main><aside><h3>管辖学校 <small>${schools.size} 所</small></h3>
                    <input type="search" name="schools" aria-label="筛选学校或区划" placeholder="搜索学校、区划" value="${esc(local)}">
                    <div class="p-schools"></div></aside>
                <section class="p-list"><div class="p-tools"><input type="search" name="query" maxlength="100"
                    placeholder="${analysis?"搜索学校、班级":"搜索姓名、学号后四位"}" aria-label="搜索记录" value="${esc(state.query)}">
                    <select aria-label="班级" name="batch">${options(m.batches.map(b=>[b.id,state.company?b.title:schoolName(b.company)+" · "+b.title]),"全部班级",state.batch)}</select>
                    ${statuses.length?`<select aria-label="记录状态" name="status">${options(statuses.map(k=>[k,k]),"全部状态",state.status)}</select>`:""}
                    ${button("reset","重置","","link")}<small>${m.day===m.today?"今日":"所选日期"} · 只读监管</small></div>
                <div class="p-help">${analysis?"按班级核对各餐次反馈人数，无法据此判断个人是否就餐。":leave?"仅列所选日期已提交的请假单，课次请假和按出勤处理的记录不扣减整日备餐。":"统计以所选日期的有效在册名单为准。"}
                ${m.stats.unmarked?`还有 ${esc(m.stats.unmarked)} 人未完成点名核对，暂不计算出勤率。`:""}
                ${m.stats.leave==null||m.stats.present==null?"部分指标未获全部所选学校授权，显示为 —。":""}</div>
                <div class="p-table"></div><footer><small>共 ${esc(m.total)} ${analysis?"个班级":"条记录"} · 每页 ${esc(m.size)} 条</small>
                <div>${button("page","上一页",-1,"",m.page<=1)} ${m.page} / ${Math.max(1,Math.ceil(m.total/m.size))} ${button("page","下一页",1,"",m.page*m.size>=m.total)}</div>
                </footer></section></main><dialog></dialog>`;
            $("dialog").addEventListener("cancel",e=>{e.preventDefault();close();});
            renderSchools();
            const headings=analysis?["学校 / 班级","在册","出勤 / 缺勤","整日请假","出勤率","预计就餐","各餐反馈人数","核对提示"]:
                ["学生 / 学号","学校 / 班级",...(leave?["请假类型","起止日期","备餐处理"]:view==="attendance"?
                    ["点名结果","课次记录","整日请假"]:["学籍状态","点名结果","整日请假"]),"操作"];
            const body=m.rows.map((r,i)=>{
                if(analysis)return `<tr>${cells([companyCell(r),esc(r.total),esc(r.present)+" / "+esc(r.absent),esc(r.leave),percent(r.attendance_rate),
                    esc(r.expected),Object.entries(r.meals).map(([k,v])=>esc(k)+" "+esc(v)).join("<br>")||"未反馈",r.warnings.map(tag).join(" ")||"—"])}</tr>`;
                const off=r.off==null?"—":r.off?tag("已请假"):"无";
                const parts=leave?[tag(r.kind),esc(r.start)+" 至 "+esc(r.end),tag(r.effect)]:view==="attendance"?
                    [tag(r.status),esc(r.courses),off]:[tag("在册"),tag(r.status),off];
                return `<tr data-index="${i}">${cells([`<b>${esc(r.name)}</b><small>${esc(r.number)}</small>`,companyCell(r),...parts,
                    button("detail","查看",i,"link")])}</tr>`;
            }).join("");
            $(".p-table").innerHTML=table(headings,body,m.schools.length?(leave?"所选日期暂无匹配的已提交请假记录":"暂无符合条件的记录"):"当前没有可监管的学校");
        }

        async function load(patch={},focus=false){
            const cursor=focus?$("[name=query]")?.selectionStart:null;
            clear();const rev=revision;
            state={...state,page:1,...patch};
            root.innerHTML='<div class="p-empty" role="status">正在核对在册名单和已提交记录…</div>';
            try{
                const data=await rpc("overview",{...state});
                if(rev!==revision)return;
                model=data;state.day=data.day;state.page=data.page;
                schools=new Map(data.schools.map(s=>[s.id,s]));batches=new Map(data.batches.map(s=>[s.id,s]));
                render();
                if(focus){const el=$("[name=query]");el.focus();el.setSelectionRange(cursor,cursor);}
            }catch{
                if(rev===revision)root.innerHTML=`<div class="p-empty">未能读取记录，请核对学校授权和日期。${button("reset","重试")}</div>`;
            }
        }
        function drawer(title,body){
            const d=$("dialog");
            d.innerHTML=`<header><strong>${esc(title)}</strong>${button("close","关闭")}</header>
               <section class="p-content">${body}</section><footer><small>仅供授权范围内核对</small>${button("close","完成","","primary")}</footer>`;
            if(!d.open)d.showModal();
        }
        async function detail(row){
            const rev=++revision;
            request={view:state.view,day:state.day,company:row.company,batch:row.batch,key:row.key};
            drawer("学生详情","正在核对记录…");
            try{
                const data=await rpc("detail",request);
                if(rev!==revision)return;
                history=data;const s=data.person;
                const sections=[];
                if(data.leaves)sections.push(`<h4>已提交请假 · ${data.leaves.length} 条</h4>${data.leaves.map((item,i)=>`<article>
                    <strong>${esc(item.start)} 至 ${esc(item.end)}</strong> ${tag(item.kind)}<small>${esc(item.effect)}</small>
                    ${item.token?button("reason","查看事由",i,"link"):""}<div class="p-reason"></div></article>`).join("")||"<p>时段内没有请假记录。</p>"}`);
                if(data.attendance)sections.push(`<h4>已提交考勤</h4>${table(["日期","范围","点名结果"],data.attendance.map(a=>
                    `<tr>${cells([esc(a.day),a.course?"课次":"班级",tag(a.status)])}</tr>`).join(""))}`);
                if(data.feedback)sections.push(`<h4>${esc(data.day)} · 班级供餐</h4>
                    ${table(["餐次","班级反馈人数"],data.feedback.map(m=>`<tr>${cells([esc(m.slot),esc(m.count)])}</tr>`).join(""),"暂无已提交的班级反馈")}
                    <small>班级反馈仅统计就餐人数，不能作为个人就餐记录。</small>`);
                if(state.view==="attendance"&&data.attendance&&data.leaves)sections.unshift(sections.splice(1,1)[0]);
                drawer("学生详情",`<div class="p-person"><h3>${esc(s.name)} ${tag(s.enrollment)}</h3>
                    <p>${esc(schoolName(s.company))} · ${esc(groupName(s.batch))}</p>
                    <small>学号 ${esc(s.number)} ${s.enrollment?"　入学日期 "+esc(s.joined||"未填"):""}</small></div>
                    <p>核对时段　${esc(data.first)} 至 ${esc(data.day)}</p>${sections.join("")}`);
            }catch{if(rev===revision)drawer("学生详情","当前记录或授权已变化，请刷新列表。");}
        }
        async function reason(b,index){
            const node=b.nextElementSibling;
            if(node.textContent){node.textContent="";b.textContent="查看事由";return;}
            const rev=revision;b.disabled=true;
            try{
                const result=await rpc("reason",{...request,token:history.leaves[index].token});
                if(rev!==revision)return;
                node.textContent=result.text;b.textContent="收起事由";
            }catch{if(rev===revision)node.textContent="无法读取，请核对学校授权和请假单状态。";}
            finally{b.disabled=false;}
        }
        root.addEventListener("input",e=>{
            if(e.target.name==="schools"){local=e.target.value;renderSchools();}
            if(e.target.name==="query"&&!e.isComposing){
                const query=e.target.value;
                clearTimeout(timer);timer=setTimeout(()=>load({query},true),350);
            }
        });
        root.addEventListener("change",e=>{
            const {name,value}=e.target;
            if(name==="day"&&value)load({day:value,batch:""});
            if(name==="batch"||name==="status")load({[name]:value});
        });
        root.addEventListener("click",e=>{
            const b=e.target.closest("button"),row=e.target.closest("[data-index]");
            const {action:a,id}=b?.dataset||{};
            if(a==="close")return close();
            if(a==="reset"){local="";return load({company:"",batch:"",query:"",day:"",status:""});}
            if(!model)return;
            if(a==="nav")return frappe.set_route(route,...(id?[id]:[]));
            if(a==="school")return load({company:id,batch:"",status:"",query:""});
            if(a==="refresh")return load({page:state.page});
            if(a==="stat")return load({status:id===state.status?"":id});
            if(a==="page")return load({page:state.page+Number(id)});
            if(a==="today")return load({day:"",batch:""});
            if(a==="step"){
                const date=new Date(state.day+"T00:00:00Z");
                date.setUTCDate(date.getUTCDate()+Number(id));return load({day:date.toISOString().slice(0,10),batch:""});
            }
            if(a==="reason")return reason(b,Number(id));
            if(row&&!$("dialog").open){clearTimeout(timer);return detail(model.rows[Number(row.dataset.index)]);}
        });
        frappe.router?.on("change",()=>{if(frappe.get_route()[0]!==route){clear();state=null;local="";}});
        wrapper.refreshStudents=()=>{
            local="";
            return load({view:panel(frappe.get_route()),day:state?.day||"",company:"",batch:"",query:"",status:""});
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshStudents();
})();
