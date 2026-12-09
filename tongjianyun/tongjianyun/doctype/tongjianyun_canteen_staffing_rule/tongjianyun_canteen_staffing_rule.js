(() => {
	const type = "Tongjianyun Canteen Staffing Rule";
	const editable = frm => frm.doc.docstatus === 0 && !frm.read_only &&
		Boolean(frm.is_new() ? frm.perm?.[0]?.create : frm.perm?.[0]?.write);
	const mark = name => $('<span class="tjy-staff-icon" aria-hidden="true">').html(frappe.utils.icon(name, "md"));

	function renderSummary(frm) {
		const first = frm.layout.sections_dict.assignment_section?.wrapper;
		if (!first?.length) return;
		let header = first.prev(".tjy-staff-header");
		if (!header.length) {
			header = $('<header class="tjy-staff-header">').insertBefore(first);
			header.append(mark("users"));
			const copy = $('<div class="tjy-staff-copy">').appendTo(header);
			$("<h2>").text("食堂岗位配置").appendTo(copy);
			$("<p>").appendTo(copy);
			$('<span class="tjy-staff-state">').appendTo(header);
		}
		const doc = frm.doc;
		const today = frappe.datetime.get_today();
		const state = !doc.docstatus ? "草稿" : doc.docstatus === 2 ? "已取消" :
			today < doc.start_date ? "待生效" : today > doc.end_date ? "已到期" : "执行中";
		header.find(".tjy-staff-state").text(state).attr("data-active", state === "执行中");
		const summary = [doc.canteen_name, doc.designation, doc.shift_type,
			doc.minimum_staff > 0 ? "每班至少 " + doc.minimum_staff + " 人" : ""].filter(Boolean);
		header.find("p").text(summary.length > 1 ? summary.join(" · ") : "选择食堂、岗位和班次，设置每班需要的人数。");
	}

	function utility(control, className) {
		let box = control.$wrapper.children("." + className);
		if (!box.length) box = $("<div>").addClass(className).appendTo(control.$wrapper);
		return box;
	}

	function decorate(frm) {
		$(frm.wrapper).addClass("tjy-staff-form");
		for (const [name, symbol] of [["assignment_section", "users"], ["days_section", "calendar-days"], ["optional_section", "sliders-horizontal"]]) {
			const head = frm.layout.sections_dict[name]?.wrapper.children(".section-head");
			if (head?.length && !head.children(".tjy-staff-icon").length) head.prepend(mark(symbol));
		}
		const count = frm.fields_dict.minimum_staff;
		if (count.$input?.length && !count.$input.parent().is(".tjy-staff-stepper")) {
			const group = count.$input.wrap('<div class="tjy-staff-stepper">').parent();
			for (const [step, label] of [[-1, "减少一人"], [1, "增加一人"]]) {
				const button = $('<button type="button">').attr("aria-label", label).text(step < 0 ? "−" : "+");
				if (step < 0) group.prepend(button); else group.append(button);
				button.on("click", () => {
					if (editable(frm)) return frm.set_value("minimum_staff", Math.max(1, (Number(frm.doc.minimum_staff) || 0) + step));
				});
			}
		}
		const shortcuts = utility(frm.fields_dict.end_date, "tjy-staff-dates").toggle(editable(frm));
		if (!shortcuts.children().length) {
			for (const [label, end] of [
				["至当月底", start => frappe.datetime.add_days(frappe.datetime.add_months(start.slice(0, 7) + "-01", 1), -1)],
				["三个月", start => frappe.datetime.add_days(frappe.datetime.add_months(start, 3), -1)],
			]) {
				$('<button type="button">').text(label).appendTo(shortcuts).on("click", () => {
					if (!frm.doc.start_date) return frm.fields_dict.start_date.set_focus();
					return frm.set_value("end_date", end(frm.doc.start_date));
				});
			}
		}
		const section = frm.layout.sections_dict.optional_section;
		if ([ "shift_location", "coverage_start", "coverage_end", "kitchen_warehouse", "meal_type", "remarks", "amended_from" ]
			.some(key => Boolean(frm.doc[key]))) section?.collapse(false);
		renderSummary(frm);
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
		if (frm.doc !== doc || doc.shift_type || message?.length) return;
		hint.text(frappe.model.can_create("Shift Type") ? "尚无可选班次。点击班次输入框可新建班次。" :
			"尚无可选班次，请联系人事管理员建立班次。").show();
	}

	frappe.ui.form.on(type, {
		setup(frm) {
			frm.set_query("department", () => ({filters:{company:frm.doc.company || "", disabled:0}}));
			frm.set_query("kitchen_warehouse", () => ({filters:{company:frm.doc.company || "", disabled:0, is_group:0}}));
		},
		onload(frm) { frm._staffCompany = frm.doc.company; },
		async refresh(frm) {
			decorate(frm);
			if (frm.is_new() && !frm.doc.company && frappe.model.can_read("Company")) {
				const doc = frm.doc;
				const rows = await frappe.db.get_list("Company", {fields:["name"], limit:2});
				if (doc === frm.doc && !doc.company && rows.length === 1) await frm.set_value("company", rows[0].name);
			}
			await Promise.all([suggestCanteens(frm), showShiftHint(frm)]);
		},
		async company(frm) {
			const previous = frm._staffCompany;
			frm._staffCompany = frm.doc.company;
			if (previous && previous !== frm.doc.company) {
				await frm.set_value({canteen_name:"", department:"", kitchen_warehouse:""});
			}
			return suggestCanteens(frm);
		},
		canteen_name:renderSummary, designation:renderSummary,
		shift_type(frm) {
			frm.fields_dict.shift_type.$wrapper.find(".tjy-staff-hint").hide();
			renderSummary(frm);
		},
		minimum_staff:renderSummary, start_date:renderSummary, end_date:renderSummary,
		validate(frm) {
			const doc = frm.doc;
			const issue = Boolean(doc.coverage_start) !== Boolean(doc.coverage_end) ? "请同时填写覆盖开始和结束时间。" :
				Boolean(doc.kitchen_warehouse) !== Boolean(doc.meal_type) ? "统计供餐负荷时，请同时选择厨房仓和餐次。" : "";
			if (issue) {
				frm.layout.sections_dict.optional_section.collapse(false);
				frappe.throw(issue);
			}
		},
	});
})();
