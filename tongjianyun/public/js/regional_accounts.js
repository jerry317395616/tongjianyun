// Shared by the two regional administration pages. Native account checks remain in force.
frappe.tjySchoolAccounts=async function(company,view,load){
    await frappe.require(["/assets/tongjianyun/css/school_accounts.css?v=20261226.teachers.css",
        "/assets/tongjianyun/js/school_accounts.js?v=20261226.teachers.js"]);
    const review=async()=>{
        await frappe.require("/assets/tongjianyun/js/role_center.js");
        // The workbench stylesheet assumes a shadow root. Keep it off the shared Desk.
        const host=document.createElement("div");
        document.body.append(host);
        const mount=host.attachShadow({mode:"open"});
        mount.innerHTML=`<link rel="stylesheet" href="/assets/tongjianyun/css/meal_home.css">
            <div class="tjy-food-home"><dialog class="mh-drawer" aria-label="岗位与权限管理">
            <header><h2>岗位与权限管理</h2><button type="button" aria-label="关闭">×</button></header>
            <div class="mh-drawer-body"></div></dialog></div>`;
        const box=mount.querySelector("dialog");
        box.querySelector("button").onclick=()=>box.close();
        box.addEventListener("close",()=>host.remove(),{once:true});
        box.showModal();
        return frappe.tjyRoleCenter({box,scope:{company},refreshed:load});
    };
    return frappe.tjyAccounts({company,view,review,refresh:load});
};
