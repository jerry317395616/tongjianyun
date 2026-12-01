/* Opened from an unpaid invoice on the meal workspace. */
frappe.tjySupplierPayment = async function(action) {
    const source = {invoice: action.invoice, canteen: action.canteen};
    const result = await frappe.call({method: "tongjianyun.canteen_ops.supplier_payments.prepare",
        type: "GET", args: source, freeze: true});
    const info = result.message;
    const invoice = () => frappe.set_route("Form", "Purchase Invoice", action.invoice);
    if (info.draft) return frappe.set_route("Form", "Payment Entry", info.draft);
    if (info.full_form) {
        await invoice();
        if (info.reason) frappe.msgprint({title:"核对付款条件",message:info.reason});
        return;
    }

    const esc = value => frappe.utils.escape_html(String(value ?? ""));
    const dialog = new frappe.ui.Dialog({
        title: "登记供应商付款",
        fields: [
            {fieldtype: "HTML", options: `<div class="tjy-pay-summary"><div><strong>${esc(info.supplier)}</strong>
                <div>${esc(action.invoice)}${info.bill_no ? " · " + esc(info.bill_no) : ""}</div></div>
                <div>应付未结<strong>${esc(format_currency(info.outstanding, info.currency))}</strong></div></div>`},
            {fieldtype: "Section Break"},
            {fieldtype: "Currency", fieldname: "amount", label: "本次付款金额", options: info.currency,
                default: info.outstanding, reqd: 1},
            {fieldtype: "Column Break"},
            {fieldtype: "Date", fieldname: "posting_date", label: "付款日期", default: info.date, reqd: 1},
            {fieldtype: "Section Break"},
            {fieldtype: "Link", fieldname: "account", label: "付款账户", options: "Account", reqd: 1,
                default: info.account, get_query: () => ({filters: {company:info.company, is_group:0, disabled:0,
                    account_currency:info.currency, account_type:["in", ["Bank", "Cash"]]}}),
                async onchange() {
                    const name = dialog.get_value("account");
                    if (!name) return;
                    const {message} = await frappe.db.get_value("Account", name, "account_type");
                    if (name === dialog.get_value("account")) dialog.set_value("is_bank", Number(message?.account_type === "Bank"));
                }},
            {fieldtype: "Check", fieldname: "is_bank", hidden: 1, default: Number(info.account_type === "Bank")},
            {fieldtype: "Data", fieldname: "reference_no", label: "银行凭证号",
                depends_on: "eval:doc.is_bank", mandatory_depends_on: "eval:doc.is_bank"},
            {fieldtype: "Date", fieldname: "reference_date", label: "银行凭证日期", default: info.date,
                depends_on: "eval:doc.is_bank", mandatory_depends_on: "eval:doc.is_bank"},
            {fieldtype: "HTML", options: '<p class="text-muted">保存后，财务审核人员可从膳食首页复核。提交付款单后更新发票余额。</p>'}
        ],
        primary_action_label: "保存付款草稿",
        async primary_action(values) {
            const {message} = await frappe.call({method:"tongjianyun.canteen_ops.supplier_payments.save_draft",
                args:{...source, outstanding:info.outstanding, amount:values.amount, account:values.account,
                    posting_date:values.posting_date, reference_no:values.is_bank ? values.reference_no : null,
                    reference_date:values.is_bank ? values.reference_date : null}, freeze:true});
            dialog.hide();
            await frappe.set_route("Form", "Payment Entry", message);
            frappe.show_alert({message:"付款草稿已保存，可从膳食首页复核。", indicator:"green"});
        },
        secondary_action_label: "查看发票", secondary_action() { dialog.hide(); invoice(); }
    });
    dialog.show();
};
