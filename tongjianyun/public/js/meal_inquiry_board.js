(() => {
	const RFQ = "Request for Quotation", layout = "膳食食材询价";
	const active = () => frappe.get_route()[0]==="List" && frappe.get_route()[1]===RFQ &&
		(frappe.router.doctype_layout===layout || frappe.router.current_shell==="膳食与食堂");
	const api = (method,args) => frappe.xcall("tongjianyun.canteen_ops.inquiry_board."+method,args,"POST");
	const esc = s => String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
	const icon = n => frappe.utils.icon(n,"sm");
	const btn = (act,label,cls="",attrs="") => `<button type="button" data-act="${act}" class="db-btn ${cls}" ${attrs}>${label}</button>`;
	const attr = n => `data-name="${esc(n)}"`;
	const badge = s => `<span class="db-badge ${({"进行中":"blue","已转采购订单":"blue","待评审":"amber","已完成":"green","已截止":"red","已选定":"green","推荐":"green"})[s]||""}">${esc(s)}</span>`;
	const cash = (amount,currency) => amount==null?"—":esc(format_currency(amount,currency));
	const fmt = d => d?esc(String(d).slice(0,16)):"未设置";
	const pct = (r) => r.count?Math.round(100*r.received/r.count):0;
	const tabs=["全部","进行中","待评审","已完成","已转采购订单","已关闭"];
	const cards=[["进行中","clock","收集供应商报价"],["待评审","clipboard-list","核对报价并比价"],["已完成","badge-check","已选定供应商"],["已转采购订单","shopping-cart","已关联采购订单"]];
	const paneNames=["基本信息","报价对比","食材明细","流程记录"];
	const templates=[
		{title:"常规食材询价",subject:"食堂食材询价",message:"请按清单的数量和采购单位报价，并填写有效期、供货条件和预计到货时间。"},
		{title:"临时补采询价",subject:"食堂临时补采询价",message:"请核对临时补采的规格、可供数量和最早到货时间，并注明报价有效期。"}
	];
	const views=new WeakMap();
	let current;

	function graph(item,compact=false) {
		if(!item) return '<p class="db-calm">暂无可比价格</p>';
		const pts=[...item.months,...(item.low!=null?[["本次",item.low]]:[])];
		if(pts.length<2) return `<div class="iq-single"><strong>${pts.length?Number(pts[0][1]).toFixed(2):"—"}</strong> / ${esc(__(item.unit||""))}<small>${item.months.length?esc(item.months[0][0])+" 采购均价":"暂无历史采购价"}</small></div>`;
		const values=pts.map(x=>x[1]),lo=Math.min(...values),hi=Math.max(...values),w=230,h=compact?40:76;
		const points=values.map((v,i)=>[10+(w-20)*i/(values.length-1),hi===lo?h/2:8+(h-16)*(hi-v)/(hi-lo)]);
		return `<svg class="iq-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="价格趋势"> <path d="M 10 ${h} L ${points.map(p=>p.join(" ")).join(" L ")} L ${w-10} ${h} Z" fill="currentColor" opacity=".08"/><polyline points="${points.map(p=>p.join(",")).join(" ")}" fill="none" stroke="currentColor" stroke-width="2"/>${points.map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="2.8" fill="currentColor"><title>${esc(pts[i][0])} · ${Number(values[i]).toFixed(2)}</title></circle>`).join("")}</svg>
			${compact?"":`<div class="iq-axis">${pts.map(([k])=>`<small>${esc(k)}</small>`).join("")}</div>`}`;
	}

	function mount(list) {
		const root=document.createElement("section");root.className="db-board po-board iq-board";root.setAttribute("aria-label","食材询价管理");
		list.page.main.prepend(root);
		const v={list,root,$:$(root),q:{stage:"全部",limit:20,offset:0},picked:new Map(),seq:0,detailSeq:0,auto:true,pane:"报价对比"};
		views.set(list,v);
		const dateFilter=(name,a,b)=>`<details class="iq-dates"><summary>${name}　⌄</summary><div><label>开始 <input type="date" name="${a}" aria-label="${name}起"></label><label>结束 <input type="date" name="${b}" aria-label="${name}止"></label></div></details>`;
		root.innerHTML=`<div class="po-top"><div class="po-path">采购验收 <span>/</span> <strong>食材询价</strong></div><div data-tools></div></div>
			<section class="db-welcome po-hero"><img alt="" src="/assets/tongjianyun/images/meal-procurement-ingredients.webp"><div><h2>食材询价管理</h2><p>发起食材询价、收集供应商报价，评审比价并转为采购订单。</p></div></section>
			<div class="iq-overview"><div class="db-cards po-cards"></div><div class="iq-trend"></div><div class="iq-alerts"></div></div>
			<div class="db-controls"><form class="db-filters"><label class="db-search">${icon("search")}<input type="search" name="search" aria-label="搜索询价" placeholder="搜索询价编号、名称、食材或供应商…"></label>
			<select name="canteen" aria-label="食堂"><option value="">食堂</option></select><select name="source" aria-label="申请来源"><option value="">申请来源</option><option>食谱计划</option><option>单餐变更</option><option>采购订单</option></select>
			${dateFilter("询价日期","start","end")}${dateFilter("报价截止","due_start","due_end")}${btn("more",icon("funnel")+" 高级筛选","","aria-expanded=false")}
			<div class="po-more" hidden><label><input type="checkbox" name="rising" value="1"> 仅看价格上涨</label>${btn("clear","重置筛选","db-link")}</div></form><nav class="db-tabs" aria-label="询价状态"></nav></div>
			<div class="db-list"><div class="db-tools po-bulk"></div><div class="db-table-wrap"></div><footer class="db-pager"></footer></div><aside class="db-drawer po-drawer" tabindex="-1" aria-label="食材询价详情" hidden></aside>`;
		v.tools=v.$.find("[data-tools]");
		const page=list.page.wrapper?.find(".page-head"),actions=page?.find(".page-actions").first(),heading=page?.find(".page-title").first();
		const click=e=>{e.preventDefault();act(v,e.currentTarget).catch(console.error);};
		if(actions?.length && heading?.length) {
			v.tools.addClass("po-head-tools").prependTo(actions).on("click","[data-act]",click);
			v.$.find(".po-path").addClass("po-head-path").appendTo(heading);v.$.find(".po-top").remove();
		}
		v.$.on("click","[data-act]",click).on("click","tr[data-row]",e=>{if(!e.target.closest("button,a,input,label")) open(v,e.currentTarget.dataset.row);})
		.on("submit","form",e=>{e.preventDefault();apply(v);}).on("input","[name=search]",()=>{clearTimeout(v.timer);v.timer=setTimeout(()=>apply(v),220);})
		.on("change",".db-filters select,.db-filters input:not([type=search])",()=>apply(v))
		.on("change","[data-limit]",e=>{v.q.limit=Number(e.target.value);v.q.offset=0;load(v);})
		.on("change","[data-row-pick],[data-all]",e=>{for(const r of v.data.rows) if(e.target.hasAttribute("data-all")||e.target.value===r.name){
			if(e.target.checked) v.picked.set(r.name,r); else v.picked.delete(r.name);
		}render(v);})
		.on("change","[name=offer]",e=>{v.offer=e.target.value;draw(v);})
		.on("change","[data-material]",e=>{v.material=Number(e.target.value);draw(v);})
		.on("keydown","aside",e=>{if(e.key==="Escape"&&!document.querySelector(".modal.show")) close(v);});
		return v;
	}

	function apply(v) {
		const q=Object.fromEntries(new FormData(v.root.querySelector("form")));
		if((q.start && q.end && q.start>q.end)||(q.due_start && q.due_end && q.due_start>q.due_end)) return frappe.show_alert({message:"结束日期不能早于开始日期",indicator:"orange"});
		Object.assign(v.q,q,{rising:Number(!!q.rising),offset:0});v.picked.clear();load(v);
	}
	async function load(v) {
		if(current!==v || !active()) return;
		const seq=++v.seq;v.$.find(".db-list").attr("aria-busy","true");
		try {
			const data=await api("board",{...v.q,filters:v.list.get_filters_for_args()});
			if(seq!==v.seq || !active()) return;
			if(v.q.offset && v.q.offset>=data.total){v.q.offset=Math.max(0,Math.floor((data.total-1)/v.q.limit)*v.q.limit);return load(v);}
			v.data=data;
			const sel=v.root.querySelector("[name=canteen]");sel.replaceChildren(new Option("食堂",""));
			for(const [n,label] of Object.entries(data.sites)) sel.add(new Option(label,n));
			if(v.q.canteen && !Object.hasOwn(data.sites,v.q.canteen)) sel.add(new Option(v.q.canteen,v.q.canteen));
			sel.value=v.q.canteen||"";
			for(const row of data.rows) if(v.picked.has(row.name)) v.picked.set(row.name,row);
			if(v.id && !data.rows.some(r=>r.name===v.id)) close(v,false);
			render(v);
			if(v.auto && innerWidth>=1400 && data.rows.length){v.auto=false;open(v,data.rows[0].name,false);}
		} catch(error){if(seq===v.seq)v.$.find(".db-table-wrap").html(`<div class="db-empty">询价读取失败。${btn("retry","重新加载")}</div>`);console.error(error);}
		finally{if(seq===v.seq)v.$.find(".db-list").attr("aria-busy","false");}
	}

	function render(v) {
		const d=v.data,q=v.q,n=v.picked.size,page=1+Math.floor(q.offset/q.limit),readOnly=frappe.boot.read_only;
		v.tools.html((d.export?btn("export",icon("download")+" 导出"):"")+btn("template",icon("file-text")+" 询价模板")+(d.create&&!readOnly?btn("new","＋ 新建食材询价","primary"):""));
		v.$.find(".po-cards").html(cards.map(([s,i,sub])=>btn("stage",`<i>${icon(i)}</i><span>${s}<strong>${d.counts[s]||0}<small> 项</small></strong><em>${sub}</em></span>`,"db-card",`data-stage="${s}" aria-pressed="${q.stage===s}"`)).join(""));
		v.$.find(".iq-trend").html(`<strong>近期食材价格</strong>${d.trend?`<small>${esc(d.trend.title)} · ${esc(d.trend.currency)}</small>`:""}${graph(d.trend,true)}`);
		v.$.find(".iq-alerts").html(`<strong>${icon("triangle-alert")} 价格波动 <b>${d.alerts.length}</b></strong>${d.alerts.length?d.alerts.slice(0,2).map(a=>btn("open",esc(a.title)+" ↑ "+a.pct.toFixed(1)+"%","db-link",attr(a.name))).join(""):'<small>暂无可核实的上涨记录</small>'}`);
		v.$.find(".db-tabs").html([...tabs,...["草稿","已截止"].filter(s=>d.counts[s]||q.stage===s)].map(s=>btn("stage",`${s} <b>${d.counts[s]||0}</b>`,q.stage===s?"po-active":"",`data-stage="${s}" aria-pressed="${q.stage===s}"`)).join(""));
		v.$.find(".po-bulk").html(`<span>${n?`已选择 <b>${n}</b> 项 ${btn("unselect","取消选择","db-link")}`:"选择询价以批量办理"}</span><div>${readOnly?"":[["invite","邀请供应商报价"],["review","批量评审"],["convert","批量转采购订单"],["close-rfq","批量关闭"]].map(([c,l])=>btn("bulk-"+c,l,"",n?"":"disabled")).join("")}${d.export?btn("export-selected","导出","",n?"":"disabled"):""}</div>`);
		const heads=["询价编号 / 询价名称","食堂","需求日期","报价截止","报价进度","最低报价 / 预估节省","状态","操作"];
		const rows=d.rows.map(r=>`<tr data-row="${esc(r.name)}" aria-selected="${v.id===r.name||v.picked.has(r.name)}"><td><input type="checkbox" data-row-pick aria-label="选择 ${esc(r.name)}" value="${esc(r.name)}" ${v.picked.has(r.name)?"checked":""}></td>
			<td class="iq-name">${btn("open",esc(r.name),"db-link",attr(r.name))}<small>${esc(r.title)}</small></td><td title="${esc(r.site)}">${esc(r.site)}</td><td>${fmt(r.need)}</td>
			<td>${fmt(r.deadline)}${r.deadline && r.stage==="已截止"?badge("已截止"):""}</td><td><small>${r.received} / ${r.count} 家　${pct(r)}%</small><progress value="${pct(r)}" max="100"></progress></td>
			<td><b>${cash(r.low,r.currency)}</b><small>${r.saving!=null?"较基准节省 "+cash(r.saving,r.currency):"暂无节省基准"}</small></td><td>${badge(r.stage)}</td>
			<td>${btn("open",icon("file-text")+" 查看","po-handle",attr(r.name))}</td></tr>`).join("");
		v.$.find(".db-table-wrap").html(`<table class="db-table"><thead><tr><th><input type="checkbox" data-all aria-label="选择本页询价"></th>${heads.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>${rows?"":'<div class="db-empty">没有符合条件的食材询价</div>'}`);
		const all=v.root.querySelector("[data-all]"),checked=d.rows.filter(r=>v.picked.has(r.name)).length;
		all.checked=!!checked&&checked===d.rows.length;all.indeterminate=!!checked&&checked<d.rows.length;all.disabled=!d.rows.length;
		v.$.find(".db-pager").html(`<span>共 <strong>${d.total}</strong> 条询价</span><div><select data-limit aria-label="每页条数">${[10,20,50,100].map(k=>`<option value="${k}" ${k===q.limit?"selected":""}>每页 ${k} 条</option>`).join("")}</select>${btn("prev","‹","","aria-label=上一页 "+(page===1?"disabled":""))}<b>${page}</b>${btn("next","›","","aria-label=下一页 "+(q.offset+q.limit>=d.total?"disabled":""))}</div>`);
	}

	const drawerHead=()=>`<header class="db-drawer-head"><strong>${icon("clipboard-list")} 食材询价详情</strong>${btn("close","×","db-close","aria-label=关闭详情")}</header>`;
	function close(v,focus=true) {
		const old=v.id;v.id=null;v.detail=null;v.detailSeq++;v.auto=false;
		v.$.removeClass("db-open").find("aside").prop("hidden",true).empty();
		if(v.data)render(v);
		if(focus)v.$.find('[data-act=open]').filter((_,b)=>b.dataset.name===old).first()[0]?.focus({preventScroll:true});
	}
	async function open(v,name,focus=true,pane="报价对比") {
		const seq=++v.detailSeq;
		v.id=name;v.detail=null;v.pane=pane;v.material=0;v.originalLines=false;
		const drawer=v.$.addClass("db-open").find("aside").prop("hidden",false).html(drawerHead()+'<div class="db-calm">正在读取询价…</div>');
		if(focus)drawer[0].focus({preventScroll:true});if(v.data)render(v);
		try {
			const d=await api("detail",{name});
			if(seq!==v.detailSeq||!active())return;
			v.detail=d;v.offer=d.award||d.quotes.find(x=>x.recommended)?.name||d.quotes[0]?.name;draw(v);
		} catch(err){if(seq===v.detailSeq)drawer.html(drawerHead()+btn("reopen","重新读取"));console.error(err);}
	}
	function compare(v,d) {
		const canRule=!frappe.boot.read_only && d.manage && d.docstatus===1 && !d.closed&&!d.award&&!d.orders.length;
		const seen=new Set(d.quotes.map(q=>q.supplier)),pending=d.invited.filter(s=>!seen.has(s.name));
		const rows=d.quotes.map(q=>{
			const diff=d.reference>0&&q.amount!=null?(q.amount/d.reference-1)*100:null;
			return `<tr class="${q.name===v.offer?"iq-selected":""}"><td>${esc(q.supplier_name||q.supplier)}<small>${btn("quote-doc",esc(q.name),"db-link",attr(q.name))}</small></td>
				<td>${cash(q.amount,d.currency)}<small>${q.covered}/${d.total} 项</small></td><td>${diff==null?"—":(diff>0?"+":"")+diff.toFixed(1)+"%"}</td><td>${q.score??"—"}</td>
				<td>${q.name===d.award?badge("已选定"):q.recommended?badge("推荐"):!q.approved?"待审核":!q.current?"已过期":"已审核"}</td><td><input type="radio" name="offer" aria-label="选择 ${esc(q.supplier_name||q.supplier)} 报价" value="${esc(q.name)}" ${v.offer===q.name?"checked":""}></td></tr>`;
		}).join("")+pending.map(s=>`<tr><td>${esc(s.title)}</td><td colspan="5">${esc(s.channel||"等待报价")}</td></tr>`).join("");
		const item=d.materials[v.material];
		const change=item?.mean && item.low!=null?100*(item.low/item.mean-1):null;
		return `<section class="iq-section"><header><h3>供应商报价对比 <small>（共 ${d.count} 家）</small></h3>${btn("rules",icon("settings")+" 评审规则"+(canRule?"设置":""),"iq-light")}</header>
		<div class="iq-scroll"><table class="db-lines"><thead><tr><th>供应商</th><th>可比总额</th><th>较基准价</th><th>价格分</th><th>评审</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
		<small class="db-calm">按询价数量折算未税金额（${esc(d.currency)}）</small></section>
		<div class="iq-metrics"><div><small>预估节省金额</small><strong>${cash(d.saving,d.currency)}</strong></div><div><small>节省比例</small><strong>${d.pct==null?"—":d.pct.toFixed(1)+"%"}</strong></div><div><small>完整报价区间</small><strong>${d.low==null?"—":cash(d.low,d.currency)+(d.low!==d.high?" ～ "+cash(d.high,d.currency):"")}</strong></div></div>
		<section class="iq-section"><header><h3>价格趋势与参考</h3></header>${item?`<label class="iq-material">食材 <select data-material>${d.materials.map((x,i)=>`<option value="${i}" ${i===v.material?"selected":""}>${esc(x.title)}（${esc(__(x.unit||""))}）</option>`).join("")}</select></label>
		<div class="iq-price-grid"><div>${graph(item)}</div><dl><div><dt>本次最低价</dt><dd>${cash(item.low,d.currency)}</dd></div><div><dt>近三月均价</dt><dd>${cash(item.mean,d.currency)}</dd></div><div><dt>较历史均价</dt><dd>${change==null?"—":(change>0?"+":"")+change.toFixed(1)+"%"}</dd></div></dl></div>`:"暂无食材明细"}</section>`;
	}
	function quoteChannels(d) {
		if(d.closed || d.docstatus===2 || d.award || d.orders.length || d.overdue) return "";
		const unresolved=d.invited.filter(s=>["缺少门户和邮箱","未启用邮件邀请"].includes(s.channel));
		if(!unresolved.length)return "";
		return `<section class="iq-channel" aria-label="报价渠道提醒"><strong>${icon("triangle-alert")} ${unresolved.length} 家供应商需核对报价渠道</strong>
			<p>尚无可用门户或可发送的邮件邀请。请核对供应商门户用户、询价邮箱，或确认线下报价方式。</p>
			${unresolved.map(s=>`<div><span>${esc(s.title)} · ${esc(s.channel)}</span>${s.readable?btn("supplier-doc","查看档案","db-link",attr(s.name)):""}</div>`).join("")}</section>`;
	}
	function groupLines(lines) {
		const grouped=new Map();
		for(const line of lines) {
			const key=JSON.stringify([line.code,line.unit,line.factor]);
			if(!grouped.has(key)) grouped.set(key,{...line,sum:0,rows:[]});
			const group=grouped.get(key);
			group.sum+=Number(line.qty);
			group.rows.push(line);
		}
		return [...grouped.values()];
	}
	function materialLines(v,d) {
		const groups=groupLines(d.lines);
		const quantity=value=>Number(value).toLocaleString("zh-CN",{maximumFractionDigits:9});
		const unit=l=>esc(__(l.unit||""));
		const summary=groups.map(g=>`<details class="iq-ingredient"><summary>
			<span>${esc(g.title)} <small>${esc(g.code)} · ${g.rows.length} 行</small></span>
			<b>${quantity(g.sum)} ${unit(g)}</b></summary>
			${g.rows.map(r=>`<div><time>${fmt(r.date)}</time><span>${quantity(r.qty)} ${unit(r)}</span></div>`).join("")}</details>`).join("");
		const rows=v.originalLines?`<div class="iq-scroll"><table class="db-lines"><thead><tr><th>食材</th><th>询价数量</th><th>单位</th><th>需求日期</th></tr></thead>
			<tbody>${d.lines.map(l=>`<tr><td>${esc(l.title)}<small>${esc(l.code)}</small></td><td>${quantity(l.qty)}</td><td>${unit(l)}</td><td>${fmt(l.date)}</td></tr>`).join("")}</tbody></table></div>`:summary;
		return `<section class="iq-section"><header><h3>${groups.length} 组食材 · ${d.lines.length} 行</h3>
			${btn("line-mode",v.originalLines?"按食材汇总":"查看原始行","iq-light")}</header>
			<p class="db-calm">${v.originalLines?"按原询价顺序展示。":"相同编码、单位和换算率合并展示，展开查看各日需求。"}</p>${rows}</section>`;
	}
	function draw(v) {
		const d=v.detail, steps=["创建询价","邀请报价","收集报价","评审比价","确定结果"];
		const links=d.orders.map(n=>btn("order-doc",esc(n)+" ›","db-link",attr(n))).join("");
		let body;
		if(v.pane==="报价对比") body=compare(v,d);
		if(v.pane==="基本信息") {
			const facts=[["园所",d.company],["食堂",d.site],["申请来源",d.source],["询价日期",d.date],["需求日期",d.need],["报价截止",d.deadline||"未设置"],["比价规则",d.rule],["报价进度",d.received+" / "+d.count+" 家"]];
			body=`<section class="iq-section"><h3>基本信息</h3><dl class="iq-facts">${facts.map(([k,x])=>`<div><dt>${k}</dt><dd>${esc(x||"—")}</dd></div>`).join("")}</dl></section>
				<section class="iq-section"><h3>受邀供应商</h3>${d.invited.map(s=>`<p>${esc(s.title)}　<small>${esc(s.channel||"待报价")}</small></p>`).join("")||"尚未选择供应商"}</section>
				<section class="iq-section"><h3>关联单据</h3>${links}${d.requests.map(n=>btn("request-doc",esc(n)+" ›","db-link",attr(n))).join("")}${d.source_order&&!d.orders.includes(d.source_order)?btn("order-doc",esc(d.source_order)+" ›","db-link",attr(d.source_order)):""}</section>`;
		}
		if(v.pane==="食材明细")body=materialLines(v,d);
		if(v.pane==="流程记录")body=`<section class="iq-section"><h3>流程记录</h3><ol class="iq-history">${d.history.map(h=>`<li><strong>${esc(h.label)}</strong><time>${fmt(h.at)}</time><small>${esc(h.ref)}</small></li>`).join("")}</ol></section>`;
		const live=d.docstatus===1&&!d.closed,write=!frappe.boot.read_only;
		const q=d.quotes.find(x=>x.name===v.offer);
		const review=write && live && q?.reviewable && !d.award;
		const award=write && live && d.manage && !d.orders.length && q?.approved && q.current && q.amount!=null && d.award!==q.name;
		const invite=write && live && !d.overdue && !d.orders.length && !d.award && d.writable && d.invited.some(s=>s.mail_enabled&&!s.emailed&&s.channel!=="已报价");
		const actions=(invite?btn("invite","邀请供应商报价"):"")+(review?btn("review","审核该报价","primary"):"")+
			(award?btn("award","确定评审结果","primary"):"")+(d.orders.length?btn("related","查看采购订单","primary"):
			(write && live && d.can_order && d.award?btn("convert","生成采购订单","primary"):""))+
			(d.docstatus===0?btn("form","编辑询价","primary"):"")+btn("more-actions","更多操作 ⌄");
		v.$.find("aside").html(drawerHead()+`<div class="db-drawer-body"><h2>${esc(d.name)} ${badge(d.stage)}</h2><p class="iq-title">${esc(d.title)}</p>
			<ol class="db-steps">${steps.map((s,i)=>`<li class="${i<=d.phase?"done":""}" ${i===d.phase?'aria-current="step"':""}><i>${i<=d.phase?"✓":""}</i>${s}<time>${esc(String(d.step_dates?.[i]||"").slice(5,16))}</time></li>`).join("")}</ol>
			${quoteChannels(d)}<nav class="iq-panes" aria-label="详情内容">${paneNames.map(p=>btn("pane",p+(p==="流程记录"?" ("+d.history.length+")":""),p===v.pane?"iq-current":"",`data-pane="${p}" aria-pressed="${p===v.pane}"`)).join("")}</nav>${body}</div>
			<footer class="db-drawer-actions">${actions}</footer>`);
	}

	async function update(v) {
		const name=v.id,pane=v.pane;await load(v);if(v.id===name && name)await open(v,name,false,pane);
	}
	function create(v,index=0) {
		const dlg=new frappe.ui.Dialog({title:"新建食材询价",fields:[
			{fieldname:"dispatch",fieldtype:"Link",label:"采购申请下发单",options:"Tongjianyun Canteen Purchase Dispatch",reqd:1,get_query:()=>({filters:{docstatus:1}})},
			{fieldname:"template",fieldtype:"Select",label:"询价模板",options:templates.map(t=>t.title),default:templates[index].title},
			{fieldname:"deadline",fieldtype:"Datetime",label:"报价截止时间"}],primary_action_label:"填写询价明细",
			async primary_action(values) {
				const res=await frappe.call({method:"tongjianyun.canteen_ops.ui.inquiry_draft",args:{name:values.dispatch}});
				if(!res.message?.items?.length)return frappe.msgprint("该下发单已没有可询价的待采购食材。");
				const [draft]=frappe.model.sync(res.message),t=templates.find(t=>t.title===values.template);
				draft.subject=t.subject;draft.message_for_supplier=t.message;draft.custom_tjy_quote_deadline=values.deadline||null;
				dlg.hide();return frappe.set_route(frappe.tjyMealDesk.inquiryLink(draft.name));
			}});dlg.show();
	}
	function template(v) {
		let dlg;
		dlg=new frappe.ui.Dialog({title:"询价模板",fields:[{fieldname:"template",fieldtype:"Select",label:"选择模板",options:templates.map(t=>t.title),default:templates[0].title,onchange:()=>paint()},
			{fieldname:"preview",fieldtype:"HTML"}],primary_action_label:v.data.create&&!frappe.boot.read_only?"使用模板新建询价":"完成",
			primary_action(values){dlg.hide();if(v.data.create&&!frappe.boot.read_only)create(v,templates.findIndex(t=>t.title===values.template));}});
		function paint(){if(!dlg)return;const t=templates.find(t=>t.title===dlg.get_value("template"))||templates[0];dlg.fields_dict.preview.$wrapper.text(t.message);}
		dlg.show();paint();
	}

	function rules(v) {
		const d=v.detail, editable=d.manage && !frappe.boot.read_only && d.docstatus===1 && !d.closed && !d.award && !d.orders.length;
		const dlg=new frappe.ui.Dialog({title:"评审规则",fields:[
			{fieldname:"rule",fieldtype:"Select",label:"推荐顺序",options:["同量低价优先","有效期优先"],default:d.rule,read_only:!editable},
			{fieldname:"basis",fieldtype:"HTML",options:"<p>完整报价按本园本位币、库存单位和询价数量折算未税总额。价格分 = 最低完整报价 ÷ 本家完整报价 × 100。</p><p>评审推荐仅使用已审核、有效且覆盖全部需求的报价。有效期相同时，优先推荐可比总额较低的报价。节省基准来自询价日前三个月本园已提交膳食采购订单的加权均价。</p>"}],
			primary_action_label:editable?"保存规则":"完成",async primary_action(x){if(editable)await api("decide",{name:d.name,action:"rule",rule:x.rule});dlg.hide();if(editable)await update(v);}});
		dlg.show();
	}
	function moreActions(v) {
		const d=v.detail,choices=[{value:"form",label:"打开询价单"}];
		if(d.manage && d.docstatus===1&&!d.orders.length&&!frappe.boot.read_only) {
			choices.push({value:d.closed?"reopen-rfq":"close-rfq",label:d.closed?"重新开启询价":"关闭询价"});
			if(!d.closed&&!d.award)choices.push({value:"deadline",label:"设置报价截止时间"});
		}
		const dlg=new frappe.ui.Dialog({title:"更多操作",fields:[{fieldname:"action",fieldtype:"Select",label:"操作",options:choices,default:choices[0].value,reqd:1}],
			primary_action_label:"继续",primary_action(x){dlg.hide();return act(v,{dataset:{act:x.action}});}});dlg.show();
	}
	async function process(v,kind,bulk=false) {
		const rows=bulk?[...v.picked.values()]:[v.detail],entries=[];
		const labels={invite:"发送报价邀请",review:"审核供应商报价",award:"确定评审结果",convert:"转采购订单","close-rfq":"关闭询价","reopen-rfq":"重新开启询价"};
		for(const row of rows) {
			const d=row.quotes?row:await api("detail",{name:row.name});
			let choice;
			if(kind==="invite") {
				const names=d.invited.filter(s=>s.mail_enabled&&!s.emailed&&!d.quotes.some(q=>q.supplier===s.name)).map(s=>s.title);
				if(!d.writable || d.docstatus!==1 || d.closed || d.overdue || d.orders.length || !names.length)continue;
				choice=names.join("、");
			} else if(kind==="review" || kind==="award") {
				if(d.docstatus!==1||d.closed||d.orders.length)continue;
				const bids=d.quotes.filter(q=>kind==="review"?q.reviewable&&!d.award:q.approved&&q.current&&q.amount!=null&&d.manage);
				if(!bids.length)continue;
				if(bulk) {
					for(const q of bids)entries.push({d,q,label:q.supplier_name||q.supplier});
					continue;
				}
				const q=bids.find(q=>q.name===v.offer);if(q)entries.push({d,q,label:q.supplier_name||q.supplier});continue;
			} else if(kind==="convert") {
				if(d.orders.length || !d.can_order || !d.award || d.closed || d.docstatus!==1)continue;
				choice=d.award;
			} else {
				if(!d.manage||d.docstatus!==1||d.orders.length||d.closed!==(kind==="reopen-rfq"))continue;
			}
			entries.push({d,label:choice||d.title});
		}
		if(!entries.length) return frappe.msgprint(({invite:"没有可发送的邀请。请在询价详情核对受邀供应商的门户账号和邮箱。",review:"没有可审核的供应商报价。已审核报价可在详情中选定评审结果。",convert:"所选询价没有可转单的已选定报价。请先在报价对比中确定评审结果。"})[kind]||"所选询价没有当前账号可办理的项目。");
		const fields=entries.map(({d,label},i)=>({fieldname:"pick_"+i,fieldtype:"Check",label:esc(d.name+" · "+label),default:1}));
		if(kind==="convert")fields.push({fieldname:"arrival",fieldtype:"Date",label:"已过需用日期的预计到货日",description:"含逾期明细时填写供应商确认的到货日。"});
		if(kind==="invite")fields.unshift({fieldname:"notice",fieldtype:"HTML",options:"将向下列受邀供应商发送询价邮件。"});
		const dlg=new frappe.ui.Dialog({title:labels[kind],fields,primary_action_label:"确认"+labels[kind],async primary_action(values) {
			const selected=entries.filter((_,i)=>values["pick_"+i]);
			if(!selected.length)return frappe.msgprint("请至少选择一项。");
			dlg.get_primary_btn().prop("disabled",true);
			const failed=[],orders=[];
			try {
				for(const {d,q} of selected){
					try {
						if(kind==="review")await api("review_quote",{name:d.name,quotation:q.name});
						else if(kind==="invite")await api("invite",{name:d.name});
						else if(kind==="convert")orders.push(...await api("convert",{name:d.name,arrival_date:values.arrival}));
						else await api("decide",{name:d.name,action:({"close-rfq":"close","reopen-rfq":"reopen"})[kind]||kind,quotation:q?.name});
						v.picked.delete(d.name);
					}catch{failed.push(q?.name||d.name);}
				}
				dlg.hide();await update(v);
				if(orders.length)frappe.msgprint({title:"关联采购订单",message:orders.map(n=>`<a href="${esc(frappe.tjyMealDesk.purchaseOrderLink(n))}">${esc(n)}</a>`).join("<br>")});
				if(failed.length)frappe.msgprint("已办理 "+(selected.length-failed.length)+" 项，请核对 "+failed.map(esc).join("、")+" 的权限或状态。");
				else frappe.show_alert({message:labels[kind]+"完成",indicator:"green"});
			} finally{dlg.get_primary_btn().prop("disabled",false);}
		}});dlg.show();
	}
	async function exportRows(v,selected) {
		const rows=[],ids=new Set(v.picked.keys()),args={...v.q,filters:v.list.get_filters_for_args()};
		for(let offset=0;;offset+=100){const d=await api("board",{...args,offset,limit:100});if(!d.export)return;
			rows.push(...d.rows.filter(r=>!selected||ids.has(r.name)));if(offset+100>=d.total)break;}
		const matrix=[["询价编号","询价名称","食堂","询价日期","需求日期","报价截止","已报价供应商","受邀供应商","币种","最低可比报价","预估节省","状态"],
			...rows.map(r=>[r.name,r.title,r.site,r.date,r.need,r.deadline,r.received,r.count,r.currency,r.low,r.saving,r.stage])];
		const cell=x=>{let s=String(x??"");if(/^\s*[=+@\-\t\r]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';};
		const url=URL.createObjectURL(new Blob(["\ufeff"+matrix.map(row=>row.map(cell).join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"}));
		const a=document.createElement("a");a.href=url;a.download="膳食食材询价.csv";a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);
	}
	async function act(v,b) {
		const cmd=b.dataset.act,d=v.detail;
		if(cmd.startsWith("bulk-"))return process(v,cmd.slice(5),true);
		switch(cmd){
			case "stage":v.q.stage=b.dataset.stage;v.q.offset=0;v.picked.clear();return load(v);
			case "retry":return load(v);
			case "more":{const el=v.root.querySelector(".po-more");el.hidden=!el.hidden;b.setAttribute("aria-expanded",String(!el.hidden));return;}
			case "clear":v.root.querySelector("form").reset();v.q.stage="全部";return apply(v);
			case "open":return open(v,b.dataset.name);
			case "close":return close(v);
			case "reopen":return open(v,v.id);
			case "new":return create(v);
			case "template":return template(v);
			case "export":case "export-selected":return exportRows(v,cmd==="export-selected");
			case "unselect":v.picked.clear();return render(v);
			case "prev":case "next":v.q.offset+=v.q.limit*(cmd==="next"?1:-1);return load(v);
			case "line-mode":v.originalLines=!v.originalLines;return draw(v);
			case "pane":v.pane=b.dataset.pane;return draw(v);
			case "rules":return rules(v);
			case "more-actions":return moreActions(v);
			case "related":if(d.orders.length===1)return frappe.set_route(frappe.tjyMealDesk.purchaseOrderLink(d.orders[0]));v.pane="基本信息";return draw(v);
			case "form":return frappe.set_route(frappe.tjyMealDesk.inquiryLink(d.name));
			case "supplier-doc":if(d.invited.some(s=>s.readable&&s.name===b.dataset.name))return frappe.set_route("Form","Supplier",b.dataset.name);return;
			case "quote-doc":return frappe.set_route("Form","Supplier Quotation",b.dataset.name);
			case "request-doc":return frappe.set_route("/desk/膳食与食堂/material-request/"+encodeURIComponent(b.dataset.name));
			case "order-doc":return frappe.set_route(frappe.tjyMealDesk.purchaseOrderLink(b.dataset.name));
			case "deadline":return frappe.prompt([{fieldtype:"Datetime",fieldname:"deadline",label:"报价截止时间",reqd:1,default:d.deadline}],async x=>{
				await api("set_deadline",{name:d.name,deadline:x.deadline});await update(v);},"设置报价截止时间","保存");
			default:return process(v,cmd);
		}
	}
	function detach(){
		if(!current)return;
		const v=current;current=null;clearTimeout(v.timer);v.seq++;v.picked.clear();close(v,false);v.auto=true;v.$.prop("hidden",true);
		v.list.page.main.removeClass("po-list-host");v.list.page.wrapper?.removeClass("po-list-page iq-list-page");
	}
	async function refresh(list){
		if(!active()){detach();return;}
		await Promise.all(["delivery_board","meal_purchase_order_list","meal_inquiry_board"].map(name=>{
			const p="/assets/tongjianyun/css/"+name+".css";return frappe.assets.load_asset(p,p+"?v=20261213.channels");
		}));
		if(!active())return;
		const v=views.get(list)||mount(list);
		if(current&&current!==v)detach();current=v;v.$.prop("hidden",false);
		list.page.main.addClass("po-list-host");list.page.wrapper?.addClass("po-list-page iq-list-page");
		const filters=JSON.stringify(list.get_filters_for_args());
		if(filters!==v.lastFilters){v.lastFilters=filters;v.q.offset=0;v.picked.clear();}
		await load(v);
	}
	const settings=(frappe.listview_settings[RFQ]||={}),native=settings.refresh;
	settings.refresh=function(list){native?.call(this,list);refresh(list).catch(console.error);};
	frappe.router.on("change",()=>{if(!active())detach();});
})();
