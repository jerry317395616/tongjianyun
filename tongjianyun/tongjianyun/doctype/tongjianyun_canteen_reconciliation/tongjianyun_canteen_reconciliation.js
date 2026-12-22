(() => {
	const doctype = "Tongjianyun Canteen Reconciliation";
	const esc = value => frappe.utils.escape_html(String(value ?? ""));
	const method = name => "tongjianyun.canteen_ops.finance." + name;
	const supplier = () => frappe.user.has_role("供应商门户") && !frappe.user.has_role("System Manager");
	const qty = value => Number(value || 0).toLocaleString("zh-CN", { maximumFractionDigits: 9 });
	const money = (value, currency) => format_currency(value || 0, currency);
	const call = (name, args) => frappe.call({method:method(name), args, freeze:true});

	function render(frm) {
		let root = frm.page.main.children(".tjy-st-panel");
		if (frm.is_new()) { root.remove(); return; }
		if (!root.length) root = $("<section class='tjy-st-panel' aria-label='供应商对账核对区'>").prependTo(frm.page.main);
		const doc = frm.doc, rows = doc.items || [], mapping = doc.__onload?.receipt_lines || {};
		const isSupplier = supplier(), flagged = rows.filter(r => r.disputed).length;
		const valid = rows.length - flagged;
		const confirmed = !!(doc.supplier_confirmed_at || (doc.supplier_statement_no && doc.supplier_response));
		const reviewer = doc.__onload?.finance_reviewer;
		const conflict = doc.__onload?.review_issue;
		const canSubmit = !conflict && doc.owner !== frappe.session.user && !isSupplier && !!frm.perm?.[0]?.submit && (!reviewer || reviewer === frappe.session.user);
		const state = doc.docstatus === 2 ? "已取消" : doc.docstatus === 1 ? "财务已复核"
			: confirmed ? "待财务复核" : flagged ? "有争议待核对" : "待供应商确认";
		const invoiceWork = doc.__onload?.invoice_work;
		const next = doc.docstatus === 2 ? "此单已取消。" : doc.docstatus === 1
			? (invoiceWork?.setup || (invoiceWork?.receipts.length ? "请按收货单登记供应商发票。" :
				(invoiceWork ? "本单已关联采购发票。" : "本单的无争议明细已由园方财务复核。")))
			: conflict || (confirmed ? "供应商已确认，等待" + (reviewer || "园方财务审核人") + "复核无争议明细。"
			: isSupplier ? (valid ? "核对数量、单价和金额。有差异的食材可逐行反馈，仅确认无争议部分。"
				: "全部明细已标记争议，请等待园方财务核对。")
			: flagged ? "请核对争议说明；修改结算明细后，由供应商重新确认。"
				: "供应商可从自己的待办在线确认；已收书面回执时，可在下方登记回执号并上传附件。");
		const receipts = new Set(rows.map(r=>r.purchase_receipt));
		root.html(`<div class="st-overview"><div><span class="st-state">${esc(state)}</span>
			<h2>${esc(doc.supplier)}</h2><p>${esc(doc.from_date)} 至 ${esc(doc.to_date)} · ${receipts.size} 张收货单</p></div>
			<div class="st-total"><span>无争议税前金额</span><strong>${esc(money(doc.net_total, doc.currency))}</strong></div></div>
			<div class="st-next"><p>${esc(next)}</p><div class="st-actions"></div></div>
			<div class="st-details"><header><h3>验收对账明细</h3><span>${rows.length} 行 · ${flagged} 行争议</span></header>
			<div class="st-scroll"><table><thead><tr><th>食材 / 收货单</th><th>结算数量</th><th>单价</th><th>税前金额</th><th>核对结果</th></tr></thead>
			<tbody>${rows.map(row => {
				const info = mapping[row.receipt_item] || {};
				const editable = !doc.docstatus && frm.perm?.[0]?.write;
				const issue = isSupplier && editable
					? `<button type="button" class="st-link" data-issue="${esc(row.name)}">${row.disputed ? "修改说明" : "反馈差异"}</button>` : "";
				const resolve = !isSupplier && editable && row.disputed
					? `<button type="button" class="st-link" data-resolve="${esc(row.name)}">登记核实结果</button>` : "";
				return `<tr><th scope="row">${esc(info.title || row.item_code)}<small>${esc(row.purchase_receipt)}</small></th>
					<td>${esc(qty(row.quantity))} ${esc(__(info.uom || ""))}</td><td>${esc(money(row.unit_rate,doc.currency))}</td>
					<td>${esc(money(row.net_value,doc.currency))}</td><td><span class="${row.disputed ? "st-disputed" : ""}">${row.disputed ? "暂缓结算" : "无争议"}</span>
					${row.reason ? `<small>${esc(row.reason)}</small>` : ""}${issue}${resolve}</td></tr>`;
			}).join("")}</tbody></table></div></div>`);
		const actions = root.find(".st-actions");
		if (conflict && doc.policy && frappe.model.can_read("Tongjianyun Canteen Policy")) {
			button("核对财务审核人", () => frappe.set_route("Form", "Tongjianyun Canteen Policy", doc.policy));
		}
		function button(label, run) {
			$("<button type='button' class='btn btn-primary btn-sm'>").text(label).on("click", run).appendTo(actions);
		}
		if (!doc.docstatus && valid) {
			if (isSupplier && !doc.supplier_confirmed_at && frm.perm?.[0]?.write)
				button(flagged ? "确认无争议金额" : "确认对账金额", () => frm.trigger("confirm_reconciliation"));
			if (confirmed && canSubmit) button("复核并提交对账", () => frm.savesubmit());
		}
		if (invoiceWork) {
			if (invoiceWork.setup && invoiceWork.can_view_rule)
				button("查看本单财务规则", () => frappe.set_route("Form", "Tongjianyun Canteen Policy", doc.policy));
			else if (!invoiceWork.setup && invoiceWork.receipts.length)
				button("登记供应商发票", () => frm.trigger("create_reconciliation_invoice"));
			for (const name of invoiceWork.invoices)
				button("查看发票 " + name, () => frappe.set_route("Form", "Purchase Invoice", name));
		}
		root.off("click.st").on("click.st", "[data-issue], [data-resolve]", function() {
			const resolve = !!this.dataset.resolve;
			const row = rows.find(r => r.name === (this.dataset.resolve || this.dataset.issue));
			const title = mapping[row.receipt_item]?.title || row.item_code;
			const revision = doc.modified;
			const dialog = new frappe.ui.Dialog({title:resolve ? "登记核实结果" : "反馈对账差异", fields:[
				{fieldname:"line",fieldtype:"HTML",options:`<p>${esc(title)} · ${esc(row.purchase_receipt)} · ${esc(money(row.net_value,doc.currency))}</p>`},
				{fieldname:"reason",fieldtype:"Small Text",label:resolve ? "核实依据与结果" : "需要核对的差异",reqd:1,default:resolve ? "" : row.reason || ""}
			], primary_action_label:resolve ? "交供应商确认" : "暂缓该行结算", async primary_action(v) {
				const args = {name:doc.name,row_name:row.name,modified:revision};
				if (resolve) await call("resolve_statement_row", {...args, explanation:v.reason});
				else await call("dispute_statement_row", {...args, reason:v.reason});
				dialog.hide(); await frm.reload_doc();
			}}); dialog.show();
		});
	}

	frappe.ui.form.on(doctype, {
		refresh(frm) { render(frm); },
		confirm_reconciliation(frm) {
			const doc=frm.doc, revision=doc.modified;
			frappe.confirm("确认本张对账单的无争议税前金额 " + esc(money(doc.net_total,doc.currency)) + "，交给园方财务复核？", async () => {
				await call("confirm_statement",{name:doc.name,modified:revision}); await frm.reload_doc();
			});
		}
	});
})();
