(() => {
    "use strict";
    const states=["待审批","已准入","即将到期","待补充准入","已过期","已暂停","已清退","黑名单"];
    const blocked=["列入黑名单","解除黑名单"];
    const matches=(r,k)=>!k||(k==="待审批"?!!r.pending:k==="待我审核"?r.actions.includes("通过"):k===r.status);
    function filter(rows,s){
        const query=s.q.trim().toLowerCase();
        return rows.filter(r=>(!s.company||r.company===s.company)&&(!s.area||r.area===s.area)&&
            (!s.blacklist||r.status==="黑名单"||blocked.includes(r.operation)||r.history.some(i=>blocked.includes(i.op)))&&
            (!query||[r.title,r.school,r.scope,r.vendor,r.area].some(t=>t?.toLowerCase().includes(query))));
    }
    function options(rows){
        if(!rows.length||rows.some(r=>r.vendor!==rows[0].vendor))return [];
        if(rows.length===1)return [...rows[0].actions,...rows[0].options];
        const same=rows.every(r=>r.operation===rows[0].operation&&r.pending===rows[0].pending);
        return ["准入","续期",...blocked,...(same?["通过","退回","驳回"]:[])].filter(k=>rows.every(r=>r.options.includes(k)||r.actions.includes(k)));
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={filter,matches,options};
    if(typeof window==="undefined")return;
    const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
    const small=t=>`<small>${esc(t||"—")}</small>`;
    const btn=(key,title,id="",style="")=>`<button type="button" class="${style}" data-va="${key}" data-id="${esc(id)}">${esc(title)}</button>`;
    const select=(name,items,value)=>`<select aria-label="${esc(items[0]?.[1])}" name="${name}">${items.map(([id,t])=>`<option value="${esc(id)}" ${value===id?"selected":""}>${esc(t)}</option>`).join("")}</select>`;
    const tag=t=>`<span class="sp-tag ${["已准入","资质有效","已通过"].includes(t)?"good":t?"wait":""}">${esc(t||"—")}</span>`;
    const table=(heads,body)=>`<table><thead><tr>${heads.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${body.map(row=>`<tr>${row.map(c=>`<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    const notice=t=>`<div class="sp-notice">${esc(t)}</div>`;
    const label=k=>k==="准入"?"申请准入":k==="通过"?"审核通过":k;
    const issuing=k=>["准入","续期"].includes(k);
    const review=k=>["通过","驳回","退回","撤回"].includes(k);

    async function mount(root,mode,vendor="",blacklist=false){
        const $=q=>root.querySelector(q);
        const region=mode==="region";
        const reset=()=>({company:"",q:"",area:"",state:"",blacklist});
        const selected=new Set(),size=25;
        let data,schools,index=0,state=reset(),busy=false,current=[],shown=[];
        async function call(method,args={},post=true){
            const cert=method==="certificate";
            const params=new URLSearchParams(cert?args:{mode,vendor,...args});
            const path=cert?"vendor_certificates.original":"admissions."+method;
            const res=await fetch("/api/method/tongjianyun.tongjianyun_supervision."+path+(post?"":"?"+params),{
                method:post?"POST":"GET",credentials:"same-origin",cache:"no-store",
                ...(post?{headers:{"X-Frappe-CSRF-Token":frappe.csrf_token},body:params}:{})});
            const json=await res.json();
            if(!res.ok||json.exc||json.message==null){
                let msg="操作未完成，请刷新后核对权限及资料。";
                try{msg=JSON.parse(JSON.parse(json._server_messages).at(-1)).message||msg;}catch{}
                throw new Error(msg);
            }
            return json.message;
        }
        function close(){
            const d=$("dialog");
            if(d){d.close();d.replaceChildren();}
        }
        async function run(fn){
            if(busy)return;
            busy=true;
            const d=$("dialog[open]");
            if(d)d.inert=true;
            root.setAttribute("aria-busy","true");
            try{await fn();}catch(e){
                const box=$("dialog[open] .sp-error")||$(".va-msg");
                if(box){box.textContent=e.message;box.hidden=false;box.scrollIntoView({block:"nearest"});}
            }finally{if(d)d.inert=false;busy=false;root.removeAttribute("aria-busy");}
        }
        function drawer(title,content,actions=""){
            const d=$("dialog");
            d.innerHTML=`<header><b>${esc(title)}</b>${btn("close","关闭")}</header>
                <div class="sp-body"><div class="sp-error" role="alert" hidden></div>${content}</div>
                ${actions?`<footer>${actions}</footer>`:""}`;
            d.oncancel=e=>{if(busy)e.preventDefault();else toolbar();};
            if(!d.open)d.showModal();
            d.querySelector(".sp-body").scrollTop=0;
        }
        async function load(msg=""){
            close();selected.clear();index=0;
            root.innerHTML=`<div class="va-msg">正在核对学校和供应商…</div>${btn("refresh","重试")}`;
            data=await call("listing",{},false);
            if(!root.isConnected)return;
            schools=new Map(data.schools.map(x=>[x.id,x]));
            if(!schools.has(state.company))state.company="";
            header(msg);
        }
        function header(msg=""){
            const areas=[...new Set(data.schools.map(s=>s.area).filter(Boolean))];
            root.innerHTML=`<header><div><b>${blacklist?"黑名单与解除记录":mode==="portal"?"我的准入":"供应商准入台账"}</b>
                ${region?btn("switch",blacklist?"返回准入管理":"查看黑名单","","link"):""}</div>
                <div>${btn("refresh","刷新")}${data.admin&&schools.size?btn("policy","准入规则"):""}
                ${data.rows.some(r=>r.options.length)?btn("new",blacklist?"＋ 列入黑名单":"＋ 发起申请","","primary"):""}</div></header>
                <div class="va-msg sp-notice" role="status" hidden></div>
                <div class="sp-tools"><input type="search" name="q" value="${esc(state.q)}" placeholder="供应商、学校、供货范围" aria-label="搜索">
                ${areas.length?select("area",[["","全部区划"],...areas.map(x=>[x,x])],state.area):""}
                ${select("company",[["","全部学校"],...data.schools.map(x=>[x.id,x.title])],state.company)}${btn("reset","重置","","link")}</div>
                <nav></nav><div class="sp-actions"></div><div class="sp-scroll"></div><footer></footer><dialog aria-label="供应商准入办理"></dialog>`;
            if(msg){$(".va-msg").hidden=false;$(".va-msg").textContent=msg;}
            render();
        }
        function actions(rows){
            return options(rows).map((k,i)=>btn("op",label(k),k,i===0?"primary":"")).join("");
        }
        function toolbar(){
            current=[...selected];
            $(".sp-actions").innerHTML=selected.size?`<div>已选 ${selected.size} 所学校 ${btn("clear","清空","","link")}</div><div>${actions(current)||"请选择同一企业、同一办理阶段"}</div>`:
                small(blacklist?"黑名单优先拦截本校采购与履约，解除后须重新准入。":"过渡期允许尚未准入的原有采购。已暂停、清退、过期或列入黑名单的供应商仍受限制。");
        }
        function render(){
            const found=filter(data.rows,state);
            const tabs=blacklist?["","黑名单","待审批","待我审核"]:["","待我审核",...states];
            $("nav").innerHTML=tabs.map(k=>btn("tab",(k||"全部")+" "+found.filter(r=>matches(r,k)).length,k,state.state===k?"active":"")).join("");
            const records=found.filter(r=>matches(r,state.state));
            shown=records.slice(index,index+size);
            const heads=[...(region?["选择"]:[]),"供应商 / 学校","供货范围","资质 / 合作","准入状态","准入有效期","审批进度","操作"];
            $(".sp-scroll").innerHTML=shown.length?table(heads,shown.map((r,i)=>{
                const school=schools.get(r.company);
                return [...(region?[`<input type="checkbox" aria-label="选择${esc(r.title+" "+r.school)}" name="pick" value="${i}" ${selected.has(r)?"checked":""}>`]:[]),
                    btn("view",r.title,i,"link")+small(r.school),esc(r.scope||"待填写"),
                    tag(r.eligibility)+small(r.disabled?"已停用":r.relation),tag(r.status)+small(school.strict?"强制准入":"过渡期"),
                    r.start?esc(r.start)+small("至 "+r.end):"—",esc(r.pending||r.history[0]?.stage||"—")+small(r.operation||school.flow),
                    btn("view",r.actions.includes("通过")?"审核":"详情",i,"link")];
            })):`<div class="sp-empty">${blacklist?"暂无黑名单记录":"暂无匹配的合作学校和供应商"}</div>`;
            $("footer").innerHTML=`<span>共 ${records.length} 条</span><div>${index?btn("prev","上一页"):""} ${1+index/size} / ${Math.max(1,Math.ceil(records.length/size))} ${index+size<records.length?btn("next","下一页"):""}</div>`;
            toolbar();
        }
        function detail(r){
            current=[r];
            const school=schools.get(r.company);
            const history=r.history.map((h,i)=>`<h4>${esc(h.op)}　${tag(h.stage)}</h4>
                ${small([h.created.slice(0,16),h.origin,h.maker,h.flow].filter(Boolean).join(" · "))}
                <p>${esc(h.reason)}</p>${h.scope?small("供货范围 "+h.scope):""}${h.end?small("有效至 "+h.end):""}
                ${h.order?small("专项订单 "+h.order):""}${h.file?btn("attachment","下载补充材料",i,"link"):""}
                ${h.checked?small("初审 "+h.checked.slice(0,16)+" "+h.first_by+" · "+h.first_note):""}
                ${h.decided?small("办理 "+h.decided.slice(0,16)+" "+h.by+" · "+h.note):""}`).join("");
            drawer("供应商准入详情",`<h3>${esc(r.title)}　${tag(r.status)}</h3>
                ${small([r.school,school.flow,school.strict?"强制准入":"过渡期"].join(" · "))}
                <p>供货范围　${esc(r.scope||"待填写")}</p>${r.end?small("准入期 "+r.start+" 至 "+r.end):""}
                ${r.pending?notice((r.operation||"申请")+" · "+r.pending):""}
                <h4>资质与履约</h4>${small(r.eligibility+" · "+(r.disabled?"已停用":r.relation))}
                ${r.blocked_count?notice("黑名单累计拦截 "+r.blocked_count+" 次 · 最近 "+r.last_blocked.slice(0,16)):""}
                ${r.orders!=null?small("本校膳食采购单 "+r.orders+" 笔，已收齐 "+r.received+" 笔"):""}
                ${r.exceptions.length?small("专项履约 "+r.exceptions.join("、")):""}
                ${r.certs.length?table(["证照 / 食堂","有效期","原件"],r.certs.map((c,i)=>[esc(c.kind)+small(c.site),esc(c.start)+small(c.end),c.original?btn("cert","下载",i,"link"):"—"])):""}
                <h4>申请与审批记录（${r.history.length}）</h4>${history||small("暂无记录")}`,actions(current));
        }
        function choose(){
            const list=data.rows.filter(r=>(!state.company||r.company===state.company)&&(!state.area||r.area===state.area)
                &&(blacklist?r.options.includes("列入黑名单"):r.options.length));
            if(!list.length)throw new Error("当前学校暂无可申请的供应商，请核对合作学校和待审事项。");
            drawer("选择供应商和学校",select("pair",list.map((r,i)=>[String(i),r.title+" · "+r.school]),"0"),btn("confirm","下一步","","primary"));
            $("dialog").confirmAction=()=>{
                const r=list[Number($('[name="pair"]').value)];
                if(blacklist){current=[r];edit("列入黑名单");}else detail(r);
            };
        }
        function policy(){
            drawer("分校准入规则",`<label>学校${select("target",data.schools.map(s=>[s.id,s.title]),state.company||data.schools[0].id)}</label>
                <div class="va-settings"></div>${notice("强制准入后，未取得有效准入的供应商将无法参与本校新的膳食采购。请先核对存量订单和资质。")}
                ${small("普通申请按学校规则办理。黑名单及存量履约一律由区域复核。申请人、初审人和复审人必须分开。")}`,btn("confirm","保存规则","","primary"));
            const target=$('[name="target"]');
            target.onchange=()=>{
                const s=schools.get(target.value);
                $(".va-settings").innerHTML=`<label>审核方式${select("flow",["区域审批","学校审批","两级审批"].map(k=>[k,k]),s.flow)}</label>
                    ${[["school","开放本校园务负责人及采购员入口"],["portal","开放已关联供应商门户申请"],["strict","启用强制准入"]].map(([k,t])=>`<label><input name="${k}" type="checkbox" ${s[k]?"checked":""}> ${t}</label>`).join("")}
                    ${small("当前待补充准入 "+data.rows.filter(r=>r.company===s.id&&r.status==="待补充准入").length+" 家")}`;
            };
            target.onchange();
            $("dialog").confirmAction=async()=>{
                const s=schools.get(target.value);
                const values=Object.fromEntries(["school","portal","strict"].map(k=>[k,+$(`[name="${k}"]`).checked]));
                if(!window.confirm("确认修改 "+s.title+" 的准入规则？"+(values.strict?" 将启用强制准入。":" 将采用过渡期。")))return;
                await call("configure",{company:s.id,flow:$('[name="flow"]').value,version:s.version,...values});
                await load("已保存本校准入规则，相关账号刷新后生效。");
            };
        }
        function edit(op){
            const rows=[...current],first=rows[0],batch=rows.length>1;
            if(!options(rows).includes(op))throw new Error("请重新选择办理记录。");
            const term=issuing(op)||op==="存量履约";
            const summary=rows.map(r=>{
                const h=r.history.find(i=>i.stage===r.pending);
                return [esc(r.school)+small(r.status),esc(r.operation||op)+small(r.pending||schools.get(r.company).flow),
                    esc(h?.scope||r.scope||"—")+small(h?.end||r.end),esc(r.eligibility)+small(h?.reason||r.relation)+(h?.first_note?small(h.first_note):"")];
            });
            drawer(label(op)+" · "+first.title,`${table(["学校","业务","范围 / 截止日","核对资料"],summary)}
                ${issuing(op)?`<label>供货范围 *<input name="scope" maxlength="240" value="${esc(first.scope)}" placeholder="填写准入食材类别"></label>`:""}
                ${op==="存量履约"?`<label>原采购订单号 *<input name="order" maxlength="140" placeholder="仅限该校未收齐的已提交膳食订单"></label>`:""}
                ${term?`<label>审核通过当日起生效，截止日期 *<input type="date" name="last" min="${esc(data.today)}"></label>`:""}
                ${!batch&&!review(op)?'<label>补充材料（PDF、PNG、JPEG，最多 3 MB）<input type="file" name="upload" accept=".pdf,.png,.jpg,.jpeg"></label>':""}
                ${issuing(op)?small("补充材料不代替学校证照台账。请先核对本校已登记的资质原件。"):""}
                ${blocked.includes(op)||blocked.includes(first.operation)?notice("黑名单优先拦截采购和存量履约，解除后需要重新准入。"):""}
                <label>${review(op)?"办理意见":"申请原因"} *<textarea name="note" maxlength="400" placeholder="填写核对结果或依据"></textarea></label>`,
                btn("back","返回")+btn("confirm",review(op)?"确认"+op:"提交申请","","primary"));
            const value=name=>$(`dialog [name="${name}"]`)?.value.trim()||"";
            $("dialog").confirmAction=async()=>{
                const note=value("note"),scope=value("scope"),last=value("last"),order=value("order");
                if(!note||(term&&!last)||(issuing(op)&&!scope)||(op==="存量履约"&&!order))throw new Error("请填写完整申请资料或办理意见。");
                const file=$('[name="upload"]')?.files[0];
                let attachment="",kind="";
                if(file){
                    if(!file.size||file.size>3145728)throw new Error("请选择 3 MB 以内的附件。");
                    kind=file.name.split(".").at(-1).toLowerCase().replace("jpeg","jpg");
                    attachment=await new Promise((ok,fail)=>{
                        const f=new FileReader();f.onload=()=>ok(f.result.split(",")[1]);f.onerror=()=>fail(new Error("附件读取失败"));f.readAsDataURL(file);
                    });
                }
                if(!window.confirm("确认办理「"+op+"」？"+first.title+" · "+rows.length+" 所学校"))return;
                const base={company:first.company,vendor:first.vendor,version:first.version};
                let msg;
                if(batch){
                    const selection=JSON.stringify(Object.fromEntries(rows.map(r=>[r.company,r.version])));
                    await call("regional_batch",{vendor:first.vendor,operation:op,selection,note,scope,last});
                    msg="已办理 "+rows.length+" 所学校。";
                }else if(review(op)){
                    const stage=await call("decide",{...base,action:op,note});
                    msg="办理结果 · "+stage;
                }else{
                    await call("submit",{...base,operation:op,scope,last,order,reason:note,attachment,kind});
                    msg="申请已提交，等待其他人员审核。";
                }
                state.state="";await load(msg);
            };
        }
        async function original(type,i){
            const r=current[0],cert=type==="cert";
            const file=await call(cert?"certificate":"original",cert?{vendor:r.vendor,cert:r.certs[i].id}:
                {vendor:r.vendor,company:r.company,key:r.history[i].id});
            const kind=file.kind||file.mime.split("/").at(-1).replace("jpeg","jpg");
            if(!["pdf","png","jpg"].includes(kind))throw new Error("不支持此附件格式。");
            const bytes=Uint8Array.from(atob(file.content),c=>c.charCodeAt(0));
            const link=document.createElement("a");
            link.href=URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));
            link.download=(cert?"供应商资质":"准入补充材料")+"."+kind;link.click();
            setTimeout(()=>URL.revokeObjectURL(link.href),3000);
        }
        function refresh(){index=0;selected.clear();render();$(".sp-scroll").scrollTop=0;}
        root.addEventListener("input",e=>{
            if(e.target.name==="q"){state.q=e.target.value;refresh();}
        });
        root.addEventListener("change",e=>{
            const t=e.target;
            if(t.closest("dialog")||busy)return;
            if(t.name==="pick"){
                t.checked?selected.add(shown[+t.value]):selected.delete(shown[+t.value]);toolbar();
            }else if(["company","area"].includes(t.name)){state[t.name]=t.value;refresh();}
        });
        root.addEventListener("click",e=>{
            const b=e.target.closest("[data-va]");if(!b||busy)return;
            const {va,id}=b.dataset;
            run(async()=>{
                if(va==="refresh")return load();
                if(va==="reset"){state=reset();selected.clear();index=0;return header();}
                if(va==="close"){close();return toolbar();}
                if(va==="back"){if(current.length===1)return detail(current[0]);close();return toolbar();}
                if(va==="clear"){selected.clear();return render();}
                if(va==="tab"){state.state=id;return refresh();}
                if(va==="prev"||va==="next"){index+=size*(va==="prev"?-1:1);render();$(".sp-scroll").scrollTop=0;return;}
                if(va==="switch")return frappe.set_route(["regional-vendors",blacklist?"admission":"blacklist"]);
                if(va==="view")return detail(shown[+id]);
                if(va==="new")return choose();
                if(va==="policy")return policy();
                if(va==="op")return edit(id);
                if(va==="confirm")return $("dialog").confirmAction();
                if(va==="cert"||va==="attachment")return original(va,+id);
            });
        });
        await run(()=>load());
    }
    window.tjyAdmissions={mount};
})();
