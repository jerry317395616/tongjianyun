(() => {
	const type = "Tongjianyun Meal Delivery Handover";
	const siteType = "Tongjianyun Canteen", menuType = "Tongjianyun Meal Publication";
	const mealTypes = ["早餐", "早点", "午餐", "午点", "晚餐"];
	const css = "/assets/tongjianyun/css/finished_meal_handover.css";
	const canWrite = (frm, field) => !frm.doc.docstatus && frm.fields_dict[field].get_status() === "Write";
	const text = (p, tag, cls, value) => $("<"+tag+">",{class:cls}).text(value).appendTo(p);
	const button = (p, title, cls, fn) => $("<button>",{type:"button",class:cls}).text(title).on("click",fn).appendTo(p);
	const datesIn = menu => [...new Set((menu?.meals || []).map(r=>r.service_date))].sort();
	function monday(date) {
		const weekday = new Date(date+"T12:00:00Z").getUTCDay();
		return frappe.datetime.add_days(date,-((weekday+6)%7));
	}

	function heading(frm) {
		const d = frm.doc, parent = frm.fields_dict.handover_header.$wrapper.empty();
		const header = $("<header>",{class:"th-hero th-form-head"}).appendTo(parent);
		const lead = $("<div>",{class:"th-lead"}).appendTo(header);
		const scope = [frm._arrivalSite?.canteen_name || d.company, d.service_date].filter(Boolean);
		if (scope.length) {
			const meta=$("<div>",{class:"th-meta th-scope"}).appendTo(lead);
			for (const value of scope) text(meta,"span","",value);
		}
		text(lead,"h2","",d.docstatus === 1 ? (d.meal_type || "")+"到园交接" : "到园成品交接");
		if (d.docstatus === 2) text(lead,"p","","这份交接单已取消。");
		else if (d.docstatus !== 1) text(lead,"p","","园外餐食送到时，按配送批次核对菜品、实到份数和时间，再记录是否接收。");
		else {
			const tags=$("<div>",{class:"th-tags"}).appendTo(lead);
			text(tags,"span","th-pill "+(d.result==="拒收"?"th-refused":"th-accepted"),d.result);
			text(tags,"span","th-meta","实到 "+d.portions+" 份 · 批次 "+d.batch);
		}
		if (d.docstatus!==1) return;
		if (d.result==="拒收") {
			const note=$("<div>",{class:"th-rejection"}).appendTo(parent);
			text(note,"strong","","拒收处置");
			text(note,"span","",d.exception || "未填写");
			return;
		}
		if (d.result!=="接收") return;
		const next=$("<div>",{class:"th-next"}).appendTo(parent);
		for (const [dt,title] of [["Tongjianyun Food Sample","登记留样"],["Tongjianyun Meal Companion","登记陪餐"]]) {
			if (!frappe.model.can_create(dt)) continue;
			button(next,title,"th-button",() => {
				const native=frm.custom_buttons?.[__(title)];
				if (native?.length) return native.trigger("click");
				return frappe.new_doc(dt,{company:d.company,canteen:d.canteen,external_handover:d.name,meal_type:d.meal_type,meal_date:d.service_date});
			});
		}
		if (next.children().length) text(next,"strong","","接收后办理").prependTo(next);
		else next.remove();
	}

	function preview(frm, message) {
		const d=frm.doc, menu=frm._arrivalMenu;
		const box=$("<div>",{class:"th-menu","aria-live":"polite"}).appendTo(frm.fields_dict.meal_preview.$wrapper.empty());
		const head=$("<div>",{class:"th-menu-heading"}).appendTo(box);
		text(head,"h3","","本餐应交菜品");
		const rows=(menu?.meals || []).filter(r=>r.service_date===d.service_date && r.meal_type===d.meal_type);
		const dishes=[...new Set(rows.map(r=>r.menu).filter(Boolean))];
		if (dishes.length) {
			text(head,"span","th-meta",d.service_date+" · "+d.meal_type);
			const group=$("<ul>",{class:"th-dishes"}).appendTo(box);
			for (const dish of dishes) text(group,"li","",dish);
			if (message) text(box,"p","th-hint",message);
			return;
		}
		const dates=datesIn(menu);
		text(box,"p","th-hint",message || (!menu ? (d.publication ? "正在读取供餐菜单…" : "选择园外供餐点和日期，可自动匹配已发布的菜单。") :
			!dates.includes(d.service_date) ? "请从菜单中选择供餐日。" : !d.meal_type ? "请选择本次交接的餐次。" : "菜单中没有这一天的该餐次。"));
		if (dates.length && !dates.includes(d.service_date) && canWrite(frm,"service_date")) {
			const choices=$("<div>",{class:"th-dates",role:"group","aria-label":"菜单供餐日"}).appendTo(box);
			for (const date of dates) button(choices,date.slice(5).replace("-","月")+"日","th-button",()=>frm.set_value("service_date",date));
		}
	}

	function resultOptions(frm) {
		const field=frm.fields_dict.result, wrap=field.$wrapper;
		wrap.find(".th-outcomes").remove();
		wrap.removeClass("th-enhanced");
		if (!canWrite(frm,"result") || !field.$input?.length) return;
		const group=$("<div>",{class:"th-outcomes",role:"radiogroup","aria-label":"交接结论（必填）"}).appendTo(wrap.find(".control-input").first());
		for (const [value,symbol,cls] of [["接收","check","th-accept"],["拒收","x","th-refuse"]]) {
			const item=$("<label>",{class:cls}).appendTo(group);
			$("<input>",{type:"radio",name:"th-outcome-"+frm.doc.name,value,"aria-label":value}).prop("checked",frm.doc.result===value)
				.on("change",()=>frm.set_value("result",value)).appendTo(item);
			$("<span>").append($(frappe.utils.icon(symbol,"sm")).attr("aria-hidden","true"),document.createTextNode(value)).appendTo(item);
		}
		wrap.addClass("th-enhanced");
	}

	function timeNote(frm) {
		const d=frm.doc, wrap=frm.fields_dict.time_note.$wrapper.empty();
		if(d.docstatus===2) return;
		const interval=(start,end)=>Math.round((frappe.datetime.str_to_obj(end)-frappe.datetime.str_to_obj(start))/1000);
		if (d.result==="接收" && !d.served_at) text(wrap,"p","th-hint","到园核对后可先保存草稿，实际食用后补填时间并提交。");
		if (!d.prepared_at || !d.arrived_at) return;
		const arrival=interval(d.prepared_at,d.arrived_at);
		const total=d.result==="接收" && d.served_at ? interval(d.prepared_at,d.served_at) : null;
		let problem="";
		if (arrival<0) problem="到园时间早于烧熟时间，请核对。";
		else if (d.service_date && d.arrived_at.slice(0,10)!==d.service_date) problem="到园时间须在所选供餐日。";
		else if (total!==null && total<arrival) problem="食用时间早于到园时间，请核对。";
		else if (total!==null && total>7200) problem="烧熟至食用超过 2 小时，当前记录无法提交为接收。";
		const duration = seconds => seconds<60 ? seconds+" 秒" : Math.floor(seconds/60)+" 分钟"+(seconds%60?" "+seconds%60+" 秒":"");
		const value=total??arrival;
		text(wrap,"p",problem?"th-time-alert":"th-time",problem || (total!==null?"烧熟至食用 · ":"烧熟至到园 · ")+duration(value));
	}

	function decision(frm) {
		frm.fields_dict.result.$wrapper.find(".th-outcomes input").each((_,e)=>{e.checked=e.value===frm.doc.result;});
		frm.fields_dict.exception.$input?.attr("placeholder",frm.doc.result==="拒收"?"写明拒收原因、涉及的成品及现场处置。":"如有少送、错送或其他差异，请记录实际情况。");
		timeNote(frm);
	}
	function options(frm,mealOptions) {
		const value=["",...mealOptions].join("\n");
		if(frm.fields_dict.meal_type.df.options!==value) frm.set_df_property("meal_type","options",value);
	}

	async function resolve(frm, cause) {
		if (frm._arrivalApplying) return;
		const d=frm.doc, editable=!d.docstatus && (frm.is_new() || cause!=="refresh");
		const ticket=frm._arrivalTicket=Symbol(), current=()=>frm._arrivalTicket===ticket && frm.doc===d;
		const apply=async values=>{
			if (!current()) return;
			frm._arrivalApplying=true;
			try {await frm.set_value(values);} finally {frm._arrivalApplying=false;}
		};
		try {
			const requested=d.canteen;
			let site=frm._arrivalSite?.name===requested ? frm._arrivalSite : null;
			if(requested && !site) {
				site=(await frappe.db.get_value(siteType,requested,["name","company","canteen_name","service_mode","service_supplier"])).message;
				if(!current()) return;
			}
			if(editable && cause==="company" && site && site.company!==d.company) {
				await apply({canteen:null,publication:null,supplier:null});
				site=null;
			}
			frm._arrivalSite=site;
			let menuName=d.publication;
			let menu=menuName && frm._arrivalMenu?.name===menuName ? frm._arrivalMenu : null;
			if (menuName && !menu) {
				menu=await frappe.db.get_doc(menuType,menuName);
				if(!current()) return;
			}
			if (editable && menu && ((cause==="canteen" && menu.canteen!==d.canteen) ||
				(cause==="company" && menu.company!==d.company) ||
				(cause==="service_date" && d.service_date && monday(d.service_date)!==menu.week_start))) {
				menu=null; menuName=null;
				await apply({publication:null});
			}
			if(!current()) return;
			frm._arrivalMenu=menu;
			let message="";
			if(editable && !menuName && site && d.service_date && cause!=="publication") {
				const found=await frappe.db.get_list(menuType,{filters:{company:site.company,canteen:site.name,
					docstatus:1,meal_week:["is","not set"],week_start:monday(d.service_date)},fields:["name"],limit:2});
				if(!current()) return;
				if(found.length===1) {
					menu=await frappe.db.get_doc(menuType,found[0].name);
					if(!current()) return;
					menuName=menu.name;
					await apply({publication:menu.name});
				} else message=found.length?"有多份符合条件的菜单，请选择本批对应的供餐菜单。":"所选供餐周还没有可用的已发布园外菜单。";
			}
			if(!current()) return;
			if(menu && (menu.docstatus!==1 || menu.meal_week)) {
				menu=null; message="请选择已发布的园外供餐菜单。";
			}
			frm._arrivalMenu=menu;
			if(editable && menu && (cause==="publication" || !d.canteen || !d.company) && (d.canteen!==menu.canteen || d.company!==menu.company)) {
				await apply({company:menu.company,canteen:menu.canteen});
				site=(await frappe.db.get_value(siteType,menu.canteen,["name","company","canteen_name","service_mode","service_supplier"])).message;
				if(!current()) return;
				frm._arrivalSite=site;
			}
			if (editable && site && d.supplier!==site.service_supplier && (frm.is_new() || cause==="canteen" || cause==="publication")) {
				await apply({supplier:site.service_supplier || null});
			}
			if(!current()) return;
			if (editable && menu && !d.service_date) {
				const dates=datesIn(menu);
				const today=frappe.datetime.get_today();
				const date=dates.includes(today)?today:dates.length===1?dates[0]:null;
				if(date) await apply({service_date:date});
			}
			if(!current()) return;
			const valid=menu && d.service_date ? mealTypes.filter(m=>menu.meals.some(r=>r.service_date===d.service_date && r.meal_type===m)) : mealTypes;
			const resetMeal=editable && menu && d.service_date && !valid.includes(d.meal_type);
			options(frm,!resetMeal && d.meal_type && !valid.includes(d.meal_type)?[...valid,d.meal_type]:valid);
			if (resetMeal) await apply({meal_type:valid.length===1?valid[0]:""});
			if(!current()) return;

			if(site && !site.service_supplier && !d.docstatus) message="该供餐点尚未配置供餐单位，请先核对食堂档案。";
			heading(frm); preview(frm,message); timeNote(frm);
		} catch {
			if(!current()) return;
			frm._arrivalMenu=null;
			options(frm,mealTypes);
			heading(frm); preview(frm,"暂时无法读取供餐信息。请核对菜单及查看权限。");
			button(frm.fields_dict.meal_preview.$wrapper.find(".th-menu"),"重新读取","th-button",()=>resolve(frm,"retry"));
		}
	}

	frappe.ui.form.on(type,{
		refresh(frm) {
			frappe.require(css);
			frm.page.main.addClass("th-form-page");
			frm._arrivalSite=null;frm._arrivalMenu=null;
			frm.set_query("canteen",()=>({filters:{...(frm.doc.company?{company:frm.doc.company}:{}),service_mode:"园外供餐",disabled:0}}));
			frm.set_query("publication",()=>({filters:{...(frm.doc.company?{company:frm.doc.company}:{}),
				...(frm.doc.canteen?{canteen:frm.doc.canteen}:{}),docstatus:1,meal_week:["is","not set"]}}));
			heading(frm);preview(frm);resultOptions(frm);decision(frm);
			return resolve(frm,"refresh");
		},
		company:frm=>resolve(frm,"company"),canteen:frm=>resolve(frm,"canteen"),publication:frm=>resolve(frm,"publication"),
		service_date:frm=>resolve(frm,"service_date"),meal_type(frm) {if(!frm._arrivalApplying) preview(frm);},
		prepared_at:timeNote,arrived_at:timeNote,served_at:timeNote,result:decision
	});
})();
