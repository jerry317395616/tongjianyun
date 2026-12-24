(() => {
	const type = "Purchase Order", delivery = "Tongjianyun Canteen Delivery", receiving = "Tongjianyun Canteen Receiving";
	const setting = (frappe.listview_settings[type] ||= {}), views = new WeakMap();
	const api = (method, args) => frappe.xcall("tongjianyun.canteen_ops.purchase_order_board." + method, args, "POST");
	const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[c]);
	const icon = name => frappe.utils.icon(name, "sm");
	const mealLayout = () => !!frappe.tjyMealDesk && frappe.router.doctype_layout === frappe.tjyMealDesk.purchaseOrderLayout;
	const active = () => frappe.get_route()[0] === "List" && frappe.get_route()[1] === type && mealLayout();
	const writable = () => !frappe.boot.read_only;
	const stages = ["全部","待确认","采购中","待到货","待入库","待开票","已完成"];
	const cards = [["待确认","clipboard","等待采购确认"],["采购 / 配送中","truck","正在履行订单"],["待入库","package","等待验收入库"],["待开票","file","等待供应商开票"]];
	const colors = {"待确认":"blue","采购中":"blue","待到货":"purple","待入库":"amber","待开票":"amber","部分开票":"blue","已完成":"green","已开票":"green","合格":"green","待验收":"amber","拒收":"red","数量不符":"red"};
	const badge = text => `<span class="db-badge ${colors[text] || ""}">${esc(text)}</span>`;
	const button = (cmd, label, cls="", attrs="") => `<button type="button" data-cmd="${cmd}" class="db-btn ${cls}" ${attrs}>${label}</button>`;
	const idAttr = name => `data-id="${esc(name)}"`;
	const qty = (n, u) => `${flt(n).toLocaleString("zh-CN", {maximumFractionDigits:8})} ${esc(__(u || ""))}`;
	const pct = r => r.total ? Math.round(100*r.done/r.total) : 0;
	const money = r => esc(format_currency(r.grand_total,r.currency));
	const section = (title, body) => `<details open class="db-section"><summary>${title}</summary><div>${body}</div></details>`;
	const date = d => d ? esc(String(d).slice(0,10)) : "—";
	const keyQuery = v => ({...v.query, filters:v.list.get_filters_for_args()});
	let current;

	function setup(list) {
		const root=document.createElement("section");
		root.className="db-board po-board";root.setAttribute("aria-label","膳食采购订单");
		list.page.main.prepend(root);
		const v={list, root, $:$(root), query:{stage:"全部",limit:20,offset:0}, selected:new Map(), seq:0, detailSeq:0, auto:true, queue:[]};
		views.set(list,v);
		root.innerHTML=`<div class="po-top"><div class="po-path">采购验收 <span>/</span> <strong>采购订单</strong></div><div data-tools></div></div>
		<section class="db-welcome po-hero"><img alt="" src="/assets/tongjianyun/images/meal-procurement-ingredients.webp"><div><h2>采购订单</h2><p>管理食堂食材采购订单，跟踪配送、验收、入库及开票。</p></div></section>
		<div class="db-cards po-cards" aria-label="订单概览"></div>
		<div class="db-controls"><form class="db-filters"><label class="db-search">${icon("search")}<input type="search" name="search" aria-label="搜索订单" placeholder="搜索订单号、供应商名称、采购计划…" /></label>
		<select name="supplier" aria-label="供应商"><option value="">供应商</option></select><select name="canteen" aria-label="食堂"><option value="">食堂</option></select>
		<label class="po-dates"><span>预计到货</span><input type="date" name="start" aria-label="预计到货开始日期"><span>至</span><input type="date" name="end" aria-label="预计到货结束日期"></label>
		${button("more",icon("filter")+" 更多筛选","","aria-expanded=false")}
		<div class="po-more" hidden><label>开票状态 <select name="invoice"><option value="">全部</option>${["未开票","部分开票","已开票"].map(s=>`<option>${s}</option>`).join("")}</select></label>
		<label><input name="issues_only" type="checkbox" value="1"> 仅显示异常</label>${button("clear","重置筛选","db-link")}</div></form><div class="db-tabs"></div></div>
		<div class="db-list"><div class="db-tools po-bulk"></div><div class="db-table-wrap" aria-live="polite"></div><footer class="db-pager"></footer></div>
		<aside class="db-drawer po-drawer" aria-label="采购订单详情" tabindex="-1" hidden></aside>`;
		v.tools=v.$.find("[data-tools]");
		const header=list.page.wrapper?.find(".page-head"), actions=header?.find(".page-actions").first(), title=header?.find(".page-title").first();
		if(actions?.length && title?.length){
			v.tools.addClass("po-head-tools").prependTo(actions).on("click","[data-cmd]",e=>{e.preventDefault();act(v,e.currentTarget).catch(console.error);});
			v.$.find(".po-path").addClass("po-head-path").appendTo(title);
			v.$.find(".po-top").remove();
		}
		const form=root.querySelector("form");
		form.addEventListener("submit",e=>{e.preventDefault();apply(v);});
		v.$.on("input","[name=search]",()=>{clearTimeout(v.timer);v.timer=setTimeout(()=>apply(v),260);})
			.on("change",".db-filters select,.db-filters input:not([type=search])",()=>apply(v))
			.on("input","[data-line-search]",()=>showLines(v))
			.on("change","[data-line-date],[data-line-group]",()=>showLines(v))
			.on("change","[data-limit]",e=>{v.query.limit=Number(e.target.value);v.query.offset=0;load(v);})
			.on("change","[data-row-check]",e=>{const id=e.target.value;e.target.checked?v.selected.set(id,v.data.rows.find(r=>r.name===id)):v.selected.delete(id);render(v);})
			.on("change","[data-check-all]",e=>{for(const row of v.data.rows)e.target.checked?v.selected.set(row.name,row):v.selected.delete(row.name);render(v);})
			.on("click","[data-cmd]",e=>{e.preventDefault();act(v,e.currentTarget).catch(console.error);})
			.on("click","tr[data-row]",e=>{if(!e.target.closest("button,a,input,label"))open(v,e.currentTarget.dataset.row);})
			.on("keydown",".po-drawer",e=>{if(e.key==="Escape"&&!document.querySelector(".modal.show"))close(v);});
		return v;
	}

	function apply(v) {
		if(!active())return;
		const values=Object.fromEntries(new FormData(v.root.querySelector("form")));
		if(values.start && values.end && values.start>values.end){frappe.show_alert({message:"结束日期不能早于开始日期",indicator:"orange"});return;}
		Object.assign(v.query,values,{issues_only:values.issues_only?1:0,offset:0});
		v.selected.clear();load(v);
	}

	async function load(v) {
		if(!active()||current!==v)return;
		const seq=++v.seq;
		v.$.find(".db-list").attr("aria-busy","true");
		try {
			const data=await api("board",keyQuery(v));
			if(seq!==v.seq||!active()||current!==v)return;
			if(v.query.offset && v.query.offset>=data.total){v.query.offset=Math.max(0,Math.floor((data.total-1)/v.query.limit)*v.query.limit);return load(v);}
			if(v.query.supplier && v.data) data.suppliers={...v.data.suppliers,...data.suppliers};
			v.data=data;
			for(const row of data.rows)if(v.selected.has(row.name))v.selected.set(row.name,row);
			for(const [key,options,label] of [["supplier",data.suppliers,"供应商"],["canteen",data.canteens,"食堂"]]){
				const sel=v.root.querySelector(`select[name=${key}]`);sel.replaceChildren(new Option(label,""));
				for(const [value,text] of Object.entries(options))sel.add(new Option(text,value));
				if(v.query[key]&&!options[v.query[key]])sel.add(new Option(v.query[key],v.query[key]));
				sel.value=v.query[key]||"";
			}
			render(v);
			if(v.auto && data.rows.length && window.innerWidth>=1400){v.auto=false;open(v,data.rows[0].name,false);}
		} catch(error) {
			if(seq===v.seq && active()){v.$.find(".db-table-wrap").html(`<div class="db-empty">订单读取失败。${button("retry","重新加载")}</div>`);}
			console.error(error);
		} finally {if(seq===v.seq)v.$.find(".db-list").attr("aria-busy","false");}
	}

	function render(v) {
		const {rows,total,counts}=v.data, n=v.selected.size, size=v.query.limit, page=Math.floor(v.query.offset/size)+1;
		v.tools.html((v.data.export?button("export",icon("download")+" 导出"):"")+(v.data.create&&writable()?button("new","＋ 添加膳食采购订单","primary"):""));
		v.$.find(".po-cards").html(cards.map(([s,i,sub])=>button("stage",`<i>${icon(i)}</i><span>${s}<strong>${counts[s]||0}<small> 笔</small></strong><em>${sub}</em></span><b>›</b>`,"db-card",`data-stage="${s}" aria-pressed="${v.query.stage===s}"`)).join(""));
		const tabs=[...stages,...["已暂停","已关闭","已取消"].filter(s=>counts[s]||v.query.stage===s)];
		v.$.find(".db-tabs").html(tabs.map(s=>button("stage",`${s} <b>${counts[s]||0}</b>`,v.query.stage===s?"po-active":"",`data-stage="${s}" aria-pressed="${v.query.stage===s}"`)).join(""));
		const dis=n?"":"disabled";
		v.$.find(".po-bulk").html(`<span>${n?`已选择 <b>${n}</b> 项 ${button("unselect","取消选择","db-link")}`:"选择订单以批量办理"}</span><div>
			${writable()?button("remind-many","批量催单","",dis)+button("arrive-many","批量标记到货","",dis)+button("receive-many","批量验收入库","",dis):""}
			${v.data.export?button("export-selected","批量导出","",dis):""}</div>`);
		const heads=["采购订单号","供应商","采购计划","预计到货","订单金额","到货进度","订单状态","开票状态","异常提醒","操作"];
		const body=rows.map(r=>`<tr data-row="${esc(r.name)}" aria-selected="${v.id===r.name||v.selected.has(r.name)}"><td><input type="checkbox" data-row-check value="${esc(r.name)}" aria-label="选择 ${esc(r.name)}" ${v.selected.has(r.name)?"checked":""}></td>
			<td>${button("open",esc(r.name),"db-link po-number",idAttr(r.name))}</td><td title="${esc(r.supplier_name)}">${esc(r.supplier_name||r.supplier)}</td>
			<td class="po-plan" title="${esc(r.week_title)}">${esc(r.week_title)}</td><td>${date(r.schedule_date)}</td><td class="po-amount">${money(r)}</td>
			<td><small>${r.done} / ${r.total} 项　${pct(r)}%</small><progress max="100" value="${pct(r)}"></progress></td><td>${badge(r.stage)}</td><td>${badge(r.invoice)}</td>
			<td>${r.issues.length?`<span class="db-issue" title="${esc(r.issues.join("、"))}">${esc(r.issues.join("、"))}</span>`:r.replenished?badge("已补齐 "+r.replenished+" 项"):"—"}</td>
			<td>${button("open",({"待入库":"验收","待开票":"开票","已完成":"查看"})[r.stage]||"处理","po-handle",idAttr(r.name))}</td></tr>`).join("");
		v.$.find(".db-table-wrap").html(`<table class="db-table"><thead><tr><th><input type="checkbox" data-check-all aria-label="选择本页订单"></th>${heads.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table>${rows.length?"":'<div class="db-empty"><h3>没有符合条件的采购订单</h3>可调整筛选条件或从周食谱添加订单。</div>'}`);
		const all=v.root.querySelector("[data-check-all]"), selected=rows.filter(r=>v.selected.has(r.name)).length;
		all.disabled=!rows.length;all.checked=!!rows.length&&selected===rows.length;all.indeterminate=!!selected&&selected<rows.length;
		v.$.find(".db-pager").html(`<span>共 <strong>${total}</strong> 笔采购订单</span><div><select data-limit aria-label="每页条数">${[10,20,50,100].map(i=>`<option value="${i}" ${i===size?"selected":""}>每页 ${i} 条</option>`).join("")}</select>${button("prev","‹","","aria-label=上一页 "+(page===1?"disabled":""))}<b>${page}</b>${button("next","›","","aria-label=下一页 "+(v.query.offset+size>=total?"disabled":""))}</div>`);
	}

	const head = () => `<header class="db-drawer-head"><strong>${icon("file")} 采购订单详情</strong>${button("close","×","db-close","aria-label=关闭详情")}</header>`;
	function dirty(v){try{return !!v.root.querySelector("iframe")?.contentWindow?.cur_frm?.is_dirty?.();}catch{return false;}}
	function close(v,force=false) {
		if(!force&&dirty(v))return frappe.confirm("退出会放弃单据中尚未保存的修改，继续退出？",()=>close(v,true));
		const edited=!!v.root.querySelector("iframe");v.auto=false;v.detailSeq++;const id=v.id;v.id=null;v.detail=null;v.queue=[];
		v.$.removeClass("db-open").find(".po-drawer").prop("hidden",true).empty();
		if(v.data)render(v);if(edited)load(v);
		v.$.find("[data-cmd=open]").filter((_,b)=>b.dataset.id===id).first()[0]?.focus({preventScroll:true});
	}
	async function open(v,id,focus=true,force=false) {
		if(!force&&dirty(v))return frappe.confirm("切换会放弃尚未保存的修改，继续？",()=>open(v,id,focus,true));
		const seq=++v.detailSeq;v.id=id;v.detail=null;
		const drawer=v.$.addClass("db-open").find(".po-drawer").prop("hidden",false).html(head()+'<p class="db-calm">正在读取订单…</p>');
		if(focus)drawer[0].focus({preventScroll:true});if(v.data)render(v);
		try {
			const d=await api("detail",{name:id});if(seq!==v.detailSeq||!active())return;
			v.detail=d;draw(v);
		} catch(error) {
			if(seq===v.detailSeq)drawer.html(head()+`<div class="db-empty">订单详情读取失败。${button("reopen","重试")}</div>`);console.error(error);
		}
	}
	function docButton(dt,name,label=name) {
		return button("document",esc(label),"db-link",`data-type="${esc(dt)}" ${idAttr(name)}`);
	}
	function showLines(v) {
		const area=v.root.querySelector("[data-line-area]"), d=v.detail;
		const group=area.querySelector("[data-line-group]").value;
		const date=area.querySelector("[data-line-date]").value;
		const query=area.querySelector("[data-line-search]").value.trim().toLowerCase();
		const items=d.lines.filter(l=>(!date||l.due===date)&&[l.title,l.code].join(" ").toLowerCase().includes(query));
		const groups=new Map();
		for (const l of items) {
			const k=group==="food"?JSON.stringify([l.code,l.unit]):l.due;
			if (!groups.has(k))groups.set(k,[]);
			groups.get(k).push(l);
		}
		const summary=group==="food"?"种食材":"个日期";
		area.querySelector("[data-line-count]").textContent=`${groups.size} ${summary} · ${items.length} 行`;
		const html=[...groups.values()].map(rows=>{
			const first=rows[0];
			const sum=rows.reduce((n,r)=>n+r.qty,0);
			const label=group==="food"?esc(first.title)+" · "+qty(sum,first.unit):esc(first.due||"日期未填");
			return `<details class="po-line-group" ${groups.size===1?"open":""}><summary>${label}（${rows.length} 行）</summary>
				<table class="db-lines"><thead><tr><th>${group==="food"?"需用日期":"食材名称"}</th><th>采购</th><th>到货</th><th>验收</th></tr></thead>
				<tbody>${rows.map(l=>`<tr><td>${esc(group==="food"?l.due:l.title)}</td><td>${qty(l.qty,l.unit)}</td><td>${qty(l.arrived,l.unit)}</td><td>${badge(l.result)}</td></tr>`).join("")}</tbody></table></details>`;
		}).join("");
		area.querySelector("[data-line-results]").innerHTML=html||"<p>没有匹配的明细，请调整关键词或日期。</p>";
	}
	function lineTools(d) {
		const dates=[...new Set(d.lines.map(l=>l.due).filter(Boolean))].sort();
		return `<div data-line-area hidden><div style="display:flex;flex-wrap:wrap;gap:6px;margin:8px 0">
			<input type="search" data-line-search class="form-control" placeholder="搜索食材名称或编码" aria-label="搜索食材名称或编码">
			<select data-line-date aria-label="需用日期"><option value="">全部日期</option>${dates.map(x=>`<option>${esc(x)}</option>`).join("")}</select>
			<select data-line-group aria-label="汇总方式"><option value="food">按食材汇总</option><option value="day">按需用日期</option></select>
			<small data-line-count aria-live="polite"></small></div>
			<div data-line-results style="max-height:42vh;overflow:auto"></div></div>`;
	}
	function checkAmounts(d) {
		const a=d.amount_check;
		if(!a || (!Number(a.delta)&&!a.zeros))return "";
		const num=x=>Number(x).toLocaleString("zh-CN",{maximumFractionDigits:10});
		return `<div class="db-calm">行金额合计 ${num(a.posted)} ${esc(d.currency)} · 数量 × 单价合计 ${num(a.raw)} · 差额 ${num(a.delta)}。
			${a.zeros?a.zeros+" 行乘积非零，行金额为零。":""}请核对逐行取整，结算以实际单据为准。</div>`;
	}
	function draw(v) {
		const d=v.detail, steps=["已确认","采购中","待到货","待入库","待开票"];
		const phase=({"采购中":1,"待到货":2,"待入库":3,"待开票":4,"已完成":5})[d.stage]??-1;
		const facts=[["供应商",d.supplier_name||d.supplier],["食堂",d.canteen_title||"—"],["采购计划",d.week_title],["预计到货",d.schedule_date]];
		const row=l=>`<tr><td>${esc(l.title)}</td><td>${qty(l.qty,l.unit)}</td><td>${qty(l.arrived,l.unit)}</td><td>${badge(l.result)}</td></tr>`;
		const docs=(label,dt,rows)=>rows.length?`<div class="po-docs"><small>${label}</small>${rows.map(r=>docButton(dt,r.name)).join("")}</div>`:"";
		const batches=d.batches.map(b=>`<div class="po-batch"><span>${docButton(delivery,b.name)} ${badge(b.progress)}</span>${b.receipt?docButton(receiving,b.receipt,"验收单"): ""}</div>`).join("");
		const links=batches+docs("采购入库","Purchase Receipt",d.stock_records)+docs("供应商对账","Tongjianyun Canteen Reconciliation",d.statements)+docs("采购发票","Purchase Invoice",d.invoices);
		v.$.find(".po-drawer").html(head()+`<div class="db-drawer-body"><h2>${esc(d.name)} ${badge(d.stage)}</h2>
		<ol class="db-steps">${steps.map((s,i)=>`<li class="${i<=phase?"done":""}" ${i===phase?'aria-current="step"':""}><i>${i<phase?"✓":i===phase?"●":""}</i>${s}</li>`).join("")}</ol>
		${section("基本信息",`<dl>${facts.map(([k,x])=>`<div><dt>${k}</dt><dd>${esc(x)}</dd></div>`).join("")}<div><dt>订单金额</dt><dd>${money(d)}</dd></div></dl>${checkAmounts(d)}`)}
		${section("到货进度",`<strong>${d.done} / ${d.total} 项（${pct(d)}%）</strong><progress max="100" value="${pct(d)}"></progress><div class="po-chips">${badge("已到齐 "+d.done+" 项")}${badge("待到齐 "+(d.total-d.done)+" 项")}${badge(d.exceptions+" 项验收异常")}${d.replenished?badge("已补齐 "+d.replenished+" 项"):""}</div>${d.issues.length?`<p class="po-warning">${esc(d.issues.join(" · "))}</p>`:""}`)}
		${section(`食材明细 <small>（共 ${d.total} 项）</small>`,`<table class="db-lines"><thead><tr><th>食材名称</th><th>采购数量</th><th>已到货</th><th>验收结果</th></tr></thead><tbody>${d.lines.slice(0,3).map(row).join("")}</tbody></table>${lineTools(d)}${d.total>3?button("lines","查看全部 "+d.total+" 项 ›","db-link","aria-expanded=false"):""}`)}
		${section("配送、入库与发票",links||'<span class="db-calm">尚无关联单据</span>')}</div>
		<footer class="db-drawer-actions">${writable()&&d.can_write&&["采购中","待到货"].includes(d.stage)?button("remind","催促到货"):""}
		${writable()&&d.batches.some(b=>b.can_arrive)?button("arrive","登记到货","primary"):""}${writable()&&d.awaiting.length?button("receive","办理验收入库","primary"):""}
		${d.stage==="待开票"&&d.statements.length?button("billing","办理开票","primary"):""}
		${writable()&&d.can_ship?button("ship","创建配送批次",d.transit.length?"":"primary"):""}
		${button("order",d.stage==="待确认"?"审核订单":"打开订单",d.stage==="待确认"?"primary":"")}</footer>`);
	}

	function embed(v,dt,name) {
		const drawer=v.$.find(".po-drawer").html(head()+`<div class="db-editor-title">${button("back","‹ 返回订单","db-link")}<strong>${esc(__(dt))}</strong>${v.queue.length?button("queue-next","下一批 ›"):""}</div>`);
		const frame=$("<iframe>",{title:__(dt),allow:"camera 'self'; geolocation 'self'"}).appendTo(drawer)[0];
		frame.onload=()=>{try{const style=frame.contentDocument.createElement("style");
			style.textContent=".desk-sidebar,.layout-side-section,.navbar,.body-sidebar-container,.app-sidebar,.sidebar-toggle-btn,.page-breadcrumbs{display:none!important}.layout-main-section-wrapper,.container,.page-container,.page-body{max-width:100%!important;margin-inline:0!important;width:100%!important}.page-head{top:0!important}";
			frame.contentDocument.head.append(style);}catch{/* Outside Desk the browser controls the frame. */}};
		frame.src=dt===type?frappe.tjyMealDesk.purchaseOrderLink(name):frappe.utils.get_form_link(dt,name);
	}
	async function exportRows(v,selection) {
		const args=keyQuery(v), picked=new Set(v.selected.keys()), rows=[];
		for(let offset=0;;offset+=100){
			const d=await api("board",{...args,offset,limit:100});if(!d.export)return;
			rows.push(...d.rows.filter(r=>!selection||picked.has(r.name)));if(offset+100>=d.total)break;
		}
		const cell=x=>{let s=String(x??"");if(/^[=+@\-\t\r]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';};
		const matrix=[["采购订单号","供应商","采购计划","食堂","预计到货","币种","订单金额","已到齐项","总项数","订单状态","开票状态","异常提醒"],...rows.map(r=>[r.name,r.supplier_name||r.supplier,r.week_title,r.canteen_title,r.schedule_date,r.currency,r.grand_total,r.done,r.total,r.stage,r.invoice,r.issues.join("、")])];
		const url=URL.createObjectURL(new Blob(["\ufeff"+matrix.map(r=>r.map(cell).join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"}));
		const a=document.createElement("a");a.href=url;a.download="膳食采购订单.csv";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
	}
	function addOrder(v) {
		const dlg=new frappe.ui.Dialog({title:"添加膳食采购订单",fields:[
			{fieldname:"week",fieldtype:"Link",options:"Meal Planning Week",label:"来源周食谱",reqd:1,get_query:()=>({filters:{docstatus:1}})},
			{fieldname:"supplier",fieldtype:"Link",options:"Supplier",label:"供应商",reqd:1},
			{fieldname:"arrival",fieldtype:"Date",label:"逾期需求的预计到货日",default:frappe.datetime.get_today()}],
			primary_action_label:"创建订单草稿",async primary_action(values){
				const rows=await frappe.xcall("tongjianyun.meal_purchasing.purchase_order_candidates",{week_name:values.week});
				if(!rows.length)return frappe.msgprint("该周食谱没有待下单的采购明细。");
				const r=await frappe.xcall("tongjianyun.meal_purchasing.create_purchase_order_draft",{week_name:values.week,supplier:values.supplier,material_request_items:rows.map(x=>x.source_row),past_due_arrival:values.arrival});
				dlg.hide();v.auto=false;await load(v);open(v,r.purchase_order);
			}});
		dlg.set_secondary_action_label("从周食谱选择明细");dlg.set_secondary_action(()=>{const week=dlg.get_value("week");if(!week)return frappe.msgprint("请先选择来源周食谱。");dlg.hide();frappe.set_route("Form","Meal Planning Week",week);});dlg.show();
	}

	function eligible(rows,kind){
		if(kind==="remind")return rows.filter(r=>["采购中","待到货"].includes(r.stage));
		return rows.filter(r=>kind==="arrive"?r.transit.length:r.awaiting.length);
	}
	async function handle(v,rows,kind){
		const targets=eligible(rows,kind);
		if(!targets.length)return frappe.msgprint(({remind:"所选订单没有需要催办的采购。",arrive:"所选订单没有配送中的批次。",receive:"所选订单没有待验收的到货批次。"})[kind]);
		if(kind==="receive"){
			const queue=[];
			for(const r of targets){
				const d=await api("detail",{name:r.name});
				for(const b of d.batches)if(d.awaiting.includes(b.name)&&(b.receipt||d.can_receive))queue.push({order:d.name,b});
			}
			if(!queue.length)return frappe.msgprint("当前账号没有可办理的验收批次。");
			v.queue=queue;return nextReceipt(v);
		}
		const entries=targets.flatMap(r=>kind==="arrive"?r.transit.map(id=>({order:r.name,id})): [{order:r.name,id:r.name}]);
		const fields=entries.map((e,i)=>({fieldtype:"Check",fieldname:"pick_"+i,label:esc(e.id),default:1}));
		const title=kind==="remind"?"催办采购订单":"登记配送批次到货";
		const dialog=new frappe.ui.Dialog({title,fields,primary_action_label:kind==="remind"?"向采购受理人创建待办":"确认所选批次已到货",
			async primary_action(values){
				const chosen=entries.filter((_,i)=>values["pick_"+i]);
				if(!chosen.length)return frappe.msgprint("请至少选择一项。");
				const grouped=new Map();for(const e of chosen){if(!grouped.has(e.order))grouped.set(e.order,[]);grouped.get(e.order).push(e.id);}
				const failed=[];let success=0;
				for(const [name,batches] of grouped){
					try{await api(kind==="remind"?"remind":"mark_arrived",kind==="remind"?{name}:{name,batches});success++;v.selected.delete(name);}
					catch{failed.push(name);}
				}
				dialog.hide();await load(v);if(v.id)await open(v,v.id,false);
				if(failed.length)frappe.msgprint(`已办理 ${success} 笔，以下订单需核对权限或当前状态：${failed.map(esc).join("、")}`);
				else frappe.show_alert({message:kind==="remind"?"催办待办已登记":"所选批次已登记到货",indicator:"green"});
			}});dialog.show();
	}
	async function nextReceipt(v,force=false){
		if(!force&&dirty(v))return frappe.confirm("当前验收单尚未保存，继续切换？",()=>nextReceipt(v,true));
		const entry=v.queue.shift();if(!entry)return;
		await open(v,entry.order,true,true);if(v.id!==entry.order||!v.detail)return;
		const batch=v.detail.batches.find(b=>b.name===entry.b.name);
		if(!batch)return;
		if(batch.receipt)return embed(v,receiving,batch.receipt);
		const dlg=new frappe.ui.Dialog({title:"扫码验收 · "+batch.name,fields:[{fieldname:"code",fieldtype:"Data",label:"扫描或输入随货码",reqd:1}],
			primary_action_label:"打开验收单",async primary_action({code}){
				const id=await frappe.xcall("tongjianyun.canteen_ops.purchasing.receiving_from_code",{code,expected_delivery:batch.name});
				dlg.hide();embed(v,receiving,id);
			}});
		if(navigator.mediaDevices?.getUserMedia){dlg.set_secondary_action_label("摄像头扫码");dlg.set_secondary_action(()=>new frappe.ui.Scanner({dialog:true,multiple:false,on_scan:r=>dlg.set_value("code",r)}));}
		dlg.show();
	}
	async function act(v,b) {
		const cmd=b.dataset.cmd,d=v.detail;
		if(cmd==="new")return addOrder(v);
		if(cmd==="retry")return load(v);
		if(cmd==="more"){const el=v.root.querySelector(".po-more");el.hidden=!el.hidden;b.setAttribute("aria-expanded",!el.hidden);return;}
		if(cmd==="clear"){v.root.querySelector("form").reset();v.query.stage="全部";return apply(v);}
		if(cmd==="stage"){v.query.stage=b.dataset.stage;v.query.offset=0;v.selected.clear();return load(v);}
		if(cmd==="unselect"){v.selected.clear();return render(v);}
		if(cmd==="prev"||cmd==="next"){v.query.offset+=v.query.limit*(cmd==="prev"?-1:1);return load(v);}
		if(cmd.startsWith("export"))return exportRows(v,cmd==="export-selected");
		if(cmd==="open"){v.queue=[];return open(v,b.dataset.id);}
		if(cmd==="close")return close(v);
		if(cmd==="back"||cmd==="reopen"){await open(v,v.id);return load(v);}
		if(cmd==="queue-next")return nextReceipt(v);
		if(cmd.endsWith("-many"))return handle(v,[...v.selected.values()],cmd.split("-")[0]);
		if(!d)return;
		if(cmd==="lines"){const body=v.root.querySelector("[data-line-area]");body.hidden=!body.hidden;body.previousElementSibling.hidden=!body.hidden;if(!body.hidden){showLines(v);body.querySelector("input").focus();}b.textContent=body.hidden?"查看全部 "+d.total+" 项 ›":"收起明细";b.setAttribute("aria-expanded",!body.hidden);return;}
		if(["remind","arrive","receive"].includes(cmd))return handle(v,[d],cmd);
		if(cmd==="order")return embed(v,type,d.name);
		if(cmd==="document")return embed(v,b.dataset.type,b.dataset.id);
		if(cmd==="billing")return embed(v,"Tongjianyun Canteen Reconciliation",d.statements[0].name);
		if(cmd==="ship" && d.overdue)return frappe.prompt({fieldname:"agreed_day",fieldtype:"Date",label:"与供应商确认的到货日",reqd:1},async({agreed_day})=>{
			const id=await frappe.xcall("tongjianyun.canteen_ops.purchasing.create_delivery",{purchase_order:d.name,agreed_day});await load(v);embed(v,delivery,id);
		},"原需用日已过 · 按最早需用日分批","创建配送批次");
		if(cmd==="ship")return frappe.confirm("创建配送批次？已有草稿将直接打开。若有多个待送日期，本次只安排最早一天的食材，发货后可继续安排其余日期。",async()=>{
			const id=await frappe.xcall("tongjianyun.canteen_ops.purchasing.create_delivery",{purchase_order:d.name});await load(v);embed(v,delivery,id);
		});
	}
	function detach(){
		if(!current)return;
		const v=current;current=null;clearTimeout(v.timer);v.seq++;v.detailSeq++;v.id=null;v.auto=true;v.queue=[];v.selected.clear();
		v.$.removeClass("db-open").prop("hidden",true).find(".po-drawer").prop("hidden",true).empty();
		v.list.page.main.removeClass("po-list-host");v.list.page.wrapper?.removeClass("po-list-page");
	}
	async function refresh(list){
		if(!active()){detach();return;}
		await Promise.all(["delivery_board","meal_purchase_order_list"].map(name=>{
			const path="/assets/tongjianyun/css/"+name+".css";return frappe.assets.load_asset(path,path+"?v=20261209.po2");
		}));
		if(!active())return;
		const v=views.get(list)||setup(list);
		if(current&&current!==v)detach();current=v;v.$.prop("hidden",false);
		list.page.main.addClass("po-list-host");list.page.wrapper?.addClass("po-list-page");
		const filters=JSON.stringify(list.get_filters_for_args());
		if(filters!==v.lastFilters){v.lastFilters=filters;v.query.offset=0;v.selected.clear();}
		return load(v);
	}
	const nativeLoad=setting.onload,nativeRefresh=setting.refresh;
	setting.add_fields=[...new Set([...(setting.add_fields||[]),"supplier_name","custom_meal_week"])];
	setting.onload=function(list){
		nativeLoad?.call(this,list);
		const filters=list.get_filters_for_args.bind(list),link=list.get_form_link.bind(list),params=list.get_search_params.bind(list),make=list.make_new_doc.bind(list);
		list.get_filters_for_args=()=>{const f=filters();return mealLayout()?[...f,[type,"custom_meal_week","is","set"]]:f;};
		list.get_form_link=doc=>mealLayout()?frappe.tjyMealDesk.purchaseOrderLink(doc.name):link(doc);
		list.get_search_params=()=>{const p=params();if(mealLayout()){p.delete("custom_meal_week",JSON.stringify(["is","set"]));p.set("layout",frappe.tjyMealDesk.purchaseOrderLayout);}return p;};
		list.make_new_doc=()=>mealLayout()?addOrder(views.get(list)):make();
	};
	setting.refresh=function(list){nativeRefresh?.call(this,list);refresh(list).catch(console.error);};
	frappe.router.on("change",()=>{if(!active())detach();});
})();
