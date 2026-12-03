/* Used by the opening checklist and the catering provider Link on the canteen form. */
frappe.tjyOpeningSupplier = async function (company, afterSave) {
  await frappe.model.with_doctype("Supplier");
  const type = frappe.meta.get_docfield("Supplier", "supplier_type");
  const dialog = new frappe.ui.Dialog({
    title: "添加本园供应商",
    fields: [
      {fieldtype:"Data", fieldname:"company", label:"所属园所", default:company, read_only:1},
      {fieldtype:"Data", fieldname:"supplier_name", label:"供应商名称", reqd:1},
      {fieldtype:"Select", fieldname:"supplier_type", label:"供应商类型", options:type.options, default:type.default || "Company", reqd:1},
      {fieldtype:"Link", fieldname:"supplier_group", label:"供应商分组", options:"Supplier Group",
       get_query:() => ({filters:{is_group:0}})}
    ],
    primary_action_label: "保存供应商",
    async primary_action(values) {
      if (dialog.tjySaving) return;
      dialog.tjySaving = true;
      dialog.disable_primary_action();
      try {
        const result = await frappe.call({
          method:"tongjianyun.canteen_ops.home_opening.create_supplier", type:"POST",
          args:{company, supplier_name:values.supplier_name, supplier_type:values.supplier_type, supplier_group:values.supplier_group}
        });
        if (!result.message?.name) return;
        dialog.hide();
        await afterSave(result.message.name);
        frappe.show_alert({message:"供应商已建档", indicator:"green"});
      } finally {
        dialog.tjySaving = false;
        dialog.enable_primary_action();
      }
    }
  });
  dialog.show();
  dialog.fields_dict.supplier_name.$input.trigger("focus");
};
