(() => {
	const DAY="Meal Kitchen Day", WEEK="Meal Planning Week", SAMPLE="Tongjianyun Food Sample";
	const FEEDBACK="Tongjianyun Meal Class Feedback", FINDING="Tongjianyun Canteen Finding";
	const views=new WeakMap(), active=()=>frappe.get_route()[0]==="List"&&frappe.get_route()[1]===DAY;
	const api=(name,args)=>frappe.xcall("tongjianyun.canteen_ops.kitchen_day_board."+name,args,"POST");
	const esc=s=>frappe.utils.escape_html(String(s??"")), icon=s=>frappe.utils.icon(s,"sm");
	const btn=(cmd,label,cls="",attrs="")=>`<button type="button" data-cmd="${cmd}" class="db-btn ${cls}" ${attrs}>${label}</button>`;
	const badge=(s,t="")=>`<span class="wt-badge ${t}">${esc(s)}</span>`;
	const tag=s=>badge(s,({"已结算":"green","正常供餐":"green","待复核":"amber","存在异常":"red","供餐中":"blue","填写中":"blue"})[s]||"");
	const fmt=n=>new Intl.NumberFormat("zh-CN",{maximumFractionDigits:3}).format(n);
	const rate=(a,b)=>b?fmt(Math.round(a/b*1000)/10)+"%":"—";
	const dow=s=>s+"（周"+"日一二三四五六"[new Date(s+"T12:00:00Z").getUTCDay()]+"）";
	const kg=g=>fmt(g/1000)+" kg";
	const safe=s=>typeof s==="string"&&/^\/(?:private\/)?files\//.test(s);
	const withId=name=>'data-id="'+esc(name)+'"';
	const record=(type,name,label)=>type===FINDING
		? `<a class="wt-inline kd-finding-link" href="/desk/tongjianyun-canteen-finding/${encodeURIComponent(name)}">${esc(label)}</a>`
		: btn("record",esc(label),"wt-inline",`data-type="${esc(type)}" ${withId(name)}`);
	const issueSlot=f=>types.find(s=>f.finding_title?.startsWith(s+" · "))||"当日";
	const types=["早餐","早点","午餐","午点","晚餐"], tabs=["供餐记录","供餐统计分析","剩余食物分析","异常记录台账"];
	const initial=()=>({text:"",service:"",stage:"",issues:"",meal:"",site:"",from:"",to:""});
	const hasMeal=m=>m.planned_headcount>0||m.actual_headcount>0;
	function rows(v,chip=true) {
		const f=v.f,q=f.text.trim().toLowerCase();
		return v.data.rows.filter(r=>(!f.site||r.site===f.site)&&(!f.from||r.meal_date>=f.from)&&(!f.to||r.meal_date<=f.to)
			&&(!f.service||r.service===f.service)&&(!f.stage||r.stage===f.stage)&&(!f.issues||(f.issues==="有异常")===!!r.issues.length)
			&&(!f.meal||r.meals.some(m=>m.meal_type===f.meal&&hasMeal(m)))
			&&(!q||[r.meal_date,r.site,r.company,r.name,...r.issues].some(x=>String(x||"").toLowerCase().includes(q)))
			&&(!chip||matches(r,v.chip)));
	}
	const matches=(r,k)=>k==="全部"||k==="异常"&&r.issues.length||k===r.stage;
	function totals(list,today) {
		const dates=new Map();let expected=0,provided=0,served=0,left=0,weighed=0,planned=0,actual=0;
		for(const r of list){
			const group=dates.get(r.meal_date)||[];group.push(r);dates.set(r.meal_date,group);
			for(const m of r.meals){
				planned+=m.planned_headcount;actual+=m.actual_confirmed?m.actual_headcount:0;
				if(r.meal_date<=today&&m.planned_headcount>0){expected++;if(m.actual_confirmed&&m.actual_headcount>0)provided++;}
				served+=m.weigh.served;left+=m.weigh.left;weighed+=m.weigh.count;
			}
		}
		const recorded=[...dates.values()].filter(group=>group.some(r=>r.actual>0||r.confirmed&&r.issues.length));
		const normal=recorded.filter(group=>group.every(r=>r.service==="正常供餐"||r.service==="已停供")).length;
		const abnormal=recorded.filter(group=>group.some(r=>r.issues.length)).length;
		return {days:recorded.length,normal,abnormal,expected,provided,served,left,weighed,planned,actual};
	}
	function setup(list){
		const root=document.createElement("section");root.className="db-board po-board wt-board kd-board";root.setAttribute("aria-label","逐餐供餐与日结看板");list.page.main.prepend(root);
		const v={root,$:$(root),list,f:initial(),chip:"全部",tab:tabs[0],selected:new Set(),page:0,size:10,seq:0,dseq:0,auto:true};
		views.set(list,v);
		root.innerHTML=`<div class="po-top"><div class="po-path">今日供餐 <span>/</span> <strong>逐餐供餐与日结</strong></div><div data-tools></div></div>
			<header class="wt-hero kd-hero"><div><h2>${icon("utensils")} 逐餐供餐与日结</h2><p>逐餐核对就餐人数、菜品与留样，处理供餐异常并完成日结。</p></div><img alt="" src="/assets/tongjianyun/images/kitchen-service-tray.webp"></header>
			<div class="wt-metrics kd-metrics"></div><section class="kd-quick"><h3>常用<br>工作</h3><div></div></section>
			<div class="wt-switch"><nav aria-label="供餐视图"></nav></div><div class="kd-bar"><div class="wt-chips"></div><div class="wt-weeks">${btn("prevmonth","‹","","aria-label=上个月")}<input type="month" data-month aria-label="查看月份">${btn("nextmonth","›","","aria-label=下个月")}</div></div>
			<div class="wt-filters"><label>${icon("search")}<input type="search" data-f="text" aria-label="搜索供餐记录" placeholder="搜索日期、食堂、异常说明…"></label>
			<select data-f="service" aria-label="供餐状态"></select><select data-f="issues" aria-label="是否异常"></select><select data-f="stage" aria-label="日结状态"></select>
			<select data-f="meal" aria-label="供餐餐次"></select>${btn("advanced",icon("funnel")+" 高级筛选","","aria-expanded=false")}</div>
			<div class="wt-advanced" hidden><select data-f="site" aria-label="食堂"></select><label>供餐日期 <input type="date" data-f="from" aria-label="起始日期"> 至 <input type="date" data-f="to" aria-label="结束日期"></label>${btn("clear","重置筛选")}</div>
			<div class="kd-content" aria-live="polite">正在读取供餐记录…</div><footer class="wt-foot"></footer><aside class="db-drawer po-drawer wt-drawer kd-drawer" aria-label="供餐详情" tabindex="-1" hidden></aside>`;
		v.tools=v.$.find("[data-tools]");
		const actions=list.page.wrapper?.find(".page-head .page-actions").first(),heading=list.page.wrapper?.find(".page-head .page-title").first();
		const click=e=>{e.preventDefault();run(v,e.currentTarget).catch(console.error);};
		if(actions?.length&&heading?.length){v.tools.addClass("po-head-tools").prependTo(actions).on("click","[data-cmd]",click);v.$.find(".po-path").addClass("po-head-path").appendTo(heading);v.$.find(".po-top").remove();}
		v.$.on("click","[data-cmd]",click)
		.on("click",".wt-table tr[data-name]",e=>{if(!e.target.closest("button,input,a,label"))open(v,e.currentTarget.dataset.name);})
		.on("change","[data-month]",e=>{if(e.target.value)month(v,e.target.value);})
		.on("change","select[data-f],input[type=date][data-f]",e=>{v.f[e.target.dataset.f]=e.target.value;apply(v);})
		.on("input","input[type=search]",e=>{v.f.text=e.target.value;apply(v);})
		.on("change","[data-size]",e=>{v.size=Number(e.target.value);v.page=0;draw(v);})
		.on("change","[data-check],[data-all]",e=>{const f=e.target;for(const n of f.hasAttribute("data-all")?v.pageRows.map(r=>r.name):[f.value]){if(f.checked)v.selected.add(n);else v.selected.delete(n);}selection(v);})
		.on("keydown",".kd-drawer",e=>{if(e.key==="Escape"&&!document.querySelector(".modal.show"))close(v,true);});
		return v;
	}
	async function load(v,prefer=null){
		const seq=++v.seq,native=v.list.get_filters_for_args()||[],date=native.find(f=>f[1]==="meal_date"&&["=",">=","between","Between"].includes(f[2]));
		const ref=date&&(Array.isArray(date[3])?date[3][0]:date[3]);
		try{
			const d=await api("board",{month:v.month||(String(ref||"").match(/^\d{4}-\d{2}/)||[])[0]||null,filters:native});
			if(seq!==v.seq||!active())return;
			v.data=d;v.month=d.month;v.$.find("[data-month]").val(d.month);
			const names=new Set(d.rows.map(r=>r.name));for(const n of v.selected)if(!names.has(n))v.selected.delete(n);
			controls(v);draw(v);const found=rows(v),target=found.find(r=>r.name===(prefer||v.name));
			if(target)await open(v,target.name,false);
			else if(v.auto&&innerWidth>=1400&&found.length)await open(v,(found.find(r=>r.meal_date===d.today)||found[0]).name,false);
			else close(v,false,false);
		}catch(e){if(v.seq===seq)v.$.find(".kd-content").html(btn("reload","重新读取供餐记录"));console.error(e);}
	}
	function controls(v){
		const d=v.data,create=d.create&&!frappe.boot.read_only,write=d.write&&!frappe.boot.read_only;
		v.tools.html((d.exportable?btn("export",icon("download")+" 导出"):"")+btn("stats",icon("bar-chart")+" 供餐统计分析")+btn("report",icon("calendar-days")+" 月度报表")+(create?btn("today",icon("plus")+" 填写当日供餐","primary"):""));
		v.$.find(".kd-quick>div").html((create?btn("today",icon("pencil")+" 填写当日供餐","primary"):"")+(write?btn("counts",icon("users")+" 批量录入人数"):"")+btn("samples",icon("flask-conical")+" 餐食留样检查")+btn("issues",icon("triangle-alert")+" 供餐异常处理")+btn("stats",icon("bar-chart")+" 供餐统计分析"));
		const opts={service:["供餐状态",...new Set(d.rows.map(r=>r.service))],issues:["是否异常","有异常","无异常"],stage:["日结状态","待填写","填写中","待复核","已结算"],meal:["餐次",...types],site:["食堂",...new Set(d.rows.map(r=>r.site))]};
		for(const [key,[label,...vals]] of Object.entries(opts)){const sel=v.root.querySelector('select[data-f="'+key+'"]');sel.replaceChildren(new Option(label,""));for(const value of vals)sel.add(new Option(value,value));if(!vals.includes(v.f[key]))v.f[key]="";sel.value=v.f[key];}
	}
	function apply(v){
		if(!v.data)return;v.page=0;v.selected.clear();if(v.name&&!rows(v).some(r=>r.name===v.name))close(v,false,false);draw(v);
	}
	function month(v,m){v.month=m;v.page=0;v.f.from=v.f.to="";v.$.find(".wt-advanced input").val("");v.selected.clear();close(v,false,false);return load(v);}
	function metrics(v){
		const t=totals(v.data.rows.filter(r=>!v.f.site||r.site===v.f.site),v.data.today);
		const facts=[["本月供餐天数",t.days+" 天","calendar-days","有实供或已确认异常的供餐日期"],["正常供餐天数",t.normal+" 天","circle-check","该日各记录已确认且无异常"],["异常供餐天数",t.abnormal+" 天","triangle-alert","已记录供餐日中出现人数差异或整改记录的日期"],
			["正常供餐率",rate(t.normal,t.normal+t.abnormal),"activity","正常供餐天数 / 已判定正常或异常的供餐天数，供餐中且无异常的日期暂不计入"],["供餐完成率",rate(t.provided,t.expected),"clipboard-check","截至今天，已确认实供的计划餐次 / 应供餐次"],["食物剩余率",rate(t.left,t.served),"utensils","已提交班级反馈中，称重盘余总量 / 实际称重供出总量"]];
		v.$.find(".kd-metrics").html(facts.map(([label,n,i,tip],idx)=>btn("metric",`<i>${icon(i)}</i><span><small>${label}</small><b>${esc(n)}</b></span>`,"wt-metric",`data-i="${idx}" title="${tip}"`)).join(""));
	}
	const dayLink=r=>btn("open",esc(dow(r.meal_date)),"wt-task-link",withId(r.name));
	function dayRow(v,r){
		const meals=r.meals.filter(hasMeal).map(m=>m.meal_type).join(" / ")||"停供";
		return `<tr data-name="${esc(r.name)}" class="${r.name===v.name?"wt-current":""}"><td><input type="checkbox" data-check value="${esc(r.name)}" aria-label="选择 ${esc(r.meal_date)}"></td><td>${dayLink(r)}<small>${esc(r.site)}</small></td>
			<td>${esc(meals)}</td><td>${fmt(r.planned)}</td><td>${r.actual==null?"—":fmt(r.actual)}${r.actual!=null&&r.confirmed<r.meals.length?`<small>已确认 ${r.confirmed} 餐</small>`:""}</td>
			<td>${tag(r.service)}</td><td class="kd-ellipsis" title="${esc(r.issues.join("；")||r.attendance_note||"")}">${esc(r.issues[0]||r.attendance_note||"—")}</td><td>${tag(r.stage)}</td><td>${btn("open","查看","wt-inline",withId(r.name))}</td></tr>`;
	}
	function table(headers,body,check=false){
		return `<div class="wt-scroll"><table class="wt-table"><thead><tr>${check?'<th><input type="checkbox" aria-label="选择本页" data-all></th>':""}${headers.map(h=>`<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>`;
	}
	const empty=s=>`<div class="wt-empty">${esc(s)}</div>`;
	function analysis(v,list,waste){
		if(!list.length)return empty("当前筛选范围没有供餐记录");
		const rows=types.filter(s=>!v.f.meal||v.f.meal===s).map(s=>{
			const data=list.flatMap(r=>r.meals.filter(m=>m.meal_type===s));
			const confirmed=data.filter(m=>m.actual_confirmed),planned=data.reduce((n,m)=>n+m.planned_headcount,0),actual=confirmed.reduce((n,m)=>n+m.actual_headcount,0);
			const served=data.reduce((n,m)=>n+m.weigh.served,0),left=data.reduce((n,m)=>n+m.weigh.left,0),count=data.reduce((n,m)=>n+m.weigh.count,0);
			const cells=waste?[s,count,count?kg(served):"—",count?kg(left):"—",rate(left,served)]:[s,data.filter(hasMeal).length,confirmed.length,planned,confirmed.length?actual:"—",rate(actual,confirmed.reduce((n,m)=>n+m.planned_headcount,0))];
			return "<tr>"+cells.map(x=>"<td>"+esc(x)+"</td>").join("")+"</tr>";
		});
		return table(waste?["餐次","已称重明细","称重供出量","餐盘剩余量","剩余率"]:["餐次","计划或实供餐次","人数已确认","计划人次","已确认实供人次","已确认餐次就餐率"],rows.join(""))+
			(waste?'<small class="kd-note">按已提交班级反馈的称重明细汇总。</small>':"");
	}
	function issueTable(list){
		const body=[];
		for(const r of list){
			for(const m of r.meals.filter(m=>m.actual_confirmed&&!m.attendance_matched&&m.actual_headcount!==m.planned_headcount))body.push([r,m.meal_type,m.reason||"人数差异","人数已核对",btn("open","查看","wt-inline",withId(r.name)+' data-slot="'+esc(m.meal_type)+'"')]);
			for(const f of r.findings)body.push([r,issueSlot(f),f.finding_title,f.progress,record(FINDING,f.name,"办理记录")]);
		}
		return body.length?table(["供餐日期","餐次","异常情况","处理状态","操作"],body.map(([r,s,n,p,a])=>`<tr><td>${dayLink(r)}</td><td>${esc(s)}</td><td>${esc(n)}</td><td>${esc(p)}</td><td>${a}</td></tr>`).join("")):empty("当前筛选范围没有已记录的供餐异常");
	}
	function draw(v){
		const data=rows(v),base=rows(v,false);metrics(v);
		v.$.find(".wt-switch nav").html(tabs.map((s,i)=>btn("tab",s,v.tab===s?"on":"",`data-i="${i}" aria-pressed="${v.tab===s}"`)).join(""));
		v.$.find(".wt-chips").html(["全部","待填写","填写中","待复核","已结算","异常"].map(k=>btn("chip",k+" ("+base.filter(r=>matches(r,k)).length+")",v.chip===k?"on":"",`data-key="${k}"`)).join(""));
		const pages=Math.max(1,Math.ceil(data.length/v.size));v.page=Math.max(0,Math.min(v.page,pages-1));v.pageRows=data.slice(v.page*v.size,(v.page+1)*v.size);
		v.$.find(".kd-content").html(v.tab===tabs[3]?issueTable(data):v.tab!==tabs[0]?analysis(v,data,v.tab===tabs[2]):!data.length?empty("当前月份没有符合条件的供餐记录"):
			table(["供餐日期","餐次配置","计划人次","实供人次","供餐状态","异常情况","日结状态","操作"],v.pageRows.map(r=>dayRow(v,r)).join(""),true));
		v.$.find(".wt-foot").html(`<span data-selection></span><div class="wt-bulk">${v.tab===tabs[0]&&!frappe.boot.read_only?(v.data.write?btn("batchcounts","批量录入人数"):"")+(v.data.submit?btn("bulkclose","批量日结"):""):""}${v.data.exportable?btn("export","导出记录"):""}</div>
			${v.tab===tabs[0]?`<div class="wt-pager"><select data-size aria-label="每页条数">${[10,20,50].map(n=>`<option value="${n}" ${n===v.size?"selected":""}>每页 ${n} 条</option>`).join("")}</select>${btn("prev","‹","",v.page?"aria-label=上一页":"disabled aria-label=上一页")}<b>${v.page+1} / ${pages}</b>${btn("next","›","",v.page+1<pages?"aria-label=下一页":"disabled aria-label=下一页")}</div>`:""}`);
		selection(v);
	}
	function selection(v){
		v.$.find("[data-check]").each((_,el)=>{el.checked=v.selected.has(el.value);});
		const all=v.root.querySelector("[data-all]");if(all){const n=v.pageRows.filter(r=>v.selected.has(r.name)).length;all.checked=!!n&&n===v.pageRows.length;all.indeterminate=!!n&&!all.checked;}
		v.$.find("[data-selection]").text(v.selected.size?"已选择 "+v.selected.size+" 项":"共 "+(v.tab===tabs[3]?v.root.querySelectorAll(".kd-content tbody tr").length:rows(v).length)+" 条");
		const enabled=v.selected.size&&v.data.rows.every(r=>!v.selected.has(r.name)||!r.docstatus);
		v.$.find('[data-cmd=batchcounts],[data-cmd=bulkclose]').prop("disabled",!enabled);
	}
	const drawerHead=()=>`<header class="db-drawer-head"><strong>${icon("clipboard-list")} 供餐详情</strong>${btn("close","×","db-close","aria-label=关闭供餐详情")}</header>`;
	function close(v,focus=false,manual=true){
		v.dseq++;v.name=null;v.detail=null;if(manual)v.auto=false;
		v.$.removeClass("db-open").find(".kd-drawer").prop("hidden",true).empty();v.list.page.wrapper?.removeClass("kd-detail-open");
		v.$.find(".wt-current").removeClass("wt-current");if(focus&&v.opener?.isConnected)v.opener.focus({preventScroll:true});
	}
	const selectedRow=v=>v.data.rows.find(r=>r.name===v.name);
	async function open(v,name,focus=true,slot=null){
		const r=v.data.rows.find(x=>x.name===name);if(!r)return;
		const seq=++v.dseq;if(focus)v.opener=document.activeElement;
		v.name=name;v.detail=null;v.slot=slot||v.f.meal||v.slot||r.meals.find(hasMeal)?.meal_type||types[0];
		if(!r.meals.some(m=>m.meal_type===v.slot))v.slot=r.meals[0]?.meal_type;
		v.$.find("tr[data-name]").each((_,el)=>el.classList.toggle("wt-current",el.dataset.name===name));
		const pane=v.$.addClass("db-open").find(".kd-drawer").prop("hidden",false).html(drawerHead()+empty("正在读取逐餐详情…"));v.list.page.wrapper?.addClass("kd-detail-open");if(focus)pane[0].focus({preventScroll:true});
		try{const d=await api("detail",{name});if(seq!==v.dseq||!active())return;if(r.modified!==d.modified)return load(v,name);v.detail=d;detail(v);
			frappe.tjyKitchenWatch?.(v.root,d.service_hold?.previous && d.service_hold.day_name,()=>{
				if(active() && v.detail===d && v.name===name)return load(v,name);
			});}
		catch(e){if(seq===v.dseq)pane.html(drawerHead()+btn("open","重新读取详情","",withId(name)));console.error(e);}
	}
	function neighbors(v){
		const r=selectedRow(v),group=rows(v).filter(x=>x.company===r.company&&(r.canteen?x.canteen===r.canteen:x.meal_week===r.meal_week));
		return [group.find(x=>x.meal_date<r.meal_date),group.filter(x=>x.meal_date>r.meal_date).at(-1)];
	}
	function detail(v){
		const d=v.detail,r=selectedRow(v),s=v.slot,m=r.meals.find(x=>x.meal_type===s);if(!m)return;
		const menu=d.menus[s]||{},dishes=menu.dishes||[],reviews=d.reviews[s]||[],submitted=reviews.filter(x=>x.docstatus===1),samples=d.samples.filter(x=>x.meal_type===s);
		const sum=m.weigh,lines=submitted.flatMap(x=>x.observations),edit=d.can_write&&!frappe.boot.read_only,[prev,next]=neighbors(v);
		const sampleSet=new Set(samples.filter(x=>x.docstatus===1).map(x=>x.dish)),expected=[...new Set(dishes.map(x=>x.recipe).filter(Boolean))];
		const evaluations=[...new Set(lines.map(x=>x.acceptance).filter(x=>x&&x!=="未观察"))];
		const dishRows=dishes.map((x,i)=>{
			const observations=lines.filter(l=>l.dish===x.name&&l.weighed);
			const val=k=>observations.length?kg(observations.reduce((n,l)=>n+l[k],0)):"—";
			return `<tr><td>${esc(x.name)}</td><td>${x.planned_qty!=null?fmt(x.planned_qty)+" "+esc(__(x.unit||"")):"—"}</td><td>${val("served_g")}</td><td>${val("plate_g")}</td>
				<td>${reviews.length||d.create_feedback?btn("feedback",icon("pencil"),"wt-inline",`data-i="${i}" aria-label="查看或登记${esc(x.name)}反馈"`):"—"}</td></tr>`;
		}).join("");
		const sampleStatus=!d.sample_access?"无查看权限":expected.length?"已留样 "+expected.filter(x=>sampleSet.has(x)).length+" / "+expected.length+" 道":"已提交 "+samples.filter(x=>x.docstatus===1).length+" 份";
		const diff=m.actual_confirmed&&m.actual_headcount!==m.planned_headcount;
		const nonEmpty=r.issues.length>0,findings=d.findings.filter(f=>issueSlot(f)==="当日"||issueSlot(f)===s).map(f=>`<li>${tag(f.progress)}<span>${esc(f.finding_title)}</span>${record(FINDING,f.name,"查看处理")}</li>`).join("");
		const check= !d.ledger_available?"待核对业务来源":r.docstatus?"已归档":d.blockers.length?"待核对":"厨房流水可结算";
		const fact=(label,value)=>`<div><small>${label}</small><b>${value}</b></div>`;
		v.$.find(".kd-drawer").html(drawerHead()+`<div class="db-drawer-body"><div class="kd-title"><h2>${esc(dow(r.meal_date))} ${tag(r.service)}</h2><div>${btn("prevday","‹ 上一天","",prev?"":"disabled")}${btn("nextday","下一天 ›","",next?"":"disabled")}</div></div>
			<small>${esc(d.site)} · ${esc(r.name)}</small><nav class="kd-meals" aria-label="餐次">${r.meals.map(x=>btn("slot",icon(x.meal_type.includes("点")?"coffee":"utensils")+" "+esc(x.meal_type),x.meal_type===s?"on":"",`data-slot="${esc(x.meal_type)}" aria-pressed="${x.meal_type===s}"`)).join("")}</nav>
			${d.service_hold?`<p class="kd-order-hold" role="status">${esc(d.service_hold.message)} 人数登记暂不可用。${d.service_hold.day_name?btn("prior",d.service_hold.previous?"核对未结日期":"查看后续流水","wt-inline"):""}</p>`:""}
			<section><h3>供餐核对</h3><div class="kd-facts">${fact("计划供餐人数",fmt(m.planned_headcount)+" 人")}${fact("实际就餐人数",(m.actual_confirmed?fmt(m.actual_headcount)+" 人":"待确认")+(edit?btn("onecount",icon("pencil"),"wt-inline","aria-label=编辑本餐人数"):""))}${fact("就餐率",m.actual_confirmed?rate(m.actual_headcount,m.planned_headcount):"—")}</div></section>
			<section><h3>供餐菜品</h3>${dishRows?table(["菜品名称","计划供应量","称重供出量","餐盘剩余","操作"],dishRows):empty(menu.suspended?"本餐计划停供":"暂无可见菜品记录")}
			<div class="kd-strip">${fact("班级称重盘余",sum.count?kg(sum.left):"—")}${fact("剩余率",rate(sum.left,sum.served))}${fact("餐次评价",evaluations.length?esc(evaluations.join("、")):"待记录")}</div>
			${reviews.length||d.create_feedback?btn("feedback","查看 / 登记班级反馈","wt-inline"):""}</section>
			<section><div class="kd-section-title"><h3>异常与处理</h3>${d.create_finding&&!frappe.boot.read_only?btn("finding","+ 新增异常"):""}</div><ul class="kd-issues">
			${diff?`<li>${m.attendance_matched?badge("与点名一致","green"):badge("人数差异","amber")}<span>${esc(m.reason)} · 实供 ${m.actual_headcount} / 计划 ${m.planned_headcount} 人</span></li>`:""}${findings}
			${!diff&&!findings?`<li>${icon("circle-check")} ${m.actual_confirmed?"本餐暂无已记录异常":"本餐尚待核对"}</li>`:""}</ul></section>
			<section class="kd-samples"><div class="kd-section-title"><h3>餐食留样</h3>${badge(sampleStatus,expected.length&&expected.every(x=>sampleSet.has(x))?"green":"amber")}</div><div class="kd-sample-list">
			${samples.map(x=>`<div>${safe(x.photo)?`<a href="${esc(x.photo)}" target="_blank" rel="noopener"><img alt="现场留样照片" src="${esc(x.photo)}"></a>`:icon("flask-conical")}
			<span>${record(SAMPLE,x.name,dishes.find(l=>l.recipe===x.dish)?.name||x.dish||"留样记录")}<small>${x.docstatus===1?"已提交":"草稿"} · ${fmt(x.weight)} g · ${esc(String(x.sampled_at||"").slice(11,16))} · ${esc(x.person||"")}</small></span></div>`).join("")}
			${!samples.length?'<small>暂无可见留样记录</small>':""}</div>${d.create_sample&&!frappe.boot.read_only?btn("sample-new",icon("plus")+" 登记留样照片","wt-inline"):""}</section>
			<section><div class="kd-section-title"><h3>当日日结检查</h3>${tag(check)}</div><div class="kd-checks">${badge("人数已确认 "+r.confirmed+"/"+r.meals.length,r.confirmed===r.meals.length?"green":"amber")}
			${badge(d.sample_access?"当日留样 "+d.samples.filter(x=>x.docstatus===1).length+" 份":"留样不可见")}${badge(nonEmpty?"有异常记录":"暂无异常记录",nonEmpty?"amber":"")}</div>
			${d.evidence?.pending?.length?`<small>待确认人数后核对留样 · ${esc(d.evidence.pending.join("、"))}</small>`:""}
			${!r.docstatus&&d.ledger_available?btn("daily-review","打开完整日结清单","wt-inline"):""}
			${!r.docstatus&&d.blockers.length?`<ul class="kd-blockers">${d.blockers.map(x=>`<li>${esc(x)}</li>`).join("")}</ul>`:""}${r.docstatus?`<small>审核人 ${esc(d.approved_by||"—")}　${esc(String(d.approved_at||"").slice(0,16))}</small>`:""}
			</section></div><footer class="db-drawer-actions">${btn("native",r.docstatus?"查看日结单":"厨房执行单")}${edit?btn("edit","编辑人数"):""}
			${!r.docstatus&&v.data.submit&&!frappe.boot.read_only?btn("submit","提交日结并归档","primary",d.can_close?"":"disabled title=须满足日结条件并由有权限的独立审核人提交"):""}</footer>`);
	}
	function selectDays(v,batch){
		if(batch&&v.selected.size)return v.data.rows.filter(r=>v.selected.has(r.name));
		return selectedRow(v)?[selectedRow(v)]:[];
	}
	async function countDialog(v,selected,slot=null){
		if(!selected.length)return frappe.msgprint("请先在供餐记录中选择未日结的日期。");
		if(selected.some(r=>r.docstatus))return frappe.msgprint("已归档的记录无法修改人数，请选择待办理的日期。");
		const seq=v.seq;
		const holds=await api("count_holds",{names:selected.map(r=>r.name)});
		if(seq!==v.seq || !active())return;
		if(holds.length)return frappe.msgprint({
			title:"暂不能录入人数",
			message:holds.slice(0,3).map(h=>esc(h.date+" · "+h.reason)).join("<br>")+
				(holds.length>3?"<br>另有 "+(holds.length-3)+" 条受影响。":"")+
				"<br>请先核对执行顺序，或仅选择可以办理的日期。"
		});
		const items=selected.flatMap(r=>r.meals.filter(m=>!slot||m.meal_type===slot).map(m=>({r,m})));
		const body=items.map(({r,m},i)=>`<tr data-i="${i}"><td><input type="checkbox" data-use aria-label="登记此餐"></td><td>${esc(r.meal_date)}<small>${esc(r.site)}</small></td><td>${esc(m.meal_type)}</td><td>${m.planned_headcount}</td>
			<td><input type="number" min="0" step="1" data-actual value="${m.actual_confirmed?m.actual_headcount:""}" placeholder="待录入" aria-label="${esc(m.meal_type)}实际人数"></td><td><input data-reason value="${esc(m.reason||"")}" placeholder="停供或差异原因" aria-label="差异原因"></td></tr>`).join("");
		const dlg=new frappe.ui.Dialog({title:slot?"核对"+slot+"人数":"批量录入就餐人数",size:"large",fields:[{fieldname:"grid",fieldtype:"HTML",options:`<p>手动输入后自动勾选。点名人数仅供参考，请按实核对后勾选。${items.some(({m})=>m.rollcall>0)?'<button type="button" class="btn btn-default btn-xs" data-fill-presence>按点名填入空白餐次</button>':""}</p><div class="kd-count-grid">${table(["登记","供餐日期","餐次","计划人数","实际人数","说明"],body)}</div>`}],primary_action_label:"保存并确认所选人数",
			async primary_action(){
				const changes=new Map();
				for(const tr of dlg.$wrapper.find("tr[data-i]").toArray()){
					if(!tr.querySelector("[data-use]").checked)continue;
					const {r,m}=items[+tr.dataset.i],field=tr.querySelector("[data-actual]"),n=field.valueAsNumber,reason=tr.querySelector("[data-reason]").value.trim();
					if(!Number.isSafeInteger(n)||n<0)return frappe.msgprint("请为所选餐次填写非负整数人数。");
					if((!n||n!==m.planned_headcount)&&!reason)return frappe.msgprint(esc(r.meal_date+" "+m.meal_type)+" 须填写停供或人数差异原因。");
					if(!changes.has(r.name))changes.set(r.name,{name:r.name,modified:r.modified,meals:[]});
					changes.get(r.name).meals.push({slot:m.meal_type,actual:n,reason});
				}
				if(!changes.size)return frappe.msgprint("请选择本次要登记的餐次。");
				await api("update_days",{changes:[...changes.values()],action:"counts"});dlg.hide();v.selected.clear();await load(v);frappe.show_alert({message:"实供人数已保存",indicator:"green"});
			}});
		dlg.$wrapper.on("click","[data-fill-presence]",()=>{
			for(const tr of dlg.$wrapper.find("tr[data-i]").toArray()){
				const m=items[Number(tr.dataset.i)].m, actual=tr.querySelector("[data-actual]"), reason=tr.querySelector("[data-reason]");
				if(!m.rollcall || !m.planned_headcount || actual.value || reason.value || m.actual_confirmed) continue;
				actual.value=m.rollcall;
				tr.querySelector("[data-use]").checked=false;
			}
		});
		dlg.$wrapper.on("input","[data-actual],[data-reason]",e=>{e.target.closest("tr").querySelector("[data-use]").checked=true;});dlg.show();
	}
	function submitDays(v,selected){
		if(!selected.length||selected.some(r=>r.docstatus))return frappe.msgprint("请选择尚未日结的记录。");
		const changes=selected.map(r=>({name:r.name,modified:r.modified}));
		return frappe.confirm("确认复核并归档 "+changes.length+" 天供餐记录？提交后将按厨房流水核销并关闭相应餐次计划。<br>请先与食安员核对当天晨午检、留样及晒饭记录。日结不会自动补录这些台账。",async()=>{
			if(v.busy)return;v.busy=true;
			try{await api("update_days",{action:"close",changes});v.selected.clear();await load(v);frappe.show_alert({message:"日结已归档",indicator:"green"});}finally{v.busy=false;}
		});
	}
	function newFinding(v){
		const d=v.detail,slot=v.slot,request_id=Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,"0")).join("");
		const dlg=new frappe.ui.Dialog({title:slot+"供餐异常登记",fields:[
			{fieldname:"title",fieldtype:"Data",label:"异常情况",reqd:1},{fieldname:"description",fieldtype:"Small Text",label:"事实说明",reqd:1},
			{fieldname:"assigned_to",fieldtype:"Link",options:"User",label:"整改责任人",reqd:1,get_query:()=>({filters:{enabled:1}})},
			{fieldname:"due_date",fieldtype:"Date",label:"整改期限",reqd:1,default:v.data.today}],primary_action_label:"登记异常",
			async primary_action(x){await api("log_finding",{...x,name:d.name,slot,request_id});dlg.hide();await load(v);frappe.show_alert({message:"已登记到供餐异常台账",indicator:"green"});}});
		dlg.show();
	}
	function newSample(v){
		const d=v.detail,r=selectedRow(v),dishes=(d.menus[v.slot]?.dishes||[]).filter(x=>x.recipe);
		const meal=r.meals.find(m=>m.meal_type===v.slot);
		if(!meal?.actual_confirmed || !meal.actual_headcount)return frappe.msgprint("请先核对本餐实际供餐人数，再按实登记留样。");
		const make=dish=>frappe.tjyNewSample(r.meal_date,[{company:r.company,canteen:d.canteen,site:d.site,meal_day:r.name,meal_type:v.slot,...(dish?{dish}:{})}]);
		if(dishes.length<=1)return make(dishes[0]?.recipe);
		frappe.prompt([{fieldname:"dish",label:"留样菜品",fieldtype:"Select",reqd:1,options:dishes.map(x=>({label:x.name,value:x.recipe}))}],x=>make(x.dish),"登记本餐留样","填写留样记录");
	}
	function feedback(v,index){
		const d=v.detail,r=selectedRow(v),s=v.slot,reviews=d.reviews[s]||[],dish=d.menus[s]?.dishes?.[index];
		const list=reviews.filter(p=>!dish||p.observations.some(x=>x.dish===dish.name)||p.docstatus===0);
		const create=()=>frappe.new_doc(FEEDBACK,{company:r.company,canteen:d.canteen,meal_week:r.meal_week,service_date:r.meal_date,meal_type:s},doc=>{
			if(dish&&!doc.observations?.length)frappe.model.add_child(doc,"Tongjianyun Meal Dish Feedback","observations").dish=dish.name;
		});
		if(!list.length)return d.create_feedback&&!frappe.boot.read_only?create():frappe.msgprint("暂无可见班级反馈。");
		const dlg=new frappe.ui.Dialog({title:s+"班级进餐反馈",fields:[{fieldname:"records",fieldtype:"HTML",options:list.map((p,i)=>btn("feedback-record",esc(p.student_group)+" · "+(p.docstatus===1?"已提交":"草稿"),"","data-i="+i)).join(" ")}],
			primary_action_label:d.create_feedback&&!frappe.boot.read_only?"登记其他班级":"完成",primary_action(){dlg.hide();if(d.create_feedback&&!frappe.boot.read_only)return create();}});
		dlg.$wrapper.on("click","[data-cmd=feedback-record]",e=>{dlg.hide();frappe.set_route("Form",FEEDBACK,list[+e.currentTarget.dataset.i].name);});dlg.show();
	}
	function createDay(v){
		const date=v.data.today,visible=v.data.rows.filter(r=>!v.f.site||r.site===v.f.site),existing=visible.filter(r=>r.meal_date===date);
		const weeks=[...new Set(existing.map(r=>r.meal_week))];
		let dlg;
		dlg=new frappe.ui.Dialog({title:"填写当日供餐",fields:[
			{fieldname:"day",fieldtype:"Date",label:"供餐日期",default:date,reqd:1},
			{fieldname:"week",fieldtype:"Link",options:WEEK,label:"已审核周食谱",default:weeks.length===1?weeks[0]:null,reqd:1,
				get_query:()=>{const day=dlg?.get_value("day")||date;return {filters:{docstatus:1,week_start:["<=",day],week_end:[">=",day]}};}},
			{fieldname:"hint",fieldtype:"HTML",options:"<small>已有供餐记录会直接打开。</small>"}],primary_action_label:"打开供餐记录",async primary_action(x){
				const known=v.data.rows.find(r=>r.meal_week===x.week&&r.meal_date===x.day);
				const res=known||await frappe.xcall("tongjianyun.meal_kitchen.get_kitchen_day",{week_name:x.week,meal_date:x.day},"POST");
				dlg.hide();v.month=x.day.slice(0,7);v.f=initial();v.chip="全部";v.tab=tabs[0];v.page=0;v.selected.clear();v.$.find("[data-f]").val("");await load(v,res.name);
				if(v.name!==res.name)await frappe.set_route("Form",DAY,res.name);
			}});dlg.show();
	}
	function csv(filename,values){
		const cell=x=>{let s=String(x??"");if(/^[=+@\-\t\r]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';};
		const a=document.createElement("a");a.href=URL.createObjectURL(new Blob(["\uFEFF",values.map(row=>row.map(cell).join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"}));a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);
	}
	const reportRows=list=>[["供餐日期","园所","食堂","供餐单号","计划人次","实供人次（已确认）","已确认餐次","供餐状态","日结状态","异常情况","称重供出（kg）","餐盘剩余（kg）"],...list.map(r=>{
		const t=totals([r],r.meal_date);return [r.meal_date,r.company,r.site,r.name,r.planned,r.actual,r.confirmed,r.service,r.stage,r.issues.join("；")||r.attendance_note||"",t.weighed?t.served/1000:null,t.weighed?t.left/1000:null];})];
	function exportRows(v){
		if(v.tab!==tabs[0]){
			const values=v.$.find(".kd-content tr").toArray().map(tr=>Array.from(tr.cells,x=>x.innerText.trim()));
			if(values.length)return csv(v.month+"-"+v.tab+".csv",values);
		}
		csv(v.month+"-供餐记录.csv",reportRows(rows(v).filter(r=>!v.selected.size||v.selected.has(r.name))));
	}
	function report(v){
		const list=v.data.rows.filter(r=>!v.f.site||r.site===v.f.site),t=totals(list,v.data.today);
		const data=[["月份",v.month],["食堂",v.f.site||"全部可见食堂"],["供餐天数",t.days],["正常供餐天数",t.normal],["异常供餐天数",t.abnormal],["已结算记录",list.filter(r=>r.docstatus===1).length],["已确认实供人次",t.actual],["供餐完成率",rate(t.provided,t.expected)],["已称重供出量",t.weighed?kg(t.served):"—"],["已称重餐盘剩余量",t.weighed?kg(t.left):"—"],["食物剩余率",rate(t.left,t.served)]];
		const html=table(["月报指标","统计结果"],data.map(([k,n])=>`<tr><td>${esc(k)}</td><td>${esc(n)}</td></tr>`).join(""));
		const dlg=new frappe.ui.Dialog({title:v.month+" 供餐月度报表",fields:[{fieldname:"summary",fieldtype:"HTML",options:'<div class="kd-report">'+html+'</div>'}],
			primary_action_label:v.data.exportable?"导出月报":"完成",primary_action(){if(v.data.exportable)csv(v.month+"-供餐月报.csv",[...data,[],...reportRows(list)]);else dlg.hide();}});dlg.show();
	}
	function mode(v,tab){v.tab=tab;v.page=0;v.selected.clear();draw(v);}
	async function run(v,el){
		const cmd=el.dataset.cmd;if(v.busy)return;
		switch(cmd){
			case "reload":return load(v);
			case "open":return open(v,el.dataset.id,true,el.dataset.slot);
			case "close":return close(v,true);
			case "slot":v.slot=el.dataset.slot;return detail(v);
			case "prevday":case "nextday":{const r=neighbors(v)[cmd==="prevday"?0:1];if(r)return open(v,r.name);return;}
			case "prevmonth":case "nextmonth":{const d=new Date(v.month+"-01T12:00:00Z");d.setUTCMonth(d.getUTCMonth()+(cmd==="prevmonth"?-1:1));return month(v,d.toISOString().slice(0,7));}
			case "metric":{const i=+el.dataset.i;if(i===5)return mode(v,tabs[2]);if(i===2)return mode(v,tabs[3]);return mode(v,tabs[1]);}
			case "stats":return mode(v,tabs[1]);
			case "issues":v.chip="全部";return mode(v,tabs[3]);
			case "tab":return mode(v,tabs[+el.dataset.i]);
			case "chip":v.chip=el.dataset.key;return apply(v);
			case "advanced":{const f=v.root.querySelector(".wt-advanced");f.hidden=!f.hidden;el.setAttribute("aria-expanded",String(!f.hidden));return;}
			case "clear":v.f=initial();v.chip="全部";v.$.find("[data-f]").val("");return apply(v);
			case "prev":case "next":v.page+=cmd==="prev"?-1:1;return draw(v);
			case "report":return report(v);
			case "export":return exportRows(v);
			case "today":return createDay(v);
			case "counts":case "batchcounts":{let draft=v.selected.size?selectDays(v,true):[];if(!draft.length&&selectedRow(v)?.docstatus===0)draft=[selectedRow(v)];
				if(!draft.length)draft=rows(v).filter(r=>!r.docstatus);
				if(draft.length>100)return frappe.msgprint("请先筛选或选择不超过 100 条记录。");
				if(!draft.length)return frappe.msgprint("当前筛选范围没有可录入人数的草稿。");
				return countDialog(v,draft);}
			case "prior":{
				const hold=v.detail?.service_hold;
				if(!hold?.day_name)return;
				const row=selectedRow(v);
				frappe.tjyKitchenOpen={name:hold.day_name,view:hold.previous?"close":"ledger",
					returnTo:row&&{name:row.name,company:row.company,date:row.meal_date,view:"meals",slot:v.slot}};
				return frappe.set_route("Form",DAY,hold.day_name);
			}
			case "onecount":case "edit":return countDialog(v,[selectedRow(v)],cmd==="onecount"?v.slot:null);
			case "bulkclose":case "submit":return submitDays(v,cmd==="submit"?[selectedRow(v)]:selectDays(v,true));
			case "finding":return newFinding(v);
			case "feedback":return feedback(v,el.hasAttribute("data-i")?+el.dataset.i:null);
			case "sample-new":return newSample(v);
			case "samples":{const r=selectedRow(v)||rows(v).find(r=>r.meal_date===v.data.today)||rows(v)[0];
				if(!r)return frappe.msgprint("当前没有可检查的供餐记录。");if(!v.detail||v.name!==r.name)await open(v,r.name);
				v.root.querySelector(".kd-samples")?.scrollIntoView({block:"nearest"});return;}
			case "daily-review":frappe.tjyKitchenOpen={name:v.name,view:"close"};return frappe.set_route("Form",DAY,v.name);
			case "native":return frappe.set_route("Form",DAY,v.name);
			case "record":return frappe.set_route("Form",el.dataset.type,el.dataset.id);
		}
	}
	async function refresh(list){
		await Promise.all(["delivery_board","meal_purchase_order_list","weekly_task_board","kitchen_day_board"].map(n=>{
			const path="/assets/tongjianyun/css/"+n+".css";return frappe.assets.load_asset(path,path+(n==="kitchen_day_board"?"?v=20261225.order2":"?v=20261209.kd2"));
		}));
		if(!active())return;
		list.page.main.addClass("po-list-host");list.page.wrapper?.addClass("po-list-page kd-list-page");return load(views.get(list)||setup(list));
	}
	frappe.tjyKitchenBoard={refresh};
})();
