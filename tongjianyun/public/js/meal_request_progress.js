(() => {
	const ROOT = "/desk/膳食与食堂/";
	const endpoint = "tongjianyun.canteen_ops.request_progress.";
	const group = [["all", "全部"], ["mine", "需要我处理"], ["active", "进行中"], ["done", "已完成"], ["closed", "已结束"]];
	const steps = ["申请审核", "下发采购", "食材询价", "报价确认", "采购下单"];
	const lists = new WeakMap();
	const detailForms = new WeakMap();
	const txt = value => frappe.utils.escape_html(String(value ?? ""));
	const href = (type, name) => ROOT + type + "/" + encodeURIComponent(name);
	const requestLink = name => href("material-request", name);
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
		await frappe.require("/assets/tongjianyun/css/meal_request_progress.css");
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
				if (frm) return frm.savesubmit(event.currentTarget);
				return frappe.set_route(requestLink(row.name));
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

	const actionLabel = row => ({request: "打开申请审核", make_inquiry: "前往询价"})[row.action] || row.next_step;
	function action(row, detail = false) {
		if (!row.action) return `<span class="tjy-rp-role">${txt(row.next_step)}${row.role ? " · " + txt(row.role) : ""}</span>`;
		return `<button type="button" class="tjy-rp-btn${detail || row.action === "make_order" ? " tjy-rp-btn-primary" : ""}" data-rp-act>
			${txt(detail && row.action === "request" ? row.next_step : actionLabel(row))}
		</button>`;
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

	function keepNumber(scope, key, value) {
		const node = scope.querySelector("[data-rp-count='" + key + "']");
		if (node) node.textContent = value;
	}

	function createList(native) {
		const main = native.page.main[0];
		const panel = document.createElement("section");
		panel.className = "tjy-rp-list";
		panel.innerHTML = `
			<header class="tjy-rp-list-head">
				<div><div class="tjy-rp-path">采购验收</div><h2>采购申请</h2>
					<p>查看食材采购进度，直接办理当前交接。</p></div>
				<dl class="tjy-rp-totals">
					<div><dt>需要我处理</dt><dd data-rp-count="mine">—</dd></div>
					<div><dt>进行中</dt><dd data-rp-count="active">—</dd></div>
					<div><dt>已完成</dt><dd data-rp-count="done">—</dd></div>
				</dl>
			</header>
			<div class="tjy-rp-tools">
				<div class="tjy-rp-tabs" role="group" aria-label="按采购进度筛选">
					${group.map(([value,label]) => `<button type="button" data-rp-tab="${value}" aria-pressed="${value === "all"}">${label}</button>`).join("")}
				</div>
				<button type="button" class="tjy-rp-btn tjy-rp-native-toggle">查看单据列表</button>
			</div>
			<div class="tjy-rp-business">
				<div class="tjy-rp-search">
					<label>查找申请 <input type="search" aria-label="查找采购申请" placeholder="名称、单号或园所"></label>
					<label>需用日期 <input type="date" aria-label="按需用日期查"></label>
				</div>
				<div class="tjy-rp-grid-wrap">
					<table class="tjy-rp-table"><thead><tr><th>采购申请</th><th>采购进度</th><th>下一步</th><th>园所</th><th>需用日期</th></tr></thead>
						<tbody></tbody></table>
				</div>
				<footer class="tjy-rp-footer"><span role="status"></span><div>
					<button class="tjy-rp-btn" type="button" data-rp-page="-1">上一页</button>
					<button class="tjy-rp-btn" type="button" data-rp-page="1">下一页</button>
				</div></footer>
			</div>`;
		const before = main.querySelector(":scope > .list-page-form") || native.$result?.[0];
		if (before?.parentElement === main) before.before(panel);
		else main.append(panel);
		const state = {main, panel, page: 1, tab: "all", epoch: 0, native: false, timer: null};

		panel.querySelector(".tjy-rp-native-toggle").onclick = event => {
			state.native = !state.native;
			main.classList.toggle("tjy-rp-list-active", !state.native);
			panel.classList.toggle("tjy-rp-list-compact", state.native);
			event.currentTarget.textContent = state.native ? "返回采购进度" : "查看单据列表";
			if (!state.native) void refreshList(state);
		};
		for (const tab of panel.querySelectorAll("[data-rp-tab]")) tab.onclick = () => {
			state.tab = tab.dataset.rpTab;
			state.page = 1;
			for (const item of panel.querySelectorAll("[data-rp-tab]")) item.setAttribute("aria-pressed", String(item === tab));
			void refreshList(state);
		};
		for (const button of panel.querySelectorAll("[data-rp-page]")) button.onclick = () => {
			state.page += Number(button.dataset.rpPage);
			void refreshList(state);
		};
		for (const input of panel.querySelectorAll(".tjy-rp-search input")) input.oninput = () => {
			clearTimeout(state.timer);
			state.timer = setTimeout(() => {state.page = 1; void refreshList(state);}, 250);
		};
		main.classList.add("tjy-rp-list-active");
		native.$result?.[0]?.classList.add("tjy-rp-native-results");
		if (native.$paging_area?.[0]) native.$paging_area[0].classList.add("tjy-rp-native-results");
		return state;
	}

	async function refreshList(state) {
		const {panel} = state, seq = ++state.epoch;
		const body = panel.querySelector("tbody");
		const report = panel.querySelector('[role="status"]');
		const args = {tab: state.tab, page: state.page,
			search: panel.querySelector('input[type="search"]').value,
			due_date: panel.querySelector('input[type="date"]').value || undefined};
		const buttons = [...panel.querySelectorAll("[data-rp-page]")];
		buttons.forEach(button => button.disabled = true);
		report.textContent = "正在读取采购进度…";
		try {
			const data = await api("listing", args);
			if (!mealRequest("List") || !panel.isConnected || seq !== state.epoch) return;
			state.page = data.page;
			for (const key of ["mine", "active", "done"]) keepNumber(panel, key, data.counts[key] || 0);
			body.innerHTML = data.rows.map((row, index) => `<tr data-rp-index="${index}">
				<td><a class="tjy-rp-title" href="${txt(requestLink(row.name))}">${txt(nameOf(row))}</a>
					<small>${txt(row.name)} · 申请于 ${txt(fmtDate(row.transaction_date))}</small></td>
				<td>${stage(row)}<small>${row.group === "done" ? row.total_rows + " 行已下单" :
					row.group === "closed" ? row.total_rows + " 行申请" : row.pending_rows + " / " + row.total_rows + " 行待下单"}</small></td>
				<td>${action(row)}${row.action && row.role ? `<small>${txt(row.role)}</small>` : ""}</td>
				<td>${txt(row.company)}</td><td>${txt(fmtDate(row.schedule_date))}</td>
			</tr>`).join("") || '<tr><td colspan="5" class="tjy-rp-empty">没有符合当前条件的采购申请。</td></tr>';
			for (const tr of body.querySelectorAll("[data-rp-index]")) bindAction(tr, data.rows[tr.dataset.rpIndex]);
			report.textContent = "第 " + data.page + " / " + data.pages + " 页";
			buttons[0].disabled = data.page <= 1;
			buttons[1].disabled = data.page >= data.pages;
		} catch {
			if (seq === state.epoch) report.textContent = "采购进度暂未加载，请刷新重试。";
		}
	}

	async function list(native) {
		await style();
		if (!mealRequest("List") || !native.page.main?.[0]) return;
		let state = lists.get(native);
		if (!state?.panel.isConnected) {
			state = createList(native);
			lists.set(native, state);
		}
		if (!state.native) await refreshList(state);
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
				${action(row, true)}
			</div>
			${refs.length ? `<nav class="tjy-rp-links" aria-label="关联单据">${refs.map(([label,link]) => `<a href="${txt(link)}">${label}</a>`).join("")}</nav>` : ""}`;
		bindAction(card, row, frm);
	}

	function clear(view) {
		if (mealRequest(view)) return;
		const cls = view === "List" ? "tjy-rp-list" : "tjy-rp-detail";
		for (const panel of document.querySelectorAll("." + cls)) {
			if (view === "Form") {
				removeDetail(panel);
			} else {
				panel.parentElement?.classList.remove(cls + "-active");
				panel.remove();
			}
		}
	}

	frappe.router.on("change", () => { clear("List"); clear("Form"); });
	frappe.tjyRequestProgress = {list, form};
})();
