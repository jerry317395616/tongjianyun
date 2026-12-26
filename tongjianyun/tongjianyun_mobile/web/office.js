/* School staffing and supplier settlement. These actions always need an online source check. */
window.tjyMobileOffice = function (ui, forms) {
  "use strict";
  const { section, sel, noteBox, action, facts, note, inp, pill, dock, standard, send, val, links } = forms;
  const { get, e, open, fail, hint } = ui;
  function employee(p) {
    const hire = p.editor === "hire",
      staff = p.person;
    const limit = 'max="' + e(p.today) + '"';
    return (
      section(
        hire ? "新员工入职" : staff.name,
        noteBox(
          hire
            ? "只在本校建立员工档案，不开通账号或分配角色。"
            : "调整本校任职记录，即日生效。已有登录账号和权限保持不变。",
        ) +
          (hire
            ? inp("姓名", "name", "", "text", 'maxlength="60"') +
              sel("性别", "gender", p.genders) +
              inp("出生日期", "birth", "", "date", limit) +
              inp("入职日期", "joined", p.today, "date", limit)
            : facts({
                入职日期: staff.joined,
                原部门: p.depts[staff.dept] || staff.dept,
                原职务: p.jobs[staff.job] || staff.job,
              })) +
          sel(hire ? "所属部门" : "调整后部门", "dept", p.depts, staff.dept || "") +
          (Object.keys(p.jobs).length
            ? sel("职务", "job", p.jobs, staff.job || "", hire ? "可不选" : "保留现有职务")
            : ""),
      ) + dock(action(hire ? "建立员工档案" : "确认调动", "office-person", "", "primary"))
    );
  }
  function settlement(p) {
    return (
      section(
        "从验收记录生成对账单",
        facts({ 供应商: p.supplier, 账期: p.period, 币种: p.currency, 来源明细: p.lines.length + " 行" }) +
          noteBox(
            p.eligible
              ? "已扣除退货和已占用的收货量，暂缓行单独标注。仅生成草稿，不记账或付款。"
              : "缺少验收日期有效的对账规则，请先核对地方采购与财务流程。",
            !p.eligible,
          ),
      ) +
      section(
        "可对账明细",
        p.lines
          .map(
            (r) =>
              `<div class="mw-row"><span class="mw-row-text"><strong>${e(r.item_name)}</strong><small>${e(r.purchase_receipt)} · ${e(r.quantity)} ${e(r.uom)}</small>${r.disputed ? hint(r.reason) : ""}</span>${r.disputed ? pill("暂缓") : ""}</div>`,
          )
          .join(""),
      ) +
      (p.eligible ? dock(action("生成对账草稿", "office-reconcile", "", "primary")) : "")
    );
  }
  function bill(p) {
    const disputed = p.lines.filter((r) => r.disputed);
    return (
      section(
        p.supplier,
        hint(p.name) +
          facts({
            对账期间: p.period,
            结算净额: p.currency + " " + p.total,
            争议行: disputed.length,
            关联发票: p.invoices.join("、"),
          }),
        pill(p.state),
      ) +
      (p.can_resolve
        ? section(
            "核实争议行",
            noteBox("核实会更新对账依据，涉及金额变化时需重新请供应商确认。", true) +
              sel(
                "选择明细",
                "row",
                Object.fromEntries(disputed.map((r) => [r.id, r.receipt + " · " + r.code + " · " + r.quantity])),
              ) +
              note("凭证和核实依据", "", "note", 500) +
              action("登记核实结果", "office-resolve"),
          )
        : "") +
      (p.pending.length
        ? section(
            "登记采购发票",
            noteBox("只建立发票草稿并关联已复核的对账单，不记账或付款。") +
              sel("收货单", "receipt", p.pending, p.pending.length === 1 ? p.pending[0] : "") +
              inp("发票号码", "bill_no", "", "text", 'maxlength="140"') +
              inp("发票日期", "date", "", "date", 'max="' + e(p.today) + '"') +
              action("生成发票草稿", "office-invoice"),
          )
        : "") +
      section(
        "收货明细 · " + p.lines.length + " 行",
        p.lines
          .map(
            (r) =>
              `<div class="mw-row"><span class="mw-row-text"><strong>${e(r.code)}</strong><small>${e(r.receipt)} · ${e(r.quantity)} × ${e(r.price)}</small>${r.reason ? hint(r.reason) : ""}</span>${pill(r.disputed ? "有争议" : p.currency + " " + r.net)}</div>`,
          )
          .join(""),
      ) +
      links(["reviews"])
    );
  }
  function view(k, p) {
    if (k === "staff" && p.editor) return employee(p);
    if (k === "funds" && p.editor === "bill") return bill(p);
    if (k === "funds" && p.editor === "settlement") return settlement(p);
    return (k === "staff" && p.hire ? action("新增在职员工", "office-add", "", "primary") : "") + standard(k, p);
  }
  async function click(act, id, p) {
    if (act === "office-add" && p.hire) return open("staff", "hire");
    const data = { stamp: p.stamp, key: get().key };
    if (act === "office-person") {
      const hire = p.editor === "hire",
        dept = val("dept"),
        job = val("job");
      if (!p.depts[dept]) fail("请选择所属部门。");
      Object.assign(data, { op: p.editor, dept, job });
      if (hire) {
        const name = val("name"),
          gender = val("gender"),
          birth = val("birth"),
          joined = val("joined");
        if (!name || !gender || !birth || !joined) fail("请完整填写员工资料。");
        if (birth >= joined || joined > p.today) fail("请核对出生和入职日期。");
        Object.assign(data, { name, gender, birth, joined });
      }
      return send(
        data,
        (hire ? "新建员工档案 · " + data.name : "调整任职 · " + p.person.name) +
          "\n" +
          p.depts[dept] +
          (job ? " · " + p.jobs[job] : "") +
          "\n不会更改账号或权限。",
      );
    }
    if (act === "office-reconcile" && p.eligible)
      return send(
        { ...data, op: "reconcile" },
        p.supplier + " · " + p.period + "\n从 " + p.lines.length + " 行验收记录生成对账草稿。",
      );
    if (act === "office-resolve" && p.can_resolve) {
      const row = val("row"),
        note = val("note");
      if (!row || !note) fail("请选择明细并填写核实依据。");
      return send({ ...data, op: "resolve", row, note }, "按已核实的凭证解决所选明细的争议？");
    }
    if (act === "office-invoice") {
      const receipt = val("receipt"),
        bill_no = val("bill_no"),
        date = val("date");
      if (!receipt || !bill_no || !date || date > p.today) fail("请选择收货单，填写发票号码和实际发票日期。");
      return send(
        { ...data, op: "invoice", receipt, bill_no, date },
        p.supplier + " · " + receipt + "\n关联发票 " + bill_no + "，仅生成发票草稿。",
      );
    }
    fail("请刷新后重新核对办理权限。");
  }
  return { view, click };
};
