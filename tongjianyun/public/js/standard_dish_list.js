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
	const recipeLink = (v) => frappe.utils.get_form_link("BOM", v.name, false, null, { layout: "标准菜品" });
	const dishLink = (row) => frappe.utils.get_form_link("Item", row.name, false, null, { layout });
	const rpc = async (method, args) => (await frappe.call({
		method: "tongjianyun.dish_review." + method, args, type: "POST",
	})).message;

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

	function install(list) {
		if (!list.$frappe_list || list.view !== "List") return;
		const isDish = () => frappe.router.doctype_layout === layout;
		const call = async (method, args, type = "POST") => {
			const response = await frappe.call({method:"tongjianyun.standard_dish_workbench." + method, args, type});
			if (response.exc) throw new Error("操作未完成");
			return response.message;
		};
		const el = (parent, tag, cls, value) => $("<" + tag + ">", {class:cls}).text(value ?? "").appendTo(parent);
		const icon = (parent, name) => $("<span>", {class:"tjy-dish-icon", "aria-hidden":"true"}).html(frappe.utils.icon(name, "sm")).appendTo(parent);
		function button(parent, label, action, cls = "", symbol) {
			const $button = $("<button>", {type:"button", class:"tjy-dish-button " + cls}).appendTo(parent);
			if (symbol) icon($button, symbol);
			el($button, "span", "tjy-dish-button-text", label);
			return $button.on("click", action);
		}
		function link(parent, label, href, cls = "") {
			return $("<a>", {href, class:cls}).text(label).appendTo(parent).on("click", function (event) {
				if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
				event.preventDefault();
				frappe.set_route(this.pathname + this.search);
			});
		}
		const root = $("<section>", {class:"tjy-dish-workbench", "aria-label":"标准菜品库"}).hide().prependTo(list.$frappe_list);
		const crumbs = [{label:"基础设置"}, {label:"标准菜品库"}];
		let nativeCrumbs;
		const tools = el(list.page.page_actions,"div","tjy-dish-page-actions").hide();
		const number = new Intl.NumberFormat("zh-CN", {maximumFractionDigits:3});
		const format = value => value == null ? "—" : number.format(value);
		const dishArt = {主食:1, 荤菜:4, 素菜:5, 汤羹:2, 点心:10, 水果:8, 饮品:9};
		const query = {state:"all"};
		let data, request = 0, start = 0, size = 20, loading = false, busy = false, token, tokenCount;
		let cards = false;
		const view = button(tools,"卡片视图",() => {
			cards = !cards;
			view.find(".tjy-dish-button-text").text(cards ? "列表视图" : "卡片视图");
			view.attr("aria-pressed",String(cards));
			if (data) paintRows();
		},"","layout-grid").attr("aria-pressed","false");
		const importButton = button(tools,"导入",() => list.open_import_dialog(),"","upload").hide();
		const exportButton = button(tools,"导出",() => {
			window.location.href = "/api/method/tongjianyun.standard_dish_workbench.export_csv?"
				+ new URLSearchParams({filters:JSON.stringify(query)});
		},"","download").hide();
		const selected = new Set(), excluded = new Set();
		const hero = el(root, "header", "tjy-dish-hero");
		const intro = el(hero, "div", "tjy-dish-intro");
		el(intro,"span","tjy-dish-hero-art").attr("aria-hidden","true");
		const heading = el(intro, "div", "");
		const title = el(heading, "h2", "");
		el(title, "span", "", "标准菜品库");
		el(heading, "p", "", "维护菜品、标准配方、营养数据和适用餐次，供周食谱编排使用。");
		const numbers = el(hero, "div", "tjy-dish-metrics");
		const metrics = [["total","菜品总数","layers","道"], ["enabled","启用菜品","circle-check","道"],
			["categories","菜品分类","layout-grid","类"], ["pending","待审核配方","clipboard-list","份"]]
			.map(([key, label, symbol, unit]) => {
				const card = el(numbers, "div", "tjy-dish-metric is-" + key);
				icon(card, symbol);
				const text = el(card, "div", "");
				el(text, "small", "", label);
				const value = el(text, "strong", "", "—");
				el(text, "span", "", unit);
				return [key, value];
			});
		const filterCard = el(root, "section", "tjy-dish-filters");
		const top = el(filterCard, "div", "tjy-dish-filter-row");
		const searchBox = el(top, "div", "tjy-dish-search");
		icon(searchBox, "search");
		const search = $("<input>", {type:"search", maxlength:120, placeholder:"搜索菜品名称、食材名称（如：三鲜包、猪肉）",
			"aria-label":"搜索标准菜品或食材"}).appendTo(searchBox);
		search.on("input", frappe.utils.debounce(() => setFilters({search:search.val()}), 270)).on("keydown", event => {
			if (event.key === "Enter") { event.preventDefault(); setFilters({search:search.val()}); }
		});
		button(top, "搜索", () => setFilters({search:search.val()}), "tjy-dish-primary", "search");
		const primaryFilters = el(top, "div", "tjy-dish-primary-filters");
		button(top,"重置筛选",clearFilters,"","rotate-ccw");
		const toggle = button(top, "范围与排序", () => {
			const open = toggle.attr("aria-expanded") !== "true";
			toggle.attr("aria-expanded", String(open));
			advanced.toggle(open);
			bottom.toggle(open);
		}, "tjy-dish-filter-toggle", "list-filter").attr({"aria-expanded":"false", "aria-controls":"tjy-dish-filters-panel"});
		const advanced = el(filterCard, "div", "tjy-dish-advanced").attr("id","tjy-dish-filters-panel").hide();
		const bottom = el(filterCard, "div", "tjy-dish-filter-row tjy-dish-scoped").hide();
		const scope = el(bottom, "div", "tjy-dish-scope");
		el(scope, "strong", "", "园所 / 食堂");
		const org = $("<select>", {"aria-label":"园所"}).appendTo(scope).on("change", () => setFilters({company:org.val(),canteen:""}));
		const canteen = $("<select>", {"aria-label":"食堂"}).appendTo(scope).on("change", () => setFilters({canteen:canteen.val()}));
		const states = el(bottom, "div", "tjy-dish-status").attr("aria-label","配方状态筛选");
		const shortcuts = el(bottom, "div", "tjy-dish-filter-actions");
		const selectAll = button(shortcuts, "选择全部筛选结果", async () => {
			if (busy || loading || !data?.total) return;
			const id = request;
			selectAll.prop("disabled", true);
			try {
				const result = await call("select_all", {filters:JSON.stringify(query)});
				if (id !== request) return;
				reset();
				({token, count:tokenCount} = result);
				paintRows();
			} catch {
				if (id === request) frappe.show_alert({message:"选择失败，请重试。", indicator:"red"});
			} finally { if (id === request) selectAll.prop("disabled", !data?.total); }
		});
		const send = button(shortcuts, "批量提交审核", () => recipeAction(), "tjy-dish-primary", "send");
		const ageAction = button(shortcuts, "按年龄组办理", async () => {
			if (busy || loading || !data.company) return;
			busy = true;
			try {
				const company = data.company, canReview = data.can_review;
				const { dishes } = await rpc("catalog", {company});
				if (data.company !== company) return;
				const ages = new Set(dishes.flatMap(d => d.versions.filter(v => v.age && (v.ready ||
					(canReview && v.state === "待审核"))).map(v => v.age)));
				if (!ages.size) return frappe.msgprint("本园没有可办理的分龄配方，请核对送审权限、年龄组及配方状态。");
				const fields = [{fieldname:"age",fieldtype:"Select",label:"适用年龄",options:[...ages].sort(),reqd:1},
					{fieldname:"mode",fieldtype:"Select",label:"办理方式",options:canReview ? ["送审","审核发布"] : ["送审"],reqd:1}];
				frappe.prompt(fields, ({age,mode}) => {
					if (company !== data.company) return frappe.msgprint("园所已变更，请重试。");
					const review = mode === "审核发布";
					const rows = dishes.map(d => ({...d, versions:d.versions.filter(v => v.age === age &&
						(review ? v.state === "待审核" : v.ready))})).filter(d => d.versions.length);
					if (!rows.length) return frappe.msgprint("该年龄组当前没有可" + mode + "的配方。");
					if (review) openReview(rows.flatMap(d => d.versions));
					else preview(rows,company,() => { reset(); refresh(); });
				}, company + " · 全部页面的配方（不受当前筛选限制）", "预览所选配方");
			} finally { busy = false; }
		}, "", "users");
		const note = el(filterCard, "p", "tjy-dish-scope-note").hide();
		const card = el(root, "section", "tjy-dish-card");
		const bar = el(card, "div", "tjy-dish-selection").hide();
		const selectionLabel = el(bar, "strong", "").attr("aria-live", "polite");
		const sendSelected = button(bar, "批量提交审核", () => recipeAction(), "", "send");
		const enable = button(bar, "批量启用", () => changeItems("enable"), "", "circle-play");
		const disable = button(bar, "批量停用", () => changeItems("disable"), "", "circle-pause");
		const remove = button(bar, "批量删除", () => changeItems("delete"), "tjy-dish-danger", "trash-2");
		button(bar, "取消选择", () => {reset(); paintRows();}, "tjy-dish-cancel", "x");
		const results = el(card, "div", "tjy-dish-results");
		const paging = el(card, "footer", "tjy-dish-paging").hide();
		const footer = el(paging, "span", "").attr("aria-live", "polite");
		const pageSize = $("<select>", {"aria-label":"每页数量"}).appendTo(paging)
			.on("change", () => {size = Number(pageSize.val()); start = 0; refresh();});
		for (const value of [20,50,100]) $("<option>", {value}).text("每页 " + value + " 条").appendTo(pageSize);
		const previous = button(paging, "上一页", () => {start -= size; refresh();});
		const pageNumbers = el(paging, "nav", "tjy-dish-page-numbers").attr("aria-label", "标准菜品分页");
		const next = button(paging, "下一页", () => {start += size; refresh();});

		function clearFilters() {
			search.val("");
			setFilters({search:"",category:"",age:"",enabled:"",state:"all",recipe:"",meal:"",sort:"",canteen:""});
		}
		function reset() { token = null; tokenCount = 0; selected.clear(); excluded.clear(); }
		function setFilters(changes) {
			if (busy || Object.entries(changes).every(([key,value]) => query[key] === value)) return;
			Object.assign(query, changes);
			start = 0;
			reset();
			refresh();
		}
		const count = () => token ? tokenCount - excluded.size : selected.size;
		const checked = name => token ? !excluded.has(name) : selected.has(name);
		function check(name, include) {
			const set = token ? excluded : selected;
			if (token ? !include : include) set.add(name); else set.delete(name);
		}
		function args(names) {
			const scope = {company:data.company, canteen:data.canteen};
			if (!names && token) return {...scope, token, excluded:JSON.stringify([...excluded])};
			return {...scope, names:JSON.stringify(names || [...selected])};
		}
		const mayReview = () => data.can_review && query.state === "pending";
		function options(input, values, chosen) {
			input.empty();
			for (const [value,label] of values) $("<option>", {value}).text(label).appendTo(input);
			input.val(chosen || "");
		}
		function paintFilters() {
			options(org, [["","选择园所"], ...data.companies.map(name => [name,name])], data.company);
			options(canteen, [["","全部食堂"], ...data.canteens.map(v => [v.name,v.canteen_name || v.name])], data.canteen);
			canteen.prop("disabled", !data.canteens.length);
			states.empty();
			for (const [key,label] of filters) {
				button(states, label + (data.recipes_visible || key === "all" ? " " + data.counts[key] : ""), () => setFilters({state:key}))
					.attr({"data-state":key, "aria-pressed":String(query.state === key)}).prop("disabled", !data.recipes_visible && key !== "all");
			}
			const filter = (parent,label,key,values) => {
				const input = $("<select>", {"aria-label":label}).appendTo(parent);
				options(input, values, query[key]);
				input.on("change", () => setFilters({[key]:input.val()}));
				return input;
			};
			primaryFilters.empty();
			filter(primaryFilters,"启用状态","enabled",[["","全部状态"],["enabled","启用"],["disabled","停用"]]);
			filter(primaryFilters,"菜品分类","category",[["","菜品分类"],["none","未分类"],...data.categories.map(v => [v,v])]);
			filter(primaryFilters,"适用餐次","meal",[["","适用餐次"],...data.meals.map(v => [v,v])]);
			filter(primaryFilters,"配方状态","state",[["all","配方状态"],...filters.slice(1),["draft","草稿"]])
				.prop("disabled",!data.recipes_visible);
			filter(primaryFilters,"适用年龄","age",[["","适用年龄"],["none","未设置"],...data.ages.map(v => [v,v])]);
			advanced.empty();
			filter(advanced,"配方建立情况","recipe",[["","配方建立情况"],["yes","已建立"],["no","未建立"]]);
			filter(advanced,"排序","sort",[["","最近更新"],["creation","创建时间"],["name","菜品名称"],["state","配方状态"]]);
			const hint = data.canteen ? "同一园所的食堂共用本园标准配方。" : !data.company
				? "选择园所后可查看配方审核状态。" : !data.recipes_visible ? "查看配方状态需要配方读取权限。" : "";
			note.text(hint).toggle(Boolean(hint));
			selectAll.prop("disabled", !data.total);
		}
		function rowStatus(cell, row) {
			if (!data.recipes_visible) { el(cell, "span", "tjy-dish-neutral", "—"); return; }
			const pending = row.versions.filter(v => v.state === "待审核");
			const published = row.versions.filter(v => v.state === "已发布");
			const drafts = row.versions.filter(v => v.state === "草稿");
			const ready = !row.disabled && !row.is_purchase_item && drafts.some(v => v.ready);
			for (const [label,cls,versions] of [["草稿","draft",drafts],["待审核","pending",pending],["已发布","published",published]])
				if (versions.length) el(cell, "span", "tjy-dish-badge " + cls, label + (versions.length > 1 ? " ×" + versions.length : ""));
			if (!drafts.length && !pending.length && !published.length)
				el(cell, "span", "tjy-dish-badge missing", row.versions.length ? "无在用配方" : "未建配方");
			if (pending.length && data.can_review && (mayReview() || !ready)) button(cell, "审核", () => openReview(pending), "tjy-dish-text");
			else if (ready && query.state !== "published") button(cell, "送审", () => recipeAction([row.name]), "tjy-dish-text");
			else if (!row.quick_recipe && (published.length || drafts.length || pending.length)) {
				const version = published.find(v => v.default) || published[0] || drafts[0] || pending[0];
				link(cell, "查看", recipeLink(version), "tjy-dish-text");
			} else if (!row.versions.length && row.actions.recipe) button(cell, "创建配方", () => newRecipe(row), "tjy-dish-text");
		}
		function newRecipe(row) {
			return frappe.model.with_doctype("BOM", () => {
				const bom = frappe.model.get_new_doc("BOM", null, null, true);
				Object.assign(bom, {item:row.name, quantity:1, custom_tjy_standard_recipe:1,
					custom_tjy_recipe_category:row.category, custom_tjy_recipe_age:row.age});
				if (data.company) bom.company = data.company;
				frappe.route_options = {layout:"标准菜品"};
				return frappe.set_route("Form","BOM",bom.name);
			});
		}
		function quickView(cell, row, index) {
			const version = row.quick_recipe;
			if (!version) return el(cell,"span","tjy-dish-neutral","—");
			const id = "tjy-dish-quick-" + index;
			const count = button(cell, format(version.ingredient_count) + " 种", null, "tjy-dish-count", "chevron-down")
				.attr({popovertarget:id, "aria-label":"快速查看 " + row.item_name + " 的配方，" + version.ingredient_count + " 种食材"});
			const popup = el(cell,"section","tjy-dish-quick").attr({
				id, popover:"auto", role:"dialog", "aria-labelledby":id + "-title",
			});
			const title = el(popup,"header","tjy-dish-quick-header");
			el(title,"strong","",row.item_name + " · 标准配方").attr("id",id + "-title");
			const state = el(title,"span","tjy-dish-badge","");
			button(title,"",() => { popup[0].hidePopover(); count.trigger("focus"); }, "tjy-dish-quick-close","x")
				.attr({"aria-label":"关闭配方预览",autofocus:true});
			const content = el(popup,"div","tjy-dish-quick-content").attr("aria-live","polite");
			const full = link(popup,"查看完整配方 ›",recipeLink(version),"tjy-dish-quick-link");
			let read = 0;
			popup.on("toggle", async () => {
				const ticket = ++read;
				if (!popup[0].matches(":popover-open")) return;
				content.text("正在读取配方…");
				full.hide();
				try {
					const data = await call("quick_recipe", {dish:row.name, recipe:version.name, company:query.company}, "GET");
					if (ticket !== read || !popup[0].matches(":popover-open")) return;
					state.removeClass("published pending draft").addClass({"已发布":"published","待审核":"pending","草稿":"draft"}[data.state])
						.text(data.state);
					content.empty();
					if (data.age) el(content,"p","tjy-dish-quick-age","适用年龄 " + data.age);
					if (!data.ingredients.length) el(content,"p","tjy-dish-quick-empty","配方暂无可查看的食材。");
					else {
						const table = el(content,"table","tjy-dish-quick-table");
						const headers = el(el(table,"thead",""),"tr","");
						for (const label of ["食材名称","标准用量（每份）"]) el(headers,"th","",label).attr("scope","col");
						const ingredients = el(table,"tbody","");
						for (const item of data.ingredients) {
							const line = el(ingredients,"tr","");
							const name = el(el(line,"td",""),"div","tjy-dish-quick-ingredient");
							const art = el(name,"span","tjy-dish-quick-art").attr("aria-hidden","true");
							icon(art,"package");
							if (/^\/(?:files|private\/files|assets)\/[^/]/.test(item.image || "")) {
								$("<img>", {src:item.image, alt:"", loading:"lazy"}).appendTo(art)
									.on("error",function () { this.remove(); });
							}
							el(name,"span","",item.name);
							const unit = /^grams?$/i.test(item.uom) ? "g" : item.uom;
							el(line,"td","",item.amount == null ? "—" : format(item.amount) + (unit ? " " + unit : ""));
						}
					}
					full.show();
				} catch {
					if (ticket === read && popup[0].matches(":popover-open")) content.text("配方读取失败，关闭后可重试。");
				}
			});
		}
		async function duplicate(row) {
			const [{message}, {message:source}] = await Promise.all([
				frappe.call({method:"tongjianyun.dish_library.dish_options",type:"GET"}),
				frappe.call({method:"frappe.client.get",type:"GET",args:{doctype:"Item",name:row.name}}),
			]);
			return frappe.model.with_doctype("Item", () => {
				const item = frappe.model.get_new_doc("Item", null, null, true);
				Object.assign(item, {item_name:row.item_name + "（副本）", item_code:message.item_code,
					stock_uom:row.stock_uom, custom_tjy_dish_category:row.category, custom_tjy_dish_default_age:row.age,
					custom_tjy_standard_dish:1, is_purchase_item:0, disabled:0});
				item.item_group = source.item_group || message.default_item_group;
				for (const field of ["description", "custom_meal_slot_breakfast", "custom_meal_slot_morning_snack",
					"custom_meal_slot_lunch", "custom_meal_slot_afternoon_snack", "custom_meal_slot_dinner"]) {
					if (source[field] != null) item[field] = source[field];
				}
				frappe.route_options = {layout};
				return frappe.set_route("Form","Item",item.name);
			});
		}
		function more(parent,row,index) {
			const id = "tjy-dish-more-" + index;
			button(parent,"⋯",null,"tjy-dish-more").attr({popovertarget:id,"aria-label":"更多操作 · " + row.item_name});
			const actions = el(parent,"div","tjy-dish-row-options").attr({id,popover:"auto"});
			actions.on("click","button,a",() => actions[0].hidePopover());
			link(actions,"查看详情",dishLink(row));
			if (row.versions.length) link(actions,"查看配方",recipeLink(row.quick_recipe || row.versions[0]));
			link(actions,"评论（" + row.comments + "）",dishLink(row));
			button(actions,row.liked ? "取消收藏" : "收藏",async () => {
				await frappe.call({method:"frappe.desk.like.toggle_like",
					args:{doctype:"Item",name:row.name,add:row.liked ? "No" : "Yes"}});
				refresh();
			},"","heart");
			if (data.can_create) button(actions,"复制菜品",() => duplicate(row));
			if (row.actions.edit) button(actions,row.disabled ? "启用" : "停用",() => changeItems(row.disabled ? "enable" : "disable",[row.name]));
			if (row.actions.delete) button(actions,"删除",() => changeItems("delete",[row.name]),"tjy-dish-danger");
		}
		function paintSelection() {
			bar.toggle(Boolean(data.rows.length));
			selectionLabel.text("已选择 " + count() + " 项" + (token ? " · 全部筛选结果" : ""));
			ageAction.toggle(Boolean(data.recipes_visible && data.company));
			const show = data.recipes_visible && (query.state !== "pending" || data.can_review);
			for (const node of [send,sendSelected]) node.toggle(show).prop("disabled", !count()).find(".tjy-dish-button-text")
				.text(mayReview() ? "批量审核发布" : "批量提交审核");
			enable.toggle(data.can_edit).prop("disabled",!count());
			disable.toggle(data.can_edit).prop("disabled",!count());
			remove.toggle(data.can_delete).prop("disabled",!count());
		}
		function paintRows() {
			paintSelection();
			results.empty();
			paging.toggle(data.total > 0);
			if (!data.rows.length) {
				const filtered = query.search || query.category || query.age || query.enabled || query.meal || query.state !== "all" || query.recipe;
				el(results,"p","tjy-dish-empty",filtered ? "没有符合筛选条件的菜品。" : data.can_create
					? "暂无标准菜品，可以用右上角的添加按钮建档。" : "暂无可查看的标准菜品。");
				if (filtered) button(results,"清除筛选",clearFilters);
				return;
			}
			const table = el(results,"table","tjy-dish-table").attr("aria-label","标准菜品").toggleClass("is-card-view",cards);
			const head = el(el(table,"thead",""),"tr","");
			const checkAll = $("<input>", {type:"checkbox","aria-label":"选择当前页"}).appendTo(el(head,"th",""));
			for (const label of ["菜品名称","菜品分类","食材数","适用餐次","营养（每份）","配方状态","启用状态","最近更新","操作"])
				el(head,"th","",label).attr("scope","col");
			const body = el(table,"tbody","");
			const update = () => {
				const n = data.rows.filter(row => checked(row.name)).length;
				checkAll.prop({checked:n === data.rows.length,indeterminate:n > 0 && n < data.rows.length});
				paintSelection();
			};
			checkAll.on("change", () => {data.rows.forEach(row => check(row.name,checkAll.prop("checked"))); paintRows();});
			for (const [index,row] of data.rows.entries()) {
				const line = el(body,"tr","").toggleClass("is-selected",checked(row.name));
				const checkbox = $("<input>", {type:"checkbox","aria-label":"选择 " + row.item_name}).prop("checked",checked(row.name))
					.appendTo(el(line,"td","tjy-dish-check-cell"));
				checkbox.on("change", () => {check(row.name,checkbox.prop("checked"));line.toggleClass("is-selected",checked(row.name));update();});
				const name = el(el(line,"td","tjy-dish-name-cell"),"div","tjy-dish-subject");
				const illustration = Object.hasOwn(dishArt,row.category) ? dishArt[row.category] : 5;
				const thumb = el(name,"span","tjy-dish-thumb").attr("aria-hidden","true")
					.css("background-position",(illustration % 4) / 3 * 100 + "% " + Math.floor(illustration / 4) * 50 + "%");
				if (row.image && /^(https?:\/\/|\/(?!\/))/.test(row.image))
					$("<img>", {src:row.image, alt:"", loading:"lazy"}).appendTo(thumb).on("error", function () { this.remove(); });
				const dishText = el(name,"div","");
				link(dishText,row.item_name || row.name,dishLink(row),"tjy-dish-name");
				const nutrition = row.quick_recipe?.nutrition || {};
				if (nutrition.energy != null) el(dishText,"small","tjy-dish-dish-kcal",format(nutrition.energy) + " kcal / 份");
				const color = Math.max(0,data.categories.indexOf(row.category)) % 6;
				el(el(line,"td",""),"span","tjy-dish-category category-" + color,row.category || "未分类");
				quickView(el(line,"td","tjy-dish-count-cell"),row,index);
				const meals = el(el(line,"td",""),"div","tjy-dish-meals");
				for (const meal of row.meals.length ? row.meals : ["不限餐次"]) el(meals,"span","",meal);
				const values = el(el(line,"td",""),"div","tjy-dish-nutrition");
				if (nutrition.energy != null) el(values,"span","tjy-dish-energy","能量 " + format(nutrition.energy) + " kcal");
				if (nutrition.protein != null) el(values,"span","","蛋白质 " + format(nutrition.protein) + " g");
				if (!values.children().length) el(values,"span","tjy-dish-neutral",row.quick_recipe ? "资料待补" : "—");
				rowStatus(el(el(line,"td",""),"div","tjy-dish-row-status"),row);
				const status = el(line,"td","tjy-dish-enabled-cell");
				const statusText = row.disabled ? "停用" : "启用";
				if (row.actions.edit) button(status,statusText,() => changeItems(row.disabled ? "enable" : "disable",[row.name]),
					"tjy-dish-enabled" + (row.disabled ? " is-disabled" : "")).attr("aria-label",statusText + "状态 · " + row.item_name);
				else el(status,"span","tjy-dish-enabled" + (row.disabled ? " is-disabled" : ""),statusText);
				const updated = el(line,"td","tjy-dish-updated");
				el(updated,"time","",String(row.modified || "").slice(0,16) || "—");
				if (row.modified_by_name) el(updated,"span","",row.modified_by_name);
				const activity = el(el(line,"td","tjy-dish-action-cell"),"div","tjy-dish-activity");
				if (row.actions.edit) link(activity,"编辑",dishLink(row),"tjy-dish-edit");
				more(activity,row,index);
			}
			update();
			footer.text("共 " + format(data.total) + " 道菜品");
			const current = Math.floor(data.start / data.page_size) + 1;
			const end = Math.ceil(data.total / data.page_size);
			pageNumbers.empty();
			let last = 0;
			for (const page of [...new Set([1,current - 2,current - 1,current,current + 1,current + 2,end])]
				.filter(n => n >= 1 && n <= end).sort((a,b) => a - b)) {
				if (last && page > last + 1) el(pageNumbers,"span","","…");
				const control = button(pageNumbers,String(page),() => {start = (page - 1) * size; refresh();});
				if (page === current) control.addClass("tjy-dish-primary").attr("aria-current","page");
				last = page;
			}
			previous.prop("disabled",data.start <= 0);
			next.prop("disabled",data.start + data.page_size >= data.total);
		}
		function openReview(versions) {
			if (!data.can_review || !versions.length) return frappe.msgprint("所选菜品没有待审核配方。");
			frappe.tjy_recipe_review_selection = {company:data.company,names:versions.map(v => v.name)};
			return frappe.set_route("dish-recipe-review");
		}
		async function batches(method, params, field, entries) {
			let offset = 0;
			for (;;) {
				const response = await call(method,{...params,offset});
				entries.push(...response[field]);
				if (response.next >= response.total || response.next <= offset) break;
				offset = response.next;
			}
		}
		async function recipeAction(names) {
			if (busy || loading || (!names && !count())) return;
			busy = true;
			const rows = [];
			try {
				await batches("action_preview",args(names),"rows",rows);
				if (!names && mayReview()) openReview(rows.flatMap(row => row.versions.filter(v => v.state === "待审核")));
				else preview(rows,data.company,() => {reset();refresh();});
			} catch {
				frappe.show_alert({message:"读取配方失败，请刷新后重试。",indicator:"red"});
			} finally { busy = false; }
		}
		function changeItems(action,names) {
			if (busy || loading || (!names && !count())) return;
			const label = {enable:"启用",disable:"停用",delete:"删除"}[action];
			const params = {...args(names),action};
			const hint = action === "delete" ? "有关联业务或已发布配方的菜品会保留。" : "启停会影响共用菜品档案和后续选菜。";
			frappe.confirm("确认" + label + "选中的 " + (names?.length || count()) + " 道菜品？" + hint,async () => {
				if (busy) return;
				busy = true;
				const entries = [];
				try { await batches("apply_items",params,"results",entries); }
				catch { entries.push({name:"其余菜品",status:"failed",reason:"结果未确认，请刷新列表核对。"}); }
				finally { busy = false; }
				const n = type => entries.filter(row => row.status === type).length;
				const dialog = new frappe.ui.Dialog({title:label + "结果",fields:[{fieldtype:"HTML",fieldname:"content"}],
					primary_action_label:"完成",primary_action:() => dialog.hide()});
				const body = dialog.fields_dict.content.$wrapper;
				el(body,"strong","","成功 " + n("done") + " 项 · 跳过 " + n("skipped") + " 项 · 失败 " + n("failed") + " 项");
				for (const row of entries.filter(entry => entry.status !== "done"))
					el(body,"p","tjy-dish-action-result",(row.label || row.name) + " · " + row.reason);
				dialog.show();
				reset();
				refresh();
			});
		}
		async function refresh() {
			const id = ++request;
			loading = true;
			root.attr("aria-busy","true");
			if (!data) el(results.empty(),"p","tjy-dish-empty","正在读取标准菜品…");
			try {
				const info = await call("page",{filters:JSON.stringify(query),start,page_size:size},"GET");
				if (id !== request || !isDish()) return;
				data = info;
				query.company = info.company || "";
				start = data.start;
				exportButton.toggle(Boolean(info.can_export));
				importButton.toggle(Boolean(list.open_import_dialog && frappe.model.can_import?.("Item",null,list.meta)));
				for (const [key, value] of metrics) value.text(format(info.catalog[key]));
				paintFilters(); paintRows();
			} catch {
				if (id !== request || !isDish()) return;
				el(results.empty(),"p","tjy-dish-empty","菜品库读取失败。请检查连接后重试。");
				button(results,"重试",refresh);
				paging.hide();
			} finally { if (id === request) { loading = false; root.attr("aria-busy","false"); } }
		}

		const original = list.refresh.bind(list);
		list.refresh = async (...args) => {
			const active = isDish();
			root.toggle(active);
			tools.toggle(active);
			list.$frappe_list.toggleClass("tjy-dish-active",active);
			list.page.page_form?.toggleClass("tjy-dish-native-search",active);
			if (!active) {
				if (list.page.get_breadcrumbs() === crumbs) list.page.set_breadcrumbs(nativeCrumbs);
				request++;
				return original(...args);
			}
			if (list.page.get_breadcrumbs() !== crumbs) {
				nativeCrumbs = list.page.get_breadcrumbs();
				list.page.set_breadcrumbs(crumbs);
			}
			if (!document.getElementById("tjy-dish-workbench-style")) {
				$("<link>", {id:"tjy-dish-workbench-style", rel:"stylesheet",
					href:"/assets/tongjianyun/css/standard_dish_workbench.css?v=20261208.6"}).appendTo(document.head);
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
