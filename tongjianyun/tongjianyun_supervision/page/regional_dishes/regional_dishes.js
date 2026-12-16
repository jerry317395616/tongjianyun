(()=>{
    "use strict";
    const route="regional-dishes";
    const tabs={"":"学校菜品档案",recipes:"菜品配方监管",usage:"菜品使用分析",compare:"菜品对比分析"};
    const panel=path=>Object.hasOwn(tabs,path[1])?path[1]:"";
    const key=(...values)=>JSON.stringify(values);
    const matches=(text,...values)=>values.some(v=>String(v||"").toLowerCase().includes(text.trim().toLowerCase()));
    const unique=values=>[...new Set(values.filter(Boolean))];
    const active=r=>r.state==="已发布";
    const valid=r=>active(r)&&!r.item.disabled;
    const serving=r=>r.actual==null?"待确认":r.actual>0?"已供餐":"未供餐";
    const rank=r=>active(r)?(r.default?0:1):r.state==="待审核"?2:r.state==="草稿"?3:4;
    function group(rows,pick){
        const map=new Map();
        for(const row of rows){
            const id=pick(row);
            if(!map.has(id))map.set(id,[]);
            map.get(id).push(row);
        }
        return map;
    }
    function catalog(data,company="",site=""){
        const items=new Map(data.items.map(i=>[i.code,i]));
        const allowed=r=>(!company||r.company===company)&&(!site||site===r.site);
        const usage=data.usage.filter(allowed).map(u=>({...u,item:items.get(u.code)})).filter(u=>u.item);
        const used=group(usage,r=>key(r.company,r.code));
        const recipes=data.recipes.filter(r=>items.has(r.code)&&(!company||company===r.company)
            &&(!site||used.has(key(r.company,r.code)))).map(r=>({...r,item:items.get(r.code)}))
            .sort((a,b)=>rank(a)-rank(b)||b.modified.localeCompare(a.modified));
        const rows=[...group(recipes,r=>key(r.company,r.code))].map(([id,versions])=>{
            const r=versions[0],history=used.get(id)||[];
            return {...r,versions,history,count:versions.filter(valid).length,
                served:history.filter(u=>u.actual>0).length};
        }).sort((a,b)=>b.history.length-a.history.length||a.item.title.localeCompare(b.item.title,"zh-CN"));
        const live=recipes.filter(valid);
        return {items,rows,recipes,usage,external:data.external.filter(allowed),
            totals:[data.schools.filter(s=>!company||s.id===company).length,unique(rows.map(r=>r.code)).length,
                live.length,unique(usage.map(u=>u.code)).length,rows.filter(r=>!r.count).length,
                recipes.filter(r=>r.incomplete).length]};
    }
    function comparisons(data){
        const enabled=new Set(data.items.filter(i=>!i.disabled).map(i=>i.code));
        const all=group(data.recipes.filter(r=>enabled.has(r.code)&&active(r)),r=>r.code);
        return new Map([...all].filter(([,rows])=>unique(rows.map(r=>r.company)).length>1));
    }
    function ingredients(lines){
        const result=new Map();
        for(const r of lines){
            const unit=({Gram:"克",g:"克",Kg:"克",kg:"克",千克:"克"})[r.unit]||r.unit;
            const factor=["Kg","kg","千克"].includes(r.unit)?1000:1;
            const id=key(r.code,unit);
            const row=result.get(id)||{title:r.title,unit,gross:0,net:0};
            for(const k of ["gross","net"])row[k]=r[k]==null||row[k]==null?null:row[k]+r[k]*factor;
            result.set(id,row);
        }
        return result;
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={panel,tabs,catalog,comparisons,ingredients,serving};
    if(typeof frappe==="undefined")return;
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"菜品监管",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-dishes";page.main.empty().append(root);
        const $=q=>root.querySelector(q);
        const esc=value=>frappe.utils.escape_html(String(value??"—"));
        const fmt=(v,d=2)=>v==null?"—":Number(v).toLocaleString("zh-CN",{maximumFractionDigits:d});
        const tag=(label,style="ok")=>`<span class="p-tag ${style}">${esc(label)}</span>`;
        const btn=(action,label,id="",cls="",disabled=false)=>`<button type="button" data-action="${action}"
            data-id="${esc(id)}" class="${cls}" ${disabled?"disabled":""}>${esc(label)}</button>`;
        const select=(name,pairs,label,current,required=false)=>`<select name="${name}" aria-label="${esc(label)}">
            ${required?"":`<option value="">${esc(label)}</option>`}${pairs.map(([id,text])=>
            `<option value="${esc(id)}" ${id===current?"selected":""}>${esc(text)}</option>`).join("")}</select>`;
        const table=(head,rows,click=false)=>`<table><thead><tr>${head.map(h=>`<th>${esc(h)}</th>`).join("")}</tr></thead>
            <tbody>${rows.map((row,i)=>`<tr ${click?`data-index="${i}"`:""}>${row.map(v=>`<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
        const empty=(msg,note="")=>`<div class="p-empty"><strong>${esc(msg)}</strong>${esc(note)}</div>`;
        const rpc=async(method,args)=>{
            const res=await frappe.call({method:"tongjianyun.tongjianyun_supervision.dishes."+method,args,type:"GET"});
            if(res.exc||!res.message)throw res;
            return res.message;
        };
        let data,schools,sites,scope,comparable,state,visible=[],revision=0,period={},local="",card=true;
        const school=id=>esc(schools.get(id)?.title||id);
        const siteName=id=>esc(sites.get(id)?.title||id);
        const dateRange=()=>esc(data.first)+" 至 "+esc(data.last);
        const nutrition=r=>r.incomplete?tag("资料缺项","warn"):r.estimated?tag("含估算","note"):tag("资料齐全");
        const version=r=>[r.state,r.age||"未填年龄",r.id].join(" · ");
        const img=item=>{
            if(item.image)return `<img class="d-img" src="${esc(item.image)}" alt="菜品图片" loading="lazy">`;
            const text=item.category+" "+item.title;
            const i=[/包子|馒头|饺|花卷|馄饨/,/米饭|粥|炒饭/,/汤|羹/,/面条|米粉|拌面/,/荤菜|肉|鸡丁/,/蔬菜|素菜/,/鱼|虾/,/薯|芋/,/水果|苹果|香蕉/,/奶|乳/,/糕|点心|饼/,/蛋/].findIndex(re=>re.test(text));
            const n=i===-1?5:i;
            return `<span class="d-img" role="img" aria-label="分类示意图" title="分类示意图"
                style="background-position:${n%4/3*100}% ${Math.floor(n/4)*50}%"></span>`;
        };
        const title=item=>`<div class="d-title">${img(item)}<div><strong>${esc(item.title)}</strong>
            <small>${esc(item.category)} · ${esc(item.meals.join(" / ")||"餐次未填")}</small></div></div>`;
        const price=c=>!c?"未授权":c.value==null?`价格待补（${c.covered}/${c.total}）`:
            `${esc(c.currency)} ${fmt(c.value,5)}`;
        const priceNote="按截止日（最晚为今天）前 90 天本校膳食采购订单未税加权单价和配方毛料估算。缺价不合计，不含人工、燃料等费用。";
        function close(){
            revision++;
            const d=$("dialog");
            if(d){d.close();d.replaceChildren();}
        }
        function clear(){
            close();root.replaceChildren();data=schools=sites=scope=comparable=state=null;visible=[];
        }
        function sidebar(){
            $(".p-schools").innerHTML=btn("school","全部授权学校","",state.company?"":"on")+
                data.schools.filter(s=>matches(local,s.title,s.area,s.id)).map(s=>
                `<button data-action="school" data-id="${esc(s.id)}" class="${state.company===s.id?"on":""}">
                ${esc(s.title)}<small>${esc(s.area||"区划待补")}</small></button>`).join("");
        }
        function draw(){
            scope=catalog(data,state.company,state.site);
            sidebar();
            $(".p-summary").innerHTML=["授权学校","学校菜品种数","有效配方","期间计划菜品","待完善档案","营养缺项配方"].map((name,i)=>
                `<button data-action="stat" data-id="${i}">${name}<b>${scope.totals[i]}</b></button>`).join("");
            tools();list();
        }
        function tools(){
            const archive=!state.view,usage=state.view==="usage",compare=state.view==="compare";
            const status=archive?["有效配方","待完善"]:usage?["已供餐","待确认","未供餐"]:["已发布","待审核","草稿","已停用","已作废","营养缺项","含估算"];
            const pairs=values=>values.map(v=>[v,v]);
            const categories=unique((state.library?data.items:scope.rows.map(r=>r.item)).map(i=>i.category)).sort();
            const showSites=!compare&&!state.library;
            const tab=(name,label,selected)=>btn("mode",label,name,selected?"on":"");
            $(".p-tools").innerHTML=`${archive&&data.admin?`<div>${tab("school","学校档案",!state.library)}${tab("library","本站标准库",state.library)}</div>`:""}
                ${usage?`<div>${tab("summary","按菜品",!state.mode)}${tab("detail","按餐次",state.mode==="detail")}${tab("external","园外菜单",state.mode==="external")}</div>`:""}
                <input name="search" type="search" aria-label="搜索菜品" placeholder="搜索菜名、编码或学校" value="${esc(state.q)}">
                ${showSites?select("site",data.sites.filter(s=>!state.company||s.company===state.company).map(s=>[s.id,s.title]),"全部食堂",state.site):""}
                ${state.mode!=="external"?select("category",pairs(categories),"全部分类",state.category):""}
                ${!compare&&!state.library&&state.mode!=="external"?select("status",pairs(status),"全部状态",state.status):""}
                ${!state.library&&state.mode!=="external"?select("age",pairs(unique(scope.recipes.map(r=>r.age))),"全部年龄",state.age):""}
                ${btn("reset","重置","","link")}${archive?btn("layout",card?"列表视图":"卡片视图"):""}`;
        }
        function rows(){
            const {view,mode,status,category,age,q,company}=state;
            const include=(item,r)=>matches(q,item.title,item.code,r?.id,schools.get(r?.company)?.title)
                &&(!category||item.category===category);
            const usageFilter=u=>(!status||serving(u)===status)&&(!age||byVersion.get(u.recipe)?.age===age);
            const byVersion=new Map(scope.recipes.map(r=>[r.id,r]));
            if(state.library)return data.items.filter(i=>i.standard&&include(i)).map(item=>({item,code:item.code}));
            if(view==="recipes")return scope.recipes.filter(r=>include(r.item,r)&&(!age||r.age===age)
                &&(!status||(status==="已发布"?valid(r):r.state===status)||(status==="营养缺项"&&r.incomplete)||(status==="含估算"&&r.estimated)));
            if(view==="usage"){
                if(mode==="external")return scope.external.filter(u=>matches(q,u.menu,schools.get(u.company)?.title));
                const lines=scope.usage.filter(u=>include(u.item,u)&&usageFilter(u));
                if(mode==="detail")return lines.map(u=>({...u,id:u.recipe}));
                const map=group(lines,u=>key(u.company,u.code));
                return [...map.values()].map(history=>{
                    const r=history[0];
                    return {...r,id:r.recipe,history,served:history.filter(u=>u.actual>0).length};
                }).sort((a,b)=>b.history.length-a.history.length);
            }
            if(view==="compare"){
                return [...comparable].map(([code,versions])=>({code,item:scope.items.get(code),versions}))
                    .filter(r=>r.versions.some(v=>(!company||v.company===company)&&(!age||v.age===age)&&include(r.item,v)));
            }
            return scope.rows.filter(r=>include(r.item,r)&&(!age||r.versions.some(v=>v.age===age))
                &&(!status||(status==="有效配方"?r.count:!r.count)));
        }
        const badge=r=>r.count?tag(r.count+" 份有效配方"):tag(r.item.disabled?"菜品已停用":"待完善","warn");
        function cards(){
            return `<div class="d-cards">${visible.map((r,i)=>`<button data-index="${i}">
                ${title(r.item)}<div>${state.library?tag("标准菜品"):badge(r)}
                ${state.library?esc(r.item.age||"年龄未填"):esc(r.history.length)+" 道次"}</div>
                <small>${state.library?esc(r.code):school(r.company)}${!r.item.image?" · 分类示意图":""}</small></button>`).join("")}</div>`;
        }
        function grid(){
            const show=btn("show","详情","","link");
            const record=u=>tag(serving(u),u.actual==null?"warn":u.actual>0?"ok":"note");
            if(!state.view&&card)return cards();
            if(state.library)return table(["标准菜品","编码","适用年龄","单位","操作"],visible.map(r=>[
                title(r.item),esc(r.code),esc(r.item.age||"未填"),esc(r.item.unit),show]),true);
            if(state.view==="compare")return table(["菜品","可对比学校","有效配方","年龄组","操作"],visible.map(r=>[
                title(r.item),unique(r.versions.map(v=>v.company)).length,r.versions.length,
                esc(unique(r.versions.map(v=>v.age)).join(" / ")||"未填"),btn("show","跨校对比","","link")]),true);
            if(state.view==="recipes")return table(["菜品","学校 / 年龄","配方版本","状态","每份能量","营养资料","操作"],visible.map(r=>[
                title(r.item),school(r.company)+`<small>${esc(r.age||"未填")}</small>`,
                esc(r.id)+`<small>${r.default?"默认 · ":""}${esc(r.modified.slice(0,10))}</small>`,tag(r.item.disabled?"菜品已停用":r.state,valid(r)?"ok":"warn"),
                r.energy==null?"—":fmt(r.energy)+" kcal",nutrition(r),show]),true);
            if(state.mode==="external")return table(["日期","学校","食堂","餐次","公示菜单","已确认供餐份数"],visible.map(u=>[
                esc(u.day),school(u.company),siteName(u.site),esc(u.meal),esc(u.menu),u.actual==null?"待确认":fmt(u.actual)]));
            if(state.mode==="detail")return table(["日期 / 餐次","菜品","学校 / 食堂","计划人数","日结人数","供餐状态","操作"],visible.map(u=>[
                esc(u.day)+`<small>${esc(u.meal)}${u.adjusted?" · 调量":""}</small>`,title(u.item),school(u.company)+
                `<small>${siteName(u.site)}</small>`,fmt(u.planned),fmt(u.actual),record(u),show]),true);
            if(state.view==="usage")return table(["菜品","学校","计划道次","已供餐","待确认","未供餐","最近排餐","操作"],visible.map(r=>[
                title(r.item),school(r.company),r.history.length,r.served,r.history.filter(u=>u.actual==null).length,
                r.history.filter(u=>u.actual===0).length,esc(r.day),show]),true);
            return table(["菜品","学校","配方","适用年龄","计划道次","已供餐","操作"],visible.map(r=>[
                title(r.item),school(r.company),badge(r),esc(unique(r.versions.map(v=>v.age)).join(" / ")||"未填"),
                r.history.length,r.served,show]),true);
        }
        function list(){
            const results=rows(),size=24,pages=Math.max(1,Math.ceil(results.length/size));
            state.page=Math.min(pages,Math.max(1,state.page));
            visible=results.slice((state.page-1)*size,state.page*size);
            const compare=state.view==="compare";
            const hint=state.library?"本站启用的标准菜品独立展示，不代表各校已使用。":
                compare?"按同一菜品编码匹配至少两所学校的有效配方。选中学校作为对比起点。":
                state.mode==="external"?"园外文字菜单单列，按已接收且已供餐的交接记录核对份数，不参与菜品去重。":
                state.view==="usage"?"每餐每菜计一道次。已供餐指该餐次日结人数大于零，无法据此确认每道菜的实际食用量。":
                "档案按学校和菜品编码归并，种数按编码去重。日期仅影响使用记录和参考价。";
            $(".p-help").innerHTML=esc(hint)+(state.site?" 仅看该食堂期间排过的菜品。":"")+
                (data.notes.length?`<details><summary>${data.notes.length} 项需核对</summary>${data.notes.map(esc).join(" · ")}</details>`:"");
            $(".p-table").innerHTML=visible.length?grid():compare&&!comparable.size?
                empty("暂无可跨校对比的菜品",data.schools.length<2?"当前仅有一所或没有授权学校，至少需要两所学校。可先在配方监管中核对单校配方。":
                    "不同学校需有同一菜品编码的有效配方。"):empty("没有符合条件的记录","可调整学校、时段或筛选条件");
            $(".p-table").scrollTop=0;
            $(".p-list footer").innerHTML=`<small>共 ${results.length} 条 · 每页 ${size} 条</small>
                <div>${btn("page","上一页",-1,"",state.page===1)} ${state.page} / ${pages} ${btn("page","下一页",1,"",state.page===pages)}</div>`;
        }
        function drawer(label,html){
            const d=$("dialog");
            d.innerHTML=`<header><strong>${esc(label)}</strong>${btn("close","关闭")}</header><section class="p-content">${html}</section>`;
            if(!d.open)d.showModal();
        }
        function overview(item){
            return `<div class="p-person">${title(item)}<small>${esc(item.code)} · ${esc(item.unit)}${item.image?"":" · 分类示意图"}</small></div>`;
        }
        function history(code,company,id){
            const lines=scope.usage.filter(u=>u.company===company&&u.code===code&&(!id||u.recipe===id));
            if(!lines.length)return `<p>所选时段暂无可核对的排餐记录。</p>`;
            return table(["日期 / 餐次","食堂 / 周食谱","计划人数","日结人数"],lines.map(u=>[
                esc(u.day)+`<small>${esc(u.meal)}${u.adjusted?" · 已调量":""}</small>`,
                siteName(u.site)+`<small>${esc(u.week)}</small>`,fmt(u.planned),u.actual==null?"待确认":fmt(u.actual)]));
        }
        const selection=(name,versions,id)=>select(name,versions.map(r=>[r.id,version(r)]),"选择配方",id,true);
        async function details(id,code,company){
            const item=scope.items.get(code);
            const versions=data.recipes.filter(r=>r.code===code&&r.company===company);
            const rev=++revision;
            drawer("菜品与配方详情",overview(item)+`<label>${school(company)} · 配方版本${selection("version",versions,id)}</label>
                <div class="d-result" aria-live="polite">正在核对配方…</div>`);
            try{
                const r=await rpc("detail",{company,recipe:id,end:data.last});
                if(rev!==revision)return;
                const notify=r.sources.map(s=>`<article><strong>${esc(s.food)}</strong> ${esc(s.issue)}
                    ${s.estimated.length?"估算项目 "+esc(s.estimated.join("、")):""}<small>${esc(s.source||"来源待补")}</small></article>`).join("");
                $(".d-result").innerHTML=`${tag(r.state,active(r)?"ok":"warn")} ${nutrition(r)} ${r.default?tag("默认配方"):""}
                    <small>建档于 ${esc(r.created.slice(0,16))} · 更新于 ${esc(r.modified.slice(0,16))}</small>
                    <p>配方分类　${esc(r.category)}　·　适用年龄　${esc(r.age||"未填")}</p>
                    <p>过敏原　${esc(r.allergens||"未登记，请核对原料")}</p>
                    <p>制作方法　${esc(r.method||"未登记")}</p>
                    ${r.cost?`<article><strong>每份参考食材成本　${price(r.cost)}</strong>
                        <small>截至 ${esc(r.cost.as_of)} · 价格覆盖 ${r.cost.covered}/${r.cost.total} 行</small>
                        <small>${priceNote}</small></article>`:""}
                    <h4>每份配料 · ${r.ingredients.length} 行</h4>
                    ${table(["食材","毛料量","净料量","单位"],r.ingredients.map(i=>[esc(i.title),fmt(i.gross,5),fmt(i.net,5),esc(i.unit)]))}
                    <h4>每份营养成分</h4>
                    ${table(["指标","含量","单位","原料覆盖","说明"],r.metrics.map(m=>[esc(m.label),fmt(m.value,4),esc(m.unit),
                        fmt(m.covered)+"/"+fmt(m.total),m.value==null?tag("待补","warn"):m.estimated?tag("含估算","note"):"—"]))}
                    ${notify?`<details><summary>估算来源与资料缺项</summary>${notify}</details>`:""}
                    <h4>审核记录</h4>${r.timeline.map(e=>`<p>${esc(e.action)} · ${esc(e.person)}<small>${esc(e.time.slice(0,16))}</small></p>`).join("")||"暂无可核对的审核记录"}
                    <h4>此版本排餐记录 · ${dateRange()}</h4>${history(code,company,id)}`;
            }catch{if(rev===revision)$(".d-result").textContent="配方或授权可能已变化，请刷新核对。";}
        }
        function comparePanel(row,left=state.company,right=""){
            const grouped=group(row.versions,r=>r.company);
            left=left||grouped.keys().next().value;
            if(!right||right===left)right=[...grouped.keys()].find(s=>s!==left);
            const picker=(name,company)=>{
                const choices=[...grouped.keys()].filter(id=>name==="left"||id!==left);
                const versions=grouped.get(company);
                const preferred=versions.find(r=>r.age===state.age)||versions.find(r=>r.default)||versions[0];
                return `<label>${name==="left"?"学校甲":"学校乙"}${select(name,choices.map(id=>[id,schools.get(id).title]),"选择学校",company,true)}
                    ${selection(name+"Recipe",versions,preferred.id)}</label>`;
            };
            drawer("跨校菜品对比",overview(row.item)+`<div class="d-pickers">${picker("left",left)}${picker("right",right)}</div>
                <div class="d-result" aria-live="polite"></div>`);
            compare();
        }
        const value=name=>$("[name="+name+"]").value;
        async function compare(){
            const rev=++revision;
            const left=value("left"),right=value("right");
            $(".d-result").textContent="正在核对两校配方…";
            try{
                const [a,b]=await rpc("compare",{left_company:left,left_recipe:value("leftRecipe"),right_company:right,
                    right_recipe:value("rightRecipe"),end:data.last});
                if(rev!==revision)return;
                const delta=(x,y)=>x==null||y==null?"—":(y>x?"+":"")+fmt(y-x,5);
                const costs=a.cost||b.cost;
                const first=ingredients(a.ingredients),second=ingredients(b.ingredients);
                const material=r=>r?fmt(r.gross,5)+" / "+fmt(r.net,5):"—";
                const amount=m=>fmt(m.value,4)+(m.estimated?" *":"");
                $(".d-result").innerHTML=`${!a.age||a.age!==b.age?tag("年龄组不同或未填，请核对适用范围","warn"):""}
                    ${table(["每份配方","甲校","乙校","乙 − 甲"],[
                        ["年龄组",esc(a.age||"未填"),esc(b.age||"未填"),"—"],
                        ["过敏原",esc(a.allergens||"未登记"),esc(b.allergens||"未登记"),"—"],
                        ...(costs?[["参考食材成本",price(a.cost),price(b.cost),
                            a.cost&&b.cost&&a.cost.currency===b.cost.currency?delta(a.cost.value,b.cost.value):"—"]]:[])
                    ])}
                    ${costs?`<small>截至 ${esc(costs.as_of)} · ${priceNote}</small>`:""}
                    <h4>每份配料 · 毛料 / 净料</h4>
                    ${table(["食材","甲校","乙校","净料差额"],unique([...first.keys(),...second.keys()]).map(k=>{
                        const x=first.get(k),y=second.get(k),r=x||y;
                        return [esc(r.title)+" ("+esc(r.unit)+")",material(x),material(y),delta(x?.net,y?.net)];
                    }))}
                    <h4>每份营养成分</h4><small>* 表示含估算值，缺项不计算差额。</small>
                    ${table(["指标","甲校","乙校","乙 − 甲"],a.metrics.map(m=>{
                        const n=b.metrics.find(r=>r.key===m.key&&r.unit===m.unit);
                        return [esc(m.label)+" ("+esc(m.unit)+")",amount(m),n?amount(n):"—",delta(m.value,n?.value)];
                    }))}`;
            }catch{if(rev===revision)$(".d-result").textContent="请刷新后核对两校的配方和授权。";}
        }
        function open(row){
            if(state.view==="compare")return comparePanel(row);
            if(state.library){
                const list=scope.rows.filter(r=>r.code===row.code);
                return drawer("本站标准菜品",overview(row.item)+`<h4>授权学校配方</h4>${list.map(r=>
                    `<p>${school(r.company)} ${badge(r)} ${btn("recipe","查看配方",r.id,"link")}</p>`).join("")||"暂无学校配方记录"}`);
            }
            if(state.view==="usage"&&!state.mode){
                const ids=unique(row.history.map(u=>u.recipe));
                return drawer("菜品使用记录",overview(row.item)+`<h4>${school(row.company)} · ${dateRange()}</h4>
                    ${table(["日期 / 餐次","食堂","计划人数","日结人数","配方"],row.history.map(u=>[
                        esc(u.day)+`<small>${esc(u.meal)}</small>`,siteName(u.site),fmt(u.planned),
                        u.actual==null?"待确认":fmt(u.actual),btn("recipe",u.adjusted?"原配方":"查看",u.recipe,"link")]))}
                    <small>本次筛选涉及 ${ids.length} 份配方。调量餐次可追溯原配方。</small>`);
            }
            const v=state.age&&row.versions?.find(r=>r.age===state.age);
            return details(v?.id||row.id,row.code,row.company);
        }
        const reset=()=>Object.assign(state,{q:"",mode:"",library:false,age:"",category:"",status:"",page:1,site:""});
        let pending=null;
        function navigate(view,extra={}){
            if(state.view===view){reset();Object.assign(state,extra);draw();return;}
            pending=extra;
            return frappe.set_route(route,...(view?[view]:[]));
        }
        async function load(extra={}){
            const company=extra.company??state?.company??"";
            clear();
            const rev=revision;
            root.innerHTML=empty("正在核对授权学校与菜品…");
            try{
                const result=await rpc("overview",period);
                if(rev!==revision)return;
                data=result;schools=new Map(data.schools.map(s=>[s.id,s]));sites=new Map(data.sites.map(s=>[s.id,s]));
                comparable=comparisons(data);
                state={view:panel(frappe.get_route()),company:schools.has(company)?company:""};
                reset();Object.assign(state,extra,{company:state.company});
                root.innerHTML=`<header><nav>${Object.entries(tabs).map(([id,label])=>btn("tab",label,id,id===state.view?"on":"")).join("")}</nav>
                  <div><input name="start" type="date" value="${esc(data.first)}" aria-label="开始日期">至
                  <input name="end" type="date" value="${esc(data.last)}" aria-label="截止日期">
                  ${btn("week","本周")}${btn("apply","查询","","primary")}</div></header>
                  <div class="p-summary" aria-label="学校与食堂范围内统计"></div><main><aside><h3>辖内学校</h3>
                  <input name="schools" type="search" placeholder="学校或区划" aria-label="学校或区划" value="${esc(local)}">
                  <div class="p-schools"></div></aside><section class="p-list"><div class="p-tools"></div>
                  <div class="p-help"></div><div class="p-table"></div><footer></footer></section></main>
                  <dialog aria-label="菜品详情"></dialog>`;
                $("dialog").addEventListener("cancel",()=>{revision++;});
                draw();
            }catch{
                if(rev===revision)root.innerHTML=empty("未能加载菜品","请核对日期范围和学校授权")+btn("week","返回本周重试");
            }
        }
        root.addEventListener("input",({target:t})=>{
            if(t.name==="schools"){local=t.value;sidebar();}
            if(t.name==="search"){state.q=t.value;state.page=1;list();}
        });
        function recipe(id){
            const r=data.recipes.find(r=>r.id===id);
            if(r)return details(id,r.code,r.company);
        }
        root.addEventListener("change",({target:t})=>{
            if(t.tagName!=="SELECT")return;
            if(t.name==="version")return recipe(t.value);
            if(t.name==="left"||t.name==="right"){
                const current=data.recipes.find(r=>r.id===value("leftRecipe"));
                return comparePanel({item:scope.items.get(current.code),versions:comparable.get(current.code)},value("left"),value("right"));
            }
            if(t.name.endsWith("Recipe"))return compare();
            if(t.name==="site"){
                state.age=state.category="";
                if(t.value)state.company=sites.get(t.value).company;
            }
            state[t.name]=t.value;state.page=1;draw();
        });
        root.addEventListener("click",e=>{
            const b=e.target.closest("[data-action]"),row=e.target.closest("[data-index]");
            const a=b?.dataset.action,id=b?.dataset.id;
            if(a==="close")return close();
            if(a==="recipe")return recipe(id);
            if(a==="week"){period={};return load();}
            if(a==="apply"){
                const start=value("start"),end=value("end");
                if(!start||!end||end<start||Date.parse(end)-Date.parse(start)>92*86400000)
                    return frappe.msgprint("请选择最多 93 天的有效起止日期。");
                period={start,end};return load();
            }
            if(a==="tab")return navigate(id);
            if(a==="stat"){
                if(id==="0"){local=$("[name=schools]").value="";state.company="";}
                return navigate(["","","recipes","usage","","recipes"][id],
                    {status:["","","已发布","","待完善","营养缺项"][id],site:id==="0"?"":state.site});
            }
            if(a==="school"||a==="reset"){
                reset();state.company=id;
                if(a==="reset")local=$("[name=schools]").value="";
                return draw();
            }
            if(a==="mode"){
                state.mode=["external","detail"].includes(id)?id:"";state.library=id==="library";
                if(state.library){state.company=state.site="";}
                state.status=state.category=state.age=state.q="";state.page=1;return draw();
            }
            if(a==="layout"){card=!card;tools();return list();}
            if(a==="page"){state.page+=Number(id);return list();}
            if(row)return open(visible[Number(row.dataset.index)]);
        });
        frappe.router?.on("change",()=>{if(frappe.get_route()[0]!==route){clear();period={};pending=null;local="";}});
        wrapper.refreshDishes=()=>{
            const jump=frappe.tjySuite?.takeRegional?.(route);
            const extra=pending||{};pending=null;
            if(jump){period={};extra.company=jump.school||"";}
            return load(extra);
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshDishes();
})();
