/* Source-backed, online-only decision and service screens. */
window.tjyMobileTools = function (ui) {
  "use strict";
  const {
    get,
    btn,
    card,
    icon,
    q,
    all,
    e,
    fmt,
    hint,
    empty,
    opts,
    open,
    leave,
    rpc,
    tell,
    fail,
    changed,
    render,
    popup,
  } = ui;
  const { section, sub } = ui.ws;
  const action = (title, k, id = "", cls = "") => btn(title, "op." + k, cls, id);
  const val = (k) => q(`[data-val="${k}"]`)?.value?.trim() || "";
  const inp = (t, key, value = "", type = "text", extra = "") =>
    `<label class="mw-field"><span>${e(t)}</span><input type="${type}" data-val="${key}" value="${e(value)}" ${extra}></label>`;
  const num = (t, k, v, step = "1") =>
    inp(t, k, v, "number", `min="0" step="${step}" inputmode="${step === "1" ? "numeric" : "decimal"}"`);
  const sel = (title, k, values, value = "", ph = "请选择", change = false) =>
    `<label class="mw-field"><span>${e(title)}</span><select data-val="${k}" ${change ? "data-extra='reload'" : ""}>${opts(values, value, ph)}</select></label>`;
  const note = (title = "办理意见", text = "", key = "note", size = 300) =>
    `<label class="mw-field"><span>${e(title)}</span><textarea data-val="${key}" rows="3" maxlength="${size}" placeholder="请按实际情况填写">${e(text)}</textarea></label>`;
  const pill = (s) =>
    s
      ? `<span class="mw-pill ${/异常|逾期|到期|退回|疑似/.test(s) ? "coral" : /待|草稿|即将/.test(s) ? "gold" : ""}">${e(s)}</span>`
      : "";
  const noteBox = (t, w = false) => (t ? `<div class="mw-note ${w ? "warning" : ""}">${e(t)}</div>` : "");
  const notices = (rows) =>
    (rows || [])
      .filter(Boolean)
      .map((x) => noteBox(fmt(x), true))
      .join("");
  const facts = (data) =>
    `<div class="mw-kv">${Object.entries(data)
      .filter(([, v]) => v != null && v !== "")
      .map(([t, v]) => `<span>${e(t)}</span><b>${e(fmt(v))}</b>`)
      .join("")}</div>`;
  const dock = (buttons) => (buttons ? `<div class="mw-dock">${buttons}</div>` : "");
  const search = (placeholder) =>
    `<label class="mw-search">${icon("search")}<input data-extra="filter" type="search" aria-label="${e(placeholder)}" placeholder="${e(placeholder)}"></label>`;
  function links(keys) {
    const { desk } = get(),
      labels = { ...desk.actions, ...desk.features };
    const valid = (keys || []).filter((x) => labels[x]);
    return valid.length
      ? `<div class="mw-scroller">${valid.map((k) => btn(icon(k) + e(labels[k]), "ws.open", "", k)).join("")}</div>`
      : "";
  }
  function viewRow(r, i) {
    const html = `<span class="mw-row-text"><strong>${e(r.title)}${r.group ? `<small>${e(r.group)}</small>` : ""}</strong>
      ${r.detail ? `<small>${e(r.detail)}</small>` : ""}${r.info ? `<small>${e(r.info)}</small>` : ""}${r.warning ? `<small class="mw-red">${e(r.warning)}</small>` : ""}</span>${pill(r.state)}`;
    const { kind } = get();
    if (kind === "alarms" || r.target || r.code || r.inquiry || r.open_key)
      return action(html + icon("next"), "row", i, "mw-row mw-searchable");
    return `<div class="mw-row mw-searchable">${html}</div>`;
  }
  function standard(kind, p) {
    let data = p.rows || [];
    const filter = p.filter || "";
    const groups = Array.from(new Set(data.map((x) => x.group).filter(Boolean)));
    return (
      noteBox(p.note) +
      notices(p.notes) +
      links(p.links) +
      (p.metrics
        ? `<div class="mw-numbers">${Object.entries(p.metrics)
            .map(([k, x]) => `<div><span>${e(k)}</span><b>${e(x)}</b></div>`)
            .join("")}</div>`
        : "") +
      (p.departments?.length
        ? `<details class="mw-fold"><summary>组织部门 · ${p.departments.length}</summary>${hint(p.departments.join(" · "))}</details>`
        : "") +
      (groups.length > 1
        ? sub({ "": "全部", ...Object.fromEntries(groups.map((g) => [g, g])) }, filter, "segment")
        : "") +
      (data.length > 4 ? search("搜索名称、编号或状态") : "") +
      section(
        kind === "regional"
          ? "未销项问题"
          : kind === "staff"
            ? "在职人员"
            : kind === "today_menu"
              ? "当日餐次"
              : "明细记录",
        data.map((r, i) => (filter && filter !== r.group ? "" : viewRow(r, i))).join("") ||
          empty(kind === "regional" ? "当前可见范围内暂无未销项问题" : "当前范围暂无可查看的记录"),
      )
    );
  }
  function review(p) {
    if (!p.stamp) {
      const categories = Object.fromEntries(p.rows.map((r) => [r.category, r.group]));
      return (
        noteBox("只显示当前账号可独立办理的单据。提交前将再次核对版本和权限。") +
        (p.incomplete.length ? noteBox(p.incomplete.join("、") + " 暂未完整读取，请刷新。", true) : "") +
        sub({ "": "全部 " + p.rows.length, ...categories }, p.filter || "", "segment") +
        section(
          "待我审批",
          ui.ws.rows(
            p.rows.filter((r) => !p.filter || r.category === p.filter),
            "task",
            "当前没有待审批单据",
          ),
        )
      );
    }
    const fields = section(
      p.group,
      facts({ 单据编号: p.key, ...p.fields }) + (p.photo ? action(icon("photo") + "查看凭证", "reviewPhoto") : ""),
    );
    const lines = p.rows
      .map(
        (r, i) =>
          `<div class="mw-review-line mw-searchable">${
            p.category === "quote" && p.choices.return
              ? `<input type="checkbox" aria-label="需重报 ${e(r.title)}" data-quote="${i}">`
              : ""
          }${viewRow(r, i)}</div>`,
      )
      .join("");
    return (
      fields +
      notices(p.notes) +
      (lines
        ? section(
            "明细 · " + p.rows.length,
            (p.category === "quote" && p.choices.return
              ? hint("仅退回重报时使用勾选项，未选择表示整单退回。")
              : "") +
              (p.rows.length > 5 ? search("搜索明细") : "") +
              lines,
          )
        : "") +
      section(
        "本次办理",
        note(
          p.category === "quote"
            ? "审核意见（退回或异常报价通过需填写）"
            : p.category === "fix"
              ? "复核意见 *"
              : "办理意见（退回必填）",
          "",
          "note",
          p.category === "issue" || p.category === "loss" ? 300 : 500,
        ),
      ) +
      dock(
        Object.entries(p.choices)
          .map(([k, t]) => action(e(t), "decide", k, k === "note" ? "" : k === "return" ? "mw-danger" : "primary"))
          .join(""),
      )
    );
  }
  function progress(p) {
    return (
      hint([p.week, p.end].filter(Boolean).join(" 至 ")) +
      `<section class="mw-trail">${
        p.nodes
          .map((n, i) => {
            const list = n.actions
              .map((r, j) =>
                action(
                  `<span class="mw-row-text"><strong>${e(r.title)}</strong><small>${e(r.info)}</small></span>${pill(r.state)}${icon("next")}`,
                  "step",
                  i + "-" + j,
                  "mw-row",
                ),
              )
              .join("");
            return `<details class="mw-step ${e(n.state)}" ${(p.stage ? p.stage === n.key : n.focus) ? "open" : ""}><summary><i>${n.state === "done" ? icon("tick") : i + 1}</i>
          <span class="mw-row-text"><strong>${e(n.title)}</strong><small>${e([n.group, n.day].filter(Boolean).join(" · "))}</small></span>${pill(n.label)}</summary>
          <div>${hint(n.info)}${notices(n.issues)}${list}${links([n.target])}</div></details>`;
          })
          .join("") || empty("本周暂无可见的进度节点")
      }</section>`
    );
  }
  function kitchenFields(r, i) {
    if (!r.suspended || r.actual > 0) {
      return `<div class="mw-duo">${num("实际人数 · 计划 " + r.planned + " 人", "actual-" + i, r.actual)}${inp("差异或停供原因", "reason-" + i, r.reason, "text", 'maxlength="200"')}</div>`;
    }
    const reason = r.reason || r.stop_reason || "";
    const confirmation = r.actual === 0
      ? hint(reason || "已确认停供")
      : `<label class="mw-stop"><input type="checkbox" data-val="stop-${i}"><span>确认${e(r.title)}停供（0 人）</span></label>
         ${inp("停供原因", "reason-" + i, reason, "text", 'maxlength="200"')}`;
    return confirmation + `<details class="mw-fold"><summary>实际有供餐</summary>
      <div class="mw-duo">${num("实际人数", "actual-" + i, "")}${inp("变更原因", "change-" + i, "", "text", 'maxlength="200"')}</div></details>`;
  }
  function kitchen(p) {
    if (!p.key)
      return (
        standard("kitchen", p) + (p.start ? dock(action("开始当日供餐登记", "kitchen", "start", "primary")) : "")
      );
    return (
      noteBox(p.note) +
      links(p.links) +
      section(
        "逐餐核对",
        p.rows
          .map(
            (r, i) => `<article><h3>${e(r.title)}${pill(r.state)}</h3>
      ${
        p.can_write
          ? kitchenFields(r, i)
          : hint(r.detail) + (r.reason || r.stop_reason ? hint(r.reason || r.stop_reason) : "")
      }</article>`,
          )
          .join(""),
      ) +
      section(
        "日结检查",
        notices(p.notes) ||
          hint(
            p.closed
              ? "已归档"
              : p.can_close
                ? "检查已通过，可由独立复核人日结。"
                : "请核对日结权限及余料复核人。",
          ),
      ) +
      dock(
        (p.can_write ? action("保存已核对餐次", "kitchen", "counts", p.can_close ? "" : "primary") : "") +
          (p.can_close ? action("确认日结", "kitchen", "close", "primary") : ""),
      )
    );
  }
  function classes(p) {
    if (!p.group) return noteBox(p.note);
    const controls = `<section class="mw-duo">${sel("班级", "group", p.groups, p.group, "", true)}${sel("餐次", "slot", ["早餐", "早点", "午餐", "午点", "晚餐"], p.slot, "", true)}</section>`;
    const roster = p.roster;
    const roll = roster
      ? section(
          "点名与请假 · " + roster.rows.length,
          roster.rows
            .map((r, i) => {
              const states = {
                "": "未点名",
                ...(roster.attendance ? { Present: "出勤", Absent: "缺勤" } : {}),
                ...(roster.leave ? { Leave: "整日请假" } : {}),
              };
              return `<div class="mw-pupil"><span>${e(r.name)}<small>${e(r.id)}</small></span>
        ${r.state ? pill(r.state) : `<select data-val="pupil-${i}" aria-label="${e(r.name)}">${opts(states, "", "")}</select>`}
        <div id="leave-${i}" hidden>${inp("已核实的请假原因 *", "leave-" + i, "", "text", 'maxlength="150"')}</div></div>`;
            })
            .join("") +
            (roster.rows.some((r) => !r.state) && (roster.attendance || roster.leave)
              ? action("提交已选点名或请假", "rollcall", "", "primary")
              : ""),
          roster.attendance && roster.rows.some((r) => !r.state) ? action("其余出勤", "present", "", "link") : "",
        )
      : "";
    const f = p.feedback || {},
      editable = f.writable !== false && p.dishes.length;
    const fields = editable
      ? section(
          "登记进餐反馈",
          num("实际就餐人数 *", "attendance", f.attendance) +
            p.dishes
              .map((dish, i) => {
                const v = f.observations?.[dish] || {};
                return `<article><h3>${e(dish)}</h3>${sel("进餐情况", "acceptance-" + i, ["未观察", "受欢迎", "一般", "剩得多"], v.acceptance || "未观察", "")}
        <details class="mw-fold" ${v.served != null || v.reason ? "open" : ""}><summary>记录称重与原因（可选）</summary>
        <div class="mw-duo">${num("供出克数", "served-" + i, v.served, "0.01")}${num("剩余克数", "plate-" + i, v.plate, "0.01")}</div>
        ${inp("原因", "why-" + i, v.reason, "text", 'maxlength="200"')}</details></article>`;
              })
              .join("") +
            note("备注", f.remarks, "remarks", 500) +
            hint("厨房确认实供或园外成品接收后可以提交。"),
        )
      : "";
    return (
      controls +
      notices(p.notes) +
      roll +
      (p.handover.length
        ? section(
            "特殊餐交接",
            p.handover
              .map((r, i) => action(e(r.student + " · " + r.alternate) + " · 本人接收", "handover", i, "mw-row"))
              .join(""),
          )
        : "") +
      (p.rows.length ? section("当日进餐记录", p.rows.map(viewRow).join("")) : "") +
      fields +
      (editable
        ? dock(
            action("保存反馈草稿", "feedback", "draft") +
              (p.can_submit ? action("提交反馈", "feedback", "submit", "primary") : ""),
          )
        : "")
    );
  }
  function alarm(p) {
    const options = Object.fromEntries((p.candidates || []).map((r) => [r.value, r.label || r.value])),
      actions = p.actions || [];
    return (
      section(
        p.kind,
        pill(p.status) +
          facts({
            点位: p.label,
            区域: p.zone,
            发生时间: p.time,
            风险等级: p.severity,
            识别置信度: p.confidence,
            整改期限: p.due,
            整改记录: p.rectification,
            复核意见: p.review_note,
          }) +
          (p.images
            ? action("查看抓拍", "alarmPhoto", "抓拍") +
              (p.evidence ? action("查看整改照片", "alarmPhoto", "整改") : "")
            : ""),
      ) +
      (actions.length || p.can_submit
        ? section(
            "办理预警",
            note("核实情况与处理意见") +
              (actions.some((k) => k.includes("整改"))
                ? sel("整改责任人", "assignee", options) + inp("整改期限", "due", "", "date")
                : "") +
              (p.can_submit
                ? `<label class="mw-file">${icon("photo")}选择整改照片<input type="file" data-extra="proof" accept="image/*"></label>
        <div id="mw-small-proof"></div>`
                : ""),
          ) +
          dock(
            [...actions, ...(p.can_submit ? ["提交整改"] : [])]
              .map((k) =>
                action(
                  e(k),
                  "alarm",
                  k,
                  ["通过", "确认并整改", "下发整改", "提交整改"].includes(k) ? "primary" : "",
                ),
              )
              .join(""),
          )
        : "")
    );
  }
  const forms = {
    section,
    sel,
    noteBox,
    action,
    facts,
    note,
    inp,
    pill,
    dock,
    standard,
    send,
    val,
    links,
  };
  const planning = window.tjyMobilePlanning(ui, forms);
  const office = window.tjyMobileOffice(ui, forms);
  function view(k, p) {
    if (k === "staff" || k === "funds") return office.view(k, p);
    if (k === "publication" && p.stamp) return planning.publication(p);
    if (k === "forecast") return planning.forecast(p);
    if (k === "supply" && p.stamp) return planning.inquiry(p);
    if (k === "progress") return progress(p);
    if (k === "reviews") return review(p);
    if (k === "kitchen") return kitchen(p);
    if (k === "classes") return classes(p);
    if (k === "alarms" && p.id) return alarm(p);
    if (k === "places")
      return (
        section(
          "选择检查点",
          p.rows
            .map((r, i) => action(icon("places") + e(r.title) + icon("next"), "place", i, "mw-option"))
            .join("") || empty("尚未配置检查点。管理员可在电脑端「移动工作台 → 设备接入」设置。"),
        ) + links(["daily"])
      );
    if (k === "assistant") return ui.ai.view(p);
    return standard(k, p);
  }
  async function send(data, confirmText) {
    const { desk, kind, panel: p, place, opt } = get();
    if (!navigator.onLine) fail("本操作需在线办理，请联网后核对。");
    if (
      !confirm(
        [
          confirmText,
          place.company,
          opt.schools[place.company][place.canteen],
          kind === "staff" || kind === "funds"
            ? p.name || opt.today
            : kind === "reviews"
              ? p.key
              : kind === "supply"
                ? p.name
                : kind === "publication"
                  ? p.start + " 起"
                  : kind === "forecast"
                    ? p.now?.slice(0, 10) || opt.today
                    : place.day,
          "确认办理？",
        ]
          .filter(Boolean)
          .join("\n"),
      )
    )
      return;
    const input = { ...data, ...place, kind, user: opt.user, uid: p.uid };
    const result = await rpc(
      kind === "reviews" ? "reviews.decide" : "workbench.act",
      { data: JSON.stringify(input) },
      true,
    );
    changed(false);
    tell(result.state + " · " + result.id);
    await open(
      kind,
      result.open_key || (kind === "supply" && p.name ? p.name : ""),
      kind === "classes" ? { group: p.group, slot: p.slot } : {},
    );
  }
  const asNum = (k) => (val(k) === "" ? null : Number(val(k)));
  async function click(act, id) {
    const { kind, panel: p, place } = get();
    if (act.startsWith("office-")) return office.click(act, id, p);
    if (act.startsWith("plan-")) return planning.click(act, id, p);
    if (act === "row") {
      const r = p.rows[id];
      if (r.open_key) return open(kind, r.open_key);
      if (r.inquiry) return open("supply", r.inquiry);
      if (kind === "alarms") return open(kind, r.key);
      if (r.target || r.code)
        return open(r.target || "inventory", "", {
          code: r.code,
          target: r.target_id,
          rows: true,
          day: r.target === "orders" && r.day <= get().opt.today ? r.day : undefined,
        });
    }
    if (act === "place") {
      const r = p.rows[id];
      return open("daily", "", { place: r.id, placeTitle: r.title });
    }
    if (act === "step") {
      const [i, j] = id.split("-"),
        r = p.nodes[i].actions[j];
      if (r.kind === "progress") return tell("请按节点说明在原业务中核对");
      return ui.ws.rowClick(r, false);
    }
    if (act === "decide") {
      const items = all("[data-quote]:checked").map((el) => p.rows[el.dataset.quote].id);
      if (items.length && id !== "return") fail("已选择需重报的食材，请选择退回或先取消勾选。");
      if (
        (["return", "note"].includes(id) ||
          p.category === "fix" ||
          (p.category === "quote" && p.fields.价格异常)) &&
        !val("note")
      )
        fail("请填写办理意见");
      return send(
        { category: p.category, key: p.key, stamp: p.stamp, op: id, note: val("note"), items },
        p.choices[id] + (items.length ? " · 退回 " + items.length + " 项" : ""),
      );
    }
    if (act === "alarmPhoto" || act === "reviewPhoto") {
      const image =
        act === "alarmPhoto"
          ? await rpc("workbench.picture", { ...placeArgs(place), key: p.id, version: p.version, proof: id }, true)
          : await rpc("image", { ...place, kind: p.category, key: p.key }, true);
      popup(`<img src="data:image/jpeg;base64,${e(image)}" alt="现场凭证">`);
      return;
    }
    if (act === "alarm")
      return send(
        {
          op: id,
          key: p.id,
          version: p.version,
          note: val("note"),
          assignee: val("assignee"),
          due: val("due"),
          photo: p.photo || "",
        },
        id,
      );
    if (act === "kitchen") {
      const meals = [];
      p.rows.forEach((r, i) => {
        if (!p.can_write) return;
        const actual = asNum("actual-" + i),
          reason = val("reason-" + i);
        if (r.suspended && !(r.actual > 0)) {
          const stop = q(`[data-val="stop-${i}"]`)?.checked;
          const change = val("change-" + i);
          if (stop) {
            if (actual !== null || change) fail(r.title + "不能同时确认停供和实际供餐。");
            if (!reason) fail("请填写" + r.title + "停供原因。");
            meals.push({ slot: r.title, actual: 0, reason });
          } else if (actual !== null || change) {
            if (!Number.isInteger(actual) || actual <= 0 || !change) fail("请填写" + r.title + "实际人数和变更原因。");
            meals.push({ slot: r.title, actual, reason: change });
          } else if (r.actual == null && reason !== (r.reason || r.stop_reason || "").trim()) {
            fail("请勾选确认" + r.title + "停供。");
          }
          return;
        }
        if (actual === r.actual && reason === r.reason) return;
        if (actual == null && r.actual == null && !reason) return;
        if (!Number.isInteger(actual) || actual < 0) fail("请核对 " + r.title + " 实际人数。");
        meals.push({ slot: r.title, actual, reason });
      });
      if (id === "counts" && !meals.length) fail("请填写实供人数或勾选确认停供。");
      if (id === "close" && meals.length) fail("有未保存的餐次，请先保存。");
      const caption =
        id === "counts"
          ? meals.map((r) => r.slot + (r.actual ? " " + r.actual + " 人" : " 停供")).join(" · ")
          : id === "close"
            ? "日结后原单将生效"
            : "创建当日供餐记录";
      return send({ op: id, key: p.key, week: p.week, version: p.version, meals }, caption);
    }
    if (act === "present") {
      all('select[data-val^="pupil-"]').forEach((t) => {
        if (!t.value) t.value = "Present";
      });
      changed(true);
      return;
    }
    if (act === "rollcall") {
      const entries = {},
        counts = { Present: 0, Absent: 0, Leave: 0 };
      p.roster.rows.forEach((r, i) => {
        const status = val("pupil-" + i);
        if (!status) return;
        const reason = val("leave-" + i);
        if (status === "Leave" && !reason) fail("请填写" + r.name + "的请假原因。");
        entries[r.id] = { status, reason };
        counts[status]++;
      });
      if (!Object.keys(entries).length) fail("请先选择要办理的学生。");
      if (hasClassEdits("feedback") && !confirm("点名后会刷新本页，请先核对未保存的进餐反馈。确认继续？")) return;
      return send(
        { op: "rollcall", group: p.group, entries },
        `${p.group} · 出勤 ${counts.Present}，缺勤 ${counts.Absent}，请假 ${counts.Leave}`,
      );
    }
    if (act === "feedback") {
      if (hasClassEdits("rollcall")) fail("点名尚未提交，请先办理点名。");
      const n = asNum("attendance");
      if (!Number.isInteger(n) || n < 0) fail("请填写实际就餐人数。");
      const observations = p.dishes.map((dish, i) => ({
        dish,
        acceptance: val("acceptance-" + i),
        reason: val("why-" + i),
        served: asNum("served-" + i),
        plate: asNum("plate-" + i),
      }));
      return send(
        {
          op: id,
          group: p.group,
          slot: p.slot,
          attendance: n,
          remarks: val("remarks"),
          observations,
          key: p.feedback?.key,
          version: p.feedback?.version,
        },
        p.group + " · " + p.slot + " · " + n + " 人 · " + (id === "submit" ? "提交反馈" : "保存草稿"),
      );
    }
    if (act === "handover" && leave()) {
      const r = p.handover[id];
      return send(
        { op: "handover", key: r.key, group: p.group, slot: p.slot, alternate: r.alternate },
        r.student + " · " + r.alternate + " · 确认本人接收",
      );
    }
  }
  function placeArgs(p) {
    return { company: p.company, canteen: p.canteen };
  }
  function hasClassEdits(type) {
    if (type === "rollcall") return all('select[data-val^="pupil-"]').some((t) => t.value);
    return !!get().panel.feedbackEdited;
  }
  function input(t) {
    const k = t.dataset.val || "";
    if (t.dataset.extra === "filter") {
      const term = t.value.trim().toLowerCase();
      all(".mw-searchable").forEach((x) => {
        x.hidden = !x.textContent.toLowerCase().includes(term);
      });
      return;
    }
    if (k.startsWith("pupil-")) q("#leave-" + k.slice(6)).hidden = t.value !== "Leave";
    if ((k && t.dataset.extra !== "reload") || t.hasAttribute?.("data-quote")) {
      changed(true);
      if (get().kind === "classes" && k && !/^(pupil|leave)-/.test(k)) get().panel.feedbackEdited = true;
    }
  }
  async function change(t) {
    if (t.dataset.extra === "reload") {
      const p = get().panel;
      if (!leave()) {
        t.value = p[t.dataset.val];
        return;
      }
      const group = val("group"),
        slot = val("slot");
      try {
        await open("classes", "", { group, slot });
      } catch (err) {
        t.value = p[t.dataset.val];
        throw err;
      }
    }
    if (t.dataset.extra === "proof" && t.files[0]) {
      get().panel.photo = await ui.compress(t.files[0]);
      q("#mw-small-proof").innerHTML = `<img alt="已选照片" src="data:image/jpeg;base64,${e(get().panel.photo)}">`;
      changed(true);
    }
  }
  return { view, click, input, change, links };
};
