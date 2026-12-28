/* Never put staff documents in the offline work queue or web storage. */
window.tjyMobileCredential = (root, place, panel, dirty) => {
	const host = document.createElement("div"), form = document.createElement("div");
	host.className = "card";
	form.className = "card scan-editor";
	root.append(host, form);
	const inputs = {};
	function field(key, label, type, options) {
		const row = document.createElement("label");
		row.textContent = label;
		const input = document.createElement(options ? "select" : "input");
		if (options) {
			for (const [value, title] of options) input.add(new Option(title, value));
		} else {
			input.type = type;
			input.maxLength = 140;
		}
		input.autocomplete = "off";
		inputs[key] = input;
		row.append(input);
		form.append(row);
	}
	field("subject_kind", "证照归属", "", ["从业人员", "食堂", "供应商"].map(x => [x,x]));
	field("employee", "本园员工", "", [["", "请选择员工"], ...panel.people.map(m =>
		[m.name, [m.employee_name, m.department, m.name].filter(Boolean).join(" · ")])]);
	field("supplier", "供应商", "", [["", "请选择本园供应商"], ...panel.suppliers.map(x => [x,x])]);
	field("credential_type", "证照名称", "text");
	field("credential_number", "证照编号", "text");
	field("issuer", "发证单位", "text");
	field("from_date", "起始日期", "date");
	field("to_date", "结束日期", "date");
	field("credential_scope", "适用岗位或范围（可选）", "text");
	function subject() {
		for (const [key, kind] of [["employee", "从业人员"], ["supplier", "供应商"]]) {
			const input = inputs[key];
			input.parentElement.hidden = inputs.subject_kind.value !== kind;
			if (input.parentElement.hidden) input.value = "";
		}
	}
	subject();
	const save = document.createElement("button");
	save.type = "button";
	save.textContent = "核对并保存草稿";
	form.append(save);
	const reader = new window.TjyCredentialScan({
		host, mobile:true, fixed:true, live: () => root.isConnected,
		scope: () => ({company:place.company, canteen:place.canteen, mobile:1}),
		read: () => Object.fromEntries(Object.entries(inputs).map(([k, node]) => [k, node.value])),
		async write(values) {
			for (const [k,v] of Object.entries(values)) inputs[k].value = v;
			subject();
		},
		dirty: () => dirty(true),
		update(state) {
			save.disabled = !!state.busy || !state.file;
			for (const [k, input] of Object.entries(inputs)) {
				input.classList.toggle("scan-invalid", !!state.report?.warning_fields.includes(k));
				input.classList.toggle("scan-filled", !!input.value && input.value === state.result?.values[k]);
				input.classList.toggle("scan-required", !!state.result && !input.value && k !== "credential_scope");
			}
		},
		saving(active) { root.inert = active; },
		saved(name) {
			dirty(false);
			root.replaceChildren();
			const done = document.createElement("p"), a = document.createElement("a");
			done.textContent = "私有草稿已保存，尚未备案。请由有提交权限的人员核对后提交。";
			a.textContent = "查看草稿 · " + name;
			a.href = "/desk/tongjianyun-canteen-credential/" + encodeURIComponent(name);
			root.append(done, a);
		},
	});
	form.addEventListener("input", () => { dirty(true); subject(); reader.changed(); });
	save.addEventListener("click", async () => {
		await reader.save();
		if (reader.error) host.scrollIntoView({block:"center"});
	});
};
