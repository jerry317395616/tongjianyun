(() => {
    "use strict";
    const route="regional-receipts";
    const pages=(n,size)=>Math.max(1,Math.ceil(n/size));
    function match(rows,query){
        const q=query.trim().toLowerCase();
        return rows.filter(r=>!q||[r.title,r.code,r.spec,r.warehouse,r.order,r.native_batch,
            ...r.lots.flatMap(b=>[b.batch,b.trace])].some(t=>t?.toLowerCase().includes(q)));
    }
    function targets(data,area,company){
        const schools=data.schools.filter(s=>!area||s.area===area);
        const ids=new Set(schools.filter(s=>!company||s.id===company).map(s=>s.id));
        return {schools,sites:data.sites.filter(s=>ids.has(s.company))};
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={match,targets,pages};
    if(typeof frappe==="undefined")return;

    const esc=v=>frappe.utils.escape_html(String(v??"—"));
    const small=v=>`<small>${esc(v||"—")}</small>`;
    const empty=v=>`<div class="oh-empty">${esc(v)}</div>`;
    const n=(v,places=6)=>v==null?"—":Number(v).toLocaleString("zh-CN",{maximumFractionDigits:places});
    const money=(v,unit)=>v==null?"—":esc(unit)+" "+Number(v).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2});
    const qty=(v,unit)=>n(v)+" "+esc(unit);
    const btn=(act,label,id="",cls="",disabled=false)=>`<button type="button" data-rx="${act}" data-id="${esc(id)}" class="${cls}" ${disabled?"disabled":""}>${esc(label)}</button>`;
    const tag=(label,cls="")=>`<span class="oh-tag ${cls}">${esc(label)}</span>`;
    const status=r=>tag(r.stage,r.stage==="已入库"?"ok":r.stage.includes("退货")?"warn":"");
    const select=(k,label,list,v)=>`<select name="${k}" aria-label="${label}"><option value="">${label}</option>${list.map(r=>`<option value="${esc(r.id)}" ${v===r.id?"selected":""}>${esc(r.title)}</option>`).join("")}</select>`;
    const pairs=list=>list.map(id=>({id,title:id}));
    const table=(cols,rows,main=false)=>`<table class="${main?"oh-main":""}"><thead><tr>${cols.map(c=>`<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${rows.map((row,i)=>`<tr ${main?'data-row="'+i+'"':""}>${row.map(v=>`<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    const call=async(method,args)=>{
        const res=await frappe.call({method:"tongjianyun.tongjianyun_supervision.receipts."+method,args,
            type:["download","original"].includes(method)?"POST":"GET"});
        if(res.exc||res.message==null)throw new Error("无法完成查询");
        return res.message;
    };
    function save(blob,name){
        const a=document.createElement("a");
        a.href=URL.createObjectURL(blob);a.download=name;a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),5000);
    }
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"入库单监管",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-oh tjy-rx";page.main.empty().append(root);
        const $=q=>root.querySelector(q);
        let data,filters={},size=20,seq=0,detailSeq=0,doc,tab=0;
        function close(){
            detailSeq++;doc=null;
            const modal=$("dialog");
            if(modal){modal.close();modal.replaceChildren();}
        }
        function render(){
            const q=filters;
            const areas=[...new Set(data.schools.map(s=>s.area).filter(Boolean))].sort();
            const choice=targets(data,q.area,q.company);
            const input=(k,title)=>`<input name="${k}" type="search" placeholder="${title}" aria-label="${title}" value="${esc(q[k]||"")}" maxlength="140">`;
            const stat=(label,val,cls="")=>`<div class="${cls}">${label}<strong>${val}</strong></div>`;
            const amount=data.amounts?(Object.entries(data.amounts).map(([unit,val])=>money(val,unit)).join("<br>")||"—"):"权限受限";
            const showMoney=data.rows.some(r=>r.amount!=null);
            const last=pages(data.total,size);
            root.innerHTML=`<header><div><b>采购入库台账</b><span>按已提交整单统计，金额含税，退货单独列示</span></div>
                <div>${btn("refresh","刷新")}${data.can_export?btn("download","导出入库单","summary")+btn("download","导出食材明细","lines","primary"):""}</div></header>
                <div class="oh-summary">${stat("入库学校",data.companies+"<i>所</i>") +stat("已入库单据",data.submitted+"<i>笔</i>","ok")+
                stat("食材种类",data.items+"<i>种</i>")+stat("入库总金额",amount,"oh-money")}
                <button type="button" data-rx="issues" class="${data.issues?"bad":""} ${q.stage==="异常"?"active":""}">异常入库<strong>${data.issues}<i>笔</i></strong></button></div>
                <form>
                    ${select("area","全部区划",pairs(areas),q.area)}${select("company","全部学校",choice.schools,q.company)}
                    ${select("site","全部食堂",choice.sites,q.site)}${input("warehouse","入库仓库")}${input("supplier","供应商名称或编码")}
                    ${input("receipt","入库单号")}${input("order","采购订单号")}${input("item","食材名称或编码")}
                    <div class="oh-period"><label>入库日期<input type="date" name="start" value="${esc(q.start||"")}"></label><label>至<input type="date" name="end" value="${esc(q.end||"")}"></label></div>
                    ${select("stage","全部状态",pairs([...data.stages,"异常"]),q.stage)}
                    <div class="oh-actions">${btn("reset","重置")}<button type="submit" class="primary">查询</button></div>
                </form>
                <div class="oh-scroll">${data.rows.length?table(["入库单号 / 日期","学校 / 食堂","供应商","入库仓库","食材明细",...(showMoney?["含税金额"]:[]),"状态","异常提醒","操作"],data.rows.map((r,i)=>[
                    btn("view",r.name,i,"link")+small(r.day+" "+r.time),esc(r.school)+small(r.canteen),esc(r.supplier),
                    esc(r.warehouses.join("、")||"—"),r.count+" 行",...(showMoney?[money(r.amount,r.currency)]:[]),
                    status(r),r.issues.length?tag(r.issues[0],"warn")+(r.issues.length>1?small("另有 "+(r.issues.length-1)+" 项"):""):"—",btn("view","详情",i,"view")
                ]),true):empty(data.schools.length?"未找到符合条件的膳食采购入库单":"暂无已授权学校")}</div>
                <footer><span>共 ${data.total} 笔</span><div>${select("size","每页条数",pairs([10,20,50,100]).map(x=>({id:x.id,title:"每页 "+x.id+" 条"})),size)}
                ${btn("page","上一页",data.page-1,"",data.page<=1)}<b>${data.page} / ${last}</b>${btn("page","下一页",data.page+1,"",data.page>=last)}</div></footer>
                <dialog aria-label="入库单详情"></dialog>`;
            $("form").onsubmit=e=>{
                e.preventDefault();
                const next=Object.fromEntries(new FormData(e.currentTarget));
                if(next.start&&next.end&&next.start>next.end)return frappe.show_alert({message:"请核对入库开始和结束日期",indicator:"orange"});
                filters=next;load();
            };
            $("dialog").oncancel=()=>{detailSeq++;doc=null;};
        }
        async function load(pageNo=1,jump=""){
            close();const id=++seq;
            data=null;root.innerHTML=empty("正在核对学校、订单和入库记录…");
            try{
                const result=await call("listing",{filters:JSON.stringify(filters),page:pageNo,size});
                if(id!==seq||!root.isConnected)return;
                data=result;render();
                if(jump)await detail(jump);
            }catch{
                if(id===seq)root.innerHTML=empty("入库单查询失败，请核对学校权限或筛选条件。")+btn("reset","重置并重试");
            }
        }
        function lines(){
            const selected=match(doc.lines,$('[name="query"]').value);
            const prices=doc.amount!=null;
            $(".rx-lines").innerHTML=selected.length?table(["食材 / 规格","仓库","入库量",...(prices?["单价 / 金额"]:[]),"退货量","库存数量"],
                selected.map(r=>[esc(r.title)+small(r.code+" · "+r.spec),esc(r.warehouse),qty(r.qty,r.unit),
                    ...(prices?[n(r.rate)+small(n(r.amount,2))+(r.variance?tag("订单价差","warn"):"")]:[]),qty(r.returned,r.stock_unit),qty(r.stock,r.stock_unit)])):
                    empty("没有匹配的食材或批次");
        }
        function content(){
            const d=doc;
            const tabs=["食材明细 · "+d.count,"批次追溯","配送与验收","票证与照片 · "+d.files.length,"关联与退货","异常 · "+d.issues.length];
            $("dialog nav").innerHTML=tabs.map((t,i)=>btn("tab",t,i,i===tab?"active":"")).join("");
            let html="";
            if(tab===0){
                html=`<div class="oh-filter"><input name="query" type="search" aria-label="查找入库食材" placeholder="食材、仓库、批号或订单号">
                    ${d.amount!=null?small("按入库单行原价展示 · "+d.currency):""}</div><div class="rx-lines"></div>`;
            }else if(tab===1){
                const lots=d.lines.flatMap(r=>r.lots.length?r.lots.map(l=>[esc(r.title)+small("行 "+r.idx),esc(l.batch||l.trace)+small(l.trace&&l.batch?l.trace:l.receipt),qty(l.qty,r.stock_unit),esc(l.manufactured),esc(l.expires),l.days!=null?l.days+" 天":"—"]):
                    [[esc(r.title)+small("行 "+r.idx),esc(r.native_batch||"待核对"),qty(r.stock,r.stock_unit),"—","—","—"]]);
                html=small("保质期按生产日期到到期日期的间隔展示。缺失的批号和日期不推算。")+table(["食材","批号 / 追溯号","数量","生产日期","到期日期","保质期"],lots);
            }else if(tab===2){
                html=d.receiving.map(e=>`<h4>验收单 ${esc(e.name)}</h4>${small("配送批次 "+e.delivery+" · 到货 "+(e.arrived||"—"))}
                    <p>验收人 ${esc(e.inspector)}　复核人 ${esc(e.reviewer)}　验收时间 ${esc(e.checked)}</p>
                    ${table(["食材 / 批号","应到","合格","拒收","票证 / 说明"],e.lines.map(i=>[esc(d.lines.find(l=>l.code===i.code)?.title||i.code)+small(i.batch),
                    qty(i.expected,i.unit),qty(i.accepted,i.unit),qty(i.rejected,i.unit),esc(i.evidence)+small(i.reason)]))}`).join("")||empty("暂无可核实的验收记录");
            }else if(tab===3){
                html=(d.note?small("供应商送货单号 "+d.note):"")+(d.files.length?table(["票证类型 / 来源","食材 / 批号","凭证编号","有效期至","原件"],
                    d.files.map((f,i)=>[esc(f.kind)+small(f.source),esc(f.code||"整批")+small(f.lot),esc(f.number),esc(f.until),
                        !f.available?"待核对":f.file?btn("file","下载原件",i,"link"):"未授权"])):empty("暂无关联票证或现场照片"));
            }else if(tab===4){
                html="<h4>采购订单</h4>"+d.orders.map(name=>d.can_order?btn("order",name,name,"link"):esc(name)).join("　")+
                    "<h4>已提交退货记录</h4>"+(d.returns.length?table(["退货单号 / 日期","入库行","食材","退货数量（原单）"],d.returns.map(t=>[
                    esc(t.name)+small(t.day),t.idx,esc(t.title||t.code),qty(t.qty,t.unit)])):empty("暂无关联退货单"));
            }else{
                html=d.issues.length?d.issues.map(item=>`<p>${tag(item,"warn")}</p>`).join("")+small("可在食材明细、批次追溯及配送与验收中核对对应记录。"):empty("未发现异常提醒");
            }
            $(".oh-content").innerHTML=html;
            $(".oh-content").scrollTop=0;
            if(tab===0)lines();
        }
        async function detail(name){
            const id=++detailSeq,dlg=$("dialog");
            const closeBtn=btn("close","关闭");
            dlg.innerHTML=`<header><b>入库单详情</b>${closeBtn}</header>`+empty("正在核对入库单…");
            dlg.showModal();
            try{
                const d=await call("detail",{name});
                if(id!==detailSeq||!dlg.open)return;
                doc=d;tab=0;
                dlg.innerHTML=`<header><div><b>${esc(d.name)}</b>${status(d)}</div>${closeBtn}</header>
                    <div class="oh-info">${[["学校 / 食堂",esc(d.school+" · "+d.canteen)],["供应商",esc(d.supplier)],["入库时间",esc(d.day+" "+d.time)],
                    ["入库仓库",esc(d.warehouses.join("、")||"—")],["关联采购订单",d.orders.map(o=>d.can_order?btn("order",o,o,"link"):esc(o)).join(" ")],
                    ...(d.amount!=null?[["含税金额",money(d.amount,d.currency)]]:[])].map(([a,b])=>`<div>${small(a)}<b>${b}</b></div>`).join("")}</div>
                    <nav></nav><div class="oh-content"></div>`;
                content();
            }catch{if(id===detailSeq)dlg.innerHTML=closeBtn+empty("无法查看此入库单，请核对授权及膳食采购来源。");}
        }
        async function download(b,kind){
            b.disabled=true;
            const id=seq,version=detailSeq;
            try{
                if(kind==="file"){
                    const file=await call("original",{name:doc.name,key:doc.files[Number(b.dataset.id)].file});
                    if(id!==seq||version!==detailSeq)return;
                    const type={"image/png":"png","image/jpeg":"jpg","image/webp":"webp","application/pdf":"pdf"}[file.mime];
                    if(!type)throw new Error("文件不可用");
                    save(new Blob([Uint8Array.from(atob(file.content),s=>s.charCodeAt(0))],{type:file.mime}),"入库票证-"+doc.name+"."+type);
                }else{
                    const csv=await call("download",{kind,filters:JSON.stringify(filters)});
                    if(id===seq)save(new Blob(["\ufeff",csv],{type:"text/csv;charset=utf-8"}),kind==="lines"?"入库食材明细.csv":"入库单台账.csv");
                }
            }catch{if(id===seq)frappe.show_alert({message:"下载失败，请核对权限、文件或查询范围。",indicator:"orange"});}
            finally{b.disabled=false;}
        }
        root.addEventListener("input",e=>{if(doc&&e.target.name==="query")lines();});
        root.addEventListener("change",e=>{
            const t=e.target;
            if(t.name==="size"&&t.value){size=Number(t.value);load();return;}
            if(["area","company"].includes(t.name)){
                const f=$("form").elements,choice=targets(data,f.area.value,t.name==="area"?"":f.company.value);
                if(t.name==="area")f.company.outerHTML=select("company","全部学校",choice.schools,"");
                f.site.outerHTML=select("site","全部食堂",choice.sites,"");
            }
        });
        root.addEventListener("click",e=>{
            const b=e.target.closest("[data-rx]"),row=e.target.closest("[data-row]");
            if(!b){if(row)detail(data.rows[Number(row.dataset.row)].name);return;}
            const {rx,id}=b.dataset;
            if(rx==="view")return detail(data.rows[+id].name);
            if(rx==="close")return close();
            if(rx==="tab"){tab=Number(id);return content();}
            if(rx==="reset"){filters={};return load();}
            if(rx==="refresh")return load(data.page);
            if(rx==="page")return load(Number(id));
            if(rx==="issues"){
                const f=$("form");f.elements.stage.value=f.elements.stage.value==="异常"?"":"异常";return f.requestSubmit();
            }
            if(rx==="order"){close();return frappe.tjySuite.regionalJump("历史采购订单",{order:id});}
            if(rx==="download"||rx==="file")return download(b,rx==="file"?"file":id);
        });
        frappe.router?.on("change",()=>{if(!frappe.get_route().includes(route)){seq++;close();data=null;root.replaceChildren();}});
        wrapper.refreshReceipts=()=>{
            const jump=frappe.tjySuite?.takeRegional?.(route);
            if(jump)filters={receipt:jump.receipt||"",company:jump.school||"",start:jump.start||"",end:jump.end||""};
            return load(1,jump?.receipt);
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshReceipts();
})();
