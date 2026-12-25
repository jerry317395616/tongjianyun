(() => {
    const esc = v => frappe.utils.escape_html(String(v ?? "—"));
    const money = (v, currency) => esc(currency) + " " + Number(v).toLocaleString("zh-CN",
        {minimumFractionDigits: 2, maximumFractionDigits: 6});
    const stamp = t => esc(String(t || "").slice(0, 16));
    const native = name => frappe.set_route("Form", "Payment Entry", name);
    frappe.tjyPaymentReview = async (name, fromForm = false) => {
        const {message: p} = await frappe.call({
            method: "tongjianyun.canteen_ops.payment_review.review", type: "GET",
            args: {name}, freeze: true, freeze_message: "正在核对付款依据…",
        });
        if (!p) {
            if (fromForm) return frappe.msgprint("未匹配到本食堂完整可见的对账依据，请在付款单核对。");
            return native(name);
        }
        const dlg = new frappe.ui.Dialog({
            title: "供应商付款审核", size: "large", fields: [{fieldtype: "HTML", fieldname: "details"}],
        });
        const refs = [];
        const link = (dt, id, hint = "") => {
            const idx = refs.push([dt, id]) - 1;
            return `<button type="button" class="btn btn-xs btn-default" data-ref="${idx}">${esc(id)}</button>
                ${hint ? `<small>${esc(hint)}</small>` : ""}`;
        };
        const row = (label, items) => `<div class="prv-row"><span>${label}</span><div>${items || "暂无可见记录"}</div></div>`;
        const list = (label, dt, docs) => row(label, docs.map(d => link(dt, d.name,
            d.return_against ? "退自 " + d.return_against : d.purchase_receipt || d.posting_date || d.transaction_date)).join(" "));
        const metric = (label, text) => `<div><small>${label}</small><strong>${text}</strong></div>`;
        const event = (label, user, date) => `<div>${stamp(date)} · ${esc(label)} · ${esc(user)}</div>`;
        const invoice = i => `<section>
            <h5>采购发票 ${link("Purchase Invoice", i.name)} · 到期 ${esc(i.due)}</h5>
            ${i.bill ? `<div>供应商票号 ${esc(i.bill)}</div>` : ""}
            <div class="prv-grid">${metric("发票总额", money(i.total, i.total_currency))}
                ${metric("当前未结", money(i.balance, i.currency))}
                ${metric("本次分摊", money(i.allocated, p.currency))}</div>
            ${i.checks.map(s => `<p class="prv-note">${esc(s)}</p>`).join("")}
            ${list("采购订单", "Purchase Order", i.orders)}
            ${list("验收记录", "Tongjianyun Canteen Receiving", i.receiving)}
            ${list("入库单", "Purchase Receipt", i.receipts)}
            ${list("关联退货", "Purchase Receipt", i.returns)}
            ${row("对账单", link("Tongjianyun Canteen Reconciliation", i.statement))}
            ${i.partial ? '<p class="prv-note">入库依据未完整显示，请联系有权限的人员核对。</p>' : ""}
            ${row("结算审批", i.history.map(h => event("发起结算", h.owner, h.creation)
                + (h.reviewed_at ? event(h.state, h.reviewer, h.reviewed_at) : esc(h.state))).join(""))}
        </section>`;
        const state = p.submitted ? "已提交" : p.own ? "本人制单 · 等待他人复核" :
            p.can_review ? "待复核" : "等待财务复核";
        const wrap = dlg.fields_dict.details.$wrapper;
        wrap.html(`<style>
            .tjy-prv{color:var(--text-color);font-size:13px;overflow-wrap:anywhere}
            .tjy-prv header,.tjy-prv .prv-grid{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px}
            .tjy-prv header,.tjy-prv .prv-grid{background:var(--subtle-fg);border-radius:10px;padding:12px}
            .tjy-prv header strong{font-size:17px}.tjy-prv .prv-grid strong{display:block}
            .tjy-prv small{color:var(--text-muted);font-size:12px;margin-right:6px}
            .tjy-prv section{margin:12px 0;border:1px solid var(--border-color);border-radius:10px;padding:12px}
            .tjy-prv .prv-row{display:grid;grid-template-columns:70px 1fr;gap:6px;align-items:baseline;margin-top:9px}
            .tjy-prv .prv-row>span{color:var(--text-muted)}.tjy-prv button{margin:2px 0}
            .tjy-prv .prv-note{color:var(--orange-700);margin:6px 0}
        </style><div class="tjy-prv">
            <header><div><strong>${esc(p.supplier)}</strong> · ${state}<br>${esc(p.company)} · ${esc(p.name)} · ${esc(p.date)}</div>
            <div>本单付给供应商<br><strong>${money(p.amount,p.currency)}</strong></div></header>
            <small>仅列本单引用的发票及可见依据。关联退货按入库单列示，不重复扣款。跨日对账单按整单展示。</small>
            ${p.invoices.map(invoice).join("")}
            <h5>付款记录</h5>${event("创建付款单", p.owner, p.created)}
            ${p.events.map(e => event(e.comment_type === "Submitted" ? "提交付款单" : "工作流操作", e.owner, e.creation)).join("")}
            <small>本页只读，提交与记账在原付款单办理。</small>
        </div>`);
        wrap.on("click", "[data-ref]", e => {
            const [dt, id] = refs[Number(e.currentTarget.dataset.ref)];
            dlg.hide();
            frappe.set_route("Form", dt, id);
        });
        if (!fromForm) dlg.set_primary_action(p.can_review ? "前往原单复核" : "查看原付款单", () => {
            dlg.hide();
            return native(name);
        });
        dlg.show();
    };
})();
