(() => {
	const type = "Tongjianyun Canteen Staffing Rule";
	const meals = ["早餐", "早点", "午餐", "午点", "晚餐"];
	const sections = [
		["assignment_section", "users", "设置岗位的所属园所、食堂、部门及班次信息。"],
		["days_section", "calendar-days", "设置岗位配置的生效时间与适用范围。"],
		["optional_section", "sliders-horizontal", "配置值勤地点、餐次覆盖及时段（可选）。"],
	];
	const icons = {company:"building-2", canteen_name:"utensils", department:"network", designation:"user-round",
		shift_type:"calendar", start_date:"calendar-days", end_date:"calendar-days", day_scope:"calendar-days",
		shift_location:"map-pin", kitchen_warehouse:"warehouse", coverage_start:"clock", coverage_end:"clock"};
	const editable = frm => frm.doc.docstatus === 0 && !frm.read_only &&
		Boolean(frm.is_new() ? frm.perm?.[0]?.create : frm.perm?.[0]?.write);
	const mark = name => $('<span class="tjy-staff-icon" aria-hidden="true">').html(frappe.utils.icon(name, "md"));
	const action = (label, fn) => $('<button type="button">').text(label).on("click", fn);

	function utility(control, className) {
		let box = control.$wrapper.children("." + className);
		if (!box.length) box = $("<div>").addClass(className).appendTo(control.$wrapper);
		return box;
	}

	function renderSummary(frm) {
		const header = $(frm.wrapper).find(".tjy-staff-header");
		const doc = frm.doc, today = frappe.datetime.get_today();
		const state = !doc.docstatus ? "草稿" : doc.docstatus === 2 ? "已取消" :
			today < doc.start_date ? "待生效" : today > doc.end_date ? "已到期" : "执行中";
		header.find("h2").text(frm.is_new() ? "新建食堂岗位配置" : "食堂岗位配置");
		header.find(".tjy-staff-state").text(state).attr("data-state", state);
		header.find("[data-summary=canteen]").text(doc.canteen_name || "待选择");
		header.find("[data-summary=count]").text(doc.minimum_staff > 0 ? doc.minimum_staff + " 人" : "待填写");
		$(frm.wrapper).find(".tjy-staff-stepper button").first().prop("disabled", Number(doc.minimum_staff) <= 1);
	}

	function buildLayout(frm) {
		const first = frm.layout.sections_dict.assignment_section.wrapper;
		if (first.parent().is(".tjy-staff-grid")) return;
		const header = $('<header class="tjy-staff-header">').insertBefore(first).append(mark("users"));
		const copy = $('<div class="tjy-staff-copy">').appendTo(header);
		copy.append($("<h2>"), $("<p>").text("配置食堂岗位、班次、执行日期及值勤要求，用于排班和到岗核对。"));
		for (const [key, symbol, label] of [["canteen","building-2","所属食堂"],["count","users","每班最低人数"]]) {
			const fact = $('<div class="tjy-staff-fact">').appendTo(header);
			fact.append($("<span>").append(mark(symbol),document.createTextNode(label)), $("<strong>").attr("data-summary",key));
		}
		header.append($('<span class="tjy-staff-state">'));
		const grid = $('<div class="tjy-staff-grid">').insertAfter(header);
		for (const [name, symbol, description] of sections) {
			const section = frm.layout.sections_dict[name].wrapper.appendTo(grid);
			const head = section.children(".section-head").empty().append(mark(symbol));
			head.append($("<div>").append($("<h3>").text(frm.fields_dict[name].df.label),$("<p>").text(description)));
		}
		$('<footer class="tjy-staff-footer">').insertAfter(grid);
	}

	function renderMeals(frm) {
		const field = frm.fields_dict.meal_type;
		if (!field.$input?.length) return;
		const area = field.$wrapper.find(".control-input").first();
		let picker = area.children(".tjy-staff-meals");
		if (!picker.length) {
			picker = $('<details class="tjy-staff-meals">').appendTo(area);
			picker.append($("<summary>").attr("aria-label","覆盖餐次（可多选）").append(mark("utensils"), $("<span>"), mark("chevron-down")));
			const choices = $('<div class="tjy-staff-options" role="group" aria-label="覆盖餐次">').appendTo(picker);
			for (const meal of meals) {
				const input = $('<input type="checkbox">').val(meal);
				choices.append($("<label>").append(input, document.createTextNode(meal)));
			}
			choices.on("change", "input", () => {
				const selected = choices.find("input:checked").map((_, el) => el.value).get();
				return frm.set_value("meal_type", selected.length === meals.length ? "全天五餐" : selected.join("、"));
			});
			picker.on("focusout", e => {
				if (!picker[0].contains(e.relatedTarget)) picker.prop("open", false);
			}).on("keydown", e => {
				if (e.key === "Escape") { picker.prop("open", false); picker.children("summary").trigger("focus"); }
			});
		}
		const value = frm.doc.meal_type || "";
		const selected = value === "全天五餐" ? meals : value.split("、");
		picker.find("input").each((_, el) => { el.checked = selected.includes(el.value); });
		picker.find("summary > span:not(.tjy-staff-icon)").text(value || "请选择覆盖餐次（可多选）");
		picker.attr("data-empty", String(!value)).toggle(editable(frm));
		field.$input.toggle(false);
	}

	function controls(frm) {
		for (const [name,symbol] of Object.entries(icons)) {
			const field = frm.fields_dict[name], input = field.$input;
			if (!input?.length) continue;
			const area = field.$wrapper.find(".control-input").first().addClass("tjy-staff-input");
			if (!area.children(".tjy-staff-icon").length) area.prepend(mark(symbol));
			if (!input.attr("placeholder") && ["Link","Date","Time"].includes(field.df.fieldtype)) {
				input.attr("placeholder", field.df.fieldtype === "Time" ? "选择时间" : "请选择" + field.df.label);
			}
		}
		const count = frm.fields_dict.minimum_staff;
		if (count.$input?.length && !count.$input.parent().is(".tjy-staff-stepper")) {
			const group = count.$input.wrap('<div class="tjy-staff-stepper">').parent();
			for (const [step,label] of [[-1,"减少一人"],[1,"增加一人"]]) {
				const button = action(step < 0 ? "−" : "+", () => {
					if (editable(frm)) return frm.set_value("minimum_staff", Math.max(1,(Number(frm.doc.minimum_staff) || 0) + step));
				}).attr("aria-label",label);
				if (step < 0) group.prepend(button); else group.append(button);
			}
			$('<span class="tjy-staff-unit">').text("人/班").insertAfter(group);
		}
		const shortcuts = utility(frm.fields_dict.day_scope,"tjy-staff-dates").toggle(editable(frm));
		if (!shortcuts.children().length) {
			shortcuts.append($("<strong>").append(mark("zap"),document.createTextNode("快捷设置")));
			for (const [label,end] of [
				["至当月底", start => frappe.datetime.add_days(frappe.datetime.add_months(start.slice(0,7) + "-01",1),-1)],
				["三个月", start => frappe.datetime.add_days(frappe.datetime.add_months(start,3),-1)],
			]) shortcuts.append(action(label, () => frm.doc.start_date ? frm.set_value("end_date",end(frm.doc.start_date)) : frm.fields_dict.start_date.set_focus()));
		}
		const field = frm.fields_dict.remarks;
		if (field.$input?.length) {
			const counter = utility(field,"tjy-staff-counter").toggle(editable(frm));
			const update = () => {
				const length = Array.from(field.$input.val() || "").length;
				counter.text(length + " / 200").attr("data-over", String(length > 200));
			};
			field.$input.attr("placeholder","请输入备注（不超过200字）").off("input.staffCount").on("input.staffCount",update);
			update();
		}
		renderMeals(frm);
	}

	function leave(frm) {
		const back = () => frappe.set_route("List",type);
		if (!frm.is_dirty() && !frm.is_new()) return back();
		frappe.confirm("放弃本次未保存的修改并返回列表？", async () => {
			if (frm.is_new()) frappe.model.clear_doc(type, frm.doc.name);
			else await frm.reload_doc();
			back();
		});
	}

	function save(frm, btn, activate) {
		const submit = () => frm.savesubmit(btn);
		if (!frm.is_new() && !frm.is_dirty()) {
			if (activate) return submit();
			return frappe.show_alert("草稿已保存");
		}
		return frm.save("Save", result => {
			if (!result?.exc && activate) frappe.after_ajax(() => {
				if (cur_frm === frm && !frm.is_new() && !frm.is_dirty() && frm.doc.docstatus === 0) submit();
			});
		}, btn);
	}

	function footer(frm) {
		const guided = editable(frm) && !frm.toolbar.has_workflow();
		frm.$wrapper.toggleClass("tjy-staff-guided",guided);
		const bar = $(frm.wrapper).find(".tjy-staff-footer").empty().toggle(guided);
		if (!guided) return;
		bar.append(action("取消", () => leave(frm)),action("保存草稿", e => save(frm,e.currentTarget,false)).addClass("is-draft"));
		if (frm.perm?.[0]?.submit) {
			bar.append(action("保存并启用", e => save(frm,e.currentTarget,true)).addClass("is-enable").prepend(mark("check")));
		}
	}

	async function shiftHours(frm) {
		const doc = frm.doc, name = doc.shift_type;
		const field = frm.fields_dict.shift_type;
		let note = field.$wrapper.find(".tjy-staff-hours");
		if (!note.length) note = $('<span class="tjy-staff-hours">');
		const target = editable(frm) ? field.$wrapper.find(".control-input").first() : field.$wrapper;
		note.appendTo(target).hide();
		if (!name) return;
		const {message} = await frappe.call({method:"tongjianyun.tongjianyun.doctype.tongjianyun_canteen_staffing_rule.tongjianyun_canteen_staffing_rule.shift_hours",
			type:"GET", args:{shift_type:name}});
		if (frm.doc === doc && doc.shift_type === name && message?.length === 2) note.text(message.join(" – ")).show();
	}

	async function suggestCanteens(frm) {
		const doc = frm.doc, company = doc.company;
		const field = frm.fields_dict.canteen_name;
		if (!field.$input?.length || !editable(frm)) return;
		let options = field.$wrapper.find("datalist");
		if (!options.length) {
			const id = frappe.dom.get_unique_id();
			field.$input.attr("list", id);
			options = $("<datalist>").attr("id", id).appendTo(field.$wrapper);
		}
		options.empty();
		if (!company || !frappe.model.can_read("Tongjianyun Canteen")) return;
		const rows = await frappe.db.get_list("Tongjianyun Canteen", {fields:["canteen_name"],
			filters:{company, disabled:0}, order_by:"canteen_name asc", limit:0});
		if (frm.doc !== doc || doc.company !== company) return;
		const names = [...new Set(rows.map(row => row.canteen_name).filter(Boolean))];
		for (const name of names) $("<option>").val(name).appendTo(options);
		if (frm.is_new() && !doc.canteen_name && names.length === 1) await frm.set_value("canteen_name", names[0]);
	}

	async function showShiftHint(frm) {
		const doc = frm.doc;
		const hint = utility(frm.fields_dict.shift_type, "tjy-staff-hint").hide();
		if (!editable(frm) || doc.shift_type) return;
		const {message} = await frappe.call({method:"frappe.desk.search.search_link",
			args:{doctype:"Shift Type", txt:"", reference_doctype:type, page_length:1}});
		if (frm.doc !== doc || doc.shift_type) return;
		if (message?.length) {
			if (message.length === 1 && message[0].value) {
				hint.empty().append(action("选择班次 · " + message[0].value, () => frm.set_value("shift_type", message[0].value))
					.addClass("btn btn-xs btn-default")).show();
			}
			return;
		}
		const allowed = frappe.model.can_create("Shift Type");
		hint.empty().text(allowed ? "暂无可选班次。" : "暂无可选班次，请人事管理员建立班次或核对可见范围。").show();
		if (allowed) {
			hint.append(action("新建班次", () => {
				frappe.ui.form.make_quick_entry("Shift Type", (shift) => {
					if (frm.doc === doc && !doc.shift_type && shift?.name) frm.set_value("shift_type", shift.name);
				});
			}).addClass("btn btn-xs btn-default"));
		}
		hint.append(action("重新检查", () => showShiftHint(frm)).addClass("btn btn-xs btn-default"));
		hint.append($("<div>").text("建立班次 → 保存并启用岗位 → 提交人员排班 → 核对健康证"));
	}


	frappe.ui.form.on(type, {
		setup(frm) {
			frm.set_query("department", () => ({filters:{company:frm.doc.company || "", disabled:0}}));
			frm.set_query("kitchen_warehouse", () => ({filters:{company:frm.doc.company || "", disabled:0, is_group:0}}));
		},
		onload(frm) { frm._staffCompany = frm.doc.company; },
		async refresh(frm) {
			$(frm.wrapper).addClass("tjy-staff-form");
			buildLayout(frm); controls(frm); renderSummary(frm); footer(frm);
			if (frm.is_new() && !frm.doc.company && frappe.model.can_read("Company")) {
				const doc = frm.doc;
				const rows = await frappe.db.get_list("Company", {fields:["name"], limit:2});
				if (doc === frm.doc && !doc.company && rows.length === 1) await frm.set_value("company", rows[0].name);
			}
			await Promise.all([suggestCanteens(frm), showShiftHint(frm), shiftHours(frm)]);
		},
		async company(frm) {
			const previous = frm._staffCompany;
			frm._staffCompany = frm.doc.company;
			if (previous && previous !== frm.doc.company) await frm.set_value({canteen_name:"",department:"",kitchen_warehouse:""});
			return suggestCanteens(frm);
		},
		canteen_name:renderSummary, minimum_staff:renderSummary, start_date:renderSummary, end_date:renderSummary,
		shift_type(frm) {
			frm.fields_dict.shift_type.$wrapper.find(".tjy-staff-hint").hide();
			return frm.doc.shift_type ? shiftHours(frm) : Promise.all([shiftHours(frm),showShiftHint(frm)]);
		},
		meal_type:renderMeals,
		validate(frm) {
			const d = frm.doc;
			if (Boolean(d.coverage_start) !== Boolean(d.coverage_end)) frappe.throw("请同时填写覆盖开始和结束时间。");
			if (Boolean(d.kitchen_warehouse) !== Boolean(d.meal_type)) frappe.throw("统计供餐负荷时，请同时选择厨房仓和餐次。");
		},
	});
})();
