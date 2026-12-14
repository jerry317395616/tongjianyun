/* One publication surface for the list, approved week and personal work queue. */
(() => {
    "use strict";
    const type="Tongjianyun Meal Publication", base="tongjianyun.canteen_ops.publication_board.";
    const esc=v=>frappe.utils.escape_html(String(v??""));
    const btn=(id,label,style="",value="")=>`<button type="button" class="${style}" data-op="${id}" data-value="${esc(value)}">${esc(label)}</button>`;
    const opt=(id,title,selected)=>`<option value="${esc(id)}" ${id===selected?"selected":""}>${esc(title)}</option>`;
    const rpc=async(method,args={},write=false)=>(await frappe.call({method:base+method,args,type:write?"POST":"GET",silent:true})).message;
    const link=key=>location.origin+"/meal_family?key="+encodeURIComponent(key);
    const field=(k,label,text,disabled=false)=>`<label>${label}${k==="operator_name"?
        `<input name="${k}" maxlength="140" ${disabled?"readonly":""} value="${esc(text)}">`:
        `<textarea name="${k}" maxlength="2000" rows="3" ${disabled?"readonly":""}>${esc(text)}</textarea>`}</label>`;
    const fields=(v,locked)=>field("operator_name","公开供餐单位",v.operator_name??v.operator,locked)+
        field("origins","公开食材来源",v.origins,locked)+field("additives","食品添加剂采购及使用说明",v.additives,locked);
    const info=root=>Object.fromEntries(["operator_name","origins","additives"].map(k=>[k,root.querySelector('[name="'+k+'"]').value.trim()]));
    const statuses=["全部","待公示","草稿","已公示","已变更","已撤回"];
    function warn(e){
        let message=e?.message;
        try{message=JSON.parse(JSON.parse(e._server_messages)[0]).message;}catch{}
        return message&&!message.includes("Traceback")?message:"操作未完成，请检查权限及数据后重试。";
    }
    function drawer(title,after){
        const el=document.createElement("dialog");
        el.className="tpub tp-drawer";
        el.setAttribute("aria-label",title);
        el.innerHTML=`<header><h2>${esc(title)}</h2>${btn("back","关闭","subtle")}</header>
            <div class="tp-warning" role="alert" hidden></div><div class="tp-pane"></div><footer></footer>`;
        document.body.append(el);
        el.showModal();
        const $=s=>el.querySelector(s);
        let busy=false, changed=false, dirty=false;
        const close=()=>{if(!busy&&(!dirty||window.confirm("放弃未保存的修改？")))el.close();};
        const error=t=>{$(".tp-warning").hidden=!t;$(".tp-warning").textContent=t||"";};
        const ctx={el,$,error,changed(){changed=true;dirty=false;},handle:null};
        el.addEventListener("input",()=>{dirty=true;error("");});
        el.oncancel=e=>{e.preventDefault();close();};
        el.onclose=()=>{el.remove();if(changed)after?.();};
        el.onclick=async e=>{
            const trigger=e.target.closest("[data-op]");
            if(!trigger||busy)return;
            const {op,value}=trigger.dataset;
            if(op==="back")return close();
            busy=true;trigger.disabled=true;error("");
            try{await ctx.handle?.(op,value);}
            catch(e){error(warn(e));}
            finally{busy=false;trigger.disabled=false;}
        };
        return ctx;
    }
    async function sharing(op,key,name,site){
        if(!key)throw Error("请先完成发布或启用固定二维码。");
        if(op==="qr"){
            const path=site?base+"fixed_qr?canteen="+encodeURIComponent(site):
                "tongjianyun.canteen_ops.family_menu.download_qr?name="+encodeURIComponent(name);
            window.location.assign("/api/method/"+path);
        }
        if(op==="view")window.open(link(key),"_blank","noopener,noreferrer");
        if(op==="copy"){
            try{await navigator.clipboard.writeText(link(key));frappe.show_alert("链接已复制，请按园方要求分享。");}
            catch{window.prompt("请复制家长链接",link(key));}
        }
    }
    function history(rows){
        return [...rows].reverse().map(h=>`<section><strong>第 ${h.version} 版 · ${esc(h.at)}</strong>
            <p>${esc(h.notice)}</p>${h.changes.map(c=>`<p>${esc(c.day+" "+c.slot)}　${esc(c.before)} → ${esc(c.after)}</p>`).join("")}</section>`).join("")||"<p>暂无调整记录</p>";
    }
    function show(ctx,d){
        const {$,el}=ctx, published=d.state===1, indoor=!!d.meal_week;
        const label=d.state===2?"已撤回":published?(d.revision>1?"已变更":"已公示"):d.name?"草稿":"待公示";
        const stages=indoor?["食谱编排","审核通过","公示确认","已发布"]:["供餐方菜单","份数核对","公示确认","已发布"];
        const preview=()=>{const v=info(el);window.tjyFamilyMenu.render($(".tp-preview"),{...d,...v,operator:v.operator_name});};
        const dates=[...new Set(d.meals.map(m=>m.date))].sort();
        const count=new Set(d.meals.map(m=>m.date+"|"+m.slot)).size;
        $(".tp-pane").innerHTML=`<div class="tp-lead"><h3>${esc(d.site)} <em class="s${statuses.indexOf(label)}">${label}</em></h3>
            <p>${esc(d.company)}　${d.start} 起 · ${dates.length} 天 ${count} 餐${d.revision?" · 第 "+d.revision+" 版":""}</p>
            <div class="tp-steps">${stages.map((t,i)=>`<div class="${published||i<2?"ok":!d.state&&i===2?"live":""}"><i>${published||i<2?"✓":i+1}</i>${t}</div>`).join("")}</div></div>
            <nav>${["公示内容","家长预览","变更记录 "+d.history.length,"反馈 "+d.feedback.length].map((t,i)=>btn("tab",t,i?"":"selected",i)).join("")}</nav>
            <div data-tab="0">
              ${d.withdrawal?`<p>撤回原因　${esc(d.withdrawal)}</p>`:""}
              <section><h4>${d.state?"公示信息":"发布前检查"}</h4><div class="tp-checks"></div></section>
              <section><h4>公开供餐信息</h4>${!d.editable&&!d.state?"<p>当前为只读预览。请由保健医生或获授权的园务负责人核对发布。</p>":""}${fields(d,!d.editable)}
              ${d.suppliers.length?`<p>关联订单供应商（仅园内参考）　${esc(d.suppliers.join("、"))}</p>`:""}
              ${d.editable?'<small>请按本周实际情况核对来源与添加剂说明。此处内容将对持码人公开。</small>':""}</section>
              <section><h4>供餐菜单</h4>${dates.map(day=>`<details><summary>${day}　${new Set(d.meals.filter(m=>m.date===day).map(m=>m.slot)).size} 餐</summary>
              ${d.meals.filter(m=>m.date===day).map(m=>`<p>${esc(m.slot)}　${esc(m.stopped?"本餐停供":m.menu)}</p>`).join("")}</details>`).join("")}
              ${d.name?btn("source",indoor?"查看公示原单":"核对配送份数与原单","link"):""}</section>
            </div>
            <div data-tab="1" class="tp-preview" hidden></div>
            <div data-tab="2" hidden>${history(d.history)}</div>
            <div data-tab="3" hidden>${d.feedback.map((f,i)=>`<section><strong>${esc(f.category)} · ${f.docstatus?"已答复":"待处理"}</strong>
                <small>${esc(f.service_date)}　${esc(f.menu_detail)}</small><p>${esc(f.opinion)}</p>
                ${f.reply?`<p>园方答复　${esc(f.reply)}</p>`:""}${btn("opinion","查看与处理","link",i)}</section>`).join("")||"<p>暂无可查看的反馈</p>"}</div>`;
        $("footer").innerHTML=published?(d.can_withdraw?btn("withdraw","撤回","danger"):"")+
            btn("view","家长版 / 打印")+btn("qr","下载二维码")+btn("copy","复制家长链接","prime"):
            (d.editable?btn("save","保存草稿"):"")+btn("tab","家长预览","",1)+(d.can_publish?btn("publish","确认发布","prime"):"");
        const check=()=>{
            const v=info(el);
            const checks=[[indoor?"已审核周食谱":"园外供餐菜单",indoor||count>0],
                ["餐次已填写",count>0&&d.meals.every(m=>m.stopped||m.menu?.trim())],
                ["供餐单位",v.operator_name],["食材来源",v.origins],["添加剂说明",v.additives]];
            $(".tp-checks").innerHTML=checks.map(([k,ok])=>`<span class="${ok?"ok":"missing"}">${ok?"✓":"○"} ${k}${ok?"":"待补充"}</span>`).join("");
            return checks.every(r=>r[1]);
        };
        check();el.oninput=check;
        ctx.handle=async(op,value)=>{
            if(op==="tab"){
                if(value==="1")preview();
                el.querySelectorAll("[data-tab]").forEach(p=>p.hidden=p.dataset.tab!==value);
                el.querySelectorAll("nav button").forEach(b=>b.classList.toggle("selected",b.dataset.value===value));
                $(".tp-pane").scrollTop=0;
            }else if(op==="save"||op==="publish"){
                if(op==="publish"){
                    if(!check())throw Error("请先补齐发布前检查中的内容。");
                    if(!window.confirm("已核实供餐单位、食材来源和添加剂说明，确认公开 "+d.start+" 当周的食谱？持有适用链接或二维码的人都能查看。"))return;
                }
                const name=await rpc("save",{name:d.name,meal_week:d.meal_week||"",info:info(el),digest:d.digest,
                    version:d.version,publish:op==="publish"?1:0},true);
                ctx.changed();
                $("footer").innerHTML="";
                $(".tp-pane").textContent=op==="save"?"草稿已保存":"已发布";
                show(ctx,await rpc("detail",{name}));
                frappe.show_alert(op==="save"?"已保存草稿":"食谱已公示");
            }else if(op==="withdraw"){
                const reason=window.prompt("撤回后该周链接立即失效。请填写撤回原因。");
                if(!reason?.trim())return;
                await rpc("withdraw",{name:d.name,version:d.version,reason},true);
                ctx.changed();el.close();frappe.show_alert("已撤回公示");
            }else if(op==="source"||op==="opinion"){
                el.close();
                return frappe.set_route("Form",op==="source"?type:"Tongjianyun Meal Family Opinion",
                    op==="source"?d.name:d.feedback[Number(value)].name);
            }else return sharing(op,d.key,d.name);
        };
    }
    async function open({name="",meal_week="",after}){
        const d=await rpc("detail",{name,meal_week});
        const ctx=drawer("食谱公示详情",after);
        show(ctx,d);
    }
    async function config(siteName,sites,after){
        const ctx=drawer("公示设置与固定二维码",after);
        const {$,el}=ctx;
        async function load(id){
            const cfg=await rpc("settings",{canteen:id});
            $(".tp-pane").innerHTML=`<label>食堂<select name="site">${sites.map(s=>opt(s.name,s.canteen_name,id)).join("")}</select></label>
            <section><h4>固定二维码</h4><label>展示范围<select name="mode">${["关闭","仅本周","本周优先，可预告下周"].map(m=>opt(m,m,cfg.mode)).join("")}</select></label>
            <p>仅展示已公示菜单。本周优先时，若本周未公示则展示下周。关闭或重置后原固定码失效，单周链接独立管理。</p>
            ${cfg.key?btn("copy","复制固定链接")+btn("qr","下载固定码")+btn("rotate","重置","danger"):""}</section>
            <section><h4>新公示默认信息</h4>${fields(cfg,false)}<small>只带入新草稿，发布前仍需按本周实际情况核对。</small></section>
            <details><summary>最近配置记录</summary>${cfg.log.map(r=>`<p>${esc(r.at+" · "+r.user+" · "+r.mode)}${r.rotated?" · 已重置":""}</p>`).join("")||"暂无记录"}</details>`;
            $("footer").innerHTML=btn("back","取消")+btn("apply","保存设置","prime");
            $('[name="site"]').onchange=async e=>{
                const selector=e.target;
                selector.disabled=true;
                $("footer").hidden=true;
                try{await load(selector.value);}
                catch(err){selector.value=id;ctx.error(warn(err));}
                finally{selector.disabled=false;$("footer").hidden=false;}
            };
            ctx.handle=async op=>{
                if(op==="apply"||op==="rotate"){
                    const mode=$('[name="mode"]').value;
                    if((mode!==cfg.mode||op==="rotate")&&!window.confirm("确认变更固定二维码？配置生效后，持码人可查看所选范围的公示。关闭或重置会使旧码失效。"))return;
                    await rpc("configure",{canteen:id,version:cfg.version,mode,info:info(el),rotate:op==="rotate"?1:0},true);
                    ctx.changed();await load(id);frappe.show_alert("设置已保存");
                }else return sharing(op,cfg.key,null,id);
            };
        }
        try{await load(siteName);}catch(e){ctx.error(warn(e));}
    }
    const views=new WeakMap();
    const active=()=>frappe.get_route()[0]==="List"&&frappe.get_route()[1]===type&&(!frappe.get_route()[2]||frappe.get_route()[2]==="List");
    let current;
    function fit(){
        if(current)current.root.style.height=Math.max(370,window.innerHeight-current.root.getBoundingClientRect().top-12)+"px";
    }
    function draw(v){
        const {data,q,$}=v;
        const filtered=data.items.filter(r=>(!q.site||q.site===r.canteen)&&(!q.from||q.from<=r.week)&&(!q.to||r.week<=q.to)&&
          (!q.query||[r.week,r.site,r.company,r.operator,r.title,r.meal_week].join(" ").toLowerCase().includes(q.query)));
        const count=state=>filtered.filter(r=>state===r.status).length;
        const cards=[["待发布",count("待公示")+count("草稿")],["已发布",count("已公示")+count("已变更")],["公示变更",count("已变更")],
            [data.can_feedback?"家长反馈":"浏览次数",filtered.reduce((n,r)=>n+(data.can_feedback?r.feedback:r.views),0)]];
        $(".tp-stats").innerHTML=cards.map(([label,n],i)=>`<button type="button" data-op="stat" data-value="${i}" aria-pressed="${q.stat===i}">
            <i>${frappe.utils.icon(["clock","check","edit","message-circle"][i],"sm")}</i>${label}<strong>${n}</strong></button>`).join("");
        const matches=[r=>r.status==="待公示"||r.status==="草稿",r=>r.status==="已公示"||r.status==="已变更",
            r=>r.status==="已变更",r=>data.can_feedback?r.feedback:r.views];
        const rows=filtered.filter(r=>q.stat>=0?matches[q.stat](r):q.status==="全部"||r.status===q.status);
        $(".tp-tabs").innerHTML=statuses.map((s,i)=>btn("status",s+" "+(i?count(s):filtered.length),q.stat<0&&s===q.status?"selected":"",s)).join("");
        const pages=Math.max(1,Math.ceil(rows.length/q.size));
        q.page=Math.min(q.page,pages);
        $(".tp-results tbody").innerHTML=rows.slice((q.page-1)*q.size,q.page*q.size).map(r=>{
            const live=["已公示","已变更"].includes(r.status);
            const index=data.items.indexOf(r);
            const title=r.week===data.monday?"本周食谱":r.week===frappe.datetime.add_days(data.monday,7)?"下周食谱":"周食谱";
            return `<tr><td>${btn("detail",title+" · "+r.week,"link",index)}<small>${esc(r.title||r.meal_week||"园外供餐")}</small></td>
                <td>${esc(r.site)}<small>${esc(r.company)}</small></td><td><em class="s${statuses.indexOf(r.status)}">${r.status}</em></td>
                <td>${esc(r.at||"—")}</td><td>${r.version?"V"+r.version:"—"}</td><td>${live||r.views?r.views:"—"}</td>
                <td>${data.can_feedback?r.feedback:"—"}</td><td>${btn("detail",live||r.status==="已撤回"||!data.create?"查看":"核对","link",index)}${live?btn("share","分享","link",index):""}</td></tr>`;
        }).join("")||'<tr><td colspan="8" class="tp-empty">暂无匹配的公示，请核对筛选条件或先完成周食谱审核。</td></tr>';
        $(".tp-count").textContent="共 "+rows.length+" 份公示";
        $(".tp-page").textContent=q.page+" / "+pages;
        $('[data-op="prev"]').disabled=q.page<=1;$('[data-op="next"]').disabled=q.page>=pages;
    }
    function setup(list){
        const root=document.createElement("section"), $=s=>root.querySelector(s);
        root.className="tpub tp-list";
        list.page.main.prepend(root);
        const v={list,root,$,q:{site:"",status:"全部",stat:-1,page:1,size:10},seq:0};
        views.set(list,v);
        root.oninput=e=>{
            if(!e.target.name)return;
            v.q[e.target.name]=e.target.name==="size"?Number(e.target.value):e.target.value.trim().toLowerCase();
            if(e.target.name==="site")v.q.site=e.target.value;
            v.q.page=1;draw(v);
        };
        root.onclick=async e=>{
            const b=e.target.closest("[data-op]");
            if(!b||b.disabled)return;
            const {op,value}=b.dataset,{q,data}=v;
            const after=()=>refresh(list);
            try{
                if(op==="retry")return after();
                if(op==="config")return await config(q.site||data.sites[0].name,data.sites,after);
                if(op==="new"){
                    const choices=data.items.filter(r=>(!q.site||q.site===r.canteen)&&["草稿","待公示"].includes(r.status));
                    const outside=data.sites.filter(s=>s.service_mode==="园外供餐"&&(!q.site||q.site===s.name));
                    if(!choices.length&&!outside.length)return frappe.msgprint("当前没有未公示的已审核食谱。请先审核周食谱或查看已有公示。");
                    const ctx=drawer("选择公示食谱");
                    ctx.$(".tp-pane").innerHTML=choices.map((r,i)=>btn("pick",r.week+" · "+r.site+" · "+r.status,"tp-pick",i)).join("")+
                        outside.map((s,i)=>btn("outside","＋ 登记园外菜单 · "+s.canteen_name,"tp-pick",i)).join("");
                    ctx.handle=async(k,i)=>{
                        ctx.el.close();
                        if(k==="outside"){
                            const s=outside[i];return frappe.new_doc(type,{canteen:s.name,company:s.company,week_start:data.monday});
                        }
                        const r=choices[i];await open({name:r.name,meal_week:r.meal_week,after});
                    };
                    return;
                }
                if(op==="detail"||op==="share"){
                    const r=data.items[Number(value)];
                    if(op==="share"){const d=await rpc("detail",{name:r.name});return await sharing("copy",d.key);}
                    return await open({name:r.name,meal_week:r.meal_week||"",after});
                }
                if(op==="status"){q.stat=-1;q.status=value;}
                if(op==="stat")q.stat=q.stat===Number(value)?-1:Number(value);
                if(op==="clear"){Object.assign(q,{site:"",status:"全部",query:"",from:"",to:"",stat:-1});root.querySelectorAll(".tp-tools [name]").forEach(el=>el.value="");}
                q.page=op==="prev"?q.page-1:op==="next"?q.page+1:1;
                draw(v);
            }catch(error){frappe.msgprint(esc(warn(error)));}
        };
        return v;
    }
    async function refresh(list){
        if(!active())return;
        if(current&&current.list!==list)detach();
        const v=views.get(list)||setup(list),seq=++v.seq;
        current=v;
        list.page.wrapper.addClass("tp-page-host");list.page.main.addClass("tp-list-host");v.root.hidden=false;
        fit();window.addEventListener("resize",fit);
        try{
            const data=await rpc("board");
            if(current!==v||v.seq!==seq)return;
            v.data=data;
            const {q}=v;
            const filters=JSON.stringify(list.get_filters_for_args());
            if(filters!==v.filters){
                q.site=q.from=q.to="";
                for(const [,k,op,val] of list.get_filters_for_args()){
                    if(k==="canteen"&&op==="=")q.site=val;
                    if(k==="week_start"&&op==="=")q.from=q.to=val;
                }
                v.filters=filters;
            }
            v.root.innerHTML=`<div class="tp-head"><h2>食谱公示</h2><span>审核后核对公开信息，发布给家长</span>
                ${data.manager&&data.sites.length?btn("config","公示设置与固定码"):""}
                ${data.create?btn("new","＋ 新建公示","prime"):""}</div>
                <div class="tp-stats"></div>
                <div class="tp-table">
                <div class="tp-tools"><input type="search" name="query" placeholder="搜索食谱、园所或供餐单位" value="${esc(q.query)}">
                <select name="site" aria-label="选择食堂"><option value="">全部食堂</option>${data.sites.map(s=>opt(s.name,s.canteen_name,q.site)).join("")}</select>
                <label>供餐周一 <input type="date" name="from" value="${esc(q.from)}"> 至 <input type="date" name="to" value="${esc(q.to)}"></label>${btn("clear","重置","link")}</div>
                <nav class="tp-tabs"></nav><div class="tp-results"><table><thead><tr>${["供餐周","食堂","公示状态","发布时间","版本","浏览","反馈","操作"].map(t=>`<th>${t}</th>`).join("")}</tr></thead><tbody></tbody></table></div>
                <footer><span class="tp-count"></span><select name="size" aria-label="每页条数">${[10,20,50].map(n=>opt(n,"每页 "+n+" 条",q.size)).join("")}</select>
                ${btn("prev","‹")}<span class="tp-page"></span>${btn("next","›")}</footer></div>`;
            draw(v);fit();requestAnimationFrame(fit);
        }catch(e){v.root.innerHTML=`<p>${esc(warn(e))} ${btn("retry","重新读取")}</p>`;}
    }
    function detach(){
        if(!current)return;
        current.seq++;current.root.hidden=true;
        current.list.page.main.removeClass("tp-list-host");
        current.list.page.wrapper.removeClass("tp-page-host");
        current=null;window.removeEventListener("resize",fit);
    }
    frappe.router.on("change",()=>{if(!active())detach();});
    frappe.tjyPublication={refresh,open};
})();
