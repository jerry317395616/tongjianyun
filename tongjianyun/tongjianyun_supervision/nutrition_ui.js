// The Frappe page include keeps its leading line comment on this line.
function tjyNutritionUI(route) {
    "use strict";
    const local=route==="school-nutrition-reports";
    const tabs={"":local?"本校报表":"报表监管总览",weekly:"周营养餐入出库表",monthly:"月结算公示表",review:"报表报送与审核",history:"历史报表查询"};
    const current=path=>path[0]===route&&Object.hasOwn(tabs,path[1])?path[1]:"";
    const sent=r=>["已公示","已审核","待审核"].includes(r.state);
    const matches=(r,key)=>!key||({"已报送":sent(r),"未报送":r.state!=="建档前"&&!sent(r),"逾期":r.late,"异常":r.alerts.length>0||r.state==="已退回"}[key]??r.state===key);
    const shift=(day,kind,by)=>{
        const d=new Date(day+"T00:00:00Z");
        if(kind==="week")d.setUTCDate(d.getUTCDate()+7*by);else d.setUTCMonth(d.getUTCMonth()+by);
        return d.toISOString().slice(0,10);
    };
    if(typeof frappe==="undefined")return {current,shift,matches,tabs};
    const esc=x=>frappe.utils.escape_html(String(x??"")).replaceAll('"',"&quot;").replaceAll("'","&#39;");
    const val=x=>x==null?"—":esc(x);
    const qty=x=>esc(Number(x));
    const api="tongjianyun.tongjianyun_supervision.regional_nutrition_reports.";
    const call=async(name,args,type="GET")=>(await frappe.call({method:name.includes(".")?name:api+name,args,type})).message;
    const btn=(a,text,v="",cls="",off=false)=>`<button type="button" data-act="${a}" data-val="${esc(v)}" class="${cls}" ${off?"disabled":""}>${esc(text)}</button>`;
    const sel=(key,opts,v)=>`<select name="${key}" aria-label="${esc(opts[0][1])}">${opts.map(([k,t])=>`<option value="${esc(k)}" ${k===v?"selected":""}>${esc(t)}</option>`).join("")}</select>`;
    const table=(heads,rows)=>`<table><thead><tr>${heads.map(k=>"<th>"+esc(k)+"</th>").join("")}</tr></thead><tbody>${rows.map(r=>"<tr>"+r.map(v=>"<td>"+v+"</td>").join("")+"</tr>").join("")}</tbody></table>`;
    const tag=k=>`<span class="rp-tag ${["已审核","已公示"].includes(k)?"green":k==="待审核"?"blue":["已退回","逾期","已撤下"].includes(k)?"red":"amber"}">${esc(k)}</span>`;
    const cards=(s)=>`<div class="rp-kpis">${[["应报学校",s.count,""],["已报送",s.filed,"已报送"],["未报送",s.missing,"未报送"],["逾期未报",s.late,"逾期"],["异常报表",s.alerts,"异常"],["报送完成率",s.rate==null?"—":s.rate+"%","已报送"]].map(([k,v,f])=>`<button data-act="metric" data-val="${f}"><span>${k}</span><b>${v}</b> ${k.endsWith("率")?"":k==="异常报表"?"份":"所"}</button>`).join("")}</div>`;
    const risks=d=>[...d.issues,...d.flags].map(t=>`<div>· ${esc(t)}</div>`).join("");
    const grid=pairs=>`<div class="nr-grid">${pairs.map(([k,v])=>`<div><small>${esc(k)}</small><strong>${val(v)}</strong></div>`).join("")}</div>`;
    function header(item) {
        const d=item.data;
        return `<h3>${esc(d.school)} · ${d.kind==="week"?tabs.weekly:tabs.monthly} ${tag(item.state)}</h3>
          <p>${d.start} 至 ${d.end}　统计截至 ${d.until} · ${esc(d.currency)} · 第 ${item.revision} 版</p>
          <p>食堂　${esc(d.canteens.join("、")||"未配置")}</p>
          ${item.state==="草稿预览"?"<p>学校食堂账预览，待学校确认营养餐专账范围，不可直接公示。</p>":""}`;
    }
    function body(item,labels,print=false){
        const d=item.data,week=d.kind==="week";
        const summary=grid(Object.entries(labels).map(([k,title])=>[title,d.values[k]]));
        if(!week)return summary+`<h4>分类收支</h4>${table(["收支","分类","金额"],d.groups.map(g=>g.map(val)))}
            <p>食材采购及领用为库存核对项，不重复计入支出。人数取已复核去重人数，人次按实际餐次累计。空白项不计作零。</p>`;
        const cols=Object.keys(labels);
        return summary+`<h4>食材明细 · ${d.items.length} 行</h4>
          <p>上行为数量，下行为金额。调拨与调整按净额计算。选择食材可查看已授权流水。</p>
          ${print?"":'<div class="rp-row nr-find"><input type="search" name="food" placeholder="按名称、编号或仓库查找"><select name="canteen"><option value="">全部食堂</option>'+[...new Set(d.items.map(r=>r.site))].map(n=>"<option>"+esc(n)+"</option>").join("")+'</select></div>'}
          <div class="nr-wide">${table(["食材 / 单位","食堂 / 仓库",...Object.values(labels),"提示"],d.items.map((r,i)=>[
              (!print&&r.history.length?btn("trace",r.food,i,"link"):esc(r.food))+"<small>"+esc([r.code,r.spec,r.unit].filter(Boolean).join(" · "))+"</small>",
              esc(r.site)+"<small>"+esc(r.store)+"</small>",...cols.map(k=>qty(r.values[k][0])+"<small>"+val(r.values[k][1])+"</small>"),esc(r.flags.join("、")||"—")]))}</div><section class="nr-trace"></section>`;
    }
    function stamp(item){
        return `<p>制表　${esc(item.preparer||"________")}　${esc(item.filed.slice(0,16))}　审核　${esc(item.reviewer||"________")}　${esc(item.reviewed.slice(0,16))}　公示日期　${esc(item.published.slice(0,10)||"—")}</p>`;
    }
    function print(item,labels){
        const frame=document.createElement("iframe");
        frame.style.cssText="position:fixed;left:-9999px;width:1400px;height:790px";
        document.body.appendChild(frame);
        const doc=frame.contentDocument,win=frame.contentWindow;
        doc.title=item.data.school+" "+item.data.start+" "+(item.data.kind==="week"?tabs.weekly:tabs.monthly);
        doc.body.innerHTML=`<style>@page{size:A4 landscape;margin:10mm}body{font:11px sans-serif}table{width:100%;border-collapse:collapse;font:10px sans-serif}td,th,.nr-grid div{border:1px solid #aaa;padding:4px;overflow-wrap:anywhere}tr{break-inside:avoid}small{display:block}.nr-grid{display:grid;grid-template-columns:repeat(5,1fr)}</style>
            ${header(item)}${risks(item.data)}${body(item,labels,true)}${stamp(item)}`;
        win.onafterprint=()=>frame.remove();
        setTimeout(()=>frame.remove(),120000);win.focus();win.print();
    }
    function save(file,data){
        const blob=new Blob([Uint8Array.from(atob(data),ch=>ch.charCodeAt(0))],{type:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"});
        const a=document.createElement("a");
        a.href=URL.createObjectURL(blob);a.download=file+".xlsx";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),20000);
    }
    frappe.pages[route].on_page_load=w=>{
        const page=frappe.ui.make_app_page({parent:w,title:local?"本校营养餐报表":"营养餐报表",single_column:true});
        const root=document.createElement("section");root.className="tjy-rp tjy-nr";page.main.empty().append(root);
        let data,dialog,seq=0,key="",ref,item,ai;
        const $=s=>root.querySelector(s),read=k=>$('[name="'+k+'"]')?.value||"";
        const filters=()=>JSON.stringify(data.filters);
        function show(title,html,footer=""){
            dialog?.close();
            const el=document.createElement("dialog");dialog=el;
            el.setAttribute("aria-label",title);
            el.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div>
                <div class="rp-body">${html}</div>${footer?'<div class="nr-actions rp-row">'+footer+'</div>':""}`;
            root.append(el);el.onclose=()=>el.remove();el.showModal();
        }
        function list(){
            const d=data,week=d.filters.kind==="week",history=d.filters.view==="history";
            const rows=d.rows.map((r,i)=>[r,i]).filter(([r])=>matches(r,key));
            if(d.filters.view==="review"){
                const work=r=>["待审核","已退回","已撤下","未报送","已审核","已公示"].indexOf(r.state);
                rows.sort(([a],[b])=>work(a)-work(b));
                $(".rp-scroll").innerHTML=rows.length?table(["学校","报送状态","提交时间","制表人","审核人","办理说明","操作"],rows.map(([r,i])=>[
                    esc(r.title),tag(r.state)+(r.late?tag("逾期"):""),esc(r.filed||"—"),esc(r.preparer||"—"),esc(r.reviewer||"—"),
                    '<div class="nr-review">'+esc(r.review_note||r.alerts[0]||"—")+"</div>",r.state==="建档前"?"—":btn("open",r.state==="待审核"&&local?"核对报表":"查看 ›",i,"link")
                ])):'<div class="rp-empty">暂无匹配报表</div>';
                $(".rp-foot span").textContent="共 "+rows.length+" 所学校";
                return;
            }
            const nums=week?["purchase","used","loss","closing"]:["income","expense","balance","closing"];
            $(".rp-scroll").innerHTML=rows.length?table(["学校","统计期间","报表状态",...nums.map(k=>d.labels[k]),"核对提示","操作"],rows.map(([r,i])=>[
                "<b>"+esc(r.title)+"</b><small>"+esc((r.area||"未分区")+" · "+r.currency)+"</small>",
                esc(r.start)+"<small>至 "+esc(r.end)+"</small>",tag(r.state)+(r.late?tag("逾期"):"")+"<small>"+(r.revision?"第 "+r.revision+" 版 · "+esc(r.filed):r.state==="建档前"?"不计入应报":"按需生成草稿")+"</small>",
                ...nums.map(k=>val(r.values[k])),esc(r.alerts[0]||"—"),r.state==="建档前"?"—":btn("open",history?"查看版本":r.state==="未报送"?"预览草稿":r.state==="待审核"&&local?"核对 ›":"查看 ›",i,"link")
            ])):'<div class="rp-empty">暂无匹配报表</div>';
            $(".rp-foot span").textContent="共 "+rows.length+(history?" 个版本":" 所学校");
        }
        function draw(d){
            const q=d.filters,history=q.view==="history",week=q.kind==="week";
            const filtered=d.schools.filter(s=>!q.area||s.area===q.area);
            const totals=history?"":Object.entries(d.stats.approved).map(([currency,t])=>`<div class="nr-total">已审核 ${t.count} 所 · ${esc(currency)}　${(week?["purchase","used","loss","closing"]:["income","expense","balance","closing"]).map(k=>esc(d.labels[k])+" <b>"+val(t.values[k])+"</b>").join("　")}</div>`).join("");
            root.innerHTML=`<div class="rp-header"><h3>${tabs[q.view]}</h3>${btn("help","核算说明","","link")}${btn("reload","刷新")}${d.rows.length&&d.rows.every(r=>r.exportable)?btn("all","导出全表"):""}${d.ai?btn("preview","智能分析","","primary"):""}</div>
               ${history?"":cards(d.stats)}
               <section class="rp-panel"><nav class="rp-tabs">${Object.entries(tabs).filter(([k])=>!["weekly","monthly"].includes(k)||d.kinds.includes(k==="weekly"?"week":"month")).map(([k,t])=>btn("tab",t,k,k===q.view?"active":"")).join("")}</nav>
               <div class="rp-filters">${!["weekly","monthly"].includes(q.view)?sel("kind",d.kinds.map(k=>[k,k==="week"?"周报":"月报"]),q.kind):""}
                 ${history?"":`${btn("move","‹","-1")}<input type="date" name="day" aria-label="选择周期内任一日" value="${q.day}" max="${d.today}">${btn("move","›","1","",d.end>=d.today)}${btn("today",week?"本周":"本月")}`}
                 ${local?"":sel("area",[["","全部区域"],...[...new Set(d.schools.map(s=>s.area).filter(Boolean))].map(x=>[x,x])],q.area)}
                 ${sel("company",[["","全部学校"],...filtered.map(s=>[s.id,s.title])],q.company)}
                 ${sel("state",[["","全部状态"],...(history?["待审核","已审核","已公示","已退回","已撤下"]:["已报送","未报送","建档前","逾期","异常","待审核","已审核","已公示","已退回","已撤下"]).map(k=>[k,k])],key)}
                 ${btn("reset","重置","","link")}</div>
               <div class="rp-note">${history?"保留每次提交的快照，含退回及撤下版本。":d.start+" 至 "+d.end+" · 报送期限 "+d.due+" · "+(d.closed?"按最新版本统计。":"本期未结束，仅供预览。")+"学校汇总仅计入已审核或已公示报表。"}${q.view==="review"?(local?" 经办人提交后，由另一名负责人复核。":" 如需更正，可退回已审核且尚未公示的报表。"):""}</div>
               ${totals}<div class="rp-scroll"></div><div class="rp-foot"><span></span><small>未报送不代表金额为零 · 导出全表含所选学校的所有状态</small></div></section>`;
            list();
        }
        async function load(extra={},reset=false){
            dialog?.close();const id=++seq;
            root.setAttribute("aria-busy","true");
            try{
                const next=await call("dashboard",{filters:JSON.stringify({...(reset?{}:data?.filters),...extra,mode:local?"school":"regional"})});
                if(id===seq){data=next;key="";draw(next)}
            }catch{
                if(id===seq)root.innerHTML='<div class="rp-empty">无法读取报表，请核对日期和授权范围。'+btn("reset","重新加载")+'</div>';
            }finally{if(id===seq)root.removeAttribute("aria-busy");}
        }
        async function open(r){
            const id=++seq,history=data.filters.view==="history";
            const args={company:r.company,filters:JSON.stringify({...data.filters,day:r.start}),revision:history?r.revision:0};
            const v=await call("detail",args);
            if(id!==seq)return;
            ref=args;item=v;
            const d=v.data,filing=v.actions.includes("提交审核"),edit=filing||v.actions.some(k=>["撤下更正","退回"].includes(k));
            show(d.kind==="week"?tabs.weekly:tabs.monthly,header(v)+
                (v.comment?'<div class="rp-feedback">上次办理说明　'+esc(v.comment)+'</div>':"")+
                (v.evidence?'<p>专项核算依据　'+esc(v.evidence)+'</p>':"")+
                (d.issues.length||d.flags.length?'<div class="rp-feedback"><b>'+(d.issues.length?"待核对，暂不可报送":"异常提示")+'</b>'+risks(d)+'</div>':"")+
                (r.alerts.filter(t=>!d.flags.includes(t)&&t.includes("中位数")).map(t=>'<div class="rp-feedback">'+esc(t)+'</div>').join(""))+
                body(v,data.labels)+stamp(v)+
                (v.link?`<a href="${esc(v.link)}" target="_blank" rel="noopener noreferrer">查看月结算公示 ↗</a> ${btn("copy","复制公示链接","","link")}`:"")+
                (edit?`<label class="nr-note">${filing?"全校营养餐专账依据编号（须确认覆盖所列食堂，混合账不可报送）":"退回或撤下时请填写原因"}<input name="note" maxlength="${filing?120:180}" placeholder="${filing?"填写专账依据编号":"填写更正要求"}"></label>`:"")+
                '<div class="nr-msg" role="status"></div>',
                (v.exportable?btn("excel","导出 Excel")+btn("print","打印 / PDF"):"")+v.actions.map(k=>btn("act",k,k,["退回","撤下更正"].includes(k)?"":"primary")).join(""));
        }
        root.oninput=e=>{
            if(["food","canteen"].includes(e.target.name)){
                const term=read("food").trim().toLowerCase(),site=read("canteen");
                root.querySelectorAll(".nr-wide tbody tr").forEach((tr,i)=>{
                    const r=item.data.items[i];
                    tr.hidden=!!((site&&site!==r.site)||![r.food,r.code,r.spec,r.store].join(" ").toLowerCase().includes(term));
                });$(".nr-trace").replaceChildren();
            }
        };
        root.onchange=e=>{
            const k=e.target.name;
            if(k==="state"){key=read(k);list()}
            if(k==="kind")load({kind:read(k),area:"",company:"",day:""});
            if(k==="day"||k==="company")load({[k]:read(k)});
            if(k==="area")load({area:read(k),company:""});
        };
        root.onclick=async e=>{
            const b=e.target.closest("[data-act]");
            if(!b||b.disabled)return;
            const {act:a,val:v}=b.dataset;
            b.disabled=true;
            try{
                if(a==="reset")return load({view:data?.filters.view||""},true);
                if(a==="tab"){
                    const kind={weekly:"week",monthly:"month"}[v];
                    return load({view:v,...(kind&&kind!==data.filters.kind?{day:"",company:"",area:"",kind}:{})});
                }
                if(a==="reload")return load();
                if(a==="move")return load({day:shift(data.start,data.filters.kind,Number(v))});
                if(a==="today")return load({day:data.today});
                if(a==="metric"){key=v;$('[name="state"]').value=key;list()}
                if(a==="close")return dialog.close();
                if(a==="help")return show("报表口径",`<h4>周营养餐入出库表</h4><p>按周一至周日核对已过账的食材流水，成对调拨独立计算，采购退货和领料退库分开列示。选择食材可查看源单编号。</p>
                  <h4>月结算公示表</h4><p>按自然月核对已提交供餐记录、有效食堂成本中心总账和已复核人数及期初依据。可在膳食经费收支平衡中登记和复核依据。缺少专项分账时不得提交。当前周期只供预览。</p>
                  <h4>报送与公示</h4><p>默认显示最近结束的周期。只统计授权范围的启用学校。已报送含待审核。逾期按报送期限后仍未报送统计。异常含已退回或有核对提示的版本。月报在所选同币种已审核学校中有至少三笔有效正数时，对生均支出或每餐耗用偏离中位数超过 30% 的学校提示核对。该提示随筛选变化，不作违规结论。撤下后旧链接立即失效，历史版本仅内部查阅。</p>`);
                if(a==="open")return await open(data.rows[v]);
                if(a==="copy"){await navigator.clipboard.writeText(location.origin+item.link);frappe.show_alert({message:"链接已复制",indicator:"green"})}
                if(a==="trace"){
                    const row=item.data.items[v],el=$(".nr-trace");
                    el.innerHTML="<h4>"+esc(row.food)+" · "+esc(row.store)+"</h4>"+table(["日期","原单号","业务","变动量","变动额","结存量","结存额"],row.history.map(h=>h.map(val)));
                    el.scrollIntoView({block:"nearest"});
                }
                if(a==="print")print(item,data.labels);
                if(a==="excel"||a==="all"){
                    const args=a==="all"?{filters:filters()}:{...ref,fingerprint:item.fingerprint};
                    save((a==="all"?"区域汇总":item.data.school)+"-"+(a==="all"?data.start:item.data.start)+"-"+(data.filters.kind==="week"?tabs.weekly:tabs.monthly),await call("download",args,"POST"));
                }
                if(a==="act"){
                    const note=read("note").trim();
                    if(["提交审核","撤下更正","退回"].includes(v)&&!note){
                        $(".nr-msg").textContent="请填写专账依据编号或办理说明。";$('[name="note"]').focus();return;
                    }
                    const prompts={"提交审核":["exclusive","确认本期所列食堂的库存和收支均属营养餐专账，已核实依据并提交审核？"],
                        "审核通过":["review","确认已复核专账范围、供餐及金额依据，审核通过？"],
                        "确认公示":["public","确认对外公示本月汇总和分类收支？持链接者无需登录即可查看。"],
                        "撤下更正":["","撤下后原公示链接将失效，需重新提交和审核。确认撤下？"],"退回":["","确认退回学校重新报送？"]};
                    const [confirm,msg]=prompts[v];if(!window.confirm(msg))return;
                    const result=await call("act",{filters:ref.filters,company:ref.company,version:item.version,fingerprint:item.fingerprint,action:v,note,confirm},"POST");
                    frappe.show_alert({message:result.state,indicator:"green"});
                    await load();
                    if(result.link)await open(data.rows.find(r=>r.company===ref.company));
                }
                if(a==="preview"){
                    const id=++seq;
                    ai=await call("preview",{filters:filters()});if(id!==seq)return;
                    show("营养餐监管分析",grid(Object.entries(ai.facts))+"<p>仅在确认后通过 Frappe Flow 向 DeepSeek 发送以上汇总，不含学校名称、人员和单号。</p>"+btn("ai","确认并分析","","primary")+'<div class="nr-ai" role="status"></div>');
                }
                if(a==="ai"){
                    const el=$(".nr-ai");el.textContent="正在分析…";
                    let r=await call("analyze",{filters:filters(),consent:"DeepSeek",fingerprint:ai.fingerprint},"POST");
                    for(let i=0;i<45&&el.isConnected;i++){
                        await new Promise(resolve=>setTimeout(resolve,2000));if(!el.isConnected)return;
                        r=await call("tongjianyun.canteen_ops.flow_assistant.result",{run:r.run},"POST");
                        if(r.status!=="Running"){el.textContent=r.text||r.message||"分析未完成";return}
                    }
                    el.textContent="已停止等待，请核对原始报表。";
                }
            }catch{
                const msg="操作未完成，请核对报表版本、权限及原始依据。";
                if($(".nr-msg"))$(".nr-msg").textContent=msg;
                else frappe.show_alert({message:msg,indicator:"orange"});
            }finally{if(b.isConnected)b.disabled=false}
        };
        w.showNutrition=()=>load({view:current(frappe.get_route())},true);
    };
    frappe.pages[route].on_page_show=w=>w.showNutrition();
}
if(typeof module!=="undefined"&&module.exports)module.exports=tjyNutritionUI;
