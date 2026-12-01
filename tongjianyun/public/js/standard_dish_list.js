(() => {
	const dishLayout = "标准菜品档案";
	const ingredientLayout = "标准食材档案";
	const mealLayouts = new Set([dishLayout, ingredientLayout]);
	const settings = (frappe.listview_settings.Item ??= {});
	const onload = settings.onload;
	settings.onload = function (list) {
		onload?.call(this, list);
		const getFormLink = list.get_form_link.bind(list);
		list.get_form_link = function (doc) {
			const layout = frappe.router.doctype_layout;
			if (mealLayouts.has(layout)) {
				return frappe.utils.get_form_link("Item", doc.name, false, null, { layout });
			}
			return getFormLink(doc);
		};
		// The native row handler only forwards the pathname, dropping the layout query.
		list.$result[0].addEventListener("click", (event) => {
			if (!mealLayouts.has(frappe.router.doctype_layout) || event.ctrlKey || event.metaKey) return;
			if (event.target.closest(
				"a, button, input, [data-toggle='dropdown'], .filterable, .select-like, .file-select, .list-row-like"
			)) return;
			const row = event.target.closest(".list-row, .image-view-header, .file-header");
			const link = row?.querySelector(".list-subject a");
			if (!link) return;
			event.preventDefault();
			event.stopPropagation();
			frappe.set_route(link.pathname + link.search);
		}, true);
		const makeNew = list.make_new_doc.bind(list);
		list.make_new_doc = async function () {
			const layout = frappe.router.doctype_layout;
			if (layout === ingredientLayout) {
				return frappe.model.with_doctype("Item", () => {
					const doc = frappe.model.get_new_doc("Item", null, null, true);
					doc.custom_tjy_standard_ingredient = 1;
					frappe.route_options = { layout };
					return frappe.set_route("Form", "Item", doc.name);
				});
			}
			if (layout !== dishLayout) return makeNew();
			const { message: options } = await frappe.call({
				method: "tongjianyun.dish_library.dish_options",
				type: "GET",
			});
			return frappe.model.with_doctype("Item", () => {
				const doc = frappe.model.get_new_doc("Item", null, null, true);
				doc.custom_tjy_standard_dish = 1;
				doc.item_code = options.item_code;
				doc.is_purchase_item = 0;
				doc.disabled = 0;
				if (options.default_unit) doc.stock_uom = options.default_unit;
				if (options.default_item_group) doc.item_group = options.default_item_group;
				frappe.route_options = { layout };
				return frappe.set_route("Form", "Item", doc.name);
			});
		};
	};
})();

