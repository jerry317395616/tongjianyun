(()=>{
    "use strict";
    const pages={categories:"食材分类管理","":"区域食材库",schools:"学校食材管理",nutrition:"食材营养素管理",requests:"新品审批"};
    const normalize=s=>String(s||"").normalize("NFKC").toLowerCase().replace(/\s/g,"");
    const match=(f,term,status,category,parents)=>{
        if(status==="启用"&&!f.enabled||status==="停用"&&f.enabled||status==="待补充"&&f.status==="已匹配")return false;
        if(category&&category!==`g:${f.group}`&&category!==`p:${parents.get(f.group)}`&&category!==`f:${f.folder}`)return false;
        return !term||[f.code,f.title,f.aliases,f.details.display_name,f.details.spec,f.group].some(t=>normalize(t).includes(normalize(term)));
    };
    const summary=items=>({enabled:items.filter(f=>f.enabled).length,disabled:items.filter(f=>!f.enabled).length,
        missing:items.filter(f=>f.status!=="已匹配").length});
    function duplicates(foods,title){
        return !!normalize(title)&&foods.some(f=>[f.title,...(f.aliases||"").split("\n")].some(n=>normalize(n)===normalize(title)));
    }
    const pickSchools=(schools,area)=>schools.filter(c=>c.rights.includes("food_assign")&&(!area||c.areas.includes(area)));
    if(typeof module!=="undefined"&&module.exports)module.exports={match,summary,duplicates,pickSchools};
    if(typeof frappe==="undefined")return;
    const esc=value=>frappe.utils.escape_html(String(value??""));
    const small=value=>`<small>${esc(value)}</small>`;
    const tag=(value,style="")=>`<span class="rp-tag ${style}">${esc(value)}</span>`;
    const btn=(a,t,id="",cls="")=>`<button type="button" data-act="${a}" data-id="${esc(id)}" class="${cls}">${esc(t)}</button>`;
    const option=(v,t,now)=>`<option value="${esc(v)}" ${v===now?"selected":""}>${esc(t)}</option>`;
    const select=(field,rows,current="",hint="")=>`<select aria-label="${esc(hint||field)}" name="${field}">${hint?option("",hint,current):""}${
        rows.map(r=>Array.isArray(r)?option(r[0],r[1],current):option(r,r,current)).join("")}</select>`;
    const input=(key,value="",hint="",type="text",max=100)=>`<input type="${type}" name="${key}" value="${esc(value)}" aria-label="${esc(hint||key)}" placeholder="${esc(hint)}" maxlength="${max}">`;
    const field=(label,ctrl,wide=false)=>`<label class="${wide?"fl-full":""}">${esc(label)}${ctrl}</label>`;
    const area=(key,value="",n=300)=>`<textarea name="${key}" rows="2" maxlength="${n}">${esc(value)}</textarea>`;
    const table=(head,rows,empty="暂无符合条件的记录")=>`<table><thead><tr>${head.map(t=>`<th>${t}</th>`).join("")}</tr></thead>
        <tbody>${rows.length?rows.map(line=>`<tr>${line.map(c=>`<td>${c}</td>`).join("")}</tr>`).join(""):`<tr><td class="rp-empty" colspan="${head.length}">${esc(empty)}</td></tr>`}</tbody></table>`;
    const image=url=>/^\/(?:assets|files)\/[^<>"]+$/i.test(url||"")?`<img loading="lazy" alt="" src="${esc(url)}">`:`<span class="fl-img">食</span>`;
    const detailFields=d=>field("规格",input("spec",d.spec,"如 散装、一级"))+field("保质期（天）",input("shelf_days",d.shelf_days,"未记录","number"))+
        field("储存条件",input("storage",d.storage,"按标签或资料填写","text",180),true)+field("过敏原",input("allergens",d.allergens,"未记录不代表无过敏原","text",220),true);
    const api=async(method,args={},read=false)=>{
        const [pkg,name]=method.split(".");
        const response=await frappe.call({method:`tongjianyun.tongjianyun_supervision.food_${pkg}.${name}`,args,type:read?"GET":"POST"});
        if(response.exc||response.message==null)throw response;
        return response.message;
    };
    function errorText(e){
        try{
            const raw=JSON.parse(e?.responseJSON?._server_messages||e?._server_messages)[0];
            const msg=(typeof raw==="string"?JSON.parse(raw):raw).message;
            if(typeof msg==="string"&&msg.length<600)return msg;
        }catch{}
        return "未完成操作，请核对数据和学校授权后重试。";
    }
    function mount(root,local,initial){
        const $=s=>root.querySelector(s),val=k=>$(`[name="${k}"]`)?.value||"";
        let data,school,foods,parents,folders,tab=initial,q="",group="",status="",p=0,busy=false,loadId=0,modalId=0,active=null;
        const selected=new Set(),expanded=new Set(),size=30;
        const has=r=>school.rights.includes(r);
        const canSelect=()=>!local&&["","schools","categories"].includes(tab)&&(has("food_edit")||has("food_assign"));
        const newAllowed=()=>local||has("food_nutrition");
        const optionsForGroup=current=>select("standard",data.groups.map(g=>[g.id,g.parent+" / "+g.id]),current,"请选择标准明细分类");
        const details=()=>Object.fromEntries(["display_name","spec","storage","shelf_days","allergens"].map(k=>[k,val(k)]));
        const toast=message=>frappe.show_alert({message,indicator:"green"});
        function warn(msg){
            if($("dialog[open] .rp-feedback")){
                $(".rp-feedback").hidden=false;$(".rp-feedback").textContent=msg;
            }else frappe.show_alert({message:msg,indicator:"orange"});
        }
        function close(){modalId++;$("dialog")?.close();active=null;}
        function reset(){q="";group="";status="";p=0;selected.clear();}
        function drawer(title,html,buttons="",context=null){
            active=context;modalId++;
            const modal=$("dialog");
            modal.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div><div class="rp-body">${html}</div>
                <div class="rp-feedback" role="alert" hidden></div><div class="rp-foot">${buttons||btn("close","返回")}</div>`;
            if(!modal.open)modal.showModal();
        }
        async function load(co=""){
            const ticket=++loadId;
            close();
            root.innerHTML='<p class="rp-empty">正在读取学校食材…</p>';
            try{
                const doc=await api("library.dashboard",{company:co,local:+local},true);
                if(ticket!==loadId||!root.isConnected)return;
                if(!doc.schools.length){root.innerHTML='<p class="rp-empty">暂无已授权学校</p>';return;}
                data=doc;school=doc.schools.find(s=>s.id===doc.company);
                foods=new Map(doc.foods.map(i=>[i.code,i]));
                parents=new Map(doc.groups.map(g=>[g.id,g.parent]));
                folders=new Map(doc.folders.map(f=>[f.id,f]));
                if(!(tab in pages)||local&&!["","requests","nutrition"].includes(tab)||tab==="requests"&&!newAllowed())tab="";
                selected.clear();render();
            }catch(e){
                if(ticket===loadId)root.innerHTML=`<div class="rp-empty">${esc(errorText(e))} ${btn("refresh","重试")}</div>`;
            }
        }
        function render(){
            const n=summary(data.foods),pending=data.proposals.filter(r=>["待审核","待入库"].includes(r.state)).length;
            const sections=Object.entries(local?{"":"本校食材库",nutrition:"营养资料",requests:"我的新品申请"}:pages);
            const actions=tab==="categories"&&has("food_edit")?btn("add-folder","＋ 新增分类","","primary"):
                tab==="schools"&&data.admin?btn("portal",data.portal.enabled?"关闭校方申请":"开放校方申请"):
                newAllowed()?btn("new","＋ 申请新品","","primary"):"";
            root.innerHTML=`<div class="rp-header"><div><h3>${esc(local?"本校食材库":pages[tab])}</h3>
                ${small(local?"标准食材与已下发新品":`已授权 ${data.schools.length} 所学校 · ${school.area||school.title}`)}</div>
                ${select("company",data.schools.map(s=>[s.id,s.title]),school.id)}
                ${!local&&has("pricing")?btn("pricing","食材定价"):""}${btn("refresh","刷新")}${actions}</div>
                <div class="fl-stats">${[["食材总数",foods.size,""],["本校启用",n.enabled,"启用"],...(!local?[["本校停用",n.disabled,"停用"]]:[]),
                ["营养待补充",n.missing,"待补充"],...(newAllowed()?[["办理中",pending,"待办理"]]:[])].map(([k,v,id])=>
                `<button data-act="metric" data-id="${id}">${k} <b>${v}</b></button>`).join("")}</div>
                <div class="rp-panel"><div class="rp-tabs">${sections.filter(([k])=>k!=="requests"||newAllowed()).map(([k,v])=>btn("tab",v,k,k===tab?"active":"")).join("")}</div>
                <div class="fl-layout ${tab==="requests"?"fl-simple":""}">
                ${tab!=="requests"?'<aside></aside>':""}<div class="fl-main">
                <div class="rp-filters">${input("q",q,tab==="requests"?"搜索食材或申请单号":"搜索食材、别名或编码","search")}
                ${select("status",tab==="requests"?["待办理","待审核","待入库","已入库","已驳回","已撤回"]:["启用","停用","待补充"],status,"全部状态")}
                ${btn("reset","重置","","link")}<span class="fl-batch"></span></div>
                <div class="rp-note"></div><div class="rp-scroll"></div><div class="rp-foot"></div></div></div></div><dialog></dialog>`;
            tree();grid();
        }
        function tree(){
            if(!$("aside"))return;
            const counts=new Map();
            for(const i of data.foods){
                for(const key of ["p:"+parents.get(i.group),"g:"+i.group,"f:"+i.folder])counts.set(key,(counts.get(key)||0)+1);
            }
            const leaf=(key,label)=>`<button class="fl-leaf ${group===key?"on":""}" data-act="group" data-id="${esc(key)}">${esc(label)} <em>${counts.get(key)||0}</em></button>`;
            $("aside").innerHTML=`<div class="fl-tree-head">食材分类 ${btn("group","全部","","link")}</div>`+
                [...new Set(parents.values())].map(parent=>{
                    const open=expanded.has(parent);
                    return `<div class="fl-node"><button data-act="toggle" aria-label="展开${esc(parent)}" data-id="${esc(parent)}">${open?"−":"＋"}</button>
                    ${leaf("p:"+parent,parent)}</div>${open?`<div class="fl-children">${data.groups.filter(g=>g.parent===parent).map(g=>leaf("g:"+g.id,g.id)).join("")}
                    ${data.folders.filter(f=>f.parent===parent&&(!f.disabled||!local)).map(f=>leaf("f:"+f.id,"◇ "+f.title+(f.disabled?"（停用）":""))).join("")}</div>`:""}`;
                }).join("");
        }
        function grid(){
            const requests=tab==="requests";
            const records=requests?data.proposals.filter(r=>(!status||r.state===status||status==="待办理"&&["待审核","待入库"].includes(r.state))
                &&normalize(r.title+" "+r.id).includes(normalize(q))):data.foods.filter(i=>match(i,q,status,group,parents));
            p=Math.min(p,Math.max(0,Math.ceil(records.length/size)-1));
            const rows=records.slice(p*size,(p+1)*size);
            const custom=group.startsWith("f:")&&folders.get(group.slice(2));
            const customTitle=custom?custom.title+(custom.disabled?"（停用，仅保留已有归类）":""):"";
            $(".rp-note").innerHTML=requests?"申请人与审核人须分开。审核通过后由管理员确认入库，历史单据不回写。":
                custom?esc(customTitle)+(has("food_edit")?btn("folder","编辑分类",custom.id,"link"):""):
                esc(tab==="categories"?"标准分类保留原结构。展开大类可查看明细和标有 ◇ 的自定义分类。":
                    tab==="schools"?"勾选食材，可按辖区或指定学校批量设置。继承时沿用共享范围，区域新品须单独启用。":
                    tab==="nutrition"?"按每 100 克可食部展示。未记录不计为零，估算值单独标注。":
                    "当前学校的使用状态和资料。校内维护仅影响本校，共享资料变更适用于所有引用学校。");
            if(requests){
                $(".rp-scroll").innerHTML=table(["申请单号","食材名称","申请类别","申请日期","办理状态","操作"],rows.map(r=>[
                    esc(r.id),esc(r.title),esc(r.operation),esc(r.created.slice(0,10)),tag(r.state,r.state==="已入库"?"green":r.state.startsWith("待")?"amber":""),
                    btn("request",r.actions.some(a=>a!=="撤回")?"办理":"查看",r.id,"link")]),"暂无申请");
            }else{
                const selectBox=canSelect()?[`<input type="checkbox" aria-label="选择本页" data-all ${rows.length&&rows.every(i=>selected.has(i.code))?"checked":""}>`]:[];
                const headers=tab==="nutrition"?["食材名称","标准分类","营养档案","数据来源","操作"]:
                    ["食材名称","食材分类","库存单位","采购方式","本校状态","操作"];
                $(".rp-scroll").innerHTML=table([...selectBox,...headers],rows.map(i=>{
                    const custom=folders.get(i.folder);
                    const title=`<div class="fl-food">${image(i.image)}<div><b>${esc(i.details.display_name||i.title)}</b>${small((i.details.display_name?i.title+" · ":"")+i.code)}</div></div>`;
                    return [...(canSelect()?[`<input type="checkbox" data-check="${esc(i.code)}" aria-label="${esc(i.title)}" ${selected.has(i.code)?"checked":""}>`]:[]),
                        title,esc(i.group)+small(custom?custom.title+(custom.disabled?" · 已停用":""):parents.get(i.group)),
                        ...(tab==="nutrition"?[tag(i.status,i.status==="已匹配"?"green":"amber"),esc(i.origin),btn("nutrition","营养详情",i.code,"link")]:
                        [esc(i.unit),esc(i.policy||"—"),tag(i.enabled?"启用":i.disabled?"全站停用":"停用",i.enabled?"green":"")+small(i.state==="继承"?"沿用默认":"单校设置"),
                         btn("view","详情",i.code,"link")+(has("food_edit")?btn("edit","编辑",i.code,"link"):"")])];
                }));
            }
            $(".rp-scroll").scrollTop=0;
            $(".fl-batch").innerHTML=canSelect()&&selected.size?`已选 ${selected.size} 项 ${btn("clear","取消选择","","link")}${has("food_edit")?btn("move","批量归类"):""} ${has("food_assign")?btn("assign","批量下发 / 停用","","primary"):""}`:"";
            $(".rp-foot").innerHTML=`<span>共 ${records.length} 条</span>${p?btn("prev","上一页"):""} ${p+1} / ${Math.ceil(records.length/size)||1} ${(p+1)*size<records.length?btn("next","下一页"):""}`;
        }
        function view(i){
            const d=i.details;
            const facts=[["标准名称",i.title],["别名",i.aliases],["标准分类",i.group],["校内分类",folders.get(i.folder)?.title],
                ["规格",d.spec],["库存单位",i.unit],["默认采购单位",i.purchase_unit||i.unit],["采购方式",i.policy],
                ["保质期",d.shelf_days?d.shelf_days+" 天":""],["储存条件",d.storage],["过敏原",d.allergens],["来源",i.origin]];
            drawer("食材详情",`<div class="fl-focus">${image(i.image)}<div><h3>${esc(d.display_name||i.title)}</h3>${small(i.code+" · "+school.title)}</div>
            ${tag(i.enabled?"本校启用":"本校停用",i.enabled?"green":"")}</div>
            <div class="rp-fields">${facts.map(([k,v])=>`<div>${small(k)}${esc(v||"未记录")}</div>`).join("")}</div>
            <div class="rp-note">过敏原未记录不代表不含过敏原。请结合产品标签和配方核对。</div>`,
            btn("nutrition","营养档案",i.code)+(data.admin?btn("shared","维护共享档案",i.code):"")+
            (has("food_edit")?btn("edit","校内编辑",i.code,"primary"):""));
        }
        function edit(i,shared){
            const d=shared?i.base:i.custom;
            const common=shared?field("标准食材名",input("title",i.title,"","text",140))+field("标准明细分类",optionsForGroup(i.group))+
                field("别名（每行一个）",area("aliases",i.aliases,1000),true)+field("采购方式",select("policy",data.policies,i.policy))+
                field("库存单位",`<b>${esc(i.unit)}</b>${small("单位及换算在标准食材档案维护")}`)+
                field("图片地址",input("image",i.image,"已上传的公开图片","text",140),true):
                field("本校显示名",input("display_name",d.display_name,i.title),true);
            drawer(shared?"维护共享档案":school.title+" · 校内编辑",`<div class="rp-note">${esc(i.title)} · ${shared?"将影响所有引用该食材的学校。":"留空沿用共享资料，不修改其他学校。"}</div>
                <div class="rp-fields">${common}${detailFields(d)}</div>`,
                (shared?btn("native","打开标准食材档案",i.code):btn("close","取消"))+btn("save","保存资料","","primary"),{i,shared});
        }
        function editFolder(f){
            const parentsList=[...new Set(parents.values())];
            const current=group.startsWith("p:")?group.slice(2):parents.get(group.slice(2));
            const others=data.schools.filter(c=>c.id!==school.id&&c.rights.includes("food_edit"));
            drawer(f?"编辑校内分类":"新建食材分类",`<div class="rp-note">${esc(school.title)} · 自定义分类用于本校管理，原有标准分类不变。</div>
                <div class="rp-fields">${field("分类名称",input("title",f?.title,"如 当季叶菜","text",60))}
                ${field("所属大类",select("parent",parentsList,f?.parent||current))}
                ${field("排序（由小到大）",input("sort",f?.sort||0,"0 至 9999","number"))}
                ${field("状态",select("disabled",["启用","停用"],f?.disabled?"停用":"启用"))}</div>
                ${f?small("当前关联 "+f.used+" 种食材。有引用时不能删除或更换上级。"):others.length?
                    `<h4>同步新增至其他学校（可选）</h4>${small("各校分别保存，后续编辑只影响当前学校。")}
                     ${btn("folder-all","全选可维护学校","","link")}${btn("folder-none","清空","","link")}
                     <div class="rp-schools">${others.map(s=>`<label><input type="checkbox" data-extra="${esc(s.id)}">${esc(s.title)}</label>`).join("")}</div>`:""}`,
                (f&&!f.used?btn("remove-folder","删除分类"):btn("close","取消"))+btn("save-folder","保存分类","","primary"),{f});
        }
        function assignment(move){
            const codes=Array.from(selected);
            const available=new Set(codes.map(k=>parents.get(foods.get(k).group)));
            drawer(move?"批量归类":"学校食材使用范围",`<div class="rp-note">已选 ${codes.length} 种食材 · ${esc(codes.slice(0,6).map(k=>foods.get(k).title).join("、"))}${codes.length>6?"等":""}</div>
                ${move?field("本校分类",select("folder",data.folders.filter(f=>!f.disabled&&available.size===1&&available.has(f.parent)).map(f=>[f.id,f.title]),"","恢复标准分类"))+
                    small("只能转入同一标准大类下已启用的校内分类。"):
                    `<h4>使用状态</h4>${select("action",["启用","停用","继承"])}<div class="rp-note">停用会影响新编食谱、采购申请、下单和定价，不会取消历史单据。区域新品默认仅申请学校启用。</div>
                     <h4>适用学校</h4><div class="rp-row">${select("region",data.areas.map(a=>[a.id,a.title]),"","全部授权范围")}${btn("all-schools","全选当前区域","","link")}${btn("no-schools","清空","","link")}</div>
                     <div class="rp-schools"></div>`}`,
                btn("close","取消")+btn("preview","预览变更","","primary"),{move,codes});
            if(!move)showTargets(school.id);
        }
        function showTargets(checked){
            $(".rp-schools").innerHTML=pickSchools(data.schools,val("region")).map(c=>`<label>
                <input data-co="${esc(c.id)}" type="checkbox" ${checked===true||checked===c.id?"checked":""}>${esc(c.title)}</label>`).join("")||"该区域暂无可下发学校";
        }
        const numFields=(values={},estimates=[],readonly=false)=>data.nutrients.map(n=>{
            const x=values[n.key];
            return field(n.label+"（"+n.unit+"）"+(["energy","protein","fat","carbohydrate"].includes(n.key)?" *":""),
                (readonly?`<b>${esc(x??"未记录")}</b>`:`<input type="number" step="any" min="0" name="n_${n.key}" placeholder="未记录" value="${esc(x)}">`)+
                (estimates.includes(n.key)?tag("含估算","amber"):""));
        }).join("");
        const composition=()=>({values:Object.fromEntries(data.nutrients.map(n=>[n.key,val("n_"+n.key)])),source:val("source")});
        function nutrition(i,profile,revise=false){
            drawer(i.title+(revise?" · 申请营养修订":" · 营养档案"),`<div class="rp-note">每 100 克可食部 · 空缺不计为零。${revise?"修订共享数据须经复核入库，保留已有数值和来源。":"星号为新品审核必填项。"}</div>
                <div class="rp-fields">${numFields(profile.values,profile.estimates,!revise)}</div>
                <h4>来源依据</h4>${revise?area("source",profile.source,500):`<div class="fl-source">${esc(profile.source||"暂无已审核的营养来源")}</div>`}
                ${profile.provenance?.length?`<details><summary>估算依据 · ${profile.provenance.length} 项</summary>${profile.provenance.map(r=>`<p>${esc(r.label)} · FDC ${esc(r.ref)} · ${esc(r.donor)}${small(r.method)}</p>`).join("")}</details>`:""}
                ${revise?field("修订原因",area("reason")):""}`,
                btn("view","食材详情",i.code)+(has("food_nutrition")&&i.enabled?btn(revise?"send-nutrition":"revise",revise?"提交修订":"申请修订",i.code,"primary"):""),{i,profile});
        }
        function proposal(){
            drawer("申请新增食材",`<div class="rp-note">${esc(school.title)} · 提交后先由其他人员核对营养来源，再由管理员确认入库。若已有同名食材，请联系管理员核对下发范围。</div>
                <div class="rp-fields">${field("食材名称 *",input("title","","填写标准名称","text",120)+'<small class="fl-duplicate"></small>')}
                ${field("库存单位 *",select("unit",data.units,data.units.find(u=>["Kg","千克","公斤"].includes(u))))}
                ${field("标准分类 *",optionsForGroup(),true)}${field("别名（每行一个）",area("aliases","",500),true)}
                ${detailFields({})}${field("申请原因 *",area("reason"),true)}</div>`,btn("close","取消")+btn("apply","提交申请","","primary"));
        }
        function review(r){
            const d=r.payload,fill=r.operation==="新增食材"&&r.actions.includes("审核通过");
            const facts=[d.group,d.unit,d.aliases,d.details?.spec,d.details?.storage,d.details?.shelf_days?d.details.shelf_days+" 天":"",d.details?.allergens?"过敏原 "+d.details.allergens:""].filter(Boolean);
            drawer(r.operation+" · "+r.title,`<div class="rp-row">${tag(r.state)} ${esc(r.id)}</div>
                <h4>申请说明</h4>${esc(d.reason)}${small(facts.join(" · "))}
                ${fill||d.values?`<h4>营养指标 · 每 100 克可食部</h4>
                ${fill?'<div class="rp-note">按可核实资料填写带星号的四项和来源。未知指标请留空。</div>':""}
                <div class="rp-fields">${numFields(d.values,[],!fill)}</div><h4>来源依据</h4>
                ${fill?area("source","",500):`<div class="fl-source">${esc(d.source)}</div>`}`:""}
                <h4>办理记录</h4>${r.history.map(h=>`<p>${esc(h.action)}　${esc(h.by)}　${esc(h.at)}${small(h.note)}</p>`).join("")}
                ${r.actions.length?field("办理意见（驳回或退回时必填）",area("note")):""}`,
                r.actions.map(a=>btn("decide",a,a,["审核通过","确认入库"].includes(a)?"primary":"")).join(""),{r,fill});
        }
        async function post(method,payload,done,extra={}){
            const co=school.id;
            await api(method,{data:JSON.stringify({company:co,...payload}),...extra});
            if(method.startsWith("proposals.")){tab="requests";reset();}
            close();toast(done);await load(co);
        }
        root.addEventListener("input",e=>{
            const t=e.target;
            if(t.name==="q"){q=t.value;p=0;grid();}
            if(t.name==="title"&&$(".fl-duplicate"))$(".fl-duplicate").textContent=duplicates(data.foods,t.value)?"已有相同名称或别名，请先查找现有食材。":"";
        });
        root.addEventListener("change",e=>{
            const t=e.target;
            if(t.name==="company"){reset();expanded.clear();return load(t.value);}
            if(t.name==="status"){status=t.value;p=0;return grid();}
            if(t.name==="region")return showTargets(false);
            if(t.hasAttribute("data-all")||t.dataset.check){
                for(const box of t.hasAttribute("data-all")?root.querySelectorAll("[data-check]"):[t]){
                    if(t.checked)selected.add(box.dataset.check);else selected.delete(box.dataset.check);
                }
                const old=$(".rp-scroll").scrollTop;
                grid();$(".rp-scroll").scrollTop=old;
            }
        });
        root.addEventListener("click",async e=>{
            const b=e.target.closest("[data-act]");
            if(!b||busy)return;
            const {act,id}=b.dataset,i=foods?.get(id);
            busy=true;
            if($(".rp-feedback"))$(".rp-feedback").hidden=true;
            try{
                switch(act){
                    case "refresh":return await load(school?.id);
                    case "tab":
                        reset();tab=id;
                        if(!local&&frappe.get_route()[1]!==id&&(frappe.get_route()[1]||id)){
                            frappe.route_options={food_company:school.id};
                            return frappe.set_route(["regional-foods",...(id?[id]:[])]);
                        }
                        return render();
                    case "pricing":return frappe.set_route("regional-pricing");
                    case "metric":reset();tab=id==="待办理"?"requests":id==="待补充"?"nutrition":"";status=id;return render();
                    case "reset":reset();return render();
                    case "close":return close();
                    case "prev":p--;return grid();
                    case "next":p++;return grid();
                    case "toggle":if(expanded.has(id))expanded.delete(id);else expanded.add(id);return tree();
                    case "group":group=id;p=0;tree();return grid();
                    case "clear":selected.clear();return grid();
                    case "move":return assignment(true);
                    case "assign":return assignment(false);
                    case "all-schools":return showTargets(true);
                    case "no-schools":return showTargets(false);
                    case "preview":{
                        const {move,codes}=active;
                        const companies=move?[school.id]:Array.from(root.querySelectorAll("[data-co]:checked"),x=>x.dataset.co);
                        if(!companies.length)return warn("请至少勾选一所学校。");
                        const params={companies,codes,action:move?"分类":val("action"),folder:val("folder")};
                        const request={data:JSON.stringify(params)};
                        const version=modalId;
                        const preview=await api("library.batch",request);
                        if(version!==modalId||!$("dialog[open]"))return;
                        if(!preview.count)return warn("当前设置已一致，无需变更。");
                        const action=move?"调整分类":params.action;
                        if(!window.confirm(`将在 ${companies.length} 所学校对 ${codes.length} 种食材执行「${action}」，实际变更 ${preview.count} 条。确认继续？`))return;
                        await api("library.batch",{...request,token:preview.token});
                        close();toast("已更新 "+preview.count+" 条分校设置");return await load(school.id);
                    }
                    case "portal":{
                        const enabled=!data.portal.enabled;
                        if(!window.confirm(`${enabled?"开放":"关闭"} ${school.title} 的本校食材库和新品申请入口？适用岗位为园务负责人、保健与食品安全员和采购经办员。`))return;
                        await api("library.portal",{company:school.id,enabled:+enabled,stamp:data.portal.version});
                        return await load(school.id);
                    }
                    case "folder":return editFolder(folders.get(id));
                    case "add-folder":return editFolder();
                    case "folder-all":case "folder-none":
                        root.querySelectorAll("[data-extra]").forEach(box=>box.checked=act==="folder-all");return;
                    case "save-folder":case "remove-folder":{
                        const f=active.f,remove=act==="remove-folder";
                        if(remove&&!window.confirm("确认删除未使用的分类 "+f.title+"？"))return;
                        group="";
                        expanded.add(val("parent"));
                        const additional=Array.from(root.querySelectorAll("[data-extra]:checked"),x=>x.dataset.extra);
                        if(additional.length&&!window.confirm("将在包含本校的 "+(additional.length+1)+" 所学校新增同一分类，确认继续？"))return;
                        return await post("library.save_folder",{additional,id:f?.id,version:f?.version||"",title:val("title"),
                            parent:val("parent"),sort:val("sort"),disabled:val("disabled")==="停用",remove},"分类已更新");
                    }
                    case "view":return view(i);
                    case "shared":case "edit":return edit(i,act==="shared");
                    case "native":close();return frappe.set_route("Form","Item",id);
                    case "save":{
                        const {i,shared}=active;
                        if(shared&&!window.confirm("共享档案会影响所有引用学校，确认保存？"))return;
                        return await post("library.save_food",{code:i.code,shared,version:shared?i.base_version:i.version,master_version:i.master_version,
                            title:val("title"),image:val("image"),aliases:val("aliases"),group:val("standard"),policy:val("policy"),details:details()},"食材资料已保存");
                    }
                    case "nutrition":{
                        const version=modalId;
                        const profile=await api("library.nutrition",{company:school.id,code:id,local:+local},true);
                        if(version===modalId)nutrition(i,profile);
                        break;
                    }
                    case "revise":return nutrition(i,active.profile,true);
                    case "send-nutrition":
                        return await post("proposals.request",{operation:"营养修订",code:id,reason:val("reason"),previous:active.profile.profile,...composition()},"修订已提交");
                    case "new":return proposal();
                    case "apply":
                        if(duplicates(data.foods,val("title")))return warn("已有相同名称或别名，请核对后再申请。");
                        return await post("proposals.request",{operation:"新增食材",title:val("title"),aliases:val("aliases"),reason:val("reason"),
                            group:val("standard"),unit:val("unit"),details:details()},"新品申请已提交",{local:+local});
                    case "request":return review(data.proposals.find(r=>r.id===id));
                    case "decide":{
                        const {r,fill}=active;
                        if(id==="确认入库"&&!window.confirm(r.operation==="新增食材"?"将新建食材及营养档案，先仅对申请学校启用。确认入库？":"将发布新的共享营养版本，影响后续使用该食材的学校。确认入库？"))return;
                        return await post("proposals.decide",{id:r.id,action:id,version:r.version,note:val("note"),...(fill?composition():{})},"申请已处理",{local:+local});
                    }
                }
            }catch(error){warn(errorText(error));}
            finally{busy=false;}
        });
        const co=frappe.route_options?.food_company||"";
        if(co)delete frappe.route_options.food_company;
        return load(co);
    }
    window.tjyFoodLibrary={mount};
})();
