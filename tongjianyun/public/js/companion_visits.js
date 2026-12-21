(()=>{
    "use strict";
    const REGION="regional-companions",FAMILY="meal_parent";
    const TABS={"":"陪餐记录",bookings:"陪餐预约",analysis:"陪餐执行分析",issues:"陪餐异常与整改"};
    const MEALS=["早餐","早点","午餐","午点","晚餐"];
    const kinds=["园务负责人","教职工","家长","监管人员","童健云管理员","校内登记"];
    const bookingStates=["待审核","已通过","已签到","已完成","已驳回","已取消","已过期","未到场","未评价","评价已撤销"];
    const results=["满意","需改进","发现食品安全问题"];
    const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"})[c]);
    const plus=(day,n)=>{
        const d=new Date(day+"T00:00:00Z");d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10);
    };
    const key=r=>JSON.stringify([r.site,r.day,r.meal]);
    function metrics(analysis,records,bookings){
        const sum=k=>analysis.reduce((v,r)=>v+r[k],0);
        const required=sum("required"),done=sum("done"),unknown=sum("unknown");
        return {required,done,missing:required-done,unknown,rate:required&&!unknown?(done*100/required).toFixed(1)+"%":"—",
            pending:bookings.filter(r=>r.status==="待审核").length,issues:records.filter(r=>r.unresolved).length};
    }
    const status=r=>r.unknown?"规则待核对":r.missing?"缺陪餐":r.done?"已完成":r.served?"不要求":"待供餐";
    const progress=r=>r.evaluation==="满意"?"无异常":!r.findings.length?"待发起整改":r.unresolved?
        (r.findings.some(f=>f.status==="待整改")?"待整改":"待复核"):"已销项";
    const panel=path=>Object.hasOwn(TABS,path[1])?path[1]:"";
    const ref=(mode,r)=>({mode,site:r.site,day:r.day,meal:r.meal,version:r.version||"",id:r.id||""});
    if(typeof module!=="undefined"&&module.exports)module.exports={metrics,status,progress,panel,plus,TABS,ref};
    if(typeof window==="undefined")return;

    async function rpc(method,args){
        const post=["change","media","code"].includes(method);
        const fields=new URLSearchParams(Object.entries(args).map(([k,v])=>[k,typeof v==="object"?JSON.stringify(v):v]));
        const res=await fetch("/api/method/tongjianyun.tongjianyun_supervision.companions."+method+(post?"":"?"+fields),
            {method:post?"POST":"GET",credentials:"same-origin",cache:"no-store",
             headers:{"X-Frappe-CSRF-Token":window.frappe?.csrf_token||window.csrf_token||""},body:post?fields:undefined});
        const data=await res.json().catch(()=>null);
        if(!res.ok||!data||data.exc){
            let hint;
            try{
                const last=JSON.parse(data?._server_messages||"[]").at(-1);
                hint=(typeof last==="string"?JSON.parse(last):last)?.message;
            }catch{}
            throw new Error(hint||(res.status===403?"请核对登录状态与学校授权。":"操作未完成，请刷新并核对最新状态。"));
        }
        return data.message;
    }
    function mount(root,mode,page){
        const family=mode===FAMILY,region=mode===REGION;
        root.className="tjy-visits"+(family?" cv-family":"");
        const $=selector=>root.querySelector(selector);
        const button=(a,label,id="",cls="",disabled=false)=>`<button type="button" class="${cls}" data-act="${a}" data-id="${esc(id)}" ${disabled?"disabled":""}>${esc(label)}</button>`;
        const select=(name,items,label,current)=>`<select name="${name}" aria-label="${label}">
            <option value="">${label}</option>${items.map(item=>{
                const [id,title]=Array.isArray(item)?item:[item,item];
                return `<option value="${esc(id)}" ${current===id?"selected":""}>${esc(title)}</option>`;
            }).join("")}</select>`;
        const tag=v=>`<span class="cv-tag ${["满意","已完成","已签到","已通过","已销项","无异常"].includes(v)?"ok":
            ["待整改","待发起整改","未到场","缺陪餐","发现食品安全问题","已驳回"].includes(v)?"danger":""}">${esc(v)}</span>`;
        const fmt=v=>v?esc(String(v).slice(0,16)):"—";
        const stamp=r=>`<b>${esc(r.day)} · ${esc(r.meal)}</b><small>${esc(label(r))}</small>`;
        const label=r=>[model.schools[sites.get(r.site)?.company],sites.get(r.site)?.title].filter(Boolean).join(" · ");
        const scope=r=>(!school||sites.get(r.site)?.company===school)&&(!site||r.site===site)&&(!date||date===r.day)&&(!meal||meal===r.meal);
        const table=(headers,body,empty)=>`<table><thead><tr>${headers.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${body||
            `<tr><td colspan="${headers.length}" class="cv-empty">${esc(empty)}</td></tr>`}</tbody></table>`;
        const reset=()=>{filter="";identity="";text="";offset=0;};
        let model,sites,tab="bookings",schedule=!region,school="",site="",date="",meal="",filter="",identity="",text="",offset=0;
        let rows=[],current=null,rev=0,saving=false,mediaURL="",native="",week="",area="",notice="";
        function dispose(){if(mediaURL)URL.revokeObjectURL(mediaURL);mediaURL="";}
        function close(){
            rev++;dispose();current=null;native="";
            const d=$("dialog");if(d){d.close();d.replaceChildren();}
        }
        function clear(){
            close();root.replaceChildren();rows=[];model=sites=null;
        }
        async function load(day=week){
            clear();const id=rev;
            root.innerHTML='<div class="cv-empty" role="status">正在核对餐次和预约…</div>';
            try{
                const response=await rpc("overview",{mode,day});
                if(id!==rev)return;
                model=response;sites=new Map(model.sites.map(s=>[s.id,s]));week=model.first;
                if(!sites.has(site))site="";
                if(!Object.hasOwn(model.schools,school))school="";
                if(date&&(date<model.first||date>model.last))date="";
                if(!model.inspect&&!["bookings",""].includes(tab))tab="bookings";
                render();
            }catch(e){
                if(id===rev)root.innerHTML=`<div class="cv-empty">${esc(e.message)} ${button("refresh","重试")}</div>`;
            }
        }
        function schoolList(){
            const matches=Object.entries(model.schools).filter(([k,title])=>[k,title].some(v=>v.toLowerCase().includes(area.toLowerCase())));
            $(".cv-schools").innerHTML=button("school","全部学校","",!school?"on":"")+matches.map(([k,title])=>
                button("school",title,k,school===k?"on":"")).join("");
        }
        function render(){
            const m=model,book=tab==="bookings",calendar=book&&schedule;
            const hasRegion=region&&m.inspect;
            const tabs=m.inspect?TABS:{bookings:"我的预约","":"我的评价"};
            page?.set_title?.(region?tabs[tab]:"陪餐预约与审核");
            const options=m.sites.filter(s=>!school||s.company===school).map(s=>[s.id,school?s.title:m.schools[s.company]+" · "+s.title]);
            const filters=book?bookingStates:tab==="analysis"?["待供餐","已完成","缺陪餐","规则待核对","不要求"]:
                tab==="issues"?["待发起整改","待整改","待复核","已销项"]:results;
            root.innerHTML=`<header><nav>${Object.entries(tabs).map(([id,title])=>button("tab",title,id,id===tab?"on":"")).join("")}</nav>
                <div>${button("week","上周",-7)}${button("week","本周",0)}${button("week","下周",7)}
                <input type="date" name="jump" aria-label="选择日期" value="${esc(date||week)}">${button("refresh","刷新")}</div></header>
                ${notice?`<p class="cv-success" role="status">${esc(notice)}</p>`:""}
                <div class="cv-metrics"></div>
                <main class="${hasRegion?"regional":""}">
                ${hasRegion?`<aside><h3>管辖学校 · ${Object.keys(m.schools).length}</h3>
                <input type="search" name="schools" placeholder="搜索学校" aria-label="搜索学校" value="${esc(area)}"><div class="cv-schools"></div></aside>`:""}
                <section class="cv-list">
                  <div class="cv-tools">
                  ${book?`<nav>${button("schedule","预约日历","1",calendar?"on":"")}${button("schedule","预约列表","0",!calendar?"on":"")}</nav>`:""}
                  ${select("site",options,"全部食堂",site)}${select("meal",MEALS,"全部餐次",meal)}
                  ${!calendar?select("filter",filters,"全部状态",filter):""}
                  ${m.inspect&&!calendar&&tab!=="analysis"?select("identity",kinds,"全部身份",identity)+
                       `<input type="search" name="person" value="${esc(text)}" aria-label="搜索陪餐人" placeholder="搜索陪餐人">`:""}
                  ${button("reset","重置","","link")}</div>
                  <div class="cv-days"></div><p class="cv-note"></p><div class="cv-table"></div><footer></footer>
                </section></main><dialog></dialog>`;
            notice="";
            $("dialog").addEventListener("cancel",e=>{e.preventDefault();if(!saving)close();});
            if(hasRegion)schoolList();
            renderRows();
        }
        function renderRows(){
            const m=model,book=tab==="bookings",calendar=book&&schedule,analytics=tab==="analysis";
            const stats=metrics(m.analysis.filter(scope),m.records.filter(scope),m.bookings.filter(scope));
            const cards=m.inspect?[["应陪餐",stats.required,"required"],["已完成",stats.done,"done"],["未完成",stats.missing,"missing"],
                    ["执行率",stats.rate,"rate"],["待审核",stats.pending,"pending"],["异常待整改",stats.issues,"issues"]]:
                [["我的预约",m.bookings.filter(scope).length,"all"],["待审核",stats.pending,"pending"],["本人评价",m.records.filter(scope).length,"mine"]];
            $(".cv-metrics").innerHTML=cards.map(([title,n,k])=>`<button data-act="metric" data-id="${k}" class="${k}">
                <span>${title}</span><b>${esc(n)}</b></button>`).join("");
            $(".cv-days").innerHTML=button("day","全周","",date?"":"on")+Array.from({length:7},(_,i)=>{
                const d=plus(week,i);return button("day",(d===m.today?"今天":"周"+"一二三四五六日"[i])+" "+d.slice(5),d,d===date?"on":"");
            }).join("");
            const note=calendar?(m.manager?"先设置名额。待审核申请也占名额，0 表示暂停新预约。家长仅能预约已公示且开放的餐次。":
                    "点击可预约的餐次提交申请，审核通过后到校获取签到码。"):book?
                    "负责人审核其他人的申请。当天到校后由学校出示签到码，申请人本人签到并在确认供餐后评价。":
                    analytics?"执行率按要求陪餐的已确认实供餐次计算。多人陪餐只算一次，预约和签到均不计入完成。":
                    tab==="issues"?"仅列需改进或发现食品安全问题的评价，整改进度来自学校的监管整改单。":"仅展示已提交且本人确认的陪餐记录。";
            $(".cv-note").textContent=(date||week+" 至 "+m.last)+" · "+note+(stats.unknown?" 有 "+stats.unknown+" 个实供餐次的规则待核对。":"");
            const own=new Set(m.bookings.filter(r=>r.own&&["待审核","已通过","已签到","已完成","评价已撤销"].includes(r.status)).map(key));
            rows=(calendar?m.calendar:book?m.bookings:analytics?m.analysis:m.records).filter(r=>scope(r)&&
                (tab!=="issues"||r.evaluation!=="满意")&&(!identity||identity===r.identity)&&(!text||r.title?.toLowerCase().includes(text.toLowerCase()))&&
                (!filter||(analytics?status(r):tab==="issues"?progress(r):book?r.status:r.evaluation)===filter))
                .sort((a,b)=>(calendar||analytics?1:-1)*a.day.localeCompare(b.day)||MEALS.indexOf(a.meal)-MEALS.indexOf(b.meal));
            const size=20;
            if(offset>=rows.length)offset=0;
            const visible=rows.slice(offset,offset+size);
            const headings=calendar?["日期 / 学校食堂","供餐菜单","已占 / 名额","操作"]:book?["日期 / 学校食堂","申请人","申请时间","状态","操作"]:
                    analytics?["日期 / 学校食堂","实供","应陪餐","已完成","未完成","核对结果"]:["日期 / 学校食堂","陪餐人员","实际时间","评价","整改进度","操作"];
            const body=visible.map((r,i)=>{
                const id=offset+i;
                const who=`<b>${esc(r.title)}</b><small>${esc(r.identity)}</small>`;
                const fields=calendar?[esc(r.menu),r.capacity?r.used+" / "+r.capacity:tag("未开放"),
                    (own.has(key(r))?tag("已预约"):r.bookable?button("book","预约",id,"primary"):r.day<m.today?"已结束":r.capacity&&r.used>=r.capacity?"已满":"")+
                    (m.manager&&r.day>=m.today?button("capacity","设置名额",id,"link"):"")]:
                    book?[who,fmt(r.created),tag(r.status),button("booking",r.review?"审核":r.code?"签到码":r.signin?"签到":r.evaluate?"评价":"查看",id,"link")]:
                    analytics?[r.served,r.required,r.done,r.missing,tag(status(r))]:
                    [who,fmt(r.time),tag(r.evaluation),tag(progress(r)),button("record","详情",id,"link")];
                return `<tr>${[stamp(r),...fields].map((v,j)=>`<td data-head="${headings[j]}">${v}</td>`).join("")}</tr>`;
            }).join("");
            $(".cv-table").innerHTML=table(headings,body,calendar?m.manager?"本周未找到可设置的已审核供餐餐次。":"当前没有开放预约的餐次，请切换日期或联系学校。":"当前条件下暂无记录。");
            $(".cv-table").scrollTop=0;
            $("footer").innerHTML=`<small>共 ${rows.length} 条</small><div>${button("page","上一页",-1,"",!offset)}
                ${1+offset/size} / ${Math.max(1,Math.ceil(rows.length/size))} ${button("page","下一页",1,"",offset+size>=rows.length)}</div>`;
        }

        function drawer(title,body,actions=""){
            dispose();
            const d=$("dialog");
            d.innerHTML=`<header><strong>${esc(title)}</strong>${button("close","关闭")}</header>
                <section class="cv-content"><div class="cv-title">${stamp(current)}</div>
                ${body}<div class="cv-error" role="alert"></div></section>
                <footer>${actions||button("close","完成","","primary")}</footer>`;
            if(!d.open)d.showModal();
        }
        const submit=(action,label)=>button("save",label,action,"primary");
        function capacity(r){
            drawer("设置预约名额",`<p>${esc(r.menu)}</p><p>已占用 ${r.used} 个名额，含待审核申请。</p>
                <label>本餐名额（0 暂停，最多 100 人）<input type="number" name="capacity" min="0" max="100" value="${r.capacity}"></label>
                <label><input type="checkbox" name="parents" ${r.published&&r.parents?"checked":""} ${r.published?"":"disabled"}> 开放家长预约</label>
                <small>${r.published?"仅限本校已绑定监护人的家长。":"本餐尚未公示，公示后可开放家长预约。"}</small>`,submit("capacity","保存设置"));
        }
        function appointment(r,details){
            let body=`<h3>${esc(r.title)} · ${esc(r.identity)}　${tag(r.status)}</h3>
                <p>${esc(details.menu||"餐次已调整或停供")}</p>
                <dl><dt>提交申请</dt><dd>${fmt(r.created)}</dd><dt>审核时间</dt><dd>${fmt(r.reviewed)}</dd>
                <dt>本人签到</dt><dd>${fmt(r.checked)}</dd>${r.cancelled?"<dt>取消时间</dt><dd>"+fmt(r.cancelled)+"</dd>":""}</dl>`;
            if(details.reason)body+=`<p>驳回原因　${esc(details.reason)}</p>`;
            let actions="";
            if(r.review){
                body+='<label>驳回原因（驳回必填）<textarea name="reason" maxlength="200" rows="3"></textarea></label>';
                actions=button("save","驳回","reject")+submit("approve","审核通过");
            }
            if(r.code){
                body+='<small>确认申请人到校后，向本人出示签到码。请勿转发。</small><div class="cv-code"></div>';
                actions=button("code","现场出示签到码","","primary");
            }
            if(r.cancel)actions+=button("save","取消预约","cancel");
            if(r.signin){
                body+='<label>学校现场签到码<input name="code" maxlength="8" autocomplete="off" placeholder="请输入 8 位签到码"></label>';
                actions+=submit("signin","本人签到");
            }
            if(r.evaluate){
                if(!r.sources.length)body+='<p>本餐尚未确认实际供餐，确认后请刷新并提交评价。</p>';
                else{
                    body+=`<h3>本人陪餐评价</h3>
                        <label>已确认的供餐来源${select("source",r.sources.map(x=>[x.id,x.title]),"请选择",r.sources.length===1?r.sources[0].id:"")}</label>
                        <label>评价结果${select("evaluation",results,"请选择","")}</label>
                        <label>评价及意见<textarea name="feedback" rows="4" maxlength="500"></textarea></label>
                        <label><input type="checkbox" name="attested"> 我已参加本餐陪餐并核对记录，按当前时间登记。</label>`;
                    actions+=submit("evaluate","提交陪餐评价");
                }
            }
            drawer("陪餐预约详情",body,actions);
        }
        function record(r,details){
            native=details.native;
            const media=details.media.map(v=>button("media",v==="photo"?"查看现场照片":"查看现场视频",v)).join("");
            const issues=r.findings.map(f=>`<p>${tag(f.status)}　期限 ${esc(f.due||"未指定")}</p>`).join("");
            drawer("陪餐记录详情",`<h3>${esc(r.title)} · ${esc(r.identity)}　${tag(r.evaluation)}</h3>
                <small>实际陪餐时间 ${fmt(r.time)}</small>
                <h4>当餐食谱</h4><p>${esc(details.menu||"暂无可核对的菜单")}</p>
                <h4>评价及意见</h4><p class="cv-feedback">${esc(details.feedback)}</p>
                ${media?`<h4>现场影像</h4>${media}<div class="cv-media"></div>`:""}
                ${model.inspect?`<h4>整改跟踪</h4>${issues||tag(progress(r))}`:""}`,
                native?button("native",r.unresolved?"打开原单办理整改":"查看原始记录","","primary"):"");
        }
        async function open(a,r){
            current=r;const id=++rev;
            if(a==="capacity")return capacity(r);
            if(a==="book")return drawer("申请陪餐",`<h3>${esc(r.menu)}</h3><p>本人身份　${esc(model.identity)}</p>
                <p>提交后等待学校审核。请在预约当天到校签到，陪餐后由本人确认并填写评价。</p>`,submit("book","提交预约"));
            drawer("正在核对详情","请稍候…");
            const details=await rpc("detail",{data:{...ref(mode,r),kind:a}});
            if(id!==rev)return;
            if(a==="booking")appointment(r,details);else record(r,details);
        }
        async function save(action){
            const data={...ref(mode,current),action};
            const read=name=>$('[name="'+name+'"]')?.value.trim()||"";
            if(action==="capacity")Object.assign(data,{capacity:read("capacity"),parents:Number($("[name=parents]").checked)});
            if(action==="reject")data.reason=read("reason");
            if(action==="signin")data.code=read("code");
            if(action==="evaluate")Object.assign(data,{evaluation:read("evaluation"),feedback:read("feedback"),source:read("source"),
                attested:Number($("[name=attested]").checked)});
            if(action==="cancel"&&!window.confirm("确认取消本次预约并释放名额？"))return;
            const id=rev;
            await rpc("change",{data});
            if(id!==rev)return;
            notice=({capacity:"本餐名额已保存",book:"已提交预约，请等待学校审核",approve:"审核通过，到校后请核对签到码",
                reject:"已驳回预约",cancel:"预约已取消",signin:"签到成功，确认供餐后请提交评价",evaluate:"已提交陪餐记录与评价"})[action];
            schedule=action==="capacity";reset();
            await load();
        }
        async function serveMedia(field){
            const id=rev;
            const file=await rpc("media",{data:{...ref(mode,current),field}});
            if(id!==rev)return;
            dispose();
            if(!["image/jpeg","image/png","image/webp","video/mp4","video/webm"].includes(file.mime))throw new Error("不支持该影像格式。");
            const bytes=Uint8Array.from(atob(file.content),c=>c.charCodeAt(0));
            mediaURL=URL.createObjectURL(new Blob([bytes],{type:file.mime}));
            const el=document.createElement(field==="photo"?"img":"video");
            el.src=mediaURL;el.controls=true;el.title="陪餐现场影像";
            $(".cv-media").replaceChildren(el);
        }
        async function operate(fn,mutating=false){
            if(root.getAttribute("aria-busy")==="true")return;
            root.setAttribute("aria-busy","true");saving=mutating;
            try{
                if($(".cv-error"))$(".cv-error").textContent="";
                await fn();
            }catch(e){
                if($(".cv-error"))$(".cv-error").textContent=e.message;
            }finally{saving=false;root.removeAttribute("aria-busy");}
        }
        root.addEventListener("input",e=>{
            const el=e.target;
            if(el.name==="schools"){area=el.value;schoolList();}
            if(el.name==="person"){text=el.value.trim();offset=0;renderRows();}
        });
        root.addEventListener("change",e=>{
            const {name,value}=e.target;
            if(name==="jump"&&value){date=value;offset=0;return load(value);}
            if(name==="site")site=value;
            else if(name==="filter")filter=value;
            else if(name==="meal")meal=value;
            else if(name==="identity")identity=value;
            else return;
            offset=0;renderRows();
        });
        root.addEventListener("click",e=>{
            const b=e.target.closest("button[data-act]");
            if(!b||b.disabled)return;
            const {act:a,id}=b.dataset;
            if(a==="close"&&!saving)return close();
            if(a==="refresh")return load();
            if(!model||saving)return;
            if(a==="week"){date="";offset=0;return load(Number(id)?plus(week,Number(id)):"");}
            if(a==="day"){date=id;offset=0;return render();}
            if(a==="school"||a==="reset"){
                school=a==="reset"?"":id;site="";reset();
                if(a==="reset"){date=meal=area="";}
                return render();
            }
            if(a==="page"){offset+=Number(id)*20;return renderRows();}
            if(a==="tab"){
                reset();schedule=false;
                if(region&&tab!==id)return frappe.set_route(mode,...(id?[id]:[]));
                tab=id;return render();
            }
            if(a==="metric"){
                reset();schedule=false;
                tab=["all","pending"].includes(id)?"bookings":id==="mine"?"":id==="issues"?"issues":"analysis";
                filter=({pending:"待审核",missing:"缺陪餐",done:"已完成"})[id]||"";
                return render();
            }
            if(a==="schedule"){reset();schedule=id==="1";return render();}
            if(["record","booking","capacity","book"].includes(a))return operate(()=>open(a,rows[Number(id)]));
            if(a==="save")return operate(()=>save(id),true);
            if(a==="code")return operate(async()=>{
                const version=rev;
                const code=await rpc("code",{data:ref(mode,current)});
                if(version===rev)$(".cv-code").textContent=code;
            });
            if(a==="media")return operate(()=>serveMedia(id));
            if(a==="native"&&native){const name=native;close();frappe.set_route("Form","Tongjianyun Meal Companion",name);}
        });
        if(!family)frappe.router?.on("change",()=>{if(frappe.get_route()[0]!==mode)clear();});
        window.addEventListener("pagehide",clear);
        return {show(){
            reset();
            if(family&&root.dataset.familySite){site=root.dataset.familySite;return load(root.dataset.familyDay||"");}
            if(region){
                tab=panel(frappe.get_route());schedule=false;
                const jump=frappe.tjySuite?.takeRegional?.(mode);
                if(jump){
                    school=jump.school||"";site=meal=area="";
                    date=jump.day||"";filter=jump.filter||"";
                    return load(date);
                }
            }
            return load();
        }};
    }
    window.frappe=window.frappe||{};
    window.frappe.tjyCompanions={mount};
    const parent=document.getElementById("tjy-family-visits");
    if(parent)mount(parent,FAMILY).show();
})();
