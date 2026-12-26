(()=>{
    "use strict";
    const route="regional-bureau";
    const dates=(now,key)=>{
        const d=new Date(now+"T00:00:00Z"),iso=()=>d.toISOString().slice(0,10);
        if(key==="month") d.setUTCDate(1);
        if(["week","previous"].includes(key))d.setUTCDate(d.getUTCDate()-(d.getUTCDay()+6)%7);
        if(key==="previous"){
            d.setUTCDate(d.getUTCDate()-1);
            const end=iso();
            d.setUTCDate(d.getUTCDate()-6);
            return {start:iso(),end};
        }
        return {start:iso(),end:now};
    };
    const summary=a=>!a?"未授权":a.due?`${a.filled}/${a.due}`:a.count?`${a.count} 行`:"—";
    const short={samples:"留样",clean:"洗消",checks:"晨午检",training:"培训",additives:"添加剂",waste:"餐厨废弃物",oil:"废油脂",daily:"日管控",weekly:"周排查",monthly:"月调度"};
    if(typeof frappe==="undefined"){module.exports={dates,summary,short};return}
    const esc=x=>frappe.utils.escape_html(String(x??"")).replaceAll('"',"&quot;").replaceAll("'","&#39;");
    const call=async(name,args,type="GET")=>(await frappe.call({method:name.includes(".")?name:"tongjianyun.tongjianyun_supervision.regional_bureau."+name,args,type})).message;
    const btn=(act,label,v="",cls="",off=false)=>`<button type="button" class="${cls}" data-act="${act}" data-value="${esc(v)}" ${off?"disabled":""}>${esc(label)}</button>`;
    const sel=(key,label,opts,v)=>`<select name="${key}" aria-label="${label}">${opts.map(([k,t])=>`<option value="${esc(k)}" ${k===v?"selected":""}>${esc(t)}</option>`).join("")}</select>`;
    const table=(heads,rows,cls="")=>`<table class="${cls}"><thead><tr>${heads.map(t=>`<th>${esc(t)}</th>`).join("")}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    const tag=(v,cls)=>`<span class="rp-tag ${cls}">${esc(v)}</span>`;
    const state=r=>tag(r.status,r.status==="已登记 · 待日结"?"amber":r.filled?"green":r.status==="缺报"?"red":"amber");
    const risk=r=>r.flags.length?`<span class="br-warn">${esc(r.flags.join(" · "))}</span>`:"—";
    const pager=(d,key)=>`<div class="rp-foot"><span>共 ${d.total} 行</span>${btn(key,"上一页",d.page-1,"",d.page===1)}${d.page} / ${Math.ceil(d.total/d.size)||1}${btn(key,"下一页",d.page+1,"",d.page*d.size>=d.total)}</div>`;
    const outputs=(single,uid="")=>btn("xlsx","Excel",uid)+btn("pdf","PDF",uid)+(single?btn("print","打印",uid):"");
    const guide=`<h4>填报任务与明细行</h4><p>留样按供餐餐次核对，多道菜逐行展示。同餐有留样仅表示该餐已登记，仍须核对菜品是否齐全。四类现场台账从功能启用后按自营供餐日统计，未发生需有说明。</p>
        <h4>核对周期</h4><p>按有供餐依据的日期核对日管控。仅检查查询范围完整覆盖且已经结束的自然周和自然月。晨午检只对今天已开始的排班计算待检，历史晨午检和安全培训按实列示。</p>
        <h4>提醒与归档</h4><p>异常含缺报、迟填、凭证待补等提示。相同学校、食堂、菜品及添加剂至少有三次记录时，单次克数超过本期中位数两倍会提示核对批量。提示不作为违规判定。比例按筛选后的任务计算，无应填依据显示横线。</p>
        <h4>报表输出</h4><p>选择一种报表后可按权限导出，多校按有明细的学校分别打包。选择单校、清空状态和搜索可归档。归档保存当时的明细、缺报和整改状态，凭证仅在线查阅。</p>`;
    frappe.pages[route].on_page_load=w=>{
        const page=frappe.ui.make_app_page({parent:w,title:"监管局报表",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-rp tjy-br";page.main.empty().append(root);
        let q={},d,seq=0,dialog,chosen,ai,busy=false,retry;
        const filters=()=>JSON.stringify(q);
        const show=(title,html,wide=false)=>{
            dialog?.close();
            const el=document.createElement("dialog");dialog=el;
            if(wide)el.className="br-wide";
            el.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div><div class="rp-body">${html}</div>`;
            el.onclose=()=>el.remove();root.append(el);el.showModal();
        };
        const cards=a=>`<div class="rp-kpis">${[["应填任务",a.due,""],["已填任务",a.filled,"已填"],["填报完整率",a.rate==null?"—":a.rate+"%",""],["待填任务",a.pending,"待填"],["缺报任务",a.missing,"缺报"],["异常明细",a.alerts,"异常"]].map(([t,n,key])=>`<button data-act="metric" data-value="${key}"><span>${t}</span><b>${n}</b></button>`).join("")}</div>`;
        function matrix(){
            const keys=Object.keys(d.kinds);
            return table(["学校",...keys.map(k=>short[k])],d.matrix.map((s,i)=>[esc(s.title),...keys.map(k=>{
                const a=s.cells[k];
                if(!a)return "<small>未授权</small>";
                return btn("cell",summary(a),i+"-"+k,"br-cell "+(a.missing?"red":a.alerts||a.pending?"amber":a.count?"green":""));
            })]),"br-matrix");
        }
        function records(data,key,archived=false){
            if(!data.rows.length)return '<div class="rp-empty">当前范围暂无记录，请调整日期或筛选条件。</div>';
            return table(["日期 / 学校",...key?d.headers[key]:["报表","登记摘要"],"填报情况","异常与整改",archived?"原单号":"操作"],
                data.rows.map(r=>[`${esc(r.date)}<small>${esc(r.school)} · ${esc(r.canteen)}</small>`,
                    ...key?r.values.map(v=>esc(v)||"—"):[esc(d.kinds[r.kind]),esc(r.values.filter(Boolean).slice(0,3).join(" · "))||"—"],
                    state(r),risk(r)+`<small>${esc(r.progress)}</small>`,archived?esc(r.source):btn("detail","详情",r.id,"link")]),"br-lines");
        }
        function archives(){
            if(!d.rows.length)return '<div class="rp-empty">此时间范围没有归档版本。可在单校报表中手动归档。</div>';
            return table(["学校 / 食堂","报表","报表期间","版本","归档时间","操作"],d.rows.map(r=>[
                esc(r.school)+`<small>${esc(r.site)}</small>`,esc(d.kinds[r.kind]),esc(r.period),tag("第 "+r.revision+" 版","green"),esc(r.created),btn("snapshot","查看",r.id,"link")]));
        }
        function draw(){
            const hist=q.view==="archives",key=d.kinds[q.view]?q.view:"",isMatrix=!hist&&!key;
            const staff=["checks","training"].includes(q.view)||hist&&["checks","training"].includes(q.kind);
            const list=d.schools.filter(s=>(!staff||s.staff)&&(!q.area||q.area===s.area));
            const entries=Object.entries(d.kinds);
            const shortcuts=[["day","今天"],["week","本周"],["previous","上周"],["month","本月"]];
            const terms=d.terms.map((t,i)=>[String(i),t.title]).filter(([i])=>d.terms[i].start<=d.today);
            root.innerHTML=`<div class="rp-header">
                <h3>${esc(d.kinds[key]||({archives:"监管报表归档",completeness:"报表完整性分析"})[q.view]||"监管局报表总览")}</h3>
                ${btn("help","统计口径","","link")}${btn("refresh","刷新")}
                ${key&&d.can_export&&d.total?outputs(!!q.company):""}
                ${d.fingerprint?btn("save","归档当前版本","","primary"):""}
                ${d.ai&&d.total?btn("preview","智能分析"):""}</div>
                <div class="rp-row br-range">${shortcuts.map(([k,t])=>btn("dates",t,k)).join("")}
                ${terms.length?sel("term","学期",[["","按学期"],...terms],""):""}
                <input aria-label="开始日期" type="date" name="start" value="${d.start}" max="${d.today}"> 至
                <input aria-label="截止日期" type="date" name="end" value="${d.end}" max="${d.today}">
                ${btn("range","查询","","primary")}
                <small>覆盖 ${d.selected} 所学校${hist?"":` · 明细 ${esc(d.total)} 行 · 已填 ${esc(d.totals.filled)} / 应填 ${esc(d.totals.due)} 项（不含厨房日结）`}</small></div>
                ${hist?"":cards(d.totals)}
                <div class="rp-panel">
                <div class="rp-tabs">${[["","报表总览"],["completeness","完整性分析"],["archives","归档查询"]].map(([v,t])=>btn("view",t,v,q.view===v?"active":"")).join("")}
                ${sel(hist?"kind":"view","报表类别",[[ "",hist?"全部类别":"选择专项报表"],...entries],hist?q.kind:key)}
                </div>
                <div class="rp-filters">
                ${sel("area","区域",[["","全部区域"],...Array.from(new Set(d.schools.map(s=>s.area)),v=>[v,v])],q.area)}
                ${sel("company","学校",[["","全部授权学校"],...list.map(s=>[s.id,s.title])],q.company)}
                ${q.company?sel("site","食堂",[["","全部食堂"],...Object.entries(d.sites)],q.site):""}
                ${hist?"":sel("status","填报状态",d.states.map(t=>[t,t||"全部状态"]),q.status)+`<input type="search" name="search" aria-label="搜索明细" placeholder="搜索菜品、人员、原单号…" value="${esc(q.search)}">${btn("range","搜索")}`}
                ${btn("reset","重置","","link")}</div>
                <div class="rp-note">更新于 ${esc(d.refreshed_at)} · ${hist?"按报表期间交集查询。归档为当时记录，最新填报和整改请查看实时查询。":isMatrix?"点击学校对应的格子查看明细。数字为已填 / 应填，红色表示缺报，黄色表示待核对，横线表示无应填依据。":"按监管报表任务核对完整率，不含厨房日结任务。明细包含缺报提示。"+(key==="checks"?"只按今天已开始的排班核对待检。":"")+(key==="samples"?"留样以餐次统计，逐菜核对。":"")+(d.can_export&&!q.company?"多校导出按学校打包。":"")}
                ${(d.notes||[]).map(t=>`<div>${esc(t)}</div>`).join("")}</div>
                <div class="rp-scroll">${hist?archives():(isMatrix?matrix():"")+(q.view==="completeness"?"":records(d,key))}</div>
                ${q.view==="completeness"?"":pager(d,"page")}</div>`;
        }
        async function load(delta={},number=1,reset=false){
            const id=++seq;
            dialog?.close();
            const next={...reset?{}:q,...delta};
            root.setAttribute("aria-busy","true");
            try{
                const r=await call("dashboard",{filters:JSON.stringify(next),page:number});
                if(seq!==id)return;
                retry=null;d=r;q={...next,start:r.start,end:r.end};draw();
            }catch(err){
                if(seq!==id)return;
                retry={filters:next,page:number};
                const status=err?.status||err?.xhr?.status;
                const hint=[401,403].includes(status)?"登录已失效或没有所选学校的查看权限。":
                    status===417?"请核对日期、学校与筛选条件。":"报表加载失败，已保留筛选条件。";
                root.innerHTML=`<div class="rp-feedback" role="alert">${hint}${btn("retry","按原条件重试")}${btn("home","返回总览")}</div>`;
            }finally{if(seq===id)root.removeAttribute("aria-busy")}
        }
        function openRow({row:r,media}){
            show(d.kinds[r.kind],`<h3>${esc(r.school)}　${state(r)}</h3>
                <p>${esc(r.canteen)} · ${esc(r.date)}</p>
                <div class="rp-note">${r.flags.length?risk(r):r.filled?"暂无异常提示":"等待填报"}${r.task?`<br>整改记录　${esc(r.task)}　${esc(r.progress)}`:""}</div>
                <h4>填报明细</h4><dl class="br-fields">${d.headers[r.kind].map((t,i)=>`<dt>${esc(t)}</dt><dd>${esc(r.values[i])||"—"}</dd>`).join("")}</dl>
                <h4>来源与修订</h4><p>${esc(r.source)||"未见对应填报记录"}　${esc(r.owner)}　${esc(r.modified.slice(0,16))}</p>
                ${r.history.map(h=>`<small>${esc(h)}</small>`).join("")}
                <div class="rp-row">${media&&r.photo?btn("media","查看填报凭证","报表"):""}${media&&r.proof?btn("media","查看整改凭证","整改"):""}</div>
                <div class="br-photo"></div>`);
        }
        async function snapshot(uid,page=1){
            const item=await call("history",{filters:filters(),uid,page});
            show(d.kinds[item.kind]+" · "+item.label,`<p>${esc(item.school)}　${esc(item.start)} 至 ${esc(item.end)}</p>
              <div class="rp-row">${item.export?outputs(true,uid):""}</div>
              <div class="rp-box">${records(item,item.kind,true)}</div>${pager(item,"stored")}`,true);
        }
        async function output(mode,uid){
            const r=await call("download",{filters:filters(),mode,uid},"POST");
            if(mode==="print"){
                const f=document.createElement("iframe");f.className="br-print";f.setAttribute("title","打印预览");
                f.onload=()=>{f.contentWindow.onafterprint=()=>f.remove();f.contentWindow.print()};
                f.srcdoc=r.html;document.body.append(f);setTimeout(()=>f.remove(),180000);
                return;
            }
            const a=document.createElement("a");
            a.href=URL.createObjectURL(new Blob([Uint8Array.from(atob(r.content),x=>x.charCodeAt(0))]));
            a.download=r.filename;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),15000);
        }
        let archiveId;
        root.onchange=e=>{
            const {name,value}=e.target;
            if(["start","end","search"].includes(name))return;
            if(name==="term"&&value){
                const term=d.terms[value];return load({start:term.start,end:term.end>d.today?d.today:term.end});
            }
            if(name==="area")return load({area:value,company:"",site:""});
            if(name==="company")return load({company:value,site:""});
            if(["view","kind"].includes(name)&&["checks","training"].includes(value)&&q.company&&!d.schools.find(s=>s.id===q.company)?.staff){
                frappe.show_alert("所选学校未授权工勤人员监管。");draw();return;
            }
            if(["view","kind","site","status"].includes(name))load({[name]:value});
        };
        root.onkeydown=e=>{
            if(e.key==="Enter"&&e.target.name==="search"&&!e.isComposing)root.querySelector('[data-act="range"]').click();
        };
        root.onclick=async e=>{
            const el=e.target.closest("button[data-act]");if(!el)return;
            const {act:a,value:v}=el.dataset;
            if(a==="close"){dialog.close();busy=false;return}
            if(busy||root.hasAttribute("aria-busy"))return;
            if(a==="retry"&&retry)return load(retry.filters,retry.page,true);
            if(a==="home")return load({view:""},1,true);
            if(a==="refresh")return load({},d.page);
            if(a==="reset")return load({view:q.view},1,true);
            if(a==="page")return load({},Number(v));
            if(a==="view")return load({view:v,kind:"",status:"",search:""});
            if(a==="metric")return load({status:v,view:q.view==="completeness"?"":q.view});
            if(a==="dates")return load(dates(d.today,v));
            if(a==="range"){
                const field=k=>root.querySelector('[name="'+k+'"]')?.value||"";
                return load({start:field("start"),end:field("end"),search:field("search")});
            }
            if(a==="cell"){
                const [i,k]=v.split("-");return load({view:k,company:d.matrix[i].company});
            }
            if(a==="help")return show("统计口径与使用说明",guide);
            if(a==="save")return show("确认归档",`<h3>${esc(d.kinds[q.view])}</h3><p>${esc(d.schools.find(s=>s.id===q.company).title)} · ${esc(d.sites[q.site]||"全部食堂")}　${d.start} 至 ${d.end}</p>
                <div class="rp-note">本版保存 ${d.total} 行，含 ${d.totals.missing} 项缺报。归档后只能追加新版本，原单和前版保持不变。</div>${btn("archive","确认归档","","primary")}`);
            const id=seq;
            busy=true;el.disabled=true;
            try{
                if(a==="detail"){
                    chosen=await call("detail",{filters:filters(),uid:v});
                    if(seq===id)openRow(chosen);
                }
                if(a==="media"){
                    const [kind,page="1"]=v.split("-");
                    const box=dialog.querySelector(".br-photo");
                    const r=await call("media",{filters:filters(),kind,page,uid:chosen.row.id,version:chosen.version},"POST");
                    box.innerHTML=`<img alt="凭证预览" src="data:image/jpeg;base64,${esc(r.content)}">${r.pages>1?btn("media","上一页",kind+"-"+(r.page-1),"",r.page===1)+r.page+"/"+r.pages+btn("media","下一页",kind+"-"+(r.page+1),"",r.page>=r.pages):""}`;
                    box.scrollIntoView({block:"nearest"});
                }
                if(a==="archive"){
                    const r=await call("archive",{filters:filters(),fingerprint:d.fingerprint},"POST");
                    frappe.show_alert("已归档第 "+r.revision+" 版");
                    await load({view:"archives",kind:q.view});
                }
                if(a==="snapshot"||a==="stored"){
                    if(a==="snapshot")archiveId=v;
                    await snapshot(archiveId,a==="stored"?Number(v):1);
                }
                if(["xlsx","pdf","print"].includes(a))await output(a,v);
                if(a==="preview"){
                    ai=await call("preview",{filters:filters()});
                    if(id===seq)show("监管报表解读",`<div class="rp-note">${Object.entries(ai.facts).map(([k,n])=>esc(k)+" "+esc(n)).join("　")}</div>
                        <p>确认后通过 Frappe Flow 将以上匿名计数发送给 DeepSeek，供人工核对。</p>
                        ${btn("analyze","确认并分析","","primary")}<p class="br-ai" role="status"></p>`);
                }
                if(a==="analyze"){
                    const node=dialog.querySelector(".br-ai");node.textContent="正在分析…";
                    let r=await call("analyze",{filters:filters(),fingerprint:ai.fingerprint,consent:"DeepSeek"},"POST");
                    for(let i=0;i<45&&node.isConnected;i++){
                        await new Promise(resolve=>setTimeout(resolve,2000));
                        if(!node.isConnected)return;
                        r=await call("tongjianyun.canteen_ops.flow_assistant.result",{run:r.run},"POST");
                        if(r.status!=="Running"){node.textContent=r.text||r.message||"分析未完成";return}
                    }
                    node.textContent="已停止等待，请核对原始记录。";
                }
            }catch{
                if(dialog?.open)dialog.close();
                frappe.show_alert({message:"操作未完成，请核对权限、版本和日期。",indicator:"orange"});
            }finally{busy=false;el.disabled=false}
        };
        w.showBureau=()=>load({view:frappe.get_route()[1]||""},1,true);
    };
    frappe.pages[route].on_page_show=w=>w.showBureau();
})();
