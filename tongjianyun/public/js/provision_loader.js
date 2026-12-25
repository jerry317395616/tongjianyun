frappe.tjyOpenProvisioning = async (company, options = {}) => {
    if (!company || document.querySelector("dialog.tjy-open[open]")) return;
    await frappe.require(["/assets/tongjianyun/css/provision_people.css?v=20261225.1.css",
                          "/assets/tongjianyun/js/provision_people.js?v=20261225.1.js"]);
    return frappe.tjyProvisionPeople(company, options);
};
