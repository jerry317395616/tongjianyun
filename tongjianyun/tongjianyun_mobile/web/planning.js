/* Weekly menus, stock projections and purchasing decisions. Every write goes through the original business services. */
window.tjyMobilePlanning = function (ui, forms) {
  "use strict";
  const { section, noteBox, action, facts, note, inp, pill, dock, standard, send, val, links } = forms;
  const { e, hint, empty, open, fail, q, all } = ui;
  const fold = (title, body, expanded = false) =>
    `<details class="mw-fold"${expanded ? " open" : ""}><summary>${e(title)}</summary>${body}</details>`;
  const row = (title, detail, badge = "") =>
    `<div class="mw-row"><span class="mw-row-text"><strong>${e(title)}</strong><small>${e(detail)}</small></span>${pill(badge)}</div>`;
  function previewDay(date, meals, ex, expanded) {
    const list = meals.filter((m) => m.date === date);
    const nutrients = ex.daily?.[date] || [];
    const rows = list
      .map((m) => {
        const imgs = m.stopped
          ? []
          : Object.entries(ex.images?.[date + "|" + m.slot] || {}).filter(
              ([, src]) =>
                typeof src === "string" &&
                /^\/(?:assets\/tongjianyun\/|files\/)/.test(src) &&
                !src.includes("..") &&
                !src.includes("\\"),
            );
        return (
          row(m.slot, m.stopped ? "停供" : m.menu || "未编排", m.changed ? "有变更" : "") +
          (imgs.length
            ? `<div class="mw-scroller">${imgs.map(([t, src]) => `<img src="${e(src)}" loading="lazy" width="72" height="64" alt="${e(t)}">`).join("")}</div>`
            : "")
        );
      })
      .join("");
    return fold(
      date + " · " + list.filter((m) => !m.stopped).length + " 餐",
      rows +
        facts({
          原料名称提示: ex.ingredients?.[date]?.join("、"),
          已标注过敏原: ex.allergens?.[date]?.join("、"),
        }) +
        (nutrients.length
          ? hint(
              "人均营养 · " +
                nutrients
                  .map(
                    (m) =>
                      m.title +
                      " " +
                      (m.value == null ? "待补" : m.value + " " + m.unit) +
                      (m.estimated ? "（估算）" : ""),
                  )
                  .join("、"),
            )
          : ""),
      expanded,
    );
  }
  function publication(p) {
    const dates = [...new Set(p.meals.map((m) => m.date))];
    const preview = dates.map((date, i) => previewDay(date, p.meals, p.extras || {}, i === 0)).join("");
    const read = section(
      "本周公示预览",
      hint(p.start + " 起 · " + (p.meal_week || p.name || "供餐安排")) +
        noteBox(p.change_notice, true) +
        (preview || empty("本周暂未编排餐次")),
      pill(p.state === 1 ? "已公示" : "草稿"),
    );
    if (!p.editable)
      return (
        read +
        section("公示说明", facts({ 经营者: p.operator, 食材来源: p.origins, 添加剂使用情况: p.additives })) +
        links(["today_menu", "nutrition"])
      );
    return (
      read +
      section(
        "公示说明",
        inp("经营者", "operator_name", p.operator, "text", 'maxlength="140"') +
          note("食材来源", p.origins, "origins", 2000) +
          note("添加剂使用情况", p.additives, "additives", 2000) +
          (p.can_publish
            ? `<label class="tick"><input type="checkbox" data-val="publish-ok">已核对本周食谱、原料提示和公示说明，确认对家长公开</label>`
            : noteBox("本账号可保存草稿，请交由有公示权限的人员发布。")),
      ) +
      dock(
        action("保存草稿", "plan-save", "", p.can_publish ? "" : "primary") +
          (p.can_publish ? action("确认公示", "plan-publish", "", "primary") : ""),
      )
    );
  }
  function forecast(p) {
    const drafts = (p.drafts || [])
      .map((d, i) =>
        fold(
          d.start + " 至 " + d.end,
          noteBox(d.reason, true) +
            (d.existing ? hint("已关联 · " + d.existing) : "") +
            (d.can_create
              ? hint("以下为整周未过期需求，可能与七日缺口的日期范围不同。") +
                d.items.map((r) => row(r.item_name, r.date + " · " + r.item_code, r.qty + " " + r.uom)).join("") +
                action("生成采购申请草稿 · " + e(d.lines) + " 行", "plan-request", i, "primary")
              : ""),
        ),
      )
      .join("");
    return (drafts ? section("按周核对采购申请", drafts) : "") + standard("forecast", p);
  }
  function dispatch(p) {
    const vendors = Object.entries(p.vendors)
      .map(
        ([id, t]) =>
          `<label class="tick"><input type="checkbox" data-val="rfq-vendor" value="${e(id)}">${e(t)}</label>`,
      )
      .join("");
    return (
      section(
        "从下发单询价",
        hint(p.name + " · " + p.request) +
          inp("询价标题", "subject", p.title, "text", 'maxlength="140"') +
          inp("报价截止时间", "deadline", "", "datetime-local", 'min="' + e(p.today) + 'T00:00"'),
      ) +
      section(
        "选择本校供应商",
        vendors || empty("未找到具备报价门户且符合准入条件的本校供应商，请在电脑端核对合作关系和门户账号。"),
      ) +
      fold(
        "待采购食材 · " + p.lines.length + " 行",
        p.lines.map((r) => row(r.title, r.date + " · " + r.code, r.qty + " " + r.unit)).join(""),
      ) +
      (vendors ? dock(action("保存询价草稿", "plan-create", "", "primary")) : "")
    );
  }
  function inquiry(p) {
    if (p.editor === "dispatch") return dispatch(p);
    const preview = p.preview;
    const convertible =
      preview?.rows > 0 && p.award && !preview.source_order && !preview.orders.length && !p.orders.length;
    const quotes = p.quotes
      .map(
        (r, i) =>
          row(
            r.title,
            (r.amount == null ? "暂不可比" : p.currency + " " + r.amount) +
              " · 覆盖 " +
              r.covered +
              " 行" +
              (r.valid ? " · 有效至 " + r.valid : "") +
              (r.recommended ? " · 推荐" : ""),
            r.state,
          ) +
          (r.review ? action("核对报价", "plan-quote", i) : "") +
          (r.can_award ? action("选定此报价", "plan-award", i, "primary") : ""),
      )
      .join("");
    return (
      section(
        p.title || "询价详情",
        hint(p.name) +
          facts({
            询价对象: p.suppliers?.join("、"),
            报价截止: p.deadline,
            比价规则: p.rule,
            选定报价: p.award,
            关联订单: p.orders.join("、"),
          }) +
          noteBox(p.note, true),
        pill(p.state),
      ) +
      (p.can_open
        ? noteBox("当前为询价草稿。确认开放后，所选供应商可在门户查看并报价。", true) +
          action("开放门户报价", "plan-release", "", "primary")
        : "") +
      section("供应商报价", quotes || empty("暂无可见报价")) +
      fold(
        "询价食材 · " + p.lines.length + " 行",
        p.lines.map((r) => row(r.title, r.date + " · " + r.code, r.qty + " " + r.unit)).join(""),
      ) +
      (convertible
        ? section(
            "转采购订单",
            hint("待下单 " + preview.rows + " 行，仅生成订单草稿。") +
              (preview.past_due
                ? noteBox(preview.past_due + " 行需用日期已过，请先与供应商确认到货日。", true) +
                  inp("已确认到货日", "arrival", "", "date", 'min="' + e(p.today) + '"')
                : ""),
          ) + dock(action("生成采购订单草稿", "plan-convert", "", "primary"))
        : links(["orders", "reviews"]))
    );
  }
  async function click(act, id, p) {
    if (act === "plan-create") {
      const subject = val("subject"),
        deadline = val("deadline"),
        vendors = all('[data-val="rfq-vendor"]:checked').map((el) => el.value);
      if (!subject || !deadline || !vendors.length) fail("请填写标题、截止时间并选择供应商。");
      return send(
        { op: "create", subject, deadline, vendors, key: p.name, stamp: p.stamp },
        "按 " + p.lines.length + " 行未采购需求向 " + vendors.length + " 家供应商拟定询价，只生成草稿。",
      );
    }
    if (act === "plan-release" && p.can_open) {
      return send(
        { op: "release", key: p.name, stamp: p.stamp },
        "确认开放报价？所选供应商将能在门户看到询价。\n" + p.suppliers.join("、") + "\n报价截止 " + p.deadline,
      );
    }
    if (act === "plan-publish" || act === "plan-save") {
      const publish = act === "plan-publish";
      const confirmed = !!q('[data-val="publish-ok"]')?.checked;
      if (publish && (!confirmed || !p.can_publish)) fail("请先核对公示内容并勾选确认。");
      const info = { operator_name: val("operator_name"), origins: val("origins"), additives: val("additives") };
      return send(
        { op: publish ? "publish" : "save", stamp: p.stamp, confirmed, info },
        publish ? "确认将本周菜单和公示说明公开给家长？" : "仅保存公示草稿，不向家长公开。",
      );
    }
    if (act === "plan-request") {
      const d = p.drafts[id];
      if (!d?.can_create) fail("无法为这周生成申请，请重新核对。");
      return send(
        { op: "request", week: d.week, stamp: d.fingerprint },
        d.start + " 起整周 " + d.lines + " 行生成采购申请草稿，待核对后提交。",
      );
    }
    const offer = p.quotes?.[id];
    if (act === "plan-quote" && offer?.review) return open("reviews", offer.id, { category: "quote" });
    const target = { key: p.name, stamp: p.stamp };
    if (act === "plan-award" && offer?.can_award)
      return send(
        { ...target, op: "award", quotation: offer.id },
        "选定 " + offer.title + " · " + p.currency + " " + offer.amount + " 作为比价结果？",
      );
    if (act === "plan-convert" && p.award && !p.orders.length && p.preview?.rows) {
      const arrival = val("arrival");
      if (p.preview.past_due && (!arrival || arrival < p.today))
        fail("请填写已与供应商确认且不早于今天的到货日。");
      return send(
        { ...target, op: "convert", quotation: p.award, arrival },
        "根据 " +
          p.award +
          " 为 " +
          p.preview.rows +
          " 行生成采购订单草稿" +
          (arrival ? "，过期行到货日改为 " + arrival : "") +
          "。不会提交订单。",
      );
    }
    fail("操作已变化，请刷新后核对。");
  }
  return { publication, forecast, inquiry, click };
};
