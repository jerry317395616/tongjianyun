(() => {
	const settings = (frappe.listview_settings.Department ??= {});
	const formatters = (settings.formatters ??= {});
	const root = "All Departments";

	// Only the system root has a translated label. Keep the ID and filter values intact.
	for (const field of ["department_name", "parent_department"]) {
		const original = formatters[field];
		formatters[field] = function (value, df, doc) {
			const isRoot = value === root && (field === "parent_department" || doc.name === root);
			if (!isRoot && original) return original.call(this, value, df, doc);
			if (!value) return "";

			const escape = frappe.utils.escape_html;
			const label = escape(isRoot ? __(root) : value);
			const title = escape(__(df.label));
			const masked = frappe.get_meta("Department").masked_fields?.includes(field);
			if (masked) return `<span class="ellipsis no-underline">${escape(value)}</span>`;
			return `<a class="filterable ellipsis" title="${title}: ${label}"
				data-filter="${field},=,${escape(value)}">${label}</a>`;
		};
	}
})();
