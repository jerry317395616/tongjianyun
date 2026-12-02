(() => {
	const settings = (frappe.listview_settings["Purchase Order"] ||= {});
	const nativeLoad = settings.onload;
	const mealList = () => frappe.router.doctype_layout === frappe.tjyMealDesk.purchaseOrderLayout;

	const columns = ["supplier_name", "custom_meal_week", "schedule_date", "grand_total", "status_field"];
	const captions = {supplier_name: "名称", custom_meal_week: "食谱周计划", schedule_date: "预计到货", grand_total: "订单金额", status_field: "订单状态"};
	let activeView;

	function weekName(title, name) {
		if (!title) return name;
		const dates = title.match(/\b\d{4}-\d{2}-\d{2}\b/g);
		if (/[\p{Script=Han}]/u.test(title) || dates?.length !== 2) return title;
		const [startYear, startMonth, startDay] = dates[0].split("-").map(Number);
		const [endYear, endMonth, endDay] = dates[1].split("-").map(Number);
		return `${startYear}年${startMonth}月${startDay}日 — ${startYear === endYear ? "" : endYear + "年"}${endMonth}月${endDay}日周食谱`;
	}

	function setLabel(el, label) {
		if (!el || el.textContent === label) return;
		el.dataset.tjyPolSource ??= el.textContent;
		el.textContent = label;
	}

	function renderRows(view) {
		const {root, documents, labels} = view;
		const status = root.querySelector('.list-row-head [data-fieldname="status_field"] > span');
		setLabel(status, captions.status_field);
		for (const row of root.querySelectorAll(".list-row")) {
			const anchor = row.querySelector(".list-subject a[data-name]");
			const doc = documents.get(anchor?.dataset.name);
			if (!doc) continue;
			const title = doc.supplier_name ? doc.supplier_name + " · 食材采购订单" : "食材采购订单";
			setLabel(anchor, title);
			const subject = anchor.parentElement;
			subject.classList.add("tjy-pol-subject");
			let number = subject.querySelector(".tjy-pol-id");
			if (!number) {
				number = document.createElement("small");
				number.className = "tjy-pol-id";
				number.textContent = doc.name;
				subject.append(number);
			}

			if (!doc.custom_meal_week) continue;
			const cell = row.querySelector('[data-fieldname="custom_meal_week"] .filterable');
			const label = weekName(labels[doc.custom_meal_week], doc.custom_meal_week);
			setLabel(cell, label);
			if (cell && cell.dataset.tjyPolSource !== undefined) {
				cell.dataset.tjyPolTooltip ??= cell.getAttribute("title") || "";
				cell.title = label + " · " + doc.custom_meal_week;
			}
			let mobileWeek = subject.querySelector(".tjy-pol-week");
			if (!mobileWeek) {
				mobileWeek = document.createElement("small");
				mobileWeek.className = "tjy-pol-week";
				subject.append(mobileWeek);
			}
			mobileWeek.textContent = label;
		}
	}

	function removeList() {
		if (!activeView) return;
		const {root, main, hero, observer} = activeView;
		observer.disconnect();
		hero.remove();
		main.classList.remove("tjy-pol-view");
		for (const node of root.querySelectorAll("[data-tjy-pol-source]")) {
			node.textContent = node.dataset.tjyPolSource;
			delete node.dataset.tjyPolSource;
			if (node.dataset.tjyPolTooltip !== undefined) {
				if (node.dataset.tjyPolTooltip) node.title = node.dataset.tjyPolTooltip;
				else node.removeAttribute("title");
				delete node.dataset.tjyPolTooltip;
			}
		}
		for (const node of root.querySelectorAll(".tjy-pol-id, .tjy-pol-week")) node.remove();
		for (const node of root.querySelectorAll(".tjy-pol-subject")) node.classList.remove("tjy-pol-subject");
		activeView = null;
	}

	function makeView(main, root) {
		removeList();
		const hero = document.createElement("section");
		hero.className = "tjy-pol-hero";
		hero.innerHTML = `<div>
			<div class="tjy-pol-section">${frappe.utils.icon("truck", "sm")} 采购验收</div>
			<h2>采购订单</h2>
			<p>核对订单金额、预计到货日期和来源周食谱。</p>
		</div>`;
		main.prepend(hero);
		main.classList.add("tjy-pol-view");
		const view = {main, root, hero, documents: new Map(), labels: Object.create(null), generation: 0};
		view.observer = new MutationObserver(records => {
			if (records.some(record => [...record.addedNodes].some(node =>
				node.nodeType === Node.ELEMENT_NODE &&
				(node.matches(".list-row-container") || node.querySelector(".list-row-container"))))) renderRows(view);
		});
		view.observer.observe(root, {childList:true, subtree:true});
		return view;
	}

	function isMealOrderList() {
		const [view, type] = frappe.get_route();
		return view === "List" && type === "Purchase Order" && mealList();
	}

	async function refreshPresentation(list) {
		const path = "/assets/tongjianyun/css/meal_purchase_order_list.css";
		await frappe.assets.load_asset(path, path + "?v=20261202.1");
		const root = list.$result?.[0];
		const main = list.page.main?.[0];
		if (!isMealOrderList() || !root || !main) return;
		const view = activeView = activeView?.root === root ? activeView : makeView(main, root);
		const generation = ++view.generation;
		view.documents = new Map(list.data.map(doc => [doc.name, doc]));
		renderRows(view);
		const weeks = [...new Set(list.data.map(doc => doc.custom_meal_week).filter(Boolean))];
		for (let start = 0; start < weeks.length; start += 500) {
			const message = await frappe.xcall("tongjianyun.canteen_ops.desk_labels.link_labels", {
				references: {"Meal Planning Week": weeks.slice(start, start + 500)}
			}, "POST");
			if (view !== activeView || generation !== view.generation || !isMealOrderList()) return;
			Object.assign(view.labels, message["Meal Planning Week"]);
			renderRows(view);
		}
	}

	const nativeRefresh = settings.refresh;
	settings.refresh = function(list) {
		nativeRefresh?.call(this, list);
		if (isMealOrderList()) refreshPresentation(list).catch(console.error);
	};
	settings.add_fields = [...new Set([...(settings.add_fields || []), "supplier_name", "custom_meal_week"])];
	frappe.router.on("change", () => {
		if (!isMealOrderList()) removeList();
	});


	settings.onload = function (list) {
		nativeLoad?.call(this, list);
		const getFilters = list.get_filters_for_args.bind(list);
		list.get_filters_for_args = () => {
			const filters = getFilters();
			if (mealList()) filters.push([list.doctype, "custom_meal_week", "is", "set"]);
			return filters;
		};

		const getSearchParams = list.get_search_params.bind(list);
		list.get_search_params = () => {
			const params = getSearchParams();
			if (mealList()) {
				params.delete("custom_meal_week", JSON.stringify(["is", "set"]));
				params.set("layout", frappe.tjyMealDesk.purchaseOrderLayout);
			}
			return params;
		};

		const getLink = list.get_form_link.bind(list);
		list.get_form_link = doc => mealList() ? frappe.tjyMealDesk.purchaseOrderLink(doc.name) : getLink(doc);
		list.$result[0].addEventListener("click", event => {
			if (!mealList() || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
			if (event.target.closest("a,button,input,label,[data-toggle=dropdown],.filterable,.select-like,.file-select,.list-row-like")) return;
			const link = event.target.closest(".list-row")?.querySelector(".list-subject a");
			if (!link) return;
			event.preventDefault();
			event.stopPropagation();
			frappe.set_route(link.pathname + link.search);
		}, true);

		const makeNew = list.make_new_doc.bind(list);
		list.make_new_doc = () => {
			if (!mealList()) return makeNew();
			frappe.prompt([{ fieldname: "week", label: "来源周食谱", fieldtype: "Link", options: "Meal Planning Week",
				reqd: 1, get_query: () => ({ filters: { docstatus: 1 } }) }],
			({ week }) => frappe.set_route("Form", "Meal Planning Week", week), "选择采购来源", "打开周食谱");
		};

		const setupColumns = list.setup_columns.bind(list);
		list.setup_columns = async fields => {
			const saved = list.list_filter?.active_layout_name;
			if (mealList() && !fields?.length && (!saved || saved === "default_layout")) {
				fields = columns.map(fieldname => ({fieldname}));
			}
			await setupColumns(fields);
			if (!mealList()) return;
			for (const column of list.columns) {
				const field = column.df?.fieldname;
				if (captions[field]) column.df = {...column.df, label: captions[field]};
			}
		};
		const beforeRefresh = list.before_refresh.bind(list);
		list.before_refresh = async () => {
			await beforeRefresh();
			const active = mealList();
			if (list._tjyMealOrderList === active) return;
			if (active || list._tjyMealOrderList) {
				list.page.set_title(active ? frappe.tjyMealDesk.purchaseOrderLayout : __(list.doctype));
				await list.setup_columns();
			}
			list._tjyMealOrderList = active;
		};
	};
})();
