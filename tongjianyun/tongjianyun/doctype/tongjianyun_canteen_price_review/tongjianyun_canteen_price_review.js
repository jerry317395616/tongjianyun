frappe.ui.form.on("Tongjianyun Canteen Price Review", {
	refresh(frm) {
		const field = frm.fields_dict.basis;
		const display = $(field.wrapper).siblings(".tjy-price-basis");
		display.remove();
		let rows;
		try { rows = JSON.parse(frm.doc.basis || "{}").rows; } catch { /* Show the stored value below. */ }
		frm.toggle_display("basis", Boolean(frm.doc.basis) && !Array.isArray(rows));
		if (!Array.isArray(rows) || !rows.length) return;
		const info = frm.doc.__onload?.order_rows || {};
		const issues = rows.filter(row => row.reasons?.length);
		const section = $('<section class="tjy-price-basis border rounded p-3 mb-3" aria-label="逐项价格核对">').insertAfter(field.wrapper);
		$("<h5>").text("逐项价格核对").appendTo(section);
		$('<p class="text-muted">').text("共 " + rows.length + " 行，" + issues.length +
			" 行有价格或选商提示。单价按账套本币和库存单位换算。").appendTo(section);
		const wrap = $('<div class="table-responsive">').appendTo(section);
		const table = $('<table class="table table-sm mb-0">').appendTo(wrap);
		const head = $("<tr>").appendTo($("<thead>").appendTo(table));
		for (const label of ["食材 / 需求日", "本次单价", "近90天中位价", "有效报价", "核对结果"])
			$('<th scope="col">').text(label).appendTo(head);
		const body = $("<tbody>").appendTo(table);
		const rate = (value, unit) => value == null ? "—" :
			Number(value).toLocaleString("zh-CN", {maximumFractionDigits: 9}) + (unit ? " / " + __(unit) : "");
		for (const row of [...issues, ...rows.filter(row => !row.reasons?.length)]) {
			const item = info[row.order_item] || {};
			const tr = $("<tr>").appendTo(body);
			const name = $("<td>").appendTo(tr);
			$("<strong>").text(item.label || row.item_code).appendTo(name);
			if (item.date) $('<small class="d-block text-muted">').text(item.date).appendTo(name);
			$("<td>").text(rate(row.unit_rate, item.unit)).appendTo(tr);
			$("<td>").text(rate(row.history_reference, item.unit)).appendTo(tr);
			$("<td>").text(row.valid_quotations + " 家").appendTo(tr);
			const result = $("<td>").appendTo(tr);
			$("<span>").toggleClass("text-warning", Boolean(row.reasons?.length))
				.text(row.reasons?.join("、") || "已核对").appendTo(result);
		}
	},
});
