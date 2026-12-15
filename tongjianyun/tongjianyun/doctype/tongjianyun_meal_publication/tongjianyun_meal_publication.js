(() => {
	"use strict";
	const type = "Tongjianyun Meal Publication";
	const api = "tongjianyun.canteen_ops.family_menu.";
	const esc = value => frappe.utils.escape_html(String(value || ""));
	const controls = ["company", "canteen", "week_start", "meal_week"];
	const assets = ["/assets/tongjianyun/css/family_menu.css", "/assets/tongjianyun/css/meal_publication.css", "/assets/tongjianyun/js/family_menu_card.js"];
	function box(frm, name) { return frm.fields_dict[name].$wrapper; }
	function sourceKey(doc) { return JSON.stringify([doc.company, doc.canteen, doc.meal_week]); }
	function copy(url) { frappe.utils.copy_to_clipboard(url); }
	function publish(frm) {
		frappe.confirm("确认发布这份食谱？发布后，持有家长链接或二维码的人可以查看。", async () => {
			if (frm.is_new() || frm.is_dirty()) await frm.save();
			if (frm.is_new() || frm.is_dirty() || frm.doc.docstatus !== 0) return;
			frappe.validated = true;
			await frm.script_manager.trigger("before_submit");
			if (frappe.validated) await frm.save("Submit", r => {
				if (!r.exc) frm.script_manager.trigger("on_submit");
			});
		}, null, "确认发布", "返回核对");
	}
    function adjustPortions(frm) {
        const slots = new Map();
        for (const row of frm.doc.meals) {
            const key = row.service_date + " · " + row.meal_type;
            if (!slots.has(key)) slots.set(key, []);
            slots.get(key).push(row);
        }
        const select = () => slots.get(dialog.get_value("slot")) || [];
        const fill = () => {
            const rows = select();
            const plan = rows.find(r => r.planned_portions)?.planned_portions || 0;
            dialog.set_value("plan", plan);
            dialog.set_df_property("plan", "read_only", Boolean(plan));
            dialog.set_value("reduction", rows.find(r => r.reduced_portions)?.reduced_portions || 0);
        };
        const dialog = new frappe.ui.Dialog({
            title: "核定配送份数",
            fields: [
                {fieldname:"slot", label:"餐次", fieldtype:"Select", options:[...slots.keys()], reqd:1, onchange:fill},
                {fieldname:"plan", label:"原计划份数", fieldtype:"Int", reqd:1},
                {fieldname:"reduction", label:"核准减餐份数", fieldtype:"Int", default:0},
                {fieldname:"basis", label:"核定依据或凭据编号", fieldtype:"Small Text", reqd:1}
            ],
            primary_action_label:"保存核定结果",
            async primary_action(v) {
                for (const row of select()) {
                    await frappe.model.set_value(row.doctype, row.name, {
                        planned_portions:v.plan, reduced_portions:v.reduction || 0, portion_basis:v.basis
                    });
                }
                await frm.save("Update");
                dialog.hide();
            }
        });
        fill();
        dialog.show();
    }
	function render(frm) {
		if (!window.tjyFamilyMenu || !frm.fields_dict.family_preview) return;
		const d = frm.doc;
		const pub = d.docstatus === 1 && !!d.public_key;
		const source = frm._pubSource || {};
		const manual = !d.meal_week && (source.service_mode === "园外供餐" || Boolean(d.docstatus && d.meals?.length));
		const edit = !d.company || !d.canteen || (!manual && !d.meal_week) || !d.week_start || frm._pubEdit;
		for (const field of controls) frm.toggle_display(field, Boolean(edit || (frm._pubError && field === "meal_week")));
		frm.toggle_display("meals", manual);
		const range = d.week_start ? d.week_start + (d.meal_week ? " — " + frappe.datetime.add_days(d.week_start, 4) : " 当周") : "";
		const heading = box(frm, "publication_heading");
		heading.html('<div class="tmp-heading"><div><div class="tmp-title"><h2>食谱公示</h2><span>' + (pub ? "已发布" : d.docstatus === 2 ? "已撤回" : "草稿") + '</span></div><p>' + esc([d.company,range].filter(Boolean).join(" · ")) + '</p></div><div class="tmp-actions"></div></div>');
		const actions = heading.find(".tmp-actions");
		function button(label, fn, primary) {
			$("<button>", {type:"button",class:primary ? "tmp-main" : "",text:label}).on("click",fn).appendTo(actions);
		}
		if (pub) {
            if (manual && frm.perm[0]?.write && ["园务负责人","童健云管理员"].some(role=>frappe.user_roles.includes(role)) && frappe.session.user !== d.owner) {
                button("核定配送份数", () => adjustPortions(frm));
            }
			const url = new URL("/meal_family",location.origin);
			url.searchParams.set("key",d.public_key);
			button("查看家长版",()=>window.open(url.href,"_blank","noopener,noreferrer"));
			button("下载二维码",()=>{location.href="/api/method/"+api+"download_qr?name="+encodeURIComponent(d.name);});
			button("复制家长链接",()=>copy(url.href),true);
		} else if (d.docstatus === 0) {
			if ((frm.is_new() ? frm.perm[0]?.create : frm.perm[0]?.write)) button("保存草稿",()=>frm.save());
			if (frm.perm[0]?.submit && !frappe.workflow.has_workflow(d)) button("发布本周食谱",()=>publish(frm),true);
		}
		$(frm.page.wrapper).toggleClass("tmp-draft-actions", d.docstatus === 0 && actions.children().length > 0 && !frappe.workflow.has_workflow(d));
		const summary = box(frm,"source_summary");
		summary.html('<div class="tmp-source"><h3>来源食谱</h3><div class="tmp-source-line"></div></div>');
		const line = summary.find(".tmp-source-line");
		if (d.meal_week && (source.start || pub)) {
			$("<span>",{class:"tmp-approved",text:"已审核"}).appendTo(line);
			$("<a>",{href:frappe.utils.get_form_link("Meal Planning Week",d.meal_week),text:source.title || range+" 周食谱"}).appendTo(line);
		} else {
			$("<span>",{text:frm._pubError || (manual ? "园外供应餐单" : d.meal_week ? "正在读取来源食谱…" : "选择供餐食堂及来源食谱")}).appendTo(line);
		}
		if (d.docstatus === 0 && d.company && d.canteen && (d.meal_week || manual)) {
			$("<button>",{type:"button",class:"tmp-link",text:frm._pubEdit ? "收起" : "供餐设置"}).on("click",()=>{frm._pubEdit=!frm._pubEdit;render(frm);}).appendTo(line);
		}
		box(frm,"public_information").html("<h3 class='tmp-subtitle'>公开供餐信息</h3>");
		const preview = box(frm,"family_preview");
		if (!preview.find(".tmp-card").length) preview.html('<div class="tmp-preview"><h3>家长视图预览</h3><div class="tmp-card"></div></div>');
		const external = (d.meals || []).map(r=>({date:r.service_date,slot:r.meal_type,menu:r.menu}));
		let lines = d.meal_week ? source.meals : external;
		if (pub) lines = JSON.parse(d.public_menu || "[]");
		window.tjyFamilyMenu.render(preview.find(".tmp-card")[0],{
			company:d.company,start:d.week_start,today:frappe.datetime.get_today(),meals:lines,
			operator:d.operator_name,origins:d.origins,additives:d.additives,change_notice:d.change_notice,
			empty:frm._pubError || (manual ? "添加配送餐次后可预览" : d.meal_week ? "正在读取菜单…" : "选择已审核周食谱后可预览")
		});
	}
	async function refreshSource(frm) {
		const doc = frm.doc;
		const key = sourceKey(doc);
		frm._pubSource = null;
		frm._pubError = "";
		render(frm);
		if (!doc.company || !doc.canteen || doc.docstatus !== 0) return;
		try {
			const {message} = await frappe.call({method:api+"publication_source",type:"GET", args:{company:doc.company,canteen:doc.canteen,meal_week:doc.meal_week || ""}});
			if (frm.doc !== doc || sourceKey(doc) !== key) return;
			frm._pubSource = message;
			if (doc.docstatus === 0 && message.start && doc.week_start !== message.start) await frm.set_value("week_start",message.start);
			if (frm.is_new() && !doc.operator_name && message.service_mode !== "园外供餐") await frm.set_value("operator_name",message.canteen_name);
		} catch {
			if (frm.doc !== doc || sourceKey(doc) !== key) return;
			frm._pubError = "来源未能载入，请核对食堂与周食谱。";
		}
		render(frm);
	}
	frappe.ui.form.on(type,{
		async refresh(frm) {
			await frappe.require(assets);
			if (!frm.fields_dict.family_preview) return;
			$(frm.wrapper).addClass("tjy-publication-form");
			frm._pubEdit = false;
			await refreshSource(frm);
			$(frm.wrapper).off("input.tjyPublication").on("input.tjyPublication",
				'[data-fieldname="operator_name"] input,[data-fieldname="origins"] textarea,[data-fieldname="additives"] textarea', function () {
					const root = box(frm,"family_preview").find(".tmp-card")[0];
					if (!root) return;
					const fields = ["operator_name","origins","additives"];
					const index = fields.indexOf(this.closest("[data-fieldname]").dataset.fieldname);
					const out = root.querySelectorAll(".tfm-info dd")[index];
					if (out) out.textContent = this.value || "待填写";
				});
		},
		company:refreshSource, canteen:refreshSource, meal_week:refreshSource,
		week_start:render, operator_name:render, origins:render, additives:render
	});
	frappe.ui.form.on("Tongjianyun Meal Public Line", {
		service_date:render, meal_type:render, menu:render, meals_add:render, meals_remove:render
	});
})();
