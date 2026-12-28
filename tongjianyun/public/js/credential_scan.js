/* Shared, online-only reader. Original files stay in this instance until an explicit draft save. */
(() => {
	const fields = {
		credential_type: "证照名称", credential_number: "证照编号", issuer: "发证单位",
		from_date: "起始日期", to_date: "结束日期", credential_scope: "资质范围",
	};
	const keys = [...Object.keys(fields), "subject_kind", "employee", "supplier", "remarks"];
	function el(parent, tag, text, cls) {
		const node = document.createElement(tag);
		if (text) node.textContent = text;
		if (cls) node.className = cls;
		parent.append(node);
		return node;
	}
	function button(parent, label, run, cls) {
		const b = el(parent, "button", label, cls);
		b.type = "button";
		b.addEventListener("click", run);
		return b;
	}
	function link(parent, text, href) {
		const a = el(parent, "a", text);
		a.href = href;
		a.target = "_blank";
		a.rel = "noopener noreferrer";
	}
	async function call(method, args, file) {
		const form = new FormData();
		for (const [key, value] of Object.entries(args)) form.append(key, value ?? "");
		if (file) form.append("file", file);
		const res = await fetch("/api/method/tongjianyun.canteen_ops.credential_scan." + method, {
			method: "POST", body: form, cache: "no-store", credentials: "same-origin",
			headers: { "X-Frappe-CSRF-Token": window.frappe?.csrf_token || window.csrf_token || "" },
		});
		const result = await res.json().catch(() => ({}));
		if (!res.ok || !result.message) {
			let msg;
			try { msg = JSON.parse(JSON.parse(result._server_messages).at(-1)).message; } catch {}
			throw new Error(typeof msg === "string" && msg.length <= 240 && !/[<>]/.test(msg)
				? msg : res.status === 403 ? "请检查办理权限或重新登录。" : "操作未完成，请检查网络、原件和必填项后重试。");
		}
		return result.message;
	}
	class Reader {
		constructor(view) {
			this.v = view;
			this.auto = {};
			this.page = this.pages = 1;
			this.serial = this.check = 0;
			this.draw();
		}
		data() {
			const current = this.v.read();
			return Object.fromEntries(keys.map(k => [k, current[k] || ""]));
		}
		active() { return this.v.host.isConnected && this.v.live(); }
		async reset() {
			clearTimeout(this.timer);
			const updates = this.unedited();
			this.serial++;
			this.check++;
			this.result = this.report = this.file = this.conflicts = null;
			this.auto = {};
			this.page = this.pages = 1;
			this.busy = this.error = "";
			this.draw();
			if (this.active()) await this.v.write(updates);
		}
		unedited() {
			const current = this.data(), updates = {};
			for (const [key, value] of Object.entries(this.auto)) {
				if (key !== "subject_kind" && value && current[key] === value) updates[key] = "";
			}
			return updates;
		}
		pick(camera = false) {
			if (this.busy) return;
			if (!this.v.scope().canteen || !this.v.scope().company) {
				this.error = "请先选择园所和食堂。";
				return this.draw();
			}
			const input = document.createElement("input");
			input.type = "file";
			input.accept = camera ? "image/jpeg,image/png" : ".jpg,.jpeg,.png,.pdf";
			if (camera) input.setAttribute("capture", "environment");
			const scope = JSON.stringify(this.v.scope());
			input.onchange = () => {
				const file = input.files[0];
				if (!file || !this.active() || scope !== JSON.stringify(this.v.scope())) return;
				if (!/\.(jpe?g|png|pdf)$/i.test(file.name) || !file.size || file.size > 10485760) {
					this.error = "请使用 10 MB 以内的 JPG、PNG 或 PDF。";
					return this.draw();
				}
				this.file = file;
				this.page = this.pages = 1;
				this.v.dirty();
				this.scan(false, true);
			};
			input.click();
		}
		async scan(whole = false, replaced = false) {
			if (this.busy || !this.active()) return;
			if (whole && !confirm("已取得持证人和园方授权，允许将当前第 " + this.page +
				" 页完整图像（可能包含姓名、照片、身份证号等）发送至 DeepSeek 识别一次？\n取消将保留当前内容。")) return;
			const id = ++this.serial, scope = this.v.scope();
			this.check++;
			clearTimeout(this.timer);
			this.busy = "正在识别第 " + this.page + " 页…";
			this.error = "";
			this.report = this.result = null;
			this.draw();
			try {
				if (replaced) {
					const clear = this.unedited();
					this.auto = {};
					await this.v.write(clear);
					if (id !== this.serial || !this.active()) return;
				}
				const before = this.data();
				const result = await call("recognize", { ...scope, page: this.page,
					consent: whole ? "send-selected-page-once" : "" }, this.file);
				if (!this.active() || id !== this.serial || JSON.stringify(scope) !== JSON.stringify(this.v.scope())) return;
				this.result = result;
				this.pages = result.pages;
				const current = this.data(), updates = {};
				this.conflicts = [];
				const kind = result.values.subject_kind;
				if (kind && kind !== current.subject_kind) {
					if (!this.v.fixed && !current.employee && !current.supplier && current.subject_kind === "食堂"
						&& current.subject_kind === before.subject_kind && this.v.defaultSubject()) updates.subject_kind = kind;
					else this.conflicts.push("证照归属可能为" + kind + "，请核对。");
				}
				for (const [key, title] of Object.entries(fields)) {
					const old = current[key], value = result.values[key] || "";
					if (old === value) continue;
					if (old !== before[key] || (old && old !== this.auto[key])) {
						if (value) this.conflicts.push(title + "已保留，识别为“" + value + "”。");
					} else updates[key] = value;
				}
				await this.v.write(updates);
				this.auto = {...this.auto, ...updates};
				await this.review(true);
			} catch (err) {
				if (this.active() && id === this.serial) this.error = err.message + " 也可手工填写后保存。";
			} finally {
				if (id === this.serial && this.active()) {
					this.busy = "";
					this.draw();
				}
			}
		}
		changed() {
			if (this.busy || (!this.result && !this.file)) return;
			this.check++;
			clearTimeout(this.timer);
			this.timer = setTimeout(() => this.review().catch(() => {
				this.error = "暂时无法核对，请重试。";
				this.draw();
			}), 450);
		}
		async review(match = false) {
			if (!this.active()) return;
			const id = ++this.check;
			const data = this.data();
			const report = await call("inspect_fields", {...this.v.scope(), holder: this.result?.holder || "",
				data: JSON.stringify(data)});
			if (!this.active() || id !== this.check) return;
			const current = this.data();
			if (JSON.stringify(current) !== JSON.stringify(data)) return this.review();
			if (match && report.matches.length === 1 && !current.employee && current.subject_kind === "从业人员") {
				this.auto.employee = report.matches[0].name;
				await this.v.write({employee: this.auto.employee});
				return this.review();
			}
			this.report = report;
			this.draw();
			return report;
		}
		async save() {
			if (!this.file || this.busy || !this.active()) return;
			clearTimeout(this.timer);
			const id = this.serial;
			this.error = "";
			this.busy = "正在核对草稿…";
			this.draw();
			try {
				const report = await this.review();
				if (!report || !this.active() || id !== this.serial) return;
				const data = this.data(), kind = data.subject_kind;
				const missing = Object.keys(fields).filter(k => k !== "credential_scope" && !data[k]).map(k => fields[k]);
				if (kind === "从业人员" && !data.employee) missing.unshift("员工");
				if (kind === "供应商" && !data.supplier) missing.unshift("供应商");
				if (missing.length) throw new Error("请补填" + missing.join("、") + "。");
				if (data.from_date > data.to_date) throw new Error("起始日期不能晚于结束日期。");
				const warnings = [...report.notes, ...(this.conflicts || [])];
				if (!confirm((warnings.length ? warnings.join("\n") + "\n" : "") +
					"请确认已核对原件、归属、证号与有效期。保存为私有草稿？")) return;
				this.busy = "正在保存私有草稿…";
				this.draw();
				this.v.saving(true);
				const saved = await call("save_draft", {...this.v.scope(), ...this.v.revision?.(), data: JSON.stringify(data)}, this.file);
				if (this.active() && id === this.serial) {
					this.file = null;
					this.v.saved(saved.name);
				}
			} catch (err) {
				this.error = err.message;
			} finally {
				this.v.saving(false);
				if (this.active() && id === this.serial) {
					this.busy = "";
					this.draw();
				}
			}
		}
		draw() {
			const root = this.v.host, data = this.data(), res = this.result, report = this.report;
			const original = this.v.evidence?.();
			root.replaceChildren();
			root.classList.add("tjy-scan");
			if (this.error) el(root, "div", this.error, "scan-alert").role = "alert";
			if (this.busy) el(root, "strong", this.busy).role = "status";
			else {
				if (this.file) el(root, "strong", this.file.name + " · 未保存");
				else if (original?.startsWith("/private/files/")) link(root, "查看已保存原件", original);
				else el(root, "strong", "上传证照，自动填表");
				if (res?.preview) {
					const img = el(root, "img");
					img.src = "data:image/jpeg;base64," + res.preview;
					img.alt = "证照第 " + this.page + " 页预览";
					img.addEventListener("click", () => img.classList.toggle("scan-large"));
				}
				const actions = el(root, "div", "", "scan-actions");
				if (this.v.mobile) button(actions, "拍照识别", () => this.pick(true), "scan-primary");
				button(actions, this.file || original ? "更换原件" : "选择文件", () => this.pick(),
					this.file || this.v.mobile ? "" : "scan-primary");
				if (this.file || original) button(actions, res ? "重新识别" : "识别原件", () => this.scan());
				if (this.pages > 1) {
					const select = el(actions, "select");
					select.setAttribute("aria-label", "识别页码");
					for (let n = 1; n <= this.pages; n++) select.add(new Option("第 " + n + " 页", n, false, n === this.page));
					select.onchange = () => { this.page = Number(select.value); this.scan(false, true); };
				}
				if (this.file) button(actions, "撤下", () => this.reset());
				if (!res) el(root, "small", "JPG、PNG、PDF · 最大 10 MB。默认在站内读取，DeepSeek 仅分析脱敏字段布局。");
				if (this.file && !res) el(root, "small", "保存前请确认文件无误。若需更换，请重新选择原件。");
				if (res) {
					const count = Object.keys(fields).filter(k => res.values[k]).length;
					el(root, "div", res.mode + " · 识别 " + count + " 项", count ? "scan-ok" : "scan-note");
					if (res.holder) el(root, "div", "持证人 " + res.holder + (report?.matches.some(m => m.name === data.employee) ?
						" · 已匹配本园员工" : " · 待核对"));
					const missing = Object.keys(fields).filter(k => k !== "credential_scope" && !data[k]);
					if (missing.length) el(root, "div", "待补填 " + missing.map(k => fields[k]).join("、"), "scan-note");
					for (const note of [...res.notes, ...(this.conflicts || [])]) el(root, "div", note, "scan-note");
					if (this.pages > 1) el(root, "small", "仅识别所选页，保存时附上整份 PDF，请确认属于同一份证件。");
					if (res.can_send) button(root, "授权 DeepSeek 整页识别一次", () => this.scan(true), "scan-link");
				}
				if (report) {
					for (const note of report.notes) el(root, "div", note, report.warning_fields.length ? "scan-alert" : "scan-note");
					if (report.matches.length > 1 || report.warning_fields.includes("employee")) {
						for (const m of report.matches) button(root, [m.employee_name, m.department, m.name].filter(Boolean).join(" · "),
							() => this.v.write({employee: m.name}).then(() => this.review()));
					}
					if (report.directory) link(root, "钉钉中有同名人员，前往核对建档", "/desk/integration-center/people");
					if (report.renew) link(root, "原证 " + report.renew.to_date + " 到期 · 核对后另存新证",
						"/desk/tongjianyun-canteen-credential/" + encodeURIComponent(report.renew.name));
				}
			}
			this.v.update(this);
		}
	}
	window.TjyCredentialScan = Reader;
})();
