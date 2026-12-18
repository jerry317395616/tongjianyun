(() => {
    "use strict";
    const route="regional-tickets";
    const rate=s=>s.rate==null?"—":s.rate+"%";
    const flag=t=>["缺失","已过期"].includes(t)?"bad":["异常","即将到期","待核对"].includes(t)?"warn":["已满足","有效"].includes(t)?"ok":"";
    const pages=(n,size)=>Math.max(1,Math.ceil(n/size));
    const targets=(data,area,company)=>{
        const schools=data.schools.filter(s=>!area||area===s.area);
        const ids=new Set(schools.filter(s=>!company||s.id===company).map(s=>s.id));
        return {schools,sites:data.sites.filter(s=>ids.has(s.company))};
    };
    if(typeof module!=="undefined"&&module.exports)module.exports={rate,flag,pages,targets};
    if(typeof frappe==="undefined")return;
    const esc=v=>frappe.utils.escape_html(String(v??"—"));
    const small=s=>`<small>${esc(s||"—")}</small>`;
    const empty=s=>`<div class="oh-empty">${esc(s)}</div>`;
    const btn=(op,t,id="",cls="",disabled=false)=>`<button type="button" data-tk="${op}" data-id="${esc(id)}" class="${cls}" ${disabled?"disabled":""}>${esc(t)}</button>`;
    const tag=t=>`<span class="oh-tag ${flag(t)}">${esc(t)}</span>`;
    const pairs=values=>values.map(id=>({id,title:id}));
    const select=(key,label,rows,value)=>`<select name="${key}" aria-label="${label}"><option value="">${label}</option>${rows.map(r=>`<option value="${esc(r.id)}" ${value===r.id?"selected":""}>${esc(r.title)}</option>`).join("")}</select>`;
    const table=(heads,rows,main=false)=>`<table class="${main?"oh-main":""}"><thead><tr>${heads.map(h=>`<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map((cells,i)=>`<tr ${main?'data-row="'+i+'"':""}>${cells.map(s=>`<td>${s}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    const time=v=>v?String(v).slice(0,16):"—";
    async function call(method,args){
        const res=await frappe.call({method:"tongjianyun.tongjianyun_supervision.tickets."+method,args,type:method==="download"?"POST":"GET"});
        if(res.exc||res.message==null)throw new Error("台账不可用");
        return res.message;
    }
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"入库票证监管",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-oh tjy-rx tjy-tk";page.main.empty().append(root);
        const $=q=>root.querySelector(q);
        let filters={},data,seq=0,rev=0,group=0,size=20,summaryPage=1,current=null;
        function close(){
            rev++;current=null;
            $("dialog.rx-proof")?.close();
            const d=$("dialog.tk-detail");if(d){d.close();d.replaceChildren();}
        }
        function render(){
            const q=filters,s=data.stats;
            const areas=[...new Set(data.schools.map(a=>a.area).filter(Boolean))].sort();
            const choice=targets(data,q.area,q.company);
            const input=(key,label)=>`<input name="${key}" type="search" maxlength="140" placeholder="${label}" aria-label="${label}" value="${esc(q[key]||"")}">`;
            const tile=(text,num,key,cls="")=>`<button type="button" data-tk="state" data-id="${key}" class="${cls} ${(q.state||"")===key?"active":""}">${text}<strong>${num}</strong></button>`;
            root.innerHTML=`<header><div><b>入库票证台账</b><span>按到货日核对 · 有效期预警截至 ${esc(data.today)}</span></div>
                <div>${btn("refresh","刷新")}${data.can_export?btn("export","导出台账","","primary"):""}</div></header>
                <div class="oh-summary">
                    ${tile("登记票证",s.count+'<i>份</i>',"")}
                    <div class="oh-money" title="已满足项 / 应提供项。每个食材批次按规则要求的票证类型去重。照片、无有效规则的项目不计入。">票证完整率<strong>${rate(s)}<i>${s.met} / ${s.required} 项</i></strong></div>
                    ${tile("缺失项",s.missing,"缺失","bad")}${tile("30 天内到期",s.soon,"即将到期","warn")}${tile("已过期",s.expired,"已过期","bad")}${tile("核对异常",s.alerts,"异常","warn")}
                </div>
                <form>
                    ${select("area","全部区划",pairs(areas),q.area)}${select("company","全部学校",choice.schools,q.company)}
                    ${select("site","全部食堂",choice.sites,q.site)}${input("supplier","供应商名称或编码")}${input("item","食材名称或编码")}${input("receipt","入库单号")}
                    ${select("kind","全部票证及照片",pairs(data.kinds),q.kind)}${input("number","票证编号")}
                    <div class="oh-period"><label>入库日期<input type="date" name="start" value="${esc(q.start||"")}"></label><label>至<input type="date" name="end" value="${esc(q.end||"")}"></label></div>
                    ${select("state","全部状态",pairs(data.states),q.state)}
                    <div class="oh-actions">${btn("reset","重置")}<button type="submit" class="primary">查询</button></div>
                </form>
                <div class="tk-tabs"></div><div class="oh-scroll"></div><footer></footer><dialog class="tk-detail" aria-label="票证详情"></dialog>`;
            $("form").onsubmit=e=>{
                e.preventDefault();
                const next=Object.fromEntries(new FormData(e.currentTarget));
                if(next.start&&next.end&&next.start>next.end)return frappe.show_alert({message:"请核对入库日期范围",indicator:"orange"});
                if(q.enterprise&&q.supplier===next.supplier)next.enterprise=q.enterprise;
                filters=next;group=0;load();
            };
            $(".tk-detail").oncancel=()=>{current=null;rev++;};
            results();
        }
        const summaries=()=>group===1?data.school_totals:data.vendor_totals;
        function results(){
            const tabs=["票证记录 "+data.total,"按学校 "+data.school_totals.length,"按供应商 "+data.vendor_totals.length];
            $(".tk-tabs").innerHTML=`<div>${tabs.map((t,i)=>btn("group",t,i,i===group?"active":"")).join("")}</div>
                <div>${btn("state","规则待核对 "+data.stats.unknown,"待核对","link")}<span>照片 ${data.stats.photos} 张 · 状态仅筛选记录</span></div>`;
            const list=group?summaries():data.rows;
            const total=group?list.length:data.total,position=group?summaryPage:data.page;
            const rows=group?list.slice((position-1)*size,position*size):list;
            $(".oh-scroll").innerHTML=!rows.length?empty(data.schools.length?"暂无符合条件的入库票证或核对项":"暂无已授权学校"):group?
                table([group===1?"学校":"供应商","票证份数","满足 / 应提供","完整率","缺失","即将到期","已过期","异常","规则待核对","操作"],
                rows.map((r,i)=>[esc(r.title),r.count,r.met+" / "+r.required,rate(r),r.missing,r.soon,r.expired,r.alerts,r.unknown,btn("view","查看记录",i,"view")]),true):
                table(["票证 / 编号","学校 / 食堂","供应商","入库单 / 日期","食材 / 批号","到货日核对","有效期至","操作"],
                    rows.map((r,i)=>[btn("view",r.kind,i,"link")+small(r.number||(!r.actual?"待核对项":"—")),
                        esc(r.school)+small(r.canteen),esc(r.supplier),esc(r.receipt)+small(r.day),
                        esc(r.ingredients.slice(0,2).join("、")+(r.ingredients.length>2?" 等 "+r.ingredients.length+" 种":"")||r.code||"整批")+small(r.lot||"整批"),
                        tag(r.state)+(r.issues.length?small(r.issues[0]):r.required?small("覆盖 "+r.met+" 项"):""),
                        r.until?esc(r.until)+small(r.expiry):"—",btn("view","详情",i,"view")]),true);
            $("footer").innerHTML=`<span>共 ${total} 条 · 完整率按食材批次计算，照片和规则待核对项除外</span><div>
                ${select("size","每页条数",[10,20,50,100].map(id=>({id,title:"每页 "+id+" 条"})),size)}
                ${btn("page","上一页",position-1,"",position<=1)}<b>${position} / ${pages(total,size)}</b>${btn("page","下一页",position+1,"",position>=pages(total,size))}</div>`;
        }
        async function load(p=1){
            close();const id=++seq;data=null;summaryPage=1;
            root.innerHTML=empty("正在核对票证和验收规则…");
            try{
                const d=await call("listing",{filters:JSON.stringify(filters),page:p,size});
                if(seq!==id||!root.isConnected)return;
                data=d;render();
            }catch{if(seq===id)root.innerHTML=empty("无法读取票证，请核对筛选条件和学校授权。")+btn("reset","重试");}
        }
        function trace(d){
            const original=d.file?btn("proof",d.download?"预览 / 下载原件":"预览原件","","primary"):
                d.available?"未授权查看原件":d.actual?"未找到已绑定的私有原件":"";
            const history=d.history.length?table(["操作时间","操作人","操作"],d.history.map(h=>[esc(time(h.when)),esc(h.person),esc(h.op)])):small("暂无操作记录");
            const lines=d.lines.length?table(["食材 / 编码","批号或追溯号","合格量","生产日期","到期日期"],d.lines.map(i=>[esc(i.title)+small(i.code),esc(i.lot||i.trace),esc(i.qty)+" "+esc(i.unit),esc(i.made),esc(i.expires)])):small("暂无可核实的关联食材");
            const requirements=d.basis.map(r=>[r.code,r.batch,r.matching?"要求同批次":"",r.expiry?"要求有效期":""].filter(Boolean).join(" · "));
            return `<header><div><b>${esc(d.kind)}</b>${tag(d.state)}</div>${btn("close","关闭")}</header>
              <div class="oh-info">${[["票证编号",d.number],["有效期至",d.until||"—"],["当前状态",d.expiry],["学校 / 食堂",d.school+" · "+d.canteen],["供应商",d.supplier],["上传时间",time(d.added)]].map(([k,v])=>`<div>${small(k)}<b>${esc(v)}</b></div>`).join("")}</div>
              <div class="oh-content">
                <div class="oh-filter"><div>${tag(d.expiry)} ${esc(d.issues.join("，")||(d.required?"已满足 "+d.met+" / "+d.required+" 项":"无额外核对项"))}</div>${original}</div>
                <h4>到货日核对</h4>${small("到货 "+time(d.arrived)+" · 食堂规则 "+(d.policy||"待核对"))}
                ${requirements.map(s=>small(s)).join("")}
                <h4>关联食材（${d.lines.length}）</h4>${lines}
                <h4>关联业务</h4><div class="tk-links">
                <div>${small("入库单 · "+d.day)}${d.can_receipt?btn("receipt",d.receipt,d.receipt,"link"):esc(d.receipt)}</div>
                <div>${small("采购订单")}${d.order&&d.can_order?btn("order",d.order,d.order,"link"):esc(d.order)}</div>
                <div>${small("配送批次")}${esc(d.delivery)}</div><div>${small("验收单")}${esc(d.inspection)}</div></div>
                ${small("验收人 "+(d.inspector||"—")+" · 复核人 "+(d.reviewer||"—")+" · "+time(d.checked))}
                <h4>操作记录</h4>${history}
              </div>`;
        }
        async function view(i){
            if(group){
                const item=summaries()[(summaryPage-1)*size+i];
                filters=group===1?{...filters,company:item.id,state:""}:{...filters,enterprise:item.id,supplier:item.title,state:""};
                group=0;return load();
            }
            const dialog=$(".tk-detail"),ticket=data.rows[i],id=++rev;
            dialog.innerHTML=btn("close","关闭")+empty("正在核实入库来源…");dialog.showModal();
            try{
                const d=await call("detail",{name:ticket.receipt,key:ticket.id});
                if(rev!==id||!dialog.open)return;
                current=d;dialog.innerHTML=trace(d);
            }catch{if(rev===id)dialog.innerHTML=btn("close","关闭")+empty("详情不可用，请刷新后核对学校权限。");}
        }
        async function transfer(b,op){
            b.disabled=true;
            const id=seq,version=rev;
            try{
                if(op==="proof"){
                    await frappe.require("/assets/tongjianyun/js/receipt_proof.js?v=20261218.1.js");
                    if(id===seq&&rev===version&&current){
                        window.tjyReceiptProof.open(root,{name:current.receipt,key:current.file,action:"tickets"},current.download);
                    }
                    return;
                }
                const csv=await call("download",{filters:JSON.stringify(filters)});
                if(seq!==id)return;
                const a=document.createElement("a");a.download="入库票证台账.csv";
                a.href=URL.createObjectURL(new Blob(["\ufeff",csv],{type:"text/csv;charset=utf-8"}));
                a.click();setTimeout(()=>URL.revokeObjectURL(a.href),4000);
            }catch{frappe.show_alert({message:"操作失败，请核对文件及权限。",indicator:"orange"});}
            finally{b.disabled=false;}
        }
        root.addEventListener("change",e=>{
            const t=e.target;
            if(t.name==="size"&&t.value){size=Number(t.value);return load();}
            if(t.name==="area"||t.name==="company"){
                const f=$("form").elements;
                const choice=targets(data,f.area.value,t.name==="area"?"":f.company.value);
                if(t.name==="area")f.company.outerHTML=select("company","全部学校",choice.schools,"");
                f.site.outerHTML=select("site","全部食堂",choice.sites,"");
            }
        });
        root.addEventListener("click",e=>{
            const b=e.target.closest("[data-tk]"),row=e.target.closest("[data-row]");
            if(!b){if(row)view(Number(row.dataset.row));return;}
            const {tk,id}=b.dataset;
            if(tk==="refresh")return load(data.page);
            if(tk==="reset"){filters={};group=0;return load();}
            if(tk==="close")return close();
            if(tk==="group"){group=Number(id);summaryPage=1;results();return;}
            if(tk==="page"){if(group){summaryPage=Number(id);results();}else load(Number(id));return;}
            if(tk==="state"){const f=$("form");f.elements.state.value=f.elements.state.value===id?"":id;return f.requestSubmit();}
            if(tk==="view")return view(Number(id));
            if(tk==="receipt"||tk==="order"){close();return frappe.tjySuite.regionalJump(tk==="order"?"历史采购订单":"入库单监管",{[tk]:id});}
            if(tk==="proof"||tk==="export")return transfer(b,tk);
        });
        frappe.router?.on("change",()=>{if(!frappe.get_route().includes(route)){seq++;close();data=null;root.replaceChildren();}});
        wrapper.refreshTickets=()=>{
            const jump=frappe.tjySuite?.takeRegional?.(route);
            if(jump){filters={receipt:jump.receipt||"",company:jump.school||""};group=0;}
            return load();
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshTickets();
})();
