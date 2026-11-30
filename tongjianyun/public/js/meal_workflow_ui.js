(() => {
	const ui = frappe.tjyMealWorkflows;
	const {records, lists, reports} = ui;
	const node = (tag, cls, value) => {
		const el = document.createElement(tag);
		el.className = cls;
		if (value !== undefined && value !== null) el.textContent = value;
		return el;
	};
	function button(parent, label, fn, primary=false) {
		const el = node("button", "tjy-work-button"+(primary ? " is-primary" : ""), label);
		el.type = "button";
		el.addEventListener("click", fn);
		parent.append(el);
		return el;
	}
	function icon(name) {
		const mark = node("span","tjy-work-icon");
		mark.setAttribute("aria-hidden","true");
		mark.innerHTML = frappe.utils.icon(name,"md");
		return mark;
	}
	function focusControl(c) {
		const el = c?.wrapper || c?.$wrapper?.[0];
		if (!el) return;
		const section = el.closest(".form-section");
		if (section?.classList.contains("collapsed")) section.querySelector(".section-head")?.click();
		el.scrollIntoView({block:"center",behavior:"instant"});
		if (typeof c.set_focus === "function") c.set_focus();
		else el.querySelector("input,select,textarea,button,a")?.focus({preventScroll:true});
	}
	function panel(main, mode, title, symbol, purpose, group, facts, context, signature) {
		if (!main) return;
		const route = JSON.stringify(frappe.get_route());
		const key = JSON.stringify([route,mode,title,facts,context,signature]);
		let card = main.querySelector(":scope > .tjy-overview");
		if (card?.dataset.workKey === key) return;
		if (!card) {card = node("section",""); main.prepend(card);}
		card.className = "tjy-overview tjy-work";
		card.dataset.workKey = key;
		card.dataset.route = route;
		card.dataset.mode = mode;
		card.setAttribute("aria-label", title+"业务导航");
		const hero = node("div","tjy-work-hero");
		const body = node("div","tjy-work-intro");
		const contextRow = node("div","tjy-work-context");
		contextRow.append(icon(symbol),node("span","",group));
		if (context) contextRow.append(node("span","tjy-work-separator",context));
		body.append(contextRow,node("h2","",title),node("p","",purpose));
		hero.append(body);
		const image = node("span","tjy-section-art tjy-work-art");
		image.setAttribute("aria-hidden","true");
		hero.append(image);
		if (facts.length) {
			const dl=node("dl","tjy-work-metrics");
			for (const {label,value,unit,tone} of facts.slice(0,3)) {
				const metric=node("div",""), dd=node("dd","",value);
				if (tone) metric.dataset.tone=tone;
				if (unit) dd.append(node("small","",unit));
				metric.append(node("dt","",label),dd);dl.append(metric);
			}
			hero.append(dl);
		}
		card.replaceChildren(hero);
		return card;
	}
	function tools(card) {
		const bar=node("div","tjy-work-tools");
		bar.setAttribute("role","group");bar.setAttribute("aria-label","本页操作");card.append(bar);
		return bar;
	}
	const isAdvanced = (filters, op) => filters.length>1 || filters.some(f=>f[4] || f[2]!==op);
	function lookup(list, [field,label]) {
		const df = frappe.meta.get_docfield(list.doctype,field);
		if (!df) return;
		const area = list.filter_area;
		const op = df.fieldtype === "Data" ? "like" : "=";
		const selected = () => area.get().filter(f=>f[0]===list.doctype && f[1]===field);
		const filters = selected();
		if (isAdvanced(filters,op)) {
			frappe.msgprint("该字段已有高级筛选，请通过「筛选与排序」调整。");return;
		}
		const value = String(filters[0]?.[3] ?? "");
		const dlg = new frappe.ui.Dialog({title:label,fields:[{
			fieldname:"target",label:df.label,fieldtype:df.fieldtype,options:df.options,
			default:op==="like" ? value.replace(/^%|%$/g,"") : value
		}],primary_action_label:"查看记录",async primary_action(values) {
			if (dlg._applying) return;
			dlg._applying=true;
			try {
				if (isAdvanced(selected(),op)) return frappe.msgprint("筛选条件已改变，请重新打开。");
				const v=String(values.target || "").trim();
				if (selected().length) await area.remove(field);
				if (v) await area.add([[list.doctype,field,op,op==="like"?"%"+v+"%":v]],false);
				list.start=0;await list.refresh();dlg.hide();
			} finally {dlg._applying=false;}
		},secondary_action_label:"取消",secondary_action:()=>dlg.hide()});
		if (df.fieldtype === "Link") {
			dlg.no_focus = true;
			dlg.$wrapper.addClass("tjy-work-lookup");
		}
		dlg.show();
	}
	function showList(list,title,group,facts,scope) {
		const profile=records[title], extra=lists[title];
		if (!profile && !extra) return false;
		const [symbol,purpose,field,label]=extra || [profile.icon,profile.purpose,...profile.lookup];
		const filter = list.filter_area.get().filter(f=>f[0]===list.doctype && f[1]===field);
		const card=panel(list.page.main[0],"list",title,symbol,purpose,group,facts,scope,filter);
		if (card && frappe.meta.get_docfield(list.doctype,field)) {
			const bar=tools(card);
			button(bar,label,()=>lookup(list,[field,label]));
			if (filter.length===1) bar.append(node("span","tjy-work-status","当前筛选 · "+String(filter[0][3]).replace(/^%|%$/g,"")));
		}
		return true;
	}
	function formSections(frm,profile) {
		const layout=frm.layout.wrapper?.[0] || frm.page.main[0];
		return Array.from(layout.querySelectorAll(".form-section > .section-head")).filter(head=>{
			if (head.closest(".grid-row") || !head.getClientRects().length || !head.textContent.trim()) return false;
			return !head.parentElement.closest(".hide-control");
		}).map(head=>{
			const section=head.parentElement;
			const key=section.dataset.fieldname;
			const hint=profile.sections?.[key] || (frm.doctype==="Material Request" && section.querySelector('.frappe-control[data-fieldname="items"]') ? "逐行核对本次采购的食材、需求数量和日期。" : "");
			return {section,head,hint,label:head.textContent.trim()};
		});
	}
	const summaries = {
		"食品留样":["weight","dispose_after"], "班级进餐反馈":["meal_type","attendance"],
		"特殊餐交接":["meal_type","confirmed_at"], "食品安全检查":["period","service_date"],
		"监管整改":["progress","due_date"], "家长膳食意见":["category","service_date"],
		"食材批次流转":["lot_number","quantity"], "食堂资质与场所档案":["service_mode"],
		"食堂证照与健康证":["subject_kind","to_date"], "食堂岗位配置":["minimum_staff","day_scope"],
		"从业人员培训记录":["result","hours"], "特殊膳食安排":["from_date","to_date"],
		"供应商对账单":["net_total","to_date"], "食堂会计凭证申请":["amount","posting_date"], "采购申请":["schedule_date"]
	};
	const choices = {
		"食品安全检查":"period", "食堂资质与场所档案":"service_mode", "食堂证照与健康证":"subject_kind",
		"食堂岗位配置":"day_scope", "从业人员培训记录":"result", "家长膳食意见":"category"
	};
	function displayChoices(frm,title) {
		const key=choices[title], c=frm.fields_dict[key];
		if (!c?.$input?.length) return;
		const holder=c.wrapper?.querySelector(".control-input");
		if (!holder) return;
		let group=holder.querySelector(".tjy-work-choices");
		if (frm.doc.docstatus || c.disp_status!=="Write" || c.$input.prop("disabled")) {
			group?.remove();holder.classList.remove("tjy-choice-input");return;
		}
		const opts=Array.from(c.$input[0].options || []).filter(o=>o.value);
		if (opts.length<2) return;
		const signature=JSON.stringify(opts.map(o=>[o.value,o.label,o.disabled]));
		if (!group || group.dataset.options!==signature) {
			group?.remove();
			group=node("div","tjy-work-choices");group.dataset.options=signature;
			group.setAttribute("role","group");group.setAttribute("aria-label",c.df.label);holder.append(group);
			for (const option of opts) {
				const btn=button(group,option.label,async()=>{
					if (c.get_status()!=="Write") return;
					await frm.set_value(key,option.value);
					displayChoices(frm,title);
				});
				btn.dataset.value=option.value;btn.disabled=option.disabled;
			}
			holder.classList.add("tjy-choice-input");
		}
		for (const btn of group.children) btn.setAttribute("aria-pressed",String(btn.dataset.value===frm.doc[key]));
	}
	function showForm(frm,title,group) {
		const p=records[title];
		if (!p) return false;
		displayChoices(frm,title);
		const sections=formSections(frm,p);
		const allowed=(p.actions || []).filter(label=>frm.custom_buttons?.[__(label)]?.[0]?.isConnected);
		for (const {section,head,hint} of sections) {
			if (!hint) continue;
			section.classList.add("tjy-work-section");
			const body=section.querySelector(":scope > .section-body");
			let note=section.querySelector(":scope > .tjy-work-section-hint");
			if (!note && body) {note=node("p","tjy-work-section-hint",hint);body.before(note);}
			if (note) note.textContent=hint;
		}
		const required=Object.values(frm.fields_dict).filter(c=>c.df.reqd && !c.df.hidden && c.disp_status==="Write" && c.wrapper?.getClientRects().length && c.get_value);
		const missing=required.filter(c=>{const v=c.get_value();return v==null || v==="" || (typeof v==="string" && !v.trim()) || (Array.isArray(v) && !v.length);});
		const context=frm.is_new()?"新建记录":frm.doc.docstatus===2?"已取消":frm.doc.docstatus===1?"已提交":frm.meta.is_submittable?"草稿":"已保存";
		const facts=required.length ? [{label:"本页必填项",value:(required.length-missing.length)+" / "+required.length}]
			: [];
		if (!frm.is_new()) for (const key of summaries[title] || []) {
			const c=frm.fields_dict[key],value=frm.doc[key];
			if (!c || c.df.hidden || !["Read","Write"].includes(c.disp_status) || c.perm?.[0]?.read===0 || value==null || value==="") continue;
			const label=c.df.label.replace(/（克）|（小时）/g,"");
			const display=c.df.fieldtype==="Datetime" ? frappe.datetime.str_to_user(value) :
				["Currency","Float","Int"].includes(c.df.fieldtype) ? Number(value).toLocaleString("zh-CN",{maximumFractionDigits:3}) : value;
			const unit=key==="weight"?"克":key==="hours"?"小时":c.df.fieldtype==="Currency"?(frm.doc.currency || ""):"";
			facts.push({label,value:display,unit:unit==="CNY"?"元":unit});
		}
		const card=panel(frm.page.main[0],"form",title,p.icon,p.purpose,group,facts,context,
			[frm.doc.name,sections.map(s=>s.label),allowed,missing[0]?.df.fieldname]);
		if (!card) return true;
		const bar=tools(card);
		if (missing.length) button(bar,"填写"+missing[0].df.label,()=>focusControl(missing[0]),true);
		for (const label of allowed) button(bar,label,()=>frm.custom_buttons?.[__(label)]?.trigger("click"), !missing.length && label===allowed[0]);
		const nav=node("nav","tjy-work-jumps");nav.setAttribute("aria-label","跳至业务分区");
		for (const {label,head,section} of sections) {
			button(nav,label,()=>{
				if (section.classList.contains("collapsed") || head.classList.contains("collapsed")) head.click();
				head.tabIndex=-1;head.focus({preventScroll:true});head.scrollIntoView({block:"start",behavior:"instant"});
			});
		}
		if (nav.children.length>1) bar.append(nav);
		if (!bar.children.length) bar.remove();
		return true;
	}
	function showReport(report,title,group,facts) {
		const p=reports[title];
		if (!p) return false;
		const [symbol,purpose,field,label]=p;
		const get=k=>report.filters?.find(c=>c.df.fieldname===k);
		const start=get("from_date"),end=get("to_date"),anomalies=get("only_anomalies");
		const dates=Boolean(start&&end&&title!=="食堂证照到期提醒");
		const value=k=>get(k)?.get_value();
		const active=Number(anomalies?.get_value())===1;
		const period=dates && start.get_value() && end.get_value() ? start.get_value()+" 至 "+end.get_value() : "";
		const controls=report.filters || [];
		const card=panel(report.page.main[0],"report",title,symbol,purpose,group,facts,period,
			[controls.map(c=>[c.df.fieldname,c.get_value()]),report.data?.length || 0]);
		if (!card) return true;
		const bar=tools(card);
		if (get(field)) button(bar,label,()=>focusControl(get(field)));
		if (dates) {
			const today=frappe.datetime.get_today(), first=today.slice(0,8)+"01";
			const last=frappe.datetime.add_days(first,-1);
			for (const [caption,a,b] of [["本月",first,today],["上月",last.slice(0,8)+"01",last]]) {
				const el=button(bar,caption,()=>{
					const change={};
					if (value("from_date")!==a) change.from_date=a;
					if (value("to_date")!==b) change.to_date=b;
					if (Object.keys(change).length) report.set_filter_value(change);
				});
				el.setAttribute("aria-pressed",String(value("from_date")===a && value("to_date")===b));
			}
		}
		if (anomalies) {
			const el=button(bar,"仅看异常",()=>report.set_filter_value("only_anomalies",Number(!Number(anomalies.get_value()))));
			el.setAttribute("aria-pressed",String(active));
		}
		if (!report.data?.length) {
			const missing=controls.find(c=>c.df.reqd && !c.get_value());
			if (missing) button(bar,"填写"+missing.df.label,()=>focusControl(missing),true);
			else bar.append(node("span","tjy-work-status","当前条件下暂无记录，可调整筛选范围。"));
		}
		return true;
	}
	Object.assign(ui,{showList,showForm,showReport});
})();
