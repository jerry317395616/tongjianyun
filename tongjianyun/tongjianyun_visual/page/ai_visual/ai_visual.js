// Scoped review desk. The server decides every permission and recomputes each case on submit.
(() => {
  "use strict";
  const PAGE = "ai-visual",
    API = "tongjianyun.tongjianyun_visual.";
  const ROUTES = [
    ["", "核验工作台", "layout-dashboard"],
    ["phone", "手机采集终端", "smartphone"],
    ["devices", "终端设备管理", "monitor-smartphone"],
    ["online", "在线状态", "activity"],
    ["captures", "采集记录", "history"],
    ["staff", "今日考勤", "user-check"],
    ["events", "到离岗记录", "arrow-right-left"],
    ["photos", "抓拍照片", "image"],
    ["videos", "视频回放", "video"],
    ["exceptions", "异常影像", "triangle-alert"],
    ["storage", "影像存储管理", "hard-drive"],
    ["staff-issues", "考勤异常", "clock-alert"],
    ["month", "月度考勤报表", "calendar-days"],
    ["meals", "今日就餐核验", "utensils"],
    ["classes", "班级核验明细", "school"],
    ["slots", "餐次核验记录", "clock"],
    ["gaps", "人数差异分析", "chart-bar"],
    ["pending", "待人工核实", "list-checks"],
    ["history", "异常处理记录", "history"],
    ["staff-stats", "教职工出勤分析", "users"],
    ["meal-stats", "班级就餐分析", "chart-column"],
    ["accuracy", "核验准确率分析", "target"],
    ["usage", "AI 用量与费用", "wallet"],
    ["cameras", "摄像头关联", "camera"],
    ["zones", "检测区域设置", "scan"],
    ["rules", "考勤规则", "calendar"],
    ["schedule", "餐次核验策略", "alarm-clock"],
    ["privacy", "隐私与授权管理", "shield-check"],
  ];
  const TITLE = Object.fromEntries(ROUTES.map(([k, v]) => [k, v]));
  const STAFF = "教职工",
    PASS = "通行",
    MEAL = "班级就餐";
  const SLOTS = ["早餐", "早点", "午餐", "午点", "晚餐"];
  const MEDIA = ["photos", "videos", "exceptions"];
  const SETTINGS = ["storage", "cameras", "zones", "rules", "schedule", "privacy"];
  const PERIOD = [
    ...MEDIA,
    "captures",
    "staff-stats",
    "month",
    "accuracy",
    "meal-stats",
    "history",
    "usage",
    "events",
    "gaps",
    "slots",
    "classes",
  ];
  const STAFF_VIEWS = ["staff", "events", "staff-issues", "staff-stats", "month"];
  const MEAL_VIEWS = ["meals", "classes", "slots", "meal-stats", "gaps"];
  const detailedPeriod = (d) => ["staff", "meals"].includes(d.tab) && d.first !== d.last;
  const showPeriod = (d) => PERIOD.includes(d.tab) || detailedPeriod(d);
  const FINAL = ["排除记录", "确认通行", "确认人数", "确认考勤", "无法判断"];
  const h = (v) =>
    String(v ?? "").replace(
      /[&<>"']/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
    );
  const pad = (v) => String(v).padStart(2, "0");
  const day = (d, n = 0) => {
    const date = new Date(d + "T12:00:00Z");
    date.setUTCDate(date.getUTCDate() + n);
    return date.toISOString().slice(0, 10);
  };
  const monthRange = (month, today) => [
    month + "-01",
    [today, day(day(month + "-01", 31).slice(0, 7) + "-01", -1)].sort()[0],
  ];
  const num = (n) => (n == null ? "—" : String(n));
  const money = (n) =>
    n == null
      ? "—"
      : "¥" + Number(n).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 8 });
  const tm = (n, detail = false) =>
    n
      ? String(n)
          .slice(detail ? 0 : 11, detail ? 19 : 16)
          .replace("T", " ")
      : "—";
  const dt = (n) => (n ? String(n).slice(0, 10) : "—");
  const change = (n) => (n == null ? "—" : n > 0 ? "+" + n : String(n));
  const ico = (name) => (name ? frappe.utils.icon(name, "sm") : "");
  const small = (txt) => `<small>${h(txt)}</small>`;
  const tone = (s) =>
    /冲突|失败|不符|差异|离线|未见|已过期|已达预算|服务未就绪/.test(s)
      ? "red"
      : /待核|待复|请假有|不足|变化|核实无果|波动|未可靠|评分偏|依据已变|未到|进出不|待教师|重新|异常|非排班|无画面|缺失/.test(
            s,
          )
        ? "amber"
        : /齐全|已核|一致|候选|在线|通过|已计量|完成|已见|已授权|已启用|已连接/.test(s)
          ? "green"
          : /采样中|分析中|待机|预占|待采/.test(s)
            ? "blue"
            : "";
  const tag = (s, style = tone(s)) => `<span class="vv-tag ${style}">${h(s)}</span>`;
  const btn = (op, label, v = "", cls = "", icon = "", off = false) =>
    `<button type="button" data-act="${op}" data-arg="${h(v)}" class="${cls}" ${off ? "disabled" : ""} aria-label="${h(label)}">${ico(icon)}<span>${h(label)}</span></button>`;
  const go = (key, label, cls = "vv-link", icon = "") => btn("go", label || TITLE[key], key, cls, icon);
  const submit = (label, cls = "vv-primary") => `<button type="submit" class="${cls}">${h(label)}</button>`;
  const opt = (value, label, current) =>
    `<option value="${h(value)}" ${String(value) === String(current) ? "selected" : ""}>${h(label)}</option>`;
  const select = (name, rows, current, label = "", extra = "") =>
    `<select name="${h(name)}" aria-label="${h(label || name)}" ${extra}>${rows.map((x) => (Array.isArray(x) ? opt(x[0], x[1], current) : opt(x, x, current))).join("")}</select>`;
  const input = (name, value = "", type = "text", extra = "") =>
    `<input name="${h(name)}" type="${type}" value="${h(value)}" ${extra}>`;
  const integer = (name, value, min, max) =>
    input(name, value, "number", `required min="${min}" max="${max}" step="1"`);
  const check = (name, label, on = false, value = 1, extra = "") =>
    `<label class="vv-check"><input name="${h(name)}" type="checkbox" ${on ? "checked" : ""} value="${h(value)}" ${extra}><span>${h(label)}</span></label>`;
  const field = (label, html, wide = false, note = "") =>
    `<label class="vv-field ${wide ? "vv-wide" : ""}"><span>${h(label)}</span>${html}${note ? small(note) : ""}</label>`;
  const hint = (txt, style = "") =>
    `<div class="vv-hint ${style}">${ico("info")}<span>${h(txt)}</span></div>`;
  const note = () =>
    field(
      "核实说明",
      '<textarea name="note" rows="3" required maxlength="200" placeholder="记录核实依据或调整原因，勿填姓名、证件号或联系方式"></textarea>',
      true,
    );
  const bar = (value, total, color = "") =>
    `<span class="vv-bar ${color}"><i style="width:${total ? Math.max(0, Math.min(100, (value * 100) / total)) : 0}%"></i></span>`;
  const head = (name, action = "", sub = "") =>
    `<div class="vv-section-title"><div><h3>${h(name)}</h3>${sub ? small(sub) : ""}</div>${action}</div>`;
  const panel = (name, html, actions = "", sub = "", cls = "") =>
    `<section class="vv-card ${cls}">${head(name, actions, sub)}${html}</section>`;
  const blank = (title, sub, icon = "inbox", button = "") =>
    `<div class="vv-empty"><span>${ico(icon)}</span><strong>${h(title)}</strong>${small(sub)}${button}</div>`;
  const labelScene = (s) => (s === STAFF ? "考勤" : s === PASS ? "通行" : "就餐");
  const csvSafe = (v) => {
    let x = String(v ?? "").replace(/[\r\n]+/g, " ");
    if (/^\s*[=+\-@＝＋－＠]/u.test(x) && typeof v !== "number") x = "'" + x;
    return '"' + x.replaceAll('"', '""') + '"';
  };
  const resultText = (row) => {
    const value = row.final ?? row.value;
    if (value == null) return row.action || "—";
    if (typeof value === "number") return value + " 人";
    if (value.result) return [value.result, tm(value.arrival), tm(value.departure)].join(" · ");
    return row.title || row.label || "已确认";
  };
  function filterRows(rows, q) {
    const key = (q.search || "").trim().toLocaleLowerCase();
    return rows.filter(
      (r) =>
        (!q.scope || r.scene === q.scope) &&
        (!q.batch || q.batch === r.batch) &&
        (!q.meal || q.meal === r.meal) &&
        (!q.status || [r.status, r.state, r.action, r.accounted].includes(q.status)) &&
        (!q.employee || q.employee === r.employee) &&
        (!q.day || q.day === r.day) &&
        (!key ||
          [
            r.label,
            r.camera,
            r.name,
            r.note,
            r.duty,
            r.direction,
            r.meal,
            r.status,
            r.shift,
            r.base,
            r.scene,
            r.employee,
            r.day,
            r.actor,
          ]
            .join(" ")
            .toLocaleLowerCase()
            .includes(key)),
    );
  }
  function box(v) {
    if (
      !v ||
      v.length !== 4 ||
      v.some((x) => !Number.isInteger(x) || x < 0 || x > 100) ||
      v[0] + v[2] > 100 ||
      v[1] + v[3] > 100 ||
      !v[2] ||
      !v[3]
    )
      throw Error("区域的左、上、宽、高均为百分比，不能超出画面。");
    return v;
  }
  const boxStyle = (b) => `left:${b[0]}%;top:${b[1]}%;width:${b[2]}%;height:${b[3]}%`;
  const lines = (columns, rows, cls = "") =>
    `<div class="vv-scroll ${cls}"><table><thead><tr>${columns.map((c) => `<th>${h(c)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  function metric(label, value, info, icon, key, tint = "green") {
    const el = key === null ? "div" : "button";
    return `<${el} class="vv-metric ${tint}" ${key === null ? "" : `type="button" data-act="go" data-arg="${h(key)}"`}>
    <span class="vv-stat-icon">${ico(icon)}</span><div><span>${h(label)}</span><strong>${h(value)}</strong>${small(info)}</div>${key === null ? "" : ico("chevron-right")}</${el}>`;
  }
  const rate = (x, y) => (y ? Math.round((x * 1000) / y) / 10 + "%" : "—");
  function metrics(d) {
    const s = d.summary,
      c = d.capabilities,
      tab = d.tab;
    const blocks = [];
    if (tab === "usage") {
      const u = d.usage;
      blocks.push(
        metric("今日预估用量", money(u.daily), `日限额 ${money(u.limits.daily)}`, "wallet", null),
        metric(
          "本月预估用量",
          money(u.monthly),
          `月限额 ${money(u.limits.monthly)}`,
          "calendar",
          null,
          "blue",
        ),
        metric("今日调用", u.calls, `统计区间内 ${d.rows.length} 次`, "activity", null, "violet"),
        metric("待核对金额", money(u.unknown), `分析中预占 ${money(u.held)}`, "timer", null, "amber"),
      );
    } else if (!s || tab === "accuracy") {
      return "";
    } else if (STAFF_VIEWS.includes(tab)) {
      blocks.push(
        metric("已有入岗记录", s.seen, `核验范围 ${s.staff} 人次`, "user-check", "staff"),
        metric("进出齐全", s.complete, "含候选，待人工核实", "check-check", "month", "blue"),
        metric("通行记录", s.entries, "含待识别与重复记录", "arrow-right-left", "events", "violet"),
        metric("待核实", s.staff_pending, "考勤与通行异常", "clock", "staff-issues", "amber"),
      );
    } else if (MEAL_VIEWS.includes(tab) || !c.staff) {
      blocks.push(
        metric("班级餐次", s.meals, `涉及 ${s.classes} 个班级`, "utensils", "meals"),
        metric("教师已报", s.reported, `已取得视觉人数 ${s.checked} 项`, "clipboard-list", "classes", "blue"),
        metric(
          "反馈一致率",
          rate(s.matched, s.matched + s.different),
          `可比较 ${s.matched + s.different} 项`,
          "target",
          "accuracy",
          "violet",
        ),
        metric("人数差异", s.different, `就餐待核实 ${s.meals_pending} 项`, "users", "gaps", "amber"),
      );
    } else {
      blocks.push(metric("入岗记录", s.seen, `进出齐全 ${s.complete} 人次`, "user-check", "staff"));
      if (c.meals)
        blocks.push(metric("班级就餐", s.meals, `教师已报 ${s.reported} 项`, "utensils", "meals", "blue"));
      blocks.push(
        metric(
          "待人工核实",
          s.pending,
          `考勤与通行 ${s.staff_pending} 项${c.meals ? ` · 就餐 ${s.meals_pending} 项` : ""}`,
          "list-checks",
          "pending",
          "amber",
        ),
        metric("人工已核实", s.reviewed, "仅含当前有效结论", "clipboard-check", "history", "violet"),
      );
    }
    return `<div class="vv-metrics">${blocks.join("")}</div>`;
  }

  const col = (header, key, render = null) => ({
    header,
    read: typeof key === "function" ? key : (r) => r[key],
    render,
  });
  function columns(tab, dates = false) {
    const date = col("日期", "day"),
      name = col("教职工", "label", (r) => `<b>${h(r.label)}</b>${small(r.duty || r.employee)}`),
      group = col("班级", "label", (r) => `<b>${h(r.label)}</b>`),
      slot = col("餐次", "meal"),
      status = col(
        "核验状态",
        "status",
        (r) =>
          tag(r.status) +
          (r.action && r.action !== "重新核实" && r.action !== "提交说明" ? small(resultText(r)) : ""),
      ),
      gap = col("差异", "difference", (r) =>
        r.difference ? tag(change(r.difference), "amber") : h(num(r.difference)),
      ),
      who = col(
        "核验对象",
        "label",
        (r) => `<b>${h(r.label)}</b>${small([r.meal || r.direction, r.day].filter(Boolean).join(" · "))}`,
      ),
      verified = col("已核实", "verified"),
      problems = col("待核实", "issues"),
      rateCol = col(
        "反馈一致率",
        (r) => (r.rate == null ? null : r.rate + "%"),
        (r) => (r.rate == null ? "—" : `<b>${r.rate}%</b>${bar(r.rate, 100)}`),
      ),
      metricCol = (label, key) => col(label, key, (r) => `<b>${h(num(r[key]))}</b>`);
    if (tab === "staff" || tab === "month" || tab === "staff-stats") {
      if (tab === "staff")
        return [
          ...(dates ? [date] : []),
          name,
          col(
            "班次",
            (r) => [r.shift, r.window?.map((x) => tm(x)).join(" – ")].filter(Boolean).join(" "),
            (r) => h(r.shift) + (r.window ? small(r.window.map((x) => tm(x)).join(" – ")) : ""),
          ),
          col("首次入岗", "arrival", (r) => h(tm(r.arrival))),
          col(
            "最后离岗",
            "departure",
            (r) => h(tm(r.departure)) + (r.departure && dt(r.departure) !== r.day ? small("次日") : ""),
          ),
          col("有效通行", "marks"),
          status,
        ];
      return [
        tab === "month" ? name : date,
        col("排班人次", "scheduled"),
        col("已见到岗", "seen"),
        col("进出齐全", "complete"),
        verified,
        col("核实正常", "normal"),
        col("核实请假", "leave"),
        col("核实异常", "attention"),
        problems,
      ];
    }
    if (tab === "events" || MEDIA.includes(tab))
      return [
        col("采样时间", "captured", (r) => h(tm(r.captured, true))),
        col("教职工", "label"),
        col("通道", "direction"),
        col("点位", "camera"),
        col("质量", "quality"),
        col("匹配评分", "score"),
        col(
          "留存影像",
          (r) => (r.media?.video ? "照片及视频" : r.media?.photo ? "照片" : "—"),
          (r) => mediaButtons(r) || "—",
        ),
        status,
      ];
    if (tab === "meals" || tab === "gaps")
      return [
        ...(tab === "gaps" || dates ? [date] : []),
        group,
        slot,
        col("预计", "expected"),
        metricCol("教师反馈", "reported"),
        metricCol("视觉人数", "detected"),
        gap,
        col("有效 / 采样", (r) => r.valid + " / " + r.shots),
        status,
      ];
    if (["classes", "slots", "meal-stats"].includes(tab))
      return [
        ...(tab === "meal-stats" ? [] : [date]),
        tab === "slots" ? col("餐次", "label") : group,
        col(tab === "slots" ? "班级数" : "班级餐次", "total"),
        col("教师已报", "reports"),
        col("可比项", "compared"),
        rateCol,
        col("反馈人次", "reported"),
        col("视觉人次", "detected"),
        col("核对人次", "accepted"),
        ...(tab === "slots" ? [col("全食堂计划", "plan"), col("日结实报", "actual")] : []),
        problems,
      ];
    if (tab === "history")
      return [
        col("办理时间", "at", (r) => h(tm(r.at, true))),
        who,
        col("类型", "scene"),
        col("办理方式", "action", (r) => tag(r.action, "blue")),
        col("处理结论", resultText),
        col("核实说明", "note", (r) => `<span class="vv-cut" title="${h(r.note)}">${h(r.note)}</span>`),
        col("经办人", "actor"),
      ];
    if (tab === "usage")
      return [
        col("调用时间", "captured", (r) => h(tm(r.captured, true))),
        col("场景", (r) => [r.scene, r.kind].filter(Boolean).join(" · ")),
        col(
          "结果",
          "state",
          (r) =>
            tag(r.state) +
            (r.expected != null ? small(`期望 ${r.expected} · 返回 ${num(r.observed)}`) : "") +
            (r.note ? small(r.note) : ""),
        ),
        col("输入", "tokens_in"),
        col("缓存命中", "cached"),
        col("输出", "tokens_out"),
        col("耗时 (秒)", (r) => (r.elapsed / 1000).toFixed(2)),
        col("估算费用", "fee", (r) => h(money(r.fee))),
        col("计量状态", "accounted", (r) => tag(r.accounted)),
        col("请求编号", "name"),
      ];
    if (tab === "accuracy")
      return [
        col("指标", "label"),
        col("总记录", "total"),
        col("可核对", "samples"),
        col("符合", "correct"),
        col("一致率", (r) => (r.rate == null ? "" : r.rate + "%")),
        col("统计口径", "description"),
      ];
    return [
      ...(dates ? [date] : []),
      col("类型", "scene", (r) => tag(labelScene(r.scene), r.scene === MEAL ? "blue" : "green")),
      who,
      col("核对依据", summaryText),
      status,
    ];
  }
  function summaryText(row) {
    if (row.scene === MEAL) return `反馈 ${num(row.reported)} · 视觉 ${num(row.detected)}`;
    return row.scene === PASS
      ? tm(row.captured) + " · " + row.camera
      : tm(row.arrival) + " – " + tm(row.departure);
  }
  function table(d, rows, q) {
    const tab = d.tab,
      cols = columns(tab, detailedPeriod(d));
    const offset = (q.page || 0) * q.size;
    const shown = rows.slice(offset, offset + q.size);
    const heading = cols.map((c) => c.header);
    const action = (r, i) => {
      if (tab === "usage")
        return r.accounted === "待核对" ? btn("reconcile", "核对", r.name, "vv-link") : "—";
      if (r.kind) return btn("drill", "查看明细", offset + i, "vv-link");
      return btn("detail", r.issue ? "去核实" : "查看", r.id, "vv-link", "chevron-right");
    };
    if (!shown.length) {
      const empty = d.rows.length
        ? "没有符合条件的记录"
        : {
            staff: "本日暂无考勤核验",
            events: "暂无到离岗记录",
            photos: "所选日期没有留存照片",
            videos: "所选日期没有可回放的短视频",
            exceptions: "所选日期没有留存的异常影像",
            meals: "本日暂无就餐核验",
            history: "尚无处理记录",
            usage: "这段时间没有调用记录",
            pending: "没有待核实的事项",
            "staff-issues": "暂无待核实考勤",
            gaps: "暂无差异或未决事项",
          }[tab] || "这段时间暂无记录";
      const msg = d.rows.length
        ? "请调整搜索关键字或筛选条件。"
        : tab === "usage"
          ? "可先用合成图形验证接口。"
          : MEDIA.includes(tab)
            ? "仅展示有效期内的授权影像。历史记录不能补录，未匹配画面不会留存。"
            : STAFF_VIEWS.includes(tab)
              ? "仅统计已授权人员和已有通行记录，未排班不会判为缺勤。"
              : MEAL_VIEWS.includes(tab)
                ? "提交班级进餐反馈或进入已配置的核验时段后，这里会显示记录。"
                : "可切换日期查看其他记录。";
      return blank(
        empty,
        msg,
        d.rows.length ? "search" : "circle-check",
        d.rows.length ? btn("reset", "清空筛选") : "",
      );
    }
    const body = shown.map((row, i) => [
      ...cols.map((c) => (c.render ? c.render(row) : h(num(c.read(row))))),
      action(row, i),
    ]);
    const pages = Math.ceil(rows.length / q.size);
    return (
      lines([...heading, "操作"], body, "vv-grid") +
      `<footer class="vv-pages">共 ${rows.length} 条 <div>${select(
        "size",
        [10, 20, 50, 100].map((n) => [n, `每页 ${n} 条`]),
        q.size,
        "每页条数",
      )}${btn("prev", "上一页", "", "vv-icon", "chevron-left", offset === 0)}<b>${q.page + 1} / ${pages}</b>${btn("next", "下一页", "", "vv-icon", "chevron-right", q.page + 1 >= pages)}</div></footer>`
    );
  }

  function filters(d, q) {
    const choices = (key, label) => [["", label], ...new Set(d.rows.map((r) => r[key]).filter(Boolean))];
    const batches = Array.from(new Map(d.rows.filter((r) => r.batch).map((r) => [r.batch, r.label])));
    const staff = Array.from(new Map(d.rows.filter((r) => r.employee).map((r) => [r.employee, r.label])));
    const f = [
      `<label class="vv-search">${ico("search")}${input("search", q.search || "", "search", 'placeholder="搜索名称、状态或记录" aria-label="搜索记录"')}</label>`,
    ];
    if (choices("scene").length > 2)
      f.push(select("scope", choices("scene", "全部类型"), q.scope, "核验类型"));
    if (batches.length) f.push(select("batch", [["", "全部班级"], ...batches], q.batch, "班级"));
    if (d.rows.some((r) => r.meal)) f.push(select("meal", [["", "全部餐次"], ...SLOTS], q.meal, "餐次"));
    if (q.employee && staff.length)
      f.push(select("employee", [["", "全部员工"], ...staff], q.employee, "员工"));
    if (q.day) f.push(tag(q.day, "blue"));
    const statKey = d.tab === "usage" ? "accounted" : d.tab === "history" ? "action" : "status";
    if (d.rows.some((r) => r[statKey]))
      f.push(select("status", choices(statKey, "全部状态"), q.status, "筛选状态"));
    f.push(btn("reset", "重置", "", "vv-link", "rotate-ccw"));
    return `<div class="vv-filters">${f.join("")}</div>`;
  }
  function accuracy(d) {
    return `<div class="vv-split">${d.rows.map((r) => panel(r.label, `<div class="vv-rate"><b>${h(r.rate == null ? "—" : r.rate + "%")}</b><span>${r.samples ? "符合 " + r.correct + " / " + r.samples + " 项" : "暂无可比样本"}</span></div>${bar(r.correct, r.samples)}<p>${h(r.description)}</p>`, tag(`共 ${r.total} 条`))).join("")}</div>${hint("仅统计当前有效且可比较的样本。已核实的异常往往偏多，不能据此推断全部人员的识别准确率。")}`;
  }
  function dashboard(d) {
    const c = d.capabilities,
      b = d.health;
    const quick = (key, label, sub, icon) =>
      `<button class="vv-launch" data-act="go" data-arg="${key}">${ico(icon)}<div><b>${h(label)}</b>${small(sub)}</div>${ico("chevron-right")}</button>`;
    const setup = c.manage
      ? panel(
          "接入状态",
          `<div class="vv-steps">
   ${quick("usage", "DeepSeek 服务", b.provider ? "已配置 · 合成验证" : "请配置 Flow 服务", "sparkles")}
   ${quick("cameras", "采集点位", `可用 ${b.points} · 关联 ${b.linked} · 在线 ${b.online}`, "camera")}
   ${quick("rules", "教职工授权", `${b.people} 名在职 · ${b.authorized} 人有效授权`, "user-check")}
   ${quick("privacy", "核验授权", b.expiry ? `有效期至 ${b.expiry}` : "开启前需审批与授权", "shield-check")}</div>`,
          tag(b.meals || b.staff ? "已启用" : "未启用"),
          "",
          "vv-setup",
        )
      : "";
    const status = (on) => tag(on ? "策略启用" : "采集未启用", on ? "green" : "");
    const barRow = (i) =>
      `<div class="vv-slot"><b>${h(i.label)}</b><div>${bar(i.reports, i.total)}${small(`已报 ${i.reports}/${i.total} 班 · 视觉可比 ${i.compared} 班`)}</div>${i.issues ? tag(i.issues + " 待核", "amber") : tag(i.compared ? i.matched + " 一致" : "待采样")}</div>`;
    const slots = c.meals
      ? panel(
          "各餐核验",
          d.meals.length
            ? d.meals.map(barRow).join("")
            : blank("本日还没有班级餐次", "等待本班进餐反馈或采样记录。", "utensils"),
          go("slots", "按餐次查看"),
          "",
          "vv-slots",
        )
      : "";
    const queue = d.rows.length ? d.rows.slice(0, 5) : d.latest;
    const records = queue.length
      ? lines(
          ["项目", "核验对象", "数据", "状态", ""],
          queue.map((r) => [
            tag(labelScene(r.scene), r.scene === MEAL ? "blue" : "green"),
            `<b>${h(r.label)}</b>${small(r.meal || r.direction || r.shift)}`,
            h(summaryText(r)),
            tag(r.status),
            btn("detail", r.issue ? "核实" : "查看", r.id, "vv-link", "chevron-right"),
          ]),
        )
      : blank(
          "本日暂无核验记录",
          d.recent ? "可回看上一次有记录的日期。" : "可切换日期，查看其他核验记录。",
          "calendar-days",
          d.recent ? btn("recent", "查看最近记录 · " + d.recent.slice(5), d.recent, "", "calendar-days") : "",
        );
    const right = setup + slots;
    const jump = [
      c.staff ? quick("events", "到离岗记录", "查看匹配情况", "arrow-right-left") : "",
      c.meals ? quick("classes", "班级核验明细", "按班级对照餐次", "school") : "",
      quick("history", "处理记录", "追溯每次调整", "history"),
    ].join("");
    return `<div class="vv-overview"><div>${c.staff ? `<span>教职工考勤 ${status(b.staff)}</span>` : ""}${c.meals ? `<span>班级就餐 ${status(b.meals)}</span>` : ""}</div>${c.manage ? go(!b.linked ? "cameras" : "privacy", !b.linked ? "关联摄像头" : "管理授权", "vv-primary", !b.linked ? "camera" : "shield-check") : ""}</div>${metrics(d)}
 <div class="vv-board ${right ? "" : "vv-one"}"><div class="vv-stack">${panel(d.rows.length ? "待人工核实" : "核验记录", records, d.rows.length ? go("pending", "查看全部") : go(c.meals ? "meals" : "staff", "查看明细"), d.rows.length ? `共 ${d.rows.length} 项，核实后保留处理记录` : "当前没有待核实事项", "vv-records")}
  <div class="vv-jump">${jump}</div>${hint("仅供核实。结果不会自动写入人事考勤、薪酬、供餐日结或账务。")}</div>${right ? `<div class="vv-stack">${right}</div>` : ""}</div>`;
  }

  function controls(d, today) {
    const t = d.tab;
    const site = select(
      "site",
      d.sites.map((s) => [s.id, s.label.includes(s.company) ? s.label : s.company + " · " + s.label]),
      d.site,
      "选择学校和食堂",
    );
    const attr = `required min="${day(today, -365)}" max="${today}"`;
    const entry = (n, v, l) => input(n, v, "date", `${attr} aria-label="${l}"`);
    const dates =
      SETTINGS.includes(t) || (d.terminal && t !== "captures")
        ? ""
        : t === "month"
          ? input(
              "month",
              d.first.slice(0, 7),
              "month",
              `aria-label="考勤月份" required max="${today.slice(0, 7)}"`,
            )
          : showPeriod(d)
            ? `${entry("first", d.first, "开始日期")}<span>至</span>${entry("last", d.last, "结束日期")}${btn("dates", "查询")}${detailedPeriod(d) ? btn("today", "今天") : ""}`
            : `${btn("day", "前一天", -1, "vv-icon", "chevron-left", d.first <= day(today, -365))}${entry("first", d.first, "核验日期")}${btn("day", "后一天", 1, "vv-icon", "chevron-right", d.first >= today)}${btn("today", "今天", "", "", "", d.first === today)}`;
    const preview =
      [...MEDIA, "events"].includes(t) && d.capabilities.manage && d.rows?.some((r) => r.media)
        ? btn("thumbs", "本页缩略图", "", "", "image")
        : "";
    const exportBtn =
      t && !d.terminal && !SETTINGS.includes(t) && d.capabilities.manage
        ? btn("export", "导出", "", "", "download", !d.rows?.length)
        : "";
    return `<header class="vv-top"><div class="vv-inline"><h2>${h(TITLE[t])}</h2>${site}</div><div class="vv-inline">${dates}${preview}${exportBtn}${btn("refresh", "刷新", "", "vv-icon", "refresh-cw")}</div></header>`;
  }
  function terminals(d) {
    const { devices, records, patrol, more } = d.terminal;
    const register = btn("phone-register", "登记终端", "", "vv-primary", "plus");
    const count = devices.filter((v) => v.online).length;
    if (d.tab === "phone") {
      const links = [
        ["code", "扫码考勤", "动态码或手动核对，不使用人脸", "qr-code"],
        ["fixed", "视频考勤", "授权名单比对，单人入镜", "scan-face"],
        ["meal", "人数核验", "空场标定，仅发送黑白轮廓", "users"],
      ];
      if (patrol) links.push(["patrol", "现场巡检", "使用本校巡检策略与时段", "shield-check"]);
      return (
        panel(
          "选择采集方式",
          `<div class="vv-checklist">${links.map(([mode, title, desc, icon]) => `<a class="vv-launch" href="/mobile_terminal?${h(new URLSearchParams({ site: d.site, company: d.co, mode }))}" target="_blank" rel="noopener">${ico(icon)}<div><b>${title}</b>${small(desc)}</div>${ico("arrow-up-right")}</a>`).join("")}</div>`,
          register,
          "在手机浏览器登录后，从移动工作台打开。每台终端同一时间只能运行一种模式。",
        ) +
        panel(
          "使用前准备",
          hint(
            "扫码只需登记终端。视频考勤请使用教职工专用区域，逐人确认同意。人数核验请固定机位并先拍空场。巡检需在智能巡检中心授权。",
          ) +
            `<div class="vv-inline">${go("devices", "终端设备 · " + devices.length)}${go("online", "当前在线 · " + count)}${go("cameras")}${go("zones")}${go("privacy")}${go("captures")}</div>`,
        ) +
        panel(
          "核实结果",
          hint(
            "签到申请与视频候选均需人工核实，不自动写入正式考勤。手机离开前台即暂停，网络中断时请改用人工登记。",
          ),
          go("pending", "待人工核实"),
        )
      );
    }
    if (d.tab === "captures") {
      return panel(
        "采集记录",
        records.length
          ? lines(
              ["采集时间", "来源", "用途", "方向", "采集结果"],
              records.map((v) => [
                h(tm(v.at, true)),
                h(v.device),
                h(v.mode),
                h(v.direction || "—"),
                tag(v.state),
              ]),
            )
          : blank("本期没有手机采集记录", "选择日期或检查终端运行状态"),
        go("events", "到离岗核实"),
        (more ? "仅展示最近 100 条。" : "") + "此处展示接收时的状态，最终结果请查看对应核验或巡检记录。",
      );
    }
    return (
      panel(
        d.tab === "online" ? "在线 " + count + " / " + devices.length : "已登记 " + devices.length + " 台",
        devices.length
          ? lines(
              ["终端名称", "状态", "最近模式", "最近心跳", "操作"],
              devices.map((v) => [
                h(v.label),
                tag(v.disabled ? "已停用" : v.online ? "在线" : "离线"),
                h([v.mode, v.direction].filter(Boolean).join(" · ") || "—"),
                h(tm(v.last, true)),
                (v.online ? btn("phone-stop", "中止采集", v.id, "vv-link") : "") +
                  btn(
                    v.disabled ? "phone-enable" : "phone-disable",
                    v.disabled ? "启用" : "停用",
                    v.id,
                    "vv-link",
                  ),
              ]),
            )
          : blank("尚未登记手机", "点击登记终端，填写名称和使用区域。无需采购外接摄像头。", "smartphone"),
        register,
        "每 20 秒更新心跳，超过 75 秒未收到心跳则离线。",
      ) +
      panel(
        "关联手机点位",
        hint("登记时会同时建立同名点位。开启视频前请选择用途、设置区域及遮挡。扫码考勤无需此步骤。"),
        go("cameras", "配置点位"),
      )
    );
  }
  const mediaNames = { off: "仅结果", photo: "照片", video: "照片和 3 秒视频" };
  const mediaButtons = (row) =>
    row.media?.photo
      ? btn("show-photo", "照片", row.id, "vv-link", "image") +
        (row.media.video ? btn("show-video", "回放", row.id, "vv-link", "play") : "")
      : "";
  function player(row) {
    return `<section class="vv-player">${head("现场影像", mediaButtons(row))}
      <div data-preview>${small("打开后仅在本页短时显示，访问将记录在操作日志。")}</div>
      ${small("照片到期 " + row.media.photo + (row.media.video ? " · 视频到期 " + row.media.video : ""))}
      </section>`;
  }
  function modeText(p) {
    return (
      mediaNames[p.mode] +
      (p.mode !== "off" ? " " + p.photo + " 天" : "") +
      (p.mode === "video" ? " / 视频 " + p.video + " 天" : "") +
      (p.automatic ? " · 连续" : " · 逐次")
    );
  }
  function storage(d) {
    const s = d.storage;
    if (!s) return "";
    const cfg = s.policy;
    const reason =
      !s.supported && cfg.mode === "video"
        ? "视频编码组件不可用"
        : s.ready.missing
          ? "有 " + s.ready.missing + " 人未覆盖当前设置"
          : !s.people.length
            ? "无有效的在职授权人员"
            : "";
    const list = s.people.map((p) => [
      h(p.label) + small(p.id),
      h(p.until),
      p.extra
        ? tag(modeText(p.extra), p.extra.until >= dt(d.now) ? "green" : "amber") +
          small("至 " + p.extra.until + " · " + p.extra.proof)
        : tag("未登记"),
      p.extra
        ? btn("remove-media", "撤回", p.id, "vv-link vv-danger")
        : btn("grant-media", "登记单独授权", p.id, "vv-link", "shield-check"),
    ]);
    return (
      panel(
        "手机考勤影像",
        info([
          ["本食堂设置", modeText(cfg)],
          ["当前可用", modeText(s.ready)],
          ["留存数量", s.stats.photo + " 张照片 · " + s.stats.video + " 段视频"],
          ["影像大小", (s.size / 1048576).toFixed(2) + " MB"],
        ]) +
          hint(
            reason
              ? reason + "，暂按逐次确认、仅结果运行。"
              : "仅保存清晰匹配且未重复的现场影像。到期自动清理。参考照不入库。",
            reason ? "amber" : "",
          ),
        btn("retention", "设置留存方式", "", "vv-primary", "settings", !s.revision),
        cfg.proof ? "园方备案 " + cfg.proof : "默认关闭 · 按食堂设置",
      ) +
      panel(
        "教职工单独授权",
        list.length
          ? lines(["人员", "比对授权至", "新增授权范围", "操作"], list)
          : blank("先登记教职工比对授权", "比对授权与影像留存分开管理。", "shield-check", go("rules")),
        go("rules", "考勤规则"),
        "先配置园方策略，再按实际同意范围逐人登记。全员满足后可在手机选择开启。",
      )
    );
  }
  function retentionForm(s, person, today) {
    const cfg = s.policy;
    return drawer(
      person ? "登记单独授权" : "手机考勤影像设置",
      hint(
        person
          ? "仅填写已核实的授权。撤回后将同时清除本人的留存影像。"
          : "关闭会清除已存影像，缩短期限将立即清理过期内容。延长设置不会延长旧记录。",
        "amber",
      ) +
        field("保存方式", select("mode", Object.entries(mediaNames), cfg.mode, "保存方式")) +
        fields(
          field("照片保留天数", integer("photo", cfg.photo, 1, 7), false, "1–7 天") +
            field("视频保留天数", integer("video", cfg.video, 1, 3), false, "1–3 天，不能超过照片"),
        ) +
        check("automatic", "允许专人值守连续采集，倒计时后自动发送", cfg.automatic) +
        field(
          person ? "本人单独授权编号" : "影响评估与园方备案编号",
          input("proof", "", "text", 'maxlength="80" placeholder="启用时必填，只填内部编号"'),
        ) +
        (person
          ? field("有效期至", input("until", "", "date", `required min="${today}" max="${h(person.until)}"`))
          : "") +
        check(
          "confirm",
          person
            ? "已核实本人对上述采集、传输、留存期限与查看范围的单独同意，已告知撤回方式。"
            : "已完成必要性评估和园方审批，限定教职工专用通道，现场有人值守并提供扫码替代。",
        ) +
        hint("仅结果且关闭连续模式时，无需新增授权。短视频只用于本园核实，不发送至模型。"),
      submit(person ? "确认登记" : "核对并保存"),
      "media-settings",
      person?.label || "校内访问 · 加密保存",
    );
  }
  function body(d, q) {
    if (d.tab === "storage") return storage(d);
    if (MEDIA.includes(d.tab)) {
      const description =
        d.tab === "exceptions"
          ? "只列出有影像的通行异常、排除记录及考勤异常。未匹配的画面不留存。"
          : "按需查看，访问与下载均留痕。到期或撤回授权后不可回放。";
      return panel(
        TITLE[d.tab] + " · " + d.rows.length,
        filters(d, q) + "<div data-table></div>",
        go("storage", "影像存储管理", "", "settings"),
        description,
      );
    }
    if (d.terminal) return terminals(d);
    if (d.settings) return settings(d, q);
    if (!d.tab) return dashboard(d);
    if (d.tab === "accuracy") return accuracy(d);
    const labels = {
      staff: "按排班日归集。通行候选需人工核实，不直接记入人事考勤。",
      month: "统计当月截至所选日期的核验情况。核实异常含迟到、早退和未在岗。",
      "staff-stats": "按排班日统计，进出齐全仅表示存在双向记录。",
      events: "同一人员在间隔内重复通过同向点位仅计一次。评分为模型自报，不等于概率。",
      meals: "预计为在册减去已审批整日请假人数。差异 = 视觉人数 − 教师反馈。缺少样本显示“—”。",
      classes: "按班级和日期汇总。核对人次使用人工核实或双方一致的数据，任一餐次不完整则不合计。",
      slots: "只汇总可见班级。食堂日结单独展示，班级数据不自动覆盖日结。",
      "meal-stats": "按班级汇总所选期间。反馈一致率只统计有双方数据的餐次。",
      gaps: "包含缺报、采样不足、待复核与人数不一致的餐次，已核实的差异保留用于追溯。",
      history: "保留每次核实和调整。查看可追溯当前依据与历史处理结果。",
      pending: "按核验日列出尚未解决的事项。复核通过后保留该次处理记录。",
      usage: "按 DeepSeek 返回用量及配置的费率估算，含合成验证。超时保留预占，实际金额以服务商账单为准。",
    };
    const trial =
      d.tab === "usage"
        ? `<div class="vv-overview"><div><b>${h(d.usage.model)}</b>${tag(d.usage.provider ? "已配置" : "未配置", d.usage.provider ? "green" : "amber")}<span>仅发送合成图形，验证结果与真实业务隔离</span></div><div>${btn("trial", "验证编号匹配", STAFF, "", "scan", !d.usage.provider)}${btn("trial", "验证轮廓计数", MEAL, "vv-primary", "scan-eye", !d.usage.provider)}</div></div>`
        : "";
    return (
      metrics(d) +
      trial +
      `<section class="vv-card vv-list">${filters(d, q)}<p class="vv-tip">${h(labels[d.tab])}</p><div data-table></div></section>`
    );
  }
  const openForm = (name, html, button = "保存设置", footer = "") =>
    `<form data-form="${name}" class="vv-form">${html}<div class="vv-save">${footer}${submit(button)}</div></form>`;
  const fields = (html) => `<div class="vv-fields">${html}</div>`;
  const weekdays = (name, values) =>
    `<div class="vv-days">${[..."一二三四五六日"].map((s, i) => check(name, "周" + s, values.includes(i + 1), i + 1)).join("")}</div>`;
  const timeField = (name, n) => input(name, n, "time", "required");
  function staffRules(s, d) {
    const f = s.cfg;
    const shifts = fields(
      field("上下班宽限（分钟）", integer("grace", f.grace, 0, 60)) +
        field("同向去重（秒）", integer("debounce", f.debounce, 15, 600)) +
        field("候选最低评分", integer("min_score", f.min_score, 75, 100)) +
        field("默认上班", timeField("start", f.start)) +
        field("默认下班", timeField("end", f.end)) +
        check("fallback", "没有排班时使用默认班次", f.fallback),
    );
    const choice = hint("优先使用员工排班和默认班次。跨夜离岗按前一天归集，重叠班次和半天假需人工核实。");
    const form = openForm("rules", choice + shifts + head("默认工作日") + weekdays("weekdays", f.weekdays));
    const rows = s.people.map((p) => {
      const grant = f.roster[p.id];
      return [
        `<b>${h(p.label)}</b>${small(p.duty || p.id)}`,
        h(p.assigned ? "今日有排班" : p.shift || (f.fallback ? "核验默认班" : "未设置")),
        grant ? tag(grant.until >= dt(d.now) ? "已授权" : "已过期") + small(grant.until) : tag("未授权"),
        grant
          ? btn("grant-info", "查看", p.id, "vv-link") + btn("withdraw", "撤回", p.id, "vv-danger vv-link")
          : btn("grant", "登记授权", p.id, "vv-link"),
      ];
    });
    for (const id of Object.keys(f.roster))
      if (!s.people.some((p) => p.id === id))
        rows.push(["已非在职", "—", tag("待清理"), btn("withdraw", "撤回", id, "vv-danger vv-link")]);
    const roster = rows.length
      ? lines(["在职员工", "班次来源", "授权状态", "操作"], rows)
      : blank("暂无在职人员", "请先维护本校员工档案。", "users");
    return `<div class="vv-split">${panel("考勤判断", form)}${panel("人员授权", roster, tag(Object.keys(f.roster).length + " 人登记"), "仅限自愿参与的教职工。登记或变更须重新确认开启。", "vv-roster")}</div>`;
  }
  function mealtimes(s) {
    const f = s.cfg;
    const list = lines(
      ["餐次", "起始时间", "时长（分钟）"],
      SLOTS.map((slot, i) => {
        const a = f.times[slot];
        return [
          check("meal" + i, slot, a.enabled),
          timeField("time" + i, a.start),
          integer("length" + i, a.duration, 2, 120),
        ];
      }),
    );
    const rules = fields(
      field("最少有效样本", integer("samples", f.samples, 2, 6)) +
        field("采集间隔（分钟）", integer("interval", f.interval, 1, 30)) +
        field("允许波动（人）", integer("spread", f.spread, 0, 5)),
    );
    return openForm(
      "schedule",
      `<div class="vv-split">${panel("核验时段", list, "", "同一食堂的餐次不可重叠，站点时间为准。")}
   ${panel("采样与比对", rules + head("供餐日") + weekdays("service_days", f.service_days) + hint("每个点位在本餐独立取样，须有过半相同且波动合规的有效计数。多镜头结果冲突时转人工处理，不叠加人数。"))}</div>`,
    );
  }
  function readiness(s, d) {
    const cfg = s.cfg,
      today = dt(d.now);
    const selected = s.cameras.filter((p) => cfg.cameras[p.id]?.enabled);
    const gate = selected.filter((p) => cfg.cameras[p.id].scene === STAFF);
    const meals = selected.filter((p) => cfg.cameras[p.id].scene === MEAL);
    const shifts = s.people.filter((p) => p.shift || p.assigned).length;
    const grants = s.people.filter((p) => cfg.roster[p.id]?.until >= today).length;
    const missing = selected.filter((p) => !p.paired).length;
    const directions = new Set(gate.map((p) => cfg.cameras[p.id].direction));
    const row = (key, icon, title, value, good) =>
      `<button type="button" class="vv-launch" data-act="go" data-arg="${key}">${ico(icon)}<div><b>${h(title)}</b>${small(value)}</div>${tag(good ? "已配置" : "待检查", good ? "green" : "amber")}</button>`;
    const enabled = SLOTS.filter((slot) => cfg.times[slot].enabled);
    return panel(
      "启用前检查",
      `<div class="vv-checklist">${
        row(
          "usage",
          "sparkles",
          "DeepSeek 服务",
          s.ready ? "可用合成图形验证" : "请检查 Flow 配置",
          s.ready,
        ) +
        row(
          "cameras",
          "camera",
          "采集设备",
          !selected.length
            ? "先登记并关联点位"
            : missing
              ? `${missing} 个点位缺少采集账号绑定`
              : `已绑定 ${selected.length} 个点位，在线状态见详情`,
          selected.length && !missing,
        ) +
        row(
          "rules",
          "user-check",
          "员工授权与班次",
          `授权 ${grants}/${s.people.length} 人 · ${cfg.fallback ? "允许核验默认班" : "排班或默认班 " + shifts + " 人"}`,
          grants &&
            s.people
              .filter((p) => cfg.roster[p.id]?.until >= today)
              .every((p) => p.assigned || p.shift || cfg.fallback),
        ) +
        row(
          "cameras",
          "arrow-right-left",
          "教职工通道",
          directions.size
            ? `已关联${[...directions].join("、")}${directions.size < 2 ? "，缺少另一方向" : ""}`
            : "入岗、离岗分别关联",
          directions.size === 2,
        ) +
        row(
          "schedule",
          "utensils",
          "就餐时段",
          enabled.length ? enabled.join("、") : "请选择核验餐次",
          enabled.length,
        ) +
        row(
          "cameras",
          "school",
          "班级就餐点位",
          meals.length
            ? `已关联 ${new Set(meals.map((p) => cfg.cameras[p.id].batch)).size} 个班级`
            : "选择点位并指定班级",
          meals.length,
        )
      }</div>`,
      go("zones", "检查遮挡区域"),
      "按需启用。只核对就餐人数时，可跳过员工授权和通道设置。",
    );
  }
  function privacy(s, d) {
    const f = s.cfg;
    const lock = panel(
      "处理授权",
      `<div class="vv-options">
   ${check("staff", "开启教职工专用通道的候选匹配", f.staff)}${small("仅限授权人员经过的独立通道。非参与人员应可绕行。采样与参考照需经网络传至 DeepSeek，参考照仅作比对，手机现场影像按单独授权留存。")}
   ${check("meal", "开启就餐区轮廓计数", f.meal)}${small("使用手机或网关生成的单色前景图，与教师反馈比对。禁止采集或识别幼儿身份。")}
   </div>${hint("仅限核验试运行。请先完成影响评估、告知与单独授权，提供撤回和非人脸替代方式。")}`,
      f.staff || f.meal ? btn("disable", "暂停全部", "", "vv-danger", "pause") : tag("采集未启用"),
      s.approval.until ? `备案 ${s.approval.proof} · 有效至 ${s.approval.until}` : "授权默认关闭",
    );
    const limits = panel(
      "预算与保留",
      fields(
        field("日预算（元）", integer("daily", f.daily, 1, 1000)) +
          field("月预算（元）", integer("monthly", f.monthly, 1, 30000)) +
          field("轮廓图保留（天）", integer("keep", f.keep, 0, 7), false, "0 表示不保留。") +
          field("核验记录保留（天）", integer("records", f.records, 7, 365), false, "包含人工核实记录。"),
      ) + hint("费用由本食堂独立控制，预计超限将暂停调用。当月账单保留去除人员与班级信息的费用记录。"),
      go("usage", "查看用量"),
    );
    return (
      readiness(s, d) + openForm("privacy", `<div class="vv-split">${lock}${limits}</div>`, "保存并检查授权")
    );
  }

  function cameraRows(s) {
    const plans = s.cfg.cameras;
    const cameras = [
      ...s.cameras,
      ...Object.keys(plans)
        .filter((k) => !s.cameras.some((c) => c.id === k))
        .map((id) => ({ id, health: "失效", label: "不可用点位", missing: true })),
    ];
    const html = cameras.length
      ? lines(
          ["点位 / 采集编号", "区域", "用途", "通道 / 班级", "采集端", "最近采样", "操作"],
          cameras.map((c) => {
            const p = plans[c.id];
            return [
              `<b>${h(c.label)}</b>${small(c.id)}`,
              h(c.zone || "—"),
              p
                ? tag(p.scene, p.enabled ? "green" : "") + small(p.enabled ? "已关联" : "已暂停")
                : tag("未关联"),
              h(p?.direction || s.groups[p?.batch] || "—"),
              (c.phone
                ? tag("手机 · " + c.health)
                : !c.paired && !c.missing
                  ? tag("未绑定账号", "amber")
                  : tag(c.health)) + small(c.heartbeat ? tm(c.heartbeat, true) : ""),
              h(tm(c.last, true)),
              (!c.missing ? btn("bind", p ? "编辑" : "关联", c.id, "vv-link") : "") +
                (p ? btn("unbind", "移除", c.id, "vv-link vv-danger") : ""),
            ];
          }),
        )
      : blank(
          "尚未登记摄像头",
          "登记视频平台通道编号后，可将摄像头关联到一个用途。",
          "camera",
          btn("add-camera", "登记点位", "", "vv-primary", "plus"),
        );
    return (
      panel(
        "本食堂点位",
        html,
        cameras.length ? btn("add-camera", "登记点位", "", "vv-primary", "plus") : "",
        "复用本校已登记的设备。移除关联只解除本中心的配置。",
        "vv-records",
      ) +
      hint(
        "手机请从终端设备管理登记，无需网关。外接摄像头请用采集编号绑定校内网关。视频地址和设备密码留在校内。教职工采样与编号参考照仅在授权后发送至 DeepSeek 比对。",
      ) +
      `<div class="vv-inline">${go("zones", "设置检测区域")}${go("schedule", "设置餐次")}${go("privacy", "管理采集授权")}</div>`
    );
  }
  function boxEditors(plan) {
    return [plan.area, ...plan.masks]
      .map(
        (b, i) => `<div class="vv-box" data-idx="${i}">
    ${btn("paint", i ? "遮挡 " + i : "检测区", i, "vv-line")}
    ${b.map((v, j) => input("v" + i + "_" + j, v, "number", `min="0" max="100" required aria-label="${i ? "遮挡" : "检测"}区域 ${["左", "上", "宽", "高"][j]}"`)).join("")}
    ${i ? btn("drop-mask", "删除", i, "vv-icon", "trash-2") : ""}</div>`,
      )
      .join("");
  }
  function boxMap(plan, active) {
    return [plan.area, ...plan.masks]
      .map(
        (b, i) =>
          `<span class="${i ? "vv-mask" : "vv-area"} ${i === active ? "vv-current" : ""}" style="${boxStyle(b)}">${i || "检测区"}</span>`,
      )
      .join("");
  }
  function zones(s, q) {
    const cameras = s.cameras.filter((c) => s.cfg.cameras[c.id]);
    if (!cameras.length)
      return panel(
        "检测与遮挡",
        blank(
          "暂无已关联点位",
          "先指定教职工专用通道或班级就餐点位。",
          "scan",
          go("cameras", "关联摄像头", "vv-primary"),
        ),
      );
    const selected = cameras.find((c) => c.id === q.camera) || cameras[0];
    const p = s.cfg.cameras[selected.id];
    const picker = select(
      "zoneCamera",
      cameras.map((c) => [c.id, c.label]),
      selected.id,
      "点位",
    );
    const image = `<div class="vv-map" aria-label="百分比检测区域示意图">${boxMap(p, 0)}</div>${small("选中右侧区域后可拖动框选。示意图按画面百分比绘制，不读取摄像头。")}`;
    const list = `<div class="vv-box-header"><b>区域</b><span>左</span><span>上</span><span>宽</span><span>高</span></div><div data-boxes>${boxEditors(p)}</div>`;
    return openForm(
      "zones",
      `<div class="vv-split">${panel(selected.label, image, picker)}${panel("区域坐标（%）", list + hint("仅保留绿色区域。遮挡区始终优先，建议遮住窗外、走廊、屏幕等无关区域。"), btn("new-mask", "添加遮挡", "", "", "plus"))}</div>`,
    );
  }
  function settings(d, q) {
    const s = d.settings;
    switch (d.tab) {
      case "rules":
        return staffRules(s, d);
      case "schedule":
        return mealtimes(s);
      case "privacy":
        return privacy(s, d);
      case "cameras":
        return cameraRows(s);
      case "zones":
        return zones(s, q);
    }
  }
  const drawer = (title, body, actions = "", form = "", sub = "") =>
    `<form data-form="${h(form)}"><header>${head(title, btn("close", "关闭", "", "vv-icon", "x"), sub)}</header><div class="vv-inner">${body}</div><footer><span role="status" class="vv-error"></span>${btn("close", actions ? "取消" : "关闭")}${actions}</footer></form>`;
  const info = (pairs) =>
    `<dl class="vv-info">${pairs.map(([k, v]) => `<div><dt>${h(k)}</dt><dd>${h(num(v))}</dd></div>`).join("")}</dl>`;
  function bindCamera(c, s) {
    const plan = s.cfg.cameras[c.id] || { scene: MEAL, enabled: true };
    return drawer(
      "关联摄像头",
      hint("教职工须使用单向、独立且已告知的专用通道。更改用途会重置检测区域，需重新确认。") +
        field("核验用途", select("scene", [MEAL, STAFF], plan.scene, "用途")) +
        `<div data-plan="${MEAL}">${field("关联班级", select("batch", [["", "选择本校班级"], ...Object.entries(s.groups)], plan.batch, "班级", "required"))}</div>
   <div data-plan="${STAFF}">${fields(field("通道方向", select("direction", ["入岗", "离岗"], plan.direction, "方向"), true) + field("开始时间", timeField("from_time", plan.from_time || "06:00")) + field("结束时间", timeField("to_time", plan.to_time || "21:00")))}
   ${check("exclusive", "已确认是自愿参与人员的独立专用通道，其他人员可绕行", false, 1, "required")}</div>` +
        check("enabled", "参与核验，仍受总开关和授权限制", plan.enabled),
      submit("保存关联"),
      "bind",
      c.label,
    );
  }
  function approve(s, cfg, today) {
    return drawer(
      "确认采集授权",
      info([
        ["教职工通道", cfg.staff ? "开启" : "关闭"],
        ["班级就餐", cfg.meal ? "开启" : "关闭"],
        ["日预算", money(cfg.daily)],
        ["月预算", money(cfg.monthly)],
      ]) +
        field(
          "评估与授权备案编号",
          input(
            "proof",
            s.approval.proof || "",
            "text",
            'required maxlength="80" placeholder="仅填写内部编号"',
          ),
        ) +
        field(
          "有效期至",
          input("until", s.approval.until || "", "date", `required min="${today}" max="${day(today, 365)}"`),
        ) +
        check(
          "approved",
          "已完成影响评估、必要授权与场地告知，核实点位、用途、遮挡及互联网传输范围。",
          false,
          1,
          "required",
        ) +
        (cfg.staff
          ? check(
              "staff",
              "核实专用通道只供自愿参与的授权人员通行，已告知每位参与者云端比对、用途与撤回方式，并提供其他方式。",
              false,
              1,
              "required",
            )
          : "") +
        hint("确认后，已配置的手机或校内网关可在授权时段开始采集，按实际接口调用计费。", "amber"),
      submit("确认授权并保存"),
      "approve",
    );
  }
  function grantForm(p, today) {
    return drawer(
      "登记个人授权",
      hint(
        "请线下核实单独授权。手机启动时临时选择授权照片，外接摄像头使用网关本地照片。本次操作会暂停教职工采集。",
      ) +
        field("授权记录编号", input("proof", "", "text", 'required maxlength="80"')) +
        field("授权有效期", input("until", "", "date", `required min="${today}" max="${day(today, 365)}"`)) +
        check("confirm", "已核实本人单独同意与云端传输授权", false, 1, "required"),
      submit("登记授权"),
      "grant",
      p.label,
    );
  }

  function evidence(row) {
    const history = (row.history || [])
      .map(
        (r) =>
          `<li><div><b>${h(r.action)}</b>${r.value != null ? " · " + h(resultText(r)) : ""}</div>${small(tm(r.at, true) + " · " + r.actor)}<p>${h(r.note)}</p></li>`,
      )
      .join("");
    let details = "",
      extra = "";
    if (row.scene === MEAL) {
      details = info([
        ["预计人数", row.expected],
        ["教师反馈", row.reported],
        ["视觉人数", row.detected],
        ["差异", change(row.difference)],
        ["有效样本", row.valid + " / " + row.shots],
        ["核验窗口", tm(row.start) + " – " + tm(row.end)],
      ]);
      extra =
        (row.feedback || [])
          .map((id) => btn("source", "查看班级进餐反馈", id, "vv-link", "external-link"))
          .join("") + (row.can_request ? btn("resample", "重新采样", "", "", "camera") : "");
      if (row.evidence.length)
        extra +=
          head("采样依据") +
          `<div class="vv-frames">${row.evidence
            .map(
              (f) => `<div>
    ${f.diagram && /^[a-zA-Z0-9+/]+=*$/.test(f.diagram) ? `<img src="data:image/jpeg;base64,${f.diagram}" alt="匿名就餐轮廓图">` : ""}
    <b>${h(f.label)} · ${h(tm(f.at, true).slice(11))}</b>${small((f.quality || "待核实") + " · " + (f.usable ? f.count + " 人" : "无有效计数"))}</div>`,
            )
            .join("")}</div>`;
      else extra += hint("目前没有影像依据，核实人数请独立确认。");
    } else if (row.scene === STAFF) {
      details = info([
        ["班次", row.shift],
        ["计划时间", row.window?.map((x) => tm(x)).join(" – ") || "—"],
        ["首次入岗", tm(row.arrival, true)],
        ["最后离岗", tm(row.departure, true)],
      ]);
      if (row.evidence.length)
        extra =
          head("通行依据") +
          lines(
            ["时间", "方向", "点位", ""],
            row.evidence.map((p) => [
              h(tm(p.captured, true)),
              h(p.direction),
              h(p.camera),
              btn("pass", "核对通行", p.id, "vv-link"),
            ]),
          );
    } else {
      details = info([
        ["通行方向", row.direction],
        ["采样时间", tm(row.captured, true)],
        ["采集点位", row.camera],
        ["匹配评分", row.score],
        ["画面质量", row.quality],
        ["排班日", row.work_day || "待核实"],
      ]);
      extra = hint(row.reason || "不保留通道人脸图像。请核对采样时间和实际通行信息，模型评分仅作参考。");
    }
    return `<div class="vv-inline"><h3>${h(row.label)}</h3>${tag(row.status)}</div>${details}${row.base !== row.status ? hint("当前依据 · " + row.base) : ""}${extra}
  ${row.changed ? hint("原始依据发生变化，之前的核实结果已失效。", "amber") : ""}
  ${history ? head("处理记录") + `<ol class="vv-history">${history}</ol>` : ""}`;
  }
  function reviewForm(row) {
    const sub = [row.day, row.meal || row.direction || row.shift].filter(Boolean).join(" · ");
    let actions = [];
    if (FINAL.includes(row.action)) {
      if (row.can_review) actions.push("重新核实");
    } else {
      if (row.can_review) {
        actions.push(
          ...(row.scene === STAFF
            ? ["确认考勤"]
            : row.scene === PASS
              ? ["确认通行", "排除记录"]
              : ["确认人数"]),
          "无法判断",
        );
      }
      if (row.scene === MEAL && row.can_note) actions.push("提交说明");
    }
    let form = "";
    if (actions.length) {
      const local = (x) => (x ? String(x).replace(" ", "T").slice(0, 16) : "");
      form = head("人工核实") + field("处理方式", select("decision", actions, actions[0], "处理方式"));
      if (actions.includes("确认人数"))
        form += `<div data-decision="确认人数">${field("独立核实人数", integer("count", "", 0, 200), false, "只保存本中心结论。教师原始反馈和日结不变。")}</div>`;
      if (actions.includes("确认通行"))
        form += `<div data-decision="确认通行">${field("核实后人员", select("employee", [["", "按本人有效授权选择"], ...row.choices.map((p) => [p.id, p.label])], row.employee, "核实人员", "required"), false, "如非参与人员，请排除本次记录。")}</div>`;
      if (actions.includes("确认考勤"))
        form += `<div data-decision="确认考勤">${fields(
          field(
            "核实结果",
            select(
              "result",
              [["", "选择核实结果"], "正常", "迟到", "早退", "迟到且早退", "请假", "休息", "未在岗", "其他"],
              "",
              "核实结果",
              "required",
            ),
            true,
          ) +
            field("入岗时间", input("arrival", local(row.arrival), "datetime-local")) +
            field("离岗时间", input("departure", local(row.departure), "datetime-local")),
        )}${small("只作为考勤核实依据，不生成正式考勤或工资记录。")}</div>`;
      form += note();
    }
    return drawer(
      TITLE[row.scene === MEAL ? "meals" : row.scene === PASS ? "events" : "staff"],
      evidence(row) + (row.media ? player(row) : "") + form,
      actions.length ? submit("保存处理结果") : "",
      "review",
      sub,
    );
  }
  function readZone(form) {
    const items = Array.from(form.querySelectorAll(".vv-box")).map((l) =>
      box(Array.from(l.querySelectorAll("input")).map((el) => el.valueAsNumber)),
    );
    return { area: items[0], masks: items.slice(1) };
  }
  function config(form, cfg) {
    const values = new FormData(form),
      f = JSON.parse(JSON.stringify(cfg));
    const names = {
      rules: ["grace", "min_score", "debounce", "start", "end", "fallback", "weekdays"],
      privacy: ["staff", "meal", "daily", "monthly", "keep", "records"],
      schedule: ["samples", "interval", "spread", "service_days"],
    };
    const type = form.dataset.form;
    for (const n of names[type] || []) {
      f[n] = Array.isArray(f[n])
        ? values.getAll(n).map(Number)
        : typeof f[n] === "boolean"
          ? values.has(n)
          : typeof f[n] === "number"
            ? Number(values.get(n))
            : values.get(n);
    }
    if (type === "schedule")
      SLOTS.forEach(
        (s, i) =>
          (f.times[s] = {
            enabled: values.has("meal" + i),
            start: values.get("time" + i),
            duration: Number(values.get("length" + i)),
          }),
      );
    if (type === "zones") Object.assign(f.cameras[values.get("zoneCamera")], readZone(form));
    return f;
  }
  function exportCSV(d, rows) {
    const cols = columns(d.tab, true);
    const grid = [cols.map((c) => c.header), ...rows.map((r) => cols.map((c) => c.read(r)))];
    return "\uFEFF" + grid.map((line) => line.map(csvSafe).join(",")).join("\r\n");
  }
  if (typeof module !== "undefined" && module.exports && typeof frappe === "undefined") {
    module.exports = {
      ROUTES,
      TITLE,
      columns,
      exportCSV,
      filterRows,
      day,
      monthRange,
      h,
      box,
      body,
      controls,
      reviewForm,
      table,
      config,
      settings,
    };
    return;
  }

  function setup(wrapper) {
    const page = frappe.ui.make_app_page({ parent: wrapper, title: "AI 视觉核验中心", single_column: true });
    const guide = frappe.tjySuite?.setupGuide?.(page, PAGE);
    if (guide) {
      wrapper.visualShow = guide;
      return;
    }
    const root = document.createElement("main"),
      dialog = document.createElement("dialog");
    root.className = "tjy-visual";
    dialog.className = "tjy-visual vv-drawer";
    dialog.setAttribute("aria-label", "核验操作");
    page.main.empty().append(root, dialog);
    const active = () => frappe.get_route()[0] === PAGE;
    const route = () => frappe.get_route()[1] || "";
    const today = () => frappe.datetime.get_today();
    const clean = () => ({ size: 20, page: 0 });
    let d = null,
      q = clean(),
      query = {},
      serial = 0,
      drawing = 0,
      current = null,
      pendingConfig = null,
      busy = false,
      timer,
      dirty = false,
      forward = null;
    const api = async (method, args = {}) => {
      const result = await frappe.call({
        method: API + method,
        args,
        type: "POST",
        freeze: false,
        quiet: true,
      });
      if (result?.exc || result?.message === undefined) throw Error("当前操作未完成，请刷新后重试。");
      return result.message;
    };
    function errorText(err) {
      try {
        const data = err?.responseJSON || err;
        const raw = JSON.parse(data._server_messages)[0];
        const msg = JSON.parse(raw).message;
        if (typeof msg === "string" && !/[<>]|sk-/.test(msg) && msg.length < 200) return msg;
      } catch {}
      return err instanceof Error && err.message && !/[<>]|sk-/.test(err.message) && err.message.length < 150
        ? err.message
        : "操作未完成，请检查权限或网络后重试。";
    }
    function toast(text, bad = false) {
      if (dialog.open) {
        dialog.querySelector(".vv-error").textContent = text;
      } else frappe.show_alert({ message: h(text), indicator: bad ? "orange" : "green" }, 5);
    }
    let mediaTimer,
      mediaUrl,
      thumbSeq = 0;
    function clearThumbs() {
      thumbSeq++;
      root.querySelectorAll(".vv-thumb").forEach((image) => image.remove());
    }
    async function thumbnails() {
      if (root.querySelector(".vv-thumb")) return clearThumbs();
      const controls = [...root.querySelectorAll('[data-table] [data-act="show-photo"]')];
      if (!controls.length) return toast("本页没有可查看的照片。");
      if (controls.length > 20) return toast("请切换为每页 10 或 20 条后查看缩略图。");
      const seq = ++thumbSeq;
      for (const el of controls) {
        if (document.hidden || seq !== thumbSeq || !active()) break;
        const row = d.rows.find((x) => x.id === el.dataset.arg);
        const result = await api("media.read", {
          site: d.site,
          source: row.source,
          kind: "photo",
          purpose: "thumb",
        });
        if (document.hidden || seq !== thumbSeq || !active()) break;
        const img = document.createElement("img");
        img.className = "vv-thumb";
        img.alt = "现场缩略图";
        img.src = "data:image/jpeg;base64," + result.data;
        el.prepend(img);
        setTimeout(() => img.remove(), result.ttl * 1000);
      }
    }
    function clearPlayer() {
      clearTimeout(mediaTimer);
      if (mediaUrl) URL.revokeObjectURL(mediaUrl);
      mediaUrl = null;
      const el = dialog.querySelector("[data-preview]");
      if (el) el.textContent = "预览已关闭";
    }
    async function openMedia(row, kind, download) {
      if (!row?.media?.[kind]) return;
      const before = serial;
      if (download && !window.confirm("仅限授权用途。下载将留痕，导出副本需自行妥善保管并按期清理。")) return;
      const result = await api("media.read", {
        site: d.site,
        source: row.source,
        kind,
        purpose: download ? "download" : "view",
      });
      if (before !== serial || !active() || document.hidden) return;
      const video = kind === "video";
      const blob = new Blob([Uint8Array.from(atob(result.data), (c) => c.charCodeAt(0))], {
        type: video ? "video/mp4" : "image/jpeg",
      });
      if (download) {
        const link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        link.download = "attendance-" + row.source + (video ? ".mp4" : ".jpg");
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 10000);
        return;
      }
      if (!dialog.open)
        swap(
          drawer(
            row.label + " · " + row.direction,
            player(row) +
              info([
                ["时间", row.captured],
                ["点位", row.camera],
                ["评分", row.score],
                ["结果", row.status],
              ]),
            btn("detail", "核实详情", row.id, "vv-primary"),
          ),
          row,
        );
      clearPlayer();
      mediaUrl = URL.createObjectURL(blob);
      const el = dialog.querySelector("[data-preview]");
      el.innerHTML =
        (video
          ? '<video controls playsinline muted controlslist="nodownload" disablepictureinpicture></video>'
          : '<img alt="现场授权照片">') +
        btn("download-" + kind, video ? "下载视频" : "下载照片", row.id, "vv-link", "download");
      el.firstChild.src = mediaUrl;
      mediaTimer = setTimeout(clearPlayer, result.ttl * 1000);
    }
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        clearThumbs();
        if (mediaUrl) clearPlayer();
      }
    });
    function close() {
      clearPlayer();
      if (dialog.open) dialog.close();
      dialog.replaceChildren();
      current = null;
      pendingConfig = null;
    }
    function swap(html, data = null) {
      clearPlayer();
      current = data;
      dialog.innerHTML = html;
      if (!dialog.open) dialog.showModal();
      dialog.querySelector(".vv-inner").scrollTop = 0;
      chooseFields();
    }
    function chooseFields() {
      for (const [name, field] of [
        ["plan", "scene"],
        ["decision", "decision"],
      ]) {
        const sel = dialog.querySelector(`[name="${field}"]`);
        for (const node of dialog.querySelectorAll(`[data-${name}]`)) {
          node.hidden = sel?.value !== node.dataset[name];
          node.querySelectorAll("input,select").forEach((el) => (el.disabled = node.hidden));
        }
      }
      const result = dialog.querySelector('[name="result"]');
      if (result && dialog.querySelector('[name="decision"]').value === "确认考勤")
        dialog
          .querySelectorAll('input[type="datetime-local"]')
          .forEach((el) => (el.disabled = ["请假", "休息", "未在岗"].includes(result.value)));
    }
    function drawTable() {
      clearThumbs();
      const node = root.querySelector("[data-table]");
      if (!node) return;
      const rows = filterRows(d.rows, q);
      q.page = Math.min(q.page, Math.max(0, Math.ceil(rows.length / q.size) - 1));
      node.innerHTML = table(d, rows, q);
    }
    function paint() {
      drawing = 0;
      root.innerHTML =
        controls(d, today()) +
        `<div class="vv-body">${body(d, q)}</div><div class="vv-foot">数据更新于 ${h(tm(d.now, true))} · 核验记录独立保存</div>`;
      drawTable();
      dirty = false;
    }
    function schedule() {
      clearTimeout(timer);
      if (
        !d ||
        SETTINGS.includes(d.tab) ||
        !["", "staff", "events", "meals", "pending", "online"].includes(d.tab) ||
        d.first !== today()
      )
        return;
      timer = setTimeout(() => {
        if (!active()) return;
        if (!document.hidden && !dialog.open && !dirty && !busy && !root.contains(document.activeElement))
          refresh(true);
        else schedule();
      }, 45000);
    }
    function scopePeriod(t) {
      const now = today(),
        start = query.first || now,
        end = query.last || start;
      if (t === "month") return monthRange(start.slice(0, 7), now);
      if (PERIOD.includes(t)) return [query.first || day(now, -6), query.last || now];
      return [start, ["staff", "meals"].includes(t) ? end : start];
    }
    async function refresh(silent = false) {
      if (!active()) return;
      clearTimeout(timer);
      const id = ++serial,
        t = route();
      if (!Object.hasOwn(TITLE, t)) {
        root.innerHTML = blank("页面不存在", "请从左侧核验中心菜单进入。");
        return;
      }
      if (!silent) {
        close();
        root.setAttribute("aria-busy", "true");
        if (d?.tab !== t || d?.site !== query.site)
          root.innerHTML = blank("正在读取核验数据", "请稍候", "loader");
      }
      try {
        const [first, last] = scopePeriod(t);
        const payload = await api("api.view", { site: query.site || "", tab: t, first, last });
        if (id !== serial || !active() || t !== route() || (silent && (dialog.open || dirty || busy))) return;
        d = payload;
        query = { site: d.site, first: d.first, last: d.last };
        paint();
      } catch (err) {
        if (id !== serial || !active()) return;
        d = null;
        root.innerHTML = blank("未能加载核验信息", errorText(err), "circle-alert", btn("retry", "重新读取"));
      } finally {
        if (id === serial) {
          root.removeAttribute("aria-busy");
          schedule();
        }
      }
    }
    function navigate(key, extra = {}, filters = {}) {
      if (!Object.hasOwn(TITLE, key)) return;
      if (d && !d.tabs.includes(key)) throw Error("当前学校未开放该功能。");
      const state = { query: { site: query.site, ...extra }, q: { ...clean(), ...filters } };
      if (key === route()) {
        query = state.query;
        q = state.q;
        return refresh();
      }
      forward = { key, ...state };
      close();
      return frappe.set_route(PAGE, ...(key ? [key] : []));
    }
    async function safe(fn) {
      if (busy) return;
      busy = true;
      dialog.querySelector(".vv-error")?.replaceChildren();
      const previous = serial;
      try {
        root.classList.add("vv-busy");
        dialog.classList.add("vv-busy");
        await fn();
      } catch (err) {
        if (previous === serial && active()) toast(errorText(err), true);
      } finally {
        root.classList.remove("vv-busy");
        dialog.classList.remove("vv-busy");
        busy = false;
      }
    }
    function common() {
      return { site: d.site, revision: d.settings.revision };
    }
    function confirm(title, description, op, action, data, style = "vv-primary") {
      swap(drawer(title, hint(description), submit(action, style), op), data);
    }
    async function saved(method, args, notice) {
      const before = serial;
      const result = await api(method, args);
      if (before !== serial || !active()) return;
      close();
      if (notice) toast(notice);
      await refresh();
      return result;
    }
    async function saveCfg(cfg) {
      if (cfg.staff || cfg.meal) {
        swap(approve(d.settings, cfg, today()));
        pendingConfig = cfg;
        return;
      }
      return saved("access.save", { ...common(), config: JSON.stringify(cfg) }, "核验设置已保存。");
    }
    async function detail(x) {
      const id = serial;
      if (!x) return;
      const row = await api("reviews.detail", { site: d.site, day: x.day, scene: x.scene, subject: x.id });
      if (id === serial && active()) swap(reviewForm(row), row);
    }
    const subject = (row) => ({ site: d.site, day: row.day, subject: row.id, stamp: row.stamp });
    function receipt(result) {
      const infoHtml = info([
        ["验证方式", result.kind],
        ["验证结果", result.state],
        ["预期值", result.expected],
        ["模型输出", result.observed],
        ["计量状态", result.accounted],
        ["估算费用", money(result.fee)],
      ]);
      swap(
        drawer(
          "合成验证结果",
          infoHtml + hint(result.note || "仅验证调用和结构化解析。真实通道准确率需另行核实。"),
        ),
      );
    }
    async function submitForm(form) {
      const v = new FormData(form),
        get = (n) => v.get(n),
        obj = Object.fromEntries(v);
      const s = d.settings,
        site = d.site;
      switch (form.dataset.form) {
        case "media-settings":
        case "withdraw-media": {
          const action =
            form.dataset.form === "withdraw-media" ? "withdraw" : current?.id ? "grant" : "policy";
          if (
            action === "policy" &&
            d.storage.policy.mode !== "off" &&
            !window.confirm("变更后将立即清理不再符合授权或期限的影像，无法恢复。确认继续？")
          )
            return;
          return saved(
            "media.configure",
            {
              site,
              revision: d.storage.revision,
              action,
              values: JSON.stringify({
                employee: current?.id,
                mode: get("mode"),
                automatic: v.has("automatic"),
                photo: Number(get("photo")),
                video: Number(get("video")),
                until: get("until"),
                proof: get("proof"),
                confirm: v.has("confirm"),
              }),
            },
            "设置已更新，请重新开启采集会话。",
          );
        }
        case "register-phone":
          return saved(
            "terminal.manage",
            { site, action: "register", ...obj },
            "终端已登记，扫码可直接使用。视频采集需另行配置并授权。",
          );
        case "change-phone":
          return saved("terminal.manage", { site, ...current }, "终端已更新。");
        case "rules":
        case "schedule":
        case "privacy":
        case "zones":
          return saveCfg(config(form, s.cfg));
        case "approve":
          return saved(
            "access.save",
            {
              ...common(),
              config: JSON.stringify(pendingConfig),
              consent: JSON.stringify({
                proof: get("proof"),
                until: get("until"),
                approved: v.has("approved"),
                staff: v.has("staff"),
              }),
            },
            "已更新核验授权。",
          );
        case "disable":
          return saved("access.disable", common(), "已停止全部通道的采集授权。");
        case "grant":
          return saved(
            "access.authorize",
            {
              ...common(),
              employee: current.id,
              proof: get("proof"),
              until: get("until"),
              confirm: "已核实本人单独同意与云端传输授权",
            },
            "授权已登记，请按参考编号在手机或校内网关核对照片。",
          );
        case "withdraw":
          return saved(
            "access.authorize",
            { ...common(), employee: current, withdraw: 1 },
            "已撤回，请停止手机采集并销毁网关上的参考照。",
          );
        case "add-camera":
          return saved("access.register_camera", { site, ...obj }, "已登记点位，请继续关联用途。");
        case "unbind": {
          const f = structuredClone(s.cfg);
          delete f.cameras[current];
          return saveCfg(f);
        }
        case "bind": {
          const f = structuredClone(s.cfg),
            scene = get("scene"),
            p = f.cameras[current.id],
            keep = p?.scene === scene;
          f.cameras[current.id] = {
            enabled: v.has("enabled"),
            scene,
            area: keep ? p.area : [0, 0, 100, 100],
            masks: keep ? p.masks : [],
            ...(scene === STAFF
              ? { direction: get("direction"), from_time: get("from_time"), to_time: get("to_time") }
              : { batch: get("batch") }),
          };
          return saveCfg(f);
        }
        case "trial": {
          const id = serial;
          const result = await api("meter.trial", {
            site,
            kind: current.kind,
            nonce: current.nonce,
            confirm: "仅发送合成图形并计入用量",
          });
          if (id === serial && active()) {
            close();
            await refresh();
            if (d?.tab === "usage" && d.site === site) receipt(result);
          }
          return;
        }
        case "reconcile":
          return saved(
            "meter.reconcile",
            { site, event: current, amount: get("amount"), note: get("note") },
            "已记录核对后的金额。",
          );
        case "resample":
          return saved("reviews.resample", subject(current), "已向在线点位请求补采，请稍后核对结果。");
        case "review":
          return saved(
            "reviews.review",
            {
              ...subject(current),
              scene: current.scene,
              action: get("decision"),
              note: get("note"),
              data: JSON.stringify({
                employee: get("employee"),
                result: get("result"),
                arrival: get("arrival"),
                departure: get("departure"),
                count: get("count") == null ? null : Number(get("count")),
              }),
            },
            "处理结果已保存在核验中心。",
          );
      }
    }

    function editBoxes(operation, arg) {
      const form = root.querySelector('[data-form="zones"]');
      if (!form) return;
      const plan = readZone(form);
      if (operation === "drop-mask") {
        plan.masks.splice(+arg - 1, 1);
        drawing = 0;
      }
      if (operation === "paint") drawing = +arg;
      if (operation === "new-mask") {
        if (plan.masks.length >= 12) throw Error("最多添加 12 个遮挡区。");
        plan.masks.push([10, 10, 20, 20]);
        drawing = plan.masks.length;
      }
      if (["drop-mask", "new-mask"].includes(operation)) {
        form.querySelector("[data-boxes]").innerHTML = boxEditors(plan);
        dirty = true;
      }
      form.querySelector(".vv-map").innerHTML = boxMap(plan, drawing);
      form.querySelectorAll(".vv-box").forEach((el, i) => el.classList.toggle("selected", i === drawing));
    }
    function dates(first, last) {
      if (
        !first ||
        !last ||
        last < first ||
        last > today() ||
        first < day(today(), -365) ||
        day(first, 30) < last
      )
        throw Error("请选择最近一年内、连续不超过 31 天的日期。");
      q = clean();
      query = { site: d.site, first, last };
      return refresh();
    }
    function drill(row) {
      if (row.kind === "month")
        return navigate("staff", { first: d.first, last: d.last }, { employee: row.employee });
      if (row.kind === "staff-stats") return navigate("staff", { first: row.day });
      return navigate(
        "meals",
        { first: row.day || d.first, last: row.day || d.last },
        { batch: row.batch, meal: row.meal },
      );
    }
    async function operate(act, arg) {
      const s = d?.settings,
        f = s?.cfg,
        record = () => d.rows.find((r) => r.id === arg) || d.latest?.find((r) => r.id === arg);
      switch (act) {
        case "thumbs":
          return thumbnails();
        case "retention":
          return swap(retentionForm(d.storage, null, today()));
        case "grant-media": {
          const person = d.storage.people.find((p) => p.id === arg);
          return swap(retentionForm(d.storage, person, today()), person);
        }
        case "remove-media":
          return confirm(
            "撤回影像授权",
            "将停止新增用途并立即清除该员工的留存影像。原比对授权保持不变。",
            "withdraw-media",
            "确认撤回",
            { id: arg },
            "vv-danger",
          );
        case "show-photo":
        case "show-video":
        case "download-photo":
        case "download-video":
          return openMedia(
            current?.id === arg ? current : record(),
            act.split("-")[1],
            act.startsWith("download-"),
          );
        case "phone-stop":
        case "phone-disable":
        case "phone-enable": {
          const action = act.slice(6);
          const label = { stop: "中止采集", disable: "停用终端", enable: "启用终端" }[action];
          return confirm(
            label,
            action === "enable"
              ? "启用后仍需在手机上手动启动。"
              : "立即拒绝新上传，手机将在下一次心跳时关闭镜头。已发送的请求无法撤回。",
            "change-phone",
            label,
            { action, device: arg },
          );
        }
        case "phone-register":
          return swap(
            drawer(
              "登记手机终端",
              fields(
                field(
                  "终端名称",
                  input("label", "", "text", 'required maxlength="40" placeholder="例如 教工入口 01"'),
                ) +
                  field(
                    "使用区域",
                    input("zone", "", "text", 'required maxlength="32" placeholder="例如 教职工签到区"'),
                  ),
              ) + hint("同时创建手机专用点位。登记不会启用摄像头或 AI 分析。"),
              submit("登记终端"),
              "register-phone",
            ),
          );
        case "go":
          return navigate(
            arg,
            SETTINGS.includes(d.tab) || SETTINGS.includes(arg) ? {} : { first: d.first, last: d.last },
          );
        case "retry":
          query = {};
          return refresh();
        case "refresh":
          return refresh();
        case "day":
          return dates(day(d.first, +arg), day(d.first, +arg));
        case "today":
          return dates(today(), today());
        case "recent":
          return dates(arg, arg);
        case "dates":
          return dates(root.querySelector('[name="first"]').value, root.querySelector('[name="last"]').value);
        case "reset":
          q = clean();
          paint();
          return;
        case "prev":
        case "next":
          q.page += act === "prev" ? -1 : 1;
          drawTable();
          return;
        case "drill":
          return drill(filterRows(d.rows, q)[+arg]);
        case "detail":
          return detail(record());
        case "pass":
          return detail(current.evidence.find((p) => p.id === arg));
        case "source":
          close();
          return frappe.set_route("Form", "Tongjianyun Meal Class Feedback", arg);
        case "resample":
          return confirm(
            "重新采样",
            "本餐在线点位将重新采样，按调用计费。新样本到账后，原有核实结果需重新检查。",
            "resample",
            "请求补采",
            current,
          );
        case "close":
          close();
          return;
        case "disable":
          return confirm(
            "暂停核验",
            "立即撤销本食堂两类采集的授权。已发出的请求无法撤回，迟到的结果将作废。",
            "disable",
            "确认暂停",
            null,
            "vv-danger",
          );
        case "trial":
          return confirm(
            arg === STAFF ? "验证编号匹配" : "验证轮廓计数",
            "仅发送几何图形，不包含学校或人员数据。将调用一次 DeepSeek 接口并计入核验预算。",
            "trial",
            "开始验证",
            { kind: arg, nonce: crypto.randomUUID().replaceAll("-", "") },
          );
        case "reconcile":
          return swap(
            drawer(
              "核对费用",
              hint("请先在 DeepSeek 核实单次费用，保存后将替换该请求预占的金额。") +
                field(
                  "账单金额（元）",
                  input("amount", "", "number", 'min="0" max="10" required step="0.00000001"'),
                ) +
                field("核对依据", input("note", "", "text", 'required maxlength="80"')),
              submit("保存核对"),
              "reconcile",
              arg,
            ),
            arg,
          );
        case "grant": {
          const p = s.people.find((x) => x.id === arg);
          return swap(grantForm(p, today()), p);
        }
        case "grant-info": {
          const g = f.roster[arg];
          return swap(
            drawer(
              "人员授权信息",
              info([
                ["人员", s.people.find((x) => x.id === arg)?.label],
                ["记录编号", g.proof],
                ["有效至", g.until],
                ["登记时间", tm(g.at, true)],
              ]) +
                head("参考照片文件名") +
                `<code>${h(g.ref)}.jpg</code>` +
                hint("手机临时选择文件，或使用校内网关本地文件。撤回后停止采集并移除对应文件。"),
              btn("withdraw", "撤回授权", arg, "vv-danger"),
            ),
          );
        }
        case "withdraw":
          return confirm(
            "撤回员工授权",
            `停止该员工参与匹配。请从校内网关同步删除 ${f.roster[arg].ref}.jpg。`,
            "withdraw",
            "撤回授权",
            arg,
            "vv-danger",
          );
        case "bind": {
          const p = s.cameras.find((x) => x.id === arg);
          return swap(bindCamera(p, s), p);
        }
        case "add-camera":
          return swap(
            drawer(
              "登记校内点位",
              hint("请填写视频平台通道编号。网关在学校内配置，本站不接收摄像头密码或播放地址。") +
                field(
                  "点位名称",
                  input("label", "", "text", 'required maxlength="45" placeholder="如 西门入岗通道"'),
                ) +
                field("所在区域", input("zone", "", "text", 'required maxlength="32"')) +
                field(
                  "通道编号",
                  input("channel", "", "text", 'required maxlength="96" placeholder="如 CAM-01"'),
                ),
              submit("登记点位"),
              "add-camera",
              d.co,
            ),
          );
        case "unbind":
          return confirm(
            "移除关联",
            "停止使用此点位，本次操作将同时移除其区域配置，保留视频平台中的设备。",
            "unbind",
            "移除关联",
            arg,
            "vv-danger",
          );
        case "paint":
        case "drop-mask":
        case "new-mask":
          editBoxes(act, arg);
          return;
        case "export": {
          const rows = filterRows(d.rows, q);
          if (!rows.length) throw Error("暂无可导出记录。");
          const href = URL.createObjectURL(
            new Blob([exportCSV(d, rows)], { type: "text/csv;charset=utf-8" }),
          );
          const a = document.createElement("a");
          a.href = href;
          a.download = `核验_${TITLE[d.tab]}_${d.first}_${d.last}.csv`;
          a.click();
          setTimeout(() => URL.revokeObjectURL(href), 2000);
          return;
        }
      }
    }
    function onChange(inputEl) {
      const { name, value } = inputEl;
      if (dialog.contains(inputEl)) {
        chooseFields();
        return;
      }
      if (name === "site") {
        query = { ...query, site: value };
        q = clean();
        if (!d.sites.find((s) => s.id === value).tabs.includes(route())) return navigate("");
        return refresh();
      }
      if (name === "month") return dates(...monthRange(value, today()));
      if (name === "first" && !showPeriod(d)) return dates(value, value);
      if (name === "zoneCamera") {
        q.camera = value;
        return paint();
      }
      if (name === "size" || inputEl.closest(".vv-filters")) {
        q[name] = name === "size" ? Number(value) : value;
        q.page = 0;
        drawTable();
        return;
      }
      if (inputEl.closest(".vv-box")) editBoxes();
      dirty = true;
    }
    for (const el of [root, dialog]) {
      el.addEventListener("click", (e) => {
        const b = e.target.closest("[data-act]");
        if (b && !b.disabled) safe(() => operate(b.dataset.act, b.dataset.arg));
      });
      el.addEventListener("submit", (e) => {
        e.preventDefault();
        safe(() => submitForm(e.target));
      });
      el.addEventListener("input", (e) => {
        if (e.target.name === "search") {
          q.search = e.target.value;
          q.page = 0;
          drawTable();
        } else if (el === root) dirty = true;
      });
      el.addEventListener("change", (e) => safe(() => onChange(e.target)));
    }
    root.addEventListener("pointerdown", (e) => {
      const map = e.target.closest(".vv-map");
      if (!map || e.button !== 0 || busy) return;
      const bounds = map.getBoundingClientRect();
      const pct = (n, len) => Math.round(Math.min(100, Math.max(0, (n * 100) / len)));
      const xy = (p) => [
        pct(p.clientX - bounds.left, bounds.width),
        pct(p.clientY - bounds.top, bounds.height),
      ];
      const [a, b] = xy(e);
      const fields = map.closest("form").querySelectorAll(`.vv-box[data-idx="${drawing}"] input`);
      map.setPointerCapture(e.pointerId);
      map.onpointermove = (p) => {
        const [x, y] = xy(p);
        if (Math.min(Math.abs(a - x), Math.abs(b - y)) < (drawing ? 1 : 8)) return;
        const v = [Math.min(a, x), Math.min(b, y), Math.abs(a - x), Math.abs(b - y)];
        fields.forEach((n, i) => (n.value = v[i]));
        dirty = true;
        try {
          editBoxes();
        } catch {}
      };
      map.onlostpointercapture = () => (map.onpointermove = null);
    });
    dialog.addEventListener("cancel", (e) => {
      e.preventDefault();
      if (!busy) close();
    });
    function hintRefresh() {
      if (active() && d && !document.hidden && !dialog.open && !busy && !dirty && !SETTINGS.includes(d.tab))
        refresh(true);
    }
    wrapper.visualShow = () => {
      const terminalSite = new URLSearchParams(location.search).get("terminal_site");
      if (terminalSite && !d && !forward)
        forward = { key: route(), query: { site: terminalSite }, q: clean() };
      if (frappe.tjyIntelligenceSource?.page === "ai-visual") {
        const { site, day } = frappe.tjyIntelligenceSource;
        forward = { key: route(), query: { site, first: day, last: day }, q: clean() };
        delete frappe.tjyIntelligenceSource;
      }
      const key = route();
      if (forward?.key === key) {
        query = forward.query;
        q = forward.q;
      } else if (d?.tab !== key) {
        query = { site: query.site };
        q = clean();
      }
      forward = null;
      frappe.realtime.off("tjy_visual_update", hintRefresh);
      frappe.realtime.on("tjy_visual_update", hintRefresh);
      refresh();
    };
    frappe.router.on("change", () => {
      if (active()) return;
      serial++;
      clearTimeout(timer);
      close();
      d = forward = null;
      q = clean();
      query = {};
      dirty = false;
      clearThumbs();
      root.replaceChildren();
      frappe.realtime.off("tjy_visual_update", hintRefresh);
    });
  }
  frappe.pages[PAGE].on_page_load = setup;
  frappe.pages[PAGE].on_page_show = (wrapper) => wrapper.visualShow();
})();
