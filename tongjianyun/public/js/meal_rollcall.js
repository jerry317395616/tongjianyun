;(() => {
	// Link fields can load Student metadata before the first visit to its list.
	for (const dt of ["Student", "Student Attendance"]) {
		const settings = frappe.listview_settings[dt] ||= {};
		if (settings.tjyRollcall) continue;
		settings.tjyRollcall = true;
		const previous = settings.onload;
		settings.onload = function (list) {
			previous?.call(this, list);
			if (!["童健云管理员", "班级教师", "教务主任"].some(role => frappe.user.has_role(role))) return;
			list.page.add_inner_button("供餐点名与请假", () => open(list));
		};
	}

	async function open(list) {
		const call = (method, args) => frappe.xcall("tongjianyun.meal_rollcall." + method, args);
		const esc = x => frappe.utils.escape_html(String(x ?? ""));
		const schools = await call("schools", {});
		if (!schools.length) return frappe.msgprint("当前账号没有可点名的学校和供餐班级。");
		let selected;
		try { selected = JSON.parse(sessionStorage.getItem(`tjy-meal-home/${frappe.session.user}`))?.company; } catch {}
		const initial = schools.includes(selected) ? selected : schools.length === 1 ? schools[0] : "";
		let generation = 0, rows = [], busy = false;
		const dlg = new frappe.ui.Dialog({
			title: "供餐点名与整日请假", size: "large",
			fields: [
				{fieldtype:"Select", fieldname:"company", label:"学校", options:schools.length === 1 ? schools : ["", ...schools],
					default:initial, reqd:1, onchange:() => load(true)},
				{fieldtype:"Column Break"},
				{fieldtype:"Date", fieldname:"day", label:"日期", default:frappe.datetime.get_today(), reqd:1, onchange:() => load(true)},
				{fieldtype:"Column Break"},
				{fieldtype:"Select", fieldname:"batch", label:"供餐班级", reqd:1, onchange:() => load(false)},
				{fieldtype:"Section Break"}, {fieldtype:"HTML", fieldname:"people"}
			],
			primary_action_label:"确认登记", primary_action: submit
		});
		const box = dlg.fields_dict.people.$wrapper;
		async function load(groups) {
			const id = ++generation, day = dlg.get_value("day"), company = dlg.get_value("company");
			rows = [];
			box.text("正在读取供餐名册…");
			const last = dlg.get_value("batch");
			if (groups) dlg.set_df_property("batch", "options", []);
			if (!company || !day) return box.text("请先选择学校和点名日期。");
			if (groups) {
				const names = await call("roster", {company,day});
				if (id !== generation) return;
				dlg.set_df_property("batch", "options", names);
				if (!names.length) { box.text("当天没有已授权的供餐专用班，请核对班级和带班权限。"); return; }
				await dlg.set_value("batch", names.includes(last) ? last : names[0]);
				if (id !== generation) return;
			}
			const batch = dlg.get_value("batch");
			if (!batch) return;
			const data = await call("roster", {company,day,batch});
			if (id !== generation) return;
			rows = data.rows;
			const count = value => rows.filter(r => r.state === value).length;
			box.html(`<div class="mb-3">应到 ${rows.length-count("请假")} 人 · 实到 ${count("出勤")} 人 · 请假 ${count("请假")} 人
				${data.attendance ? '<button class="btn btn-xs btn-default pull-right">未点名全选出勤</button>' : ""}</div>
				<div class="text-muted mb-2">仅含无课程的在读供餐学生。请假登记后将同步考勤和备餐预测。</div>
				<div style="max-height:46vh;overflow:auto">${rows.map((r,i) => `<div class="d-flex align-items-center py-2 border-bottom" style="gap:10px" data-row="${i}">
					<div style="flex:1">${esc(r.name)}<small class="text-muted d-block">${esc(r.id)}</small></div>
					${r.state ? esc(r.state) : `<select class="form-control" style="width:110px" aria-label="点名状态"><option value="">未登记</option>
						${data.attendance ? '<option value="Present">出勤</option><option value="Absent">缺勤</option>' : ""}
						${data.leave ? '<option value="Leave">整日请假</option>' : ""}</select>
						<input class="form-control" style="display:none;width:40%" placeholder="核实后的请假原因" maxlength="150">`}
				</div>`).join("") || "没有符合条件的学生"}</div>`);
			box.find("button").on("click", () => box.find("select").each((i, el) => { if (!el.value) el.value = "Present"; }));
			box.find("select").on("change", function () { $(this).next().toggle(this.value === "Leave"); });
		}
		function submit({company,day,batch}) {
			if (busy) return;
			const entries = Object.create(null), id = generation;
			box.find("select").each(function () {
				if (this.value) entries[rows[$(this).parent().data("row")].id] = {status:this.value,reason:$(this).next().val()};
			});
			const n = Object.keys(entries).length;
			if (!n) return frappe.msgprint("请先选择点名状态。");
			const leaves = Object.values(entries).filter(r => r.status === "Leave").length;
			frappe.confirm(`确认登记 ${esc(company)} · ${esc(day)} · ${esc(batch)} 共 ${n} 人，含 ${leaves} 人整日请假？提交后不可重复点名。`, async () => {
				if (busy || id !== generation) return;
				busy = true;
				try {
					await call("record", {company,day,batch,entries});
					frappe.show_alert({indicator:"green",message:`已登记 ${n} 人`});
					await load(false);
					list.refresh();
				} finally { busy = false; }
			});
		}
		dlg.show();
		load(true);
	}
})();
