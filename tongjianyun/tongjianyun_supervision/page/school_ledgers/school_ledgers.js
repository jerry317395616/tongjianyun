(()=>{
    "use strict";
    const route="school-ledgers",api="tongjianyun.tongjianyun_supervision.school_ledgers.";
    const esc=v=>frappe.utils.escape_html(String(v??"")).replaceAll('"',"&quot;").replaceAll("'","&#39;");
    const call=async(name,args={},type="GET")=>(await frappe.call({method:api+name,args,type})).message;
    const button=(act,text,cls="",val="")=>`<button type="button" data-act="${act}" data-val="${esc(val)}" class="${cls}">${esc(text)}</button>`;
    const picture=file=>new Promise((resolve,reject)=>{
        const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(",")[1]);reader.onerror=reject;reader.readAsDataURL(file);
    });
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"专项台账填报",single_column:true});
        const root=document.createElement("section");root.className="tjy-rp tjy-lg";
        page.main.empty().append(root);
        const $=selector=>root.querySelector(selector),read=k=>$(`[name="${k}"]`)?.value||"";
        let d,kind="清洗消毒",dirty=false,busy=false,sequence=0;
        function line(values=[]){
            return `<div class="lg-entry">${d.forms[kind].map((key,i)=>`<label>${esc(key)}${key==="检查结果"?
                `<select><option>正常</option><option ${values[i]==="异常"?"selected":""}>异常</option></select>`:
                `<input type="${i?"text":"time"}" maxlength="100" value="${esc(values[i])}">`}</label>`).join("")}${button("remove","移除","link")}</div>`;
        }
        function draw(){
            const r=d.rows[kind],labels=Object.keys(d.forms);
            root.innerHTML=`<div class="rp-header"><h3>专项台账填报</h3><select name="site" aria-label="食堂">${Object.entries(d.sites).map(([k,s])=>`<option value="${esc(k)}" ${k===d.canteen?"selected":""}>${esc(s.company+" · "+s.title)}</option>`).join("")}</select>
                <input type="date" name="day" max="${d.today}" value="${d.day}" aria-label="业务日期">${button("reload","刷新")}</div>
                <section class="rp-panel"><div class="rp-tabs">${labels.map(k=>button("tab",k+(d.rows[k]?" ✓":""),k===kind?"active":"",k)).join("")}</div>
                <div class="rp-scroll lg-form"><h3>${esc(kind)} <span class="rp-tag ${r?"green":"amber"}">${r?"已登记":"未登记"}</span></h3>
                <p>${r?`首次填报 ${esc(r.reported)} · 已修订 ${r.revisions} 次。请保留已有明细，追加本次操作。`:"按当天实际操作逐次登记。同一天、同一食堂的同类记录保存在一起。"}</p>
                ${kind==="清洗消毒"?"":`<label><input type="checkbox" name="idle" ${r?.reason?"checked":""}> 当日未发生</label>
                <input name="reason" maxlength="200" placeholder="请填写未发生的原因" value="${esc(r?.reason)}">`}
                <div class="lg-lines"><div class="lg-entries">${r?.entries?.length?r.entries.map(line).join(""):line()}</div>${button("add","＋ 追加一次","link")}</div>
                <h4>异常与处理</h4><textarea name="exception" rows="2" maxlength="300" placeholder="如有异常，请填写情况及处理措施">${esc(r?.exception)}</textarea>
                <h4>现场凭证</h4><input type="file" name="file" accept="image/jpeg,image/png,image/webp">
                ${r?.photo?button("photo","查看已存照片","link"):""}<small>JPEG、PNG 或 WebP，最大 5 MB。新照片将替换当前凭证。</small>
                <div class="lg-image"></div>
                ${r?`<h4>修订说明</h4><input name="change" maxlength="200" placeholder="请说明补录或更正原因">`:""}</div>
                <div class="rp-foot"><span>当日已登记 ${Object.keys(d.rows).length} / ${labels.length} 类</span>${button("save",r?"保存修订":"确认填报","primary")}</div></section>`;
            idle();
        }
        function idle(){
            const checked=$('[name="idle"]')?.checked;
            $(".lg-lines").hidden=!!checked;
            if($('[name="reason"]'))$('[name="reason"]').hidden=!checked;
        }
        function discard(){return !dirty||window.confirm("有未保存的明细，确认放弃本次修改？");}
        async function load(canteen="",day=""){
            const n=++sequence;
            const result=await call("dashboard",{canteen,day});
            if(n!==sequence)return;
            d=result;dirty=false;draw();
        }
        root.oninput=e=>{if(e.target.closest(".lg-form"))dirty=true;};
        root.onchange=async e=>{
            if(e.target.name==="idle")idle();
            if(["site","day"].includes(e.target.name)){
                const site=read("site"),day=read("day");
                $('[name="site"]').value=d.canteen;$('[name="day"]').value=d.day;
                if(day&&!busy&&discard())await load(site,day);
            }
        };
        root.onclick=async e=>{
            const b=e.target.closest("[data-act]");if(!b||busy)return;
            const {act:a,val:v}=b.dataset;
            if(a==="tab"){if(v!==kind&&discard()){kind=v;dirty=false;draw();}return;}
            if(a==="add"){dirty=true;$(".lg-entries").insertAdjacentHTML("beforeend",line());return;}
            if(a==="remove"){dirty=true;b.closest(".lg-entry").remove();return;}
            if(a==="reload"){if(discard())await load(d.canteen,d.day);return;}
            const args={canteen:d.canteen,day:d.day,kind};
            busy=true;b.disabled=true;
            try{
                if(a==="photo"){
                    const photo=await call("image",args,"POST");
                    $(".lg-image").innerHTML=`<img alt="现场凭证" src="data:image/jpeg;base64,${esc(photo)}">`;
                }
                if(a==="save"){
                    const file=$('[name="file"]').files[0];
                    if(file&&file.size>5*1024*1024)return frappe.msgprint("请使用 5 MB 以内的照片。");
                    const idle=!!$('[name="idle"]')?.checked;
                    const entries=idle?[]:[...root.querySelectorAll(".lg-entry")].map(row=>[...row.querySelectorAll("input,select")].map(input=>input.value));
                    const payload={idle,entries,reason:read("reason"),exception:read("exception"),change:read("change")};
                    await call("save",{...args,data:JSON.stringify(payload),version:d.rows[kind]?.version||"",picture:file?await picture(file):""},"POST");
                    frappe.show_alert({message:"专项台账已保存",indicator:"green"});dirty=false;await load(d.canteen,d.day);
                }
            }finally{busy=false;b.disabled=false;}
        };
        wrapper.loadSchoolLedgers=()=>dirty?null:load(d?.canteen,d?.day);
    };
    frappe.pages[route].on_page_show=w=>w.loadSchoolLedgers();
})();
