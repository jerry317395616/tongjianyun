/* A meal invoice is the unit of approval. ERPNext remains the sole owner of payment entries. */
(() => {
    const method = "tongjianyun.canteen_ops.meal_settlement.";
    const esc = value => frappe.utils.escape_html(String(value ?? ""));
    const amount = (v, code) => esc(code) + " " + Number(v).toLocaleString("zh-CN", {
        minimumFractionDigits: 2, maximumFractionDigits: 6
    });
    const load = async invoice => (await frappe.call({
        method: method + "preview", type: "GET", args: {invoice}
    })).message;
    function show(frm, item) {
        const logs = item.history.map(r => `<div class="border-top py-2">
            <b>${esc(r.name)} · ${esc(r.state)}</b>　${amount(r.amount_text, r.currency)}
            <div>${esc(r.owner)} · ${esc(r.creation.slice(0,16))}</div>
            ${r.reviewer ? `<div>${esc(r.reviewer)} · ${esc(r.reviewed_at.slice(0,16))}</div>` : ""}
            ${r.reason ? `<div>${esc(r.reason)}</div>` : ""}</div>`).join("");
        const fields = [{fieldtype:"HTML", options:`<div class="p-3 rounded bg-light">
            <b>${esc(item.supplier)} · ${esc(item.canteen)}</b>
            <div class="mt-2">对账单　${esc(item.statement)}</div>
            <div>采购发票　${esc(item.invoice)}</div>
            <div class="mt-2">当前待付　<b>${amount(item.amount, item.currency)}</b></div></div>
            <p class="mt-2">${esc(item.blocked || "按当前未付余额申请，审核通过后由出纳另行登记付款。审核不会自动转账。")}</p>${logs}`}];
        const [action, secondary] = item.actions;
        if (action && !["发起结算","登记付款"].includes(action)) fields.push({
            fieldname:"reason", fieldtype:"Small Text",label:"处理说明（驳回或撤回时必填，最多 300 字）"
        });
        const dialog = new frappe.ui.Dialog({title:"线上结算",fields});
        let busy=false;
        async function run(choice) {
            if (busy || item.invoice !== frm.doc.name) return;
            if(choice==="登记付款"){
                dialog.hide();
                await frappe.require("/assets/tongjianyun/js/supplier_payment.js");
                return frappe.tjySupplierPayment({invoice:item.invoice,canteen:item.canteen});
            }
            const reason = (dialog.fields_dict.reason?.get_value()||"").trim();
            if (["驳回","撤回"].includes(choice) && !reason) return frappe.msgprint("请先填写处理说明。");
            frappe.confirm(`确认${esc(choice)}？<br>${esc(item.invoice)} · ${amount(item.amount,item.currency)}`,async () => {
                if(busy)return;
                busy=true;
                try{
                    await frappe.call({method:method+"decide",type:"POST",freeze:true,
                        args:{invoice:item.invoice,token:item.token,action:choice,reason}});
                    dialog.hide();
                    frappe.show_alert({message:"结算进度已更新",indicator:"green"});
                    await frm.reload_doc();
                }finally{busy=false;}
            });
        }
        if(action)dialog.set_primary_action(action,()=>run(action));
        if(secondary){
            dialog.set_secondary_action_label(secondary);
            dialog.set_secondary_action(()=>run(secondary));
        }
        dialog.show();
    }
    frappe.ui.form.on("Purchase Invoice",{
        async refresh(frm) {
            const invoice = frm.doc.name;
            if(frm.doc.docstatus!==1 || frm.doc.is_return)return;
            if(frappe.session.user!=="Administrator" && !["童健云管理员","财务经办员","出纳","园务负责人"].some(r=>frappe.user_roles.includes(r)))return;
            const item = await load(invoice);
            if(!item || invoice!==frm.doc.name)return;
            const action = item.actions[0];
            const label = action==="发起结算" ? action : action==="审核通过" ? "审核线上结算" : "线上结算";
            frm.add_custom_button(label,async()=>{
                const fresh = await load(invoice);
                if(fresh && invoice===frm.doc.name)show(frm,fresh);
            });
        }
    });
})();
