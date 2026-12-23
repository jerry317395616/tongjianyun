(() => {
	const MR = "Material Request";
	const api = (method, args) => frappe.xcall("tongjianyun.canteen_ops.request_board." + method, args, "POST");
	const active = () => frappe.get_route()[0] === "List" && frappe.get_route()[1] === MR
		&& (frappe.router.current_shell || frappe.app?.sidebar?.current_module) === "膳食与食堂";
	const esc = x => String(x ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
	const icon = name => frappe.utils.icon(name, "sm");
	const btn = (cmd, label, cls = "", attrs = "") => `<button type="button" data-cmd="${cmd}" class="db-btn ${cls}" ${attrs}>${label}</button>`;
	const money = (v, cur) => v == null ? "待估价" : esc(format_currency(v, cur));
	const id = name => `data-id="${esc(name)}"`;
	const section = (title, body) => `<details open class="db-section"><summary>${title}</summary><div>${body}</div></details>`;
	const stages = ["全部","待审核","已通过","已下单","部分到货","已完成","已驳回"];
	const cards = [["待审核","clipboard","等待采购审核"],["待转采购订单","shopping-cart","已通过，尚未下单"],
		["采购执行中","truck","已下单，跟踪到货"],["异常待处理","triangle-alert","逾期、配送或验收异常"]];
	const colors = {"待审核":"amber","已通过":"green","已下单":"blue","部分到货":"amber","已完成":"green","已驳回":"red","食谱计划":"green","单餐变更":"purple"};
	const pill = x => `<span class="db-badge ${colors[x] || ""}">${esc(x)}</span>`;
	const title = r => (r.title || r.name).replace(/^Meal procurement (\d{4}-\d{2}-\d{2}) - (\d{4}-\d{2}-\d{2})$/, "$1 至 $2 食材采购申请")
		.replace(/^Purchase Request for (.+)$/, "$1 采购申请");
	const views = new WeakMap();
	let current;

	function setup(list) {
		const root = document.createElement("section");
		root.className = "db-board po-board rq-board";
		root.setAttribute("aria-label", "膳食采购申请");
		list.page.main.prepend(root);
		const v = {list, root, $: $(root), query: {stage:"全部", offset:0, limit:20}, selected:new Map(), seq:0, detailSeq:0, auto:true};
		views.set(list, v);
		root.innerHTML = `<div class="po-top"><div class="po-path">采购验收 <span>/</span> <strong>采购申请</strong></div><div data-tools></div></div>
			<section class="db-welcome po-hero"><img alt="" src="/assets/tongjianyun/images/meal-procurement-ingredients.webp"><div>
			<h2>采购申请 <span class="rq-tag">采购需求管理</span></h2><p>收集和审核食堂食材采购需求，跟踪下单、配送和验收入库。</p></div></section>
			<div class="db-cards po-cards" aria-label="采购申请概览"></div>
			<div class="db-controls"><form class="db-filters"><label class="db-search">${icon("search")}<input type="search" name="search" aria-label="搜索采购申请" placeholder="搜索申请编号、申请名称、食材名称…"></label>
			<select name="canteen" aria-label="园所 / 食堂"></select><select name="applicant" aria-label="申请人"></select>
			<select name="source" aria-label="申请来源"><option value="">申请来源</option><option>食谱计划</option><option>单餐变更</option><option>现场申购</option></select>
			<label class="po-dates">需要日期 <input type="date" name="start" aria-label="需要日期起"><span>至</span><input type="date" name="end" aria-label="需要日期止"></label>
			${btn("more",icon("funnel")+" 高级筛选","","aria-expanded=false")}<div class="po-more" hidden><label><input type="checkbox" name="issues_only" value="1"> 仅显示异常申请</label>${btn("clear","重置筛选","db-link")}</div>
			</form><nav class="db-tabs" aria-label="申请状态"></nav></div><div class="db-list"><div class="db-tools po-bulk"></div><div class="db-table-wrap" aria-live="polite"></div><footer class="db-pager"></footer></div>
			<aside class="db-drawer po-drawer" tabindex="-1" aria-label="采购申请详情" hidden></aside>`;
		v.tools = v.$.find("[data-tools]");
		const header = list.page.wrapper?.find(".page-head"), actions = header?.find(".page-actions").first(), pageTitle = header?.find(".page-title").first();
		const click = e => { e.preventDefault(); act(v,e.currentTarget).catch(console.error); };
		if (actions?.length && pageTitle?.length) {
			v.tools.addClass("po-head-tools").prependTo(actions).on("click","[data-cmd]",click);
			v.$.find(".po-path").addClass("po-head-path").appendTo(pageTitle);
			v.$.find(".po-top").remove();
		}
		v.$.on("click","[data-cmd]",click).on("click","tr[data-row]",e => {
			if (!e.target.closest("input,button,a")) open(v,e.currentTarget.dataset.row);
		}).on("submit","form",e => {e.preventDefault(); apply(v);})
		.on("change",".db-filters select,.db-filters input:not([type=search])",() => apply(v))
		.on("input","[name=search]",() => {clearTimeout(v.timer); v.timer=setTimeout(() => apply(v),230);})
		.on("change","[data-limit]",e => {v.query.limit=Number(e.target.value); v.query.offset=0; load(v);})
		.on("change","[data-check-all],[data-row-check]",e => {
			const field=e.target;
			for (const r of v.data.rows) {
				if (field.hasAttribute("data-check-all") || r.name === field.value) {
					if (field.checked) v.selected.set(r.name,r); else v.selected.delete(r.name);
				}
			}
			render(v);
		}).on("keydown",".po-drawer",e => {if(e.key==="Escape" && !document.querySelector(".modal.show")) close(v);});
		return v;
	}

	function apply(v) {
		const q = Object.fromEntries(new FormData(v.root.querySelector("form")));
		if (q.start && q.end && q.start > q.end) return frappe.show_alert({message:"结束日期不能早于开始日期",indicator:"orange"});
		Object.assign(v.query,q,{issues_only:Number(!!q.issues_only),offset:0});
		v.selected.clear(); load(v);
	}

	function options(v, key, data, label) {
		const select = v.root.querySelector(`select[name=${key}]`);
		select.replaceChildren(new Option(label,""));
		for (const [value,text] of Object.entries(data)) select.add(new Option(text,value));
		if(v.query[key] && !(v.query[key] in data)) select.add(new Option(v.query[key],v.query[key]));
		select.value=v.query[key] || "";
	}

	async function load(v, refreshDetail=false) {
		if (current !== v || !active()) return;
		const seq=++v.seq;
		v.$.find(".db-list").attr("aria-busy","true");
		try {
			const data=await api("board",{...v.query, filters:v.list.get_filters_for_args()});
			if (seq!==v.seq || !active()) return;
			if(v.query.offset && v.query.offset>=data.total) {
				v.query.offset=Math.max(0,Math.floor((data.total-1)/v.query.limit)*v.query.limit); return load(v);
			}
			if(v.query.applicant && v.data) data.applicants={...v.data.applicants,...data.applicants};
			v.data=data;
			for(const r of data.rows) if(v.selected.has(r.name)) v.selected.set(r.name,r);
			options(v,"canteen",data.canteens,"园所 / 食堂"); options(v,"applicant",data.applicants,"申请人");
			const match=v.id && data.rows.find(r=>r.name===v.id);
			if(v.id && !match) close(v,false);
			else if(match && (refreshDetail || !v.detail || ["stage","modified","done","total","pending_rows"].some(k=>match[k]!==v.detail[k])))
				await open(v,match.name,false);
			if(seq!==v.seq || current!==v || !active()) return;
			render(v);
			if(v.focusRequest && data.rows.some(r=>r.name===v.focusRequest)){
				const name=v.focusRequest;v.focusRequest=null;v.auto=false;await open(v,name);
			}else if(v.auto && data.rows.length && window.innerWidth>=1400) {v.auto=false; open(v,data.rows[0].name,false);}
		} catch(err) {
			if(seq===v.seq) v.$.find(".db-table-wrap").html(`<div class="db-empty">采购申请读取失败。${btn("retry","重新加载")}</div>`);
			console.error(err);
		} finally {if(seq===v.seq) v.$.find(".db-list").attr("aria-busy","false");}
	}

	function render(v) {
		const {rows,counts,total}=v.data, n=v.selected.size, q=v.query, page=1+Math.floor(q.offset/q.limit);
		v.tools.html((v.data.export?btn("export",icon("download")+" 导出"):"")+(v.data.create && !frappe.boot.read_only?btn("new","＋ 新建采购申请","primary"):""));
		v.$.find(".po-cards").html(cards.map(([s,i,sub])=>btn("stage",`<i>${icon(i)}</i><span>${s}<strong>${counts[s]||0}<small> 单</small></strong><em>${sub}</em></span><b>›</b>`,"db-card",`data-stage="${s}" aria-pressed="${q.stage===s}"`)).join(""));
		const tabs=[...stages,...["已撤回","已替代","已停止","已取消"].filter(s=>counts[s] || q.stage===s)];
		v.$.find(".db-tabs").html(tabs.map(s=>btn("stage",`${s} <b>${counts[s]||0}</b>`,q.stage===s?"po-active":"",`data-stage="${s}" aria-pressed="${q.stage===s}"`)).join(""));
		const picked=[...v.selected.values()], reviewable=picked.some(r=>r.reviewable);
		v.$.find(".po-bulk").html(`<span>${n?`已选择 <b>${n}</b> 项 ${btn("unselect","取消选择","db-link")}`:"选择申请以批量办理"}</span><div>
			${frappe.boot.read_only?"":btn("approve","✓ 批量审核通过并下发","",reviewable?"":"disabled")+btn("return","× 批量驳回","",reviewable?"":"disabled")+btn("convert","批量转采购订单","",picked.some(r=>r.source!=="现场申购"&&["已通过","已下单","部分到货"].includes(r.stage))?"":"disabled")}
			${v.data.export?btn("export-selected","批量导出","",n?"":"disabled"):""}</div>`);
		const heads=["采购申请名称 / 编号","申请来源","园所 / 食堂","申请日期","需要日期","食材数量","预估金额","申请状态","履行进度","异常提醒","操作"];
		const body=rows.map(r=>{
			const pct=r.total?Math.round(100*r.done/r.total):0;
			return `<tr data-row="${esc(r.name)}" aria-selected="${v.id===r.name||v.selected.has(r.name)}"><td><input type="checkbox" data-row-check value="${esc(r.name)}" aria-label="选择 ${esc(r.name)}" ${v.selected.has(r.name)?"checked":""}></td>
				<td class="rq-name">${btn("open",esc(title(r)),"db-link",id(r.name))}<small>${esc(r.name)}</small></td><td>${pill(r.source)}</td>
				<td class="rq-site">${esc(r.company)}<small>${esc(r.canteen_title||"")}</small></td><td>${esc(r.transaction_date)}</td><td>${esc(r.schedule_date||"—")}</td>
				<td>${r.food_count} 种<small>${r.total} 行</small></td><td>${money(r.estimate,r.currency)}</td><td>${pill(r.stage)}${r.next_stage?`<small title="待下单 ${Number(r.pending_rows)} 行">${esc(r.next_stage)}</small>`:""}</td><td><small>${r.done} / ${r.total} 项　${pct}%</small><progress value="${pct}" max="100"></progress></td>
				<td>${r.issues.length?`<span class="db-issue" title="${esc(r.issues.join("、"))}">${esc(r.issues.join("、"))}</span>`:"—"}</td>
				<td>${btn("open",r.reviewable?"审核":"查看","po-handle",id(r.name))}</td></tr>`;
		}).join("");
		v.$.find(".db-table-wrap").html(`<table class="db-table"><thead><tr><th><input type="checkbox" data-check-all aria-label="选择本页申请"></th>${heads.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table>${rows.length?"":'<div class="db-empty">没有符合条件的采购申请</div>'}`);
		const all=v.root.querySelector("[data-check-all]"), checked=rows.filter(r=>v.selected.has(r.name)).length;
		all.disabled=!rows.length; all.checked=!!rows.length && checked===rows.length; all.indeterminate=checked>0 && checked<rows.length;
		v.$.find(".db-pager").html(`<span>共 <strong>${total}</strong> 条采购申请</span><div><select data-limit aria-label="每页条数">${[10,20,50,100].map(i=>`<option value="${i}" ${i===q.limit?"selected":""}>每页 ${i} 条</option>`).join("")}</select>${btn("prev","‹","","aria-label=上一页 "+(page===1?"disabled":""))}<b>${page}</b>${btn("next","›","","aria-label=下一页 "+(q.offset+q.limit>=total?"disabled":""))}</div>`);
	}

	const head=()=>`<header class="db-drawer-head"><strong>采购申请详情</strong>${btn("close","×","db-close","aria-label=关闭详情")}</header>`;
	function close(v,focus=true) {
		const old=v.id; v.auto=false; v.detailSeq++; v.detail=null; v.id=null;
		v.$.removeClass("db-open").find(".po-drawer").prop("hidden",true).empty();
		if(v.data) render(v);
		if(focus) v.$.find("[data-cmd=open]").filter((_,b)=>b.dataset.id===old).first()[0]?.focus({preventScroll:true});
	}
	async function open(v,name,focus=true) {
		v.id=name; v.detail=null; const seq=++v.detailSeq;
		const drawer=v.$.addClass("db-open").find(".po-drawer").prop("hidden",false).html(head()+'<div class="db-calm">正在读取申请…</div>');
		if(focus) drawer[0].focus({preventScroll:true});
		if(v.data) render(v);
		try {
			const d=await api("detail",{name});
			if(seq!==v.detailSeq || !active()) return;
			v.detail=d; draw(v,d);
		} catch(err) {
			if(seq===v.detailSeq) drawer.html(head()+btn("reopen","重新读取申请"));
			console.error(err);
		}
	}
	const docLabels={"Tongjianyun Canteen Purchase Dispatch":"采购下发单","Purchase Order":"采购订单","Tongjianyun Canteen Delivery":"配送批次","Tongjianyun Canteen Receiving":"验收单","Purchase Receipt":"入库单"};
	function draw(v,d) {
		const facts=[["申请来源",d.source],["园所 / 食堂",[d.company,d.canteen_title].filter(Boolean).join(" / ")],
			["申请日期",d.transaction_date],["需要日期",d.schedule_date],["申请人",d.applicant],["预估金额",money(d.estimate,d.currency)]];
		const docs=Object.entries(d.documents).map(([dt,ids])=>`<div class="rq-doc-group"><small>${esc(docLabels[dt]||__(dt))}</small>${ids.map(n=>btn("doc",esc(n)+" ›","db-link",id(n)+` data-type="${esc(dt)}"`)).join("")}</div>`).join("");
		const line=l=>`<tr><td>${esc(l.title)}</td><td>${esc(__(l.unit||""))}</td><td>${flt(l.qty)}</td><td>${money(l.rate>0?l.rate:null,d.currency)}</td><td>${money(l.rate>0?l.amount:null,d.currency)}</td></tr>`;
		const steps=["提交申请","审核通过","生成采购订单","供应商配送","验收入库"];
		const p=d.progress, hist=[...d.history].reverse();
		if(d.reviewable) facts.push(["采购受理人",d.dispatch_label||d.dispatch_error||"请刷新后重新核对"]);
		v.$.find(".po-drawer").html(head()+`<div class="db-drawer-body"><h2>${esc(title(d))}</h2><div class="rq-sub">${esc(d.name)}　${pill(d.stage)}</div>
			${section("申请流程",`<ol class="db-steps">${steps.map((s,i)=>`<li class="${i<=d.phase?"done":""}" ${i===d.phase?'aria-current="step"':""}><i>${i<=d.phase?"✓":""}</i>${s}<time>${esc((d.times?.[i]||"").slice(5,16))}</time></li>`).join("")}</ol>${p && !["已完成","已下单","部分到货"].includes(d.stage)?`<small class="db-calm">${esc(p.stage)}　${esc(p.role)}</small>`:""}`)}
			${section("基本信息",`<dl>${facts.map(([k,x])=>`<div><dt>${k}</dt><dd>${esc(x||"—")}</dd></div>`).join("")}</dl>${d.source_note?`<p class="rq-note"><small>来源说明</small>${esc(d.source_note)}</p>`:""}`)}
			${d.attendance_notes?.length ? section("备餐人数核对",d.attendance_notes.map(s=>`<p>${esc(s)}</p>`).join("")+"<small>请核对备货及领用量。原申请与已下订单保持不变。</small>") : ""}
			${section(`食材明细 <small>（共 ${d.total} 项）</small>`,`<table class="db-lines"><thead><tr><th>食材名称</th><th>单位</th><th>申请数量</th><th>预估单价</th><th>预估金额</th></tr></thead><tbody>${d.lines.slice(0,3).map(line).join("")}</tbody><tbody data-extra hidden>${d.lines.slice(3).map(line).join("")}</tbody></table>${d.total>3?btn("lines","查看全部 "+d.total+" 项 ›","db-link","aria-expanded=false"):""}`)}
			${section("关联单据",docs||'<small class="db-calm">尚无关联单据</small>')}
			${section("审核记录",`<ol class="rq-history">${hist.map(h=>`<li><strong>${esc(h.label)}</strong><span>${esc(h.actor)}</span><time>${esc(String(h.at||"").slice(0,16))}</time>${h.note?`<p>${esc(h.note)}</p>`:""}</li>`).join("")}</ol>`)}
			</div><footer class="db-drawer-actions">${frappe.boot.read_only?"":(d.can_review_mobile?btn("review-mobile","复核现场申购","primary"):d.reviewable?(d.dispatch_to?btn("single-approve","审核通过并下发","primary"):"")+btn("single-return","驳回申请"):"")
			+(d.can_withdraw?btn("single-withdraw","撤回申请"):"")+(d.can_send?btn("single-send","重新送审","primary"):"")
			+(p?.action==="make_order"?btn("single-convert","转采购订单","primary"):p?.action && !["order","request"].includes(p.action)?btn("next-step",esc(p.next_step),"primary"):"")}
			${btn("form","打开申请单")}</footer>`);
	}
	async function refreshed(v) {
		await load(v,true);
	}
	function create(v) {
		const dialog=new frappe.ui.Dialog({title:"新建采购申请",fields:[{fieldname:"week",fieldtype:"Link",options:"Meal Planning Week",label:"来源周食谱",reqd:1,
			get_query:()=>({filters:{docstatus:1,stock_reviewed:1}})}],primary_action_label:"生成或打开采购申请",
			async primary_action({week}) {
				const result=await frappe.xcall("tongjianyun.meal_procurement.create_material_request",{week_name:week});
				if(!result.material_request) return frappe.msgprint("该周食谱没有待采购的食材。");
				dialog.hide(); await load(v); await open(v,result.material_request);
			}});
		dialog.show();
	}

	async function handle(v,decision,rows) {
		const eligible=[], fields=[], skipped=[];
		for(const r of rows) {
			if(decision==="convert") {
				if(r.source==="现场申购"||!["已通过","已下单","部分到货"].includes(r.stage)) continue;
				const d=r.progress?r:await api("detail",{name:r.name});
				if(d.progress?.action!=="make_order" || !d.progress.quotes.length) continue;
				const idx=eligible.length, choices=d.progress.quotes;
				fields.push({fieldname:"offer_"+idx,fieldtype:"Select",label:d.name+" · 已确认报价",reqd:1,
					options:choices.map(x=>({value:x.name,label:x.supplier+" · "+x.name})),default:choices.length===1?choices[0].name:undefined});
				if(choices.some(x=>x.past_due)) fields.push({fieldname:"arrival_"+idx,fieldtype:"Date",label:d.name+" · 逾期明细预计到货日",
					description:"选中的报价含过期需用日期时，请填写供应商确认的到货日。"});
				eligible.push(d);
			} else if(decision==="approve") {
				if(!r.reviewable) continue;
				const d=r.dispatch_to||r.dispatch_error?r:await api("detail",{name:r.name});
				if(!d.reviewable||r.modified!==d.modified) skipped.push(r.name+" 已更新，请刷新后重新核对。");
				else if(!d.dispatch_to) skipped.push(r.name+" "+(d.dispatch_error||"请核对采购受理人。"));
				else eligible.push(d);
			} else if(decision==="return"?r.reviewable:decision==="send"?r.can_send:r.can_withdraw) eligible.push(r);
		}
		if(!eligible.length&&skipped.length) return frappe.msgprint(skipped.map(esc).join("<br>"));
		if(!eligible.length) return frappe.msgprint(decision==="convert"?"所选申请暂无可转单明细。请先完成采购下发、询价和报价审核。":"所选申请没有当前账号可办理的项目。");
		const labels={approve:"审核通过并下发",return:"驳回申请",convert:"转采购订单",withdraw:"撤回申请",send:"重新送审"};
		const label=labels[decision];
		const summary=decision==="approve"
			? "<p>审核通过后，将为每张申请生成下发单，并向以下受理人分配采购待办。</p>"+
				eligible.map(r=>esc(r.name)+" → "+esc(r.dispatch_label)).join("<br>")+
				(skipped.length?"<p>以下申请暂不办理</p>"+skipped.map(esc).join("<br>"):"")
			: eligible.map(r=>esc(r.name)).join("、");
		fields.unshift({fieldname:"summary",fieldtype:"HTML",options:`<p>本次办理 ${eligible.length} / ${rows.length} 张申请</p>${summary}`});
		if(decision==="return") fields.push({fieldname:"reason",fieldtype:"Small Text",label:"驳回原因",reqd:1});
		const dialog=new frappe.ui.Dialog({title:label,fields,primary_action_label:"确认"+label,async primary_action(values) {
			const failed=[], orders=[];
			const primary=dialog.get_primary_btn(); primary.prop("disabled",true);
			try {
				for(const [i,r] of eligible.entries()) {
					try {
						if(decision==="convert") {
							const result=await frappe.xcall("tongjianyun.canteen_ops.request_progress.make_order",{name:r.name,quotation:values["offer_"+i],arrival_date:values["arrival_"+i]});
							orders.push(result.purchase_order);
						} else await api("review",{name:r.name,decision,reason:values.reason,modified:r.modified,
							expected_assignee:decision==="approve"?r.dispatch_to:undefined});
						v.selected.delete(r.name);
					} catch {failed.push(r.name);}
				}
				dialog.hide(); await refreshed(v);
				if(orders.length) frappe.msgprint({title:"采购订单草稿",message:orders.map(n=>`<a href="${esc(frappe.tjyMealDesk.purchaseOrderLink(n))}">${esc(n)}</a>`).join("<br>")});
				if(failed.length) frappe.msgprint(`已办理 ${eligible.length-failed.length} 张。请核对 ${failed.map(esc).join("、")} 的状态或权限。`);
				else frappe.show_alert({message:label+"完成",indicator:"green"});
			} finally {primary.prop("disabled",false);}
		}});
		dialog.show();
	}

	async function exportRows(v,selected) {
		const args={...v.query,filters:v.list.get_filters_for_args()}, ids=new Set(v.selected.keys()), rows=[];
		for(let offset=0;;offset+=100) {
			const data=await api("board",{...args,offset,limit:100});
			if(!data.export) return;
			rows.push(...data.rows.filter(r=>!selected||ids.has(r.name)));
			if(offset+100>=data.total) break;
		}
		const matrix=[["申请编号","申请名称","来源","园所","食堂","申请人","申请日期","需要日期","食材项数","币种","预估金额","申请状态","已到齐项","异常提醒"],
			...rows.map(r=>[r.name,title(r),r.source,r.company,r.canteen_title,r.applicant,r.transaction_date,r.schedule_date,r.total,r.currency,r.estimate??"待估价",r.stage,r.done,r.issues.join("、")])];
		const cell=x=>{let s=String(x??""); if(/^\s*[=+@\-\t\r]/.test(s)) s="'"+s; return '"'+s.replaceAll('"','""')+'"';};
		const url=URL.createObjectURL(new Blob(["\ufeff"+matrix.map(row=>row.map(cell).join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"}));
		const a=document.createElement("a"); a.href=url; a.download="膳食采购申请.csv"; a.click(); setTimeout(()=>URL.revokeObjectURL(url),1000);
	}

	async function act(v,b) {
		const cmd=b.dataset.cmd,d=v.detail;
		switch(cmd) {
			case "review-mobile":
				if (!d?.can_review_mobile || d.name !== v.id) return;
				return frappe.confirm("确认复核现场申购 " + esc(d.name) + "（" + d.total +
					" 项）？复核后提交申请，不会自动下单。", async () => {
					b.disabled = true;
					try {
						await api("review_mobile", {name:d.name, modified:d.modified});
						frappe.show_alert({message:"已复核 " + esc(d.name), indicator:"green"});
						await refreshed(v);
					} finally { b.disabled = false; }
				});
			case "new": return create(v);
			case "retry": return load(v);
			case "open": return open(v,b.dataset.id);
			case "reopen": return open(v,v.id);
			case "close": return close(v);
			case "more": {const el=v.root.querySelector(".po-more"); el.hidden=!el.hidden; b.setAttribute("aria-expanded",String(!el.hidden)); return;}
			case "clear": v.root.querySelector("form").reset(); v.query.stage="全部"; return apply(v);
			case "stage": v.query.stage=b.dataset.stage; v.query.offset=0; v.selected.clear(); return load(v);
			case "unselect": v.selected.clear(); return render(v);
			case "prev": case "next": v.query.offset+=v.query.limit*(cmd==="next"?1:-1); return load(v);
			case "export": case "export-selected": return exportRows(v,cmd==="export-selected");
			case "approve": case "return": case "convert": return handle(v,cmd,[...v.selected.values()]);
			case "lines": {const el=v.root.querySelector("[data-extra]"); el.hidden=!el.hidden; b.setAttribute("aria-expanded",String(!el.hidden)); b.textContent=el.hidden?"查看全部 "+d.total+" 项 ›":"收起明细"; return;}
			case "form": return frappe.set_route("/desk/膳食与食堂/material-request/"+encodeURIComponent(d.name));
			case "doc": {
				if(b.dataset.type==="Tongjianyun Canteen Purchase Dispatch") return frappe.set_route("/desk/膳食与食堂/tongjianyun-canteen-purchase-dispatch/"+encodeURIComponent(b.dataset.id));
				if(b.dataset.type==="Purchase Order") return frappe.set_route(frappe.tjyMealDesk.purchaseOrderLink(b.dataset.id));
				return frappe.set_route("Form",b.dataset.type,b.dataset.id);
			}
			case "next-step": {
				const path="/assets/tongjianyun/js/meal_request_progress.js";
				await frappe.assets.load_asset(path,path+"?v=20261214.review");
				return frappe.tjyRequestProgress.execute(d.progress);
			}
		}
		if(cmd.startsWith("single-") && d) return handle(v,cmd.slice(7),[d]);
	}

	function detach() {
		if(!current) return;
		const v=current; current=null; clearTimeout(v.timer); v.seq++; v.auto=true; v.selected.clear(); close(v,false); v.auto=true;
		v.$.prop("hidden",true); v.list.page.main.removeClass("po-list-host"); v.list.page.wrapper?.removeClass("po-list-page rq-list-page");
	}
	async function refresh(list) {
		if(!active()) return;
		await Promise.all(["delivery_board","meal_purchase_order_list","meal_request_board"].map(name=>{
			const path="/assets/tongjianyun/css/"+name+".css"; return frappe.assets.load_asset(path,path+"?v=20261209.request2");
		}));
		if(!active()) return;
		const v=views.get(list)||setup(list);
		if(current && current!==v) detach();
		current=v; v.$.prop("hidden",false); list.page.main.addClass("po-list-host"); list.page.wrapper?.addClass("po-list-page rq-list-page");
		const filters=JSON.stringify(list.get_filters_for_args());
		if(filters!==v.lastFilters) {v.lastFilters=filters; v.query.offset=0; v.selected.clear();}
		if(frappe.tjyPendingRequest){
			v.focusRequest=frappe.tjyPendingRequest;
			delete frappe.tjyPendingRequest;
			v.root.querySelector("form").reset();
			v.root.querySelector("[name=search]").value=v.focusRequest;
			v.query={search:v.focusRequest,stage:"全部",offset:0,limit:v.query.limit};
			v.selected.clear();
		}
		return load(v);
	}
	frappe.router.on("change",()=>{if(!active()) detach();});
	frappe.tjyRequestBoard={refresh};
})();
