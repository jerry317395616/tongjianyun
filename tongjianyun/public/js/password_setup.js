(() => {
	if (window.location.pathname.replace(/\/$/, "") !== "/update-password") return;

	const methods = new Set([
		"frappe.core.doctype.user.user.test_password_strength",
		"frappe.core.doctype.user.user.update_password",
	]);

	// Older website bundles send these native form calls to the retired cmd endpoint.
	$.ajaxPrefilter(options => {
		const endpoint = new URL(options.url, window.location.origin);
		if (endpoint.origin !== window.location.origin || endpoint.pathname !== "/" ||
			typeof options.data !== "string") return;

		const params = new URLSearchParams(options.data);
		const method = params.get("cmd");
		if (!methods.has(method)) return;

		params.delete("cmd");
		options.url = "/api/method/" + method;
		options.data = params.toString();
	});

	$("#reset-password").ready(() => {
		// Reuse the native form validation when a password manager fills the fields.
		$("#reset-password").on("input", "input[type='password']", event => {
			$(event.target).trigger("keyup");
		});
	});
})();
