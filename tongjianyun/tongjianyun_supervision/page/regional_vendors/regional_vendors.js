(() => {
    "use strict";
    const route="regional-vendors";
    const tabs={"":"供应商档案",schools:"合作学校管理",certificates:"供应商资质"};
    const stages=["合作中","已暂停","已终止"];
    function indexData(data){
        const schools=new Map(data.schools.map(s=>[s.id,s]));
        const sites=new Map(data.sites.map(s=>[s.id,s]));
        const byId=new Map(data.rows.map(r=>[r.id,r]));
        const certs=new Map();
        for(const c of data.certificates){
            if(!certs.has(c.vendor))certs.set(c.vendor,[]);
            certs.get(c.vendor).push(c);
        }
        return {schools,sites,byId,certs};
    }
    function project(data,index,tab,filters){
        const {area,company,q,category,state}=filters;
        const match=co=> (!area||index.schools.get(co)?.area===area)&&(!company||co===company);
        const text=q.trim().toLowerCase();
        const list=[];
        for(const row of data.rows){
            const links=row.schools.filter(s=>match(s.company));
            if((company||area)&&!links.length)continue;
            if(category&&!(row.categories||"").includes(category))continue;
            const certs=(index.certs.get(row.id)||[]).filter(c=>match(c.company));
            function include(link,cert){
                const find=[row.title,row.id,row.code,row.categories,row.group,cert?.kind,cert?.number,cert?.issuer,
                    index.schools.get(link?.company||cert?.company)?.title];
                if(text&&!find.some(t=>String(t||"").toLowerCase().includes(text)))return;
                const status=cert?.state||link?.status||(row.disabled?"已停用":links.length?"已关联":"未关联");
                list.push({row,link,cert,status,links,certs});
            }
            if(tab==="schools")links.forEach(s=>include(s));
            else if(tab==="certificates")certs.forEach(c=>include(null,c));
            else include();
        }
        const options=tab==="certificates"?["有效","即将到期","已过期","未生效","草稿","待核对"]:
            tab==="schools"?["合作中","已暂停","已终止","已到期","未开始","已关联"]:["已关联","未关联","已停用"];
        const counts=Object.fromEntries(options.map(k=>[k,list.filter(r=>r.status===k).length]));
        return {options,counts,total:list.length,rows:list.filter(x=>!state||x.status===state)};
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={indexData,project};
    if(typeof frappe==="undefined")return;
    const esc=value=>frappe.utils.escape_html(String(value??""));
    const sub=value=>`<small>${esc(value||"—")}</small>`;
    const empty=value=>`<div class="vr-empty">${esc(value)}</div>`;
    const btn=(op,label,id="",type="",disabled=false)=>`<button type="button" data-vr="${op}" data-id="${esc(id)}" class="${type}" ${disabled?"disabled":""}>${esc(label)}</button>`;
    const badge=value=>{
        const tone=["已过期","已停用","已终止","已到期"].includes(value)?"bad":["有效","合作中","已关联"].includes(value)?"good":"wait";
        return `<span class="vr-tag ${tone}">${esc(value)}</span>`;
    };
    const opt=(id,label,current)=>`<option value="${esc(id)}" ${id===current?"selected":""}>${esc(label)}</option>`;
    const pairs=arr=>arr.map(v=>[v,v]);
    const select=(key,title,choices,current,required=false)=>`<select aria-label="${esc(title)}" name="${key}" ${required?"required":""}>
        ${opt("",title,current)}${choices.map(([id,label])=>opt(id,label,current)).join("")}</select>`;
    const field=(label,key,value="",required=false,type="text",max=120)=>`<label>${label}${required?" *":""}<input name="${key}" type="${type}" maxlength="${max}" value="${esc(value)}" ${required?"required":""}></label>`;
    const summary=entries=>`<dl>${entries.map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${esc(v||"—")}</dd></div>`).join("")}</dl>`;
    const fresh=()=>({area:"",company:"",category:"",state:"",q:""});
    async function call(method,args={},write=false){
        const res=await frappe.call({method:"tongjianyun.tongjianyun_supervision."+method,args,type:write?"POST":"GET"});
        if(res.exc||res.message==null)throw new Error("请求未完成");
        return res.message;
    }
    function read(file){
        return new Promise((resolve,reject)=>{
            const reader=new FileReader();
            reader.onload=()=>resolve(reader.result.split(",")[1]);
            reader.onerror=reject;
            reader.readAsDataURL(file);
        });
    }
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"供应商监管",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-vr";page.main.empty().append(root);
        const $=q=>root.querySelector(q);
        let data,index,filters=fresh(),tab="",part="",start=0,size=20,visible=[],doc,seq=0,revision=0,busy=false;
        const certAccess=()=>data.schools.some(s=>s.cert);
        const schoolName=co=>index.schools.get(co)?.title||co;
        const siteName=id=>index.sites.get(id)?.title||id;
        const listSchools=rows=>rows.map(s=>[s.id,s.title]);
        function close(){
            revision++;doc=null;
            const dialog=$("dialog");
            if(dialog){dialog.close();dialog.replaceChildren();}
        }
        function clear(){seq++;close();root.parentNode?.querySelector(".tjy-rates")?.remove();root.style.display="";data=null;index=null;visible=[];root.replaceChildren();}
        function controls(){
            const areas=[...new Set(data.schools.map(s=>s.area).filter(Boolean))];
            const categories=[...new Set(data.rows.flatMap(r=>(r.categories||"").split(/[、，,]/).map(k=>k.trim()).filter(Boolean)))];
            if(!areas.includes(filters.area))filters.area="";
            if(!index.schools.has(filters.company))filters.company="";
            if(!categories.includes(filters.category))filters.category="";
            if(!certAccess()&&tab==="certificates")tab="";
            page.set_title?.(tabs[tab]);
            root.innerHTML=`<header><nav>${Object.entries(tabs).filter(([k])=>k!=="certificates"||certAccess()).map(([k,t])=>btn("tab",t,k,tab===k?"active":"")).join("")}</nav>
                <div>${data.schools.some(s=>s.rates)?btn("rates","供应商供货价"):""}${btn("reload","刷新")}${data.create?btn("new","＋ 新增供应商","","primary"):""}</div></header>
                <div class="vr-metrics"></div>
                <div class="vr-search">
                    <input name="q" type="search" value="${esc(filters.q)}" aria-label="搜索" placeholder="${tab==="certificates"?"供应商、证照类型或编号":"供应商名称、编号或信用代码"}">
                    ${areas.length?select("area","全部区划",pairs(areas),filters.area):""}
                    ${select("company","全部学校",listSchools(data.schools.filter(s=>!filters.area||s.area===filters.area)),filters.company)}
                    ${categories.length?select("category","全部供应类别",pairs(categories),filters.category):""}
                    ${btn("reset","重置","","link")}</div>
                <div class="vr-grid"></div><footer></footer><dialog aria-label="供应商详情"></dialog>`;
            $("dialog").oncancel=e=>{if(busy)e.preventDefault();else{revision++;doc=null;}};
            render();
        }
        function render(){
            const result=project(data,index,tab,filters);
            $(".vr-metrics").innerHTML=[["",result.total],...Object.entries(result.counts)].map(([k,n])=>
                `<button type="button" class="${filters.state===k?"active":""}" data-vr="state" data-id="${esc(k)}">${esc(k||"全部")}<strong>${n}</strong></button>`).join("");
            const count=result.rows.length;
            if(start>=count)start=0;
            visible=result.rows.slice(start,start+size);
            const heads=tab==="certificates"?["供应商","学校 / 食堂","资质 / 编号","发证单位","有效期","状态"]:
                tab==="schools"?["供应商","学校","行政区划","供应类别","企业状态","合作状态"]:
                ["供应商 / 档案编号","信用代码","类型 / 分组","供应类别","可见学校","状态"];
            const table=visible.map(({row:r,link:l,cert:c,status},i)=>{
                const main=btn("view",r.title,i,"link")+sub(r.id);
                const cells=c?[main,esc(schoolName(c.company))+sub(siteName(c.site)),esc(c.kind)+sub(c.number),esc(c.issuer),esc(c.start)+sub("至 "+c.end),badge(status)]:
                    l?[main,esc(schoolName(l.company)),esc(index.schools.get(l.company).area||"—"),esc(r.categories||"—"),badge(r.disabled?"已停用":"已启用"),badge(status)]:
                    [main,esc(r.code||"—"),esc(data.types[r.kind]||r.kind)+sub(r.group),esc(r.categories||"—"),esc(visible[i].links.map(s=>schoolName(s.company)).join("、")||"—"),badge(status)];
                return `<tr data-row="${i}">${[...cells,btn("view","详情",i,"link")].map(cell=>`<td>${cell}</td>`).join("")}</tr>`;
            }).join("");
            $(".vr-grid").innerHTML=count?`<table><thead><tr>${[...heads,"操作"].map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${table}</tbody></table>`:
                empty(data.rows.length?"当前筛选条件下没有记录":"暂无可见的供应商档案");
            $("footer").innerHTML=`<span>共 ${count} ${!tab?"家":"条"} · ${tab==="certificates"?"30 天内到期提醒，原件单独授权":tab==="schools"?"已关联表示已有学校关系，尚未登记合作期限与范围":"仅显示授权范围，合作学校按校维护"}</span>
                <div>${select("size","每页条数",[10,20,50,100].map(n=>[n,"每页 "+n+" 条"]),size)}
                ${btn("page","上一页",-1,"",start===0)} ${start/size+1} / ${Math.max(1,Math.ceil(count/size))} ${btn("page","下一页",1,"",start+size>=count)}</div>`;
        }
        async function load(){
            const request=++seq;
            root.innerHTML=empty("正在核对供应商及学校范围…");
            try{
                const result=await call("vendor_registry.listing");
                if(request!==seq||!root.isConnected)return;
                data=result;index=indexData(data);controls();
            }catch{
                if(request===seq)root.innerHTML=empty("无法读取供应商档案，请核对学校授权。")+btn("reload","重新加载");
            }
        }
        function drawer(title,content,actions=""){
            const d=$("dialog");
            d.innerHTML=`<header><b>${esc(title)}</b>${btn("close","关闭")}</header><div class="vr-pane"><div role="alert"></div>${content}</div>
                ${actions?"<footer>"+actions+"</footer>":""}`;
            if(!d.open)d.showModal();
        }
        function show(message){
            const error=$("dialog[open] [role=alert]");
            if(error){error.textContent=message;$(".vr-pane").scrollTop=0;}
            else frappe.show_alert({message:esc(message),indicator:"orange"});
        }
        function details(){
            const r=doc;
            const options={"":"基本资料",schools:"合作学校",certificates:"资质证照",logs:"操作记录"};
            if(r.cooperation.some(a=>index.schools.get(a.company)?.rates))options.prices="供货价格";
            const hasCert=r.cooperation.some(a=>index.schools.get(a.company)?.cert);
            if(!hasCert&&part==="certificates")part="";
            const nav=`<nav>${Object.entries(options).filter(([k])=>k!=="certificates"||hasCert).map(([k,t])=>btn("part",t,k,part===k?"active":"")).join("")}</nav>`;
            let html="",actions="";
            if(part==="prices"){
                html=empty("正在读取供货价…");actions=btn("rates","打开供货价管理",r.id,"primary");
            }else if(part==="schools"){
                html=r.cooperation.map((a,i)=>`<article><header><b>${esc(a.school)}</b>${badge(a.status)}
                    ${a.editable?btn("update",a.stage?"编辑合作":"登记合作",i,"link"):""}</header>
                    ${summary([["合作食堂",a.invalid?"食堂归属待核对":a.sites.map(siteName).join("、")||"未指定"],["合同编号",a.contract],
                    ["供货范围",a.scope],["合作期限",(a.start||"未定")+" 至 "+(a.end||"未定")]])}</article>`).join("")||empty("暂无合作学校");
                if(linkable().length)actions=btn("link","关联学校","","primary");
            }else if(part==="certificates"){
                html=r.certificates.map((c,i)=>`<article><header><b>${esc(c.kind)}</b>${badge(c.state)}</header>
                    ${sub(schoolName(c.company)+" · "+siteName(c.site))}
                    ${summary([["证照编号",c.number],["发证单位",c.issuer],["有效期",c.start+" 至 "+c.end]])}
                    ${c.original?btn("original","下载原件",i):""} ${c.editable?btn("change-cert","编辑草稿",i):""}</article>`).join("")||empty("暂无可见的供应商资质");
                if(certSchools().length)actions=btn("cert","登记证照","","primary");
            }else if(part==="logs"){
                html=r.logs.map(l=>`<article><b>${esc(l.event_type)}</b> · ${esc(schoolName(l.company))}${sub([l.creation.slice(0,16),l.operator,l.summary].filter(Boolean).join(" · "))}</article>`).join("")||empty("暂无本模块操作记录");
            }else{
                html=summary([["统一社会信用代码",r.code],["法人 / 负责人",r.profile.legal_person],["经营类型",data.types[r.kind]],["供应商分组",r.group],
                    ["联系人",r.profile.contact_name],["联系电话",r.profile.phone],["供应类别",r.categories],["经营地址",r.profile.address]])+
                    (r.editable?sub("企业资料由所有关联学校共用。各校的合同和供货范围请在合作学校中维护。"):sub("当前账号只可查看企业公共资料。学校合作信息依各校授权维护。"));
                if(r.editable)actions=btn("edit","编辑企业资料","","primary");
            }
            drawer(r.title,`<div class="vr-banner">${esc(r.id)}　${badge(r.disabled?"已停用":"已启用")}</div>${nav}${html}`,actions);
        }
        async function pricesForVendor(){
            const current=doc,id=revision;
            const box=document.createElement("section");
            $(".vr-pane").lastElementChild.replaceWith(box);
            try{
                const result=await call("supply_rates.listing");
                if(!box.isConnected||id!==revision||current!==doc)return;
                const rows=result.rows.filter(r=>r.vendor===doc.id);
                box.innerHTML=rows.map(r=>`<article><header><b>${esc(r.title)}</b>${badge(r.status)}</header>
                    ${sub(schoolName(r.company)+" · "+r.start+" 至 "+r.end)}
                    ${esc(r.currency+" "+r.rate+" / "+r.unit)} · 未税</article>`).join("")||empty("暂无可见的供货价格");
            }catch{box.innerHTML=empty("供货价加载失败，请刷新并核对权限。");}
        }
        async function open(id,section,focus){
            const request=++revision;
            part=section;drawer("供应商档案",empty("正在读取详情…"));
            try{
                const result=await call("vendor_registry.detail",{vendor:id});
                if(request!==revision||!$("dialog")?.open)return;
                doc=result;
                if(focus&&section==="schools")doc.cooperation.sort((a,b)=>Number(b.company===focus)-Number(a.company===focus));
                if(focus&&section==="certificates")doc.certificates.sort((a,b)=>Number(b.id===focus)-Number(a.id===focus));
                details();
            }catch{if(request===revision)drawer("供应商档案",empty("无法查看此供应商，请刷新并核对授权。"));}
        }
        function linkable(){
            return doc.editable&&!doc.disabled?data.schools.filter(s=>s.add&&!doc.schools.some(x=>x.company===s.id)):[];
        }
        function certSchools(){return data.schools.filter(s=>s.register&&doc.schools.some(x=>x.company===s.id));}
        function companyFields(r){
            const p=r?.profile||{};
            return `<h4>企业公共资料</h4><div class="vr-fields">
                ${field("供应商名称","title",r?.title,true)}${field("统一社会信用代码","credit_code",p.credit_code,false,"text",18)}
                <label>供应商类型 *${select("kind","请选择类型",Object.entries(data.types),r?.kind||"Company",true)}</label>
                <label>供应商分组${select("group","暂不分组",pairs(data.groups),r?.group)}</label>
                ${field("法人 / 负责人","legal_person",p.legal_person)}${field("业务联系人","contact_name",p.contact_name)}
                ${field("联系电话","phone",p.phone,false,"tel",36)}${field("供应类别（用顿号分隔）","categories",p.categories,false,"text",300)}
                ${field("经营地址","address",p.address,false,"text",300)}</div>`;
        }
        function agreement(a,candidates){
            const co=a?.company||candidates.find(s=>s.id===filters.company)?.id||(candidates.length===1?candidates[0].id:"");
            return `<h4>合作学校</h4><div class="vr-fields">
                <label>学校 *${select("company","请选择学校",listSchools(candidates),co,true)}</label>
                <label>合作状态 *${select("stage","请选择状态",pairs(stages),a?.stage||"合作中",true)}</label>
                ${field("合同编号","contract",a?.contract)}${field("供货范围","scope",a?.scope,false,"text",400)}
                ${field("合作开始","start",a?.start,false,"date")}${field("合作截止","end",a?.end,false,"date")}</div>
                <h4>合作食堂（可多选）</h4><div class="vr-sites"></div>
                ${sub("合作状态影响自动取价和已准入供应商的交易。暂停、清退或列入黑名单请在准入管理中办理。")}`;
        }
        function certForm(c){
            const choices=certSchools().filter(s=>!c||c.company===s.id);
            const co=c?.company||choices.find(s=>s.id===filters.company)?.id||(choices.length===1?choices[0].id:"");
            return `<div class="vr-fields"><label>所属学校 *${select("company","请选择学校",listSchools(choices),co,true)}</label>
                <label>食堂 *<span class="vr-sites"></span></label>
                ${field("证照名称","kind",c?.kind,true)}${field("证照编号","number",c?.number,true)}
                ${field("发证单位","issuer",c?.issuer,true)}
                <label>私有原件<input name="file" type="file" accept=".pdf,.jpg,.jpeg,.png"></label>
                ${field("生效日期","start",c?.start,true,"date")}${field("到期日期","end",c?.end,true,"date")}</div>
                ${sub((c?.original?"已附原件，留空保留。":"")+"支持 3 MB 以内的 PDF、JPG、PNG。提交后同步学校证照台账，仅草稿可修改。")}`;
        }
        function form(op,i){
            const create=op==="new",edit=op==="edit",proof=["cert","change-cert"].includes(op);
            const a=op==="update"?doc.cooperation[i]:null,c=op==="change-cert"?doc.certificates[i]:null;
            const choices=create?data.schools.filter(s=>s.add):a?[index.schools.get(a.company)]:op==="link"?linkable():[];
            const hint=op==="link"?(doc.restricted?"保存后将把该校加入供应商允许交易的学校范围。":"该档案未限制交易学校，本次仅登记合作关系。"):
                edit?"本次修改会同步到所有关联学校，档案编号保持不变。":create?"已有同名企业时请关联学校，避免重复建档。":"";
            const title=create?"新增供应商":edit?"编辑企业资料":proof?"登记供应商资质":a?"维护合作信息":"关联学校";
            drawer(title,`<form id="vr-editor">${!create?"<b>"+esc(doc.title)+"</b>":""}${hint?sub(hint):""}
                ${(edit||create?companyFields(edit?doc:null):"")+(proof?certForm(c):edit?"":agreement(a,choices))}</form>`,
                btn(create?"close":"back",create?"取消":"返回")+(proof?btn("save","保存草稿","draft"):"")+btn("save",proof?"提交证照":op==="link"?"确认关联":"保存",proof?"submit":"save","primary"));
            const node=$("#vr-editor");
            node.onsubmit=e=>e.preventDefault();
            const school=node.elements.company;
            if(school){
                const sync=()=>{
                    const sites=data.sites.filter(s=>s.company===school.value&&!s.disabled&&(!c||s.id===c.site));
                    $(".vr-sites").innerHTML=proof?select("site","请选择食堂",listSchools(sites),c?.site||(sites.length===1?sites[0].id:""),true):
                        sites.map(s=>`<label><input type="checkbox" name="sites" value="${esc(s.id)}" ${a?.sites.includes(s.id)?"checked":""}> ${esc(s.title)}</label>`).join("")||sub("请选择有启用食堂的学校，可暂不指定食堂。");
                };
                school.onchange=sync;sync();
            }
            node.save=async action=>{
                if(!node.reportValidity())return;
                const fields=new FormData(node),v=Object.fromEntries(fields);
                if(v.start&&v.end&&v.start>v.end)return show("开始日期不能晚于结束日期。");
                const vendor=doc?.id;
                let method,args;
                if(proof){
                    if(action==="submit"&&!window.confirm("提交后将进入学校正式证照台账，确认提交？"))return;
                    const file=v.file;delete v.file;
                    if(file?.size>3*1024*1024)return show("请选择 3 MB 以内的原件。");
                    if(action==="submit"&&!file?.size&&!c?.original)return show("请上传原件后提交。");
                    method="vendor_certificates.register";
                    args={vendor,data:JSON.stringify(v),cert:c?.id||"",version:c?.version||"",action,
                        attachment:file?.size?await read(file):"",kind:file?.size?file.name.split(".").pop().toLowerCase().replace("jpeg","jpg"):""};
                }else{
                    const info=JSON.stringify(Object.fromEntries(["title","kind","group","legal_person","contact_name","phone","address","categories","credit_code"].map(k=>[k,v[k]])));
                    const cooperation=JSON.stringify({company:v.company,stage:v.stage,start:v.start,end:v.end,
                        contract:v.contract,scope:v.scope,sites:fields.getAll("sites")});
                    method="vendor_registry."+(create?"create":edit?"edit":"cooperate");
                    args=create?{info,cooperation}:edit?{vendor,version:doc.version,info}:
                        {vendor,version:a?.version||doc.version,cooperation,mode:op};
                }
                const request=revision;
                const saved=await call(method,args,true);
                if(request!==revision)return;
                close();frappe.show_alert({message:"已保存",indicator:"green"});
                await load();
                if($("dialog")&&root.isConnected)await open(create?saved:vendor,proof?"certificates":create||edit?"":"schools",proof?saved:v.company);
            };
        }
        async function perform(work){
            if(busy)return;
            busy=true;
            const buttons=[...root.querySelectorAll("button:not(:disabled)")];
            buttons.forEach(b=>b.disabled=true);
            try{await work();}
            catch(e){
                let message="操作未完成，请核对资料、授权或刷新后重试。";
                try{message=JSON.parse(JSON.parse(e.responseJSON._server_messages).at(-1)).message||message;}catch{}
                show(message);
            }finally{buttons.forEach(b=>b.disabled=false);busy=false;}
        }
        async function original(i){
            const c=doc.certificates[i],request=revision;
            const result=await call("vendor_certificates.original",{vendor:doc.id,cert:c.id},true);
            if(request!==revision)return;
            const url=URL.createObjectURL(new Blob([Uint8Array.from(atob(result.content),v=>v.charCodeAt(0))],{type:result.mime}));
            const a=document.createElement("a");a.href=url;a.download="供应商证照-"+c.id+"."+result.mime.split("/")[1];a.click();
            setTimeout(()=>URL.revokeObjectURL(url),3000);
        }
        root.addEventListener("input",e=>{
            if(e.target.name==="q"){filters.q=e.target.value;start=0;render();}
        });
        root.addEventListener("change",e=>{
            const el=e.target;
            if(el.closest("dialog")||!el.name)return;
            if(el.name==="size"){size=Number(el.value)||20;start=0;render();return;}
            if(el.name==="q")return;
            filters[el.name]=el.value;start=0;
            if(el.name==="area"){filters.company="";controls();}else render();
        });
        root.addEventListener("click",e=>{
            if(busy)return;
            const b=e.target.closest("[data-vr]"),row=e.target.closest("[data-row]");
            const op=b?.dataset.vr||(row?"view":""),id=b?.dataset.id??row?.dataset.row;
            if(op==="tab")return frappe.set_route([route,...(id?[id]:[])]);
            if(op==="close")return close();
            if(op==="reset"){filters=fresh();start=0;return controls();}
            if(op==="reload"){clear();return load();}
            if(op==="page"){start+=Number(id)*size;render();$(".vr-grid").scrollTop=0;return;}
            if(op==="state"){filters.state=filters.state===id?"":id;start=0;render();return;}
            if(op==="view")return open(visible[id].row.id,tab,visible[id].cert?.id||visible[id].link?.company);
            if(op==="part"){part=id;details();if(part==="prices")pricesForVendor();return;}
            if(op==="rates"){wrapper.preferredVendor=id;return frappe.set_route([route,"prices"]);}
            if(op==="back")return details();
            if(op==="save")return perform(()=>$("#vr-editor").save(id));
            if(op==="original")return perform(()=>original(+id));
            if(["new","edit","update","link","cert","change-cert"].includes(op))form(op,+id);
        });
        frappe.router?.on("change",()=>{if(!frappe.get_route().includes(route))clear();});
        wrapper.refreshVendors=()=>{
            const path=frappe.get_route(),key=path[path.indexOf(route)+1];
            if(key==="admission"||key==="blacklist"){
                clear();const id=seq;
                page.set_title?.(key==="blacklist"?"供应商黑名单":"供应商准入管理");
                root.style.display="none";
                const host=document.createElement("section");host.className="tjy-rates";root.after(host);
                return frappe.require(["/assets/tongjianyun/js/admissions.js?v=20261218.1.js","/assets/tongjianyun/css/supply_rates.css?v=20261218.1.css"]).then(()=>{
                    if(id===seq)return window.tjyAdmissions.mount(host,"region","",key==="blacklist");
                });
            }
            if(key==="prices"){
                clear();const id=seq;
                page.set_title?.("供应商供货价");
                const vendor=wrapper.preferredVendor||"";wrapper.preferredVendor="";
                root.style.display="none";
                const host=document.createElement("section");host.className="tjy-rates";root.after(host);
                return frappe.require(["/assets/tongjianyun/js/supply_rates.js?v=20261218.1.js","/assets/tongjianyun/css/supply_rates.css?v=20261218.1.css"]).then(()=>{
                    if(id===seq)return window.tjyRates.mount(host,"region",vendor);
                });
            }
            tab=Object.hasOwn(tabs,key)?key:"";start=0;filters.state="";
            clear();return load();
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshVendors();
})();
