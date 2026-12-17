(()=>{
    const route="school-meal-reference";
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"本校膳食参考",single_column:true});
        let serial=0;
        const clear=()=>{serial++;page.main.empty();};
        frappe.router?.on("change",()=>{if(!frappe.get_route().includes(route))clear();});
        wrapper.schoolDiet=async()=>{
            clear();const id=serial;
            const res=await frappe.call({method:"tongjianyun.tongjianyun_supervision.diet_scope.school_tabs",type:"GET"});
            const labels={prices:"本校指导价",compliance:"本校营养达标分析"};
            const tabs=Object.fromEntries(res.message.map(k=>[k,labels[k]]));
            await frappe.require(["/assets/tongjianyun/css/diet_review.css?v=20261217.1.css",
                "/assets/tongjianyun/js/diet_review.js?v=20261217.1.js"]);
            if(id!==serial)return;
            const host=document.createElement("section");host.className="tjy-diet school-diet";
            page.main.append(host);
            const path=frappe.get_route(),key=path[path.indexOf(route)+1];
            return frappe.tjyDiet.mount(host,Object.hasOwn(tabs,key)?key:res.message[0],tabs,true);
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.schoolDiet();
})();
