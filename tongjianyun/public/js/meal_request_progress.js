(() => {
	const ROOT = "/desk/膳食与食堂/";
	const endpoint = "tongjianyun.canteen_ops.request_progress.";
	const steps = ["申请审核", "下发采购", "食材询价", "报价确认", "采购下单"];
	let listObserver;
	const detailForms = new WeakMap();
	const txt = value => frappe.utils.escape_html(String(value ?? ""));
	const href = (type, name) => ROOT + type + "/" + encodeURIComponent(name);
	const quoteLink = name => "/desk/buying/supplier-quotation/" + encodeURIComponent(name);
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
		await frappe.assets.load_asset(path, path + "?v=20261202.native1");
	}

	function nameOf(row) {
		const match = /^Meal procurement (\d{4}-\d{2}-\d{2}) - (\d{4}-\d{2}-\d{2})$/.exec(row.title || "");
		return match ? match[1] + " 至 " + match[2] + " 食材采购" : row.title || row.name;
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

	async function execute(row, frm, event) {
		switch (row.action) {
			case "request":
				return frm.savesubmit(event.currentTarget);
			case "prepare_dispatch": {
				const source = await frappe.xcall("tongjianyun.canteen_ops.ui.dispatch_source", {request: row.name}, "GET");
				if (!source) return frappe.msgprint("请由能读取来源食谱的采购审核员下发。");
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

	function action(row) {
		if (!row.action) return "";
		return `<button type="button" class="tjy-rp-btn tjy-rp-btn-primary" data-rp-act>${txt(row.next_step)}</button>`;
	}

	function bindAction(target, row, frm) {
		const button = target.querySelector("[data-rp-act]");
		if (!button) return;
		button.onclick = async event => {
			button.disabled = true;
			try { await execute(row, frm, event); }
			finally { button.disabled = false; }
		};
	}

	function renderStatus(root, states) {
		for (const row of root.querySelectorAll(".list-row")) {
			const name = row.querySelector(".list-subject a[data-name]")?.dataset.name;
			const state = states[name];
			for (const column of row.querySelectorAll('[data-fieldname="status_field"], .level-right > .visible-xs')) {
				if (column.querySelector(".tjy-rp-business-status") || !state) continue;
				const summary = document.createElement("div");
				summary.className = "tjy-rp-business-status";
				summary.title = state.stage;
				const next = [state.role, state.next_step].filter(Boolean).join(" · ");
				const lineCount = state.group === "done" ? state.total_rows + " 行已下单"
					: state.group === "closed" || !state.total_rows ? "" : state.pending_rows + " 行待下单";
				summary.innerHTML = `${stage(state)}
					<small class="tjy-rp-row-next" title="${txt(next)}">${txt(next)}</small>
					${lineCount ? `<small class="tjy-rp-row-count">${lineCount}</small>` : ""}`;
				column.append(summary);
			}
		}
	}

	function removeList() {
		listObserver?.disconnect();
		listObserver = null;
		for (const root of document.querySelectorAll(".tjy-rp-native")) {
			root.classList.remove("tjy-rp-native");
			for (const node of root.querySelectorAll(".tjy-rp-business-status")) node.remove();
			const caption = root.querySelector('.list-row-head [data-fieldname="status_field"] > span');
			if (caption?.dataset.tjyOriginalStatus !== undefined) {
				caption.textContent = caption.dataset.tjyOriginalStatus;
				delete caption.dataset.tjyOriginalStatus;
			}
		}
	}

	async function list(native) {
		await style();
		const root = native.$result?.[0];
		if (!root || !mealRequest("List")) return;
		removeList();
		root.classList.add("tjy-rp-native");
		const names = (native.data || []).map(doc => doc.name);
		if (!names.length) return;

		const states = Object.create(null);
		const observeRows = () => {
			const caption = root.querySelector('.list-row-head [data-fieldname="status_field"] > span');
			if (caption && caption.dataset.tjyOriginalStatus === undefined) {
				caption.dataset.tjyOriginalStatus = caption.textContent;
				caption.textContent = "采购进度";
			}
			renderStatus(root, states);
		};
		const observer = new MutationObserver(records => {
			if (records.some(record => [...record.addedNodes].some(node =>
				node.nodeType === Node.ELEMENT_NODE &&
				(node.matches(".list-row-container") || node.querySelector(".list-row-container"))))) observeRows();
		});
		observer.observe(root, {childList: true, subtree: true});
		listObserver = observer;
		observeRows();

		try {
			for (let start = 0; start < names.length; start += 80) {
				const page = await api("list_status", {names: names.slice(start, start + 80)}, "POST");
				if (listObserver !== observer || !mealRequest("List")) return;
				Object.assign(states, page);
				observeRows();
			}
		} catch (error) {
			console.error("Could not load meal purchase request progress", error);
		}
	}

	function removeDetail(card) {
		if (!card) return;
		const frm = detailForms.get(card);
		if (frm && window.cur_frm === frm) frm.toolbar.set_indicator();
		card.parentElement?.classList.remove("tjy-rp-detail-active");
		card.remove();
	}

	async function form(frm) {
		const doc = frm.doc;
		const main = frm.page.main?.[0];
		if (!main) return;
		let card = main.querySelector(":scope > .tjy-rp-detail");
		if (card && card.dataset.name !== doc.name) {
			removeDetail(card);
			card = null;
		}
		if (frm.is_new() || doc.material_request_type !== "Purchase") {
			removeDetail(card);
			return;
		}
		const [row] = await Promise.all([api("detail", {name: doc.name}), style()]);
		if (!mealRequest("Form") || window.cur_frm !== frm || frm.doc !== doc) return;
		card = main.querySelector(":scope > .tjy-rp-detail");
		if (!row) {
			removeDetail(card);
			return;
		}
		if (!card) {
			card = document.createElement("section");
			card.className = "tjy-rp-detail";
			card.dataset.name = doc.name;
			detailForms.set(card, frm);
			main.prepend(card);
		}
		if (doc.docstatus === 1 && !frm.is_dirty()) {
			const color = row.group === "done" ? "green" : row.group === "closed" ? "gray" : "orange";
			frm.page.set_indicator(txt(row.stage), color);
		}
		main.classList.add("tjy-rp-detail-active");
		const progress = row.group === "closed" ? "" : `<ol class="tjy-rp-steps" aria-label="采购业务步骤">
			${steps.map((step, i) => `<li class="${i < row.step ? "done" : i === row.step ? "current" : ""}"${i === row.step ? ' aria-current="step"' : ""}>
				<span>${i < row.step ? "✓" : i + 1}</span><strong>${step}</strong></li>`).join("")}</ol>`;
		const refs = [
			["查看下发记录", row.links.dispatch && dispatchLink(row.links.dispatch)],
			["查看食材询价", row.links.inquiry && frappe.tjyMealDesk.inquiryLink(row.links.inquiry)],
			["查看供应商报价", row.links.quote && quoteLink(row.links.quote)],
			["查看采购订单", row.links.order && frappe.tjyMealDesk.purchaseOrderLink(row.links.order)]
		].filter(([_label, link]) => link);
		card.innerHTML = `
			<header class="tjy-rp-detail-head">
				<div><div class="tjy-rp-path">${txt(row.company)} · 采购申请</div>
				<h2>${txt(nameOf(row))}</h2><p>${txt(row.name)} · 需用日期 ${txt(fmtDate(row.schedule_date))}</p></div>
				${stage(row)}
			</header>
			${progress}
			<div class="tjy-rp-next">
				<div><div class="tjy-rp-path">下一步 ${row.role ? "· " + txt(row.role) : ""}</div>
					<h3>${txt(row.next_step)}</h3>
					<p>${row.total_rows} 行申请 · ${row.pending_rows} 行待下单 · ${row.confirmed_quotes} 份报价已确认${row.received_quotes ? " · " + row.received_quotes + " 份报价待审核" : ""}</p>
				</div>
				${action(row)}
			</div>
			${refs.length ? `<nav class="tjy-rp-links" aria-label="关联单据">${refs.map(([label,link]) => `<a href="${txt(link)}">${label}</a>`).join("")}</nav>` : ""}`;
		bindAction(card, row, frm);
	}

	frappe.router.on("change", () => {
		if (!mealRequest("List")) removeList();
		if (!mealRequest("Form")) document.querySelectorAll(".tjy-rp-detail").forEach(removeDetail);
	});
	frappe.tjyRequestProgress = {list, form};
})();
