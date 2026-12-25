(() => {
	const f = frappe;
	if (f.tgyCanteenFormsLoaded) return;
	f.tgyCanteenFormsLoaded = true;
	const prefix = "tongjianyun.canteen_ops.";
	const site = "Tongjianyun Canteen";
	const term = "Tongjianyun Meal Term Project";
	const dispatch = "Tongjianyun Canteen Purchase Dispatch";
	const delivery = "Tongjianyun Canteen Delivery";
	const receiving = "Tongjianyun Canteen Receiving";
	const sample = "Tongjianyun Food Sample";
	const companion = "Tongjianyun Meal Companion";
	const statement = "Tongjianyun Canteen Reconciliation";
	const finding = "Tongjianyun Canteen Finding";
	const voucher = "Tongjianyun Canteen Finance Request";
	const review = "Tongjianyun Canteen Price Review";
	const rule = "Tongjianyun Canteen Policy";

	const api = async (method, args = {}, type = "POST") =>
		(await f.call({ method: prefix + method, args, type, freeze: type !== "GET" })).message;
	const open = (doctype, name) => f.set_route("Form", doctype, name);
	const change = async (frm, method, args) => {
		if (frm.is_dirty()) await frm.save();
		await api(method, { name: frm.doc.name, ...args });
		await frm.reload_doc();
	};
	const dialog = (title, fields, primary_action, primary_label = "确认") => {
		const modal = new f.ui.Dialog({
			title, fields, primary_action_label: primary_label,
			async primary_action(values) {
				await primary_action(values);
				modal.hide();
			}
		});
		modal.show();
	};
	const option = (field, label, fieldtype, options, defaultValue) => ({
		fieldname: field, label, fieldtype, reqd: 1, options, default: defaultValue
	});
	const saved = (frm) => !frm.is_new();
	const role = (...roles) => roles.some((name) => f.user_roles.includes(name));
	const allowed = (doctype, perm = "create") => (f.boot.user.can_create || []).includes(doctype) ||
		(perm === "write" && (f.boot.user.can_write || []).includes(doctype)) || f.session.user === "Administrator";
	const newDoc = (doctype, defaults) => f.new_doc(doctype, defaults);
	const photoExisting = (frm) => {
		if (frm.is_new()) frm.set_intro("先保存单据，再把私有附件上传到本单。", "blue");
	};

	function setSiteQuery(frm) {
		if ([sample,companion,finding].includes(frm.doctype) && !role("System Manager") && role("园务负责人","保健与食品安全员")) {
			frm.set_query("company",()=>({query:prefix+"meal_operations.scope_links",filters:{}}));
		}
		frm.set_query("canteen", () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
	}
	function showLabels(doctype, names, foodLots = false) {
		const pop = window.open("", "_blank", "width=620,height=720");
		if (!pop) {
			f.msgprint("请允许打开打印窗口。");
			return;
		}
		const doc = pop.document;
		doc.title = "膳食标签打印";
		const style = doc.createElement("style");
		style.textContent = "body{font:14px system-ui;margin:16px;color:#111}.label{box-sizing:border-box;width:68mm;min-height:43mm;border:1px solid #bbb;padding:10px;margin:0 0 8px;break-inside:avoid;display:grid;grid-template-columns:1fr 24mm;gap:3px}.label h2{margin:0;font-size:16px}.label p{margin:3px 0}.label img{width:24mm;align-self:center}.text{min-width:0;overflow-wrap:anywhere}";
		doc.head.append(style);
		const state = doc.createElement("p");
		state.textContent = "正在生成标签…";
		doc.body.append(state);
		api("ui.get_labels", { doctype, names: JSON.stringify(names), food_lots: foodLots ? 1 : 0 }, "GET").then(async (rows) => {
			if (pop.closed) return;
			state.remove();
			const images = [];
			for (const entry of rows) {
				const label = doc.createElement("section");
				label.className = "label";
				const text = doc.createElement("div");
				text.className = "text";
				const heading = doc.createElement("h2");
				heading.textContent = entry.title;
				text.append(heading);
				for (const line of [entry.name, ...entry.text]) {
					const row = doc.createElement("p");
					row.textContent = line || "";
					text.append(row);
				}
				const image = doc.createElement("img");
				image.alt = "追溯二维码";
				image.src = entry.qr;
				label.append(text, image);
				doc.body.append(label);
				images.push(image.decode().catch(() => null));
			}
			await Promise.all(images);
			pop.focus();
			pop.print();
		}).catch(() => {
			state.textContent = "标签生成失败，请返回列表核对所选记录。";
		});
	}
	f.tgyCanteenPrintLabels = showLabels;

	async function fromWeek(frm, adjustment) {
		const result = await api("purchasing.prepare_dispatch", {
			week_name: adjustment ? frm.doc.meal_week : frm.doc.name,
			meal_adjustment: adjustment ? frm.doc.name : undefined
		});
		if (result.dispatch) return open(dispatch, result.dispatch);
		if (result.request) {
			const summary = f.tjyMealRequestResultText?.(result.request_scope);
			const next = "请由另一位采购审核员核对申请，点击「审核通过并下发」。";
			if (summary) f.show_alert({ message: f.utils.escape_html(summary + next), indicator: "blue" }, 12);
			else f.show_alert(next);
			return open("Material Request", result.request);
		}
		f.msgprint(result.request_scope?.eligible_count === 0
			? "本次没有需要采购的明细，无需生成或下发采购申请。" : "本次没有需要下发的采购申请。");
	}

	f.ui.form.on("Meal Planning Week", {
		refresh(frm) {
			if (frm.doc.docstatus === 1 && allowed("Tongjianyun Meal Publication")) {
				frm.add_custom_button("食谱公示", async () => {
					const type = "Tongjianyun Meal Publication";
					const rows = await f.db.get_list(type, {filters:{meal_week:frm.doc.name,docstatus:["<",2]},limit:1});
                    if(f.tjyMealDesk?.publicationBoard) {
                        const board=await f.tjyMealDesk.publicationBoard();
                        return board.open({name:rows[0]?.name||"",meal_week:frm.doc.name});
                    }
					if (rows.length) return open(type,rows[0].name);
					return f.new_doc(type,{meal_week:frm.doc.name,company:frm.doc.company,
						week_start:frm.doc.week_start,canteen:frm.doc.custom_tjy_canteen});
				});
			}
			if (frm.doc.docstatus === 1 && allowed(dispatch)) {
				frm.add_custom_button("生成 / 下发采购申请", () => fromWeek(frm, false), "采购操作");
			}
		}
	});
	f.ui.form.on("Meal Plan Adjustment", {
		refresh(frm) {
			if (frm.doc.docstatus === 1 && frm.doc.material_request && allowed(dispatch)) {
				frm.add_custom_button("下发单餐变更采购申请", () => fromWeek(frm, true), "采购操作");
			}
		}
	});
	f.ui.form.on("Material Request", {
		refresh(frm) {
			if ((f.router.current_shell || f.app?.sidebar?.current_module) === "膳食与食堂") return;
			if (frm.doc.docstatus !== 1 || frm.doc.material_request_type !== "Purchase" || !allowed(dispatch)) return;
			api("ui.dispatch_source", {request: frm.doc.name}, "GET").then(source => {
				if (!source || f.get_route().at(-1)!==frm.doc.name) return;
				frm.add_custom_button("下发食堂采购", async () => {
					const result = await api("purchasing.prepare_dispatch", source);
					if (result.dispatch) open(dispatch,result.dispatch);
				});
			});
		}
	});
	f.ui.form.on(dispatch, { setup: setSiteQuery });
	f.ui.form.on("Request for Quotation", {
		refresh(frm) {
			if (!saved(frm) || !frm.doc.docstatus) return;
			frm.add_custom_button("查看食材报价对比", () => {
				f.route_options = { quotation_request: frm.doc.name, company: frm.doc.company };
				f.set_route("query-report", "Tongjianyun Canteen Quotation Comparison");
			});
		}
	});
	f.ui.form.on(term, { setup: setSiteQuery });
	f.ui.form.on("Meal Kitchen Day", {
		refresh(frm) {
			if (!saved(frm) || frm.doc.docstatus === 2) return;
			const defaults = { company: frm.doc.company, meal_day: frm.doc.name, meal_date: frm.doc.meal_date };
			for (const [type,label] of [["Tongjianyun Meal Class Feedback","班级进餐反馈"],["Tongjianyun Meal Diet Handover","特殊餐交接"]]) {
				if (allowed(type)) frm.add_custom_button(label,()=>newDoc(type,{company:frm.doc.company,meal_week:frm.doc.meal_week,service_date:frm.doc.meal_date}),"逐餐登记");
			}
			for (const [doctype, label] of [[sample, "登记留样"], [companion, "登记陪餐"]]) {
				if (allowed(doctype)) frm.add_custom_button(label, () => {
					if (doctype !== sample) return newDoc(doctype, defaults);
					f.route_options = {meal_day: frm.doc.name, meal_date: frm.doc.meal_date};
					return f.set_route("List", sample);
				}, "逐餐登记");
			}
		}
	});
	f.ui.form.on(delivery, {
		setup: setSiteQuery,
		delivery_add_evidence(frm) {
			dialog("登记补充票证", [
				option("evidence_type", "票证类型", "Select", [
					"送货单", "产品合格证明", "同批次检验报告", "检疫证明", "肉品品质检验合格证", "食品经营资质", "其他票证"
				], "送货单"),
				{fieldname:"scope", label:"送货单覆盖范围", fieldtype:"Select",
					options:["本次配送全部明细","指定食材"], default:"本次配送全部明细",
					depends_on:"eval:doc.evidence_type === '送货单'"},
				option("reference_no", "票证号", "Data"),
				{ fieldname: "item_code", label: "对应食材", fieldtype: "Select",
					depends_on:"eval:doc.evidence_type !== '送货单' || doc.scope === '指定食材'",
					mandatory_depends_on:"eval:doc.evidence_type === '送货单' && doc.scope === '指定食材'",
					options: [{value:"", label:""}, ...Array.from(new Set(frm.doc.items.map(row => row.item_code)),
						value => ({value, label:frm.doc.__onload?.delivery_item_names?.[value] || value}))] },
				{ fieldname: "lot_number", label: "适用批号", fieldtype: "Data",
					depends_on:"eval:doc.evidence_type !== '送货单' || doc.scope === '指定食材'" },
				{ fieldname: "valid_until", label: "票证有效期", fieldtype: "Date" }
			], (values) => {
				const {scope, ...ticket} = values;
				if (ticket.evidence_type === "送货单" && scope !== "指定食材") {
					ticket.item_code = ticket.lot_number = "";
				}
				new f.ui.FileUploader({
					doctype: delivery, docname: frm.doc.name, allow_multiple: false, make_private: 1,
					async on_success(file) {
						await api("purchasing.add_delivery_evidence", { name: frm.doc.name, ...ticket, attachment: file.file_url });
						await frm.reload_doc();
					}
				});
			}, "选择票证附件");
		},
		async delivery_acceptance_result(frm) {
			const result = await api("purchasing.delivery_acceptance", { name: frm.doc.name }, "GET");
			if (!result.items.length) return f.msgprint(result.stage);
			const summary = new f.ui.Dialog({ title: result.stage,
				fields: [{ fieldname: "result", fieldtype: "HTML" }],
				primary_action_label: result.receiving ? "打开验收单" : "关闭",
				primary_action() {
					summary.hide();
					if (result.receiving) open(receiving, result.receiving);
				}
			});
			const list = $("<ul>");
			for (const row of result.items) {
				list.append($("<li>").text((frm.doc.__onload?.delivery_item_names?.[row.item_code] || row.item_code) + " · 随货 " + row.quantity + " · 合格 " +
					row.accepted + " · 拒收 " + row.rejected + " " + row.uom));
			}
			summary.fields_dict.result.$wrapper.append(list);
			summary.show();
		},
		refresh(frm) {
			if (frm.is_new() || frm.doc.docstatus === 2) return;
			if (frm.doc.progress !== "拒接" && frm.doc.items?.some(row =>
				(row.lot_number || row.receipt_trace_no) && row.manufactured_on && row.expires_on)) {
				frm.add_custom_button("打印食材批次标签", () => showLabels(delivery, [frm.doc.name], true));
			}
			if (frm.doc.docstatus === 1) {
				frm.add_custom_button("打印随货二维码", () => showLabels(delivery, [frm.doc.name]));
				if (frm.doc.progress !== "到货") {
					frm.add_custom_button("查看验收结果", () => frm.trigger("delivery_acceptance_result"));
				}
				if (frm.perm?.[0]?.write && !frm.doc.__onload?.delivery_received) {
					frm.add_custom_button("补充票证或检验报告", () => frm.trigger("delivery_add_evidence"), "履约状态");
				}
			}
		}
	});
	const sync = (frm) => {
		clearTimeout(frm.__tgy_receive_sync);
		if (!frm.__tgy_enable_live_sync || frm.doc.docstatus || frm.is_new() || !navigator.onLine) return;
		frm.__tgy_receive_sync = setTimeout(async () => {
			if (!frm.is_dirty() || f.get_route().at(-1) !== frm.doc.name || !navigator.onLine) return;
			try {
				await frm.save();
				f.show_alert("现场记录已同步");
			} catch {
				f.show_alert({ message: "同步待处理，请核对未保存的验收记录", indicator: "orange" });
			}
		}, 1600);
	};
	f.ui.form.on(receiving, {
		setup: setSiteQuery,
		refresh(frm) {
			if (frm.is_new() || frm.doc.docstatus) return;
			frm.add_custom_button("获取验收定位", () => {
				if (!navigator.geolocation) return f.msgprint("当前设备无法获取定位。");
				navigator.geolocation.getCurrentPosition(async ({ coords }) => {
					await frm.set_value({
						position: coords.latitude.toFixed(6) + "," + coords.longitude.toFixed(6),
						accuracy: coords.accuracy, location_at: f.datetime.now_datetime()
					});
					sync(frm);
				}, () => f.msgprint("定位未成功，请确认浏览器位置权限。"), { enableHighAccuracy: true, timeout: 12000 });
			}, "验收取证");
			frm.add_custom_button(frm.__tgy_enable_live_sync ? "关闭联网自动同步" : "开启联网自动同步", () => {
				frm.__tgy_enable_live_sync = !frm.__tgy_enable_live_sync;
				sync(frm);
				frm.refresh();
			}, "验收取证");
			frm.add_custom_button("同步验收记录", () => frm.save(), "验收取证");
		},
		photo: sync, arrived_at: sync, remarks: sync
	});
	f.ui.form.on("Tongjianyun Canteen Receiving Item", {
		gross_weight: sync, tare_weight: sync, accepted_qty: sync, rejected_qty: sync, reason: sync, evidence_verified: sync
	});
	f.ui.form.on(sample, {
		setup: setSiteQuery,
		validate(frm) {
			const doc = frm.doc;
			if (!doc.sampled_at) return;
			if (doc.meal_date && doc.sampled_at.slice(0, 10) !== doc.meal_date)
				f.throw("留样时间须在所选供餐日 "+doc.meal_date+" 当天。");
			if (doc.sampled_at > f.datetime.now_datetime()) f.throw("留样时间不能晚于当前时间。");
		},
		refresh(frm) {
			photoExisting(frm);
			if (frm.doc.docstatus !== 1) return;
			frm.add_custom_button("生成并打印留样标签", () => showLabels(sample, [frm.doc.name]));
			if (!frm.doc.disposed_at && allowed(sample, "write")) {
				frm.add_custom_button("留样到期处置", () => dialog("留样到期处置",
					[option("reason", "处置说明", "Small Text")], ({ reason }) =>
						change(frm, "safety.dispose_sample", { reason })));
			}
		}
	});
	f.ui.form.on(companion, { setup: setSiteQuery, refresh: photoExisting });
	f.ui.form.on(statement, {
		setup: setSiteQuery,
		async company(frm) {
			if (!frm.doc.company || !frm.is_new() || frm.doc.currency) return;
			const { message } = await f.db.get_value("Company", frm.doc.company, "default_currency");
			if (message?.default_currency) await frm.set_value("currency", message.default_currency);
		},
		refresh(frm) {
			if (frm.doc.docstatus === 2) return;
			if (role("供应商门户") && !role("System Manager")) {
				frm.disable_save();
				frm.fields.forEach((field) => {
					if (field.df.fieldname && f.meta.has_field(statement, field.df.fieldname)) {
						frm.set_df_property(field.df.fieldname, "read_only", 1);
					}
				});
				if (saved(frm) && !frm.doc.docstatus && !frm.doc.supplier_confirmed_at && frm.doc.items.some(row => !row.disputed)) {
					frm.add_custom_button("确认供应商对账", () => frm.trigger("confirm_reconciliation"));
				}
				return;
			}
			if (!frm.doc.docstatus && allowed(statement, "write")) {
				frm.add_custom_button("加载已验收对账明细", async () => {
					for (const field of ["canteen", "supplier", "from_date", "to_date", "currency"]) {
						if (!frm.doc[field]) return f.msgprint("请先选择食堂、供应商、日期和币种。");
					}
					if ((frm.doc.items || []).length) {
						await new Promise((resolve, reject) => f.confirm("重新加载会替换当前未提交明细。", resolve, reject));
					}
					const { canteen, supplier, from_date, to_date, currency } = frm.doc;
					const rows = await api("finance.preview_statement", { canteen, supplier, from_date, to_date, currency, name: saved(frm) ? frm.doc.name : undefined }, "GET");
					frm.clear_table("items");
					for (const row of rows) frm.add_child("items", row);
					frm.refresh_field("items");
				});
			}
			const invoiceWork = frm.doc.__onload?.invoice_work;
			if (invoiceWork?.receipts.length && !invoiceWork.setup) {
				frm.add_custom_button("生成采购发票草稿", () => frm.trigger("create_reconciliation_invoice"));
			}
		},
		create_reconciliation_invoice(frm) {
			const receipts = frm.doc.__onload?.invoice_work?.receipts || [];
			if (!receipts.length) return;
			dialog("核对供应商发票", [
				option("receipt", "采购收货单", "Select", receipts, receipts.length === 1 ? receipts[0] : undefined),
				option("bill_no", "供应商发票号码", "Data"),
				option("bill_date", "发票日期", "Date", undefined, f.datetime.get_today())
			], async values => open("Purchase Invoice", await api("finance.make_invoice", {name:frm.doc.name, ...values})));
		}
	});
	f.ui.form.on(voucher, {
		setup: setSiteQuery,
		refresh(frm) {
			photoExisting(frm);
			if (frm.doc.docstatus !== 1 || !allowed("Journal Entry")) return;
			frm.add_custom_button("生成会计凭证草稿", async () =>
				open("Journal Entry", await api("finance.make_journal_entry", { name: frm.doc.name })));
		}
	});
	f.ui.form.on(finding, {
		setup: setSiteQuery,
		refresh(frm) {
			if (!saved(frm) || !allowed(finding, "write")) return;
			const alarm = /^TJ[ALW]-/.test(frm.doc.finding_key || "");
			if (alarm) {
				for (const key of ["assigned_to", "due_date", "finding_title", "review_note", "source_type", "source"])
					frm.set_df_property(key, "read_only", 1);
				frm.set_intro(frm.doc.progress === "待整改"
					? "监管整改由责任人填写说明并上传私有照片（JPEG、PNG 或 WebP），保存后提交。"
					: "该记录由区域监管中心复核，请在对应的预警、监管台账或违规整改跟踪中核对结果。", "blue");
			}
			if (frm.doc.progress === "待整改" && (frm.doc.assigned_to === f.session.user || (!alarm && role("System Manager")))) {
				frm.add_custom_button("提交整改", () => change(frm, "safety.advance_finding", { action: "提交整改" }));
			}
			if (!alarm && frm.doc.progress === "待复核" && role("System Manager", "园务负责人")) {
				for (const action of ["通过", "退回"]) {
					frm.add_custom_button(action, () => dialog("复核整改",
						[option("note", "复核意见", "Small Text")], ({ note }) =>
							change(frm, "safety.advance_finding", { action, note })), "整改复核");
				}
			}
		}
	});
	f.ui.form.on(rule, { setup: setSiteQuery });
	for (const doctype of [review, "Tongjianyun Canteen Training"]) {
		f.ui.form.on(doctype, { setup: setSiteQuery, refresh: photoExisting });
	}
	const serviceModes = [
		{ value: "自主经营", icon: "salad", description: "由本园自主建设和运营食堂" },
		{ value: "委托承包", icon: "handshake", description: "委托第三方单位承包供餐" },
		{ value: "园外供餐", icon: "truck", description: "由外部供餐单位统一配送" },
	];
	const profileSections = {
		section_company: "file-text",
		section_service: "utensils",
		section_raw_warehouse: "package",
		section_status: "layers",
	};
	const profileFieldIcons = {
		company: "building-2",
		canteen_name: "utensils",
		manager: "user-round",
		raw_warehouse: "warehouse",
		kitchen_warehouse: "cooking-pot",
		quarantine_warehouse: "shield-check",
		service_supplier: "building-2",
		service_contract: "file-text",
		responsibilities: null,
	};
	const profileIcon = (name) => $('<span class="tjy-canteen-icon" aria-hidden="true">').html(f.utils.icon(name, "md"));

	function decorateCanteenProfile(frm) {
		const page = frm.layout.wrapper.children(".form-page").first();
		if (!page.children(".tjy-canteen-hero").length) {
			const hero = $('<header class="tjy-canteen-hero">').prependTo(page);
			hero.append(profileIcon("store"));
			const copy = $('<div class="tjy-canteen-hero-copy">').appendTo(hero);
			$("<h2>").text("食堂资质与场所档案").appendTo(copy);
			$("<p>").text("建立园所食堂信息，明确供餐与仓储等基础资料，便于合规管理与追溯。").appendTo(copy);
		}

		for (const [field, icon] of Object.entries(profileSections)) {
			const heading = page.children(`[data-fieldname="${field}"]`).children(".section-head");
			if (!heading.children(".tjy-canteen-icon").length) {
				heading.prepend(profileIcon(icon));
				if (field === "section_service") {
					$('<span class="tjy-canteen-required" aria-hidden="true">').text("*").appendTo(heading);
				}
			}
		}
		for (const [field, icon] of Object.entries(profileFieldIcons)) {
			const control = frm.fields_dict[field];
			control.$wrapper.addClass("tjy-canteen-field");
			if (!icon) continue;
			control.$wrapper.addClass("tjy-canteen-with-icon");
			const input = control.$wrapper.find(".control-input-wrapper").first();
			if (!input.children(".tjy-canteen-icon").length) input.prepend(profileIcon(icon));
		}
		frm.fields_dict.canteen_name.$input?.attr("placeholder", "请输入食堂名称");

		const save = frm.page.btn_primary;
		const saveLabel = save.find(".es-button__label").first();
		if (saveLabel.text() === __("Save") && !save.children(".tjy-canteen-save-icon").length) {
			saveLabel.before(profileIcon("save").addClass("tjy-canteen-save-icon"));
		}
		const menuButton = frm.page.menu_btn_group.children("button");
		if (!menuButton.children(".tjy-canteen-menu-label").length) {
			menuButton.children("svg").addClass("tjy-canteen-menu-ellipsis");
			$('<span class="tjy-canteen-menu-label">').text("更多").appendTo(menuButton);
			menuButton.append(profileIcon("chevron-down").addClass("tjy-canteen-menu-label"));
		}
		if (frm.page.menu.children("li:not(.hide, .hidden-xl, .dropdown-divider)").length) frm.page.show_menu();
	}
	const canteenWarehouses = ["raw_warehouse", "kitchen_warehouse", "quarantine_warehouse"];
	const managerHint = "仅可选择本园已启用的园务负责人。";
	const canEditProfile = (frm) => !frm.read_only && (frm.is_new() ? frm.perm[0]?.create : frm.perm[0]?.write);

	function showServiceModes(frm) {
		const control = frm.fields_dict.service_mode_selector;
		if (!control) return;
		const wrapper = control.$wrapper;
		let group = wrapper.find(".tjy-canteen-modes");
		if (!group.length) {
			group = $('<fieldset class="tjy-canteen-modes" aria-label="供餐方式">').appendTo(wrapper);
			for (const { value, icon, description } of serviceModes) {
				const label = $('<label class="tjy-canteen-mode">').appendTo(group);
				$('<input type="radio" name="tjy-canteen-service-mode">')
					.attr({ "aria-label": value, "aria-describedby": "tjy-canteen-mode-" + icon })
					.val(value).appendTo(label);
				const card = $('<span class="tjy-canteen-mode-card">').appendTo(label);
				card.append(profileIcon(icon));
				const copy = $('<span class="tjy-canteen-mode-copy">').appendTo(card);
				$("<strong>").text(value).appendTo(copy);
				$("<small>").attr("id", "tjy-canteen-mode-" + icon).text(description).appendTo(copy);
				card.append(profileIcon("check").addClass("tjy-canteen-mode-tick"));
			}
			group.on("change", "input", (event) => frm.set_value("service_mode", event.target.value));
		}
		group.find("input").prop("disabled", !canEditProfile(frm)).each((_, input) => {
			input.checked = input.value === frm.doc.service_mode;
		});
		frm.toggle_display("service_mode", false);
	}

	async function fillCanteenDefaults(frm) {
		const { company, service_mode, name } = frm.doc;
		const request = frm.tjyProfileRequest = {};
		if (!canEditProfile(frm) || !company) {
			frm.set_df_property("manager", "description", managerHint);
			return;
		}
		const data = await api("canteen_profile.get_defaults", {
			company, service_mode, canteen: frm.is_new() ? null : name,
		}, "GET");
		if (frm.tjyProfileRequest !== request || frm.doc.name !== name ||
			frm.doc.company !== company || frm.doc.service_mode !== service_mode) return;

		const description = data.manager_count ? managerHint : "本园尚无可选的园务负责人，请联系系统管理员配置账号。";
		frm.set_df_property("manager", "description", description);
		const defaults = {};
		if (!frm.doc.manager && !frm.doc.disabled && data.manager) defaults.manager = data.manager.name;
		for (const [field, value] of Object.entries(data.warehouses)) {
			if (!frm.doc[field]) defaults[field] = value;
		}
		if (Object.keys(defaults).length) await frm.set_value(defaults);
	}

	function guideCanteen(frm) {
		showServiceModes(frm);
		const contract = ["委托承包", "园外供餐"].includes(frm.doc.service_mode);
		frm.set_df_property("service_supplier", "label", frm.doc.service_mode === "委托承包" ? "承包单位" : "供餐单位");
		frm.layout.refresh_dependency();
		frm.layout.refresh_sections();
		const wrapper = frm.fields_dict.service_supplier.$wrapper;
		wrapper.find(".tjy-add-provider").remove();
		if (!contract || !frm.doc.company || !role("童健云管理员", "园务负责人") || !allowed("Supplier")
			|| frm.fields_dict.service_supplier.get_status() !== "Write") return;
		$('<button type="button" class="btn btn-xs btn-secondary tjy-add-provider">添加本园供应商</button>')
			.appendTo(wrapper).on("click", async () => {
				const company = frm.doc.company;
				await f.require("/assets/tongjianyun/js/opening_supplier.js");
				await f.tjyOpeningSupplier(company, async name => {
					if (company === frm.doc.company) await frm.set_value("service_supplier", name);
				});
			});
	}
	f.ui.form.on(site, {
		refresh(frm) {
			frm.$wrapper.addClass("tjy-canteen-profile");
			decorateCanteenProfile(frm);
			guideCanteen(frm);
			if (frm.is_new() || !frm.is_dirty()) fillCanteenDefaults(frm);
			if (frm.is_new()) return;
			if (!frm.doc.disabled && allowed("Tongjianyun Canteen Credential")) {
				frm.add_custom_button("登记食堂证照", () => newDoc("Tongjianyun Canteen Credential", {
					company: frm.doc.company, canteen: frm.doc.name, subject_kind: "食堂",
				}));
			}
			if (role("童健云管理员", "园务负责人"))
				frm.add_custom_button("返回食堂工作台", () => f.set_route("膳食与食堂"));
		},
		async service_mode(frm) {
			guideCanteen(frm);
			if (frm.is_new() && frm.doc.service_mode === "园外供餐") {
				await frm.set_value(Object.fromEntries(canteenWarehouses.map((field) => [field, null])));
			}
			await fillCanteenDefaults(frm);
		},
		company(frm) {
			guideCanteen(frm);
			return fillCanteenDefaults(frm);
		},
		setup(frm) {
			if (role("童健云管理员", "园务负责人")) {
				frm.set_query("service_supplier", () => ({
					query: prefix + "home_opening.school_supplier_query", filters: { company: frm.doc.company },
				}));
			}
			frm.set_query("manager", () => ({
				query: prefix + "canteen_profile.manager_query",
				filters: { company: frm.doc.company, canteen: frm.is_new() ? null : frm.doc.name },
			}));
			for (const field of canteenWarehouses) {
				frm.set_query(field, () => ({ filters: { company: frm.doc.company, is_group: 0, disabled: 0 } }));
			}
		}
	});
})();
