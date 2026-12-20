(()=>{
    "use strict";
    const route="regional-video",api="tongjianyun.tongjianyun_supervision.regional_video.";
    const tabs={"":"实时视频监控",devices:"摄像头管理",status:"设备运行状态",patrol:"视频巡查记录"};
    const states={online:"在线",offline:"离线",unknown:"状态未知",unbound:"未接入",disabled:"已停用"};
    const modes=[1,4,9,16];
    function allowed(schools,view){
        return schools.filter(s=>({devices:s.video_manage,status:true,patrol:s.video_patrol||s.video_audit,"":s.video_live})[view]);
    }
    function nextGroup(rows,size,n){
        const start=(n%Math.max(1,Math.ceil(rows.length/size)))*size;
        return rows.slice(start,start+size);
    }
    const eligible=p=>["online","unknown"].includes(p.state);
    const panel=path=>path[0]===route&&Object.hasOwn(tabs,path[1])?path[1]:"";
    if(typeof module!=="undefined"&&module.exports)module.exports={allowed,nextGroup,eligible,panel};
    if(typeof frappe==="undefined")return;

    const esc=v=>frappe.utils.escape_html(String(v??"")).replaceAll('"',"&quot;").replaceAll("'","&#39;");
    const btn=(action,text,value="",cls="",disabled=false)=>`<button type="button" class="${cls}" data-action="${action}" data-value="${esc(value)}" ${disabled?"disabled":""}>${esc(text)}</button>`;
    const select=(name,title,value,choices)=>`<select name="${name}" aria-label="${esc(title)}">${choices.map(([id,t])=>`<option value="${esc(id)}" ${id===value?"selected":""}>${esc(t)}</option>`).join("")}</select>`;
    const tag=p=>`<span class="vc-status ${p.state}">${states[p.state]}</span>`;
    const cameraIcon=`<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="2" y="5" width="14" height="14" rx="3"/><path d="M16 10l6-4v12l-6-4z"/></svg>`;
    const empty=(title,note)=>`<div class="vc-empty">${cameraIcon}<b>${esc(title)}</b><small>${esc(note)}</small></div>`;
    const call=async(method,args={},type="POST")=>(await frappe.call({method:api+method,type,args})).message;
    const warn=message=>frappe.show_alert({message,indicator:"orange"});
    function table(headers,rows){
        return `<table><thead><tr>${headers.map(t=>`<th>${esc(t)}</th>`).join("")}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    }

    // Receive-only WHEP, or the platform's native, short-lived HTML5 stream.
    async function connect(slot,stream){
        const {video,control}=slot;
        if(stream.mode!=="whep"){
            if(stream.mode==="hls"&&!video.canPlayType("application/vnd.apple.mpegurl"))
                throw Error("hls");
            video.src=stream.url;
            return video.play();
        }
        const pc=slot.peer=new RTCPeerConnection();
        pc.addTransceiver("video",{direction:"recvonly"});
        pc.ontrack=e=>{if(!control.signal.aborted){video.srcObject=new MediaStream([e.track]);video.play().catch(slot.fail);}};
        pc.onconnectionstatechange=()=>{if(pc.connectionState==="failed")slot.fail();};
        await pc.setLocalDescription(await pc.createOffer());
        if(pc.iceGatheringState!=="complete")await new Promise(resolve=>{
            const timer=setTimeout(resolve,3500);
            pc.onicegatheringstatechange=()=>{if(pc.iceGatheringState==="complete"){clearTimeout(timer);resolve();}};
        });
        if(control.signal.aborted)return;
        const response=await fetch(stream.url,{method:"POST",credentials:"omit",referrerPolicy:"no-referrer",
            redirect:"error",headers:{"Content-Type":"application/sdp"},body:pc.localDescription.sdp,signal:control.signal});
        if(!response.ok)throw Error("whep");
        const location=response.headers.get("Location");
        if(location){
            const resource=new URL(location,stream.url);
            if(resource.origin===new URL(stream.url).origin&&resource.pathname.startsWith("/live/"))slot.resource=resource.href;
        }
        await pc.setRemoteDescription({type:"answer",sdp:await response.text()});
    }

    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"明厨亮灶",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-rp tjy-video";
        page.main.empty().append(root);
        const $=s=>root.querySelector(s);
        const read=k=>$(`[name="${k}"]`)?.value||"";
        let model,schools,points,view="",company="",filter="",search="",layout=4,focus=0,epoch=0,rotation,step=0,dialog;
        let logKind="视频巡查",logStart="",logEnd="",logPage=1,recordId=0,refreshTimer;
        const slots=new Map();
        const school=id=>schools.find(s=>s.id===id);
        const point=id=>points.find(p=>p.id===id);
        const site=p=>school(p.company)?.sites[p.canteen]||p.canteen;
        const title=p=>school(p.company)?.title||p.company;
        function matching(){
            return points.filter(p=>(!company||company===p.company)&&(!filter||p.state===filter)&&
                [p.label,p.zone,title(p),site(p),p.channel||""].join(" ").toLowerCase().includes(search.trim().toLowerCase()));
        }
        function stop(i,message="选择左侧点位"){
            const slot=slots.get(i);
            slots.delete(i);
            if(slot){
                clearTimeout(slot.timer);clearTimeout(slot.timeout);
                slot.control.abort();slot.peer?.close();
                if(slot.resource)fetch(slot.resource,{method:"DELETE",credentials:"omit",referrerPolicy:"no-referrer",redirect:"error"}).catch(()=>{});
                if(slot.video){
                    const v=slot.video;
                    v.onerror=v.onplaying=v.onended=null;
                    v.pause();v.srcObject=null;v.removeAttribute("src");v.load();
                }
            }
            const tile=$(`[data-slot="${i}"]`);
            if(tile)tile.innerHTML=`<div class="vc-placeholder">${cameraIcon}<span>${esc(message)}</span><small>画面 ${i+1}</small></div>`;
        }
        function halt(){
            clearInterval(rotation);rotation=null;
            if($('[data-action="rotate"]'))$('[data-action="rotate"]').textContent="自动轮巡";
        }
        function stopAll(){
            halt();
            for(const i of [...slots.keys()])stop(i);
            info();
        }
        function info(){
            const el=$(".vc-info");
            if(!el||!model)return;
            if(!points.length){
                el.innerHTML='<b>接入步骤</b><p>1. 登记摄像头点位</p><p>2. 由平台核对学校和通道</p><p>3. 调阅在线画面</p><hr><small>调阅和巡查均会记录操作日志。</small>'+btn("help","查看接入说明","","link");
                return;
            }
            const slot=slots.get(focus),p=slot?.point;
            for(const tile of root.querySelectorAll("[data-slot]"))tile.classList.toggle("selected",Number(tile.dataset.slot)===focus);
            for(const b of root.querySelectorAll('[data-action="watch"]'))b.classList.toggle("selected",b.dataset.value===p?.id);
            el.innerHTML=`<div class="vc-heading"><b>当前画面</b><small>${focus+1} / ${layout}</small></div>
                ${p?`<h4>${esc(p.label)}</h4>${tag(p)}<p>${esc(title(p))}</p><small>${esc(site(p))} · ${esc(p.zone)}</small>
                <div class="vc-progress">${slot.ready?"正在播放":slot.video?"正在连接":"申请调阅中"}</div>
                ${slot.ready&&school(p.company).video_patrol?btn("inspect","登记巡查","","primary",!!slot.recorded):""}
                ${btn("stop","关闭此画面")}`:`<p>在左侧选择摄像头，将在所选窗口播放。</p>`}
                <hr><b>巡查提示</b><small>调阅留痕。临时授权到期、切换页面或进入后台会停止播放。</small>
                ${!model.configured?`<div class="vc-note">本站未接入视频平台。可先登记设备，再由系统管理员配置接入服务。</div>`:""}
                ${schools.some(s=>s.video_manage)?btn("nav","摄像头管理 ›","devices","link"):""}`;
        }
        function attach(slot,stream,started){
            const {i,point:p}=slot;
            const tile=$(`[data-slot="${i}"]`);
            const current=()=>slots.get(i)===slot;
            if(!current())return;
            if(!stream?.url){stop(i,stream?.error||"未取得画面");return;}
            slot.log=stream.log;
            const ttl=stream.ttl*1000-(Date.now()-started);
            if(ttl<=0){stop(i,"调阅已过期");return;}
            tile.innerHTML=`<video autoplay muted playsinline disablepictureinpicture controlslist="nodownload noremoteplayback"></video>
                <span class="vc-caption">${esc(title(p))} · ${esc(p.label)}</span><div class="vc-wait">连接中…</div>
                <div class="vc-controls">${btn("full","全屏",i)}${btn("stop","关闭",i)}</div>`;
            const video=slot.video=tile.querySelector("video");
            video.muted=true;
            slot.timer=setTimeout(()=>{if(current()){stop(i,"调阅已到期，请重新打开");info();}},ttl);
            slot.fail=(e)=>{
                if(!current())return;
                stop(i,e?.message==="hls"?"浏览器不支持该视频格式":"播放失败，请核对视频平台");
                info();call("playback",{log:stream.log,result:"播放失败"}).catch(()=>{});
            };
            slot.timeout=setTimeout(slot.fail,15000);
            video.onerror=video.onended=slot.fail;
            video.onplaying=async()=>{
                video.onplaying=null;
                clearTimeout(slot.timeout);
                try{
                    await call("playback",{log:stream.log,result:"开始播放"});
                    if(!current())return;
                    tile.querySelector(".vc-wait")?.remove();
                    slot.ready=true;info();
                }catch{if(current()){stop(i,"播放授权失效");info();}}
            };
            connect(slot,stream).catch(slot.fail);
        }
        async function play(rows,first=0){
            if(!rows.length)return warn("当前没有可调阅的设备");
            const started=Date.now();
            const batch=rows.map((p,j)=>{
                const i=first+j;
                stop(i,"正在申请调阅");
                const slot={point:p,i,control:new AbortController()};
                slots.set(i,slot);return slot;
            });
            focus=first;info();
            try{
                const data=await call("play",{items:JSON.stringify(rows.map(p=>({id:p.id,version:p.version})))});
                batch.forEach(slot=>attach(slot,data.find(r=>r.id===slot.point.id),started));
            }catch{
                halt();
                for(const slot of batch)if(slots.get(slot.i)===slot)stop(slot.i,"调阅失败");
            }
            info();
        }
        function tree(){
            const rows=matching(),el=$(".vc-tree");
            if(!el)return;
            if(!rows.length){
                el.innerHTML=!points.length?schools.map(s=>`<details open><summary>${esc(s.title)}</summary>${Object.values(s.sites).map(v=>`<small>${esc(v)} · 暂无点位</small>`).join("")}</details>`).join(""):empty("没有匹配点位","请调整学校、搜索或状态");return;
            }
            const groups=new Map();
            for(const p of rows){
                const area=school(p.company).area;
                if(!groups.has(area))groups.set(area,new Map());
                const schools=groups.get(area);
                if(!schools.has(p.company))schools.set(p.company,new Map());
                const sites=schools.get(p.company);
                if(!sites.has(p.canteen))sites.set(p.canteen,[]);
                sites.get(p.canteen).push(p);
            }
            el.innerHTML=[...groups].map(([area,orgs])=>`<details open><summary>${esc(area)}</summary>
                ${[...orgs].map(([co,sites])=>`<details open><summary>${esc(school(co).title)}</summary>
                ${[...sites].map(([id,list])=>`<details open><summary>${esc(school(co).sites[id])} · ${list.length}</summary>
                    ${list.map(p=>`<button type="button" data-action="watch" data-value="${esc(p.id)}" ${eligible(p)?"":"disabled"}>
                    <span>${esc(p.label)}<small>${esc(p.zone)}</small></span>${tag(p)}</button>`).join("")}</details>`).join("")}
                </details>`).join("")}</details>`).join("");
            info();
        }
        function wall(){
            const size=Math.sqrt(layout);
            $(".vc-board").innerHTML=`<div class="vc-tools"><b>实时画面</b><div class="vc-layout">
                ${modes.map(n=>btn("layout",n,n,n===layout?"primary":"")).join("")}</div>
                ${btn("fill","铺满画面") + btn("rotate","自动轮巡") + btn("clear","全部关闭","","link")}</div>
                <div class="vc-grid" style="--cols:${size}">${Array.from({length:layout},(_,i)=>`<div class="vc-tile" tabindex="0" aria-label="画面 ${i+1}" data-slot="${i}"></div>`).join("")}</div>`;
            for(let i=0;i<layout;i++)stop(i);
            info();
        }
        function deviceList(){
            const el=$(".vc-list");
            const data=matching();
            if(!data.length){
                el.innerHTML=empty("暂无匹配的摄像头",view==="devices"?"点击「新增点位」，将平台通道绑定到学校和食堂。":"请核对筛选条件或设备接入情况。");return;
            }
            el.innerHTML=table(["学校 / 食堂","点位名称","安装区域","平台通道","状态","操作"],data.map(p=>[
                esc(title(p))+`<small>${esc(site(p))}</small>`,`<b>${esc(p.label)}</b>`,esc(p.zone),esc(p.channel||"—")+(p.channel?`<small>上报点位 ID · ${esc(p.id)}</small>`:""),tag(p),
                (school(p.company).video_manage?btn("edit","编辑",p.id,"link"):"")+
                (school(p.company).video_live&&eligible(p)?btn("open","调阅",p.id,"link"):"")||"—"]));
        }
        async function records(){
            const id=++recordId,el=$(".vc-list");
            const active=schools.filter(s=>(!company||s.id===company)&&(s.video_patrol||s.video_audit));
            const options=[["视频巡查","视频巡查"]];
            if(active.some(s=>s.video_audit))options.push(["实时调阅","调阅日志"],["设备管理","设备变更"]);
            if(!options.some(([v])=>logKind===v))logKind="视频巡查";
            if(!active.length){el.innerHTML=empty("暂无可查看记录","请核对巡查及日志授权。");return;}
            const args={kind:logKind,company,start:logStart,end:logEnd,page:logPage};
            el.innerHTML=empty("读取中","正在核对学校授权");
            const r=await call("records",args,"GET");
            if(id!==recordId||!el.isConnected)return;
            $(".vc-dates").innerHTML=select("kind","记录类型",r.kind,options)+
                `<input type="date" name="start" aria-label="开始日期" value="${esc(r.start)}" max="${model.today}"> 至
                 <input type="date" name="end" aria-label="结束日期" value="${esc(r.end)}" max="${model.today}">${btn("search","查询")}`;
            el.innerHTML=r.rows.length?table(["时间","学校 / 食堂","点位","操作人","结果","巡查说明"],r.rows.map(x=>[
                esc(x.creation.slice(0,19)),esc(title(x))+`<small>${esc(site(x))}</small>`,esc(x.point_label)+`<small>${esc(x.zone)}</small>`,
                esc(x.owner),esc(x.result),`<span class="vc-notes">${esc(x.description||"—")}</span>`])):empty("暂无记录","请核对日期和学校范围。");
            $(".vc-log-footer").innerHTML=`<span>共 ${r.total} 条 · ${r.page} / ${Math.max(1,Math.ceil(r.total/r.size))}</span>
                ${btn("page","上一页",-1,"",r.page===1)}${btn("page","下一页",1,"",r.page*r.size>=r.total)}`;
        }
        const another=(v)=>allowed(model.schools,v).length>0;
        function draw(){
            const active=points.filter(p=>!company||p.company===company);
            const count=state=>active.filter(p=>p.state===state).length;
            const stats=[["接入学校",new Set(active.filter(p=>["online","offline"].includes(p.state)).map(p=>p.company)).size,""],
                ["摄像头总数",active.length,""],...["online","offline","unbound","unknown"].map(k=>[states[k],count(k),k])];
            const companyPicker=select("company","学校",company,[["","全部学校"],...schools.map(s=>[s.id,s.title])]);
            const controls=companyPicker+select("filter","设备状态",filter,[["","全部状态"],...Object.entries(states)])+
                `<input type="search" name="query" placeholder="学校、食堂或点位" aria-label="搜索点位" value="${esc(search)}">`;
            root.innerHTML=`<div class="rp-header"><h3>明厨亮灶</h3>
                <small>${model.configured?"状态查询于 "+esc(model.checked):"视频平台未接入"}</small>
                ${btn("help","接入说明","","link") + btn("refresh","刷新状态")}
                ${another("devices")?btn("add","＋ 新增点位","","primary"):""}</div>
                <div class="rp-tabs">${Object.entries(tabs).map(([k,v])=>another(k)?btn("nav",v,k,k===view?"active":""):"").join("")}</div>
                ${view==="patrol"?"":`<div class="vc-metrics">${stats.map(([label,n,key])=>`<div class="${key}"><span>${label}</span><b>${n}</b></div>`).join("")}</div>`}
                ${view===""?`<div class="vc-live"><aside><div class="vc-heading"><b>设备目录</b><small>${active.length} 路</small></div>
                    <div class="vc-filters">${controls}</div><div class="vc-tree"></div></aside>
                    <section class="vc-board"></section><aside class="vc-info"></aside></div>`:
                `<section class="rp-panel"><div class="rp-filters">${view==="patrol"?companyPicker+'<div class="vc-dates rp-row"></div>':controls}</div>
                    <div class="vc-list rp-scroll"></div>${view==="patrol"?'<div class="rp-foot vc-log-footer"></div>':""}</section>`}`;
            if(!view){
                tree();
                if(points.length)wall();
                else{
                    $(".vc-board").innerHTML=empty("尚未接入摄像头","完成点位登记和视频平台绑定后，可在此查看实时画面。")+
                        (another("devices")?btn("add","新增点位","","primary"):"");
                    info();
                }
            }else if(view==="patrol")return records();
            else deviceList();
        }
        function show(title,body){
            dialog?.close();
            const el=document.createElement("dialog");
            dialog=el;
            el.setAttribute("aria-label",title);
            el.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div><div class="rp-body">${body}</div>`;
            root.append(el);el.onclose=()=>el.remove();el.showModal();
        }
        function edit(p){
            const can=allowed(model.schools,"devices").filter(s=>Object.keys(s.sites).length);
            if(!can.length)return warn("请先建立可用的学校食堂并核对维护授权");
            const s=can.find(x=>x.id===(p?.company||company))||can[0];
            show(p?"编辑摄像头":"新增摄像头",`<form data-kind="device">
                <label>学校${select("org","所属学校",s.id,can.map(x=>[x.id,x.title]))}</label>
                <label>食堂<span class="vc-sites">${select("site","所属食堂",p?.canteen,Object.entries(s.sites))}</span></label>
                <label>点位名称<input required name="label" maxlength="45" placeholder="例如 一楼切配间东侧" value="${esc(p?.label)}"></label>
                <label>安装区域<input required name="zone" maxlength="32" placeholder="例如 切配间" value="${esc(p?.zone)}"></label>
                <label>视频平台通道编号<input required name="channel" maxlength="96" placeholder="由平台提供的唯一通道编号" value="${esc(p?.channel)}"></label>
                <small>请勿填写播放地址或密码。学校、食堂和通道保存后固定，调整归属请停用旧点位后重新登记。</small>
                ${p?select("disabled","启用状态",p.disabled?"1":"0",[["0","启用"],["1","停用"]]):""}
                <button type="submit" class="primary">保存点位</button></form>`);
            const form=dialog.querySelector("form");
            if(p)for(const key of ["org","site","channel"])form.elements[key].disabled=true;
            form.elements.org.onchange=()=>{
                const item=can.find(x=>x.id===form.elements.org.value);
                $(".vc-sites").innerHTML=select("site","所属食堂","",Object.entries(item.sites));
            };
            form.onsubmit=submit(async()=>{
                await call("save_point",{camera:p?.id||"",version:p?.version||"",company:read("org"),canteen:read("site"),
                    label:read("label"),zone:read("zone"),channel:read("channel"),disabled:read("disabled")||"0"});
                dialog.close();await load();
            });
        }
        function submit(fn){
            return async e=>{
                e.preventDefault();
                const button=e.target.querySelector("button[type=submit]");
                if(button.disabled)return;
                button.disabled=true;
                try{if(await fn()===false)return;frappe.show_alert({message:"已保存",indicator:"green"});}
                finally{button.disabled=false;}
            };
        }
        function inspect(){
            const slot=slots.get(focus);
            if(!slot?.ready)return;
            halt();
            show("登记视频巡查",`<form><b>${esc(title(slot.point))} · ${esc(slot.point.label)}</b>
                <label>巡查结果${select("result","巡查结果","",[["","请核对画面后选择"],...["未见异常","发现异常","画面不清"].map(k=>[k,k])])}</label>
                <label>巡查说明<textarea name="note" rows="4" maxlength="300" placeholder="异常或画面不清时必填，勿记录个人身份信息"></textarea></label>
                <button type="submit" class="primary">保存巡查记录</button></form>`);
            dialog.querySelector("form").onsubmit=submit(async()=>{
                if(slots.get(slot.i)!==slot){warn("画面已关闭，请重新调阅");return false;}
                if(!read("result")||(read("result")!=="未见异常"&&!read("note").trim())){warn("请补充巡查结果和异常说明");return false;}
                await call("patrol",{log:slot.log,result:read("result"),description:read("note")});
                slot.recorded=true;dialog.close();info();
            });
        }
        function refreshList(){
            if(!view){halt();tree();}
            else if(view==="patrol"){logPage=1;return records();}
            else deviceList();
        }
        let pending="",explicit=false;
        function teardown(){
            ++epoch;++recordId;clearInterval(refreshTimer);
            dialog?.close();stopAll();root.replaceChildren();
        }
        async function load(){
            teardown();const id=epoch;
            root.innerHTML=empty("读取设备中","正在核对学校授权");
            try{
                const data=await call("dashboard",{},"GET");
                if(id!==epoch)return;
                model=data;view=panel(frappe.get_route());
                if(!another(view))view="status";
                schools=allowed(model.schools,view);
                if(!schools.some(s=>s.id===company))company="";
                points=model.points.filter(p=>school(p.company));
                focus=0;
                await draw();
                if(id!==epoch)return;
                if(pending&&view===""){
                    const p=point(pending);pending="";
                    if(p&&eligible(p))await play([p]);
                }
                if(id!==epoch)return;
                if(view===""&&model.configured){
                    let checking=false;
                    refreshTimer=setInterval(async()=>{
                        if(checking||!slots.size)return;
                        checking=true;
                        try{
                            const data=await call("dashboard",{},"GET");
                            if(id!==epoch)return;
                            const live=allowed(data.schools,"");
                            if(!data.configured||[...slots.values()].some(({point:p})=>
                                !live.some(s=>s.id===p.company)||!data.points.some(x=>x.id===p.id&&x.version===p.version&&eligible(x))))await load();
                        }catch{if(id===epoch)stopAll();}
                        finally{checking=false;}
                    },45000);
                }
            }catch(e){
                if(id===epoch){stopAll();root.innerHTML=empty("无法读取视频设备","请核对学校授权及视频平台设置")+btn("refresh","重试");}
                throw e;
            }
        }
        root.oninput=e=>{if(e.target.name==="query"){search=e.target.value;refreshList();}};
        root.onchange=e=>{
            const {name,value}=e.target;
            if(name==="kind"){logKind=value;return refreshList();}
            if(name==="company"){company=value;stopAll();draw();}
            if(name==="filter"){filter=value;return refreshList();}
        };
        function cycle(){
            const list=matching().filter(eligible);
            if(!list.length){halt();return warn("当前没有可调阅的设备");}
            for(const i of [...slots.keys()])stop(i);
            return play(nextGroup(list,layout,step++));
        }
        root.onkeydown=e=>{
            if(e.target.hasAttribute("data-slot")&&e.key==="Enter"){explicit=true;focus=Number(e.target.dataset.slot);info();}
        };
        root.onclick=async e=>{
            const button=e.target.closest("button[data-action]");
            const tile=e.target.closest("[data-slot]");
            if(!button){if(tile){explicit=true;focus=Number(tile.dataset.slot);info();}return;}
            const {action:a,value:v}=button.dataset;
            if(a==="close")return dialog.close();
            if(a==="refresh")return load();
            if(a==="nav"||a==="open"){
                pending=a==="open"?v:"";
                if(pending)company=point(v).company;
                search=filter="";logPage=1;teardown();
                return frappe.set_route(route,...(a==="nav"&&v?[v]:[]));
            }
            if(a==="help")return show("接入说明",`<h4>先登记，再调阅</h4><p>在「摄像头管理」选择学校和食堂，登记点位、安装区域和平台通道编号。必须由视频平台确认通道归属。</p>
                <h4>平台设置</h4><p>请系统管理员配置站点的视频网关。状态查询失败显示“状态未知”，不按离线统计。平台尚未接入或未绑定时无法播放。</p>
                <h4>调阅与巡查</h4><p>选择画面后点击设备，或铺满当前分屏。轮巡每 20 秒切换一组。调阅需要独立授权，播放后可登记巡查。系统不保存视频内容。</p>`);
            if(a==="add"||a==="edit")return edit(a==="edit"?point(v):null);
            if(a==="layout"){stopAll();layout=Number(v);focus=0;return wall();}
            if(a==="watch"){
                halt();const p=point(v);
                if(!p||!eligible(p))return;
                const existing=[...slots].find(([,s])=>s.point.id===v);
                if(existing){focus=existing[0];return info();}
                if(slots.has(focus)&&!explicit) {
                    const free=Array.from({length:layout},(_,i)=>i).find(i=>!slots.has(i));
                    if(free!==undefined)focus=free;
                }
                explicit=false;return play([p],focus);
            }
            if(a==="clear")return stopAll();
            if(a==="stop"){halt();stop(v===""?focus:Number(v));return info();}
            if(a==="full"){
                if(document.fullscreenElement)return document.exitFullscreen();
                if(tile.requestFullscreen)return tile.requestFullscreen();
                return tile.querySelector("video")?.webkitEnterFullscreen?.();
            }
            if(a==="fill"||a==="rotate"){
                if(rotation&&a==="rotate")return halt();
                halt();step=0;
                if(a==="rotate"){
                    button.textContent="停止轮巡";rotation=setInterval(cycle,20000);
                }
                return cycle();
            }
            if(a==="inspect")return inspect();
            if(a==="page"){logPage+=Number(v);return records();}
            if(a==="search"){
                const start=read("start"),end=read("end");
                if(!start||!end||start>end||end>model.today||Date.parse(end)-Date.parse(start)>=93*86400000)return warn("请选择截至今天、最多 93 天的记录");
                logStart=start;logEnd=end;logPage=1;return records();
            }
        };
        document.addEventListener("visibilitychange",()=>{if(document.hidden){dialog?.close();stopAll();}});
        window.addEventListener("pagehide",stopAll);
        frappe.router?.on("change",()=>{if(frappe.get_route()[0]!==route){teardown();pending="";}});
        wrapper.loadVideo=load;
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.loadVideo();
})();
