(() => {
	const stylesheet = "/assets/tongjianyun/css/weekly_menu_editor.css?v=meal-week-prep-20261212.2.css";
	const decimal = new Intl.NumberFormat("zh-CN", { useGrouping: false, maximumFractionDigits: 9 });
	const amount = (value) => value == null || value === "" || !Number.isFinite(Number(value))
		? "—" : decimal.format(Number(value));
	const normalizedNet = (value) => value == null || Number(value) === 0 ? null : Number(value);
	const gramUnit = unit => ["g", "gram", "grams", "克"].includes(String(unit).toLowerCase());
	const displayUnit = unit => gramUnit(unit) ? "g" : unit;

	async function load(args) {
		const response = await frappe.call({ method: "tongjianyun.meal_portions.details", args, type: "GET" });
		if (response.exc || !response.message) throw new Error("食材用量读取失败。");
		return response.message;
	}

	function render($host, data, pending, headcount, onChange) {
		const rows = data.rows;
		if (!rows.length) {
			$host.text("暂无可查看的食材用量。");
			return;
		}
		const editable = data.adjustable && Boolean(onChange);
		const useCurrent = pending === undefined || data.composed;
		const values = new Map(rows.map((row) => [row.row, {
			gross: useCurrent ? row.gross : row.standard_gross,
			net: useCurrent ? row.net : row.standard_net,
		}]));
		for (const change of pending || []) values.set(change.row, { gross: change.gross, net: change.net });
		const units = new Set(rows.map((row) => row.uom === "g" ? "克" : row.uom));
		const unit = units.size === 1 ? units.values().next().value : "";
		let showDetails = false;
		let totals = [];
		let $totalHeading;

		function changes() {
			return rows.flatMap((row) => {
				const { gross, net } = values.get(row.row);
				const baseline = data.composed ? row : {gross:row.standard_gross, net:row.standard_net};
				return Number(gross) === Number(baseline.gross) && normalizedNet(net) === normalizedNet(baseline.net)
					? [] : [{ row: row.row, gross, net }];
			});
		}

		function updateTotals() {
			const count = headcount();
			$totalHeading.text(count == null ? "本餐合计" : `${count} 人合计`);
			for (const { row, $cell, $loss } of totals) {
				const gross = Number(values.get(row.row).gross);
				const net = Number(values.get(row.row).net);
				$loss?.text(gross >= net && net > 0 ? amount((gross - net) * 100 / gross) + "%" : "—");
				const total = count == null || !Number.isFinite(gross) || gross <= 0 ? null : gross * count;
				const kg = total >= 1000 && ["g", "克"].includes(row.uom);
				$cell.text(total == null ? "—" : `${amount(kg ? total / 1000 : total)} ${kg ? "kg" : row.uom}`);
			}
		}

		function addInput($cell, row, field, label) {
			const current = values.get(row.row);
			$("<input>", { class: "form-control input-xs", type: "number", step: "any", min: 0,
				"aria-label": `${row.name} ${label}（${row.uom}）` })
				.val(current[field] ?? "").on("input", function () {
					current[field] = this.validity.badInput ? "无效" : this.value;
					onChange(changes());
					updateTotals();
				}).appendTo($cell);
		}

		function draw() {
			$host.empty();
			const $view = $("<div>", { class: "tgy-meal-portions" }).appendTo($host);
			$("<h5>").text("本餐食材用量").appendTo($view);
			const $table = $("<table>", { class: showDetails ? "tgy-portion-expanded" : "tgy-portion-compact", "aria-label": "本餐食材用量" })
				.appendTo($("<div>", { class: "tgy-portion-scroll" }).appendTo($view));
			const $heading = $("<tr>").appendTo($("<thead>").appendTo($table));
			const columns = ["食材", unit ? `每人毛重（${unit}）` : "每人毛重"];
			if (showDetails) columns.push("标准每人毛重", "每人可食净量", "损耗率");
			for (const label of columns) {
				$("<th>", { scope: "col" }).text(label).appendTo($heading);
			}
			$totalHeading = $("<th>", { scope: "col" }).appendTo($heading);
			const $body = $("<tbody>").appendTo($table);
			totals = rows.map((row) => {
				const current = values.get(row.row);
				const $line = $("<tr>").appendTo($body);
				const $name = $("<th>", { scope: "row" }).text(row.name).appendTo($line);
				if (!unit) $("<small>").text(row.uom).appendTo($name);
				const $gross = $("<td>").appendTo($line);
				if (editable) addInput($gross, row, "gross", "本餐每人毛重");
				else $gross.text(amount(current.gross));
				if (showDetails) {
					const $standard = $("<td>").text(amount(row.standard_gross)).appendTo($line);
					if (row.standard_net) $("<small>").text(`净 ${amount(row.standard_net)}`).appendTo($standard);
					const $net = $("<td>").appendTo($line);
					if (editable) addInput($net, row, "net", "每人可食净量");
					else $net.text(amount(current.net));
				}
				const $loss = showDetails ? $("<td>").appendTo($line) : null;
				return { row, $cell: $("<td>").appendTo($line), $loss };
			});
			updateTotals();
			const $actions = $("<div>", { class: "tgy-portion-actions" }).appendTo($view);
			let $restore;
			if (editable) {
				$restore = $("<button>", { type: "button", class: "tgy-portion-link" }).text("恢复标准用量").on("click", () => {
					for (const row of rows) values.set(row.row, {
						gross: row.standard_gross ?? row.gross,
						net: row.standard_gross == null ? row.net : row.standard_net,
					});
					onChange(changes());
					draw().restore.trigger("focus");
				}).appendTo($actions);
			}
			const $more = $("<button>", { type: "button", class: "tgy-portion-link tgy-portion-more", "aria-expanded": String(showDetails) })
				.text(showDetails ? "收起标准用量与净量" : "标准用量与净量").on("click", () => {
					showDetails = !showDetails;
					draw().more.trigger("focus");
				}).appendTo($actions);
			return { restore: $restore, more: $more };
		}

		draw();
		return updateTotals;
	}

	function openEditor({dish, dishArt, period, load, save}) {
		const dialog = new frappe.ui.Dialog({
			title: "编辑食材带量", centered: true, static: true, no_submit_on_enter: true,
			fields: [{fieldname:"editor", fieldtype:"HTML"}],
			primary_action_label: "保存带量",
			async primary_action() {
				if (saving || !canSave()) return;
				saving = true;
				request += 1;
				setSaving(true);
				try {
					await save(serialize(), () => {
						dialog.hide();
						frappe.show_alert({message:"本餐食材带量已保存", indicator:"green"});
					});
				} catch {
					// Frappe displays the validation message and keeps the editor open.
				} finally {
					saving = false;
					setSaving(false);
				}
			},
			secondary_action_label: "取消",
			secondary_action() { if (!saving) dialog.hide(); },
		});
		const $body = dialog.fields_dict.editor.$wrapper;
		const $save = dialog.get_primary_btn();
		const $cancel = dialog.get_secondary_btn();
		const $close = dialog.get_close_btn().show();
		const draftRows = () => rows.map(({ingredient, gross, net}) => ({...ingredient, gross:gross.val(), net:net.val()}));
		let data, rows = [], initial, $feedback, $restore, $metricValues, $ingredients, $addIngredient;
		let closed = false;
		let saving = false;
		let request = 0;

		const node = ($parent, tag, cls, text = "") => $("<" + tag + ">", {class:cls}).text(text).appendTo($parent);
		const icon = ($parent, name) => $("<span>", {class:"tgy-portion-modal-icon", "aria-hidden":"true"})
			.html(frappe.utils.icon(name, "sm")).appendTo($parent);

		dialog.$wrapper.addClass("tgy-portion-modal").one("hide.bs.modal", () => { closed = true; });
		node(dialog.header.find(".title-section"), "p", "tgy-portion-modal-subtitle", "调整菜品在本餐的食材和用量。");
		icon(dialog.header, "utensils").addClass("tgy-portion-modal-heading-icon");
		const $scope = node(dialog.custom_actions, "div", "tgy-portion-modal-scope");
		icon($scope, "shield-check");
		node($scope, "span", "", "本次修改适用餐次 · " + period);
		$save.prop("disabled", true);
		$body.text("正在读取食材用量…");
		dialog.show();
		load().then(result => {
			if (!closed) draw(result);
		}).catch(() => {
			if (!closed) $body.text("食材用量读取失败，请关闭弹窗后重试。");
		});

		function setSaving(active) {
			$cancel.prop("disabled", active);
			$close.prop("disabled", active);
			for (const row of rows) {
				row.gross.prop("disabled", active);
				row.net.prop("disabled", active);
			}
			$restore?.prop("disabled", active || !data?.adjustable);
			$addIngredient?.prop("disabled", active);
			$ingredients?.find("button").prop("disabled", active);
			$save.prop("disabled", active || !canSave());
		}

		function serialize() {
			if (data?.composable) return JSON.stringify({[dish.bom]:{ingredients:draftRows().map(row => ({
				row:row.row, gross:Number(row.gross), net:normalizedNet(row.net),
			}))}});
			const changes = rows.flatMap(({ingredient, gross, net}) => {
				const weight = Number(gross.val());
				const edible = normalizedNet(net.val());
				return weight === Number(ingredient.standard_gross) && edible === normalizedNet(ingredient.standard_net)
					? [] : [{row:ingredient.row, gross:weight, net:edible}];
			});
			return JSON.stringify({[dish.bom]:changes});
		}

		function issue() {
			if (!rows.length) return "请为菜品保留至少一种食材。";
			for (const {ingredient, gross, net} of rows) {
				const weight = Number(gross.val());
				const edible = normalizedNet(net.val());
				if (gross[0].validity.badInput || !Number.isFinite(weight) || weight <= 0 || weight >= 10 ** 12)
					return ingredient.name + "的本次毛重超出可用范围。";
				if (net[0].validity.badInput || (edible !== null && (!Number.isFinite(edible) || edible < 0 || edible > weight)))
					return ingredient.name + "的可食净量须在 0 与毛重之间。";
				if (gross[0].validity.stepMismatch || net[0].validity.stepMismatch)
					return ingredient.name + "的小数位数超出配方精度。";
			}
			return "";
		}

		function canSave() {
			return Boolean(data?.adjustable && data.headcount > 0 && rows.length && !issue() && serialize() !== initial);
		}

		const queuePreview = frappe.utils.debounce(async (token, payload) => {
			if (closed || token !== request) return;
			try {
				const result = await load(payload);
				if (!closed && token === request) paintMetrics(result.metrics);
			} catch {
				if (!closed && token === request) paintMetrics([], "预览暂不可用");
			}
		}, 300);

		function refreshValues() {
			for (const {ingredient, gross, total} of rows) {
				total.text(formatTotal(Number(gross.val()) * data.headcount, ingredient.uom));
			}
			const error = data.adjustable && issue();
			$feedback.text(error || "").toggle(Boolean(error));
			$save.prop("disabled", saving || !canSave());
			const token = ++request;
			if (error) return paintMetrics([], "请核对用量");
			if (!data.adjustable || serialize() === initial) return paintMetrics(data.metrics);
			paintMetrics([], "正在计算…");
			queuePreview(token, serialize());
		}

		function formatTotal(total, unit) {
			if (!Number.isFinite(total) || total <= 0) return "—";
			return total >= 1000 && gramUnit(unit)
				? (total / 1000).toLocaleString("zh-CN", {minimumFractionDigits:2, maximumFractionDigits:3}) + " kg"
				: amount(total) + " " + displayUnit(unit);
		}

		function paintMetrics(metrics = [], pending) {
			const values = new Map(metrics.map(metric => [metric.key, metric]));
			for (const [$value, key] of $metricValues) {
				const metric = values.get(key);
				const readable = metric?.total > 0 && metric.covered === metric.total && metric.value != null;
				$value.text(pending || (readable ? Number(metric.value).toLocaleString("zh-CN", {
					maximumFractionDigits:2,
				}) + " " + metric.unit : "资料待补"));
			}
		}

		function makeInput($cell, ingredient, field, label) {
			const $line = node($cell, "div", "tgy-portion-modal-number");
			const precision = ingredient[field + "_precision"];
			const step = Number.isInteger(precision) ? 10 ** -precision : "any";
			const $input = $("<input>", {type:"number", min:0, step, class:"form-control",
				"aria-label":ingredient.name + label}).val(ingredient[field] ?? "")
				.prop("disabled", !data.adjustable).on("input", refreshValues).appendTo($line);
			node($line, "span", "", displayUnit(ingredient.uom));
			return $input;
		}

		function drawRows(ingredients) {
			if ($addIngredient?.attr("aria-expanded") === "true") $addIngredient.trigger("click");
			$ingredients.empty();
			rows = ingredients.map(ingredient => {
				const $row = node($ingredients, "tr", "");
				const $ingredient = node($row, "th", "", "").attr("scope", "row");
				const $item = node($ingredient, "div", "tgy-portion-modal-ingredient");
				if (/^\/(?:files|private\/files|assets)\/[^/]/.test(ingredient.image || "")) {
					const $image = $("<img>", {src:ingredient.image, alt:""}).appendTo($item);
					$image.on("error", () => $image.remove());
				}
				node($item, "span", "", ingredient.name);
				const standard = ingredient.standard_gross == null ? "—" : amount(ingredient.standard_gross) + " " + displayUnit(ingredient.uom);
				node($row, "td", "", standard);
				const gross = makeInput(node($row, "td", ""), ingredient, "gross", "本次每人毛重");
				const net = makeInput(node($row, "td", "tgy-portion-modal-net"), ingredient, "net", "每人可食净量");
				const total = node($row, "td", "");
				if (data.composable) {
					const $remove = $("<button>", {type:"button", class:"tgy-portion-modal-remove",
						title:"删除食材", "aria-label":"删除食材 " + ingredient.name})
						.appendTo(node($row, "td", "tgy-portion-modal-action"));
					icon($remove, "trash-2");
					$remove.on("click", () => {
						const index = $row.index();
						drawRows(draftRows().filter(row => row.row !== ingredient.row));
						refreshValues();
						const $next = $ingredients.find(".tgy-portion-modal-remove").eq(Math.min(index, rows.length - 1));
						($next.length ? $next : $addIngredient).trigger("focus");
					});
				}
				return {ingredient, gross, net, total};
			});
		}

		function createIngredientPicker() {
			$addIngredient = $("<button>", {type:"button", class:"btn btn-default tgy-portion-modal-add",
				"aria-expanded":"false"}).appendTo($body);
			icon($addIngredient, "plus");
			node($addIngredient, "span", "", "添加食材");
			const $picker = node($body, "section", "tgy-portion-ingredient-picker").hide();
			const $search = $("<input>", {type:"search", class:"form-control", placeholder:"搜索标准食材库",
				"aria-label":"搜索标准食材库"}).appendTo($picker);
			const $result = node($picker, "div", "tgy-portion-ingredient-results").attr("aria-live", "polite");
			let ticket = 0;
			const update = frappe.utils.debounce(() => {
				if (!closed && $addIngredient.attr("aria-expanded") === "true") search();
			}, 250);
			$search.on("input", () => {
				ticket += 1;
				$result.text("正在查找…");
				update();
			});
			$addIngredient.on("click", () => {
				const open = $addIngredient.attr("aria-expanded") !== "true";
				$addIngredient.attr("aria-expanded", String(open));
				$picker.toggle(open);
				if (open) {
					$search.trigger("focus");
					search();
				} else {
					ticket += 1;
				}
			});

			async function search(start = 0) {
				const own = ++ticket;
				$result.text("正在查找…");
				try {
					const {message} = await frappe.call({method:"tongjianyun.meal_portions.ingredient_options",
						type:"GET", args:{search:$search.val(), start, week_name:data.week_name || ""}});
					if (closed || own !== ticket) return;
					$result.empty();
					if (!message.rows.length) node($result, "p", "", "没有找到符合条件的标准食材。");
					const selected = new Set(rows.map(row => row.ingredient.item));
					for (const ingredient of message.rows) {
						const $choice = $("<button>", {type:"button", class:"btn btn-default tgy-portion-ingredient-choice"})
							.text(ingredient.name + " · " + displayUnit(ingredient.uom) + (selected.has(ingredient.item) ? " · 已添加" : ""))
							.prop("disabled", selected.has(ingredient.item)).appendTo($result);
						$choice.on("click", () => {
							const current = draftRows();
							if (saving || current.some(row => row.item === ingredient.item)) return;
							const original = data.standard_rows.find(row => row.item === ingredient.item);
							drawRows([...current, original || {...ingredient, gross:"", net:""}]);
							refreshValues();
							rows.at(-1).gross.trigger("focus");
						});
					}
					if (start) $("<button>", {type:"button", class:"btn btn-default"}).text("上一页").appendTo($result)
						.on("click", () => search(Math.max(0, start - message.page_size)));
					if (message.has_more) $("<button>", {type:"button", class:"btn btn-default"}).text("下一页").appendTo($result)
						.on("click", () => search(start + message.page_size));
				} catch {
					if (!closed && own === ticket) $result.text("标准食材库读取失败。");
				}
			}
		}

		function draw(result) {
			data = result;
			$body.empty();
			const $card = node($body, "section", "tgy-portion-modal-dish");
			dishArt(node($card, "div", "tgy-portion-modal-photo"), dish, true);
			const $copy = node($card, "div", "tgy-portion-modal-dish-copy");
			const $name = node($copy, "div", "tgy-portion-modal-dish-name");
			node($name, "h3", "", dish.name);
			if (dish.category) node($name, "span", "tgy-portion-modal-category", dish.category);
			node($copy, "div", "tgy-portion-modal-period", period);
			if (data.standard_recipe) {
				const $recipe = node($copy, "div", "tgy-portion-modal-recipe");
				node($recipe, "span", "", "标准配方 · " + data.standard_recipe);
				$("<a>", {href:frappe.utils.get_form_link("BOM", data.standard_recipe, false, null, {layout:"标准菜品"}),
					target:"_blank", rel:"noopener"}).text("查看配方").appendTo($recipe);
			}
			const $count = node($card, "div", "tgy-portion-modal-headcount");
			const $countLabel = node($count, "div", "");
			icon($countLabel, "users");
			node($countLabel, "span", "", "本次供餐人数");
			node($count, "strong", "", data.headcount + " 人");

			const $heading = node($body, "header", "tgy-portion-modal-section-head");
			node($heading, "h4", "", "食材用量明细");
			const $tools = node($heading, "div", "tgy-portion-modal-tools");
			const $netToggle = $("<button>", {type:"button", class:"btn btn-default", "aria-expanded":"false"})
				.text("显示可食净量").appendTo($tools);
			$restore = $("<button>", {type:"button", class:"btn btn-default"}).appendTo($tools);
			icon($restore, "rotate-ccw");
			node($restore, "span", "", data.composable ? "恢复标准食材和用量" : "恢复标准用量");
			$restore.prop("disabled", !data.adjustable).on("click", () => {
				if (data.composable) {
					drawRows(data.standard_rows);
					return refreshValues();
				}
				for (const {ingredient, gross, net} of rows) {
					gross.val(ingredient.standard_gross);
					net.val(ingredient.standard_net ?? "");
				}
				refreshValues();
			});
			$feedback = node($body, "p", "tgy-portion-modal-error").attr("role", "status").hide();
			const $table = $("<table>", {class:"tgy-portion-modal-table", "aria-label":"食材用量明细"})
				.appendTo(node($body, "div", "tgy-portion-modal-scroll"));
			const $head = node(node($table, "thead", ""), "tr", "");
			for (const [label, cls] of [["食材名称",""], ["标准用量（每人）",""], ["本次用量（每人）",""],
				["可食净量（每人）","tgy-portion-modal-net"], ["预计总量（" + data.headcount + " 人）",""],
				...(data.composable ? [["操作","tgy-portion-modal-action"]] : [])]) {
				node($head, "th", cls, label).attr("scope", "col");
			}
			$ingredients = node($table, "tbody", "");
			drawRows(data.rows);
			if (data.composable) createIngredientPicker();
			$netToggle.on("click", () => {
				$table.toggleClass("is-showing-net");
				const visible = $table.hasClass("is-showing-net");
				$netToggle.attr("aria-expanded", String(visible)).text(visible ? "收起可食净量" : "显示可食净量");
			});
			if (!data.rows.length) node($body, "p", "tgy-portion-modal-note", "暂无可查看的食材用量。");
			else if (!data.adjustable) node($body, "p", "tgy-portion-modal-note", "此配方的用量请在标准配方中修订。");
			const $preview = node($body, "section", "tgy-portion-modal-preview");
			const $previewTitle = node($preview, "header", "tgy-portion-modal-section-head");
			node($previewTitle, "h4", "", "本次营养数据预览（每人份）");
			$metricValues = [["energy","能量","flame"], ["protein","蛋白质","activity"],
				["fat","脂肪","droplet"], ["carbohydrate","碳水化合物","wheat"]].map(([key, label, symbol]) => {
				const $metric = node($preview, "div", "tgy-portion-modal-metric");
				icon($metric, symbol);
				const $value = node($metric, "div", "");
				node($value, "span", "", label);
				return [node($value, "strong", "").attr("data-nutrient", key), key];
			});
			initial = serialize();
			refreshValues();
		}
		return dialog;
	}

	window.tjyMealPortions = { stylesheet, load, render, openEditor };
})();
