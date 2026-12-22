(() => {
	const f = frappe;
	const policy = "Tongjianyun Canteen Policy";
	const canteenType = "Tongjianyun Canteen";
	const suggestedNames = new WeakMap();
	const tickets = ["送货单", "产品合格证明", "检疫证明"];
	const basicFields = ["company", "canteen", "policy_name", "from_date", "to_date", "purchase_assignee"];
	const sections = {
		scope_section: ["users-round", "选择园所与食堂，设置规则有效期及采购经办人。"],
		parameter_section: ["sliders-horizontal", "设置历史成交价、合同价格偏差和比价下单参数。"],
		purchase_section: ["shopping-cart", ""],
		safety_section: ["shield-check", "设置收货所需的现场凭证和复核要求。"],
		evidence_section: ["clipboard-list", "指定不同食材到货时要核对的票证。"],
		reminder_section: ["calendar-days", "设置临期提醒天数和成品留样标准。"],
		finance_section: ["coins", "设置对账和结算要求，并安排有具体日期的培训或凭证事项。"],
		attachment_section: ["file-up", "上传地方报送模板，补充报送或存档说明。"],
	};
	const steps = [
		{name: "basics_tab", icon: "settings", next: "下一步：采购与验收", tip: "填写适用范围、有效期和经办人，保存后进入采购与验收。"},
		{name: "purchasing_tab", icon: "package", next: "下一步：财务与对账", tip: "至少添加一种验收票证。食材分类留空时，该票证适用于所有食材。"},
		{name: "finance_tab", icon: "coins", tip: "核对结算设置后提交规则，系统按生效日期和截止日期执行。"},
	];
	const decorations = {
		company: ["house", "请选择园所"],
		canteen: ["utensils", "请选择食堂"],
		policy_name: ["tag", "请输入规则名称"],
		from_date: ["calendar-days", "请选择生效日期"],
		to_date: ["calendar-days", "请选择截止日期"],
		purchase_assignee: ["user-round", "请选择采购经办人"],
		finance_reviewer: ["user-round", "请选择财务审核人"],
		cost_center: [null, "请选择成本中心"],
		settlement_limit: [null, "0 表示不限额"],
		remarks: [null, "请输入备注信息（可选）"],
	};
	const canEdit = frm => frm.doc.docstatus === 0 && !frm.read_only &&
		Boolean(frm.is_new() ? frm.perm?.[0]?.create : frm.perm?.[0]?.write);
	const icon = name => $('<span class="tjy-policy-icon" aria-hidden="true">').html(f.utils.icon(name, "md"));

	function button(parent, label, style, action, symbol) {
		const control = $('<button type="button" class="btn">').addClass(style).text(label).appendTo(parent);
		if (symbol) control.prepend(icon(symbol));
		control.on("click", () => action(control[0]));
		return control;
	}

	function renderHeader(frm) {
		const doc = frm.doc;
		const tabs = frm.layout.tab_link_container.closest(".form-tabs-list");
		let header = tabs.prev(".tjy-policy-header");
		if (!header.length) {
			header = $('<header class="tjy-policy-header">').insertBefore(tabs);
			header.append(icon("shopping-cart").addClass("tjy-policy-mark"));
			const copy = $('<div class="tjy-policy-heading">').appendTo(header);
			const title = $('<div class="tjy-policy-title">').appendTo(copy);
			title.append($("<h2>").text("食堂采购与结算规则"), $('<span class="tjy-policy-state">'));
			$("<p>").text("设置采购范围、收货验收要求和供应商对账规则。").appendTo(copy);
		}
		const today = f.datetime.get_today();
		const state = doc.docstatus === 0 ? "草稿" : doc.docstatus === 2 ? "已取消" :
			today < doc.from_date ? "待生效" : today > doc.to_date ? "已到期" : "执行中";
		header.find(".tjy-policy-state").text(state).attr("data-state", state);
	}

	function decorateControls(frm) {
		for (const [name, [symbol, description]] of Object.entries(sections)) {
			const section = frm.layout.sections_dict[name];
			const head = section?.wrapper.children(".section-head");
			if (!head?.length || head.children(".tjy-policy-card-copy").length) continue;
			const indicator = head.children(".collapse-indicator").detach();
			head.empty().append(icon(symbol).addClass("tjy-policy-mark"));
			const copy = $('<div class="tjy-policy-card-copy">').appendTo(head);
			$("<h3>").text(section.df.label).appendTo(copy);
			if (description) $("<p>").text(description).appendTo(copy);
			head.append(indicator);
		}

		for (const [name, [symbol, placeholder]] of Object.entries(decorations)) {
			const field = frm.fields_dict[name];
			field.$input?.attr("placeholder", placeholder);
			if (!symbol) continue;
			const wrapper = field.$wrapper.find(".control-input-wrapper").first();
			if (!wrapper.children(".tjy-policy-icon").length) wrapper.prepend(icon(symbol));
		}
		const portion = frm.fields_dict.custom_tjy_portion_item;
		const rate = frm.fields_dict.custom_tjy_portion_rate;
		if (portion && rate) {
			let settings = portion.$wrapper.parent(".tjy-policy-portion");
			if (!settings.length) {
				settings = $('<details class="tjy-policy-portion">').insertAfter(frm.fields_dict.finance_reviewer.$wrapper);
				$("<summary>").text("园外供餐计价").appendTo(settings);
				settings.append(portion.$wrapper, rate.$wrapper);
			}
			if (frm.doc.custom_tjy_portion_item || frm.doc.custom_tjy_portion_rate) settings.prop("open", true);
		}
		const textarea = frm.fields_dict.remarks.$input?.filter("textarea");
		if (!textarea?.length) return;
		let count = textarea.next(".tjy-policy-count");
		if (!count.length) {
			textarea.css("height", "");
			count = $('<span class="tjy-policy-count">').insertAfter(textarea);
		}
		const update = () => count.text((textarea.val() || "").length + " / 500");
		textarea.attr("maxlength", 500).off("input.tjyPolicy").on("input.tjyPolicy", update);
		update();
	}

	function checkBasics(frm) {
		const doc = frm.doc;
		const missing = basicFields.find(field => !doc[field]);
		if (!missing && doc.from_date <= doc.to_date) return true;
		const field = missing || "to_date";
		frm.layout.select_tab("basics_tab");
		frm.fields_dict[field].$input?.trigger("focus");
		f.show_alert({message: missing ? "请填写「" + frm.fields_dict[field].df.label + "」。" : "截止日期须晚于或等于生效日期。", indicator: "orange"});
		return false;
	}

	function checkEvidence(frm) {
		if (frm.doc.evidence_rules?.length) return true;
		frm.layout.select_tab("purchasing_tab");
		frm.fields_dict.evidence_shortcuts.$wrapper.find("button").first().trigger("focus");
		f.show_alert({message: "请在「采购与验收」中至少添加一种验收票证。", indicator: "orange"});
		return false;
	}

	function saveDraft(frm, btn, done) {
		if (!canEdit(frm) || !checkBasics(frm)) return;
		if (!frm.is_new() && !frm.is_dirty()) {
			if (done) done();
			else f.show_alert("草稿已保存");
			return;
		}
		return frm.save("Save", result => {
			if (!result?.exc && done) {
				const savedName = result?.docs?.[0]?.name || frm.doc.name;
				f.after_ajax(() => {
					if (cur_frm === frm && frm.doc.name === savedName && canEdit(frm) && !frm.is_new() && !frm.is_dirty()) done();
				});
			}
		}, btn);
	}

	function renderActions(frm) {
		const guided = canEdit(frm) && !frm.toolbar.has_workflow();
		frm.$wrapper.toggleClass("tjy-policy-guided", guided);
		for (const [index, step] of steps.entries()) {
			const tab = frm.layout.tabs.find(tab => tab.df.fieldname === step.name);
			if (!tab) continue;
			const nav = tab.tab_link.find(".nav-link");
			if (!nav.children(".tjy-policy-icon").length) nav.prepend(icon(step.icon));
			const pane = tab.wrapper;
			let tip = pane.children(".tjy-policy-tip");
			if (!tip.length) {
				tip = $('<aside class="tjy-policy-tip">').appendTo(pane);
				tip.append(icon("info"), $("<strong>").text("配置提示"), $("<span>").text(step.tip));
			}
			tip.toggle(canEdit(frm));
			let footer = pane.children(".tjy-policy-actions");
			if (!footer.length) footer = $('<footer class="tjy-policy-actions">').appendTo(pane);
			footer.toggleClass("is-visible", guided).empty();
			if (!guided) continue;
			button(footer, "保存草稿", "tjy-policy-secondary", btn => saveDraft(frm, btn), "save");
			if (step.next) {
				const next = button(footer, step.next, "tjy-policy-primary", btn => {
					if (index === 1 && !checkEvidence(frm)) return;
					saveDraft(frm, btn, () => frm.layout.select_tab(steps[index + 1].name));
				});
				next.append(icon("arrow-right"));
			} else if (frm.perm?.[0]?.submit) {
				const submit = button(footer, "提交规则", "tjy-policy-primary", btn => {
					if (checkBasics(frm) && checkEvidence(frm)) saveDraft(frm, btn, () => frm.savesubmit(btn));
				});
				submit.append(icon("arrow-right"));
			}
		}
	}

	function upload(frm, btn, files) {
		saveDraft(frm, btn, () => {
			const name = frm.doc.name;
			new f.ui.FileUploader({
				doctype: policy, docname: name, fieldname: "report_template", frm, files,
				dialog_title: "上传地方报送模板",
				allow_multiple: false, make_attachments_public: 0, allow_toggle_private: false,
				allow_web_link: false, allow_google_drive: false, allow_take_photo: false,
				disable_file_browser: true, allow_toggle_optimize: false,
				restrictions: {
					max_file_size: 10 * 1024 * 1024,
					allowed_file_types: [".pdf", ".xls", ".xlsx", ".doc", ".docx"],
				},
				on_success(file) {
					if (cur_frm === frm && frm.doc.name === name && canEdit(frm) && file.file_url?.startsWith("/private/files/")) {
						return frm.fields_dict.report_template.on_upload_complete(file);
					}
				},
			});
		});
	}

	function renderUpload(frm) {
		const field = frm.fields_dict.report_template;
		const control = field.$wrapper.find(".control-input").first();
		const visible = canEdit(frm) && !frm.doc.report_template && field.disp_status === "Write";
		field.$wrapper.toggleClass("tjy-policy-upload-ready", visible);
		let drop = control.children(".tjy-policy-drop");
		if (!visible) {
			drop.remove();
			return;
		}
		if (drop.length) return;
		drop = $('<button type="button" class="tjy-policy-drop">').appendTo(control);
		const label = $('<span class="tjy-policy-upload-label">').appendTo(drop);
		label.append(icon("cloud-upload"), $("<strong>").text("点击上传文件"), $("<span>").text("或拖放文件到此处"));
		$("<small>").text("支持 PDF、Excel、Word，单个文件不超过 10 MB").appendTo(drop);
		drop.on("click", e => upload(frm, e.currentTarget));
		drop.on("dragover dragleave", e => {
			e.preventDefault();
			drop.toggleClass("is-dragging", e.type === "dragover");
		});
		drop.on("drop", e => {
			e.preventDefault();
			drop.removeClass("is-dragging");
			const files = Array.from(e.originalEvent.dataTransfer.files);
			if (files.length === 1) upload(frm, e.currentTarget, files);
			else f.show_alert({message: "请选择一个报送模板。", indicator: "orange"});
		});
	}

	function renderTickets(frm) {
		const grid = frm.fields_dict.evidence_rules.grid;
		const editable = canEdit(frm) && grid.is_editable() && !grid.cannot_add_rows;
		frm.toggle_display("evidence_shortcuts", editable);
		const wrap = frm.fields_dict.evidence_shortcuts.$wrapper.empty();
		if (!editable) return;
		const actions = $('<div class="tjy-policy-tickets" role="group" aria-label="添加常用票证">').appendTo(wrap);
		for (const ticket of tickets) {
			const present = (frm.doc.evidence_rules || []).some(r => !r.item_group && r.evidence_type === ticket);
			$('<button type="button">').text((present ? "✓ " : "＋ ") + ticket).prop("disabled", present)
				.appendTo(actions).on("click", () => {
					frm.add_child("evidence_rules", {evidence_type: ticket});
					frm.refresh_field("evidence_rules");
					frm.dirty();
					renderTickets(frm);
				});
		}
	}

	function suggestName(frm) {
		if (!frm.is_new() || frm.doc.amended_from || !frm.doc.from_date) return;
		if (frm.doc.policy_name && frm.doc.policy_name !== suggestedNames.get(frm.doc)) return;
		const suggestion = frm.doc.from_date + " 食堂采购与结算规则";
		suggestedNames.set(frm.doc, suggestion);
		if (frm.doc.policy_name !== suggestion) return frm.set_value("policy_name", suggestion);
	}

	async function suggestCanteen(frm) {
		const doc = frm.doc;
		const company = doc.company;
		if (!company || doc.canteen || !f.model.can_read(canteenType)) return;
		const rows = await f.db.get_list(canteenType, {filters: {company, disabled: 0}, fields: ["name"], limit: 2});
		if (rows.length === 1 && frm.doc === doc && doc.company === company && !doc.canteen && doc.docstatus === 0) {
			await frm.set_value("canteen", rows[0].name);
		}
	}

	f.ui.form.on(policy, {
		setup(frm) {
			frm.set_query("cost_center", () => ({filters: {company: frm.doc.company, is_group: 0, disabled: 0}}));
			frm.set_query("purchase_assignee", () => ({filters: {enabled: 1, user_type: "System User"}}));
			frm.set_query("finance_reviewer", () => ({query:"tongjianyun.canteen_ops.reviewers.candidates",
				filters:{canteen:frm.doc.canteen || ""}}));
			frm.set_query("employee", "weekly_duties", () => ({filters: {company: frm.doc.company}}));
		},
		async onload(frm) {
			frm.__policyCompany = frm.doc.company;
			if (!frm.is_new()) return;
			await suggestName(frm);
			const company = f.defaults.get_user_default("Company");
			if (!frm.doc.company && company) await frm.set_value("company", company);
			else await suggestCanteen(frm);
		},
		async company(frm) {
			if (frm.__policyCompany && frm.__policyCompany !== frm.doc.company) {
				await frm.set_value({canteen: null, cost_center: null, finance_reviewer: null});
			}
			frm.__policyCompany = frm.doc.company;
			await suggestCanteen(frm);
		},
		from_date: suggestName,
		report_template: renderUpload,
		before_submit(frm) {
			if (!checkEvidence(frm)) f.validated = false;
		},
		refresh(frm) {
			if (frm.doc.docstatus === 1 && frm.doc.finance_reviewer && frm.perm?.[0]?.submit) {
				frm.add_custom_button("更正财务审核人", () => f.prompt([
					{fieldname:"reviewer", label:"新审核人（仅限原审核人无权或与制单人冲突）", fieldtype:"Link", options:"User",
						reqd:1, get_query:() => ({query:"tongjianyun.canteen_ops.reviewers.candidates",filters:{canteen:frm.doc.canteen}})},
					{fieldname:"reason", label:"更正原因（影响本规则下所有待审单，已审单保留）", fieldtype:"Small Text", reqd:1}
				], async values => {
					await f.call({method:"tongjianyun.canteen_ops.reviewers.correct", args:{...values,name:frm.doc.name,modified:frm.doc.modified},freeze:true});
					await frm.reload_doc();
				}, "更正财务审核人", "确认并记录更正"));
			}
			if (frm.doc.docstatus === 1 && !frm.doc.cost_center) {
				frm.set_intro("规则尚缺成本中心，生成发票草稿前请由财务负责人核对归属。", "orange");
				if (frm.perm?.[0]?.submit && frm.perm?.[0]?.write) {
					frm.add_custom_button("补齐成本中心", () => f.prompt({
						fieldname:"cost_center", fieldtype:"Link", options:"Cost Center", label:"本校成本中心", reqd:1,
						description:"仅补齐空项，保存后不能直接更改。请核对财务归属。",
						get_query: () => ({filters:{company:frm.doc.company,is_group:0,disabled:0}})
					}, async ({cost_center}) => {
						await f.call({method:"tongjianyun.canteen_ops.purchasing.complete_cost_center",
							args:{name:frm.doc.name,modified:frm.doc.modified,cost_center},freeze:true});
						await frm.reload_doc();
					},"核对食堂成本归属","确认补齐"));
				}
			}
			frm.$wrapper.addClass("tjy-policy-desk");
			frm.page.main.addClass("tjy-policy-form");
			renderHeader(frm);
			decorateControls(frm);
			renderActions(frm);
			renderUpload(frm);
			renderTickets(frm);
			frm.add_custom_button("使用说明", () => f.msgprint({
				title: "食堂采购与结算规则",
				message: "<ol><li>基本设置填写园所、食堂、有效期和采购经办人。</li><li>采购与验收设置采购方式、验收要求和至少一种票证。</li><li>财务与对账可补充结算审核、计划事项和地方报送模板。提交后按有效期执行。</li></ol>",
			}));
		},
	});
	f.ui.form.on("Tongjianyun Canteen Evidence Rule", {
		evidence_rules_add: renderTickets, evidence_rules_remove: renderTickets,
		evidence_type: renderTickets, item_group: renderTickets,
	});
})();
