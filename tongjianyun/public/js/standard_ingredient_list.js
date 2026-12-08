(() => {
	const layout = "标准食材档案";
	const policyField = "custom_meal_procurement_policy";
	const endpoint = "tongjianyun.standard_ingredient_list.";
	const api = "/api/method/" + endpoint;
	const integer = new Intl.NumberFormat("zh-CN");
	const unitNames = {kg:"千克", g:"克", l:"升", ml:"毫升"};
	const displayUnit = unit => unit ? unitNames[unit.toLowerCase()] || unit : "—";
	const fieldLabels = {status:"全部状态", group:"食材分类", uom:"计量单位", policy:"采购方式"};
	const labels = {enable:"启用", disable:"停用", policy:"修改采购方式", delete:"删除"};

	async function call(method, args, type = "POST") {
		const response = await frappe.call({method:endpoint + method, args, type});
		if (response.exc || response.message == null) throw new Error("操作未完成");
		return response.message;
	}

	const element = (parent, tag, css, text = "") => $("<" + tag + ">", {class:css}).text(text).appendTo(parent);
	const icon = (parent, name) => $("<span>", {class:"tjy-il-icon", "aria-hidden":"true"})
		.html(frappe.utils.icon(name, "sm")).appendTo(parent);
	function button(parent, label, callback, css = "", symbol) {
		const control = $("<button>", {type:"button", class:"tjy-il-button " + css}).appendTo(parent);
		if (symbol) icon(control, symbol);
		element(control, "span", "", label);
		return control.on("click", callback);
	}
	function link(parent, row, label, css, symbol) {
		const href = frappe.utils.get_form_link("Item", row.name, false, null, {layout});
		const control = $("<a>", {href, class:css}).appendTo(parent);
		if (symbol) icon(control, symbol);
		element(control, "span", "", label);
		return control.on("click", function (event) {
			if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
			event.preventDefault();
			frappe.set_route(this.pathname + this.search);
		});
	}
	function option(control, label, value) {
		$("<option>", {value}).text(label).appendTo(control);
	}
	function resultDialog(title, rows) {
		const errors = rows.filter(row => row.status === "failed");
		const skipped = rows.filter(row => row.status === "skipped");
		const dialog = new frappe.ui.Dialog({title, fields:[{fieldname:"content",fieldtype:"HTML"}],
			primary_action_label:"完成", primary_action:() => dialog.hide()});
		const body = dialog.fields_dict.content.$wrapper;
		element(body, "strong", "", "成功 " + (rows.length - errors.length - skipped.length)
			+ " 项 · 跳过 " + skipped.length + " 项 · 失败 " + errors.length + " 项");
		const details = element(body, "div", "tjy-il-result-details");
		for (const row of [...errors, ...skipped]) {
			element(details, "p", "", row.label + " · " + row.reason);
		}
		dialog.show();
	}

	function importDialog(refresh) {
		let loading = false;
		const dialog = new frappe.ui.Dialog({title:"导入标准食材", fields:[{fieldname:"upload",fieldtype:"HTML"}]});
		const body = dialog.fields_dict.upload.$wrapper;
		element(body, "p", "", "填写 CSV 模板后上传。每次可导入 100 条，已有同名标准食材会跳过。");
		$("<a>", {href:api + "import_template"}).text("下载 CSV 模板").appendTo(body);
		const file = $("<input>", {type:"file", accept:".csv,text/csv", class:"form-control mt-3",
			"aria-label":"选择标准食材 CSV 文件"}).appendTo(body);
		dialog.set_primary_action("导入食材", async () => {
			const csv = file[0].files[0];
			if (!csv || loading) return;
			if (csv.size > 512_000) {
				frappe.msgprint("CSV 文件过大，请分批导入。");
				return;
			}
			loading = true;
			dialog.get_primary_btn().prop("disabled", true);
			try {
				const rows = await call("import_csv", {content:await csv.text()});
				dialog.hide();
				resultDialog("导入标准食材结果", rows);
				await refresh();
			} finally {
				loading = false;
				dialog.get_primary_btn().prop("disabled", !file[0].files.length);
			}
		});
		file.on("change", () => dialog.get_primary_btn().prop("disabled", loading || !file[0].files.length));
		dialog.get_primary_btn().prop("disabled", true);
		dialog.show();
	}

	function install(list) {
		if (!list.$frappe_list || !list.page.page_actions || list.view !== "List") return;
		const active = () => frappe.router.doctype_layout === layout;
		const original = list.refresh.bind(list);
		const root = element(list.$frappe_list, "section", "tjy-il").attr("aria-label", "标准食材库").hide();
		const actions = element(list.page.page_actions, "div", "tjy-il-page-actions").hide();
		const trail = [{label:"基础设置"}, {label:"标准食材库"}];
		let nativeTrail;
		const query = {};
		const selected = new Set();
		let info, start = 0, size = 20, request = 0, loading = false, busy = false;
		const hero = element(root, "header", "tjy-il-hero");
		const intro = element(hero, "div", "tjy-il-intro");
		element(intro, "div", "tjy-il-art").attr("aria-hidden", "true");
		const heading = element(intro, "div", "tjy-il-intro-copy");
		element(heading, "h2", "", "标准食材库");
		element(heading, "p", "", "维护食材名称、分类、计量单位和采购方式，供菜品配方与采购核算引用。");
		const stats = element(hero, "div", "tjy-il-stats");
		const metrics = [
			["total","食材总数","条","layers"], ["enabled","启用食材","条","circle-check"], ["groups","食材分类","个","layout-grid"],
		].map(([key, title, unit, symbol]) => {
			const card = element(stats, "div", "tjy-il-stat is-" + key);
			icon(card, symbol);
			const content = element(card, "div", "");
			element(content, "span", "tjy-il-metric-label", title);
			const line = element(content, "div", "");
			const value = element(line, "strong", "", "—");
			element(line, "small", "", unit);
			return [key, value];
		});

		const filters = element(root, "div", "tjy-il-filters");
		const searchForm = element(filters, "form", "tjy-il-search").attr("role", "search");
		const searchField = element(searchForm, "label", "tjy-il-search-field");
		icon(searchField, "search");
		const search = $("<input>", {type:"search", maxlength:120, "aria-label":"搜索食材名称或别名",
			placeholder:"搜索食材名称（如：猪肉、面粉、鸡蛋）"}).appendTo(searchField);
		button(searchForm, "搜索", null, "is-primary").attr("type", "submit");
		searchForm.on("submit", event => { event.preventDefault(); runSearch(); });
		search.on("search", () => { if (!search.val()) runSearch(); });
		const faceting = element(filters, "div", "tjy-il-facets");
		const selects = Object.entries(fieldLabels).map(([key, label]) => {
			const select = $("<select>", {class:"tjy-il-select", "aria-label":label}).appendTo(faceting);
			option(select, label, "");
			select.on("change", () => { query[key] = select.val(); restart(); });
			return [key, select];
		});
		button(faceting, "重置筛选", () => {
			for (const key of Object.keys(query)) delete query[key];
			search.val("");
			for (const [, control] of selects) control.val("");
			restart();
		}, "tjy-il-reset", "rotate-ccw");

		const panel = element(root, "div", "tjy-il-panel");
		const bulk = element(panel, "div", "tjy-il-bulk");
		const batchSelect = check(bulk, "选择本页食材");
		const selectionLabel = element(bulk, "strong", "", "已选 0 项").attr("aria-live", "polite");
		const bulkButtons = [
			["enable","批量启用","is-primary","check"], ["disable","批量停用","","circle-pause"],
			["policy","修改采购方式","","repeat"], ["delete","删除","is-danger","trash-2"],
		].map(([operation, label, css, symbol]) =>
			[operation, button(bulk, label, () => changeItems(operation, [...selected]), css, symbol)]);
		const scroll = element(panel, "div", "tjy-il-scroll");
		const table = element(scroll, "table", "tjy-il-table").attr("aria-label", "标准食材列表");
		const columns = element(element(table, "thead", ""), "tr", "");
		const tableSelect = check(element(columns, "th", "tjy-il-select-cell"), "全选本页食材");
		for (const label of ["食材名称","食材分类","计量单位","采购方式","状态","最近更新","操作"]) {
			element(columns, "th", "", label).attr("scope", "col");
		}
		const body = element(table, "tbody", "");
		const paging = element(panel, "footer", "tjy-il-paging");
		const total = element(paging, "span", "");
		const navigation = element(paging, "nav", "tjy-il-navigation").attr("aria-label", "标准食材分页");

		function check(parent, label) {
			return $("<input>", {type:"checkbox", "aria-label":label}).appendTo(parent);
		}
		for (const head of [batchSelect, tableSelect]) {
			head.on("change", function () {
				selected.clear();
				if (this.checked) for (const row of info.rows) selected.add(row.name);
				paintSelection();
			});
		}
		function runSearch() {
			query.search = String(search.val() || "").trim();
			restart();
		}
		function restart() {
			start = 0;
			refresh();
		}
		function paintSelection() {
			const count = selected.size;
			selectionLabel.text("已选 " + integer.format(count) + " 项");
			for (const head of [batchSelect, tableSelect]) {
				head.prop("checked", Boolean(count && count === info?.rows.length))
					.prop("indeterminate", Boolean(count && count < info?.rows.length))
					.prop("disabled", !info?.rows.length || busy || loading);
			}
			for (const [action, control] of bulkButtons) {
				control.toggle(Boolean(info?.rights[action === "delete" ? "delete" : "write"]))
					.prop("disabled", !count || busy || loading);
			}
			body.find("[data-ingredient]").each(function () {
				const checked = selected.has(this.dataset.ingredient);
				$(this).toggleClass("is-selected", checked).find("input")
					.prop("checked", checked).prop("disabled", busy || loading);
			});
		}
		function paintPage() {
			const {page_size: pageSize, total: count} = info;
			total.text("共 " + integer.format(count) + " 条记录");
			navigation.empty();
			const sizes = $("<select>", {class:"tjy-il-select", "aria-label":"每页记录数"}).appendTo(navigation);
			for (const value of [20, 50, 100]) option(sizes, "每页 " + value + " 条", value);
			sizes.val(pageSize).on("change", () => { size = Number(sizes.val()); restart(); });
			const index = Math.floor(info.start / pageSize) + 1;
			const end = Math.max(1, Math.ceil(count / pageSize));
			const jump = page => { start = (page - 1) * pageSize; refresh(); };
			const chevron = (label, target, symbol, disabled) =>
				button(navigation, "", () => jump(target), "tjy-il-page-number", symbol)
					.attr("aria-label", label).prop("disabled", disabled);
			chevron("上一页", index - 1, "chevron-left", index <= 1);
			let previous = 0;
			for (const page of [...new Set([1, index - 2, index - 1, index, index + 1, index + 2, end])]
				.filter(n => n >= 1 && n <= end).sort((a,b) => a-b)) {
				if (previous && page > previous + 1) element(navigation, "span", "", "…");
				const control = button(navigation, page, () => jump(page), "tjy-il-page-number");
				if (page === index) control.addClass("is-primary").attr("aria-current", "page");
				previous = page;
			}
			chevron("下一页", index + 1, "chevron-right", index >= end);
		}
		function paintRow(row) {
			const tr = element(body, "tr", "").attr("data-ingredient", row.name);
			check(element(tr, "td", "tjy-il-select-cell"), "选择 " + (row.item_name || row.name)).on("change", function () {
				if (this.checked) selected.add(row.name); else selected.delete(row.name);
				paintSelection();
			});
			const name = element(element(tr, "td", ""), "div", "tjy-il-name");
			const thumb = element(name, "div", "tjy-il-thumb").attr("aria-hidden", "true");
			icon(thumb, "package");
			if (/^\/(?:files|private\/files|assets)\/[^/]/.test(row.image || "")) {
				$("<img>", {src:row.image, loading:"lazy", alt:""}).on("error", function () { this.remove(); }).appendTo(thumb);
			}
			link(name, row, row.item_name || row.name, "tjy-il-name-link");
			const colors = info.options.group;
			const color = Math.max(0, colors.indexOf(row.item_group)) % 6;
			element(element(tr, "td", ""), "span", "tjy-il-chip category-" + color, row.item_group || "—");
			element(tr, "td", "", displayUnit(row.stock_uom));
			element(element(tr, "td", ""), "span", "tjy-il-chip", row[policyField] || "—");
			element(element(tr, "td", ""), "span", "tjy-il-chip tjy-il-status" + (row.disabled ? " is-disabled" : ""),
				row.disabled ? "停用" : "启用");
			const updated = element(tr, "td", "tjy-il-updated");
			element(updated, "time", "", row.modified ? String(row.modified).slice(0,16) : "—");
			if (row.modified_by_name) element(updated, "span", "", row.modified_by_name);
			const rowActions = element(element(tr, "td", ""), "div", "tjy-il-row-actions");
			link(rowActions, row, info.rights.write ? "编辑" : "查看", "tjy-il-edit", info.rights.write ? "pencil" : "eye");
			if (!info.rights.write && !info.rights.delete) return;
			const menuId = "tjy-il-more-" + tr.index();
			button(rowActions, "⋯", null, "tjy-il-more")
				.attr({"aria-label":"更多食材操作", popovertarget:menuId});
			const menu = element(rowActions, "div", "tjy-il-row-menu").attr({id:menuId, popover:"auto"});
			const choices = info.rights.write ? [row.disabled ? "enable" : "disable", "policy"] : [];
			if (info.rights.delete) choices.push("delete");
			for (const action of choices) {
				button(menu, labels[action], () => { menu[0].hidePopover(); changeItems(action, [row.name]); },
					action === "delete" ? "is-danger" : "");
			}
		}
		function showState(message, retry = false) {
			const state = element(element(body.empty(), "tr", ""), "td", "tjy-il-empty", message).attr("colspan", 8);
			if (retry) button(state, "重试", refresh);
		}
		const add = button(actions, "新建标准食材", () => list.make_new_doc(), "is-primary", "plus");
		const exportBtn = button(actions, "导出", () => {
			window.location.href = api + "export_csv?" + new URLSearchParams({filters:JSON.stringify(query)});
		}, "", "download").prependTo(actions);
		const importBtn = button(actions, "导入", () => importDialog(refresh), "", "upload").prependTo(actions);
		actions.children().hide();

		function changeItems(action, names) {
			if (busy || loading || !names.length) return;
			const apply = async (policy = "") => {
				if (busy) return;
				busy = true;
				paintSelection();
				try {
					const rows = await call("apply", {action, names:JSON.stringify(names), policy});
					resultDialog(labels[action] + "食材结果", rows);
					await refresh();
				} finally {
					busy = false;
					paintSelection();
				}
			};
			if (action === "policy") {
				const dialog = new frappe.ui.Dialog({title:"修改采购方式", fields:[{
					fieldname:"policy", label:"采购方式（" + names.length + " 项）", fieldtype:"Select",
					options:["", ...info.policies].join("\n"), reqd:1,
				}], primary_action_label:"保存采购方式", primary_action({policy}) { dialog.hide(); return apply(policy); }});
				dialog.show();
			} else {
				const hint = action === "delete" ? "关联业务单据的食材会保留。" : "";
				frappe.confirm("确认" + labels[action] + "所选的 " + names.length + " 条食材？" + hint, () => apply());
			}
		}
		async function refresh() {
			const own = ++request;
			loading = true;
			selected.clear();
			root.attr("aria-busy", "true");
			paintSelection();
			if (!info) showState("正在读取标准食材…");
			try {
				const data = await call("page", {filters:JSON.stringify(query), start, page_size:size}, "GET");
				if (own !== request || !active()) return;
				info = data;
				start = info.start;
				for (const [key, value] of metrics) value.text(integer.format(data.stats[key]));
				for (const [key, select] of selects) {
					select.empty();
					option(select, fieldLabels[key], "");
					if (key === "status") {
						option(select, "启用", "enabled");
						option(select, "停用", "disabled");
					} else {
						const values = new Set(data.options[key]);
						if (query[key]) values.add(query[key]);
						for (const value of values) option(select, key === "uom" ? displayUnit(value) : value, value);
					}
					select.val(query[key] || "");
				}
				add.toggle(data.rights.create);
				importBtn.toggle(data.rights.create && data.rights.import);
				exportBtn.toggle(data.rights.export);
				body.empty();
				for (const row of data.rows) paintRow(row);
				if (!data.rows.length) showState("没有符合条件的标准食材。");
				paging.show();
				paintPage();
			} catch {
				if (own !== request || !active()) return;
				info = null;
				showState("标准食材读取失败，请重试。", true);
				paging.hide();
			} finally {
				if (own === request) {
					loading = false;
					root.attr("aria-busy", "false");
					paintSelection();
				}
			}
		}

		list.refresh = (...args) => {
			const enabled = active();
			root.toggle(enabled);
			actions.toggle(enabled);
			list.page.page_actions.toggleClass("tjy-il-page-active", enabled);
			list.page.page_form?.toggleClass("tjy-il-native-search", enabled);
			list.$frappe_list.toggleClass("tjy-il-active", enabled);
			if (!enabled) {
				if (list.page.get_breadcrumbs() === trail) list.page.set_breadcrumbs(nativeTrail);
				request++;
				return original(...args);
			}
			if (list.page.get_breadcrumbs() !== trail) {
				nativeTrail = list.page.get_breadcrumbs();
				list.page.set_breadcrumbs(trail);
			}
			if (!document.getElementById("tjy-il-style")) {
				$("<link>", {id:"tjy-il-style", rel:"stylesheet",
					href:"/assets/tongjianyun/css/standard_ingredient_list.css?v=20261208.2"}).appendTo(document.head);
			}
			return refresh();
		};
	}

	const settings = (frappe.listview_settings.Item ??= {});
	const onload = settings.onload;
	settings.onload = function (list) {
		onload?.call(this, list);
		install(list);
	};
})();
