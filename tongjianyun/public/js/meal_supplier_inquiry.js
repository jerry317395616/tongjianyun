(() => {
	const root = document.querySelector(".meal-inquiry");
	const form = root?.querySelector("form");
	if (!form) return;

	const groups = [...form.querySelectorAll(".mi-group")];
	const search = form.querySelector("input[type=search]");
	const feedback = form.querySelector(".mi-feedback");
	const submit = form.querySelector("button[type=submit]");
	function filter() {
		const text = search.value.trim().toLowerCase();
		for (const group of groups) group.hidden = !group.dataset.search.toLowerCase().includes(text);
		form.querySelector(".mi-no-match").hidden = groups.some(group => !group.hidden);
	}
	search.addEventListener("input", filter);
	search.addEventListener("keydown", event => {
		if (event.key === "Enter") event.preventDefault();
	});
	function showError(group, input, message) {
		search.value = "";
		filter();
		if (input.closest("details")) input.closest("details").open = true;
		feedback.textContent = group.querySelector("strong").textContent + "：" + message;
		input.focus();
	}

	form.addEventListener("input", event => {
		if (event.target === search || event.target.tagName === "TEXTAREA") return;
		let filled = 0;
		let total = 0;
		for (const group of groups) {
			const commonPrice = group.querySelector(".mi-price");
			for (const line of group.querySelectorAll(".mi-line")) {
				const qty = line.querySelector(".mi-qty");
				const override = line.querySelector(".mi-line-price");
				const price = override.value === "" && !override.validity.badInput ? commonPrice : override;
				total++;
				if (qty.value !== "" && qty.validity.valid && ((qty.valueAsNumber === 0 && Number(line.dataset.initial) > 0)
						|| (price.value !== "" && price.validity.valid))) filled++;
			}
		}
		feedback.textContent = "已填写 " + filled + " / " + total + " 行";
	});

	form.noValidate = true;
	form.addEventListener("submit", async event => {
		event.preventDefault();
		if (submit.disabled) return;
		const expiry = form.elements.valid_till;
		if (!expiry.validity.valid) {
			feedback.textContent = expiry.value ? "报价有效期已过，请核对日期。" : "请选择报价有效期，园方将按此日期核对订单价格。";
			expiry.focus();
			return;
		}
		const items = [];
		for (const group of groups) {
			const commonPrice = group.querySelector(".mi-price");
			for (const line of group.querySelectorAll(".mi-line")) {
				const qty = line.querySelector(".mi-qty");
				const override = line.querySelector(".mi-line-price");
				if (qty.value === "" || !qty.validity.valid) return showError(group, qty, "请填写有效的可供数量。");
				if (qty.valueAsNumber === 0 && Number(line.dataset.initial) > 0) continue;
				const rate = override.value !== "" || override.validity.badInput ? override : commonPrice;
				if (rate.value === "" || !rate.validity.valid) return showError(group, rate, "请填写单价；免费供应可填 0。");
				items.push({name: line.dataset.id, qty: qty.value, rate: rate.value});
			}
		}
		if (!items.length) {
			feedback.textContent = "请至少保留一行可供食材。";
			return;
		}
		submit.disabled = true;
		feedback.textContent = "正在保存报价…";
		try {
			const response = await fetch("/api/method/tongjianyun.www.rfq.submit_meal_quote", {
				method: "POST", credentials: "same-origin",
				headers: {"Content-Type": "application/json", "X-Frappe-CSRF-Token": frappe.csrf_token || window.csrf_token || ""},
				body: JSON.stringify({valid_till: expiry.value, doc: {name: root.dataset.inquiry, supplier: root.dataset.supplier,
					currency: root.dataset.currency, buying_price_list: root.dataset.priceList,
					terms: form.querySelector("textarea").value, items}})
			});
			const result = await response.json();
			if (!response.ok || !result.message) {
				const messages = JSON.parse(result._server_messages || "[]");
				const last = messages.length ? JSON.parse(messages.at(-1)).message : "";
				throw new Error(last ? new DOMParser().parseFromString(last, "text/html").body.textContent :
					"未能确认保存结果，请刷新本页查看报价记录后重试。");
			}
			window.location.reload();
		} catch (error) {
			submit.disabled = false;
			feedback.textContent = error.message || "请检查连接，刷新本页查看报价记录后重试。";
		}
	});
})();
