// The board owns the list toolbar and its draft picker, including approved weeks without a publication.
(() => {
    const settings = frappe.listview_settings["Tongjianyun Meal Publication"] ||= {};
    settings.hide_name_column = true;
    settings.primary_action = () => document.querySelector(".tp-list:not([hidden]) [data-op=new]")?.click();
})();