(() => {
	const layout = "标准菜品档案";
	const escape = (text) => frappe.utils.escape_html(String(text ?? ""));
	const filters = [
		["all", "全部"], ["ready", "可送审"], ["pending", "待审核"], ["published", "已发布"], ["missing", "未建配方"],
	];
	const visibleIn = (row, key) => {
		if (key === "ready") return row.versions.some((v) => v.ready);
		if (key === "missing") return !row.versions.length && !row.history;
		if (key === "all") return true;
		return row.versions.some((v) => v.state === (key === "pending" ? "待审核" : "已发布"));
	};
	const recipeLink = (v) => frappe.utils.get_form_link("BOM", v.name, false, null, { layout: "标准菜品" });
	const dishLink = (row) => frappe.utils.get_form_link("Item", row.name, false, null, { layout });
	const rpc = async (method, args) => (await frappe.call({
		method: "tongjianyun.dish_review." + method, args, type: "POST",
	})).message;

	function badges(row) {
		if (!row.versions.length) return '<span class="indicator-pill gray">' + (row.history ? "无在用配方" : "未建配方") + "</span>";
		return [["已发布", "green"], ["待审核", "blue"], ["草稿", "orange"]].flatMap(([state, color]) => {
			const count = row.versions.filter((v) => v.state === state).length;
			const label = state === "草稿" && visibleIn(row, "published") ? "新版草稿" : state;
			return count ? ['<span class="indicator-pill ' + color + '">' + label + (count > 1 ? " ×" + count : "") + "</span>"] : [];
		}).join(" ");
	}

	function preview(rows, company, refresh) {
		const dialog = new frappe.ui.Dialog({ title: "批量提交配方审核", size: "large",
			fields: [{ fieldname: "content", fieldtype: "HTML" }] });
		const $content = dialog.fields_dict.content.$wrapper;
		const byName = new Map();
		const selected = new Set();
		const groups = rows.map((row) => {
			const versions = row.versions.map((v) => {
				byName.set(v.name, { row, v });
				if (v.ready) selected.add(v.name);
				const check = '<input type="checkbox" aria-label="选择配方 ' + escape(v.name)
					+ '" data-version="' + escape(v.name) + '" ' + (v.ready ? "checked" : "disabled") + ">";
				return '<div class="d-flex flex-wrap align-items-center my-2">' + check
					+ '<a class="ml-2 mr-auto" target="_blank" rel="noopener" href="' + escape(recipeLink(v)) + '">' + escape(v.name) + '</a>'
					+ '<span class="text-muted ml-2">' + escape(v.age || "年龄未填") + ' · ' + escape(v.reason || v.state) + "</span></div>";
			}).join("");
			return '<details class="border-bottom py-2" ' + (rows.length === 1 ? "open" : "") + '><summary>'
				+ '<strong>' + escape(row.label) + '</strong> <span class="text-muted ml-2">'
				+ (row.versions.length ? row.versions.filter((v) => v.ready).length + " 份可送审" : row.history ? "无在用配方" : "未建配方")
				+ '</span></summary>' + (versions || '<a target="_blank" rel="noopener" href="' + escape(dishLink(row)) + '">打开菜品档案</a>') + "</details>";
		});
		$content.html('<div class="text-muted mb-2"></div><strong data-selection aria-live="polite"></strong>'
			+ '<div class="mt-2" style="max-height:52vh;overflow:auto">' + groups.join("") + "</div>");
		$content.children().first().text(company + " · 展开菜品可核对或取消单份配方");
		const update = () => {
			const dishes = new Set(Array.from(selected, (name) => byName.get(name).row.name));
			$content.find("[data-selection]").text("已选 " + dishes.size + " 道菜 · " + selected.size + " 份配方");
			dialog.get_primary_btn().prop("disabled", !selected.size);
		};
		$content.on("change", "[data-version]", function () {
			if (this.checked) selected.add(this.dataset.version); else selected.delete(this.dataset.version);
			update();
		});
		let sending = false;
		dialog.set_primary_action("确认提交审核", async () => {
			if (sending || !selected.size) return;
			sending = true;
			const choices = Array.from(selected, (name) => {
				const { row, v } = byName.get(name);
				return { name, dish: row.name, modified: v.modified };
			});
			dialog.get_primary_btn().prop("disabled", true);
			$content.find("input").prop("disabled", true);
			const results = [];
			for (let i = 0; i < choices.length; i += 20) {
				dialog.get_primary_btn().text("正在送审 " + i + " / " + choices.length);
				try {
					results.push(...await rpc("submit_batch", { company, choices: choices.slice(i, i + 20) }));
				} catch {
					results.push(...choices.slice(i).map(({ name }) => ({ name, status: "failed",
						reason: "未确认送审结果，请刷新列表核对后重试" })));
					break;
				}
			}
			const ok = results.filter((r) => r.status === "submitted").length;
			const skipped = results.filter((r) => r.status === "skipped").length;
			dialog.set_title("配方送审结果");
			$content.empty().append($("<strong>").text("已送审 " + ok + " 份 · 已跳过 " + skipped
				+ " 份 · 需处理 " + (results.length - ok - skipped) + " 份"));
			for (const r of results.filter((r) => r.status !== "submitted")) {
				const { row, v } = byName.get(r.name);
				const $line = $("<div>", {class: "border-bottom py-2"}).appendTo($content);
				$("<a>", {href: recipeLink(v), target: "_blank", rel: "noopener"}).text(row.label + " · " + r.name).appendTo($line);
				$("<div>", {class: "text-muted"}).text(r.reason).appendTo($line);
			}
			dialog.set_primary_action("完成", () => dialog.hide());
			dialog.get_primary_btn().prop("disabled", false);
			await refresh();
		});
		if (selected.size) {
			dialog.show();
			update();
		} else {
			dialog.set_title("查看配方状态");
			dialog.set_primary_action("关闭", () => dialog.hide());
			$content.children().first().text(company);
			$content.find("[data-selection]").text("所选菜品没有可送审的配方");
			dialog.show();
		}
	}

	async function matchingNames(list, nativeFilters) {
		const extra = nativeFilters.filter((f) => !(f[0] === "Item" && f[1] === "custom_tjy_standard_dish"
			&& f[2] === "=" && Number(f[3]) === 1));
		if (!extra.length) return null;
		const names = new Set();
		const args = { ...list.get_args(), filters: [...extra, ["Item", "custom_tjy_standard_dish", "=", 1]],
			fields: ["name"], order_by: "`tabItem`.`name` asc", with_comment_count: 0, page_length: 500 };
		for (let start = 0; ; start += args.page_length) {
			const { message } = await frappe.call({ method: list.method, type: "QUERY", args: { ...args, start } });
			const page = message?.values || [];
			for (const [name] of page) names.add(name);
			if (page.length < args.page_length) return names;
		}
	}

	function install(list) {
		if (!list.get_left_html || !list.$frappe_list || list.view !== "List") return;
		const isDish = () => frappe.router.doctype_layout === layout && frappe.model.can_read("BOM");
		let company = "", filter = "all", request = 0, previousScope = "";
		let records = new Map(), filtered = [], available = false;
		const $bar = $('<section class="tjy-review-bar border rounded p-3 mb-3" aria-label="配方审核"></section>').hide().prependTo(list.$frappe_list);
		const $head = $('<div class="d-flex flex-wrap align-items-center mb-2"></div>').appendTo($bar);
		$("<strong>", {class:"mr-3"}).text("配方审核").appendTo($head);
		const $org = $("<select>", {class:"form-control input-sm w-auto mr-auto", "aria-label":"配方所属园所"}).appendTo($head);
		const $all = $("<button>", {type:"button",class:"btn btn-default btn-sm mr-2"}).text("选择全部筛选结果").appendTo($head);
		const $send = $("<button>", {type:"button",class:"btn btn-primary btn-sm"}).text("批量提交审核").appendTo($head);
		const mayReview = frappe.session.user === "Administrator" || ["标准配方审核员", "膳食管理员",
			"Manufacturing Manager", "System Manager"].some((role) => frappe.user_roles.includes(role));
		const review = (rows) => {
			frappe.tjy_recipe_review_selection = { company, names: rows.flatMap((r) =>
				r.versions.filter((v) => v.state === "待审核").map((v) => v.name)) };
			return frappe.set_route("dish-recipe-review");
		};
		const $chips = $('<div class="d-flex flex-wrap align-items-center"></div>').appendTo($bar);
		const reload = () => { list.start = 0; list.last_args = null; return list.refresh(true); };
		const reset = () => { list.clear_checked_items(); return reload(); };
		$org.on("change", () => { company = $org.val(); return reset(); });
		const open = (rows) => {
			if (filter === "pending" && mayReview) return review(rows);
			if (!rows.length) return frappe.msgprint("请先勾选菜品，或点击「选择全部筛选结果」。");
			preview(rows, company, reset);
		};
		$send.on("click", () => {
			const ids = new Set(list.get_checked_items(true));
			open(filtered.filter((r) => ids.has(r.name)));
		});
		$all.on("click", () => open(filtered));
		$chips.on("click", "[data-filter]", function () { filter = this.dataset.filter; return reset(); });
		list.$result.on("click", "[data-review-dish]", function (event) {
			event.stopPropagation();
			const row = records.get(this.dataset.reviewDish);
			if (row && mayReview && visibleIn(row, "pending") && (filter === "pending" || !visibleIn(row, "ready"))) review([row]);
			else if (row) open([row]);
		});
		const nativeFilters = list.get_filters_for_args.bind(list);
		const nativeSearch = list.get_search_params.bind(list);
		let buildingUrl = false;
		// Recipe status belongs to the selected company. Keep its derived item IDs out of URLs.
		list.get_search_params = () => {
			if (!isDish()) return nativeSearch();
			buildingUrl = true;
			try {
				const params = nativeSearch();
				params.set("layout", layout);
				return params;
			} finally {
				buildingUrl = false;
			}
		};
		list.get_filters_for_args = () => {
			const base = nativeFilters();
			if (!isDish() || buildingUrl) return base;
			const out = [...base];
			if (!out.some((f) => f[0] === "Item" && f[1] === "custom_tjy_standard_dish" && f[2] === "=" && Number(f[3]) === 1))
				out.push(["Item", "custom_tjy_standard_dish", "=", 1]);
			if (filter !== "all") out.push(["Item", "name", "in", filtered.map((r) => r.name)]);
			return out;
		};
		const nativeHeader = list.get_header_html_skeleton.bind(list);
		list.get_header_html_skeleton = (left, right) => nativeHeader(left + (isDish()
			? '<div class="list-row-col hidden-xs">默认适用年龄</div><div class="list-row-col">配方状态</div>' : ""), right);
		const nativeLeft = list.get_left_html.bind(list);
		list.get_left_html = (doc) => {
			const cells = nativeLeft(doc);
			if (!isDish()) return cells;
			const row = records.get(doc.name);
			let status = "—";
			if (row) {
				const action = mayReview && visibleIn(row, "pending") && (filter === "pending" || !visibleIn(row, "ready"))
					? "审核" : row.versions.some((v) => v.ready) ? "送审" : "查看";
				status = row.versions.length ? '<button type="button" class="btn btn-reset text-left" data-review-dish="'
					+ escape(row.name) + '" title="' + action + '">' + badges(row) + '<small class="ml-1">' + action + '</small></button>'
					: '<a href="' + escape(dishLink(row)) + '" title="打开菜品档案">' + badges(row) + '<small class="ml-1">打开</small></a>';
			}
			return cells + '<div class="list-row-col hidden-xs">' + escape(row?.age || "—") + '</div><div class="list-row-col ellipsis">' + status + "</div>";
		};
		const nativeRefresh = list.refresh.bind(list);
		list.refresh = async (...args) => {
			const id = ++request;
			if (!isDish()) {
				$bar.hide();
				previousScope = ""; filter = "all"; records.clear(); filtered = [];
				return nativeRefresh(...args);
			}
			$bar.show();
			$send.add($all).add($chips.find("button")).prop("disabled", true);
			const base = nativeFilters();
			try {
				const [data, names] = await Promise.all([rpc("catalog", { company: company || null }), matchingNames(list, base)]);
				if (id !== request || !isDish()) return;
				company = data.company || "";
				$org.empty();
				if (!company) $("<option>", {value:""}).text("选择园所").appendTo($org);
				for (const name of data.companies) $("<option>", {value:name}).text(name).appendTo($org);
				$org.val(company);
				const rows = data.dishes.filter((r) => !names || names.has(r.name));
				const scope = JSON.stringify([company, filter, base]);
				if (previousScope && scope !== previousScope) list.clear_checked_items();
				previousScope = scope;
				records = new Map(rows.map((r) => [r.name, r]));
				filtered = rows.filter((r) => visibleIn(r, filter));
				$chips.empty();
				for (const [key, label] of filters) {
					const matching = rows.filter((r) => visibleIn(r, key));
					const drafts = key === "ready" ? " · " + matching.reduce((n,r) => n + r.versions.filter((v) => v.ready).length, 0) + " 份草稿" : "";
					$("<button>", { type:"button", class:"btn btn-xs mr-2 mb-1 " + (key === filter ? "btn-dark" : "btn-default"),
						"data-filter":key, "aria-pressed":key === filter }).text(label + " " + matching.length + " 道" + drafts).appendTo($chips);
				}
				available = !!company && filtered.length > 0;
			} catch {
				if (id !== request || !isDish()) return;
				available = false; records.clear(); filtered = [];
				$chips.empty().append($("<span>", {class:"text-muted"}).text("配方状态加载失败，请刷新重试。"));
			}
			const pending = filter === "pending";
			$send.text(pending ? "批量审核发布" : "批量提交审核").toggle(!pending || mayReview);
			$all.toggle(!pending || mayReview);
			$send.add($all).prop("disabled", !available);
			return nativeRefresh(...args);
		};
	}

	const settings = (frappe.listview_settings.Item ??= {});
	const onload = settings.onload;
	settings.onload = function (list) {
		onload?.call(this, list);
		install(list);
	};
})();
