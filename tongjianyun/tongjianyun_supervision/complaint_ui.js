// The Frappe page include keeps its leading line comment on this line.
function tjyComplaintUI(route) {
    "use strict";
    const local = route === "school-complaints";
    const mode = local ? "school" : "regional";
    const titles = local ? {"":"本校投诉办理"} : {"":"投诉记录", supervise:"投诉督办", analysis:"投诉统计分析"};
    const viewOf = path => {
        const tab = path[path.indexOf(route)+1] || "";
        return Object.hasOwn(titles, tab) ? tab : "";
    };
    const labelRate = n => n == null ? "—" : n+"%";
    const dueText = r => r.late ? "已逾期 "+r.days+" 天" : r.closed ? (r.days ? "超期 "+r.days+" 天办结" : "按期办结") : "限 "+r.due;
    const escape = value => String(value??"").replace(/[&<>"']/g, k=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[k]));
    if (typeof frappe==="undefined") return {titles,viewOf,dueText,labelRate,escape};
    const api = "tongjianyun.tongjianyun_supervision.regional_complaints.";
    async function call(method,args) {
        const r=await frappe.call({method:api+method,args,type:"POST"});
        if (!r || r.exc || r.message==null) throw Error("操作未完成");
        return r.message;
    }
    function image(file) {
        if (!file || (!file.name && !file.size)) return Promise.resolve("");
        if (file.size > 5*1024*1024 || !["image/png","image/webp","image/jpeg"].includes(file.type)) {
            frappe.msgprint("请选择不超过 5 MB 的 JPG、PNG 或 WebP 图片。");
            return Promise.reject(Error("图片不符合要求"));
        }
        return new Promise((resolve,reject)=>{
            const reader=new FileReader();
            reader.onload=()=>resolve(String(reader.result).split(",")[1]);
            reader.onerror=reject;
            reader.readAsDataURL(file);
        });
    }
    const e=escape;
    const options=(pairs,value)=>pairs.map(p=>{
        const [k,label]=Array.isArray(p)?p:[p,p];
        return '<option value="'+e(k)+'" '+(k===value?"selected":"")+'>'+e(label)+'</option>';
    }).join("");
    const btn=(a,text,v="",cls="")=>`<button type="button" class="${cls}" data-do="${a}" data-key="${e(v)}">${e(text)}</button>`;
    const badge=(text,cls="")=>`<span class="tc-tag ${cls}">${e(text)}</span>`;
    const status=r=>badge(r.stage,{"已办结":"green","待受理":"orange","处理中":"blue"}[r.stage]||"purple");
    const empty=text=>`<div class="tc-empty">${e(text)}</div>`;
    const required='<span class="tc-star"> *</span>';
    const input=(name,label,type="text",attrs="",req=true)=>`<label>${label}${req?required:""}<input name="${name}" type="${type}" ${attrs} ${req?"required":""}></label>`;
    const select=(name,label,pairs,value)=>`<label>${label}${required}<select name="${name}" required>${options(pairs,value)}</select></label>`;
    const textarea=(name,label,hint="",maxlength=1500)=>`<label class="wide">${label}${required}<textarea name="${name}" rows="3" required placeholder="${hint}" maxlength="${maxlength}"></textarea></label>`;
    const upload=()=>input("picture","凭证图片（5 MB 以内）","file",'accept="image/png,image/jpeg,image/webp"',false);
    const table=(headers,rows)=>`<table><thead><tr>${headers.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table>`;
    function analysis(d){
        const a=d.analysis;
        const bars=(title,entries)=>`<section><h4>${title}</h4>${entries.length?entries.map(([name,count])=>
            `<div class="tc-bar"><span>${e(name)}</span><i><b style="width:${count/Math.max(1,...entries.map(p=>p[1]))*100}%"></b></i><strong>${count}</strong></div>`).join(""):empty("暂无记录")}</section>`;
        const ranking=table(["学校","投诉量","未办结","逾期未结","已办结","办结率","逾期未结率"],
            a.ranking.map(r=>`<tr><td>${btn("school",r.title,r.id,"link")}</td><td>${r.total}</td><td>${r.pending}</td><td>${r.late?badge(r.late,"red"):"0"}</td><td>${r.closed}</td><td>${labelRate(r.rate)}</td><td>${labelRate(r.late_rate)}</td></tr>`));
        return `<div class="tc-analysis"><div class="tc-charts">
            ${bars("收到投诉趋势 · 按月",a.months.map(r=>[r.title,r.total]))}
            ${bars("投诉类别",Object.entries(a.categories))}
            ${bars("来源渠道",Object.entries(a.channels))}</div>
            <section><h4>学校投诉量排名 <small>点击学校查看记录</small></h4><div class="tc-overflow">${ranking}</div></section>
            <small>按收到日期统计，显示当前处理状态。办结率和逾期未结率均以所选范围内投诉总数为分母。普通意见与建议不计入。</small></div>`;
    }
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:local?"本校投诉办理":"投诉监管",single_column:true});
        const root=document.createElement("div");
        root.className="tjy-cases";
        page.main.empty().append(root);
        const find=selector=>root.querySelector(selector);
        let q={},d,active,serial=0,drawer=0,busy=false,keep=null,prior;
        const filters=()=>JSON.stringify({...q,mode});
        const sites=id=>Object.entries(d.schools.find(s=>s.id===id)?.sites||{});
        const schoolPairs=area=>d.schools.filter(s=>!area||s.area===area).map(s=>[s.id,s.title]);
        function toolbar(){
            const filter=(name,title,pairs)=>`<select aria-label="${title}" name="${name}">${options([["",title],...pairs],q[name])}</select>`;
            return `<form class="tc-filters"><input type="search" name="search" value="${e(q.search)}" placeholder="编号、学校或食堂" aria-label="搜索投诉" maxlength="100">
                ${local?"":filter("area","全部区域",[...new Set(d.schools.map(s=>s.area))])}
                ${filter("company","全部学校",schoolPairs(q.area))}
                ${q.company?filter("site","全部食堂",sites(q.company)):""}
                ${filter("category","全部类别",d.categories)}${filter("channel","全部渠道",d.channels)}${filter("status","全部状态",d.statuses)}
                <div class="tc-dates"><input type="date" name="start" aria-label="收到起日" value="${e(q.start)}"> 至 <input name="end" type="date" aria-label="收到止日" value="${e(q.end)}"></div>
                <button class="primary">查询</button>${btn("reset","重置","","link")}</form>`;
        }
        function records(){
            return `<div class="tc-table">${table(["投诉编号 / 收到日期","学校 / 食堂","投诉类别","来源","办理状态","办理期限","操作"],d.rows.map(r=>
                `<tr><td>${btn("open",r.id,r.id,"link")}<small>${e(r.date)}</small></td><td>${e(r.school)}<small>${e(r.canteen)}</small></td>
                <td>${e(r.category)}</td><td>${e(r.channel)}</td><td>${status(r)} ${r.supervised?badge("已督办","orange"):""}</td>
                <td class="${r.late?"danger":""}">${e(dueText(r))}<small>${e(r.closed?"办结 "+r.closed:r.late?"限 "+r.due:"")}</small></td>
                <td>${btn("open",local&&r.stage!=="已办结"?"查看办理":"查看详情",r.id,"link")}</td></tr>`))}
                ${d.rows.length?"":empty("当前筛选范围内暂无投诉记录")}</div>
                <footer><span>共 ${d.stats.total} 件</span><div><button type="button" data-do="prev" ${d.page<=1?"disabled":""}>上一页</button>
                ${d.page} / ${Math.max(1,Math.ceil(d.stats.total/d.size))} <button type="button" data-do="next" ${d.page*d.size>=d.stats.total?"disabled":""}>下一页</button></div></footer>`;
        }
        function render(){
            const t=d.stats;
            const stats=[["收到投诉",t.total,"",""],["未办结",t.pending,"未办结","blue"],["逾期未结",t.late,"逾期未结","red"],["已办结",t.closed,"已办结","green"],["办结率",labelRate(t.rate),null,"green"]];
            root.innerHTML=`<header><nav>${Object.entries(titles).map(([k,label])=>btn("tab",label,k,k===q.view?"current":"")).join("")}</nav>
                <div>${btn("refresh","刷新")}${local?btn("register","＋ 登记投诉","","primary"):d.can_export?btn("export","导出脱敏台账"):""}</div></header>
                <div class="tc-stats">${stats.map(([label,n,v,cls])=>`<button type="button" class="${cls}" ${v==null?'disabled':`data-do="filter" data-key="${v}"`}>${label}<b>${n}</b></button>`).join("")}</div>
                ${toolbar()}
                <div class="tc-note">按收到日期筛选 · ${q.view==="supervise"?"逾期未结优先，已督办的投诉由监管复核":"投诉与普通意见、建议分开统计"} · 截至 ${e(d.today)}</div>
                ${q.view==="analysis"?analysis(d):records()}`;
        }
        function close(){
            drawer++;active=null;
            find("dialog")?.remove();
            prior?.focus?.();
        }
        async function load(n=1,uid=""){
            close();
            const id=++serial;
            root.innerHTML=empty("正在核对投诉记录…");
            try{
                const data=await call("dashboard",{filters:filters(),page:n});
                if(id!==serial)return;
                d=data;q={...data.filters};
                render();
                if (uid) await open(uid);
            } catch {
                if(id===serial)root.innerHTML=empty("未能读取投诉记录，请核对账号授权和查询条件。")+btn("reset","重新加载");
            }
        }
        function show(title,html){
            prior=document.activeElement;
            const dialog=document.createElement("dialog");
            dialog.className="tc-drawer";
            dialog.setAttribute("aria-label",title);
            dialog.innerHTML=`<section><header><strong>${title}</strong>${btn("close","关闭")}</header><div class="tc-body">${html}</div></section>`;
            root.append(dialog);
            dialog.show();
            dialog.onkeydown=ev=>{if(ev.key==="Escape"&&!busy)close();};
            dialog.onclick=ev=>{if(ev.target===dialog&&!busy)close();};
        }
        function registration(){
            close();
            const co=q.company||d.schools[0].id;
            show("登记投诉",`<form class="tc-editor" data-form="register"><div class="tc-fields">
            ${select("company","学校",schoolPairs(q.area),co)}
            ${select("site","食堂",sites(co),q.site)}
            ${select("channel","投诉渠道",d.channels.slice(1))}
            ${select("category","投诉类别",[["","选择类别"],...d.categories])}
            ${input("date","收到日期","date",'value="'+d.today+'" max="'+d.today+'"')}
            ${input("due","办理期限","date",'value="'+d.default_due+'"')}
            ${textarea("content","投诉内容","描述发生时间、事情经过和诉求。请将联系方式填在下方。")}
            ${input("contact","联系人（可匿名）","text",'maxlength="60" autocomplete="off"',false)}
            ${input("phone","联系电话（选填）","tel",'maxlength="30" autocomplete="off"',false)}
            ${upload()}</div><small>联系方式和图片单独授权。请避免上传无关个人信息。</small>
            <footer><span class="tc-error" role="alert"></span><button class="primary">登记投诉</button></footer></form>`);
        }
        function actionPanel(r){
            if(!r.actions.length)return r.stage==="已办结"?"":`<p class="tc-hint">${r.stage==="待复核"?(r.supervised?"待监管人员独立复核":"待学校负责人或监管人员独立复核"):local?(r.stage==="待受理"?"待学校负责人受理分派":"待责任人办理"):"待学校办理"}</p>`;
            return `<section class="tc-handling"><h4>办理操作</h4>
                <nav>${r.actions.map(a=>btn("action",a,a,["受理分派","答复并提请复核","复核办结"].includes(a)?"primary":"")).join("")}</nav>
                <div class="tc-controls"></div></section>`;
        }
        function actionForm(a){
            const r=active;
            let fields="",hint="";
            if(a.endsWith("分派")){
                if(!r.candidates.length){
                    find(".tc-controls").innerHTML=empty("暂无可办理的本校人员，请核对岗位、菜单和食堂权限。");
                    return;
                }
                fields=select("assignee","责任人",[["","选择办理人"],...r.candidates.map(c=>[c.value,c.label])])+
                    input("due","办理期限","date",'value="'+r.due+'" min="'+r.date+'" max="'+r.due+'"');
                hint="可提前原办理期限。"+(r.category==="食品安全"?"食品安全投诉须完成关联整改。":"");
            }else if(a==="答复并提请复核"){
                fields=textarea("result","调查及处理结果","记录调查过程和已采取的措施")+
                    textarea("reply","答复内容",r.channel==="食谱公示"?"提交后家长可凭回执查看，请勿填写内部信息":"请线下答复后在此记录答复内容，系统不会发送消息")+
                    (r.images.includes("proof")?"":upload());
                hint=r.channel==="食谱公示"?"提交后家长可通过回执查询本次答复。":"请先完成对投诉人的答复或说明无法联系的原因。";
            }else{
                fields=textarea("note",a==="督办"?"督办要求":a==="退回处理"?"退回原因":"复核意见","填写具体意见",600);
                hint=a==="督办"?"学校可在投诉详情查看要求，督办后须由监管人员独立复核。":a==="复核办结"?"办结后将锁定归档。":"退回后由学校继续处理。";
            }
            const el=find(".tc-controls");
            el.innerHTML=`<form class="tc-editor" data-form="process" data-action="${e(a)}"><div class="tc-fields">${fields}</div><small>${hint}</small>
              <footer><span class="tc-error" role="alert"></span><button class="primary">确认${e(a)}</button></footer></form>`;
            el.querySelector("input,select,textarea").focus();
            el.scrollIntoView({block:"nearest"});
        }
        async function open(uid){
            close();
            const id=drawer;
            show("投诉详情",empty("正在加载…"));
            try{
                const r=await call("detail",{mode,uid});
                if(id!==drawer)return;
                active=r;
                const files=r.images.map(k=>btn("sensitive",k==="evidence"?"查看登记图片":"查看办理凭证",k)).join("");
                find(".tc-body").innerHTML=`<section class="tc-summary"><strong>${e(r.category)}</strong> ${status(r)} ${r.supervised?badge("已督办","orange"):""}
                    <small>${e(r.school)} · ${e(r.canteen)}</small>
                    <small>编号 ${e(r.id)}　${e(r.date)} 收到 · ${e(r.channel)}</small>
                    <p class="${r.late?"danger":""}">责任人　${e(r.handler||"待分派")}　 · 　${e(dueText(r))}</p></section>
                    <h4>投诉内容</h4><p>${e(r.content)}</p>
                    <nav>${r.has_contact?r.contact_allowed?btn("sensitive","查看联系方式","contact"):"联系方式已隐藏":""}
                    ${r.media_allowed?files:files?"附件需授权查看":""}</nav><div class="tc-private"></div>
                    ${r.finding?`<div class="tc-hint">关联整改　${e(r.finding)} ${r.finding_id?btn("finding","进入整改",r.finding_id,"link"):""}</div>`:""}
                    ${r.reply?`<h4>处理结果</h4><p>${e(r.result)}</p><h4>答复内容</h4><p>${e(r.reply)}</p>`:""}
                    <h4>办理记录</h4><ol>${[...r.history].reverse().map(x=>`<li><b>${e(x.action)}</b><small>${e(x.time)} · ${e(x.actor)}</small>
                    <p>${e(x.note)}</p></li>`).join("")}</ol>${actionPanel(r)}`;
            }catch{if(id===drawer)find(".tc-body").innerHTML=empty("未能加载，请核对学校及查看权限。");}
        }
        async function sensitive(kind){
            const id=drawer;
            const res=await call("sensitive",{mode,uid:active.id,kind});
            if(id!==drawer)return;
            find(".tc-private").innerHTML=kind==="contact"?`<p>${e(res.contact||"未留姓名")}　${e(res.phone||"未留电话")}</p>`:
                `<img alt="投诉相关凭证" src="data:image/jpeg;base64,${e(res)}">`;
        }
        root.addEventListener("change",ev=>{
            const el=ev.target;
            if(el.name==="company"&&el.closest(".tc-editor")){
                el.form.elements.site.innerHTML=options(sites(el.value));
            }else if(el.closest(".tc-filters")&&el.tagName==="SELECT"){
                if(el.name==="area") {q.company="";q.site="";el.form.elements.company.value="";}
                if(el.name==="company"||el.name==="area"){
                    if(el.form.elements.site)el.form.elements.site.value="";
                    q.site="";
                }
                el.form.requestSubmit();
            }
        });
        root.addEventListener("submit",async ev=>{
            ev.preventDefault();
            if(busy)return;
            const form=ev.target;
            const data=Object.fromEntries(new FormData(form));
            if(form.matches(".tc-filters")){
                q={...q,...data};
                return load();
            }
            const task=form.dataset.form;
            const file=data.picture;delete data.picture;
            const id=drawer;
            busy=true;
            const submit=form.querySelector("button.primary");
            submit.disabled=true;
            try{
                const params={data:JSON.stringify(data),picture:await image(file)};
                if(task==="process")Object.assign(params,{mode,uid:active.id,action:form.dataset.action,version:active.version});
                if(id!==drawer)return;
                const result=await call(task,params);
                if(id!==drawer)return;
                frappe.show_alert({message:task==="register"?"投诉已登记":"操作已记录",indicator:"green"});
                await load(task==="register"?1:d.page,task==="register"?result:active.id);
            }catch{
                const err=form.querySelector(".tc-error");
                if(err)err.textContent="未能确认保存，请核对提示或刷新记录。";
            }finally{busy=false;submit.disabled=false;}
        });
        root.addEventListener("click",async ev=>{
            const b=ev.target.closest("button[data-do]");
            if(!b||busy)return;
            const a=b.dataset.do,v=b.dataset.key;
            if(a==="close")return close();
            if(a==="register")return registration();
            if(a==="open")return open(v);
            if(a==="action")return actionForm(v);
            if(a==="finding")return frappe.set_route("Form","Tongjianyun Canteen Finding",v);
            if(a==="sensitive"||a==="export"){
                const id=serial;
                b.disabled=true;
                try{
                    if(a==="sensitive")return await sensitive(v);
                    const csv=await call("export_register",{filters:filters()});
                    if(id!==serial)return;
                    const tmp=document.createElement("a");
                    tmp.href=URL.createObjectURL(new Blob(["\uFEFF",csv],{type:"text/csv;charset=utf-8"}));
                    tmp.download="投诉台账-"+d.today+".csv";
                    tmp.click();setTimeout(()=>URL.revokeObjectURL(tmp.href),1000);
                }catch{frappe.show_alert({message:"操作未完成，请核对授权。",indicator:"orange"});}
                finally{b.disabled=false;}
                return;
            }
            if(a==="tab"||a==="school"){
                if(a==="tab"&&v===q.view)return;
                keep={...q,status:a==="tab"?(v==="supervise"?"未办结":""):q.status,company:a==="school"?v:q.company,site:a==="school"?"":q.site};
                return frappe.set_route([route,...(a==="tab"&&v?[v]:[])]);
            }
            if(a==="prev"||a==="next"||a==="refresh")return load(d.page+(a==="prev"?-1:a==="next"?1:0));
            if(a==="reset")q={view:viewOf(frappe.get_route())};
            if(a==="filter")q.status=q.status===v?"":v;
            return load();
        });
        frappe.router?.on("change",()=>{
            if(!frappe.get_route().includes(route)){
                ++serial;close();keep=null;d=null;q={};root.replaceChildren();
            }
        });
        wrapper.refreshComplaints=()=>{
            const path=frappe.get_route(),view=viewOf(path);
            const jump=frappe.tjySuite?.takeRegional?.(route);
            q={status:view==="supervise"?"未办结":"",...(keep||{}),view};
            if(jump)Object.assign(q,{company:jump.school||"",status:jump.filter||""});
            keep=null;
            const uid=local?path[path.indexOf(route)+1]:"";
            return load(1,uid);
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshComplaints();
}
if(typeof module!=="undefined"&&module.exports)module.exports=tjyComplaintUI;
