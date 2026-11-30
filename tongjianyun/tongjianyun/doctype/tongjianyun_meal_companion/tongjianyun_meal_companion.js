(() => {
	const type = "Tongjianyun Meal Companion";
	const finding = "Tongjianyun Canteen Finding";
	const prefix = "tongjianyun.canteen_ops.companion_form.";
	const css = "/assets/tongjianyun/css/meal_companion.css";
	const ratings = [
		["满意", "check", "good"],
		["需改进", "pencil", "improve"],
		["发现食品安全问题", "triangle-alert", "risk"]
	];
	const meals = ["早餐","早点","午餐","午点","晚餐"];
	const editable = (frm, field) => !frm.doc.docstatus && frm.fields_dict[field].get_status() === "Write";
	const tone = value => ratings.find(r => r[0] === value)?.[2] || "neutral";
	const icon = name => $(frappe.utils.icon(name,"sm")).attr("aria-hidden","true");
	const label = (group, tag, cls, value) => $("<"+tag+">",{class:cls}).text(value).appendTo(group);
	const action = (group, title, run) => $("<button>",{type:"button",class:"tc-action"}).text(title).on("click",run).appendTo(group);

	function sourceMode(frm) {
		return frm.doc.external_handover ? "outside" : frm.doc.meal_day ? "inside" : frm._compMode || "inside";
	}
	function formHeader(frm) {
		const d = frm.doc, summary = frm.fields_dict.companion_summary.$wrapper.empty();
		const head = $("<header>",{class:"tc-hero tc-form-hero"}).appendTo(summary);
		const body = $("<div>",{class:"tc-hero-body"}).appendTo(head);
		if (d.meal_date || d.company) label(body,"div","tc-meta",[d.company,d.meal_date].filter(Boolean).join("　·　"));
		label(body,"h2","",frm.is_new() ? "登记一次陪餐" : (d.meal_type || "")+"陪餐记录");
		if (d.docstatus === 1) {
			const tags = $("<div>",{class:"tc-tags"}).appendTo(body);
			label(tags,"span","tc-rating tc-"+tone(d.evaluation),d.evaluation);
			label(tags,"span","tc-byline","陪餐人 · "+(frappe.user.full_name(d.companion) || d.companion || ""));
		} else {
			label(body,"p","",d.docstatus === 2 ? "本次陪餐记录已取消。" : "记录本人实际参加的餐次，留下对菜品、供餐及师生意见的评价。");
		}
		$("<div>",{class:"tc-follow","aria-live":"polite"}).appendTo(summary);
	}

	async function showFollowUp(frm) {
		const d = frm.doc, dest = frm.fields_dict.companion_summary.$wrapper.find(".tc-follow")[0];
		if (!dest || d.docstatus !== 1 || !["需改进","发现食品安全问题"].includes(d.evaluation)) return;
		const bar=$(dest).addClass("tc-follow-active");
		label(bar,"strong","",d.evaluation === "需改进" ? "改进跟进" : "食品安全问题跟进");
		try {
			const {message} = await frappe.call({method:prefix+"follow_up",type:"GET",args:{name:d.name}});
			if (!dest.isConnected || frm.doc.name !== d.name) return;
			if (message.records?.length) {
				for (const row of message.records) {
					$("<a>",{class:"tc-action",href:frappe.utils.get_form_link(finding,row.name)})
						.text("查看整改 · "+row.progress).appendTo(bar);
				}
			} else if (message.key) {
				action(bar,"发起整改",() => {
					const dlg = new frappe.ui.Dialog({title:"发起本餐整改",fields:[
						{fieldtype:"Link",fieldname:"assigned_to",label:"整改人",options:"User",reqd:1},
						{fieldtype:"Date",fieldname:"due_date",label:"整改期限",reqd:1,min_date:frappe.datetime.get_today()}
					],primary_action_label:"建立整改记录",async primary_action(values) {
						const {message:name} = await frappe.call({method:"tongjianyun.canteen_ops.reports.create_finding",
							args:{...values,canteen:d.canteen,key:message.key,from_date:d.meal_date,to_date:d.meal_date},freeze:true});
						dlg.hide();
						return frappe.set_route("Form",finding,name);
					}});
					dlg.show();
				});
			} else label(bar,"span","tc-byline","由有权限的人员跟进本餐意见。");
		} catch {
			if (dest.isConnected) action(bar,"重新读取整改进度",() => {formHeader(frm);showFollowUp(frm);});
		}
	}

	function drawSource(frm) {
		const mode = sourceMode(frm), d = frm.doc;
		const area = frm.fields_dict.source_switch.$wrapper.empty();
		frm.page.main.attr("data-tc-mode",mode);
		if (!editable(frm,"company") && !editable(frm,"meal_day") && !editable(frm,"external_handover")) return;
		const bar = $("<div>",{class:"tc-source-box"}).appendTo(area);
		const group = $("<div>",{class:"tc-tabs",role:"group","aria-label":"供餐来源"}).appendTo(bar);
		for (const [value,name,symbol] of [["inside","园内厨房","utensils"],["outside","园外供餐","truck"]]) {
			const btn=$("<button>",{type:"button","aria-pressed":String(mode===value)}).append(icon(symbol),document.createTextNode(name)).appendTo(group);
			btn.on("click",async () => {
				if (mode===value) return;
				const previous = mode==="inside" ? "meal_day" : "external_handover";
				const switchTo = async () => {
					frm._compMode=value;
					if (frm.doc[previous]) await frm.set_value(previous,null);
					drawSource(frm);
					frm.fields_dict[value==="inside"?"meal_day":"external_handover"].set_focus();
				};
				if (d[previous]) frappe.confirm("切换后需重新选择本餐来源，已填写的评价会保留。",switchTo);
				else await switchTo();
			});
		}
		const message = frm._compSourceNote || (mode==="inside" ? "按日期查找已确认实际供餐人数的厨房执行日。" : "按日期或餐次查找已接收的到园交接单。");
		label(bar,"small","tc-hint",message);
	}

	function drawRatings(frm) {
		const field=frm.fields_dict.evaluation;
		const wrap=field.$wrapper;
		wrap.find(".tc-rating-options").remove();
		wrap.removeClass("tc-enhanced");
		if (!editable(frm,"evaluation") || !field.$input?.length) return;
		const choices=$("<div>",{class:"tc-rating-options",role:"radiogroup","aria-label":"陪餐评价（必填）"}).insertAfter(field.$input);
		for (const [name,symbol,color] of ratings) {
			const item=$("<label>",{class:"tc-choice tc-"+color}).appendTo(choices);
			$("<input>",{type:"radio",name:"tc-rating-"+frm.doc.name,value:name,"aria-label":name}).prop("checked",frm.doc.evaluation===name)
				.on("change",() => frm.set_value("evaluation",name)).appendTo(item);
			$("<span>",{class:"tc-choice-face"}).append(icon(symbol),document.createTextNode(name)).appendTo(item);
		}
		wrap.addClass("tc-enhanced");
	}

	function evaluationChanged(frm) {
		frm.fields_dict.evaluation.$wrapper.find(".tc-rating-options input").each((_,input) => {input.checked=input.value===frm.doc.evaluation;});
		const hints={"满意":"哪些菜品或供餐安排受到欢迎？可写下师生的原话。","需改进":"哪道菜或哪个环节需要改进？请写下具体意见。",
			"发现食品安全问题":"请记录发现时间、涉及菜品和现场处理情况。"};
		frm.fields_dict.feedback.$input?.attr("placeholder",hints[frm.doc.evaluation] || "写下现场观察，例如菜品口感、供餐情况或师生意见。");
	}

	function setMealOptions(frm, choices) {
		const options=["",...choices].join("\n");
		if (frm.fields_dict.meal_type.df.options !== options) frm.set_df_property("meal_type","options",options);
	}

	function sourceKey(frm) {return [frm.doc.name,frm.doc.meal_day,frm.doc.external_handover].join("|");}

	async function updateSource(frm, changed) {
		const key=sourceKey(frm), d=frm.doc;
		const version=frm._compVersion=(frm._compVersion||0)+1;
		frm._compSourceNote="";
		if (!d.meal_day && !d.external_handover) {
			setMealOptions(frm,meals);
			if (changed && d.meal_date) await frm.set_value("meal_date",null);
			drawSource(frm);
			return;
		}
		drawSource(frm);
		const current=()=>frm._compVersion===version && sourceKey(frm)===key;
		try {
			const {message:source}=await frappe.call({method:prefix+"source_context",type:"GET",
				args:{meal_day:d.meal_day,external_handover:d.external_handover,canteen:d.canteen}});
			if (!current()) return;
			const value=source.meals.includes(d.meal_type)?d.meal_type:(source.meals.length===1?source.meals[0]:"");
			setMealOptions(frm,source.meals);
			await frm.set_value({company:source.company,canteen:source.canteen,meal_date:source.date,meal_type:value});
			if (!current()) return;
			frm._compSourceNote=source.meals.length ? "供餐日期和可登记餐次已从来源单带入。" : "这份厨房执行单还没有可登记的餐次，请先确认本餐实际供餐人数并核对食谱。";
			drawSource(frm);
			formHeader(frm);
		} catch {
			if (!current()) return;
			setMealOptions(frm,meals);
			frm._compSourceNote="未能带入供餐信息，请核对所选来源和访问权限。";
			drawSource(frm);
		}
	}

	frappe.ui.form.on(type,{
		setup(frm) {
			const sourceQuery=()=>({query:prefix+"search_sources",filters:{company:frm.doc.company,canteen:frm.doc.canteen}});
			frm.set_query("meal_day",sourceQuery);
			frm.set_query("external_handover",sourceQuery);
		},
		refresh(frm) {
			frappe.require(css);
			frm.page.main.addClass("tc-form-page");
			if (frm._compDoc !== frm.doc.name) {
				frm._compDoc=frm.doc.name; frm._compMode=null; frm._compSourceNote=""; frm._compVersion=(frm._compVersion||0)+1;
			}
			formHeader(frm);
			drawSource(frm);
			drawRatings(frm);
			evaluationChanged(frm);
			if (frm.is_new() && (frm.doc.meal_day || frm.doc.external_handover)) return updateSource(frm,false);
			setMealOptions(frm,meals);
			return showFollowUp(frm);
		},
		meal_day:frm=>updateSource(frm,true), external_handover:frm=>updateSource(frm,true),
		meal_type(frm) { if (!frm.doc.docstatus) formHeader(frm); },
		evaluation:evaluationChanged
	});
})();
