(() => {
	const f = frappe;
	const credential = "Tongjianyun Canteen Credential";
	const contextMethod = "tongjianyun.canteen_ops.credential.get_canteen_context";
	const subjects = ["食堂", "从业人员", "供应商"];
	const stepLabels = ["填写信息", "上传证件", "提交完成"];
	const maxBytes = 10 * 1024 * 1024;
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
		if (!frm.is_new() && !frm.is_dirty()) return done?.();
		return frm.save("Save", (result) => {
			if (!result?.exc && done) f.after_ajax(() => {
				if (cur_frm === frm && !frm.is_new() && !frm.is_dirty()) done();
			});
		}, btn);
	}

	async function retainUpload(frm, docname, file) {
		if (cur_frm !== frm || frm.doc.name !== docname || !canEdit(frm)) return;
		if (!file?.file_url?.startsWith("/private/files/")) {
			f.msgprint("请选择私有证照原件。");
			return;
		}
		await frm.fields_dict.evidence.on_upload_complete(file);
	}

	function selectFile(frm, btn) {
		const launch = () => {
			const docname = frm.doc.name;
			new f.ui.FileUploader({
				doctype: credential, docname, fieldname: "evidence", frm,
				dialog_title: "上传证照原件",
				allow_multiple: false, make_attachments_public: 0, allow_toggle_private: false,
				allow_web_link: false, allow_google_drive: false, disable_file_browser: true,
				allow_toggle_optimize: false,
				restrictions: { max_file_size: maxBytes, allowed_file_types: [".jpg", ".jpeg", ".png", ".pdf"] },
				on_success: (file) => retainUpload(frm, docname, file),
			});
		};
		if (canEdit(frm)) saveDraft(frm, btn, launch);
	}

	function renderTop(frm, page) {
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
			: frm.doc.docstatus === 2 ? "这份证照已取消。" : "录入证照信息，上传证件原件，提交后完成备案。");

		const steps = top.children(".tjy-credential-steps").empty();
		const current = submitted ? 2 : frm.is_new() ? 0 : 1;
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
		button(actions, "保存草稿", "tjy-credential-secondary", (btn) => saveDraft(frm, btn));
		if (frm.is_new()) {
			button(actions, "下一步", "tjy-credential-primary", (btn) => saveDraft(frm, btn, () => {
				page.find(".tjy-credential-upload .tjy-credential-button")[0]?.focus();
			})).append(icon("chevron-right"));
		} else if (!frm.doc.evidence) {
			button(actions, "上传证件", "tjy-credential-primary", (btn) => selectFile(frm, btn));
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
			fieldset.on("change", "input", (e) => frm.set_value("subject_kind", e.target.value));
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
		panel.empty();
		const evidence = frm.doc.evidence;
		const editable = canEdit(frm);
		panel.append(icon(evidence ? "file-check" : "file-plus").addClass("tjy-credential-upload-icon"));
		$("<strong>").text(evidence ? "证照原件" : editable ? "上传证照原件" : "暂无证照原件").appendTo(panel);

		if (evidence?.startsWith("/private/files/")) {
			const filename = evidence.split("/").at(-1);
			$('<a class="tjy-credential-evidence-link" target="_blank" rel="noopener">').attr("href", evidence)
				.text(filename).appendTo(panel);
		} else if (editable) {
			$("<p>").text("支持 JPG、PNG、PDF，单个不超过 10 MB").appendTo(panel);
		}
		if (editable) {
			button(panel, evidence ? "更换文件" : "选择文件", "tjy-credential-outline", (btn) => selectFile(frm, btn));
		}
		if (editable && evidence && !canSubmit(frm)) {
			$("<p>").text("请由有提交权限的人员复核提交。").appendTo(panel);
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
			if (canEdit(frm) && previousCompany && previousCompany !== frm.doc.company && frm.doc.canteen) {
				return frm.set_value("canteen", null);
			}
			return loadCanteen(frm);
		},
		canteen: loadCanteen,
		async subject_kind(frm) {
			const kind = frm.doc.subject_kind;
			const clear = {};
			if (kind !== "从业人员" && frm.doc.employee) clear.employee = null;
			if (kind !== "供应商" && frm.doc.supplier) clear.supplier = null;
			if (Object.keys(clear).length) await frm.set_value(clear);
			frm.layout.refresh_dependency();
			frm.layout.refresh_sections();
			showSubjects(frm);
		},
		evidence: render,
	});
})();
