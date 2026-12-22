frappe.pages["supplier-desk"].on_page_load = (wrapper) => {
  const page = frappe.ui.make_app_page({ parent: wrapper, title: "供应商协同办理", single_column: true });
  const el = page.main.get(0),
    e = (v) => frappe.utils.escape_html(String(v ?? ""));
  const request = async (method, args = {}, write = false) =>
    (
      await frappe.call({
        method: "tongjianyun.tongjianyun_supplier.api." + method,
        args,
        type: write ? "POST" : "GET",
        freeze: write,
      })
    ).message;
  const opts = (list, v) =>
    Object.entries(list)
      .map(([id, title]) => `<option value="${e(id)}" ${v === id ? "selected" : ""}>${e(title)}</option>`)
      .join("");
  let schools,
    company,
    canteen,
    vendor = "",
    data,
    seq = 0,
    type = "",
    status = "open";
  const sel = (id, label, values, current) =>
    `<label style="min-width:140px">${label}<select class="form-control" data-key="${id}">${opts(
      values,
      current
    )}</select></label>`;
  const button = (key, label, i) =>
    `<button class="btn btn-default btn-sm" data-cmd="${key}" data-i="${i}">${label}</button>`;
  function render() {
    const rows = data.rows
      .map((r, i) => ({ ...r, i }))
      .filter((r) => (!type || type === r.kind) && (status !== "open" || r.actions.length));
    el.innerHTML = `<div style="display:flex;flex-wrap:wrap;gap:10px;padding:16px 0">
 ${sel("co", "学校", Object.fromEntries(Object.keys(schools).map((v) => [v, v])), company)}
 ${sel("site", "食堂", schools[company], canteen)}
 ${sel("type", "申请类型", { "": "全部类型", bill: "发票", change: "订单变更", support: "退货售后" }, type)}
 ${sel("status", "办理状态", { open: "待我办理", all: "全部记录" }, status)}</div>
 <div class="table-responsive"><table class="table table-hover"><thead><tr><th>申请日期</th><th>供应商</th><th>类型</th><th>关联单据</th><th>申请摘要</th><th>状态</th><th>操作</th></tr></thead><tbody>
 ${
   rows
     .map(
       (r) =>
         `<tr><td>${e(r.day)}</td><td>${e(r.vendor)}</td><td>${e(data.labels[r.kind])}</td><td>${e(
           r.ref
         )}</td><td>${e(r.fields.reason || r.fields.number)}</td><td>${e(r.stage)}</td><td>${button(
           "open",
           r.actions.length ? "查看并办理" : "查看",
           r.i
         )}</td></tr>`
     )
     .join("") || '<tr><td colspan="7" class="text-muted text-center">暂无匹配的申请</td></tr>'
 }</tbody></table></div>
 ${
   Object.keys(data.vendors).length
     ? `<hr><h5>供应商人员岗位</h5><p class="text-muted">岗位适用于该供应商的全部合作学校，仅限已绑定的门户账号。不会增加学校或食堂授权。</p>
 ${sel("vendor", "供应商", { "": "选择供应商", ...data.vendors }, vendor)}
 ${data.team
   .map((u, i) => `<p>${e(u.title)} · ${e(u.id)}　${e(u.job)}　${button("job", "调整岗位", i)}</p>`)
   .join("")}`
     : ""
 }`;
  }
  async function load() {
    const n = ++seq;
    el.innerHTML = "<p>正在核对协同单据…</p>";
    const next = await request("school_board", { company, canteen, vendor });
    if (n === seq) {
      data = next;
      render();
    }
  }
  el.onchange = (ev) => {
    const {
      value: v,
      dataset: { key: k },
    } = ev.target;
    if (k === "type") {
      type = v;
      return render();
    }
    if (k === "status") {
      status = v;
      return render();
    }
    if (k === "co") {
      company = v;
      canteen = Object.keys(schools[company])[0];
      vendor = "";
    }
    if (k === "site") canteen = v;
    if (k === "vendor") vendor = v;
    load();
  };
  const send = (d) => request("handle", { company, canteen, data: JSON.stringify(d) }, true);
  el.onclick = (ev) => {
    const btn = ev.target.closest("[data-cmd]");
    if (!btn) return;
    const i = btn.dataset.i;
    if (btn.dataset.cmd === "job") {
      const u = data.team[i];
      return frappe.prompt(
        [
          {
            fieldname: "job",
            fieldtype: "Select",
            label: "岗位",
            options: ["", ...data.jobs].join("\n"),
            reqd: 1,
          },
        ],
        async (v) => {
          await send({ op: "assign", vendor, user: u.id, was: u.job, job: v.job });
          await load();
        },
        e(u.title) + " · 当前为" + e(u.job),
        "确认调整"
      );
    }
    const r = data.rows[i],
      base = { id: r.id, version: r.version, vendor: r.vendor },
      f = r.fields;
    const d = new frappe.ui.Dialog({
      title: e(data.labels[r.kind]) + " · " + e(r.stage),
      fields: [
        { fieldtype: "HTML", fieldname: "body" },
        ...(r.actions.length
          ? [
              {
                fieldname: "op",
                label: "处理方式",
                fieldtype: "Select",
                options: ["", ...r.actions].join("\n"),
                reqd: 1,
              },
              {
                fieldname: "replacement",
                fieldtype: "Link",
                options: "Purchase Order",
                label: "新采购订单",
                depends_on: "eval:doc.op=='关联新订单'",
                mandatory_depends_on: "eval:doc.op=='关联新订单'",
              },
              { fieldname: "note", label: "办理意见", fieldtype: "Small Text", reqd: 1 },
            ]
          : []),
      ],
    });
    const body = d.fields_dict.body.$wrapper;
    body.html(`<p>${e(r.vendor)} · ${e(r.ref)}</p><p>${
      r.kind === "bill"
        ? `发票 ${e(f.number)} · ${e(f.issued)}<br>入库单 ${e(f.receipt)} · 不含税 ${e(f.net)} · 价税合计 ${e(
            f.gross
          )} ${e(f.currency)} · ${e(f.invoice)}`
        : `${
            r.kind === "change"
              ? `${e(f.title || f.item)} / ${e(f.unit)}　${e(f.old)} → ${e(f.rate)} ${e(
                  f.currency
                )}<br>同意后须按采购流程关闭或撤销原单，再关联新单。${e(f.replacement)}<br>`
              : ""
          }${e(f.reason)}`
    }</p>
 ${r.proof ? '<button class="btn btn-default btn-xs">下载原件</button>' : ""}
 <hr>${r.events.map((x) => `<p>${e(x.at)} · ${e(x.stage)} · ${e(x.by)}<br>${e(x.note)}</p>`).join("")}`);
    body.find("button").on("click", async () => {
      const file = await send({ ...base, op: "file" });
      const link = document.createElement("a");
      link.download = r.id + "." + file.ext;
      link.href = "data:application/octet-stream;base64," + file.content;
      link.click();
    });
    if (r.actions.length)
      d.set_primary_action("确认办理", async () => {
        const v = d.get_values();
        if (!v) return;
        await send({ ...base, ...v });
        d.hide();
        await load();
      });
    d.show();
  };
  wrapper.refreshSupplier = async () => {
    const params = frappe.route_options || {};
    frappe.route_options = null;
    schools = await request("options");
    company = Object.hasOwn(schools, params.company) ? params.company : Object.keys(schools)[0];
    canteen = Object.hasOwn(schools[company], params.canteen) ? params.canteen : Object.keys(schools[company])[0];
    vendor = "";
    await load();
  };
  page.set_secondary_action("刷新", load);
};
frappe.pages["supplier-desk"].on_page_show = (wrapper) => wrapper.refreshSupplier();
