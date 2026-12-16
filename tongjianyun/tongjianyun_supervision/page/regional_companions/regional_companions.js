(()=>{
    const route="regional-companions";
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"陪餐监管",single_column:true});
        const root=document.createElement("div");
        page.main.empty().append(root);
        wrapper.companionReady=frappe.require([
            "/assets/tongjianyun/css/companion_visits.css?v=20261216.1.css",
            "/assets/tongjianyun/js/companion_visits.js?v=20261216.region.js"
        ]).then(()=>frappe.tjyCompanions.mount(root,route,page));
    };
    frappe.pages[route].on_page_show=async wrapper=>(await wrapper.companionReady).show();
})();
