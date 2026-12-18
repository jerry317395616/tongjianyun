(()=>{
    "use strict";
    const iso=d=>d.toISOString().slice(0,10);
    function range(date,mode,step=0){
        const d=new Date(date+"T00:00:00Z");
        if(mode==="month"){
            d.setUTCDate(1);d.setUTCMonth(d.getUTCMonth()+step);
            const start=iso(d);d.setUTCMonth(d.getUTCMonth()+1,0);return [start,iso(d)];
        }
        d.setUTCDate(d.getUTCDate()+(mode==="week"?step*7-(d.getUTCDay()+6)%7:step));
        const start=iso(d);
        if(mode==="week")d.setUTCDate(d.getUTCDate()+6);
        return [start,iso(d)];
    }
    function safeCell(v){
        const text=String(v??"");
        return '"'+(typeof v==="string"&&/^[\s\uFEFF]*[+=@-]/.test(text)?"'":"")+text.replaceAll('"','""')+'"';
    }
    function ranks(rows){
        return rows.filter(r=>r.rate!=null).sort((a,b)=>b.rate-a.rate||a.company.localeCompare(b.company,"zh"));
    }
    function filter(rows,company,status,q){
        const key=q.trim().toLowerCase();
        return rows.filter(r=>(!company||r.company===company||r.schools?.includes(company))
            &&(!status||r.status===status||r.stage===status||(status==="不足"&&r.low)||(status==="超标"&&r.high))
            &&(!key||[r.title,r.code,r.order,r.supplier,r.reference,r.agency,r.company,r.week,r.site].some(v=>v?.toLowerCase().includes(key))));
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={range,safeCell,ranks,filter};
    if(typeof frappe==="undefined")return;
    const esc=v=>frappe.utils.escape_html(String(v??"—"));
    const num=(n,precision=2)=>n==null?"—":Number(n).toLocaleString("zh-CN",{maximumFractionDigits:precision});
    const pct=n=>n==null?"—":num(n,1)+"%";
    const button=(action,label,id="",cls="")=>`<button type="button" data-op="${action}" data-id="${esc(id)}" class="${cls}">${esc(label)}</button>`;
    const pill=(text,tone="")=>`<span class="dr-tag ${tone}">${esc(text)}</span>`;
    const select=(name,title,pairs,v="",required=false)=>`<select aria-label="${esc(title)}" name="${name}" ${required?"required":""}>
        <option value="">${esc(title)}</option>${pairs.map(([k,t])=>`<option value="${esc(k)}" ${k===v?"selected":""}>${esc(t)}</option>`).join("")}</select>`;
    const options=list=>list.map(k=>[k,k]);
    const small=t=>`<small>${esc(t)}</small>`;
    const blank=text=>`<p class="dr-empty">${esc(text)}</p>`;
    function table(head,rows){
        return `<table><thead><tr>${head.map(t=>`<th>${esc(t)}</th>`).join("")}</tr></thead><tbody>${rows.map(row=>
            `<tr>${row.map(cell=>`<td>${cell}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    }
    async function call(method,args={},type="GET"){
        const r=await frappe.call({method:"tongjianyun.tongjianyun_supervision."+method,args,type});
        if(r.exc||r.message==null)throw r;
        return r.message;
    }
    function saveFile(content,name,type="application/octet-stream"){
        const a=document.createElement("a");
        a.href=URL.createObjectURL(new Blob([content],{type}));a.download=name;a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),3000);
    }
    const bytes=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
    function encode(file,mb){
        if(!file||!file.size||file.size>mb*1024*1024)throw new Error(`请选择 ${mb} MB 以内的非空文件`);
        return new Promise((resolve,reject)=>{
            const reader=new FileReader();
            reader.onload=()=>resolve(reader.result.split(",")[1]);
            reader.onerror=()=>reject(new Error("文件读取失败"));
            reader.readAsDataURL(file);
        });
    }
    async function mount(root,tab,tabs,local){
        const $=q=>root.querySelector(q);
        const guide=tab==="prices",nutrition=tab==="compliance",school=local?1:0;
        let data,schools,shown=[],legacy=[],ranking=[],epoch=0,revision=0,busy=false;
        const s={day:"",mode:"week",company:"",status:"",q:"",age:"",offset:0};
        const schoolName=co=>schools.get(co)?.title||co;
        const cap=40;
        const alert=t=>frappe.show_alert({message:esc(t),indicator:"orange"});
        const close=()=>{revision++;const d=$("dialog");if(d){d.close();d.replaceChildren();}};
        const form=()=>Object.fromEntries(new FormData($("dialog form")));
        function drawer(title,html){
            const d=$("dialog");revision++;
            d.innerHTML=`<header><strong>${esc(title)}</strong>${button("close","关闭")}</header><section class="dr-content">${html}</section>`;
            if(!d.open)d.showModal();
        }
        function controls(){
            const states=guide?(local?["已发布","已撤销"]:["待审核","已审核","已发布","已撤销","已撤回","已驳回"]):
                nutrition?["不足","超标","已核对","资料待补"]:["预警","关注","正常","暂无指导价","单位或币种待核对","价格待核对","指导价冲突"];
            const editor=guide&&data.areas.length;
            root.innerHTML=`<header><nav>${Object.entries(tabs).map(([k,t])=>button("tab",t,k,k===tab?"on":"")).join("")}</nav>
             <div>${button("refresh","刷新")}${editor?button("template","下载模板")+button("new","＋ 导入指导价","","primary"):
                guide?"":button("export","导出报表","","primary")}</div></header>
             <div class="dr-tools"><nav>${[["day","日"],["week","周"],["month","月"]].map(([k,v])=>button("mode",v,k,s.mode===k?"on":"")).join("")}</nav>
             ${button("step","‹",-1)}<input type="date" value="${esc(s.day)}" name="day" aria-label="选择日期">${button("step","›",1)}
             ${select("company","全部学校",data.schools.map(r=>[r.id,r.title]),s.company)}
             ${nutrition?select("age","食谱适用标准",["3","4","5","6"].map(a=>[a,a+" 周岁"]),s.age):""}
             ${select("status","全部状态",options(states),s.status)}
             <input type="search" name="q" aria-label="搜索" value="${esc(s.q)}" placeholder="${guide?"发布单位、文件或文号":nutrition?"食堂、学校或食谱号":"食材、供应商或订单号"}">
             ${button("reset","重置","","link")}</div>
             <div class="dr-help"></div><div class="dr-sum"></div><div class="dr-main"></div><dialog aria-label="业务明细"></dialog>`;
            $("dialog").addEventListener("cancel",()=>{revision++;});
            list();
        }
        const metric=(name,value)=>`<article>${small(name)}<b>${esc(value)}</b></article>`;
        const reduce=k=>shown.reduce((v,r)=>v+(r[k]||0),0);
        function list(){
            shown=filter(data.rows,s.company,s.status,s.q);
            if(guide){
                legacy=filter(data.legacy.map(r=>({...r,code:r.item_code,agency:r.authority,status:"已发布"})),s.company,s.status,s.q);
                shown=[...shown,...legacy.map(r=>({...r,legacy:true}))];
            }
            const start=s.offset,part=shown.slice(start,start+cap);
            $(".dr-help").innerHTML=`<strong>${esc(data.start)} 至 ${esc(data.end)}</strong>　${guide?
                "按有效期查找。已发布指导价按单校、区县、市级依次取用。":nutrition?
                "只统计已审核食谱。分龄按同一食谱与对应年龄目标比较，未配置上限不判超标。":
                "按订单交易日匹配有效供货价及指导价，使用本位币未税库存单价。预警仅供核对。"}`;
            let html="";
            if(guide){
                const count=k=>shown.filter(r=>(r.stage||r.status)===k).length;
                $(".dr-sum").innerHTML=metric("当前范围",shown.length)+metric("已发布",count("已发布"))+
                    (local?"":metric("待审核",count("待审核"))+metric("待发布",count("已审核")))+metric("已撤销",count("已撤销"));
                html=table(["发布单位 / 文件","适用范围","有效期","币种","原件","状态","操作"],part.map((r,i)=>r.legacy?[
                    esc(r.authority)+small(r.title||r.code),esc(schoolName(r.company)),esc(r.valid_from)+" 至 "+esc(r.valid_to),esc(r.currency),
                    "—",pill("旧版单校"),num(r.unit_rate,6)+" / "+esc(r.stock_uom)+(data.admin?button("void","撤销",start+i,"link"):"")
                ]:[`<b>${esc(r.agency)}</b>`+small(r.reference),esc(r.schools.length===1?schoolName(r.schools[0]):r.schools.length+" 所学校"),
                    esc(r.start)+" 至 "+esc(r.end),esc(r.currency),esc(r.kind?.toUpperCase()||"—"),pill(r.stage,r.stage==="已发布"?"":"warn"),
                    button("open",r.actions.length?"办理":"查看",start+i,"link")]));
            }else if(nutrition){
                ranking=ranks(data.ranks.filter(r=>!s.company||s.company===r.company));
                $(".dr-sum").innerHTML=metric("食堂供餐日",shown.length)+metric("已核对指标",reduce("checked"))+
                    metric("低于目标",reduce("low"))+metric("超过上限",reduce("high"))+metric("依据待补",shown.filter(r=>r.rate==null).length);
                html=table(["学校 / 食堂","供餐日","日达标率","达标 / 应核对","低于目标","超过上限","状态","操作"],part.map((r,i)=>[
                    esc(schoolName(r.company))+small(r.site),esc(r.day),pct(r.rate),r.passed+" / "+r.total,r.low,r.high,
                    pill(r.status,r.rate==null?"warn":""),button("open","指标明细",start+i,"link")]));
            }else{
                const count=k=>shown.filter(r=>r.status===k).length;
                $(".dr-sum").innerHTML=metric("采购明细",shown.length)+metric("正常",count("正常"))+metric("关注",count("关注"))+
                    metric("预警",count("预警"))+metric("缺价或待核对",shown.filter(r=>r.delta==null).length);
                html=table(["学校 / 交易日","食材 / 单位","供应商","采购单价","供货价 / 偏差","指导价 / 偏差","状态","操作"],part.map((r,i)=>[
                    esc(schoolName(r.company))+small(r.day),esc(r.title)+small(r.currency+" / "+r.unit),esc(r.supplier)+small(r.order),
                    num(r.actual,6),num(r.supply,6)+small(pct(r.supply_delta)),num(r.guide,6)+small(pct(r.delta)),pill(r.status,r.status==="预警"?"bad":r.status==="正常"?"":"warn"),
                    button("open","追溯",start+i,"link")]));
            }
            const pane=nutrition?analysis():!guide?settings():"";
            $(".dr-main").innerHTML=pane+`<section class="dr-panel"><div class="dr-table">${part.length?html:blank("当前范围暂无记录")}</div>
                <footer><span>${shown.length} 条 · 第 ${Math.floor(start/cap)+1} 页</span><div>${start?button("page","上一页",-1):""}
                ${shown.length>start+cap?button("page","下一页",1):""}</div></footer></section>`;
        }
        function analysis(){
            const groups=new Map();
            for(const r of shown){
                if(!groups.has(r.day))groups.set(r.day,[]);
                groups.get(r.day).push(r);
            }
            return `<aside><h4>每日达标趋势</h4><div class="dr-bars">${[...groups].map(([d,items])=>{
                const rate=items.every(r=>r.rate!=null)?100*items.reduce((n,r)=>n+r.passed,0)/items.reduce((n,r)=>n+r.total,0):null;
                return `<button data-op="day" data-id="${d}" title="${d} · ${pct(rate)}"><i style="height:${rate||0}%"></i>${d.slice(-2)}</button>`;
            }).join("")}</div>
            <h4>学校排名 · 整个期间</h4>${small("按所选年龄统计，依据不足的学校不排名。")}
            ${ranking.map((r,i)=>`<button class="dr-ranking" data-op="rank" data-id="${i}"><b>${i+1}</b>
                <span>${esc(schoolName(r.company))}${small(r.method)}</span><strong>${pct(r.rate)}</strong></button>`).join("")||blank("暂无可比学校")}</aside>`;
        }
        function settings(){
            const items=data.schools.filter(r=>!s.company||s.company===r.id);
            return `<aside><h4>正偏差提醒</h4>${small("按各校阈值分级，达到上限时预警。")}
                ${items.map(r=>`<article><b>${esc(r.title)}</b>${small("关注 ≥ "+r.limits[0]+"%　预警 ≥ "+r.limits[1]+"%")}
                  ${r.editable?button("settings",data.admin?"阈值及学校端权限":"调整阈值",r.id,"link"):""}</article>`).join("")}</aside>`;
        }
        function nutritionDetails(r){
            drawer("营养达标明细",`<h3>${esc(schoolName(r.company))} · ${pct(r.rate)}</h3>
              ${small([r.day||r.method,r.week,r.site,r.source].filter(Boolean).join(" · "))}
              <p>达标 ${r.passed} / ${r.total} 项　低于目标 ${r.low} 项　超过上限 ${r.high} 项</p>
              ${r.metrics?.length?table(["指标 / 单位","范围","计划值","目标下限","上限","核对结果"],r.metrics.map(m=>[
                esc(m.label)+small(m.unit),esc(m.scope),num(m.value,3)+(m.estimated?" *":""),num(m.min,3),num(m.max,3),
                pill(m.status,m.status==="达标"?"":"warn")])):small(r.status||"自定标准按日逐项核对，请查看每日明细。")}
              ${small("* 含估算值。未设置上限的项目仅比较最低参考目标。") }`);
        }
        function trace(r){
            drawer("采购价格追溯",`<h3>${esc(r.title)}　${pill(r.status,r.status==="正常"?"":"warn")}</h3>
                ${small(schoolName(r.company)+" · "+r.day+" · "+r.currency+" / "+r.unit)}
                ${table(["核对项","内容"],[["供应商",esc(r.supplier)],["采购订单",esc(r.order)+" · 第 "+num(r.idx)+" 行"],
                    ["来源周食谱",esc(r.week)],["采购数量",num(r.qty,6)+" "+esc(r.unit)],["未税单价",num(r.actual,6)],
                    ["供货价",num(r.supply,6)],["供货价偏差",pct(r.supply_delta)+" · "+esc(r.supply_status||"未授权")],["供货价版本",esc(r.supply_ref||"—")],
                    ["指导价",num(r.guide,6)],["指导文件",esc(r.reference||"无有效依据")],["指导价偏差",pct(r.delta)+" · "+esc(r.guide_status||r.status)],
                    ["提醒阈值",esc("关注 "+r.thresholds[0]+"% · 预警 "+r.thresholds[1]+"%")]])}
                 ${small("偏差率按采购单价相对各参考价计算。赠品、涉及退货或缺少有效价格的明细单独核对。") }`);
        }
        function configuration(r){
            drawer("监管设置",`<h3>${esc(r.title)}</h3><form>
                <label>关注阈值（%）<input name="warn" type="number" min="0.01" max="1000" step="0.01" required value="${r.limits[0]}"></label>
                <label>预警阈值（%）<input name="high" type="number" min="0.01" max="1000" step="0.01" required value="${r.limits[1]}"></label>
                ${data.admin?`<h4>本校膳食参考 · 只读</h4>
                <label><input name="buyer" type="checkbox" ${r.buyer?"checked":""}> 采购员查看本校指导价及原件</label>
                <label><input name="health" type="checkbox" ${r.health?"checked":""}> 保健医生查看本校营养达标分析</label>
                ${small("同时受学校分配、岗位和菜单权限限制，设置后请刷新工作台。")}`:""}
                <button class="primary" type="submit">保存设置</button></form>`);
            $("dialog form").onsubmit=e=>{
                e.preventDefault();const v=form();
                return run(()=>save("diet_scope.save_policy",{company:r.id,version:r.version,
                    warn:v.warn,high:v.high,buyer:v.buyer?1:0,health:v.health?1:0}));
            };
        }
        const grid=items=>table(["食材编码","名称","单位","未税单价"],items.map(r=>[esc(r.code),esc(r.title),esc(r.unit),num(r.rate,6)]));
        function publishForm(){
            const regions=data.areas;
            drawer("导入指导价文件",`<form>
                ${button("template","下载标准食材 Excel 模板","","link")}${small("只填写单价列，空白价格跳过。同一批次使用同一币种。")}
                <label>发布范围${select("area","请选择区划或学校",regions.map(r=>[r.code,r.title]),"",true)}</label>
                <details class="dr-recipients" open><summary>覆盖学校</summary></details>
                <label>发布单位<input name="agency" required maxlength="120" placeholder="教育局全称"></label>
                <label>文件名称或文号<input name="reference" required maxlength="120"></label>
                <div class="dr-fields"><label>生效日<input type="date" name="first" required value="${data.start}"></label>
                <label>截止日<input type="date" name="last" required value="${data.end}"></label></div>
                <label>价格表（.xlsx，2 MB 以内）<input name="sheet" type="file" accept=".xlsx" required></label>
                <label>原件（选填，PDF、PNG、JPEG，3 MB 以内）<input name="proof" type="file" accept=".png,.jpg,.jpeg,.pdf"></label>
                <div class="dr-preview"></div><footer>${button("preview","校验并预览")}<button class="primary" type="submit" disabled>提交审核</button></footer>
                </form>`);
            const node=$("dialog form"),submit=node.querySelector("[type=submit]");
            let prepared;
            node.oninput=()=>{
                prepared=null;submit.disabled=true;$(".dr-preview").replaceChildren();
                const area=regions.find(r=>r.code===node.elements.area.value);
                $(".dr-recipients").innerHTML=area?`<summary>覆盖 ${area.schools.length} 所学校</summary>${area.schools.map(k=>esc(schoolName(k))+" · "+esc(schools.get(k).currency)).join("、")}`:"请选择发布范围";
            };
            node.querySelector("[data-op=preview]").onclick=async e=>{
                e.stopPropagation();
                if(!node.reportValidity())return;
                const rev=revision,v=form(),area=regions.find(r=>r.code===v.area);
                if(v.first>v.last)return alert("请检查有效期");
                const raw=v.proof?.size?v.proof:null;
                await run(async()=>{
                    const encoded=await encode(v.sheet,2);
                    const attachment=raw?await encode(raw,3):"";
                    const kind=raw?raw.name.split(".").pop().toLowerCase().replace("jpeg","jpg"):"";
                    const items=await call("diet_guidance.preview",{encoded},"POST");
                    if(rev!==revision||!node.isConnected)return;
                    prepared={area:v.area,agency:v.agency,reference:v.reference,first:v.first,last:v.last,
                        recipients:JSON.stringify(area.schools),encoded,kind,attachment};
                    $(".dr-preview").innerHTML=`<h4>有效价格 ${items.length} 行</h4>${grid(items)}`;
                    submit.disabled=false;
                });
            };
            node.onsubmit=e=>{
                e.preventDefault();if(!prepared)return;
                return run(async()=>{s.day=prepared.first;s.company=s.status=s.q="";await save("diet_guidance.submit",prepared);});
            };
        }
        async function bulletin(row){
            const rev=++revision;
            const item=await call("diet_guidance.detail",{name:row.id,school});
            if(rev!==revision||!root.isConnected)return;
            drawer("指导价详情",`<h3>${esc(item.agency)} ${pill(item.stage)}</h3><p>${esc(item.reference)} · ${esc(item.currency)}</p>
                ${small(item.start+" 至 "+item.end+" · "+item.id)}<details><summary>适用学校（${item.schools.length}）</summary>
                ${item.schools.map(k=>esc(schoolName(k))).join("、")}</details>
                ${item.scope_changed?pill("覆盖学校有变化，请核对","warn"):""}
                ${item.kind?button("original","下载原件 · "+item.kind.toUpperCase(),item.id,"link"):""}
                <h4>办理记录</h4>${item.history.map(h=>small([h.at.slice(0,16),h.action,h.note].filter(Boolean).join("　"))).join("")}
                <h4>指导价明细 · ${item.prices.length} 行</h4><input type="search" aria-label="查找食材" placeholder="搜索食材名称或编码" name="ingredient">
                <div class="dr-preview">${grid(item.prices)}</div>
                ${item.actions.length?`<input name="note" maxlength="200" placeholder="填写意见，驳回或撤销必填">
                  <footer>${item.actions.map(a=>button("decision",a,a,["审核通过","发布"].includes(a)?"primary":"")).join("")}</footer>`:""}`);
            $('[name=ingredient]').oninput=e=>{$(".dr-preview").innerHTML=grid(filter(item.prices,"","",e.target.value));};
            root.querySelectorAll("[data-op=decision]").forEach(b=>b.onclick=e=>{
                e.stopPropagation();const action=b.dataset.id;
                if(window.confirm(`确定${action}《${item.reference}》？覆盖 ${item.schools.length} 所学校。`))
                    run(()=>save("diet_guidance.decide",{name:item.id,version:item.version,action,note:$("[name=note]").value}));
            });
        }
        function exportReport(){
            if(!shown.length)return alert("当前范围暂无可导出记录");
            const records=nutrition?[["学校","食堂","日期","食谱","年龄","范围","指标","单位","计划值","目标下限","上限","含估算","核对结果","日达标率(%)","期间达标率(%)"],
                ...shown.flatMap(r=>(r.metrics.length?r.metrics:[{status:r.status}]).map(m=>[schoolName(r.company),r.site,r.day,r.week,s.age||"食谱标准",
                    m.scope,m.label,m.unit,m.value,m.min,m.max,m.estimated?"是":"",m.status,r.rate,ranking.find(k=>k.company===r.company)?.rate]))]:
                [["学校","交易日","供应商","订单","行","食谱","食材","编码","币种","单位","数量","采购单价","供货单价","供货偏差(%)","供货价版本","指导单价","依据","指导价偏差(%)","关注(%)","预警(%)","状态"],
                ...shown.map(r=>[schoolName(r.company),r.day,r.supplier,r.order,r.idx,r.week,r.title,r.code,r.currency,r.unit,r.qty,r.actual,r.supply,r.supply_delta,r.supply_ref,r.guide,r.reference,r.delta,...r.thresholds,r.status])];
            saveFile("\uFEFF"+records.map(row=>row.map(safeCell).join(",")).join("\r\n"),tabs[tab]+"-"+data.start+"-"+data.end+".csv","text/csv;charset=utf-8");
        }
        async function save(method,args){
            await call(method,args,"POST");
            if(!root.isConnected)return;
            close();await load();
        }
        async function run(work){
            if(busy)return;
            busy=true;
            root.setAttribute("aria-busy","true");
            const fields=[...root.querySelectorAll("dialog[open] input,dialog[open] select,dialog[open] button:not([data-op=close])")].filter(t=>!t.disabled);
            fields.forEach(t=>t.disabled=true);
            try{await work();}
            catch(e){
                if(root.isConnected){
                    const text=e instanceof Error&&e.message.startsWith("请选择 ")?e.message:"操作未完成，请核对输入、授权和文件状态。";
                    if($("dialog[open]")){
                        let err=$(".dr-error");
                        if(!err){err=document.createElement("p");err.className="dr-error";$(".dr-content").prepend(err);}
                        let message;
                        try{message=JSON.parse(JSON.parse(e.responseJSON?._server_messages||"[]").at(-1)).message;}catch{}
                        err.textContent=message||text;err.scrollIntoView({block:"nearest"});
                    }else alert(text);
                }
            }finally{
                fields.forEach(t=>t.disabled=false);
                root.removeAttribute("aria-busy");busy=false;
            }
        }
        async function load(){
            const id=++epoch;
            close();s.offset=0;root.innerHTML=blank("正在读取授权范围内的记录…");
            const span=s.day?range(s.day,s.mode):[];
            try{
                const result=await call(guide?"diet_guidance.listing":nutrition?"diet_reports.compliance":"diet_reports.monitor",
                    {...(s.day?{start:span[0],end:span[1]}:{}),...(guide||nutrition?{school}:{}),...(nutrition?{age:s.age}:{})});
                if(!root.isConnected||id!==epoch)return;
                data=result;schools=new Map(data.schools.map(x=>[x.id,x]));
                if(!schools.has(s.company))s.company="";
                s.day=s.day||data.today;controls();
            }catch{
                if(id===epoch&&root.isConnected)root.innerHTML=blank("读取失败，请核对日期和学校授权")+button("reset","返回本周重试");
            }
        }
        root.addEventListener("input",e=>{
            if(e.target.name==="q"){s.q=e.target.value;s.offset=0;list();}
        });
        root.addEventListener("change",e=>{
            const t=e.target;
            if(!t.closest(".dr-tools")||!t.name)return;
            if(t.name==="day"&&!t.value){t.value=s.day;return;}
            s[t.name]=t.value;s.offset=0;
            if(["age","day"].includes(t.name))return load();
            list();
        });
        root.addEventListener("click",e=>{
            const b=e.target.closest("[data-op]");if(!b)return;
            const {op,id}=b.dataset;
            if(op==="close")return close();
            if(op==="tab")return frappe.set_route([local?"school-meal-reference":"regional-meal-cost",...(id?[id]:[])]);
            if(op==="refresh")return load();
            if(op==="reset"){Object.assign(s,{mode:"week",day:"",q:"",status:"",company:"",age:""});return load();}
            if(op==="step"){s.day=range(s.day,s.mode,Number(id))[0];return load();}
            if(op==="mode"){s.mode=id;return load();}
            if(op==="day"){s.mode="day";s.day=id;return load();}
            if(op==="page"){s.offset+=cap*Number(id);return list();}
            if(op==="settings")return configuration(schools.get(id));
            if(op==="rank"){
                const r=ranking[Number(id)];
                if(r.metrics)return nutritionDetails(r);
                s.company=r.company;s.offset=0;return controls();
            }
            if(op==="export")return exportReport();
            if(op==="new")return publishForm();
            if(op==="template")return run(async()=>saveFile(bytes(await call("diet_guidance.template")),"食材指导价模板.xlsx"));
            if(op==="original")return run(async()=>{
                const file=await call("diet_guidance.download",{name:id,school},"POST");
                saveFile(bytes(file.content),"指导价原件-"+id+"."+file.kind);
            });
            const item=shown[Number(id)];
            if(op==="void"&&window.confirm("撤销该单校指导价？已审核的价格快照会保留。"))
                return run(()=>save("meal_cost.withdraw_guide",{company:item.company,name:item.name}));
            if(op==="open")return guide?run(()=>bulletin(item)):nutrition?nutritionDetails(item):trace(item);
        });
        return load();
    }
    frappe.tjyDiet={mount};
})();
