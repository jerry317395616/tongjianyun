(() => {
	"use strict";
	const card = document.getElementById("family-card");
	const menu = JSON.parse(card.dataset.menu);
	const key = new URLSearchParams(location.search).get("key");
	const api = "/api/method/tongjianyun.canteen_ops.family_menu.";
	const opinion = document.getElementById("family-opinion");
	const reply = document.getElementById("family-reply");
	window.tjyFamilyMenu.render(card, menu);
	document.getElementById("tfm-print").onclick=()=>window.print();
	document.getElementById("family-feedback").hidden = false;

	fetch(api+"viewed",{method:"POST",cache:"no-store",body:new URLSearchParams({key,edition:menu.edition}),
		headers:{"X-Frappe-CSRF-Token":window.frappe?.csrf_token||""}}).catch(()=>{});
	async function checkVersion() {
		if (document.hidden) return;
		try {
			const res = await fetch(api + "version?" + new URLSearchParams({key}), {cache: "no-store"});
			if (res.ok && (await res.json()).message !== menu.edition) {
				document.getElementById("updated-menu").hidden = false;
			}
		} catch {
			// The current menu stays readable while the connection recovers.
		}
	}
	document.addEventListener("visibilitychange", checkVersion);
	setInterval(checkVersion, 120000);

	function errorText(response, data, fallback) {
		if (response.status === 429) return "操作较频繁，请稍后再试。";
		if (response.status === 403) return "页面验证已失效，请重新打开园方分享的食谱链接后再试。";
		if (data.exc_type === "ValidationError" && data._server_messages) {
			try {
				const messages = JSON.parse(data._server_messages);
				const last = JSON.parse(messages[messages.length - 1]);
				if (typeof last.message === "string") return last.message;
			} catch {
				// Use the action-specific message for unrecognised responses.
			}
		}
		return fallback;
	}

	async function handleSubmit(event) {
		event.preventDefault();
		const form = event.currentTarget;
		const posting = form === opinion;
		const output = form.querySelector("[role=status]");
		const button = form.querySelector("button");
		if (button.disabled) return;
		const args = new URLSearchParams(new FormData(form));
		const field = posting ? form.elements.opinion : form.elements.receipt;
		const value = field.value.trim();
		if (!value || (!posting && (value.length < 32 || value.length > 80))) {
			output.textContent = posting ? "请填写意见内容。" : "请粘贴完整回执码，然后查询答复。";
			field.focus();
			return;
		}
		args.set(field.name, value);
		args.set("key", key);
		if(posting)args.set("edition",menu.edition);
		button.disabled = true;
		const request = posting ? "提交意见" : "查询答复";
		output.textContent = posting ? "正在提交意见…" : "正在查询答复…";
		try {
			const res = await fetch(api + (posting ? "send_opinion" : "read_reply"), {
				method: "POST", body: args, cache: "no-store",
				headers: {"X-Frappe-CSRF-Token": window.frappe?.csrf_token || ""}
			});
			const data = await res.json().catch(() => ({}));
			if (!res.ok || typeof data.message !== "string") {
				output.textContent = errorText(res, data, request + "暂时未能确认，请稍后再试。");
			} else if (posting) {
				form.reset();
				reply.elements.receipt.value = data.message;
				output.textContent = "意见已收到。请保存回执码，稍后在下方「查询园方答复」查看进展。";
				const code = document.createElement("code");
				code.textContent = data.message;
				output.append(code);
			} else {
				output.textContent = data.message;
			}
		} catch {
			output.textContent = posting
				? "连接中断，暂时无法确认园方是否收到。请保留意见内容，恢复连接后向园方核实。"
				: "暂时无法连接。请保留回执码，恢复连接后重新查询。";
		} finally {
			button.disabled = false;
		}
	}
	opinion.addEventListener("submit", handleSubmit);
	reply.addEventListener("submit", handleSubmit);
})();
