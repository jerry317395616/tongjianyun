(() => {
    "use strict";
    const route="regional-orders";
    const matchLines=(rows,q,issues)=>{
        const key=q.trim().toLowerCase();
        return rows.filter(r=>(!key||[r.title,r.code,r.spec].some(v=>v?.toLowerCase().includes(key)))
            &&(!issues||r.overdue||["拒收","数量不符"].includes(r.result)||r.returned>0||["关注","预警"].includes(r.price_status)));
    };
    const pageCount=(total,size)=>Math.max(1,Math.ceil(total/size));
    const percent=value=>Math.max(0,Math.min(100,Number(value)||0));
    if(typeof module!=="undefined"&&module.exports)module.exports={matchLines,pageCount,percent};
    if(typeof frappe==="undefined")return;
    const esc=v=>frappe.utils.escape_html(String(v??"—"));
    const fmt=(v,places=2)=>v==null?"—":Number(v).toLocaleString("zh-CN",{maximumFractionDigits:places});
    const qty=(v,u)=>v==null?"—":fmt(v,6)+" "+esc(u);
    const cash=(v,c)=>v==null?"—":esc(c)+" "+Number(v).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2});
    const small=v=>`<small>${esc(v||"—")}</small>`;
    const tag=(value,cls="")=>`<span class="oh-tag ${cls}">${esc(value)}</span>`;
    const tone=s=>["预警","拒收","数量不符","退货"].includes(s)?"bad":["关注","待验收","待配送","待到货","待开票"].includes(s)?"warn":
        ["已完成","正常","合格","入库"].includes(s)?"ok":"";
    const button=(act,text,id="",cls="",disabled=false)=>`<button type="button" class="${cls}" data-oh="${act}" data-id="${esc(id)}" ${disabled?"disabled":""}>${esc(text)}</button>`;
    const blank=msg=>`<div class="oh-empty">${esc(msg)}</div>`;
    const select=(name,title,rows,value)=>`<select name="${name}" aria-label="${title}"><option value="">${title}</option>${rows.map(r=>
        `<option value="${esc(r.id)}" ${value===r.id?"selected":""}>${esc(r.title)}</option>`).join("")}</select>`;
    const table=(heads,rows,cls="")=>`<table class="${cls}"><thead><tr>${heads.map(h=>`<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table>`;
    const tr=(cells,index)=>`<tr ${index==null?"":`data-order="${index}"`}>${cells.map(v=>`<td>${v}</td>`).join("")}</tr>`;
    const issues=r=>r.issues.length?r.issues.map(t=>tag(t,"bad")).join(" "):"—";
    const input=(name,hint,value)=>`<input type="search" name="${name}" placeholder="${hint}" aria-label="${hint}" maxlength="140" value="${esc(value||"")}">`;
    async function call(method,args){
        const res=await frappe.call({method:"tongjianyun.tongjianyun_supervision.order_history."+method,args,type:method==="download"?"POST":"GET"});
        if(res.exc||res.message==null)throw new Error("请求失败");
        return res.message;
    }
    function save(csv,type){
        const a=document.createElement("a");
        a.href=URL.createObjectURL(new Blob(["\ufeff",csv],{type:"text/csv;charset=utf-8"}));
        a.download=type==="lines"?"膳食采购食材明细.csv":"历史采购订单.csv";
        a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
    }
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"历史采购订单",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-oh";page.main.empty().append(root);
        const $=selector=>root.querySelector(selector);
        let seq=0,revision=0,data,doc,filters={},size=20,section=0,exporting=false;
        function close(){
            revision++;doc=null;
            const modal=$("dialog");
            if(modal){modal.close();modal.replaceChildren();}
        }
        function clear(){
            seq++;close();data=null;root.replaceChildren();
        }
        const targets=company=>data.sites.filter(r=>!company||r.company===company).map(r=>({...r,title:r.title+(r.disabled?"（停用）":"")}));
        function render(){
            const s=filters;
            const prices=Object.entries(data.amounts).map(([currency,n])=>cash(n,currency));
            const tile=(label,value,id,cls="")=>`<button type="button" data-oh="stage" data-id="${id}" class="${cls} ${(s.stage||"")===id?"active":""}">
                ${label}<strong>${fmt(value)}<i>笔</i></strong></button>`;
            const last=pageCount(data.total,size);
            root.innerHTML=`<header><div><b>膳食订单</b>${tag("只读","ok")}<span>按采购日期查询，金额仅计已提交订单</span></div>
                <div>${button("refresh","刷新")}${data.can_export?button("download","导出订单","summary")+button("download","导出食材明细","lines","primary"):
                    data.schools.some(r=>r.export)?small("选择有导出权限的学校后可导出"):""}</div></header>
                <div class="oh-summary">${tile("全部订单",data.population??data.total,"")}
                <div class="oh-money">采购总额<strong>${prices.join("<br>")||"—"}</strong></div>
                ${["待配送","待验收","已完成"].map(k=>tile(k,data.counts[k]||0,k,tone(k))).join("")}
                ${tile("异常订单",data.issues,"异常","bad")}</div>
                <form autocomplete="off">${select("company","全部学校",data.schools,s.company)}
                ${select("site","全部食堂",targets(s.company),s.site)}
                ${input("supplier","供应商名称或编号",s.supplier)}${input("order","订单编号",s.order)}${input("item","食材名称或编码",s.item)}
                <div class="oh-period"><label>采购日期 <input name="start" aria-label="采购开始日期" type="date" value="${esc(s.start||"")}"></label>
                至 <input name="end" aria-label="采购结束日期" type="date" value="${esc(s.end||"")}"></div>
                ${select("stage","全部状态",[...data.stages,"异常"].map(id=>({id,title:id})),s.stage)}
                <div class="oh-actions">${button("reset","重置")}<button type="submit" class="primary">查询</button></div></form>
                <div class="oh-scroll">${data.rows.length?table(["采购订单 / 日期","学校 / 食堂","供应商","订单金额","预计到货","已入库","订单状态","异常记录","操作"],
                    data.rows.map((r,i)=>tr([button("detail",r.name,i,"link")+small(r.day),esc(r.school)+small(r.canteen),esc(r.supplier),
                        cash(r.amount,r.currency)+small(r.total+" 行食材"),esc(r.due),fmt(r.received,1)+"%"+`<progress max="100" value="${percent(r.received)}"></progress>`,
                        tag(r.stage,tone(r.stage)),issues(r),button("detail","详情",i,"view")],i)),"oh-main"):
                        blank(data.schools.length?"没有符合条件的膳食采购订单":"暂无已授权学校")}</div>
                <footer><span>共 ${data.total} 笔</span><div>${select("size","每页条数",[10,20,50,100].map(n=>({id:n,title:"每页 "+n+" 条"})),size)}
                ${button("page","上一页",data.page-1,"",data.page<=1)}<b>${data.page} / ${last}</b>${button("page","下一页",data.page+1,"",data.page>=last)}</div></footer>
                <dialog aria-label="采购订单详情"></dialog>`;
            $("form").onsubmit=e=>{
                e.preventDefault();
                const vals=Object.fromEntries(new FormData(e.currentTarget));
                if(vals.start&&vals.end&&vals.start>vals.end)return frappe.show_alert({message:"采购开始日期不能晚于结束日期",indicator:"orange"});
                filters=vals;load();
            };
            $("dialog").oncancel=()=>{revision++;doc=null;};
        }
        async function load(pageNumber=1){
            close();const id=++seq;
            data=null;root.innerHTML=blank("正在查询授权学校的膳食订单…");
            try{
                const result=await call("listing",{filters:JSON.stringify(filters),page:pageNumber,size});
                if(id!==seq||!root.isConnected)return;
                data=result;render();
            }catch{
                if(id===seq)root.innerHTML=blank("无法读取采购订单，请核对筛选条件与学校授权。")+button("reset","重置并重试");
            }
        }
        function lines(){
            const selected=matchLines(doc.lines,$('[name="ingredient"]').value,$('[name="only"]').checked);
            $(".oh-line-count").textContent=selected.length+" / "+doc.lines.length+" 行";
            $(".oh-lines").innerHTML=selected.length?table(["食材 / 规格","采购量","单价 / 金额","入库 / 退货","验收情况",...(doc.compare?["未税价 / 指导价","偏差"]:[])],
                selected.map(r=>tr([`<b>${esc(r.title)}</b>`+small(r.code)+small("规格 "+r.spec),qty(r.qty,r.unit)+small(r.day),
                    fmt(r.rate,6)+small(fmt(r.amount,6)),qty(r.received,r.unit)+small("退 "+qtyText(r.returned,r.unit)),
                    tag(r.result,tone(r.result))+(r.overdue?small("到货逾期"):""),...(doc.compare?[fmt(r.actual,6)+" / "+fmt(r.guide,6)+small(r.base_currency+" / "+r.stock_unit),
                    tag(r.price_status,tone(r.price_status))+small(r.delta==null?"—":fmt(r.delta)+"%")+(r.reference?small(r.reference):"")]:[])]))):
                blank("没有匹配的食材明细");
        }
        const qtyText=(v,u)=>fmt(v,6)+" "+u;
        function body(){
            const r=doc;
            $(".oh-content").scrollTop=0;
            $("dialog nav").innerHTML=["食材明细 · "+r.total,"采购来源","配送与验收","入库与退货","异常记录"].map((t,i)=>button("section",t,i,i===section?"active":"")).join("");
            let html;
            if(!section){
                html=`<div class="oh-filter">${input("ingredient","搜索食材名称或编码",filters.item)}
                <label><input type="checkbox" name="only"> 仅看异常食材</label><span class="oh-line-count"></span></div>`+
                    small("单价与行金额按订单币种 "+r.currency+" 显示，计算采购总额时可能另含税费或折扣。"+
                        (r.compare?"指导价按采购日、本位币和库存单位核对。":""))+`<div class="oh-lines"></div>`;
            }else if(section===1){
                html=`<h4>来源周食谱</h4><p>${esc(r.week)}</p><h4>关联单据</h4>`+
                    (r.refs.length?table(["环节","单据编号","日期","状态"],r.refs.map(v=>tr([esc(v.kind),esc(v.name),esc(v.day),tag(["草稿","已提交","已取消"][v.state])]))):
                        blank("未找到可核对的关联单据"));
            }else if(section===2){
                const checks=r.lines.flatMap(line=>line.inspections.map(v=>tr([esc(v.batch)+small(v.receipt),esc(line.title)+small("订单行 "+line.idx),
                    qty(v.expected,line.unit),qty(v.accepted,line.unit),qty(v.rejected,line.unit),esc(v.evidence)+small(v.reason)])));
                html=`<h4>配送批次 · ${r.events.length}</h4>`+(r.events.length?table(["批次 / 预计日期","配送状态","到货时间","验收记录 / 时间","拒收行"],
                    r.events.map(v=>tr([esc(v.batch)+small(v.expected),tag(v.progress)+small(v.changed),esc(v.arrived),esc(v.receipt)+small(v.checked),v.receipt?v.rejected:"—"]))):blank("未见已提交配送批次"))+
                    `<h4>逐批验收</h4>`+(checks.length?table(["批次 / 验收单","食材","应到","合格","拒收","票证 / 原因"],checks):blank("未见已提交验收明细"));
            }else if(section===3){
                html=small("按已提交的入库单及退货单逐行展示，退货数量保留原单正负号。")+
                    (r.movements.length?table(["类型","单据编号 / 日期","订单行","食材","数量"],r.movements.map(v=>tr([tag(v.kind,tone(v.kind)),(r.can_receipts&&v.kind==="入库"?button("receipt",v.name,v.name,"link"):esc(v.name))+small(v.day),v.idx,esc(v.title),qty(v.qty,v.unit)]))):
                        blank("未见关联入库或退货记录"));
            }else{
                const warnings=r.lines.flatMap(line=>{
                    const notes=[];
                    if(["关注","预警"].includes(line.price_status))notes.push("价格"+line.price_status+" · 高于指导价 "+fmt(line.delta)+"%");
                    if(line.returned>0)notes.push("退货 "+qtyText(line.returned,line.unit));
                    if(["拒收","数量不符"].includes(line.result))notes.push(line.result);
                    if(line.overdue)notes.push("到货逾期 · 应到 "+line.day);
                    line.inspections.forEach(v=>{if(v.reason)notes.push(v.batch+" · "+v.reason);});
                    return notes.length?[tr([line.idx,esc(line.title),esc(notes.join("，"))])]:[];
                });
                html=`<h4>订单提醒</h4>${r.issues.length?issues(r):blank("暂无订单异常提醒")}`+
                    (warnings.length?table(["行号","食材","异常说明"],warnings):"");
            }
            $(".oh-content").innerHTML=html;
            if(!section)lines();
        }
        async function detail(index,linkedName){
            const revisionId=++revision,row=linkedName?{name:linkedName}:data.rows[index],dialog=$("dialog");
            const closeButton=button("close","关闭");
            dialog.innerHTML=`<header><b>采购订单详情</b>${closeButton}</header>`+blank("正在核对订单明细…");
            dialog.showModal();
            try{
                const result=await call("detail",{name:row.name});
                if(revisionId!==revision||!dialog.open)return;
                doc=result;section=0;
                dialog.innerHTML=`<header><div><b>${esc(doc.name)}</b>${tag(doc.stage,tone(doc.stage))}</div>${closeButton}</header>
                    <div class="oh-info">${[["学校 / 食堂",doc.school+" · "+doc.canteen],["供应商",doc.supplier],["采购日期",doc.day],["预计到货",doc.due],
                      ["订单金额",cash(doc.amount,doc.currency)],["履约进度","入库 "+fmt(doc.received,1)+"% · "+doc.invoice]].map(([k,v],i)=>
                      `<div>${small(k)}<b>${i===4?v:esc(v)}</b></div>`).join("")}</div>
                    <nav></nav><div class="oh-content"></div>`;
                body();
            }catch{
                if(revisionId===revision)dialog.innerHTML=closeButton+blank("详情不可用，请刷新并核对学校权限。");
            }
        }
        async function download(kind){
            if(exporting||!data.can_export)return;
            exporting=true;
            const id=seq;
            root.querySelectorAll('[data-oh="download"]').forEach(t=>t.disabled=true);
            try{
                const csv=await call("download",{kind,filters:JSON.stringify(filters)});
                if(id===seq)save(csv,kind);
            }catch{if(id===seq)frappe.show_alert({message:"导出失败，请检查学校授权或缩小范围",indicator:"orange"});}
            finally{exporting=false;root.querySelectorAll('[data-oh="download"]').forEach(t=>t.disabled=false);}
        }
        root.addEventListener("input",e=>{if(doc&&e.target.name==="ingredient")lines();});
        root.addEventListener("change",e=>{
            const field=e.target;
            if(field.name==="company")$('[name="site"]').outerHTML=select("site","全部食堂",targets(field.value),"");
            if(field.name==="size"&&field.value){size=Number(field.value);load();}
            if(doc&&field.name==="only")lines();
        });
        root.addEventListener("click",e=>{
            const b=e.target.closest("[data-oh]"),row=e.target.closest("[data-order]");
            if(!b){if(row)detail(Number(row.dataset.order));return;}
            const {oh,id}=b.dataset;
            if(oh==="reset"){filters={};return load();}
            if(oh==="refresh")return load(data.page);
            if(oh==="stage"){
                const f=$("form");
                f.elements.stage.value=f.elements.stage.value===id?"":id;
                return f.requestSubmit();
            }
            if(oh==="page")return load(Number(id));
            if(oh==="detail")return detail(Number(id));
            if(oh==="receipt"){
                close();
                return frappe.tjySuite.regionalJump("入库单监管",{receipt:id});
            }
            if(oh==="close")return close();
            if(oh==="section"){section=Number(id);return body();}
            if(oh==="download")return download(id);
        });
        frappe.router?.on("change",()=>{if(!frappe.get_route().includes(route))clear();});
        wrapper.refreshOrders=()=>{
            const jump=frappe.tjySuite?.takeRegional?.(route);
            if(jump)filters={company:jump.school||"",start:jump.start||"",end:jump.end||""};
            if(jump?.order){
                filters.order=jump.order;
                const token=seq+1;
                return load().then(()=>{if(token===seq&&data)return detail(null,jump.order);});
            }
            return load();
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshOrders();
})();
