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
		const query = {state:"all"};
		let data, request = 0, start = 0, size = 20, loading = false, busy = false, token, tokenCount;
		const selected = new Set(), excluded = new Set();
		const hero = el(root, "header", "tjy-dish-hero");
		const heading = el(hero, "div", "");
		const title = el(heading, "h2", "");
		icon(title, "book-open");
		el(title, "span", "", "标准菜品库");
		el(heading, "p", "", "查找标准菜品，维护适用餐次、配方与食材，供周食谱选菜。");
		$("<img>", {src:"/assets/tongjianyun/images/dish-recipe-bowl.webp", alt:"", class:"tjy-dish-hero-art"}).appendTo(hero);
		const numbers = el(hero, "div", "tjy-dish-metrics");
		const metrics = [["已加载记录","list","条"], ["菜品分类","layout-grid","类"], ["待审核菜品","shield-check","道"]]
			.map(([label, symbol, unit]) => {
				const card = el(numbers, "div", "tjy-dish-metric");
				icon(card, symbol);
				const text = el(card, "div", "");
				el(text, "small", "", label);
				const value = el(text, "strong", "", "—");
				el(text, "span", "", unit);
				return value;
			});
		const filterCard = el(root, "section", "tjy-dish-filters");
		const top = el(filterCard, "div", "tjy-dish-filter-row");
		const searchBox = el(top, "div", "tjy-dish-search");
		icon(searchBox, "search");
		const search = $("<input>", {type:"search", placeholder:"搜索菜名、分类、适用年龄", "aria-label":"搜索标准菜品"}).appendTo(searchBox);
		search.on("input", frappe.utils.debounce(() => setFilters({search:search.val()}), 270)).on("keydown", event => {
			if (event.key === "Enter") { event.preventDefault(); setFilters({search:search.val()}); }
		});
		const enabled = el(top, "div", "tjy-dish-segments").attr("aria-label", "启用状态");
		for (const [key, label] of [["","全部"],["enabled","启用"],["disabled","停用"]])
			button(enabled, label, () => setFilters({enabled:key})).attr("data-enabled",key);
		const toggle = button(top, "筛选与排序", () => {
			const open = toggle.attr("aria-expanded") !== "true";
			toggle.attr("aria-expanded", String(open));
			advanced.toggle(open);
		}, "tjy-dish-filter-toggle", "list-filter").attr({"aria-expanded":"false", "aria-controls":"tjy-dish-filters-panel"});
		const advanced = el(filterCard, "div", "tjy-dish-advanced").attr("id","tjy-dish-filters-panel").hide();
		const bottom = el(filterCard, "div", "tjy-dish-filter-row tjy-dish-scoped");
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
		const next = button(paging, "下一页", () => {start += size; refresh();});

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
			enabled.find("button").each(function () { $(this).attr("aria-pressed", String(this.dataset.enabled === (query.enabled || ""))); });
			options(org, [["","选择园所"], ...data.companies.map(name => [name,name])], data.company);
			options(canteen, [["","全部食堂"], ...data.canteens.map(v => [v.name,v.canteen_name || v.name])], data.canteen);
			canteen.prop("disabled", !data.canteens.length);
			states.empty();
			for (const [key,label] of filters) {
				button(states, label + (data.recipes_visible || key === "all" ? " " + data.counts[key] : ""), () => setFilters({state:key}))
					.attr({"data-state":key, "aria-pressed":String(query.state === key)}).prop("disabled", !data.recipes_visible && key !== "all");
			}
			const filter = (label,key,values) => {
				const container = el(advanced, "label", "", label);
				const input = $("<select>", {"aria-label":label}).appendTo(container);
				options(input, values, query[key]);
				input.on("change", () => setFilters({[key]:input.val()}));
			};
			advanced.empty();
			filter("菜品分类","category",[["","全部分类"],["none","未分类"],...data.categories.map(v => [v,v])]);
			filter("适用年龄","age",[["","全部年龄"],["none","未设置"],...data.ages.map(v => [v,v])]);
			filter("配方状态","state",[...filters,["draft","草稿（含待完善）"]]);
			if (!data.recipes_visible) advanced.find('[aria-label="配方状态"]').prop("disabled",true);
			filter("配方建立情况","recipe",[["","全部"],["yes","已建立"],["no","未建立"]]);
			filter("排序","sort",[["","最近更新"],["creation","创建时间"],["name","菜品名称"],["state","配方状态"]]);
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
			else if (published.length || drafts.length || pending.length) {
				const version = published.find(v => v.default) || published[0] || drafts[0] || pending[0];
				link(cell, "查看", recipeLink(version), "tjy-dish-text");
			} else if (row.actions.recipe) button(cell, "创建配方", () => newRecipe(row), "tjy-dish-text");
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
		function more(parent,row) {
			const menu = $("<details>", {class:"tjy-dish-row-menu"}).appendTo(parent);
			$("<summary>", {"aria-label":"更多操作 · " + row.item_name}).text("•••").appendTo(menu);
			const actions = el(menu, "div", "tjy-dish-row-options");
			menu.on("toggle", () => {
				if (!menu.prop("open")) return;
				results.find("details[open]").not(menu).prop("open", false);
				const anchor = menu[0].getBoundingClientRect();
				const bounds = actions[0].getBoundingClientRect();
				actions.css({left:Math.max(8,anchor.right - bounds.width),top:anchor.bottom + bounds.height < innerHeight
					? anchor.bottom : Math.max(8,anchor.top - bounds.height)});
			});
			actions.on("click", () => menu.prop("open", false));
			link(actions,"查看详情",dishLink(row));
			if (row.actions.edit) link(actions,"编辑菜品",dishLink(row));
			if (row.versions.length) link(actions,"查看配方",recipeLink(row.versions.find(v => v.default) || row.versions[0]));
			if (data.can_create) button(actions,"复制菜品",() => duplicate(row));
			if (row.actions.edit) button(actions,row.disabled ? "启用" : "停用",() => changeItems(row.disabled ? "enable" : "disable",[row.name]));
			if (row.actions.delete) button(actions,"删除",() => changeItems("delete",[row.name]),"tjy-dish-danger");
		}
		function paintSelection() {
			bar.toggle(count() > 0);
			selectionLabel.text("已选择 " + count() + " 项" + (token ? " · 全部筛选结果" : ""));
			const show = data.recipes_visible && (query.state !== "pending" || data.can_review);
			for (const node of [send,sendSelected]) node.toggle(show).prop("disabled", !count()).find(".tjy-dish-button-text")
				.text(mayReview() ? "批量审核发布" : "批量提交审核");
			enable.toggle(data.can_edit); disable.toggle(data.can_edit); remove.toggle(data.can_delete);
		}
		function paintRows() {
			paintSelection();
			results.empty();
			paging.toggle(data.total > 0);
			if (!data.rows.length) {
				const filtered = query.search || query.category || query.age || query.enabled || query.state !== "all" || query.recipe;
				el(results,"p","tjy-dish-empty",filtered ? "没有符合筛选条件的菜品。" : data.can_create
					? "暂无标准菜品，可以用右上角的添加按钮建档。" : "暂无可查看的标准菜品。");
				if (filtered) button(results,"清除筛选",() => {search.val("");setFilters({search:"",category:"",age:"",enabled:"",state:"all",recipe:""});});
				return;
			}
			const table = el(results,"table","tjy-dish-table").attr("aria-label","标准菜品");
			const head = el(el(table,"thead",""),"tr","");
			const checkAll = $("<input>", {type:"checkbox","aria-label":"选择当前页"}).appendTo(el(head,"th",""));
			for (const label of ["名称","菜品分类","单位","默认适用年龄","配方状态","操作与动态"])
				el(head,"th","",label).attr("scope","col");
			const body = el(table,"tbody","");
			const update = () => {
				const n = data.rows.filter(row => checked(row.name)).length;
				checkAll.prop({checked:n === data.rows.length,indeterminate:n > 0 && n < data.rows.length});
				paintSelection();
			};
			checkAll.on("change", () => {data.rows.forEach(row => check(row.name,checkAll.prop("checked"))); paintRows();});
			for (const row of data.rows) {
				const line = el(body,"tr","").toggleClass("is-selected",checked(row.name));
				const checkbox = $("<input>", {type:"checkbox","aria-label":"选择 " + row.item_name}).prop("checked",checked(row.name)).appendTo(el(line,"td",""));
				checkbox.on("change", () => {check(row.name,checkbox.prop("checked"));line.toggleClass("is-selected",checked(row.name));update();});
				const name = el(el(line,"td",""),"div","tjy-dish-subject");
				if (row.image && /^(https?:\/\/|\/(?!\/))/.test(row.image))
					$("<img>", {src:row.image, alt:"", loading:"lazy"}).appendTo(name).on("error", function () { $(this).remove(); });
				link(name,row.item_name || row.name,dishLink(row),"tjy-dish-name");
				if (row.disabled) el(name,"small","tjy-dish-neutral","停用");
				el(el(line,"td",""),"span","tjy-dish-category",row.category || "未分类");
				el(line,"td","",row.stock_uom || "—");
				el(line,"td","",row.age || "未设置");
				rowStatus(el(el(line,"td",""),"div","tjy-dish-row-status"),row);
				const activity = el(el(line,"td",""),"div","tjy-dish-activity");
				const clock = el(activity,"span","tjy-dish-updated").attr("title",row.modified);
				icon(clock,"clock");
				const date = frappe.datetime?.pretty_date?.(row.modified,true);
				el(clock,"span","",date ? $("<span>").html(date).text() : String(row.modified || "").slice(0,10));
				const comments = link(activity,String(row.comments),dishLink(row),"tjy-dish-comments").attr({"aria-label":row.comments + " 条评论",title:"评论"});
				icon(comments,"message-circle").prependTo(comments);
				const like = button(activity,"",async () => {
					like.prop("disabled",true);
					try {
						await frappe.call({method:"frappe.desk.like.toggle_like",args:{doctype:"Item",name:row.name,add:row.liked ? "No" : "Yes"}});
						row.liked = !row.liked;
						like.attr("aria-pressed",String(row.liked));
					} finally { like.prop("disabled",false); }
				},"tjy-dish-like","heart").attr({"aria-label":"收藏 " + row.item_name,"aria-pressed":String(row.liked),title:"收藏"});
				more(activity,row);
			}
			update();
			footer.text("第 " + (Math.floor(data.start / data.page_size) + 1) + " / " + Math.ceil(data.total / data.page_size) + " 页 · 共 " + data.total + " 条");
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
				metrics[0].text(info.rows.length);
				metrics[1].text(info.categories.length);
				metrics[2].text(info.recipes_visible ? info.counts.pending : "—");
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
			list.$frappe_list.toggleClass("tjy-dish-active",active);
			list.page.page_form?.toggleClass("tjy-dish-native-search",active);
			if (!active) { request++; return original(...args); }
			if (!document.getElementById("tjy-dish-workbench-style")) {
				$("<link>", {id:"tjy-dish-workbench-style", rel:"stylesheet",
					href:"/assets/tongjianyun/css/standard_dish_workbench.css?v=20261208.4"}).appendTo(document.head);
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
