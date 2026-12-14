(() => {
	const ROOT = "/desk/膳食与食堂/";
	const endpoint = "tongjianyun.canteen_ops.request_progress.";
	const steps = ["申请审核", "下发采购", "食材询价", "报价确认", "采购下单"];
	const detailForms = new WeakMap();
	const txt = value => frappe.utils.escape_html(String(value ?? ""));
	const href = (type, name) => ROOT + type + "/" + encodeURIComponent(name);
	const quoteLink = name => "/desk/膳食与食堂/meal-quote-review?quotation=" + encodeURIComponent(name);
	const dispatchLink = name => href("tongjianyun-canteen-purchase-dispatch", name);
	const api = (method, args, type = "GET") => frappe.xcall(endpoint + method, args, type);
	const fmtDate = value => value ? frappe.datetime.str_to_user(value) : "—";

	function mealRequest(view) {
		const route = frappe.get_route();
		const scope = frappe.router.current_shell || frappe.app?.sidebar?.current_module;
		return scope === "膳食与食堂" && route[0] === view && route[1] === "Material Request";
	}

	async function style() {
		const path = "/assets/tongjianyun/css/meal_request_progress.css";
		await frappe.assets.load_asset(path, path + "?v=20261212.request1");
	}



	function stage(row) {
		const tone = row.group === "done" ? "good" : row.group === "closed" ? "closed" : row.action === "make_order" ? "ready" : "active";
		return `<span class="tjy-rp-badge" data-tone="${tone}">${txt(row.stage)}</span>`;
	}

	function makeOrder(row) {
		let modal;
		const choices = row.quotes;
		if (!choices.length) return;
		const sync = () => {
			if (!modal) return;
			const offer = choices.find(item => item.name === modal.get_value("quotation"));
			const arrival = modal.fields_dict.arrival_date;
			arrival.df.hidden = Number(!offer?.past_due);
			arrival.df.reqd = Number(Boolean(offer?.past_due));
			arrival.refresh();
			const note = modal.fields_dict.hint.$wrapper;
			note.text(offer ? offer.rows + " 行可带入采购订单" +
				(offer.past_due ? "，其中 " + offer.past_due + " 行的原需用日期已过。请与供应商确认预计到货日。" : "。") : "");
		};
		modal = new frappe.ui.Dialog({
			title: "生成采购订单草稿",
			fields: [
				{fieldname: "quotation", fieldtype: "Select", label: "已确认报价", reqd: 1, default: choices[0].name,
					options: choices.map(item => ({value: item.name, label: item.supplier + " · " + item.name + " · " + item.rows + " 行"})),
					onchange: sync},
				{fieldname: "hint", fieldtype: "HTML"},
				{fieldname: "arrival_date", fieldtype: "Date", label: "已过需用日期的预计到货日",
					description: "这一天用于已过需用日期的食材。其他食材沿用申请中的日期。"},
			],
			primary_action_label: "生成草稿",
			async primary_action(values) {
				const result = await api("make_order", {name: row.name, ...values}, "POST");
				modal.hide();
				await frappe.set_route(frappe.tjyMealDesk.purchaseOrderLink(result.purchase_order));
			}
		});
		modal.show();
		sync();
	}

	async function execute(row) {
		switch (row.action) {
			case "request":
				return frappe.set_route(href("material-request", row.name));
			case "prepare_dispatch": {
				const source = await frappe.xcall("tongjianyun.canteen_ops.ui.dispatch_source", {request: row.name}, "GET");
				if (!source) return frappe.msgprint("请由能读取来源食谱且有下发权限的园务负责人或采购主管办理。");
				const result = await frappe.xcall("tongjianyun.canteen_ops.purchasing.prepare_dispatch", source, "POST");
				if (result.dispatch) return frappe.set_route(dispatchLink(result.dispatch));
				break;
			}
			case "dispatch":
				return frappe.set_route(dispatchLink(row.links.dispatch));
			case "make_inquiry":
				return frappe.set_route(dispatchLink(row.links.dispatch));
			case "inquiry":
			case "review_inquiry":
				return frappe.set_route(frappe.tjyMealDesk.inquiryLink(row.links.inquiry));
			case "review_quote":
				return frappe.set_route(quoteLink(row.links.quote));
			case "draft_order":
			case "order":
				return frappe.set_route(frappe.tjyMealDesk.purchaseOrderLink(row.links.order));
			case "make_order":
				return makeOrder(row);
		}
	}

	const board = "tongjianyun.canteen_ops.request_board.";
	const meals = ["早餐", "早点", "午餐", "午点", "晚餐"];
	const unique = values => [...new Set(values.filter(Boolean))];
	const quantity = new Intl.NumberFormat("zh-CN", {maximumFractionDigits: 9});
	const icon = name => frappe.utils.icon(name, "sm");
	const btn = (key, label, primary = false) =>
		`<button type="button" class="tjy-rp-btn${primary ? " tjy-rp-btn-primary" : ""}" data-act="${key}">${label}</button>`;
	const weekday = date => date ? "周" + "日一二三四五六"[new Date(date + "T12:00:00").getDay()] : "";
	const dayLabel = date => date ? date.slice(5).replace("-", "/") + " " + weekday(date) : "未定日期";

	function summarize(lines) {
		const groups = new Map();
		for (const item of lines) {
			// Do not add quantities across units or receiving warehouses.
			const key = JSON.stringify([item.item_code, item.uom, item.warehouse]);
			if (!groups.has(key)) groups.set(key, {item, days: new Map(), qty: 0, amount: 0, priced: true});
			const group = groups.get(key);
			const qty = Number(item.qty);
			const date = item.schedule_date || "";
			group.days.set(date, (group.days.get(date) || 0) + qty);
			group.qty += qty;
			group.priced &&= Number(item.rate) > 0;
			group.amount += Number(item.amount) || qty * Number(item.rate || 0);
		}
		return [...groups.values()];
	}

	function matches(item, filters, slots) {
		const term = filters.q.trim().toLowerCase();
		return (!term || [item.item_name, item.item_code].some(v => v?.toLowerCase().includes(term)))
			&& (!filters.date || item.schedule_date === filters.date)
			&& (!filters.meal || slots[item.production_plan] === filters.meal)
			&& (!filters.category || item.item_group === filters.category);
	}

	function ingredient(item, index) {
		const name = txt(item.item_name || item.item_code);
		const image = /^\/(?:assets|files|private\/files)\//.test(item.image || "")
			? `<img src="${txt(item.image)}" alt="" loading="lazy">` : "";
		const tag = index === undefined ? "div" : "button";
		const action = index === undefined ? "" : `type="button" data-row="${index}" aria-label="查看${name}的逐餐明细"`;
		return `<${tag} class="rp-food" ${action} title="${name} · ${txt(item.item_code)}">
			<span>${icon("image")}${image}</span><b>${name}</b></${tag}>`;
	}

	function heading(row, doc, dates) {
		const p = row.progress;
		const range = !dates.length ? "" : fmtDate(dates[0]) + (dates.length > 1 ? " 至 " + fmtDate(dates.at(-1)) : "");
		const sites = unique(doc.items.map(i => i.warehouse));
		const meta = [row.canteen_title || row.company, row.name, "申请人 " + row.applicant,
			"申请日期 " + fmtDate(row.transaction_date), sites.length === 1 ? sites[0] : ""];
		const progress = p.group === "closed" ? "" : `<ol class="tjy-rp-steps" aria-label="采购流程">
			${steps.map((step, i) => `<li class="${i < p.step ? "done" : i === p.step ? "current" : ""}"${i === p.step ? ' aria-current="step"' : ""}>
				<span>${i < p.step ? "✓" : i + 1}</span>${step}</li>`).join("")}</ol>`;
		return `<header class="rp-head"><div class="rp-title">
			<div><h2>膳食采购申请</h2>${stage({...p, stage: row.stage})}<strong>${txt(range)}</strong></div>
			<p>${meta.filter(Boolean).map(v => `<span>${txt(v)}</span>`).join("")}</p></div>
			<div class="rp-tools">${row.week ? `<a class="tjy-rp-btn" href="${href("meal-planning-week", row.week)}">${icon("calendar")} 来源食谱</a>` : ""}
			${btn("native", icon("file") + " 原始表单")}</div></header>${progress}`;
	}

	function records(row) {
		const links = row.progress.links;
		const refs = [
			["下发记录", links.dispatch && dispatchLink(links.dispatch)],
			["食材询价", links.inquiry && frappe.tjyMealDesk.inquiryLink(links.inquiry)],
			["供应商报价", links.quote && quoteLink(links.quote)],
			["采购订单", links.order && frappe.tjyMealDesk.purchaseOrderLink(links.order)]
		].filter(([, link]) => link);
		return `<div class="rp-records">
			${refs.length ? `<nav>${refs.map(([label, link]) => `<a class="tjy-rp-btn" href="${txt(link)}">${label} ›</a>`).join("")}</nav>` : ""}
			${row.source_note ? `<p>${txt(row.source)} · ${txt(row.source_note)}</p>` : ""}
			${row.history.slice().reverse().map(h => `<article><b>${txt(h.label)}</b>　${txt(h.actor)}　${txt(String(h.at || "").slice(0, 16))}
				${h.note ? `<p>${txt(h.note)}</p>` : ""}</article>`).join("")}</div>`;
	}

	function actions(row) {
		if (row.reviewable) {
			const reject = btn("return", "驳回申请");
			if (!row.dispatch_to) return [row.dispatch_error || "请刷新并核对采购受理人。", reject];
			return ["采购受理人　" + row.dispatch_label, reject + btn("approve", "审核通过并下发", true)];
		}
		if (row.can_send) return ["如需修改，请打开原始表单", btn("send", "重新送审", true)];
		if (row.stage === "待审核") return [row.owner === frappe.session.user ? "等待其他有审核权限的负责人审核" : "等待园务负责人或采购主管审核",
			row.can_withdraw ? btn("withdraw", "撤回申请") : ""];
		const p = row.progress;
		if (row.docstatus !== 1 || p.group === "closed") return [row.stage, ""];
		return [[p.role, p.next_step].filter(Boolean).join(" · "), p.action && p.action !== "request" ? btn("next", txt(p.next_step), true) : ""];
	}

	function review(frm, row, decision, total) {
		const labels = {approve: "审核通过并下发", return: "驳回申请", send: "重新送审", withdraw: "撤回申请"};
		const save = async reason => {
			if (window.cur_frm !== frm || frm.doc.name !== row.name || frm.is_dirty() || !mealRequest("Form")) return frappe.msgprint("请保存并重新核对申请。");
			if (frm.tjy_reviewing) return;
			frm.tjy_reviewing = true;
			try {
				try {
					await frappe.xcall(board + "review", {name: row.name, modified: row.modified, decision, reason,
						expected_assignee: decision === "approve" ? row.dispatch_to : undefined}, "POST");
				} catch (error) {
					// Frappe displays the validation error. A lost response needs a fresh status check.
					if (!error?.status) frappe.show_alert({message: "未能确认办理结果，请刷新申请核对。", indicator: "orange"});
					return;
				}
				if (frm.doc.name === row.name) {
					frm.page.main[0].classList.remove("rp-native-mode");
					await frm.reload_doc();
				}
				const message = decision === "approve" ? "审核通过，已下发给" + txt(row.dispatch_label) : labels[decision] + "成功";
				frappe.show_alert({message, indicator: "green"});
			} finally { frm.tjy_reviewing = false; }
		};
		if (decision === "return") {
			return frappe.prompt({fieldtype: "Small Text", fieldname: "reason", label: "驳回原因（最多 500 字）", reqd: 1},
				({reason}) => save(reason), "驳回整张采购申请", "确认驳回");
		}
		const message = decision === "approve"
			? `确认审核通过整张申请 ${txt(row.name)}（共 ${total} 行需求）并下发给 <b>${txt(row.dispatch_label)}</b>？<br>系统将生成下发单和采购待办。`
			: `确认对整张申请 ${txt(row.name)}（共 ${total} 行需求）执行「${labels[decision]}」？`;
		frappe.confirm(message, () => save());
	}

	function render(card, frm, row) {
		const items = frm.doc.items;
		const dates = unique(items.map(i => i.schedule_date)).sort();
		const categories = unique(items.map(i => i.item_group)).sort((a, b) => a.localeCompare(b, "zh-CN"));
		const slots = unique(Object.values(row.meals)).sort((a, b) => meals.indexOf(a) - meals.indexOf(b));
		const currency = new Intl.NumberFormat("zh-CN", {style: "currency", currency: row.currency || "CNY"});
		const noPrice = row.progress.step > 2 || row.progress.group === "closed" ? "未估价" : "待询价";
		const money = group => group.priced ? currency.format(group.amount) : `<span class="rp-wait">${noPrice}</span>`;
		const select = (key, label, values, format = v => v) => values.length
			? `<select name="${key}" aria-label="${label}"><option value="">全部${label}</option>${values.map(v =>
				`<option value="${txt(v)}">${txt(format(v))}</option>`).join("")}</select>` : "";
		const [hint, buttons] = actions(row);
		const tabs = [["summary", "食材汇总"], ["items", "逐餐明细"], ["history", "审核记录"]];
		card.innerHTML = `<div class="rp-back">${btn("back", "‹ 返回食材核对")}</div>
			<div class="rp-view">${heading(row, frm.doc, dates)}
				<div class="rp-toolbar">
					<nav aria-label="申请内容">${tabs.map(([key, label]) =>
						`<button type="button" data-tab="${key}">${label}<span></span></button>`).join("")}</nav>
					<div class="rp-filters">
						<label>${icon("search")}<input type="search" name="q" aria-label="搜索食材" placeholder="搜索食材名称或编码"></label>
						<button type="button" data-act="filters" aria-expanded="false">筛选</button>
						${select("date", "日期", dates, dayLabel)}${select("meal", "餐次", slots)}${select("category", "分类", categories)}
						<button type="button" data-act="reset">重置</button>
					</div>
				</div>
				<div class="rp-scroll" tabindex="0" aria-label="采购申请内容"></div>
				<footer><div class="rp-count" aria-live="polite"></div><div class="rp-tools"><span>${txt(hint)}</span>${buttons}</div></footer>
			</div>`;
		const $ = selector => card.querySelector(selector);
		const scroller = $(".rp-scroll");
		const controls = [...card.querySelectorAll(".rp-filters [name]")];
		let active = "summary", drill = null, groups, lastScroll = 0;
		function show() {
			const filters = Object.fromEntries(controls.map(c => [c.name, c.value]));
			const filtered = items.filter(i => matches(i, filters, row.meals));
			groups = summarize(filtered);
			const history = active === "history";
			const summary = active === "summary";
			const lines = drill ? filtered.filter(i => i.item_code === drill.item_code && i.uom === drill.uom && i.warehouse === drill.warehouse) : filtered;
			const counts = {summary: groups.length, items: lines.length, history: row.history.length};
			for (const [key] of tabs) {
				const tab = $(`[data-tab="${key}"]`);
				tab.setAttribute("aria-pressed", String(active === key));
				tab.querySelector("span").textContent = counts[key];
			}
			$(".rp-filters").hidden = history;
			const selected = controls.filter(c => c.tagName === "SELECT" && c.value).length;
			$('[data-act="filters"]').textContent = selected ? `筛选 (${selected})` : "筛选";
			const unpriced = lines.filter(i => !(i.rate > 0)).length;
			const count = unique(lines.map(i => i.item_code)).length;
			const scope = lines.length < items.length ? "筛选结果" : "合计";
			const amount = lines.reduce((sum, i) => sum + (Number(i.amount) || i.qty * i.rate), 0);
			$(".rp-count").innerHTML = history ? `共 ${counts.history} 条记录` :
				`${scope}　<b>${count}</b> 种食材 · <b>${lines.length}</b> 行需求${!lines.length ? "" : unpriced
					? ` · ${unpriced} 行${noPrice}` : ` · 预估金额 <b>${currency.format(amount)}</b>`}`;
			scroller.scrollTop = scroller.scrollLeft = 0;
			if (history) {
				scroller.innerHTML = records(row);
				return;
			}
			if (!lines.length) {
				scroller.innerHTML = `<div class="rp-empty">没有符合条件的食材 ${btn("reset", "清空筛选")}</div>`;
				return;
			}
			const days = unique(filtered.map(i => i.schedule_date)).sort();
			if (filtered.some(i => !i.schedule_date)) days.push("");
			const warehouses = new Set(items.map(i => i.warehouse)).size > 1;
			const wh = i => warehouses ? `<td>${txt(i.warehouse || "—")}</td>` : "";
			const head = summary ? ["食材名称", "需求总量", ...days.map(dayLabel), ...(warehouses ? ["收货仓库"] : []), "预估金额", "操作"]
				: ["食材名称", "需求数量", "需用日期", "餐次", "食材分类", "收货仓库", "预估单价", "预估金额"];
			const summaryRow = ({item, qty, days: values, ...group}, index) => `<tr>
				<td>${ingredient(item, index)}</td><td>${quantity.format(qty)} <small>${txt(item.uom)}</small></td>
				${days.map(d => values.has(d) ? `<td>${quantity.format(values.get(d))}</td>` : '<td class="rp-dash">—</td>').join("")}
				${wh(item)}<td>${money(group)}</td><td><button type="button" data-row="${index}">明细 ›</button></td></tr>`;
			const detailRow = i => `<tr><td>${ingredient(i)}</td>
				<td>${quantity.format(i.qty)} <small>${txt(i.uom)}</small></td><td>${txt(dayLabel(i.schedule_date))}</td>
				<td>${txt(row.meals[i.production_plan] || "—")}</td><td>${txt(i.item_group || "—")}</td>
				<td>${txt(i.warehouse || "—")}</td><td>${i.rate > 0 ? quantity.format(i.rate) : "—"}</td>
				<td>${money({priced: i.rate > 0, amount: Number(i.amount) || i.rate * i.qty})}</td></tr>`;
			const body = summary ? groups.map(summaryRow) : lines.slice().sort((a,b) =>
				String(a.schedule_date).localeCompare(String(b.schedule_date)) ||
				meals.indexOf(row.meals[a.production_plan]) - meals.indexOf(row.meals[b.production_plan])).map(detailRow);
			scroller.innerHTML = `${drill ? `<div class="rp-drill">${btn("summary", "‹ 返回汇总")} ${txt(drill.item_name)} · ${lines.length} 行</div>` : ""}
				<table><thead><tr>${head.map(v => `<th scope="col">${txt(v)}</th>`).join("")}</tr></thead>
				<tbody>${body.join("")}</tbody></table>`;
		}

		function nativeReview() {
			if (row.docstatus !== 0 || frm.is_dirty()) return;
			if (row.reviewable && row.dispatch_to) {
				frm.page.set_primary_action("审核通过并下发", () => review(frm, row, "approve", items.length));
			} else {
				frm.page.clear_primary_action();
			}
		}
		if (card.parentElement?.classList.contains("rp-native-mode")) nativeReview();
		card.oninput = event => {
			if (controls.includes(event.target)) { drill = null; show(); }
		};
		card.onclick = async event => {
			const b = event.target.closest("button");
			if (!b) return;
			const {act, tab, row: index} = b.dataset;
			if (act === "filters") {
				b.setAttribute("aria-expanded", String($(".rp-filters").classList.toggle("expanded")));
			} else if (act === "native") {
				card.parentElement.classList.add("rp-native-mode");
				frm.toolbar.set_indicator();
				nativeReview();
			} else if (act === "back") {
				if (frm.is_dirty()) return frappe.msgprint("有未保存的修改，请先保存。");
				card.parentElement.classList.remove("rp-native-mode");
				await form(frm);
			} else if (tab || act === "summary") {
				const restore = drill && (tab === "summary" || act === "summary");
				active = tab || "summary";
				drill = null;
				show();
				if (restore) scroller.scrollTop = lastScroll;
			} else if (index !== undefined) {
				lastScroll = scroller.scrollTop;
				drill = groups[Number(index)].item;
				active = "items";
				show();
			} else if (act === "reset") {
				for (const input of controls) input.value = "";
				drill = null;
				show();
			} else if (frm.doc.name !== row.name || frm.is_dirty() || frm.doc.modified !== row.modified) {
				frappe.msgprint("申请已变化，请保存或刷新后重新核对。");
			} else if (act === "next") {
				b.disabled = true;
				try { await execute(row.progress); }
				finally { b.disabled = false; }
			} else if (["approve", "return", "send", "withdraw"].includes(act)) {
				review(frm, row, act, items.length);
			}
		};
		show();
	}

	function removeDetail(card) {
		if (!card) return;
		const frm = detailForms.get(card);
		if (frm && window.cur_frm === frm) frm.toolbar.set_indicator();
		card.parentElement?.classList.remove("tjy-rp-detail-active", "rp-native-mode");
		card.remove();
	}

	const requests = new WeakMap();
	async function form(frm) {
		const doc = frm.doc;
		const main = frm.page.main?.[0];
		if (!main) return;
		const current = () => main.querySelector(":scope > .tjy-rp-detail");
		const token = {};
		requests.set(frm, token);
		if (current()?.dataset.name !== doc.name) removeDetail(current());
		if (frm.is_new() || doc.material_request_type !== "Purchase" || !mealRequest("Form")) {
			removeDetail(current());
			return;
		}
		try {
			const [row] = await Promise.all([frappe.xcall(board + "detail", {name: doc.name, form_view: 1}, "GET"), style()]);
			if (requests.get(frm) !== token || !mealRequest("Form") || window.cur_frm !== frm || frm.doc !== doc) return;
			if (!row?.progress || !doc.items?.length) {
				removeDetail(current());
				return;
			}
			const card = current() || document.createElement("section");
			card.className = "tjy-rp-detail";
			card.dataset.name = doc.name;
			detailForms.set(card, frm);
			render(card, frm, row);
			if (!card.parentElement) main.prepend(card);
			main.classList.add("tjy-rp-detail-active");
			if (frm.is_dirty()) main.classList.add("rp-native-mode");
			if (!main.classList.contains("rp-native-mode")) {
				const color = row.progress.group === "done" ? "green" : row.progress.group === "closed" ? "gray" : "orange";
				frm.page.set_indicator(txt(row.stage), color);
			}
		} catch (err) {
			if (requests.get(frm) === token) removeDetail(current());
			throw err;
		}
	}

	frappe.router.on("change", () => {
		document.querySelectorAll(".tjy-rp-detail").forEach(card => {
			if (!mealRequest("Form") || frappe.get_route()[2] !== card.dataset.name) removeDetail(card);
		});
	});
	frappe.tjyRequestProgress = {form, execute};
})();
