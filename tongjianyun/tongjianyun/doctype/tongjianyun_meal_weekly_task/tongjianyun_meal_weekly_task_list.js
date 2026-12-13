(() => {
	const TYPE="Tongjianyun Meal Weekly Task", WEEK="Meal Planning Week";
	const api=(method,args)=>frappe.xcall("tongjianyun.canteen_ops.weekly_task_board."+method,args,"POST");
	const views=new WeakMap(),active=()=>frappe.get_route()[0]==="List"&&frappe.get_route()[1]===TYPE;
	const esc=x=>frappe.utils.escape_html(String(x??""));
	const icon=n=>frappe.utils.icon(n,"sm");
	const btn=(cmd,label,cls="",attrs="")=>`<button type="button" data-cmd="${cmd}" class="db-btn ${cls}" ${attrs}>${label}</button>`;
	const badge=(s,c="")=>`<span class="wt-badge ${c}">${esc(s)}</span>`;
	const kindNames={"编排周食谱":"营养食谱制定","食谱审核":"营养食谱审核","准备采购":"食材采购计划","逐餐供餐与日结":"逐餐供餐与日结","周核销":"厨房周核销","供餐方菜单公示":"供餐方菜单公示","到园成品交接":"到园成品交接"};
	const groups={"编排周食谱":"食谱管理","食谱审核":"食谱管理","准备采购":"食材采购","逐餐供餐与日结":"供餐管理","周核销":"核销管理","供餐方菜单公示":"食谱公示","到园成品交接":"成品交接"};
	const descriptions={"编排周食谱":"编排本周菜单并提交审核。","食谱审核":"复核本周食谱与营养搭配。","准备采购":"跟进申请、报价和订单，直至全部下单。","逐餐供餐与日结":"逐日核对供餐记录，完成厨房日结。","周核销":"复核本周厨房用料和日结记录。","供餐方菜单公示":"审核并公示供餐方提供的本周菜单。","到园成品交接":"按计划餐次确认成品到园交接。"};
	const entries=[
		["膳食制定","编排周食谱","chef-hat",WEEK],["食材采购","制定采购计划","shopping-cart","Material Request"],
		["食材验收","核对到货入库","package-check","Tongjianyun Canteen Receiving"],["供餐准备","办理厨房供餐","utensils","Meal Kitchen Day"],
		["供餐评价","查看班级反馈","clipboard-check","Tongjianyun Meal Class Feedback"],["供餐记录","查看陪餐记录","book-open","Tongjianyun Meal Companion"]
	];
	const stageTone=s=>({"已完成":"green","待审核":"amber","进行中":"blue"})[s]||"";
	const title=r=>kindNames[r.task_kind]||r.task_kind;
	const done=r=>["已完成","已取消"].includes(r.stage);
	const flagged=(r,key,today)=>key==="全部任务"||key==="我负责的"&&r.assigned_to===frappe.session.user||key==="今日到期"&&!done(r)&&r.due_date===today
		||key==="已逾期"&&!done(r)&&r.due_date<today||r.stage===key;
	const progress=r=>r.percent==null?esc(r.note||"—"):`<span class="wt-progress"><progress value="${Number(r.percent)}" max="100"></progress>${Number(r.percent)}%</span>`;
	const addDays=(s,n)=>frappe.datetime.add_days(s,n);
	const safeFile=url=>typeof url==="string" && /^\/(private\/)?files\//.test(url);
	const defaults=()=>({search:"",kind:"",site:"",stage:"",person:"",priority:"",due:""});
	function setup(list){
		const root=document.createElement("section");
		root.className="db-board po-board wt-board";root.setAttribute("aria-label","每周膳食任务看板");list.page.main.prepend(root);
		const v={list,root,$:$(root),week:"",filter:defaults(),chip:"全部任务",mode:"任务清单",page:0,size:10,selected:new Set(),auto:true,seq:0,dseq:0};
		views.set(list,v);
		root.innerHTML=`<div class="po-top"><div class="po-path">今日供餐 <span>/</span> <strong>每周膳食任务</strong></div><div data-tools></div></div>
			<header class="wt-hero"><div><small data-week-label></small><h2>每周膳食任务看板 <span data-week-state></span></h2><p>统筹本周膳食工作，跟进各岗位办理进度。</p></div>
			<img src="/assets/tongjianyun/images/receiving-produce-crate.webp" alt=""></header>
			<div class="wt-metrics" aria-label="本周任务概览"></div><section class="wt-links"><h3>常用工作入口</h3><div></div></section>
			<div class="wt-switch"><nav aria-label="任务视图"></nav><div class="wt-weeks">${btn("prevweek","‹","","aria-label=上一周")}<label title="选择供餐周"><input type="date" data-week aria-label="选择供餐周"></label>${btn("nextweek","›","","aria-label=下一周")}${btn("thisweek","本周")}</div></div>
			<div class="wt-chips"></div><div class="wt-filters"><label>${icon("search")}<input type="search" data-f="search" placeholder="搜索任务名称、负责人…" aria-label="搜索任务"></label>
			<select data-f="kind" aria-label="任务类型"></select><select data-f="stage" aria-label="状态"></select><select data-f="site" aria-label="食堂"></select>
			${btn("advanced",icon("funnel")+" 高级筛选","","aria-expanded=false")}</div><div class="wt-advanced" hidden><select data-f="person" aria-label="负责人"></select><select data-f="priority" aria-label="优先级"></select><label>截止日期 <input type="date" data-f="due"></label>${btn("clear","重置筛选")}</div>
			<div class="wt-content" aria-live="polite">正在读取本周任务…</div><footer class="wt-foot"></footer>
			<aside class="db-drawer po-drawer wt-drawer" aria-label="任务详情" tabindex="-1" hidden></aside>`;
		v.tools=v.$.find("[data-tools]");
		const heading=list.page.wrapper?.find(".page-head .page-title").first(),actions=list.page.wrapper?.find(".page-head .page-actions").first();
		const click=e=>{e.preventDefault();run(v,e.currentTarget).catch(console.error);};
		if(heading?.length&&actions?.length){
			v.tools.addClass("po-head-tools").prependTo(actions).on("click","[data-cmd]",click);
			v.$.find(".po-path").addClass("po-head-path").appendTo(heading);v.$.find(".po-top").remove();
		}
		v.$.on("click","[data-cmd]",click)
		.on("input","input[data-f=search]",e=>{v.filter.search=e.target.value;apply(v);})
		.on("change","select[data-f],input[data-f=due]",e=>{v.filter[e.target.dataset.f]=e.target.value;apply(v);})
		.on("change","[data-week]",e=>{if(e.target.value)moveWeek(v,e.target.value);})
		.on("change","[data-pagesize]",e=>{v.size=Number(e.target.value);v.page=0;draw(v);})
		.on("change","[data-check],[data-all]",e=>{const f=e.target,names=f.hasAttribute("data-all")?v.pageRows.map(r=>r.name):[f.value];
			for(const n of names){if(f.checked)v.selected.add(n);else v.selected.delete(n);}selection(v);})
		.on("click",".wt-table tr[data-name]",e=>{if(!e.target.closest("button,input,label,a"))open(v,e.currentTarget.dataset.name);})
		.on("keydown",".wt-drawer",e=>{if(e.key==="Escape"&&!document.querySelector(".modal.show"))close(v,true);});
		return v;
	}
	async function load(v){
		const seq=++v.seq,native=v.list.get_filters_for_args()||[];
		const fixed=native.find(f=>f[1]==="week_start"&&f[2]==="=");
		try{
			const data=await api("board",{week:fixed?.[3]||v.week||null,filters:native});
			if(!active()||seq!==v.seq)return;
			v.fixed=!!fixed;v.data=data;v.week=data.week;
			const existing=new Set(data.rows.map(r=>r.name));for(const n of v.selected)if(!existing.has(n))v.selected.delete(n);
			v.$.find("[data-week]").val(data.week).prop("disabled",v.fixed);v.$.find(".wt-weeks button").prop("disabled",v.fixed);
			controls(v);draw(v);
			const visible=filtered(v);
			if(v.name&&visible.some(r=>r.name===v.name))await open(v,v.name,false);
			else if(v.auto&&window.innerWidth>=1400&&visible.length)await open(v,(visible.find(r=>r.stage==="进行中")||visible[0]).name,false);
			else close(v,false,false);
		}catch(e){if(seq===v.seq){v.$.find(".wt-content").html(btn("reload","重新读取本周任务"));}console.error(e);}
	}
	function controls(v){
		const d=v.data;
		v.tools.html((d.exportable?btn("export",icon("download")+" 导出"):"")+btn("calendar",icon("calendar-days")+" 任务日历")+
			(d.create&&!frappe.boot.read_only?btn("create",icon("plus")+" 新建每周膳食任务","primary"):""));
		v.$.find("[data-week-label]").html(icon("calendar-days")+" 第 "+d.number+" 周　"+esc(d.week)+" 至 "+esc(d.end));
		const state=d.rows.length&&d.rows.every(done)?"已结束":d.rows.length&&d.end>=d.today&&d.week<=d.today?"执行中":"";
		v.$.find("[data-week-state]").text(state).prop("hidden",!state);
		v.$.find(".wt-links>div").html(entries.map(([a,b,i,dt],k)=>frappe.model.can_read(dt)?btn("entry",`<i>${icon(i)}</i><span><b>${a}</b><small>${b}</small></span><em>›</em>`,"wt-entry",`data-i="${k}"`):"").join(""));
		const config={kind:["任务类型","task_kind",title],stage:["状态","stage",r=>r.stage],site:["食堂","canteen",r=>r.site],person:["负责人","assigned_to",r=>r.person],priority:["优先级","priority",r=>r.priority]};
		for(const [key,[label,field,name]] of Object.entries(config)){
			const select=v.root.querySelector('select[data-f="'+key+'"]'),pairs=new Map(d.rows.filter(r=>r[field]).map(r=>[r[field],name(r)]));
			select.replaceChildren(new Option(label,""));for(const [value,text] of pairs)select.add(new Option(text,value));
			if(!pairs.has(v.filter[key]))v.filter[key]="";select.value=v.filter[key];
		}
	}
	function filtered(v,withChip=true){
		const f=v.filter,q=f.search.trim().toLowerCase();
		return v.data.rows.filter(r=>(!q||[title(r),r.task_kind,r.name,r.person,r.assigned_to,r.site,r.term_title].some(s=>String(s||"").toLowerCase().includes(q)))
			&&(!f.kind||r.task_kind===f.kind)&&(!f.stage||r.stage===f.stage)&&(!f.site||r.canteen===f.site)&&(!f.person||r.assigned_to===f.person)
			&&(!f.priority||r.priority===f.priority)&&(!f.due||r.due_date===f.due)&&(!withChip||flagged(r,v.chip,v.data.today)));
	}
	function apply(v){
		if(!v.data)return;
		v.page=0;v.selected.clear();if(v.name&&!filtered(v).some(r=>r.name===v.name))close(v,false,false);draw(v);
	}
	function moveWeek(v,date){
		if(v.fixed)return;v.week=date;v.page=0;v.selected.clear();close(v,false,false);return load(v);
	}
	function taskButton(r){return btn("open",esc(title(r)),"wt-task-link",`data-name="${esc(r.name)}"`);}
	function rowHtml(v,r){
		const due=flagged(r,"已逾期",v.data.today)?"已逾期":flagged(r,"今日到期",v.data.today)?"今日到期":"";
		return `<tr data-name="${esc(r.name)}" class="${v.name===r.name?"wt-current":""}"><td><input type="checkbox" data-check value="${esc(r.name)}" aria-label="选择 ${esc(title(r))}"></td>
			<td>${taskButton(r)}<small>${esc(r.site)}</small></td><td>${badge(groups[r.task_kind]||r.task_kind,"green")}</td><td>${badge(r.priority||"—",r.priority==="紧急"?"red":r.priority==="重要"?"amber":"")}</td>
			<td>${esc(r.person)}</td><td>${esc(r.due_date)}${due?`<small class="wt-alert">${due}</small>`:""}</td><td>${badge(r.stage,stageTone(r.stage))}</td>
			<td>${progress(r)}</td><td>${btn("open","查看","wt-inline",`data-name="${esc(r.name)}"`)}</td></tr>`;
	}
	function calendar(v,rows){
		const days=Array.from({length:7},(_,i)=>addDays(v.week,i));
		const cell=(day,label,items)=>`<section class="${day===v.data.today?"wt-today":""}"><small>${label}</small><b>${esc(day.slice(5))}</b>
			${items.length?items.map(r=>`<div>${taskButton(r)}${badge(r.stage,stageTone(r.stage))}</div>`).join(""):"<em>无到期任务</em>"}</section>`;
		const other=rows.filter(r=>!days.includes(r.due_date));
		return `<div class="wt-calendar">${days.map((d,i)=>cell(d,"周"+"一二三四五六日"[i],rows.filter(r=>r.due_date===d))).join("")}</div>`+
			(other.length?`<h4>供餐周外到期</h4>${other.map(r=>`<div>${esc(r.due_date)} · ${taskButton(r)}</div>`).join("")}`:"");
	}
	function owners(rows){
		const groups=new Map();for(const r of rows){if(!groups.has(r.assigned_to))groups.set(r.assigned_to,[]);groups.get(r.assigned_to).push(r);}
		return `<div class="wt-owners">${Array.from(groups.values(),items=>`<section><h4>${icon("user")} ${esc(items[0].person)} <small>${items.length} 项</small></h4>
			${items.map(r=>`<div>${taskButton(r)}${badge(r.stage,stageTone(r.stage))}<small>${esc(r.due_date)}</small></div>`).join("")}</section>`).join("")}</div>`;
	}
	function draw(v){
		const base=filtered(v,false),rows=filtered(v),d=v.data,count=k=>base.filter(r=>flagged(r,k,d.today)).length;
		v.$.find(".wt-metrics").html([["全部任务","本周任务总数","clipboard-list"],["已完成","已完成","circle-check"],["进行中","进行中","clock"],["今日到期","今日到期","calendar-days"],["已逾期","已逾期","triangle-alert"]].map(([key,label,i])=>
			btn("chip",`<i>${icon(i)}</i><span><small>${label}</small><b>${count(key)} <em>项</em></b></span><em>›</em>`,"wt-metric",`data-key="${key}"`)).join(""));
		v.$.find(".wt-switch nav").html(["任务清单","任务日历","按责任人"].map(k=>btn("mode",k+(k==="任务清单"?"（"+rows.length+"）":""),v.mode===k?"on":"",`data-mode="${k}" aria-pressed="${v.mode===k}"`)).join(""));
		v.$.find(".wt-chips").html(["全部任务","我负责的","今日到期","已逾期","待审核"].map(k=>btn("chip",k+" <b>"+count(k)+"</b>",v.chip===k?"on":"",`data-key="${k}" aria-pressed="${v.chip===k}"`)).join("")+
			(["已完成","进行中"].includes(v.chip)?btn("chip",v.chip+" ×","on",'data-key="全部任务"'):""));
		const pages=Math.max(1,Math.ceil(rows.length/v.size));v.page=Math.max(0,Math.min(v.page,pages-1));v.pageRows=rows.slice(v.page*v.size,(v.page+1)*v.size);
		const content=v.mode==="任务日历"?calendar(v,rows):!rows.length?'<div class="wt-empty">本周没有符合条件的任务</div>':v.mode==="按责任人"?owners(rows):
			`<div class="wt-scroll"><table class="wt-table"><thead><tr><th><input type="checkbox" data-all aria-label="选择本页任务"></th>${["任务名称","任务类型","优先级","负责人","截止日期","状态","进度","操作"].map(s=>`<th>${s}</th>`).join("")}</tr></thead><tbody>${v.pageRows.map(r=>rowHtml(v,r)).join("")}</tbody></table></div>`;
		v.$.find(".wt-content").html(content);
		const mayEdit=!frappe.boot.read_only;
		v.$.find(".wt-foot").html(`<span data-selection></span><div class="wt-bulk">${v.mode==="任务清单"&&mayEdit?
			(d.submit?btn("complete","批量完成"):"")+(d.write?btn("assign","分配负责人")+btn("date","调整截止日期"):"")+(d.delete?btn("delete","批量删除"):""):""}</div>
			${v.mode==="任务清单"?`<div class="wt-pager"><select data-pagesize aria-label="每页任务数">${[10,20,50].map(n=>`<option value="${n}" ${n===v.size?"selected":""}>每页 ${n} 条</option>`).join("")}</select>
			${btn("prev","‹","",v.page?"aria-label=上一页":"disabled aria-label=上一页")}<b>${v.page+1} / ${pages}</b>${btn("next","›","",v.page<pages-1?"aria-label=下一页":"disabled aria-label=下一页")}</div>`:""}`);
		selection(v);
	}
	function selection(v){
		v.$.find("[data-check]").each((_,f)=>{f.checked=v.selected.has(f.value);});
		const all=v.root.querySelector("[data-all]");if(all){const n=v.pageRows.filter(r=>v.selected.has(r.name)).length;all.checked=n>0&&n===v.pageRows.length;all.indeterminate=!!n&&!all.checked;}
		v.$.find("[data-selection]").text(v.selected.size?"已选择 "+v.selected.size+" 项":"共 "+filtered(v).length+" 项");
		const draft=v.selected.size>0&&v.data.rows.every(r=>!v.selected.has(r.name)||!r.docstatus);
		v.$.find(".wt-bulk button").prop("disabled",!draft);
	}
	const drawerHead=()=>`<header class="db-drawer-head"><strong>${icon("clipboard-list")} 任务详情</strong>${btn("close","×","db-close","aria-label=关闭任务详情")}</header>`;
	function close(v,focus=false,manual=true){
		v.dseq++;v.name=null;v.detail=null;if(manual)v.auto=false;
		v.$.removeClass("db-open").find(".wt-drawer").prop("hidden",true).empty();
		v.list.page.wrapper?.removeClass("wt-detail-open");v.$.find(".wt-current").removeClass("wt-current");
		if(focus&&v.opener?.isConnected)v.opener.focus({preventScroll:true});
	}
	async function open(v,name,focus=true){
		const r=v.data.rows.find(x=>x.name===name);if(!r)return;
		const seq=++v.dseq;if(focus)v.opener=document.activeElement;v.name=name;v.detail=null;
		v.$.find("tr[data-name]").each((_,el)=>el.classList.toggle("wt-current",el.dataset.name===name));
		const box=v.$.addClass("db-open").find(".wt-drawer").prop("hidden",false).html(drawerHead()+'<div class="wt-empty">正在读取任务详情…</div>');
		v.list.page.wrapper?.addClass("wt-detail-open");
		if(focus)box[0].focus({preventScroll:true});
		try{
			const d=await api("detail",{name});if(seq!==v.dseq||!active())return;
			v.detail=d;drawDetail(v,r,d);
		}catch(e){if(seq===v.dseq)box.html(drawerHead()+btn("open","重新读取详情","",`data-name="${esc(name)}"`));console.error(e);}
	}
	const record=(dt,name,label)=>btn("record",esc(label),"wt-inline",`data-dt="${esc(dt)}" data-id="${esc(name)}"`);
	function workItems(r,c){
		const m=c.menu,p=c.procurement,h=c.handoff,ok=m.docstatus===1,has=m.state==="linked";
		if(c.external){
			const list=[{label:"审核供餐方菜单",done:c.published,link:c.publication&&record("Tongjianyun Meal Publication",c.publication,"查看菜单")}];
			if(["逐餐供餐与日结","到园成品交接"].includes(r.task_kind))list.push({label:"到园交接 "+c.accepted+" / "+c.total+" 餐",done:c.total>0&&c.accepted===c.total});
			return list;
		}
		if(c.service?.days?.length)return c.service.days.map(day=>({label:day.date+" · "+day.status,done:day.status==="已日结",link:day.record&&record("Meal Kitchen Day",day.record,"查看日结")}));
		if(c.service?.restricted)return [{label:"当前账号无权查看供餐日安排",done:false}];
		const menuLink=has&&record(WEEK,m.menu,"查看食谱");
		const items=[{label:"关联本周食谱",done:has,link:menuLink}];
		if(r.task_kind==="编排周食谱")items.push({label:"食谱送审",done:ok||h?.pending});
		else {
			items.push({label:"审核本周食谱",done:ok});
			if(r.task_kind==="准备采购" && p?.inquiry)items.push({label:p.next_step||"跟进报价",done:false,link:record("Request for Quotation",p.inquiry,"跟进询价")});
			if(r.task_kind==="准备采购")items.push({label:p?.status||"核对采购需求",done:Boolean(p?.complete),link:p?.request&&record("Material Request",p.request,"查看申请")});
			if(r.task_kind==="周核销")items.push({label:"完成厨房周核销",done:!!c.reconciled_at});
			if(r.task_kind==="逐餐供餐与日结")items.push({label:"核对计划供餐日及日结",done:r.docstatus===1});
		}
		return items;
	}
	function drawDetail(v,r,d){
		const c=d.context,check=workItems(r,c),checked=check.filter(x=>x.done).length,ed=d.write&&!frappe.boot.read_only,finished=r.docstatus===1;
		const m=c.menu,delivered=check.length>0&&checked===check.length;
		const steps=[["创建任务","done",r.creation],["办理业务",finished||delivered?"done":checked||r.stage==="进行中"?"current":"",null],
			["核对交付",finished?"done":delivered?"current":"",null],["任务办结",finished?"done":"",r.confirmed_at]];
		const facts=[["任务类型",groups[r.task_kind]||r.task_kind],["优先级",r.priority||"未设置"],["负责人",r.person],["所属食堂",r.site],["截止日期",r.due_date],["学期项目",r.term_title]];
		let deliverable=m.title||({ "编排周食谱":"送审周食谱","食谱审核":"已审核周食谱","准备采购":"已下单明细或库存核对记录","逐餐供餐与日结":"逐日厨房日结","周核销":"厨房周核销记录","供餐方菜单公示":"已公示的供餐菜单","到园成品交接":"到园交接记录"})[r.task_kind];
		if(c.service||c.procurement||r.task_kind==="周核销")deliverable=c.service?"逐日厨房日结":c.procurement?(c.procurement.request||c.procurement.status):"厨房周核销记录";
		const prerequisite=c.external?"本周园外供餐计划":["编排周食谱","供餐方菜单公示"].includes(r.task_kind)?"本周供餐安排":r.task_kind==="食谱审核"?"编排人提交本周食谱":r.task_kind==="周核销"?"本周厨房供餐及日结":"已审核的本周食谱";
		const hist=d.history.map(h=>`<li><strong>${esc(h.text)}</strong><small>${esc(h.by||"")}　${esc(String(h.at).slice(0,16))}</small></li>`);
		const files=d.attachments.filter(f=>safeFile(f.file_url)),h=c.handoff;
		v.$.find(".wt-drawer").html(drawerHead()+`<div class="db-drawer-body"><header class="wt-detail-title"><h2>${esc(title(r))} ${badge(r.stage,stageTone(r.stage))}</h2><p>第 ${v.data.number} 周 · ${esc(r.name)}</p></header>
			<ol class="wt-steps">${steps.map(([label,state,at],idx)=>`<li class="${state}"><b>${state==="done"?"✓":idx+1}</b><strong>${label}</strong><small>${at?esc(String(at).slice(5,16)):state==="current"?"进行中":""}</small></li>`).join("")}</ol>
			<section><h3>基本信息</h3><dl class="wt-facts">${facts.map(([k,val])=>`<div><dt>${k}</dt><dd>${esc(val||"—")}</dd></div>`).join("")}</dl></section>
			<section><h3>任务说明</h3><p class="wt-description">${esc(d.remarks||descriptions[r.task_kind]||r.task_kind)}</p><div class="wt-pair"><div><b>前置条件</b><span>${esc(prerequisite)}</span></div><div><b>任务交付物</b><span>${esc(deliverable||"—")}</span></div></div></section>
			<section><h3>执行清单 <small>（${checked}/${check.length}）</small></h3><ul class="wt-checklist">${check.map(x=>`<li><b class="${x.done?"ok":""}" aria-label="${x.done?"已完成":"待办理"}">${x.done?"✓":"○"}</b><span>${esc(x.label)}</span>${x.link||""}</li>`).join("")}</ul>
			${h?.note?`<p>退回原因　${esc(h.note)}</p>`:""}</section>
			<section><h3>相关附件 <small>（${files.length}）</small></h3><div class="wt-files">${files.map(f=>`<a href="${esc(f.file_url)}" target="_blank" rel="noopener">${icon("file-text")} ${esc(f.file_name)} <small>${Math.ceil((f.file_size||0)/1024)} KB</small></a>`).join("")||'<small>暂无附件</small>'}${ed?btn("upload","添加附件","wt-inline"):""}</div></section>
			<section><h3>操作记录</h3><ol class="wt-log">${hist.slice(0,3).join("")}</ol>${hist.length>3?`<details><summary>查看其余 ${hist.length-3} 条</summary><ol class="wt-log">${hist.slice(3).join("")}</ol></details>`:""}</section></div>
			<footer class="db-drawer-actions">${ed?btn("edit","编辑任务")+btn("reschedule","调整截止日期"):""}
			${!frappe.boot.read_only&&r.task_kind==="编排周食谱"&&h?.can_send?btn("review","提交审核","primary"):r.task_kind==="食谱审核"&&h?.can_review?btn("review-menu","审核食谱","primary"):!frappe.boot.read_only&&d.submit&&r.stage==="已完成"?btn("finish","确认办结","primary"):btn("native",r.docstatus?"查看任务单":"办理任务","primary")}</footer>`);
	}
	function saveCsv(v){
		const rows=filtered(v).filter(r=>!v.selected.size||v.selected.has(r.name));
		const data=[["供餐周","任务编号","任务名称","食堂","负责人","优先级","截止日期","状态","进度"],...rows.map(r=>[r.week_start,r.name,title(r),r.site,r.person,r.priority,r.due_date,r.stage,r.percent==null?r.note:r.percent+"%"])];
		const field=x=>{let s=String(x??"");if(/^[=+@\-\t\r]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';};
		const url=URL.createObjectURL(new Blob(["\uFEFF",data.map(row=>row.map(field).join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"}));
		const a=document.createElement("a");a.href=url;a.download=v.week+"-每周膳食任务.csv";a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);
	}
	function mutate(v,action,single=false){
		const rows=single?v.data.rows.filter(r=>r.name===v.name):v.data.rows.filter(r=>v.selected.has(r.name));
		if(!rows.length)return;
		const payload=rows.map(r=>({name:r.name,modified:single?v.detail.modified:r.modified}));
		async function save(value,remarks){
			if(v.busy)return;v.busy=true;
			try{
				await api("update_tasks",{tasks:payload,action,value,remarks});v.selected.clear();await load(v);frappe.show_alert({message:"已更新 "+rows.length+" 项任务",indicator:"green"});
			}finally{v.busy=false;}
		}
		if(action==="delete"||action==="complete")return frappe.confirm((action==="delete"?"删除所选草稿任务？":"核对业务记录并提交办结？")+" 共 "+rows.length+" 项。",()=>save());
		const fields=action==="assign"?[{fieldtype:"Link",fieldname:"value",label:"新负责人",options:"User",reqd:1,get_query:()=>({filters:{enabled:1,user_type:"System User"}})}]:
			[{fieldtype:"Date",fieldname:"value",label:"截止日期",default:rows.length===1?rows[0].due_date:null,reqd:1}];
		if(action==="edit")fields.push({fieldtype:"Small Text",fieldname:"remarks",label:"办理说明",default:v.detail.remarks||""});
		const dlg=new frappe.ui.Dialog({title:action==="edit"?"编辑任务":action==="assign"?"分配负责人":"调整截止日期",fields,primary_action_label:"保存",
			async primary_action(x){await save(x.value,x.remarks);dlg.hide();}});dlg.show();
	}
	function entry(v,index){
		const dt=entries[index][3],f={},site=v.filter.site||([...new Set(v.data.rows.map(r=>r.canteen))].length===1?v.data.rows[0]?.canteen:"");
		const siteRow=v.data.rows.find(r=>r.canteen===site);
		if(siteRow)f.company=siteRow.company;
		if(site&&[WEEK,"Tongjianyun Canteen Receiving","Tongjianyun Meal Class Feedback","Tongjianyun Meal Companion"].includes(dt))f[dt===WEEK?"custom_tjy_canteen":"canteen"]=site;
		const dates=JSON.stringify([[">=",v.week],["<=",v.data.end]]);
		if(dt===WEEK)f.week_start=v.week;
		if(dt==="Meal Kitchen Day"||dt==="Tongjianyun Meal Companion")f.meal_date=dates;
		if(dt==="Tongjianyun Meal Class Feedback")f.service_date=dates;
		if(dt==="Material Request")f.schedule_date=dates;
		return frappe.set_route("List",dt,f);
	}
	async function run(v,el){
		const a=el.dataset.cmd;if(v.busy)return;
		switch(a){
			case "reload":return load(v);
			case "open":return open(v,el.dataset.name);
			case "close":return close(v,true);
			case "chip":v.chip=el.dataset.key;return apply(v);
			case "calendar":case "mode":v.mode=a==="calendar"?"任务日历":el.dataset.mode;v.selected.clear();v.page=0;return draw(v);
			case "prevweek":case "nextweek":return moveWeek(v,addDays(v.week,a==="prevweek"?-7:7));
			case "thisweek":return moveWeek(v,v.data.today);
			case "advanced":{const pane=v.root.querySelector(".wt-advanced");pane.hidden=!pane.hidden;el.setAttribute("aria-expanded",String(!pane.hidden));return;}
			case "clear":v.filter=defaults();v.chip="全部任务";v.$.find("[data-f]").val("");return apply(v);
			case "prev":case "next":v.page+=a==="prev"?-1:1;return draw(v);
			case "create":{const r=v.data.rows.find(r=>r.canteen===v.filter.site)||v.data.rows[0];
				const unique=new Set(v.data.rows.filter(x=>!v.filter.site||x.canteen===v.filter.site).map(x=>x.term_project)).size===1;
				return frappe.new_doc(TYPE,{week_start:v.week,...(unique&&r?{company:r.company,canteen:r.canteen,term_project:r.term_project}:{})});}
			case "entry":return entry(v,+el.dataset.i);
			case "export":return saveCsv(v);
			case "record":return frappe.set_route("Form",el.dataset.dt,el.dataset.id);
			case "native":return frappe.set_route("Form",TYPE,v.name);
			case "upload":{const name=v.name;return new frappe.ui.FileUploader({doctype:TYPE,docname:name,make_attachments_public:false,allow_toggle_private:false,on_success:()=>v.name===name&&open(v,name,false)});}
			case "review-menu":return frappe.set_route("Form",WEEK,v.detail.context.menu.menu);
			case "review":{const name=v.detail.context.menu.menu,modified=v.detail.menu_modified;
				return frappe.confirm("将本周食谱提交给审核责任人？",async()=>{await frappe.xcall("tongjianyun.canteen_ops.menu_handoff.handoff",{name,modified,action:"send"});await load(v);});}
			case "edit":return mutate(v,"edit",true);
			case "reschedule":return mutate(v,"date",true);
			case "finish":return mutate(v,"complete",true);
			case "assign":case "date":case "delete":case "complete":return mutate(v,a);
		}
	}
	async function refresh(list){
		await Promise.all(["delivery_board","meal_purchase_order_list","weekly_task_board"].map(key=>{
			const path="/assets/tongjianyun/css/"+key+".css";return frappe.assets.load_asset(path,path+"?v=20261209.wt2");
		}));
		if(!active())return;
		list.page.main.addClass("po-list-host");list.page.wrapper?.addClass("po-list-page wt-list-page");
		return load(views.get(list)||setup(list));
	}
	frappe.tjyWeeklyTaskBoard={refresh};
})();
