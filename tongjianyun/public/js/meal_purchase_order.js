(() => {
	const esc = value => frappe.utils.escape_html(String(value ?? ""));
	const icon = name => frappe.utils.icon(name, "sm");
	const hasRole = (...roles) => roles.some(role => frappe.user.has_role(role));
	const buyer = () => hasRole("童健云管理员", "园务负责人", "System Manager", "Purchase Manager", "采购经办员");
	const reviewer = () => hasRole("童健云管理员", "园务负责人", "System Manager", "Purchase Manager");
	const deliveryType = "Tongjianyun Canteen Delivery";
	const reviewType = "Tongjianyun Canteen Price Review";
	const quoteApi = "tongjianyun.meal_order_quotation.";
	const buyApi = "tongjianyun.meal_purchasing.";
	const formatQty = value => Number(value).toLocaleString("zh-CN", { maximumFractionDigits: 9 });
	const fmtDate = value => value ? value.slice(5).replace(/^(\d\d)-(\d\d)$/, (_, m, d) => Number(m) + "月" + Number(d) + "日") : "—";
	const datesOf = rows => [...new Set(rows.map(r => r.schedule_date).filter(Boolean))].sort();
	const period = dates => dates.length > 1 ? fmtDate(dates[0]) + " – " + fmtDate(dates.at(-1)) : fmtDate(dates[0]);
	const link = (dt, name, label) => `<a href="${esc(frappe.utils.get_form_link(dt, name))}">${esc(label)}</a>`;
	const btn = (key, label, primary = false) => `<button type="button" data-po-action="${key}" class="mpo-btn${primary ? " mpo-primary" : ""}">${esc(label)}</button>`;
	function snapshot(doc) {
		try { return JSON.parse(doc.custom_meal_quote_snapshot || "{}") || {}; } catch { return {}; }
	}
	function groups(rows) {
		const result = new Map();
		for (const row of rows) {
			const key = JSON.stringify([row.item_code, row.uom]);
			if (!result.has(key)) result.set(key, []);
			result.get(key).push(row);
		}
		return [...result.values()];
	}
	function dishCell(row) {
		const src = /^\/(?!\/)|^https?:\/\//i.test(row.image || "") ? row.image : "";
		return `<span class="mpo-item">${src ? `<img alt="" loading="lazy" src="${esc(src)}">` : `<i>${icon("package")}</i>`}<b>${esc(row.item_name || row.item_code)}<small class="mpo-mobile-unit"> / ${esc(unit(row.uom))}</small></b></span>`;
	}
	const units = new Map([["Kg","千克"],["kg","千克"],["g","克"],["Gram","克"],["Litre","升"],["ml","毫升"]]);
	const unit = uom => units.get(uom) || (uom ? __(uom) : "—");
	const qty = rows => formatQty(rows.reduce((sum, r) => sum + Number(r.qty || 0), 0));
	const money = (value, currency) => value == null ? "—" : esc(format_currency(value, currency));
	const exact = n => Number(n).toLocaleString("zh-CN", {minimumFractionDigits:2, maximumFractionDigits:9});
	const amount = rows => rows.every(r => r.amount != null) ? rows.reduce((sum,r) => sum + Number(r.amount), 0) : null;
	const dayLabel = day => day ? fmtDate(day) + " 周" + "日一二三四五六"[new Date(day + "T12:00:00").getDay()] : "日期待定";
	const unique = (rows, field) => [...new Set(rows.map(r => r[field]).filter(Boolean))];
	function calc(rows) {
		const stored = amount(rows);
		const product = rows.every(r => r.qty != null && r.rate != null) ?
			rows.reduce((sum,r) => sum + Number(r.qty) * Number(r.rate), 0) : null;
		const diff = product == null || stored == null ? null : Number((stored-product).toFixed(9));
		return {stored, product, diff};
	}
	function filterRows(rows, day, search) {
		const term = search.trim().toLowerCase();
		return rows.filter(r => (!day || r.schedule_date === day) &&
			(!term || [r.item_code, r.item_name].some(s => String(s || "").toLowerCase().includes(term))));
	}
	function price(rows, currency) {
		if (rows.some(r => r.rate == null || (!r.supplier_quotation && !Number(r.rate)))) return "—";
		const rates = rows.map(r => Number(r.rate));
		const lo = Math.min(...rates), hi = Math.max(...rates);
		const fmt = v => Number(v.toFixed(2)) === v ? money(v, currency) : exact(v);
		return lo === hi ? fmt(lo) : fmt(lo) + " – " + fmt(hi);
	}
	function renderTable(view) {
		const {doc, panel, byDate, day, search} = view;
		const rows = filterRows(doc.items || [], day, search);
		const currency = doc.currency, dates = byDate ? [] : day ? [day] : view.dates;
		const items = groups(rows);
		const number = text => `<td class="mpo-number">${text}</td>`;
		const names = byDate ? ["配送日期", "采购量", "单价", "行金额", "订单行"] :
			[...dates.map(dayLabel), "采购总量", "单价", "明细金额"];
		const span = names.length + 2;
		const head = `<tr><th scope="col">食材名称</th><th scope="col">单位</th>${names.map(n =>
			`<th scope="col" class="mpo-number">${esc(n)}</th>`).join("")}</tr>`;
		const body = [];
		if (byDate) {
			const days = new Map();
			for (const row of rows) {
				const date = row.schedule_date || "";
				if (!days.has(date)) days.set(date, []);
				days.get(date).push(row);
			}
			for (const date of [...days.keys()].sort()) {
				const batch = days.get(date);
				body.push(`<tr class="mpo-day"><th colspan="${span}" scope="rowgroup">${esc(dayLabel(date))}<small>${batch.length} 行 · ${money(amount(batch),currency)}</small></th></tr>`);
				for (const r of batch) {
					body.push(`<tr><th scope="row">${dishCell(r)}</th><td>${esc(unit(r.uom))}</td>${number(esc(fmtDate(r.schedule_date)))}${number(qty([r]))}${number(price([r],currency))}${number(money(r.amount,currency))}${number("#"+esc(r.idx))}</tr>`);
				}
			}
		} else {
			items.forEach((group,index) => {
				const first = group[0];
				const columns = dates.map(date => {
					const batch = group.filter(r => r.schedule_date === date);
					return number(batch.length ? qty(batch) : '<span class="mpo-dash">—</span>');
				});
				body.push(`<tr><th scope="row"><button type="button" class="mpo-detail" data-po-action="detail" data-index="${index}" aria-label="查看${esc(first.item_name || first.item_code)}的配送明细">${dishCell(first)}${icon("chevron-right")}</button></th>
					<td>${esc(unit(first.uom))}</td>${columns.join("")}${number("<strong>"+qty(group)+"</strong>")}${number(price(group,currency))}${number(money(amount(group),currency))}</tr>`);
			});
		}
		view.groups = items;
		panel.find(".mpo-tabs button").each((_, el) => el.setAttribute("aria-pressed", String((el.dataset.poAction === "days") === byDate)));
		panel.find(".mpo-scroll").toggleClass("mpo-dated",byDate).scrollTop(0).scrollLeft(0);
		panel.find("thead").html(head);
		panel.find("tbody").html(body.join("") || `<tr><td class="mpo-empty" colspan="${span}">${search || day ? "没有符合条件的食材，请调整筛选条件" : "暂无采购明细"}</td></tr>`);
		panel.find(".mpo-reset").prop("hidden", !day && !search);
		panel.find(".mpo-count").text(`${day||search?"筛选后 ":"共 "}${unique(rows,"item_code").length} 种食材 · ${rows.length} 行`);
		panel.find(".mpo-subtotal").html((day||search?"筛选金额":"明细合计")+" <b>"+money(amount(rows),currency)+"</b>");
	}
	function actionState(view) {
		const { doc, invitation } = view;
		if (doc.docstatus === 2) return ["已取消"];
		if (doc.docstatus === 1) {
			const state = view.delivery;
			if (state?.pending) return ["配送批次已建立", "openDelivery", "打开配送批次"];
			if (state?.remaining?.length) return ["待安排剩余配送", "delivery", "创建下一批次"];
			if (state?.can_create) return ["待安排配送", "delivery", "建立配送批次"];
			if (state?.dispatch_request) return ["待下发采购申请", "dispatch", "查看采购申请"];
			return [__(doc.status || "Submitted")];
		}
		if (view.priceReview?.blocked) return ["待调整食材价格"];
		if (snapshot(doc).confirmed) {
			const step = view.priceReview;
			if (!step) return ["正在核对采购规则"];
			if (step.reason) {
				if (step.draft) return ["价格复核待审核", "priceReview", step.can_submit ? "审核价格" : "查看价格复核"];
				if (step.can_create) return ["待填写价格复核", "priceReview", "填写价格复核"];
				return [step.draft_exists ? "等待采购主管审核价格" : "等待采购经办人填写价格复核"];
			}
			return ["报价已确认", "submit", "提交订单"];
		}
		if (doc.items?.length && doc.items.every(r => r.supplier_quotation)) {
			const step = view.priceReview;
			if (step?.can_create && step.reason && doc.owner === frappe.session.user)
				return ["待记录选商依据", "priceReview", "填写选商依据"];
			return ["待确认报价", "review", step?.combined ? "确认报价并复核价格" : "确认本单报价"];
		}
		if (buyer() && !invitation) return ["正在核对报价"];
		if (invitation?.source_quotes?.length) return ["已有采购申请报价", "apply", "应用供应商报价"];
		if (invitation?.outdated) return ["询价待更新", "progress", "核对询价单"];
		if (invitation?.quotes?.some(q => q.usable)) return ["已收到报价", "apply", "应用供应商报价"];
		if (invitation?.name) return [invitation.quotes?.some(q => q.docstatus === 1) ? "需更新报价有效期" : invitation.quotes?.length ? "报价草稿待提交" : invitation.submitted ? "等待供应商报价" : "询价草稿", "progress", "查看报价进度"];
		if (invitation?.needs_buyer) return ["待采购主管跟进报价"];
		return ["待报价", "invite", "邀请供应商报价"];
	}
	function steps(view, key) {
		const {doc,priceReview} = view;
		if (doc.docstatus === 2) return "";
		const confirmed = snapshot(doc).confirmed === true;
		const review = priceReview?.reason || priceReview?.record || priceReview?.has_review;
		const submitted = doc.docstatus === 1;
		const received = Number(doc.per_received) >= 100;
		const active = submitted ? (received ? 5 : 4) : !confirmed ? (key === "review" ? 1 : 0) :
			!priceReview || priceReview.reason ? 2 : 3;
		const labels = ["应用报价","确认报价","价格复核","提交订单","配送验收"];
		return labels.map((label,i) => {
			if (i===2 && !review && active!==2) return "";
			const state = i<active ? "done" : i===active ? "now" : "";
			return `<span class="${state}" ${state==="now"?'aria-current="step"':""}><i>${i<active?icon("check"):""}</i>${label}</span>`;
		}).join("");
	}
	function renderHeader(frm, view) {
		const [state, key, label] = actionState(view);
		const {doc,panel} = view;
		panel.find(".mpo-state").attr("data-status", doc.docstatus).text(state);
		panel.find(".mpo-steps").html(steps(view,key));
		if (doc.docstatus === 0 && (!snapshot(doc).confirmed || view.priceReview?.reason || view.priceReview?.blocked)) {
			if (frm.page.btn_primary?.attr("data-label") === __("Submit")) frm.page.clear_primary_action();
			frm.layout.message?.children(".form-message").filter((_, el) =>
				el.textContent.trim() === __("Submit this document to confirm")).remove();
		}
		const permitted = doc.docstatus === 1 || key === "priceReview" || (buyer() && frm.perm?.[0]?.write
			&& (key !== "invite" || frappe.model.can_create("Request for Quotation"))
			&& (key !== "review" || (reviewer() && doc.owner !== frappe.session.user))
			&& (key !== "submit" || (reviewer() && frm.perm?.[0]?.submit)));
		const show = key && permitted && !(frappe.boot.read_only && ["invite","apply","review","submit","delivery"].includes(key));
		panel.find(".mpo-next").html(show ? btn(key, label, true) : "");
		const reason = view.priceReview?.reason;
		let note = "";
		if (key === "review") {
			note = doc.owner === frappe.session.user ? "本单由你创建，请由另一位有采购审核权限的人员确认报价。" :
				permitted ? "请核对采购数量、单价和配送日期后确认报价。" : "等待有采购审核权限的人员确认本单报价。";
		} else if (reason) note = reason + " 采购经办人填写选商依据，由另一位采购审核人复核。";
		else if (key === "delivery" && view.dates.length > 1) note = "本次只安排最早待送日期的食材，发货后可继续安排。";
		else if (key === "submit") note = permitted ? "报价核对已完成，请确认订单后提交。" : "等待有提交权限的人员提交订单。";
		else if (doc.docstatus === 1) note = "已收货 " + formatQty(doc.per_received || 0) + "% · 已开票 " + formatQty(doc.per_billed || 0) + "%";
		if (view.priceReview?.blocked) note = view.priceReview.blocked + "。请更正价格或单位，再提交订单。";
		if (view.priceReview?.regional_warning) note += " " + view.priceReview.regional_warning + "，仅提醒。";
		panel.find(".mpo-note").prop("hidden", !note).text(note);
	}
	function openPriceReview(view) {
		const step = view.priceReview;
		if (step.draft || step.record) return frappe.set_route("Form", reviewType, step.draft || step.record);
		return frappe.new_doc(reviewType, {company: view.doc.company, canteen: step.canteen,
			purchase_order: view.doc.name, quotation_request: step.quotation_request, decision_reason:step.award_reason || ""});
	}
	function dialog(title, fields, label, primary) {
		const d = new frappe.ui.Dialog({ title, fields, primary_action_label: label, primary_action: primary });
		d.$wrapper.addClass("mpo-drawer");
		d.show();
		return d;
	}
	function showInfo(title, html) {
		const d = dialog(title, [{fieldtype:"HTML",fieldname:"content",options:`<div class="mpo-info">${html}</div>`}], "关闭", () => d.hide());
	}
	function amounts(rows, doc) {
		const {stored, product, diff} = calc(rows);
		const line = (key, val) => `<div><span>${key}</span><b>${val}</b></div>`;
		return `<div class="mpo-costs">${line("明细金额合计",money(stored,doc.currency))}
			${product == null ? "" : line("逐行数量 × 单价合计", exact(product) + " " + esc(doc.currency))}
			${diff ? line("两者差额", exact(diff) + " " + esc(doc.currency)) : ""}</div>
			<p>系统将每行金额分别舍入后再求和，因此合计可能与直接按数量乘单价求和的结果不同。订单以保存的各行金额为准。</p>`;
	}
	function showItem(view, group) {
		if (!group?.length) return;
		const first = group[0], currency = view.doc.currency;
		const lines = [...group].sort((a,b) => String(a.schedule_date).localeCompare(String(b.schedule_date)));
		showInfo("食材配送明细", `<div class="mpo-vendor">${dishCell(first)}<small>${esc(first.item_code)} · 共 ${group.length} 行 · ${qty(group)} ${esc(unit(first.uom))}</small></div>
			<table><thead><tr><th>订单行</th><th>配送日期</th><th>数量</th><th>单价</th><th>行金额</th></tr></thead><tbody>
			${lines.map(r=>`<tr><td>#${esc(r.idx)}</td><td>${esc(fmtDate(r.schedule_date))}</td><td>${qty([r])}</td><td>${price([r],currency)}</td><td>${money(r.amount,currency)}</td></tr>`).join("")}</tbody></table>
			${amounts(group,view.doc)}`);
	}
	function showAmount(doc) {
		showInfo("订单金额说明", `<div class="mpo-vendor">订单总额 · ${esc(doc.currency)}<strong>${money(doc.grand_total,doc.currency)}</strong></div>
			<h4>整单 ${doc.items.length} 行</h4>${amounts(doc.items,doc)}
			<p>订单总额使用整张订单的含税总计，不随筛选变化。税费及折扣可在「完整单据」中查看。</p>`);
	}
	function showSources(view) {
		const rows = view.doc.items;
		const section = (title, links) => links.length ? `<h4>${title}</h4>${links.map(l=>`<p>${l}</p>`).join("")}` : "";
		const docs = (dt,field) => frappe.model.can_read(dt) ? unique(rows,field).map(n=>link(dt,n,n)) : [];
		const quotes = frappe.model.can_read("Supplier Quotation") ? unique(rows,"supplier_quotation").map(n =>
			`<a href="/desk/膳食与食堂/meal-quote-review?quotation=${encodeURIComponent(n)}">${esc(n)}</a>`) : [];
		const html = section("来源周食谱",frappe.model.can_read("Meal Planning Week") ?
			[link("Meal Planning Week",view.doc.custom_meal_week,view.doc.custom_meal_week)] : []) +
			section("采购申请",docs("Material Request","material_request")) + section("供应商报价",quotes) +
			section("配送批次",(view.delivery?.batches||[]).map(b=>link(deliveryType,b.name,b.name+" · "+b.progress)));
		showInfo("关联单据",html || "<p>暂无可查看的关联单据。</p>");
	}
	function showRemaining(view) {
		const items = new Map(view.doc.items.map(row => [row.name,row]));
		showInfo("待配送明细",view.delivery.remaining.map(entry=>{
			const item=items.get(entry.name);
			return item ? `<div class="mpo-line">${dishCell(item)}<span>${esc(fmtDate(item.schedule_date))} · ${formatQty(entry.quantity)} ${esc(unit(item.uom))}</span></div>` : "";
		}).join(""));
	}
	function showInvite(frm, view) {
		const doc = view.doc, entries = groups(doc.items);
		const html = `<div class="mpo-invite"><div class="mpo-vendor"><small>报价供应商</small><strong>${esc(doc.supplier_name || doc.supplier)}</strong></div><h4>报价清单 <small>${entries.length} 项</small></h4><div class="mpo-invite-lines">${entries.map(items => `<div>${dishCell(items[0])}<span>${formatQty(items.reduce((s,r) => s + Number(r.qty), 0))} ${esc(items[0].uom)}</span></div>`).join("")}</div><p>生成询价草稿后，核对供应商联系人并提交询价单。供应商可登录门户填写单价。</p></div>`;
		const d = dialog("邀请供应商报价", [{ fieldtype:"HTML", fieldname:"summary", options:html }], "生成询价草稿", async () => {
			if (frm.is_dirty()) return frappe.msgprint("请先保存订单字段。");
			d.get_primary_btn().prop("disabled", true);
			try {
				const { message } = await frappe.call({ method:quoteApi+"prepare", args:{ order:doc.name }, freeze:true });
				if (message) {
					d.hide();
					frappe.set_route(frappe.tjyMealDesk.inquiryLink(message));
				}
			} finally { d.get_primary_btn().prop("disabled", false); }
		});
	}
	function showProgress(frm, view) {
		const info = view.invitation;
		const quotes = (info.quotes || []).map(q => `<p><a href="/desk/膳食与食堂/meal-quote-review?quotation=${encodeURIComponent(q.name)}">${esc(q.name)}</a> · ${q.docstatus === 1 ? (q.usable ? "已提交" : "请与供应商确认有效期，重新取得有效报价") : "草稿，待审核"}</p>`).join("");
		const html = `<div class="mpo-invite"><div class="mpo-vendor"><small>供应商</small><strong>${esc(view.doc.supplier_name || view.doc.supplier)}</strong></div><h4>询价单</h4><p>${link("Request for Quotation", info.name, info.name)} · ${info.submitted ? "已提交" : "草稿"}</p>
			<h4>供应商报价</h4>${quotes || `<p>${info.outdated ? "本单的供应商或采购明细与询价单有差异，请打开原询价单核对后重新邀请。" : info.submitted ? "等待供应商登录门户填写单价。" : "打开询价单，核对联系人并提交后即可邀请报价。"}</p>`}
			${info.portal_url ? '<button type="button" class="mpo-btn mpo-copy">复制供应商报价链接</button>' : ""}</div>`;
		const d = dialog("查看报价进度", [{fieldtype:"HTML", fieldname:"summary", options:html}], "打开询价单", () => {
			d.hide(); frappe.set_route(frappe.tjyMealDesk.inquiryLink(info.name));
		});
		d.$wrapper.find(".mpo-copy").on("click", () => frappe.utils.copy_to_clipboard(info.portal_url));
		const submitted = info.quotes?.find(q => q.usable);
		if (submitted) {
			d.set_secondary_action(() => { d.hide(); applyQuote(frm, submitted.name); });
			d.set_secondary_action_label("应用供应商报价");
		}
	}
	async function update(frm, method, args) {
		if (frm.__meal_quote_busy) return;
		if (frm.is_dirty()) return frappe.msgprint("请先保存订单字段。");
		frm.__meal_quote_busy = true;
		try {
			await frappe.call({ method:buyApi+method, args:{ po_name:frm.doc.name, ...args }, freeze:true });
			await frm.reload_doc();
		} finally { frm.__meal_quote_busy = false; }
	}
	function applyQuote(frm, initial) {
		frappe.prompt([{fieldname:"quote", fieldtype:"Link", options:"Supplier Quotation", label:"有效供应商报价", reqd:1,
			default:initial, description:"报价晚于草稿日期时，将按当天日期下单。", get_query:() => ({filters:{
				docstatus:1, company:frm.doc.company, supplier:frm.doc.supplier, currency:frm.doc.currency, valid_till:[">=",frappe.datetime.get_today()]
			}})}], values => update(frm,"apply_supplier_quotation",{ quotation_name:values.quote }), "应用本单供应商报价", "应用报价");
	}
	function review(frm) {
		if (frm.doc.owner === frappe.session.user) return frappe.msgprint("请由另一位采购审核人确认本单报价。");
		const step = frm.__mealOrderView?.priceReview;
		if (!step) return frappe.msgprint("正在核对采购规则，请稍候。");
		if (step.blocked) return frappe.msgprint(esc(step.blocked));
		const args = {modified:frm.doc.modified};
		let message = "已核对本单食材、采购单位、单价和配送日期？";
		if (step.combined) {
			args.review = step.draft;
			args.review_version = step.combined.version;
			message = `<p>询价单 ${esc(step.combined.inquiry)} · 价格复核单 ${esc(step.draft)}</p>
				<p>选商依据　${esc(step.combined.reason)}</p>
				<p>${message} 确认后将同时提交价格复核，采购订单仍为草稿。</p>`;
		}
		frappe.confirm(message, () => update(frm, "confirm_purchase_order_quote", args));
	}
	function render(frm) {
		const doc = frm.doc, previous = frm.__mealOrderView;
		previous?.panel.remove();
		frm.layout.page.removeClass("mpo-fields-folded");
		frm.__mealOrderView = null;
		if (frm.doctype_layout?.name !== frappe.tjyMealDesk.purchaseOrderLayout || !doc.custom_meal_week || frm.is_new()) return;
		frm.page.set_breadcrumbs([
			{label: frappe.tjyMealDesk.purchaseOrderLayout, href: frappe.tjyMealDesk.purchaseOrderLink()},
			{label: doc.name},
		]);
		frappe.require("/assets/tongjianyun/css/meal_purchase_order.css?v=20261215.detail.css");
		const same = previous?.doc.name === doc.name;
		const rows = doc.items || [], dates = datesOf(rows);
		const view = {
			doc, dates, invitation:null, byDate:!!(same && previous.byDate), fields:!!(same && previous.fields),
			search:same ? previous.search : "", day:same && dates.includes(previous.day) ? previous.day : ""
		};
		const panel = view.panel = $('<section class="mpo" aria-label="膳食采购订单"></section>').insertBefore(frm.layout.page);
		frm.__mealOrderView = view;
		const supplier = esc(doc.supplier_name || doc.supplier);
		panel.html(`<div class="mpo-native-bar">${btn("fields","返回订单概览")}<strong>${supplier}</strong> · ${esc(doc.name)}</div>
		<div class="mpo-work">
			<header class="mpo-head">
				<div class="mpo-identity">
					<span class="mpo-logo">${icon("truck")}</span>
					<div><div class="mpo-title"><h2 title="${supplier}">${supplier}</h2><span class="mpo-state"></span></div>
					<div class="mpo-meta"><span>${esc(doc.company)}</span><span>${icon("calendar")} 配送 ${esc(period(dates))}</span></div></div>
				</div>
				<div class="mpo-stats">
					<div><label>食材种类</label><b>${unique(rows,"item_code").length}</b> 种</div>
					<div><label>配送明细</label><b>${rows.length}</b> 行</div>
					<div><label>订单总额</label><b>${money(doc.grand_total,doc.currency)}</b></div>
				</div>
			</header>
			<div class="mpo-progress"><div class="mpo-steps" aria-label="采购进度"></div><span class="mpo-note" role="status" hidden></span></div>
			<div class="mpo-controls">
				<div class="mpo-tabs" role="group" aria-label="明细查看方式">${btn("items","按食材汇总")}${btn("days","按配送日期")}</div>
				<div class="mpo-filters">
					<label class="mpo-search">${icon("search")}<input type="search" aria-label="搜索食材" placeholder="搜索食材名称或编码"></label>
					<select aria-label="配送日期"><option value="">全部配送日期</option>${dates.map(day=>`<option value="${esc(day)}">${esc(dayLabel(day))}</option>`).join("")}</select>
					<button type="button" class="mpo-reset" data-po-action="reset" hidden>重置</button>
				</div>
			</div>
			<div class="mpo-scroll" tabindex="0" role="region" aria-label="采购与配送明细"><table><thead></thead><tbody></tbody></table></div>
			<footer><div class="mpo-summary" aria-live="polite"><span class="mpo-count"></span><span class="mpo-subtotal"></span>
				<button type="button" data-po-action="amount">金额说明 ${icon("info")}</button></div>
				<div class="mpo-actions"><span class="mpo-remaining"></span>${btn("sources","关联单据")}${btn("fields","完整单据")}<span class="mpo-next"></span></div>
			</footer>
		</div>`);
		const syncFields = () => {
			frm.layout.page.toggleClass("mpo-fields-folded", !view.fields);
			panel.toggleClass("mpo-native", view.fields);
		};
		syncFields();
		const search = panel.find("input[type=search]").val(view.search);
		const deliveryDate = panel.find("select").val(view.day);
		search.on("input", () => { view.search = search.val(); renderTable(view); });
		deliveryDate.on("change", () => { view.day = deliveryDate.val(); renderTable(view); });
		panel.on("click", "[data-po-action]", function () {
			switch (this.dataset.poAction) {
				case "days": case "items": view.byDate = this.dataset.poAction === "days"; renderTable(view); break;
				case "reset":
					view.day = view.search = "";
					search.val(""); deliveryDate.val(""); renderTable(view); break;
				case "fields":
					if (view.fields && frm.is_dirty()) return frappe.msgprint("请先保存或撤销订单更改，再返回概览。");
					view.fields = !view.fields;
					syncFields();
					panel[0].scrollIntoView({block:"nearest"}); break;
				case "detail": showItem(view,view.groups[Number(this.dataset.index)]); break;
				case "amount": showAmount(doc); break;
				case "sources": showSources(view); break;
				case "remaining": showRemaining(view); break;
				case "invite": showInvite(frm, view); break;
				case "progress": showProgress(frm, view); break;
				case "apply": {
					const options = view.invitation.source_quotes?.length ? view.invitation.source_quotes : view.invitation.quotes.filter(q => q.usable);
					applyQuote(frm, options.length === 1 ? options[0].name : undefined);
					break;
				}
				case "openDelivery": frappe.set_route("Form", deliveryType, view.delivery.pending); break;
				case "dispatch": frappe.set_route("Form", "Material Request", view.delivery.dispatch_request); break;
				case "delivery":
					{
						const create = (args={})=>frappe.call({ method:"tongjianyun.canteen_ops.purchasing.create_delivery", args:{purchase_order:doc.name,...args},
							btn:$(this), freeze:true }).then(({ message }) => frappe.set_route("Form", deliveryType, message));
						if(view.delivery.overdue) frappe.prompt({fieldname:"agreed_day",fieldtype:"Date",label:"与供应商确认的到货日",reqd:1},create,"原需用日已过","创建批次");
						else create();
					}
					break;
				case "priceReview": openPriceReview(view); break;
				case "review": review(frm); break;
				case "submit": frm.savesubmit(this); break;
			}
		});
		renderTable(view);
		renderHeader(frm, view);
		if (doc.docstatus === 1) {
			frappe.call({ method:"tongjianyun.canteen_ops.ui.order_delivery_status", type:"GET", args:{purchase_order:doc.name} })
				.then(({ message }) => {
					if (frm.__mealOrderView !== view) return;
					view.delivery = message;
					const outstanding = message.remaining || [];
					if (outstanding.length) panel.find(".mpo-remaining").html(btn("remaining","待配送 "+outstanding.length+" 行"));
					renderHeader(frm, view);
				});
		}
		if (doc.docstatus === 0) {
			frappe.call({ method:"tongjianyun.canteen_ops.ui.order_review_status", type:"GET", args:{purchase_order:doc.name} })
				.then(({message}) => {
					if (frm.__mealOrderView !== view) return;
					view.priceReview = message || {};
					if (message?.canteen && (message.draft || message.record || (!message.has_review && !message.draft_exists && frappe.model.can_create(reviewType))))
						frm.add_custom_button("采购价格复核", () => openPriceReview(view), "采购操作");
					renderHeader(frm, view);
				});
		}
		if (doc.docstatus === 0 && buyer()) {
			if (reviewer() && !frappe.boot.read_only && frm.perm?.[0]?.write && !snapshot(doc).confirmed && doc.owner !== frappe.session.user && doc.items?.length && doc.items.every(r => r.supplier_quotation))
				frm.add_custom_button("确认本单报价", () => review(frm), "采购操作");
			frappe.call({ method:quoteApi+"status", type:"GET", args:{order:doc.name} }).then(({message}) => {
				if (frm.__mealOrderView !== view) return;
				view.invitation = message || {};
				if (!view.invitation.needs_buyer && frappe.model.can_read("Supplier Quotation"))
					frm.add_custom_button("应用供应商报价", () => applyQuote(frm), "采购操作");
				renderHeader(frm, view);
			});
		}
	}
	// HTML errors from the reverse proxy have no Frappe exception or server messages.
	function trackSubmit(frm) {
		const view = frm.__mealOrderView;
		if (!view) return;
		const event = "ajaxSend.tjyMealOrderSubmit";
		$(document).off(event).on(event, (_, xhr, settings) => {
			if (!settings.url?.split("?")[0].endsWith("/frappe.desk.form.save.submit")) return;
			$(document).off(event);
			const current = () => window.cur_frm === frm && frm.__mealOrderView === view;
			if (!current()) return;
			xhr.fail(() => {
				if (!current() || xhr.status !== 500 || xhr.responseJSON) return;
				const message = "服务器返回错误（500），暂时无法确认提交结果。请先刷新订单，确认仍是草稿后再重试。";
				view.panel.find(".mpo-note").prop("hidden", false).text(message);
				frappe.msgprint({title:"请核对订单提交结果", indicator:"red", message});
			});
		});
	}
	frappe.ui.form.on("Purchase Order", {
		refresh: render,
		before_submit(frm) {
			if (frm.doctype_layout?.name === frappe.tjyMealDesk.purchaseOrderLayout && frm.doc.custom_meal_week && snapshot(frm.doc).confirmed !== true)
				frappe.throw(__("请先应用供应商报价，并由另一位授权采购审核人确认本单报价。"));
			trackSubmit(frm);
		},
	});
})();
