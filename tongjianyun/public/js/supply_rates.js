(() => {
    "use strict";
    const stages=["生效中","待审核","待生效","已过期","已替换","已驳回","已撤回"];
    const current=(r,day)=>!day||(["生效中","待生效","已过期","已替换"].includes(r.status)&&r.start<=day&&day<=r.end&&(!r.cutoff||r.cutoff>day));
    const delta=(a,b)=>Number(b)>0&&Number(a)>0?100*(Number(a)-Number(b))/Number(b):null;
    function filter(rows,s){
        const k=s.q.trim().toLowerCase();
        return rows.filter(r=>(!s.company||s.company===r.company)&&(!s.vendor||s.vendor===r.vendor)&&current(r,s.day)
            &&(!k||[r.code,r.title,r.batch,r.vendorName,r.school].some(v=>v?.toLowerCase().includes(k))));
    }
    const dateAfter=day=>new Date(Date.parse(day+"T00:00:00Z")+86400000).toISOString().slice(0,10);
    function adjust(price,step,mode){
        const result=mode==="percent"?Number(price)*(1+Number(step)/100):Number(price)+Number(step);
        if(!Number.isFinite(result)||result<0.000001||result>1000000)throw new Error("调整后价格应大于 0 且不超过 100 万。");
        return String(Number(result.toFixed(6)));
    }
    function makeLines(rows){
        const codes=new Set();
        return rows.map(r=>{
            if(codes.has(r.code))throw new Error("同一食材只能选择一个版本。");
            codes.add(r.code);
            return {code:r.code,title:r.title,unit:r.unit,rate:String(r.rate)};
        });
    }
    function history(row,rows){
        return rows.filter(r=>r.company===row.company&&r.vendor===row.vendor&&r.code===row.code&&r.unit===row.unit&&r.currency===row.currency)
            .sort((a,b)=>b.start.localeCompare(a.start)||b.submitted.localeCompare(a.submitted));
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={current,filter,delta,adjust,dateAfter,history,makeLines};
    if(typeof window==="undefined")return;
    const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
    const number=v=>v==null?"—":Number(v).toLocaleString("zh-CN",{maximumFractionDigits:6});
    const percent=v=>v==null?"—":(v>0?"+":"")+v.toFixed(1)+"%";
    const small=s=>`<small>${esc(s||"—")}</small>`;
    const blank=s=>`<div class="sp-empty">${esc(s)}</div>`;
    const btn=(op,text,id="",style="",disabled=false)=>`<button type="button" data-sp="${op}" data-id="${esc(id)}" class="${style}" ${disabled?"disabled":""}>${esc(text)}</button>`;
    const select=(name,title,items,value,empty=true)=>`<select aria-label="${esc(title)}" name="${name}">
        ${empty?`<option value="">${esc(title)}</option>`:""}${items.map(r=>`<option value="${esc(r.id)}" ${r.id===value?"selected":""}>${esc(r.title)}</option>`).join("")}</select>`;
    const pairs=arr=>arr.map(id=>({id,title:id}));
    const pill=s=>`<span class="sp-tag ${s==="生效中"?"good":s==="待审核"?"wait":""}">${esc(s)}</span>`;
    const table=(heads,rows)=>`<table><thead><tr>${heads.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map(cells=>
        `<tr>${cells.map(v=>`<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    const dayInput=(name,title,value)=>`<label>${title}<input type="date" name="${name}" value="${esc(value)}"></label>`;
    const range=r=>r.start+" 至 "+r.end;
    const compare=(a,b)=>`<b>${number(b)}</b>${small(percent(delta(a,b)))}`;
    function download(base64,name){
        const data=Uint8Array.from(atob(base64),ch=>ch.charCodeAt(0));
        const url=URL.createObjectURL(new Blob([data],{type:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}));
        const a=document.createElement("a");a.href=url;a.download=name+".xlsx";a.click();
        setTimeout(()=>URL.revokeObjectURL(url),4000);
    }
    async function rpc(method,args,post=false){
        const params=new URLSearchParams(args);
        const res=await fetch("/api/method/tongjianyun.tongjianyun_supervision."+method+(post?"":"?"+params),{
            method:post?"POST":"GET",credentials:"same-origin",cache:"no-store",
            ...(post?{headers:{"X-Frappe-CSRF-Token":frappe.csrf_token},body:params}:{})});
        const r=await res.json();
        if(!res.ok||r.exc||r.message==null){
            let text="办理失败，请刷新并核对权限。";
            try{text=JSON.parse(JSON.parse(r._server_messages).at(-1)).message||text;}catch{}
            throw new Error(text);
        }
        return r.message;
    }
    function chart(records){
        const rows=records.filter(r=>!["待审核","已驳回","已撤回"].includes(r.status)&&(!r.cutoff||r.cutoff>r.start)).slice(0,12).reverse();
        if(!rows.length)return blank("暂无已通过的价格");
        const values=rows.map(r=>Number(r.rate)),high=Math.max(...values),low=Math.min(...values);
        const pts=rows.map((r,i)=>[rows.length===1?240:24+432*i/(rows.length-1),high===low?61:100-78*(values[i]-low)/(high-low)]);
        return `<svg viewBox="0 0 480 132" role="img" aria-label="最近十二版供货价走势"><path d="M20 22H460 M20 61H460 M20 100H460" stroke="currentColor" opacity=".12"/>
            <polyline points="${pts.map(p=>p.join(",")).join(" ")}" fill="none" stroke="#198959" stroke-width="2.6"/>
            ${pts.map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="4" fill="#198959"><title>${esc(rows[i].start+"　"+number(values[i]))}</title></circle>
            ${rows.length<=5||i===0||i===rows.length-1?`<text x="${x}" y="${y-8}" text-anchor="middle">${number(values[i])}</text>`:""}`).join("")}
            <text x="5" y="126">${esc(rows[0].start)}</text><text x="475" y="126" text-anchor="end">${esc(rows.at(-1).start)}</text></svg>`;
    }
    async function mount(root,mode,initial=""){
        const $=q=>root.querySelector(q);
        const call=(fn,values={},post=false)=>rpc("supply_rates."+fn,{mode,...values,...(mode==="portal"?{vendor:initial}:{})},post);
        const reset=()=>({company:"",vendor:mode==="portal"?initial:"",q:"",state:"",day:""});
        let s={...reset(),vendor:initial},data,schools,vendors,rows=[],pageRows=[],offset=0,busy=false,rev=0;
        const checked=new Set(),size=25;
        const selected=()=>rows.filter(r=>checked.has(r.id));
        const error=msg=>{
            const target=$("dialog[open] .sp-error")||$(".sp-notice");
            if(target){target.textContent=msg;target.hidden=false;target.scrollIntoView({block:"nearest"});}
        };
        function close(){rev++;const d=$("dialog");if(d){d.close();d.replaceChildren();}}
        async function run(fn){
            if(busy)return;
            busy=true;root.setAttribute("aria-busy","true");
            const d=$("dialog[open]");
            if(d)d.inert=true;
            try{await fn();}catch(e){error(e.message||"请检查输入并重试。");}
            finally{root.removeAttribute("aria-busy");if(d)d.inert=false;busy=false;}
        }
        function drawer(title,content,actions=""){
            ++rev;
            const d=$("dialog");
            d.innerHTML=`<header><b>${esc(title)}</b>${btn("close","关闭")}</header><div class="sp-body"><div class="sp-error" role="alert" hidden></div>${content}</div>
                ${actions?`<footer>${actions}</footer>`:""}`;
            if(!d.open)d.showModal();
        }
        const eligible=co=>data.vendors.filter(r=>!r.disabled&&r.schools.includes(co));
        const writable=()=>data.schools.filter(c=>c.write&&eligible(c.id).length);
        function header(){
            const can=writable().length>0;
            root.innerHTML=`<header><div><b>${mode==="portal"?"我的供货价":"供货价台账"}</b>
                ${mode==="region"?btn("vendors","供应商档案","","link"):""}</div><div>
                ${btn("refresh","刷新")}${data.admin?btn("policy","学校端权限"):""}
                ${data.schools.some(c=>c.export)?btn("export","导出台账"):""}
                ${can?btn("new","＋ 新增 / 导入","","primary"):""}</div></header>
                <div class="sp-notice" role="status" hidden></div><div class="sp-tools">
                    ${select("company","全部学校",data.schools,s.company)}
                    ${mode!=="portal"?select("vendor","全部供应商",data.vendors.filter(v=>!s.company||v.schools.includes(s.company)),s.vendor):""}
                    <input name="q" type="search" aria-label="搜索食材" placeholder="食材、编码或申请批次" value="${esc(s.q)}">
                    ${dayInput("day","查有效价",s.day)}${btn("reset","重置","","link")}
                </div><nav></nav><div class="sp-actions"></div><div class="sp-scroll"></div><footer></footer><dialog aria-label="供货价办理"></dialog>`;
            $("dialog").oncancel=e=>{if(busy)e.preventDefault();else rev++;};
            render();
        }
        function toolbar(){
            const a=selected(),write=a.length&&a.every(r=>schools.get(r.company).write);
            const same=write&&a.every(r=>r.company===a[0].company&&r.vendor===a[0].vendor);
            $(".sp-actions").innerHTML=a.length?`<div><b>已选 ${a.length} 项</b>${btn("clear","清空","","link")}</div><div>
                ${same?btn("copy","复制到下一期"):""}
                ${same&&a.every(r=>["生效中","待生效"].includes(r.status)&&!r.cutoff)?btn("adjust","批量调价"):""}
                ${a.every(r=>r.review)?btn("decision","驳回","驳回")+btn("decision","审核通过","通过","primary"):""}
                ${a.every(r=>r.withdraw)?btn("decision","撤回申请","撤回"):""}</div>`:
                small("学校本位币 · 每库存单位未税价。审核通过后按生效日取价，变更保留原版。");
        }
        function render(){
            const found=filter(data.rows,s);
            rows=found.filter(r=>!s.state||r.status===s.state);
            $("nav").innerHTML=["",...stages].map(k=>btn("state",(k||"全部")+" "+(k?found.filter(r=>r.status===k).length:found.length),k,s.state===k?"active":"")).join("");
            pageRows=rows.slice(offset,offset+size);
            const showGuide=data.schools.some(c=>c.guide),showHistory=data.schools.some(c=>c.orders);
            const pick=`<input type="checkbox" name="all" aria-label="选择当前页" ${pageRows.every(r=>checked.has(r.id))?"checked":""}>`;
            $(".sp-scroll").innerHTML=pageRows.length?table([pick,"食材 / 编码","供应商 / 学校","未税供货价",...(showGuide?["指导价 / 偏差"]:[]),
                ...(showHistory?["90 天成交均价 / 偏差"]:[]),"有效期","状态","操作"],pageRows.map((r,i)=>[
                `<input type="checkbox" name="pick" value="${i}" aria-label="选择${esc(r.title)}" ${checked.has(r.id)?"checked":""}>`,
                btn("row",r.title,i,"link")+small(r.code),esc(r.vendorName)+small(r.school),
                `<b>${number(r.rate)}</b>`+small(r.currency+" / "+r.unit),...(showGuide?[compare(r.rate,r.guide)]:[]),
                ...(showHistory?[compare(r.rate,r.history)]:[]),esc(r.start)+small(r.cutoff?"至 "+r.cutoff+" 前":"至 "+r.end),
                pill(r.status)+small(r.origin),btn("row",r.review?"审核":"详情",i,"link")
            ])):blank(data.vendors.length?"暂无符合条件的供货价":"暂无已关联的供应商");
            $("footer").innerHTML=`<span>共 ${rows.length} 条</span><div>${btn("page","上一页",-1,"",offset===0)}
                ${offset/size+1} / ${Math.max(1,Math.ceil(rows.length/size))} ${btn("page","下一页",1,"",offset+size>=rows.length)}</div>`;
            toolbar();
        }
        async function load(msg=""){
            close();checked.clear();offset=0;
            root.innerHTML=blank("正在核对学校和供应商…");
            try{
                data=await call("listing");
                if(!root.isConnected)return;
                schools=new Map(data.schools.map(r=>[r.id,r]));vendors=new Map(data.vendors.map(r=>[r.id,r]));
                if(!schools.has(s.company))s.company="";
                if(!vendors.has(s.vendor))s.vendor="";
                data.rows.forEach(r=>{r.school=schools.get(r.company)?.title;r.vendorName=vendors.get(r.vendor)?.title;});
                header();
                if(msg){$(".sp-notice").textContent=msg;$(".sp-notice").hidden=false;}
            }catch{root.innerHTML=blank("无法读取供货价，请核对学校权限。")+btn("refresh","刷新");}
        }
        function detail(r){
            const list=history(r,data.rows);
            drawer(r.title,`<h3>${number(r.rate)} ${esc(r.currency+" / "+r.unit)}　${pill(r.status)}</h3>
                ${small(r.school+" · "+r.vendorName)}${small(range(r)+(r.cutoff?"　"+r.cutoff+" 起被替换":""))}
                <h4>价格核对</h4>${schools.get(r.company).guide?`<p>指导价 ${number(r.guide)}　偏差 ${percent(delta(r.rate,r.guide))} · ${esc(r.reference_date)}</p>`:""}
                ${schools.get(r.company).orders?`<p>近 90 天本校同供应商成交均价 ${number(r.history)}　偏差 ${percent(delta(r.rate,r.history))}</p>`:""}
                ${small("申请批次 "+r.batch+" · 版本 "+r.id)}${small([r.origin,r.maker,r.submitted.slice(0,16)].filter(Boolean).join(" · "))}
                ${r.reason?`<p>申请说明　${esc(r.reason)}</p>`:""}${r.reviewed?small(["办理记录",r.reviewer,r.reviewed.slice(0,16),r.note].filter(Boolean).join(" · ")):""}
                <h4>历史供货价 · 最近 12 版</h4>${chart(list)}
                ${table(["生效日期","单价","状态","变价说明"],list.map(t=>[esc(t.start),number(t.rate),pill(t.status),esc(t.reason||"—")]))}`,
                (r.review?btn("single","驳回","驳回")+btn("single","审核通过","通过","primary"):"")+
                (r.withdraw?btn("single","撤回申请","撤回"):"")+
                (schools.get(r.company).write?btn("one-copy","复制到下一期")+(["待生效","生效中"].includes(r.status)&&!r.cutoff?btn("one-adjust","调价","","primary"):""):""));
            $("dialog").selected=r;
        }
        const selection=items=>JSON.stringify(Object.fromEntries(items.map(r=>[r.id,r.version])));
        function decide(items,action){
            drawer(action+"供货价申请",`<p>共 ${items.length} 项，办理后将记录操作人和时间。${action==="通过"?"通过后按有效期自动取价。":""}</p>
                <label>办理意见${action==="驳回"?"（必填）":""}<textarea name="note" maxlength="300"></textarea></label>
                ${table(["食材 / 学校","供应商","价格","期间"],items.map(r=>[esc(r.title)+small(r.school),esc(r.vendorName),
                    number(r.rate)+small(r.currency+" / "+r.unit),esc(range(r))]))}`,btn("confirm","确认"+action,"","primary"));
            $("dialog").confirmAction=async()=>{
                await call("decide",{selection:selection(items),action,note:$('[name="note"]').value},true);
                s.state="";await load("已办理 "+items.length+" 项供货价申请。");
            };
        }
        function policy(){
            drawer("学校采购及供应商门户权限",`<p>按学校分别设置。申请权限包含查看，不含审批。供应商只能查看本企业在授权学校的价格和本人申请。</p>
                ${select("target","选择学校",data.schools,s.company||data.schools[0]?.id,false)}
                <div class="sp-local"></div>`,btn("confirm","保存权限","","primary"));
            const target=$('[name="target"]');
            const options=pairs(["关闭","查看","申请"]);
            target.onchange=()=>{
                const school=schools.get(target.value);
                $(".sp-local").innerHTML=`<label>本校采购员${select("buyer","采购员权限",options,school.buyer,false)}</label>
                    <label>本校关联供应商门户${select("portal","供应商权限",options,school.portal,false)}</label>${small("生效后请刷新学校工作台或供应商门户。")}`;
            };
            target.onchange();
            $("dialog").confirmAction=async()=>{
                await rpc("supply_access.configure",{company:target.value,version:schools.get(target.value).version,
                    buyer:$('[name="buyer"]').value,portal_mode:$('[name="portal"]').value},true);
                await load("已保存学校端权限。");
            };
        }
        async function editor(items=[],replace=false){
            const entry=items[0],fixed=!!entry,allowed=writable();
            let lines=makeLines(items);
            const first=entry?.company||allowed.find(c=>c.id===s.company)?.id||allowed[0]?.id;
            if(!allowed.some(c=>c.id===first)||entry&&!eligible(first).some(v=>v.id===entry.vendor))throw new Error("请核对合作学校和供应商状态。");
            const tomorrow=dateAfter(data.today);
            const start=!fixed?data.today:replace?[tomorrow,...items.map(r=>r.start)].sort().at(-1):
                [data.today,dateAfter(items.map(r=>r.end).sort().at(-1))].sort().at(-1);
            const last=replace?items.map(r=>r.end).sort().at(-1):"";
            if(last&&start>last)throw new Error("剩余有效期不足，请复制到下一期。");
            drawer(fixed?(replace?"调价申请":"复制到下一期"):"新增供货价",`<form class="sp-form">
                <div class="sp-pair"><label>学校${select("co","选择学校",fixed?[schools.get(first)]:allowed,first,false)}</label>
                <label>供应商<span class="sp-vendor"></span></label>
                ${dayInput("first","生效日期",start)}${dayInput("last","截止日期",last)}</div>
                <div class="sp-hint"></div>
                ${replace?small("新版本从生效日起替换原价，截止日期须覆盖原价剩余期限。"):""}
                <label>申请说明 *<input name="reason" maxlength="300" placeholder="请填写来源、合同编号或调整原因"></label>
                ${fixed?"":`<h4>选择标准食材</h4><div class="sp-picker">
                <input name="search" placeholder="搜索名称或编码" type="search"><span class="sp-catalog"></span>${btn("add","添加")}</div>
                <div class="sp-import">${btn("template","下载 Excel 模板","","link")}
                <label>导入价格表<input type="file" name="upload" accept=".xlsx"></label>${btn("preview","校验并导入")}</div>
                ${small("仅填写未税单价，空白跳过。最多 3000 行、2 MB，导入后替换当前编辑区。")}`}
                <div class="sp-adjust">${select("style","调价方式",[{id:"percent",title:"调整百分比 (%)"},{id:"value",title:"每单位增减金额"}],"percent",false)}
                <input type="number" name="change" step="any" placeholder="负数为下调">${btn("calculate","应用到全部")}</div>
                <div class="sp-lines"></div></form>`,btn("confirm","提交审核","","primary"));
            const el=$(".sp-form"),f=el.elements,revision=rev;
            el.onsubmit=e=>e.preventDefault();
            let catalog=[];
            const source=()=>({company:f.co.value,vendor:f.partner.value});
            function draw(){
                $(".sp-lines").innerHTML=lines.length?`<h4>确认未税价格 · ${lines.length} 项</h4>`+table(["食材","单位","新单价","操作"],
                    lines.map((r,i)=>[esc(r.title)+small(r.code),esc(r.unit),
                        `<input name="amount" type="number" step="0.000001" min="0.000001" max="1000000" data-line="${i}" aria-label="${esc(r.title)}单价" value="${esc(r.rate)}">`,btn("remove","移除",i,"link")])):blank("请选择食材或导入价格表");
            }
            function showCatalog(){
                if(fixed)return;
                const key=f.search.value.toLowerCase().trim();
                const choices=catalog.filter(r=>!key||[r.code,r.title].some(t=>t.toLowerCase().includes(key)));
                $(".sp-catalog").innerHTML=select("ingredient","未找到食材",choices.slice(0,150).map(i=>({id:i.code,title:i.title+" · "+i.code})),null,false);
            }
            async function sync(){
                const choices=eligible(f.co.value);
                $(".sp-vendor").innerHTML=select("partner","选择供应商",fixed?[vendors.get(entry.vendor)]:choices,entry?.vendor||s.vendor||choices[0]?.id,false);
                $(".sp-hint").textContent=schools.get(f.co.value).currency+" · 按库存单位录入未税价";
                if(fixed)return;
                catalog=await call("catalog",source());
                if(rev===revision)showCatalog();
            }
            f.co.onchange=()=>run(sync);
            if(!fixed)f.search.oninput=showCatalog;
            el.addEventListener("input",e=>{
                if(e.target.dataset.line!=null)lines[+e.target.dataset.line].rate=e.target.value;
            });
            el.onclick=e=>{
                const target=e.target.closest("[data-sp]");if(!target)return;
                e.stopPropagation();
                const {sp,id}=target.dataset;
                run(async()=>{
                    if(sp==="template")return download(await call("template",source()),"供应商供货价模板");
                    if(sp==="preview"){
                        const file=f.upload.files[0];
                        if(!file?.size||file.size>2097152)throw new Error("请选择不超过 2 MB 的 .xlsx 文件。");
                        if(lines.length&&!window.confirm("导入将替换编辑区的价格，是否继续？"))return;
                        const encoded=await new Promise((resolve,reject)=>{
                            const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(",")[1]);
                            reader.onerror=reject;reader.readAsDataURL(file);
                        });
                        lines=await call("preview",{...source(),encoded},true);
                    }
                    if(sp==="add"){
                        const item=catalog.find(r=>r.code===f.ingredient?.value);
                        if(!item)throw new Error("请先选择食材。");
                        if(lines.some(r=>r.code===item.code))throw new Error("该食材已添加。");
                        lines.push({...item,rate:""});
                    }
                    if(sp==="remove")lines.splice(Number(id),1);
                    if(sp==="calculate"){
                        if(!lines.length||!f.change.value||lines.some(r=>!Number(r.rate)))throw new Error("请先填写单价和调整数值。");
                        lines=lines.map(r=>({...r,rate:adjust(r.rate,f.change.value,f.style.value)}));
                    }
                    draw();
                });
            };
            $("dialog").confirmAction=async()=>{
                if(!lines.length||lines.some(r=>!(Number(r.rate)>0)))throw new Error("请为每行食材填写正数单价。");
                if(!f.first.value||!f.last.value||f.last.value<f.first.value||!f.reason.value.trim())throw new Error("请核对有效期和申请说明。");
                const replaces=replace?Object.fromEntries(items.filter(r=>lines.some(i=>i.code===r.code)).map(r=>[r.code,r.id])):{};
                const info={...source(),first:f.first.value,last:f.last.value,lines:JSON.stringify(lines),
                    reason:f.reason.value,replaces:JSON.stringify(replaces)};
                if(!window.confirm(`确认向 ${schools.get(info.company).title} 提交 ${vendors.get(info.vendor).title} 的 ${lines.length} 项供货价？`))return;
                const batch=await call("propose",info,true);
                s={...reset(),company:info.company,vendor:info.vendor,state:"待审核"};
                await load("已提交 "+lines.length+" 项，等待另一人审核。批次 "+batch);
            };
            await sync();draw();
        }
        const clear=()=>{checked.clear();offset=0;};
        root.addEventListener("input",e=>{
            if(e.target.name==="q"){s.q=e.target.value;clear();render();}
        });
        root.addEventListener("change",e=>{
            const t=e.target;
            if(t.closest("dialog")||busy)return;
            if(t.name==="all"||t.name==="pick"){
                for(const r of t.name==="all"?pageRows:[pageRows[+t.value]])t.checked?checked.add(r.id):checked.delete(r.id);
                render();return;
            }
            if(!["company","vendor","day"].includes(t.name))return;
            s[t.name]=t.value;
            if(t.name==="company"&&mode!=="portal")s.vendor="";
            clear();header();
        });
        root.addEventListener("click",e=>{
            const b=e.target.closest("[data-sp]");if(!b||busy)return;
            const {sp,id}=b.dataset;
            if(sp==="close")return close();
            if(sp==="vendors")return frappe.set_route("regional-vendors");
            if(sp==="reset"){clear();s=reset();return header();}
            if(sp==="refresh")return run(()=>load());
            if(sp==="state"){s.state=id;clear();return render();}
            if(sp==="page"){offset+=size*Number(id);render();$(".sp-scroll").scrollTop=0;return;}
            if(sp==="clear"){checked.clear();return render();}
            if(sp==="row")return detail(pageRows[+id]);
            if(sp==="policy")return policy();
            if(sp==="confirm")return run(()=>$("dialog").confirmAction());
            if(sp==="new")return run(()=>editor());
            if(sp==="decision"||sp==="single")return decide(sp==="single"?[$("dialog").selected]:selected(),id);
            if(["adjust","copy","one-adjust","one-copy"].includes(sp))return run(()=>editor(sp.startsWith("one-")?[$("dialog").selected]:selected(),sp.endsWith("adjust")));
            if(sp==="export")return run(async()=>{
                const list=checked.size?selected():rows;
                if(!list.length||list.length>3000||list.some(r=>!schools.get(r.company).export))throw new Error("请筛选有导出权限的学校，每次最多 3000 行。");
                download(await call("export_rates",{selection:selection(list)},true),"供应商供货价台账");
            });
        });
        await load();
    }
    window.tjyRates={mount};
})();
