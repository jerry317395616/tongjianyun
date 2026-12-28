(() => {
	const f = frappe;
	const credential = "Tongjianyun Canteen Credential";
	const contextMethod = "tongjianyun.canteen_ops.credential.get_canteen_context";
	const subjects = ["食堂", "从业人员", "供应商"];
	const stepLabels = ["上传识别", "核对信息", "提交备案"];
	const scans = new WeakMap();
	const touched = new WeakSet();
	const placeholders = {
		credential_type: "请输入证照名称",
		credential_number: "请输入证照编号",
		issuer: "请输入发证单位",
		remarks: "补充说明或注意事项",
	};
	const icons = {
		company: "building-2", canteen: "utensils", employee: "user-round", supplier: "store",
		credential_type: "badge-check", credential_number: "pencil-line", issuer: "landmark",
		from_date: "calendar-days", to_date: "calendar-days",
	};
	const icon = (name) => $('<span class="tjy-credential-icon" aria-hidden="true">').html(f.utils.icon(name, "md"));
	const canEdit = (frm) => frm.doc.docstatus === 0 && !frm.read_only &&
		(frm.is_new() ? frm.perm[0]?.create : frm.perm[0]?.write);
	const canSubmit = (frm) => canEdit(frm) && frm.perm[0]?.submit && !frm.toolbar.has_workflow();

	function button(parent, label, style, action) {
		const control = $('<button type="button" class="btn tjy-credential-button">').addClass(style).text(label)
			.appendTo(parent);
		control.on("click", () => action(control[0]));
		return control;
	}

	function leave(frm) {
		const openList = () => f.set_route("List", credential);
		if (frm.is_dirty()) f.confirm("当前有未保存的修改，确定离开？", openList);
		else openList();
	}

	function saveDraft(frm, btn, done) {
		const reader = scans.get(frm.doc);
		if (reader?.busy) return;
		if (reader?.file) return reader.save();
		if (!frm.is_new() && !frm.is_dirty()) return done?.();
		return frm.save("Save", (result) => {
			if (!result?.exc && done) f.after_ajax(() => {
				if (cur_frm === frm && !frm.is_new() && !frm.is_dirty()) done();
			});
		}, btn);
	}

	function readerFor(frm, panel) {
		const doc = frm.doc;
		let reader = scans.get(doc);
		if (reader && reader.v.host === panel) {
			reader.draw();
			return;
		}
		const scope = () => ({
			company: doc.company, canteen: doc.canteen, document: frm.is_new() ? "" : doc.name,
		});
		reader = new window.TjyCredentialScan({
			host: panel, scope, revision: () => ({modified:doc.modified, amended_from:doc.amended_from}),
			fixed: !frm.is_new(), defaultSubject: () => !touched.has(doc),
			evidence: () => doc.evidence, live: () => cur_frm === frm && doc === frm.doc && canEdit(frm),
			read: () => doc, dirty: () => frm.dirty(),
			async write(values) {
				if (!Object.keys(values).length) return;
				await frm.set_value(values);
				if (values.credential_scope) frm.fields_dict.credential_scope.$wrapper.closest("details").prop("open", true);
			},
			update(state) {
				for (const key of ["employee", "credential_type", "credential_number", "issuer", "from_date", "to_date", "credential_scope"]) {
					const value = state.result?.values[key];
					const control = frm.fields_dict[key].$wrapper;
					control.toggleClass("scan-invalid", !!state.report?.warning_fields.includes(key));
					control.toggleClass("scan-required", !!state.result && key !== "credential_scope" &&
						(!doc[key] || (!!value && value !== doc[key])));
					control.toggleClass("scan-filled", !!value && doc[key] === value);
				}
				renderTop(frm, frm.layout.wrapper.children(".form-page").first(), state);
			},
			saving(active) {
				if (active) f.dom.freeze("正在保存证照草稿");
				else f.dom.unfreeze();
			},
			saved(name) {
				doc.__unsaved = 0;
				scans.delete(doc);
				f.show_alert({message:"草稿与私有原件已保存，请复核后提交。",indicator:"green"});
				if (frm.is_new()) f.set_route("Form", credential, name);
				else frm.reload_doc();
			},
		});
		scans.set(doc, reader);
	}

	function renderTop(frm, page, reader = scans.get(frm.doc)) {
		let top = page.children(".tjy-credential-top");
		if (!top.length) {
			top = $('<header class="tjy-credential-top">').prependTo(page);
			const heading = $('<div class="tjy-credential-heading">').appendTo(top);
			heading.append(icon("files").addClass("tjy-credential-heading-icon"));
			const copy = $("<div>").appendTo(heading);
			$("<h2>").appendTo(copy);
			$("<p>").appendTo(copy);
			$('<ol class="tjy-credential-steps" aria-label="办理进度">').appendTo(top);
			$('<div class="tjy-credential-actions">').appendTo(top);
		}

		top.find("h2").text(frm.is_new() ? "新增食堂证照 / 健康证" : "食堂证照与健康证");
		const submitted = frm.doc.docstatus === 1;
		top.find(".tjy-credential-heading p").text(submitted ? "证照已提交备案，可查看原件。"
			: frm.doc.docstatus === 2 ? "这份证照已取消。" : "先选原件识别，核对信息后保存草稿，再提交备案。");

		const steps = top.children(".tjy-credential-steps").empty();
		const current = submitted ? 2 : (reader?.file || frm.doc.evidence) ? 1 : 0;
		stepLabels.forEach((label, index) => {
			const item = $("<li>").appendTo(steps);
			const number = $('<span class="tjy-credential-step-number">').appendTo(item);
			if (index < current) number.append(icon("check"));
			else number.text(index + 1);
			if (index === current && frm.doc.docstatus !== 2) item.attr("aria-current", "step");
			$("<span>").text(label).appendTo(item);
		});

		const actions = top.children(".tjy-credential-actions").empty();
		const editable = canEdit(frm);
		const guided = editable && !frm.toolbar.has_workflow();
		frm.$wrapper.toggleClass("tjy-guided-credential", guided);
		button(actions, editable ? "取消" : "返回列表", "tjy-credential-secondary", () => leave(frm));
		if (!editable) return;
		if (reader?.busy) return;
		button(actions, "保存草稿", reader?.file ? "tjy-credential-primary" : "tjy-credential-secondary", (btn) => saveDraft(frm, btn));
		if (reader?.file) return;
		if (!frm.doc.evidence) {
			button(actions, "上传识别", "tjy-credential-primary", () => reader?.pick());
		} else if (canSubmit(frm)) {
			button(actions, "提交备案", "tjy-credential-primary", (btn) => {
				saveDraft(frm, btn, () => frm.savesubmit(btn));
			});
		}
	}

	function showSubjects(frm) {
		const field = frm.fields_dict.subject_kind.$wrapper;
		let fieldset = field.children(".tjy-credential-subjects");
		if (!fieldset.length) {
			fieldset = $('<fieldset class="tjy-credential-subjects">').appendTo(field);
			$("<legend>").text("证照归属").append($('<span class="tjy-credential-required" aria-hidden="true">').text(" *"))
				.appendTo(fieldset);
			const choices = $('<div class="tjy-credential-choices">').appendTo(fieldset);
			for (const kind of subjects) {
				const label = $("<label>").appendTo(choices);
				$('<input type="radio" name="tjy-credential-subject" required>').val(kind).appendTo(label);
				$("<span>").append(icon("circle-check"), $("<span>").text(kind)).appendTo(label);
			}
			fieldset.on("change", "input", (e) => {
				touched.add(frm.doc);
				frm.set_value("subject_kind", e.target.value);
			});
			fieldset.on("click", "input", () => touched.add(frm.doc));
		}
		fieldset.find("input").prop("disabled", !canEdit(frm)).each((_, input) => {
			input.checked = input.value === frm.doc.subject_kind;
		});
	}

	function showEvidence(frm, page) {
		const section = page.children('[data-fieldname="section_evidence"]');
		const body = section.children(".section-body");
		let panel = body.children(".tjy-credential-upload");
		if (!panel.length) panel = $('<div class="tjy-credential-upload">').prependTo(body);
		if (canEdit(frm)) return readerFor(frm, panel[0]);
		panel.empty();
		const evidence = frm.doc.evidence;
		panel.append(icon(evidence ? "file-check" : "file-plus").addClass("tjy-credential-upload-icon"));
		$("<strong>").text(evidence ? "证照原件" : "暂无证照原件").appendTo(panel);
		if (evidence?.startsWith("/private/files/")) {
			$('<a class="tjy-credential-evidence-link" target="_blank" rel="noopener">').attr("href", evidence)
				.text("查看私有原件").appendTo(panel);
		}
	}

	function decorateFields(frm, page) {
		const sections = { section_company: "clipboard-check", section_credential_type: "badge-check", section_evidence: "image" };
		for (const [name, symbol] of Object.entries(sections)) {
			const head = page.children('[data-fieldname="' + name + '"]').children(".section-head");
			if (!head.children(".tjy-credential-icon").length) head.prepend(icon(symbol));
		}
		for (const [name, symbol] of Object.entries(icons)) {
			const holder = frm.fields_dict[name].$wrapper.find(".control-input-wrapper").first();
			if (!holder.children(".tjy-credential-icon").length) holder.prepend(icon(symbol));
		}
		for (const [name, text] of Object.entries(placeholders)) frm.fields_dict[name].$input?.attr("placeholder", text);

		const canteen = frm.fields_dict.canteen.$wrapper;
		if (!canteen.next(".tjy-credential-manager").length) {
			const manager = $('<div class="tjy-credential-manager">').insertAfter(canteen);
			$("<span>").text("负责人").appendTo(manager);
			$("<div>").append(icon("user-round"), $('<span class="tjy-credential-manager-name">').text("请选择食堂"))
				.appendTo(manager);
		}

		const scope = frm.fields_dict.credential_scope;
		let scopeDetails = scope.$wrapper.parent(".tjy-credential-scope");
		if (!scopeDetails.length) {
			scopeDetails = $('<details class="tjy-credential-scope">').insertBefore(scope.$wrapper);
			$("<summary>").text("资质范围 / 适用岗位").appendTo(scopeDetails);
			scope.$wrapper.appendTo(scopeDetails);
			scope.$input?.attr("aria-label", "资质范围 / 适用岗位");
		}
		if (frm.doc.credential_scope) scopeDetails.prop("open", true);

		const remarks = frm.fields_dict.remarks;
		remarks.$wrapper.find(".control-label").text("说明（可选）");
		const textarea = remarks.$input;
		if (textarea) {
			let count = remarks.$wrapper.find(".tjy-credential-count");
			if (!count.length) count = $('<span class="tjy-credential-count">').insertAfter(textarea);
			const update = () => count.text((textarea.val() || "").length + " / 500");
			textarea.attr("maxlength", 500).off("input.tjyCredential").on("input.tjyCredential", update);
			update();
		}
	}

	function render(frm) {
		frm.$wrapper.addClass("tjy-credential-form");
		const page = frm.layout.wrapper.children(".form-page").first();
		decorateFields(frm, page);
		showSubjects(frm);
		showEvidence(frm, page);
		renderTop(frm, page);
	}

	async function loadCanteen(frm) {
		const { company, canteen, name } = frm.doc;
		const label = frm.$wrapper.find(".tjy-credential-manager-name");
		label.text(canteen ? "未设置负责人" : "请选择食堂");
		if (!company) return;
		const { message } = await f.call({
			method: contextMethod, type: "GET", args: { company, canteen },
		});
		if (frm.doc.name !== name || frm.doc.company !== company || frm.doc.canteen !== canteen) return;
		if (!canteen && frm.is_new() && canEdit(frm) && message?.canteen) {
			await frm.set_value("canteen", message.canteen);
		} else if (canteen && message?.manager) {
			label.text(message.manager);
		}
	}

	f.ui.form.on(credential, {
		setup(frm) {
			frm.set_query("canteen", () => ({ filters: { company: frm.doc.company, disabled: 0 } }));
			const scoped = !f.user_roles.includes("System Manager") &&
				["童健云管理员", "园务负责人", "保健与食品安全员"].some((role) => f.user_roles.includes(role));
			frm.set_query("employee", () => scoped ? {
				query: "tongjianyun.canteen_ops.credential.employee_query",
				filters: { company: frm.doc.company, canteen: frm.doc.canteen, credential: frm.is_new() ? null : frm.doc.name },
			} : { filters: { company: frm.doc.company } });
		},
		refresh(frm) {
			render(frm);
			loadCanteen(frm);
		},
		company(frm, _doctype, _name, previousCompany) {
			scans.get(frm.doc)?.reset();
			if (canEdit(frm) && previousCompany && previousCompany !== frm.doc.company && frm.doc.canteen) {
				return frm.set_value("canteen", null);
			}
			return loadCanteen(frm);
		},
		canteen(frm) {
			scans.get(frm.doc)?.reset();
			return loadCanteen(frm);
		},
		validate(frm) {
			const reader = scans.get(frm.doc);
			if (reader?.file || reader?.busy) f.throw("请在证照页面点击「保存草稿」，将所选原件一并保存。");
		},
		before_submit(frm) {
			const reader = scans.get(frm.doc);
			if (reader?.file || reader?.busy) f.throw("请先保存并核对证照原件。");
		},
		...Object.fromEntries(["employee", "supplier", "credential_type", "credential_number", "issuer", "from_date", "to_date"]
			.map(key => [key, frm => scans.get(frm.doc)?.changed()])),
		async subject_kind(frm) {
			const kind = frm.doc.subject_kind;
			const clear = {};
			if (kind !== "从业人员" && frm.doc.employee) clear.employee = null;
			if (kind !== "供应商" && frm.doc.supplier) clear.supplier = null;
			if (Object.keys(clear).length) await frm.set_value(clear);
			frm.layout.refresh_dependency();
			frm.layout.refresh_sections();
			showSubjects(frm);
			scans.get(frm.doc)?.changed();
		},
		evidence: render,
	});
})();
