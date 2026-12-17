/* All projections use the same permission-scoped response. Monetary comparisons never cross currencies. */
(() => {
    "use strict";
    const sum=(rows,key)=>rows.reduce((n,r)=>n+Number(r[key]??0),0);
    const known=(rows,key)=>rows.some(r=>r[key]!=null)?sum(rows,key):null;
    const percent=(n,d)=>d>0?100*n/d:null;
    const avg=rows=>rows.length?rows.reduce((a,b)=>a+b,0)/rows.length:null;
    function schoolRow(s){
        const sites=s.sites, findings=sites.flatMap(t=>t.findings), purchases=s.purchases;
        const total=key=>sum(sites,key);
        const actual=known(sites,"actual"), food=sites.filter(t=>t.actual>0);
        const cost=food.length&&food.every(t=>t.food_cost!=null)?sum(food,"food_cost")/actual:null;
        const late=findings.filter(f=>f.late).length+total("missing")+total("overdue");
        const warnings=sites.flatMap(t=>t.notes).length+findings.length+total("rejected")+total("inspected")-total("accepted");
        const coverage=sites.filter(t=>t.menus||t.published||t.expected||t.orders||t.checks||t.drafts);
        const needs=sites.some(t=>t.menus>t.approved||t.approved>t.published||t.expected>t.closed||
            t.meals>t.sampled||t.orders>t.received||t.drafts||t.due>t.inspected);
        const status=late?"已逾期":warnings||needs?"待跟进":!coverage.length?"暂无记录":
            coverage.length<sites.length||sites.some(t=>!t.expected)?"待核对":"已记录";
        return {...s,actual,cost,findings,late,status,menus:total("menus"),approved:total("approved"),
            published:total("published"),orders:total("orders"),received:total("received"),closed:total("closed"),
            expected:total("expected"),sampled:total("sampled"),meals:total("meals"),due:total("due"),
            onTime:total("on_time"),inspected:total("inspected"),accepted:total("accepted"),
            todayCount:known(sites,"today_count"),amount:known(purchases,"amount"),checks:total("checks"),
            sampleRate:percent(total("sampled"),total("meals")),nutrition:avg(sites.flatMap(t=>t.nutrition)),
            pending:findings.length,stock:total("stock_only"),external:sites.length>0&&sites.every(t=>t.external)};
    }
    function compare(schools){
        const items=new Map();
        for(const s of schools)for(const p of s.prices){
            if(!(p.qty>0)||!s.currency)continue;
            const id=JSON.stringify([s.currency,p.code,p.unit]);
            if(!items.has(id))items.set(id,[]);
            items.get(id).push({...p,school:s.name,currency:s.currency,price:p.value/p.qty});
        }
        const rows=[];
        for(const group of items.values()){
            const total=sum(group,"value"),qty=sum(group,"qty");
            for(const p of group){
                const peer=group.length>1&&qty>p.qty?(total-p.value)/(qty-p.qty):null;
                const delta=peer>0?100*(p.price/peer-1):null;
                rows.push({...p,peer,delta,high:delta!=null&&delta>20+1e-7,count:group.length-1});
            }
        }
        return rows.sort((a,b)=>(b.delta??-Infinity)-(a.delta??-Infinity)||a.title.localeCompare(b.title,"zh"));
    }
    function purchases(schools){
        const vendors=new Map(), days=new Map();
        const orders=schools.flatMap(s=>s.purchases);
        for(const p of orders){
            const row=vendors.get(p.code)||{title:p.supplier,amount:0,count:0};
            row.amount+=Number(p.amount);
            row.count++;
            vendors.set(p.code,row);
            days.set(p.date,(days.get(p.date)||0)+Number(p.amount));
        }
        return {orders,amount:known(orders,"amount"),vendors:[...vendors.values()].sort((a,b)=>b.amount-a.amount),
            days:[...days.entries()].sort(([a],[b])=>a.localeCompare(b)),
            inquiry:percent(sum(orders,"inquiry"),orders.length),confirmed:percent(sum(orders,"confirmed"),orders.length),
            onTime:percent(sum(schools,"onTime"),sum(schools,"due")),
            pass:percent(sum(schools,"accepted"),sum(schools,"inspected"))};
    }
    const route="regional-supervision";
    const panelsByPath=["","operations","procurement"];
    const purchasePaths=["procurement","comparison","vendors"];
    const subFor=path=>Math.max(0,purchasePaths.indexOf(path[path.indexOf(route)+1]));
    function tabFor(path){
        const index=path.indexOf(route);
        if(index>=0&&subFor(path))return 2;
        return index<0?0:Math.max(0,panelsByPath.indexOf(path[index+1]||""));
    }
    const tabRoute=i=>panelsByPath[i]?[route,panelsByPath[i]]:[route];
    if(typeof module!=="undefined"&&module.exports)module.exports={schoolRow,compare,purchases,tabFor,tabRoute,subFor};
    if(typeof frappe==="undefined")return;

    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"区域监管中心",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-region";
        page.main.empty().append(root);
        const $=q=>root.querySelector(q);
        const esc=x=>frappe.utils.escape_html(String(x??""));
        const num=(v,n=0)=>v==null?"—":Number(v).toLocaleString("zh-CN",{maximumFractionDigits:n,minimumFractionDigits:n});
        const pct=v=>v==null?"—":num(v,1)+"%";
        const money=(v,currency,n=2)=>v==null?"—":(currency==="CNY"?"¥":esc(currency)+" ")+num(v,n);
        const tag=(v,tone="")=>`<span class="rg-tag ${tone}">${esc(v)}</span>`;
        const state=s=>tag(s.status,({"已逾期":"bad","待跟进":"warn","待核对":"warn","已记录":"ok"})[s.status]);
        const icon=k=>frappe.utils.icon(k,"sm");
        const btn=(id,title,extra="")=>`<button type="button" data-act="${id}" ${extra}>${title}</button>`;
        const empty=text=>`<div class="rg-empty">${esc(text)}</div>`;
        const metric=(label,value,hint="",tone="")=>`<div class="rg-stat ${tone}"><span>${label}</span><strong>${value}</strong><small>${hint}</small></div>`;
        const bars=(rows,max)=>rows.map(([k,v,label])=>`<div class="rg-line"><span title="${esc(k)}">${esc(k)}</span><i><b style="width:${Math.max(0,Math.min(100,max>0?100*v/max:0))}%"></b></i><strong>${label}</strong></div>`).join("")||empty("暂无可统计记录");
        const day=(d,offset)=>new Date(Date.parse(d+"T00:00:00Z")+offset*86400000).toISOString().slice(0,10);
        const ratio=(n,d)=>d?tag(n+" / "+d,n===d?"ok":"warn"):"—";
        const opts=(values,prefix,current)=>`<option value="">${prefix}</option>`+values.map(v=>
            `<option value="${esc(v)}" ${v===current?"selected":""}>${esc(v||"未设置")}</option>`).join("");
        const distinct=arr=>Array.from(new Set(arr)).sort((a,b)=>a.localeCompare(b,"zh"));
        const tabs=["数据概览","运行看板","采购看板"];
        let result,all=[],scoped=[],rows=[],tab=0,sub=0,sort="",direction=-1,seq=0,search="",status="",high=false;
        root.innerHTML=`<header class="rg-nav"><nav>${tabs.map((t,i)=>btn("tab",icon(["chart-bar","list-checks","truck"][i])+t,`data-i="${i}"`)).join("")}</nav>
            <div class="rg-role"></div>${btn("help","统计口径")}${btn("refresh",icon("refresh")+" 刷新")}</header>
            <div class="rg-filters"><div class="rg-quick">${["今天","本周","本月"].map((t,i)=>btn("date",t,`data-i="${i}"`)).join("")}</div>
            <label><input aria-label="开始日期" type="date" name="start">至<input aria-label="结束日期" type="date" name="end"></label>
            <select aria-label="市" name="city"></select><select aria-label="区县" name="district"></select>
            <select aria-label="学校" name="school"></select><select aria-label="本位币" name="currency"></select>
            ${btn("reset","重置")}</div>
            <div class="rg-display" aria-live="polite"></div>
            <dialog aria-labelledby="rg-detail-heading"><header><h3 id="rg-detail-heading"></h3>${btn("close","×",'aria-label="关闭"')}</header><article></article></dialog>`;
        const display=$(".rg-display"),dialog=$("dialog");
        const field=k=>$('[name="'+k+'"]');
        const val=k=>field(k).value;
        function period(i){
            const d=result.today;
            if(i===0)return [d,d];
            if(i===1){
                const monday=day(d,-((new Date(d+"T00:00:00Z").getUTCDay()+6)%7));
                return [monday,day(monday,6)];
            }
            const start=d.slice(0,8)+"01";
            return [start,day(day(start,32).slice(0,8)+"01",-1)];
        }
        function selectors(keep={}){
            const areas=s=>s.area?[s.area]:s.sites.length?s.sites:[{city:"",district:""}];
            const match=(t,k)=>!val(k)||(t[k]||"未设置")===val(k);
            function fill(k,values,placeholder){
                field(k).innerHTML=opts(distinct(values),placeholder,keep[k]??val(k));
            }
            fill("city",all.flatMap(areas).map(t=>t.city||"未设置"),"全部市");
            fill("district",all.flatMap(areas).filter(t=>match(t,"city")).map(t=>t.district||"未设置"),"全部区县");
            const region=all.filter(s=>areas(s).some(t=>match(t,"city")&&match(t,"district")));
            const currencies=distinct(region.map(s=>s.currency));
            field("currency").innerHTML=currencies.map(v=>`<option ${v===(keep.currency??val("currency"))?"selected":""}>${esc(v)}</option>`).join("");
            field("currency").hidden=currencies.length<2;
            scoped=region.filter(s=>s.currency===val("currency"));
            fill("school",scoped.map(s=>s.name),"全部学校");
            rows=scoped.filter(s=>!val("school")||s.name===val("school"));
        }
        function schoolLink(s){
            return btn("detail",esc(s.name),`class="rg-link" data-i="${all.indexOf(s)}"`);
        }
        function table(cols,body,blank){
            const header=cols.map(col=>{
                if(!Array.isArray(col))return `<th>${col}</th>`;
                const [text,key]=col;
                return `<th>${btn("sort",text+(key===sort?(direction===1?" ↑":" ↓"):" ↕"),`data-key="${key}"`)}</th>`;
            }).join("");
            return `<div class="rg-scroll"><table><thead><tr>${header}</tr></thead><tbody>${body.map(cells=>
                "<tr>"+cells.map(cell=>"<td>"+cell+"</td>").join("")+"</tr>").join("")}</tbody></table>${body.length?"":empty(blank||"当前筛选范围没有记录")}</div>`;
        }
        function ordered(list){
            return !sort?list:[...list].sort((a,b)=>{
                const x=a[sort],y=b[sort];
                if(x==null||y==null)return Number(x==null)-Number(y==null);
                return direction*(typeof x==="string"?x.localeCompare(y,"zh"):x-y);
            });
        }
        function heading(label,actions=""){
            return `<div class="rg-section"><h3>${label}</h3>${actions}</div>`;
        }
        const grid=content=>`<div class="rg-grid">${content}</div>`;
        const note=t=>`<div class="rg-note">${esc(t)}</div>`;
        const panels=(a,b)=>`<div class="rg-panels"><section>${a}</section><section>${b}</section></div>`;
        function overview(){
            const sites=rows.flatMap(r=>r.sites), sample=percent(sum(sites,"sampled"),sum(sites,"meals"));
            const nutrition=sites.flatMap(s=>s.nutrition), reported=rows.filter(r=>r.actual!=null);
            const currency=val("currency");
            const finance=rows.filter(r=>r.finance).map(r=>r.finance);
            const stat=metric("管辖学校",num(rows.length),sites.length+" 个启用食堂")+
                metric("在册学生",num(known(rows,"students")),rows.filter(r=>r.students!=null).length+" 校有有效班级")+
                metric("实供人次",num(known(rows,"actual")),reported.length+" 校有核验记录")+
                metric("采购金额",money(known(rows,"amount"),currency),rows.reduce((n,r)=>n+r.purchases.length,0)+" 笔已提交膳食订单")+
                metric("留样覆盖率",pct(sample),sum(sites,"sampled")+" / "+sum(sites,"meals")+" 个实供餐次")+
                metric("待整改与复核",num(sum(rows,"pending")),"当前未销项","warn");
            const nutritionBars=bars([["周营养达标率",avg(nutrition),pct(avg(nutrition))],
                ["餐次留样率",sample,pct(sample)],["配送准时率",percent(sum(rows,"onTime"),sum(rows,"due")),pct(percent(sum(rows,"onTime"),sum(rows,"due")))]],100);
            const active=rows.filter(s=>s.todayCount>0).length;
            const showToday=result.start<=result.today&&result.today<=result.end;
            const facts=`<div class="rg-facts">${metric("食堂收入",money(known(finance,"income"),currency))}
                ${metric("食堂支出",money(known(finance,"expense"),currency))}
                ${metric(showToday?"今日已核实供餐":"已核实供餐学校",num(showToday?active:reported.length)+" 校")}</div>`;
            return grid(stat)+panels(heading("供餐质量",`<small>${nutrition.length} 份有效周食谱</small>`)+nutritionBars,
                heading("食堂经营",`<small>${finance.length} 校有有效收支</small>`)+facts)+
                heading("学校对比",btn("run","查看业务运行 →",'class="rg-link"'))+
                table([["学校","name"],["在册学生","students"],["实供人次","actual"],["采购金额","amount"],["每餐食材成本","cost"],
                       ["周营养达标率","nutrition"],["留样覆盖率","sampleRate"],["未销项","pending"],"运行情况"],
                    ordered(rows).map(s=>[schoolLink(s),num(s.students),num(s.actual),money(s.amount,currency),money(s.cost,currency),
                        pct(s.nutrition),pct(s.sampleRate),num(s.pending),state(s)]));
        }
        function running(){
            const options=["已逾期","待跟进","待核对","暂无记录","已记录"];
            const list=rows.filter(s=>!status||s.status===status);
            return grid(metric("学校总数",rows.length,"所选范围")+options.map((k,i)=>metric(k,rows.filter(r=>r.status===k).length,
                ["有逾期未办事项","有事项需要核查","部分环节缺记录","未见关键业务","已见执行记录"][i],["bad","warn","","","ok"][i])).join(""))+
                heading("业务运行进度",`<select aria-label="运行状态" name="status">${opts(options,"全部状态",status)}</select>`)+
                table([["学校","name"],"食谱审核","公示","采购下单","收齐订单","日结 / 交接","留样餐次","食安检查","当前未销项","运行情况"],
                    ordered(list).map(s=>[schoolLink(s),s.external?"园外供餐":ratio(s.approved,s.menus),
                        s.published?num(s.published)+" 份":"—",s.external?"不适用":s.orders?num(s.orders)+" 单":s.stock?"已备齐":sum(s.sites,"drafts")?"草稿":"—",
                        ratio(s.received,s.orders),ratio(s.closed,s.expected),ratio(s.sampled,s.meals),s.checks||"—",s.pending,state(s)]))+
                note("点击学校查看分食堂的执行依据、异常原因和责任岗位。未见记录的环节显示 —，不据此认定正常。");
        }
        function buying(){
            const p=purchases(rows), currency=val("currency"), trend=p.days.map(([d,v])=>[d.slice(5),v,money(v,currency)]);
            const peers=compare(scoped).filter(r=>!val("school")||r.school===val("school"));
            const stats=metric("采购金额",money(p.amount,currency),p.orders.length+" 笔已提交订单")+
                metric("询价关联率",pct(p.inquiry),"订单含关联询价行")+
                metric("报价确认率",pct(p.confirmed),"已留存确认快照")+
                metric("配送准时率",pct(p.onTime),sum(rows,"due")+" 个到期批次")+
                metric("验收足量合格率",pct(p.pass),sum(rows,"inspected")+" 个有验收明细的批次")+
                metric("高价提醒",peers.filter(r=>r.high).length,"高于其他学校均价 20%","warn");
            const head=heading("采购明细",`<div class="rg-quick">${["学校采购","食材比价","供应商"].map((s,i)=>
                btn("sub",s,`data-i="${i}" aria-pressed="${sub===i}"`)).join("")}</div>`);
            if(sub===1){
                return grid(stats)+head+`<div class="rg-tools"><input name="search" type="search" aria-label="搜索食材" placeholder="输入食材名称或编码" value="${esc(search)}">
                    <label><input type="checkbox" name="high" ${high?"checked":""}> 仅看价格偏高</label>
                    <small>按同编码、同库存单位及同币种比较，参照范围为当前区域内其他授权学校。</small></div>`+
                    priceTable(peers);
            }
            const vendorBars=p.vendors.slice(0,5).map(v=>[v.title,v.amount,pct(percent(v.amount,p.amount))]);
            const charts=panels(heading("采购金额趋势","<small>按下单日</small>")+bars(trend,Math.max(0,...trend.map(r=>r[1]))),
                                heading("供应商金额占比","<small>前五名</small>")+bars(vendorBars,p.amount));
            return grid(stats)+charts+head+(sub===2?
                table(["供应商","订单笔数","采购总额","金额占比"],p.vendors.map(v=>[esc(v.title),v.count,money(v.amount,currency),pct(percent(v.amount,p.amount))])):
                table([["学校","name"],"采购笔数",["采购金额","amount"],"询价关联率","报价确认率","配送准时率","足量合格率","含退货订单","拒接批次"],
                      ordered(rows).map(s=>{
                          const r=purchases([s]);
                          return [schoolLink(s),s.purchases.length,money(s.amount,currency),pct(r.inquiry),pct(r.confirmed),pct(r.onTime),
                                  pct(r.pass),sum(s.purchases,"returned"),sum(s.sites,"rejected")];
                      })));
        }
        function priceTable(peers){
            const list=peers.filter(r=>(!high||r.high)&&[r.title,r.code].join(" ").toLowerCase().includes(search.toLowerCase()));
            return table(["学校","食材名称","库存单位","采购量","本校净单价","其他学校均价","对比学校","价差","核对"],
                list.map(r=>[schoolLink(all.find(s=>s.name===r.school)),esc(r.title),esc(__(r.unit)),num(r.qty,3),money(r.price,r.currency,4),
                    money(r.peer,r.currency,4),r.count,r.delta==null?"—":(r.delta>0?"+":"")+pct(r.delta),
                    r.high?tag("价格偏高","warn"):r.peer==null?tag("暂无可比学校"):tag("未超阈值","ok")]),"没有匹配的采购明细");
        }
        function showDialog(title,html){
            $("dialog h3").textContent=title;
            $("dialog article").innerHTML=html;
            $("dialog article").scrollTop=0;
            if(!dialog.open)dialog.showModal();
        }
        function details(s){
            const reasons=t=>{
                const issues=[];
                const add=(job,text)=>issues.push(`<li>${tag(job)}<span>${esc(text)}</span></li>`);
                if(!t.external&&!t.menus)add("保健医生","本期未见关联食谱，请核对供餐安排");
                if(t.menus>t.approved)add("园长","有 "+(t.menus-t.approved)+" 份食谱待审核或编排");
                if(t.approved>t.published||t.external&&!t.published)add("园长","请核对本期食谱公示");
                if(t.drafts)add("采购员",t.drafts+" 份采购订单仍为草稿");
                if(t.orders>t.received)add("采购员 · 供应商",(t.orders-t.received)+" 笔采购订单未收齐");
                if(t.rejected)add("采购员",t.rejected+" 个配送批次被拒接");
                if(t.overdue)add("供应商 · 采购员",t.overdue+" 个批次逾期未见到货记录");
                if(t.due>t.inspected)add("验收员",(t.due-t.inspected)+" 个到期批次未见验收明细");
                if(t.inspected>t.accepted)add("验收员",(t.inspected-t.accepted)+" 个验收批次有拒收或短缺");
                if(t.missing)add(t.external?"验收员":"厨房人员 · 库管员",t.missing+(t.external?" 次交接待核对":" 天逾期未核实日结"));
                if(t.expected>t.closed+t.missing)add("厨房人员","当日供餐待日结");
                if(t.meals>t.sampled)add("食品安全员",(t.meals-t.sampled)+" 个实供餐次未见已提交留样");
                for(const f of t.findings)add("整改责任岗",[f.category,f.status,f.due&&"截止 "+f.due,f.late&&"已逾期"].filter(Boolean).join(" · "));
                for(const n of t.notes)add(n.startsWith("采购")?"采购员":"园务负责人",n);
                return issues.length?`<ul>${issues.join("")}</ul>`:note("当前记录未识别出需跟进事项。");
            };
            showDialog(s.name,`<div class="rg-scope">${state(s)} ${result.start} 至 ${result.end} · 只读</div>`+
                grid(metric("在册学生",num(s.students))+metric("实供人次",num(s.actual))+metric("采购金额",money(s.amount,s.currency)))+
                (s.sites.map(t=>`<section>${heading(esc(t.title),tag(t.external?"园外供餐":"园内供餐"))}
                    <small>${esc(t.city||"市未设置")} · ${esc(t.district||"区县未设置")}</small>
                    <dl>${[["已公示食谱",t.published+" 份"],["收齐订单",ratio(t.received,t.orders)],
                        [t.external?"交接供餐":"已核验日结",ratio(t.closed,t.expected)],["留样餐次",ratio(t.sampled,t.meals)],
                        ["周营养达标率",pct(avg(t.nutrition))],["未销项",t.findings.length+" 项"]].map(([k,v])=>`<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>
                    <h4>跟进事项与责任岗位</h4>${reasons(t)}</section>`).join("")||empty("尚未配置启用的食堂，请联系园务负责人。"))+
                heading("本期食堂收支")+note(`收入 ${money(s.finance?.income,s.currency)} · 支出 ${money(s.finance?.expense,s.currency)}`)+
                heading("本期采购")+(s.purchases.length?table(["日期","供应商","订单金额","报价"],
                  s.purchases.map(r=>[esc(r.date),esc(r.supplier),money(r.amount,s.currency),r.confirmed?"已确认":"待核对"])):empty("本期未见已提交采购订单")));
        }
        function help(){
            showDialog("统计口径与权限",[
                ["学校范围","仅查看同一站点直接授权的非集团园所。按市、区县筛选匹配学校，统计整所学校的启用食堂。市与区县取自食堂档案。不同本位币分开查看。"],
                ["记录完整性","— 表示无依据或不适用。未销项和在册学生取当前状态。日结逾期按已审核食谱线上执行日判断。缺少排餐依据时不推算应供天数。"],
                ["供餐与营养","按餐累计已核验日结人次或园外已接收且供餐的份数。留样覆盖率按至少有一份已提交留样的实供餐次计算，不能证明菜品全部留样。营养取相交周审核快照达标率的算术平均，含食材估算值。"],
                ["收支与成本","收支仅合计生效食堂政策的成本中心总账，按记账日期归属。每餐食材成本按已核验耗用出库金额除以实供人次计算。"],
                ["采购与运行","采购金额按下单日统计已提交膳食订单含税本位币合计，退货另计笔数。业务运行也跟踪本周食谱及本期配送关联的跨期订单。询价关联率按至少一行有关联询价的订单统计。报价确认取已确认快照。"],
                ["履约与比价","按预计到货日本期已到期且未拒接批次计算准时率，验收按有已提交明细且全部足量无拒收的批次计算。单价以行未税净价换算为库存单位，按采购量加权。高于其他学校均价 20% 仅提示复核。"],
                ["开通监管","系统管理员为独立系统用户分配一个监管角色，再在用户权限中为每所学校添加适用于所有单据的公司授权。市级和区县监管须先维护所属地区。"]
            ].map(([t,d])=>`<h4>${t}</h4><p>${d}</p>`).join(""));
        }
        function render(keep){
            root.querySelectorAll('[data-act="tab"]').forEach(b=>b.setAttribute("aria-pressed",+b.dataset.i===tab));
            root.querySelectorAll('[data-act="date"]').forEach(b=>b.setAttribute("aria-pressed",period(+b.dataset.i).join() === [result.start,result.end].join()));
            $(".rg-role").textContent=result.role+" · 只读";
            selectors(keep);
            display.innerHTML=!rows.length?empty("暂无授权学校，请联系系统管理员分配园所权限。"):
                [overview,running,buying][tab]();
        }
        async function load(start,end,reset=false,jump){
            const request=++seq;
            const keep=reset?{}:Object.fromEntries(["city","district","school","currency"].map(k=>[k,val(k)]));
            if(dialog.open)dialog.close();
            result=null;all=[];scoped=[];rows=[];
            $(".rg-role").textContent="";
            root.querySelectorAll(".rg-filters select").forEach(el=>el.innerHTML="");
            display.innerHTML=empty("正在核对业务记录…");
            root.setAttribute("aria-busy","true");
            try{
                const response=await frappe.call({method:"tongjianyun.tongjianyun_supervision.regional_board.board",type:"GET",
                    args:start||end?{start,end}:{}});
                if(request!==seq)return;
                result=response.message;
                all=result.schools.map(schoolRow);
                if(jump){
                    const school=all.find(s=>s.name===jump.school);
                    Object.assign(keep,{city:"",district:"",school:school?.name||"",currency:school?.currency});
                }
                field("start").value=result.start;
                field("end").value=result.end;
                render(keep);
                if(jump?.detail&&rows.length===1&&rows[0].name===jump.school)details(rows[0]);
            }catch(e){
                if(request===seq){
                    result=null;
                    display.innerHTML=empty("加载失败，请核对监管账号、授权学校和日期范围。")+btn("refresh","重试");
                }
            }finally{if(request===seq)root.removeAttribute("aria-busy");}
        }
        function switchTab(next){
            if(next!==tab)return frappe.set_route(tabRoute(next));
        }
        root.addEventListener("click",e=>{
            const b=e.target.closest("[data-act]");
            if(!b)return;
            const {act,i,key}=b.dataset;
            if(act==="close")return dialog.close();
            if(act==="help")return help();
            if(act==="refresh")return load(val("start"),val("end"));
            if(act==="reset"){
                status="";search="";high=false;sort="";
                return load(undefined,undefined,true);
            }
            if(!result)return;
            if(act==="date")return load(...period(+i));
            if(act==="detail")return details(all[+i]);
            if(act==="tab"||act==="run")return switchTab(act==="run"?1:+i);
            if(act==="sub"&&sub!==+i)return frappe.set_route([route,purchasePaths[+i]]);
            if(act==="sort"){direction=sort===key?-direction:-1;sort=key;render();}
        });
        root.addEventListener("change",e=>{
            const el=e.target, k=el.name;
            if(["start","end"].includes(k)){
                if(val("start")&&val("end"))return load(val("start"),val("end"));
                display.innerHTML=empty("请选择完整日期范围。");
                return;
            }
            if(!result||k==="search")return;
            if(k==="status")status=el.value;
            if(k==="high")high=el.checked;
            if(k==="city")field("district").value="";
            if(["city","district","currency"].includes(k))field("school").value="";
            render();
        });
        root.addEventListener("input",e=>{
            if(e.target.name!=="search"||!result)return;
            search=e.target.value;
            $(".rg-display .rg-scroll").outerHTML=priceTable(compare(scoped).filter(r=>!val("school")||r.school===val("school")));
        });
        wrapper.refreshRegion=()=>{
            const next=tabFor(frappe.get_route()),section=subFor(frappe.get_route());
            const jump=frappe.tjySuite?.takeRegional?.(route);
            if(jump){
                tab=next;sort="";status="";sub=section;search="";high=false;
                return load(jump.start,jump.end,true,jump);
            }
            if(dialog.open)dialog.close();
            if(next!==tab||section!==sub){
                tab=next;sort="";status="";sub=section;search="";high=false;
                if(result)return render();
            }
            return load(val("start"),val("end"));
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshRegion();
})();
