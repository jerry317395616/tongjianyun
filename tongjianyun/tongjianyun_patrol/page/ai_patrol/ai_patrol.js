// Desk owns routing. All access, camera bindings, budget checks and decisions are server-side.
(() => {
  "use strict";
  const PAGE = "ai-patrol",
    API = "tongjianyun.tongjianyun_patrol.";
  const title = {
    "": "巡检工作台",
    live: "实时监控",
    records: "AI 抓拍记录",
    tasks: "巡检任务",
    test: "图片智能检测",
    alarms: "违规预警",
    follow: "整改跟踪",
    false: "误报记录",
    stats: "巡检统计",
    risk: "风险分析",
    reports: "智能巡检报告",
    cameras: "摄像头管理",
    rules: "检查规则",
    policy: "巡检策略",
    notify: "通知设置",
    usage: "AI 用量管理",
  };
  const esc = (value) =>
    String(value ?? "").replace(
      /[&<>"']/g,
      (x) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[x],
    );
  const percent = (v) => (v == null ? "—" : Number(v).toFixed(1) + "%");
  const money = (v) =>
    "¥ " + Number(v || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 6 });
  const pending = ["待采集", "排队中", "分析中", "待复拍"];
  const types = ["一般", "重要", "高风险"];
  const panels = ["tasks", "records", "test", "reports", "usage", "alarms", "follow", "false", "risk", "stats"];
  const tone = (v) =>
    ["高风险", "待核查", "失败", "离线", "断流", "超时", "已超时", "已逾期", "缓存已满", "预算暂停"].includes(v)
      ? "red"
      : [
            "待复核",
            "重要",
            "待确认",
            "待核对",
            "待下发",
            "待整改",
            "疑似",
            "无法判断",
            "待复拍",
            "已预警",
          ].includes(v)
        ? "amber"
        : ["已完成", "就绪", "已闭环", "正常", "已启用", "已计量", "已授权", "已核对"].includes(v)
          ? "green"
          : ["分析中", "排队中", "待采集", "整改中", "预占"].includes(v)
            ? "blue"
            : "";
  const icon = (k) => frappe.utils.icon(k, "sm");
  const tag = (v, c = tone(v)) => `<span class="pa-tag ${c}">${esc(v)}</span>`;
  const btn = (act, label, value = "", cls = "", disabled = false, ico = "") =>
    `<button type="button" data-op="${esc(act)}" data-val="${esc(value)}" class="${cls}" ${disabled ? "disabled" : ""}>${ico ? icon(ico) : ""}${esc(label)}</button>`;
  const go = (panel, label, css = "", ico = "") => btn("go", label, panel, css, false, ico);
  const small = (t) => `<small>${esc(t)}</small>`;
  const option = (value, label, current) =>
    `<option value="${esc(value)}" ${String(value) === String(current) ? "selected" : ""}>${esc(label)}</option>`;
  const select = (name, rows, current, desc = name) =>
    `<select name="${name}" aria-label="${esc(desc)}">${rows.map((x) => (Array.isArray(x) ? option(x[0], x[1], current) : option(x, x, current))).join("")}</select>`;
  const input = (name, v = "", type = "text", extra = "") =>
    `<input name="${name}" type="${type}" value="${esc(v)}" ${extra}>`;
  const num = (name, v, min, max) => input(name, v, "number", `required min="${min}" max="${max}" step="1"`);
  const tick = (name, label, on = false, value = 1) =>
    `<label class="pa-check"><input type="checkbox" name="${name}" value="${esc(value)}" ${on ? "checked" : ""}>${esc(label)}</label>`;
  const field = (label, html, wide = false) =>
    `<label class="pa-field ${wide ? "wide" : ""}"><span>${esc(label)}</span>${html}</label>`;
  const area = (name, value = "", max = 300) =>
    `<textarea name="${name}" rows="3" maxlength="${max}">${esc(value)}</textarea>`;
  const table = (heads, items) =>
    `<div class="pa-scroll"><table><thead><tr>${heads.map((x) => `<th>${esc(x)}</th>`).join("")}</tr></thead><tbody>${items.map((row) => `<tr>${row.map((x) => `<td>${x ?? "—"}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  const empty = (heading, note = "", actions = "", ico = "clipboard-list") =>
    `<div class="pa-empty"><i>${icon(ico)}</i><strong>${esc(heading)}</strong>${small(note)}<div class="pa-actions">${actions}</div></div>`;
  const section = (label, content, tools = "", cls = "") =>
    `<section class="pa-card ${cls}"><div class="pa-head"><h3>${esc(label)}</h3><div class="pa-actions">${tools}</div></div>${content}</section>`;
  const block = (k, v) => `<div class="pa-block">${small(k)}<b>${esc(v ?? "—")}</b></div>`;
  const explain = (msg) => `<div class="pa-note">${esc(msg)}</div>`;
  const card = (label, value, ico, link = "", color = "green", hint = "") =>
    `<button class="pa-kpi ${color}" ${link ? `data-op="go" data-val="${link}"` : "disabled"}><i>${icon(ico)}</i><div><span>${esc(label)}</span><strong>${esc(value)}</strong>${hint ? small(hint) : ""}</div></button>`;
  const tab = (route) => (route[0] === PAGE && Object.hasOwn(title, route[1]) ? route[1] : "");
  const date = (v) => esc(String(v || "").slice(0, 19));
  const consent = "仅本次检测发送至DeepSeek";
  function parseRects(v) {
    if (!v.trim()) return [];
    return v
      .split(/\n|;|；/)
      .filter(Boolean)
      .map((line) => {
        const nums = line
          .trim()
          .split(/[，,\s]+/)
          .map(Number);
        if (
          nums.length !== 4 ||
          !nums.every((n) => Number.isInteger(n) && n >= 0 && n <= 100) ||
          nums[0] >= nums[2] ||
          nums[1] >= nums[3]
        )
          throw Error("区域格式应为左、上、右、下四个百分数，如 0,0,100,100");
        return nums;
      });
  }
  const hasCapture = (cam) => cam.active && cam.scheduled && !cam.disabled && cam.state === "就绪";
  function home(d, ctx, layout = 4, offset = 0) {
    const m = d.analysis.summary,
      points = d.cameras.filter((p) => !p.disabled),
      can = ctx.can;
    const running = points.filter(hasCapture);
    const stats = `<div class="pa-kpis">
   ${card("已就绪点位", running.length + " / " + points.length, "video", can.manage ? "cameras" : "", running.length ? "green" : "gray")}
   ${card("今日巡检", m.done, "scan", can.images ? "records" : "", "blue")}
   ${card("今日预警", m.alarms, "bell", "alarms", "amber")}
   ${card("待确认", m.pending, "clock", "alarms", "red")}
   ${card("巡检正常率", percent(m.rate), "shield-check", "stats")}
 </div>`;
    const queue = d.rows.length
      ? d.rows
          .map(
            (x) => `<button type="button" class="pa-event" data-op="alarm" data-val="${esc(x.id)}">
 <i class="pa-severity ${tone(x.severity)}">${icon(x.severity === "高风险" ? "alert-triangle" : "bell")}</i>
 <div><strong>${esc(x.kind)}</strong>${small(x.label + " · " + x.time.slice(11))}</div>${tag(x.status)}</button>`,
          )
          .join("")
      : empty(
          "今天暂无预警",
          m.done ? "继续留意未核实事件。" : "正式巡检完成后，疑似事件会显示在这里。",
          "",
          "shield-check",
        );
    const cards = points
      .slice(offset, offset + layout)
      .map(
        (p) => `<div class="pa-screen" data-camera="${esc(p.id)}">
    <video autoplay muted playsinline controls></video>
    <span class="pa-caption">${esc(p.label)} · ${esc(p.zone)}</span>
    <div class="pa-feed">${icon("video")}<span>${d.gateway ? "点击调阅视频" : "视频网关未配置"}</span></div>
    <span class="pa-channel">${tag(p.state)}${p.active ? (p.scheduled ? "巡检时段" : "时段外") : "未启用"}</span>
    ${can.patrol ? btn("manual", "巡检", p.id, "pa-tiny", !d.ready || !hasCapture(p)) : ""}</div>`,
      )
      .join("");
    const controls =
      cards && can.live
        ? `<div class="pa-segment">${[1, 4, 9].map((n) => btn("layout", n + " 屏", n, layout === n ? "pa-current" : "")).join("")}</div>
  ${points.length > layout ? btn("switch", "换一组") : ""}${btn("play", "调阅视频", "", "", !d.gateway)}${btn("full", "全屏")}`
        : "";
    const screen =
      cards && can.live
        ? `<div class="pa-screens pa-grid-${layout}">${cards}</div>`
        : !can.live
          ? empty("本账号无实时视频调阅权限", "可在右侧查看授权范围内的预警。", "", "shield")
          : `<div class="pa-start"><div class="pa-camera-ill">${icon("video")}<span></span></div>
 <h2>从一次图片检测开始</h2><p>本食堂还没有摄像头。先用已授权图片验证规则，试测不会进入正式预警台账。</p>
 <div class="pa-actions">${d.tabs.includes("test") ? go("test", "图片智能检测", "primary", "image") : ""}
 ${can.manage ? go("cameras", "接入摄像头", "", "plus") : ""}</div></div>`;
    let info = "";
    if (!d.ready) info = "DeepSeek 服务未配置，请联系系统管理员。";
    else if (d.enabled && !d.heartbeat && can.manage)
      info = "后台处理未报告心跳。请检查巡检服务、超时处置和临时图片清理。";
    else if (!d.enabled) info = "云端巡检尚未授权，系统不会自动上传画面。";
    else if (d.usage && ["daily", "monthly"].some((k) => d.usage[k] >= d.usage.limits[k] * 0.8))
      info = "巡检用量已达到预算的 80%，请检查剩余额度。";
    else if (points.some((c) => c.state === "预算暂停")) info = "剩余额度不足以继续巡检，已暂停相关点位采集。";
    else if (points.some((c) => c.active) && points.every((c) => !c.scheduled))
      info = "当前在采集时段外。到达巡检时段后会自动恢复。";
    else if (points.length && !running.length) info = "暂时没有可用的采集端，请核对点位授权、网络与视频源。";
    else if (m.errors || m.held || m.unknown)
      info = `${m.unknown} 项待核查，${m.errors} 项异常或取消，${m.held} 项因预算暂停。`;
    const pills = d.latest?.length
      ? d.latest
          .map((t) =>
            btn(
              "task",
              String(t.occurred_at).slice(11, 16) + " " + t.point_label + " · " + t.state,
              t.name,
              "pa-soft",
            ),
          )
          .join("")
      : small("暂无正式巡检记录");
    return `${stats}${info ? `<div class="pa-banner">${icon("info")}<span>${esc(info)}</span>${can.manage ? go(d.enabled ? "usage" : "policy", d.enabled ? "查看用量" : "查看策略", "link") : ""}</div>` : ""}
 <div class="pa-dashboard">${section("实时监控", screen, controls, "pa-monitor")}
 ${section("最新预警", `<div class="pa-feed-list">${queue}</div>`, (can.images && d.rows.length ? btn("preview", "查看抓拍", "", "link") : "") + go("alarms", "查看全部", "link"))}</div>
 <div class="pa-footnote"><b>最近巡检</b>${pills}${can.images ? go("tasks", "巡检任务", "link") : ""}</div>`;
  }
  function filters(d, v, q) {
    const alarms = ["alarms", "false", "follow"].includes(v),
      tasks = ["records", "tasks"].includes(v);
    const states = alarms
      ? ["待确认", "待下发", "待整改", "整改中", "待复核", "已闭环", "误报", "已逾期"]
      : ["进行中", "正常", "不适用", "已预警", "待核查", "人工核查", "已超时", "失败", "预算暂停", "已取消"];
    return `<form data-form="filter" class="pa-filter">
  ${alarms || tasks ? input("search", q.search, "search", `placeholder="${tasks ? "搜索点位" : "搜索预警、点位或类型"}" maxlength="120" aria-label="关键词"`) : ""}
  ${d.cameras?.length ? select("camera", [["", "全部点位"], ...d.cameras.map((x) => [x.id, x.label])], q.camera, "点位") : ""}
  ${v !== "false" && (tasks || alarms) ? select("status", [["", "全部状态"], ...states], q.status, "状态") : ""}
  ${tasks || alarms ? select("kind", [["", alarms ? "风险等级" : "巡检方式"], ...(alarms ? types : ["定时", "变化", "手动"])], q.kind, "类型") : ""}
  ${input("start", d.start, "date", `required max="${d.today}" aria-label="开始日期"`)}至${input("end", d.end, "date", `required max="${d.today}" aria-label="结束日期"`)}
  <button class="primary" type="submit">查询</button>${btn("range", "昨日", "prev", "link")}${btn("range", "本周", "week", "link")}${btn("range", "近 7 天", "last", "link")}${btn("clear", "重置", "", "link")}
 </form>`;
  }
  function footer(d) {
    return `<div class="pa-pager"><span>共 ${d.total} 条</span>${btn("page", "上一页", -1, "", d.page === 1)}<b>${d.page}</b>${btn("page", "下一页", 1, "", d.page * d.size >= d.total)}</div>`;
  }
  function records(d, v) {
    if (!d.rows.length) return empty("当前范围没有记录", "可以调整日期或筛选条件后再查询。");
    if (["alarms", "follow", "false"].includes(v))
      return table(
        ["发生时间", "点位 / 区域", "预警类型", "风险等级", "状态", "整改期限", "合并次数", "操作"],
        d.rows.map((x) => [
          date(x.time),
          esc(x.label) + small(x.zone),
          esc(x.kind),
          tag(x.severity),
          tag(x.status),
          x.overdue ? tag("已逾期") + small(x.due) : esc(x.due || "—"),
          Number(x.repeated),
          btn("alarm", "查看", x.id, "link"),
        ]),
      );
    if (v === "usage")
      return table(
        ["调用时间", "任务", "计费时段", "输入 / 缓存命中", "输出", "耗时", "费用 / 预占", "状态"],
        d.rows.map((x) => [
          date(x.started_at),
          esc(x.kind),
          x.peak ? "高峰" : "空闲",
          x.tokens_in + " / " + x.tokens_cached,
          x.tokens_out,
          Number(x.duration_ms) / 1000 + " s",
          money(x.amount),
          tag(x.state) + (x.state === "待核对" ? btn("reconcile", "核对费用", x.name, "link") : ""),
        ]),
      );
    return table(
      [
        v === "reports" ? "生成时间" : "时间",
        "任务",
        v === "reports" ? "统计期间" : "点位 / 区域",
        "状态",
        "说明",
        "操作",
      ],
      d.rows.map((x) => [
        date(x.occurred_at),
        esc(x.kind),
        v === "reports" ? esc(x.period || "—") : esc(x.point_label || "—") + small(x.zone || ""),
        tag(x.state),
        esc(x.note || (x.stage === 2 ? "复拍分析" : "—")),
        btn("task", x.state === "待核查" ? "核查" : "查看", x.name, "link"),
      ]),
    );
  }

  function analytics(d, v) {
    const m = d.analysis.summary,
      a = d.analysis;
    const metrics = `<div class="pa-kpis">
 ${card("完成巡检", m.done, "scan", "", "green", `共 ${m.planned} 个任务`)}${card("正常率", percent(m.rate), "shield-check", "", "blue", "含待核查的已分析任务")}
 ${card("疑似预警", m.alarms, "bell", "", "amber", m.pending + " 条待确认")}
 ${card("整改闭环", m.closed, "check", "", "green", m.confirmed + " 条已确认")}
 ${card("需人工核查", m.unknown, "clock", "", "red", m.late + " 条整改逾期")}</div>`;
    const bars = (data) =>
      data.length
        ? `<div class="pa-bars">${data.map(([label, value]) => `<div><span>${esc(label)}</span><meter min="0" max="${Math.max(data[0][1], 1)}" value="${value}"></meter><b>${value}</b></div>`).join("")}</div>`
        : empty("期间没有预警");
    const school = section(
      "学校巡检情况",
      table(
        ["学校", "完成", "正常率", "待确认", "已确认", "已闭环", "误报", "技术异常 / 取消", "预算暂停"],
        a.schools.map((x) => [
          esc(x.company),
          x.done,
          percent(x.rate),
          x.pending,
          x.confirmed,
          x.closed,
          x.false,
          x.errors,
          x.held,
        ]),
      ),
    );
    const compare =
      d.comparison?.length > 1
        ? section(
            "跨校智能问答",
            `<form class="pa-body" data-form="compare">
   ${small("已单独授权 " + d.comparison.length + " 所学校。仅发送匿名统计与问题，请勿填写姓名、校名等信息。")}
   <div class="pa-actions">${field(
     "费用计入",
     select(
       "billing",
       d.comparison.map((x) => [x.id, x.company]),
       d.comparison[0].id,
     ),
   )}
   ${field("巡检问题", input("question", "", "text", 'maxlength="180" required placeholder="哪所学校有逾期整改？"'))}
   <button class="primary" type="submit">分析已授权学校</button></div></form>`,
          )
        : d.comparison
          ? explain("跨校问答需至少两所学校在巡检策略中单独授权。上表始终按您的查看权限统计。")
          : "";
    const trend = section(
      "每日巡检",
      table(
        ["日期", "完成", "正常", "不适用", "预警", "待核查", "异常 / 取消", "预算暂停", "合并提醒"],
        a.days
          .slice()
          .reverse()
          .map((x) => [x.day, x.done, x.normal, x.skipped, x.alarms, x.unknown, x.errors, x.held, x.repeated]),
      ),
    );
    const repeat = section(
      "同一监控点重复确认的问题",
      a.recurring.length
        ? table(
            ["学校", "点位", "类型", "确认次数"],
            a.recurring.map((x) => [esc(x.company), esc(x.point), esc(x.kind), x.count]),
          )
        : empty("没有重复确认的问题"),
    );
    return (
      metrics +
      `<div class="pa-stack">${v === "risk" ? `<div class="pa-split">${section("预警类型 · 不含误报", bars(a.types))}${section("高频区域 · 不含误报", bars(a.zones))}</div>${repeat}` : school + trend}
 ${v === "risk" ? school : ""}${compare}${explain("正常率按正常任务数除以已完成分析的正式任务数计算。待核查计入分母。检查项全部不适用、试测、断线、失败、取消和预算暂停均不参与正常率计算。多路摄像头的预警总数仅用于安排核查。")}</div>`
    );
  }
  function checklist(name, opts, list) {
    return `<div class="pa-picks">${opts.map((x) => tick(name, x[1], list.includes(x[0]), x[0])).join("")}</div>`;
  }
  function settings(d, v) {
    const s = d.settings,
      c = s.config;
    if (v === "cameras")
      return section(
        "本食堂摄像头",
        d.cameras.length
          ? table(
              ["点位名称", "区域", "采集状态", "最近心跳", "巡检状态", "操作"],
              d.cameras.map((p) => [
                esc(p.label) + small("点位 ID " + p.id),
                esc(p.zone),
                tag(p.disabled ? "已停用" : p.state),
                esc(p.seen || "—"),
                tag(p.active ? (p.scheduled ? "已启用" : "时段外") : "未启用"),
                btn("camera", "编辑", p.id, "link") + btn("plan", "采集策略", p.id, "link"),
              ]),
            )
          : empty(
              "接入第一路摄像头",
              "登记后将点位 ID 绑定到学校采集端，再配置识别区域和时间。",
              btn("camera", "接入摄像头", "", "primary", "", "plus"),
              "video",
            ),
        d.cameras.length ? btn("camera", "新增点位", "", "primary", false, "plus") : "",
        "pa-fill",
      );
    if (v === "rules")
      return section(
        "本校检查规则 · " + c.rules.length,
        table(
          ["检查项目", "风险", "检查要求", "区域", "复拍", "状态", "操作"],
          c.rules.map((x) => [
            `<b>${esc(x.title)}</b>`,
            tag(x.risk),
            `<div class="pa-desc">${esc(x.prompt)}</div>`,
            esc(x.zones || "全区域"),
            x.recheck ? "连续两张" : "关闭",
            tag(x.enabled ? "已启用" : "已停用"),
            btn("rule", "编辑", x.id, "link") + btn("trial", "试测", x.id, "link"),
          ]),
        ),
        btn("rule", "新增规则", "", "primary", c.rules.length >= 16, "plus"),
        "pa-fill",
      );
    if (v === "notify")
      return section(
        "站内通知",
        `<form data-form="notify" class="pa-body">
   <b>提醒范围</b>${checklist(
     "notify",
     [...types, "待核查", "预算", "离线"].map((x) => [x, x === "预算" ? "预算达 80% 或不足" : x]),
     c.notify,
   )}
   <b>本校接收人</b>${
     s.recipients.length
       ? checklist(
           "users",
           s.recipients.map((u) => [u.id, u.title + " · " + u.id]),
           c.alert_users,
         )
       : explain("暂无具有本校全部食堂权限的园长或食品安全员。")
   }
   ${explain("通过童健云站内通知提醒，默认不发送。通知不包含照片、人员姓名和外部链接。")}
   <div><button type="submit" class="primary">保存通知设置</button></div></form>`,
      );
    if (v === "usage") {
      const u = d.usage;
      return (
        `<div class="pa-kpis">
    ${card("今日用量", money(u.daily), "wallet", "", "green", "上限 " + money(c.daily))}
    ${card("本月用量", money(u.monthly), "calendar", "", "blue", "上限 " + money(c.monthly))}
    ${card("今日调用", u.calls, "activity", "", "green", u.tokens_in + " 输入 / " + u.tokens_out + " 输出")}
    ${card("本月预占", money(u.pending), "clock", "", "amber")}
    ${card("本月待核对", money(u.unknown), "file-text", "", "red")}</div>` +
        section(
          "全校调用明细",
          explain("按服务端返回的 Token 及费率估算，含预占与待核对。以服务商账单为准。") +
            records(d, v) +
            footer(d),
          go("policy", "设置限额", "link"),
          "pa-fill",
        )
      );
    }
    return `<div class="pa-stack">${section(
      "学校授权与预算",
      `<form data-form="policy" class="pa-body">
 <div class="pa-line">${tag(d.ready ? "DeepSeek 已配置" : "DeepSeek 待配置", d.ready ? "green" : "amber")}${tick("enabled", "启用本校云端巡检", d.enabled)}</div>
 ${small(d.heartbeat ? "巡检后台最近运行　" + d.heartbeat : "暂未收到巡检后台心跳，请先检查调度。")}
 ${explain("学校授权后，仅启用的点位按策略发送检查区域画面与规则至 DeepSeek。画面可能含人员，开启前请核对授权并遮挡无关区域。关闭后停止新调用，已发出的请求无法撤回。")}
 <div class="pa-fields">${field("每日上限（元）", num("daily", c.daily, 1, 100000))}${field("每月上限（元）", num("monthly", c.monthly, 1, 1000000))}
 ${field("临时画面保留天数", num("keep_days", c.keep_days, 1, 30))}${field("同类预警合并间隔（分钟，0 关闭）", num("repeat_minutes", c.repeat_minutes, 0, 180))}</div>
 ${small("设置变更对新任务生效。正式预警和整改证据按原业务档案保存。修改策略会使未发出的旧任务失效。")}
 ${tick("reports", "每日 06:00 自动生成前一日日报，每周一同时生成上周周报", c.reports)}
 ${tick("cross_reports", "允许有管理权限的账号在跨校问答中使用本校匿名汇总", c.cross_reports)}
 ${small("跨校问答需单独确认计费学校，不向 DeepSeek 发送校名、点位名称或图片。")}
 <div class="pa-actions"><button class="primary" type="submit">保存学校策略</button>${d.enabled ? btn("revoke", "立即撤回本校授权", "", "danger") : ""}</div></form>`,
    )}
 ${section(
   "点位巡检策略",
   s.cameras.length
     ? table(
         ["点位", "食堂", "时段", "周期", "变化触发", "状态", "操作"],
         s.cameras.map((p) => {
           const plan = c.cameras[p.id] || s.default_camera;
           return [
             esc(p.label),
             esc(p.canteen),
             esc(plan.start + " — " + plan.end),
             plan.interval + " 秒",
             plan.motion ? "开启" : "关闭",
             tag(p.disabled ? "点位停用" : plan.enabled ? "已启用" : "未启用"),
             btn("plan", "配置", p.id, "link"),
           ];
         }),
       )
     : empty(
         "请先登记摄像头",
         "点位的时段、画面遮挡和检查规则可独立调整。",
         go("cameras", "摄像头管理", "primary"),
       ),
 )}</div>`;
  }
  function trialForm(ready, rule = "") {
    return `<form class="pa-body" data-form="test" data-rule="${esc(rule)}">
  <label class="pa-upload">${icon("image")}<strong>选择 1 至 3 张检查图片</strong>
  ${small("JPEG、PNG、WebP · 每张不超过 2 MB")}
  <input type="file" name="images" accept="image/jpeg,image/png,image/webp" multiple required></label>
  <div class="pa-actions">${btn("demo", "载入合成厨房图", "", "", false, "image")}${small("无需摄像头。示意图仅用于检查流程，不能用于衡量现场准确率。")}</div>
  <div class="pa-previews"></div>
  ${small("三张图按初检、复拍一、复拍二的顺序模拟复拍。请核对图片顺序。")}
  ${tick("consent", "确认已获得授权，仅本次将所选图片交给 DeepSeek 分析并计入本校用量。")}
  ${small("请先移除无关人员及隐私信息。试测不生成预警或整改任务，图片临时保留 1 天。")}
  <div><button class="primary" type="submit" ${ready ? "" : "disabled"}>开始检测</button></div></form>`;
  }
  function render(d, v, q, layout, offset) {
    const ctx = d.sites.find((s) => s.id === d.site),
      overview = !v || v === "live";
    const tools =
      overview && ctx.can.patrol && ctx.can.video
        ? btn(
            "manual",
            "AI 一键巡检",
            "",
            "primary",
            !d.ready || !d.enabled || !d.cameras.some(hasCapture),
            "scan",
          )
        : "";
    const both = ["stats", "risk"].includes(v);
    const list = d.sites.map((s) => [s.id, s.company + " · " + s.title]);
    const main = `<div class="pa-bar"><div class="pa-actions"><h2>${title[v]}</h2>
 ${select("site", both ? [["", "全部授权食堂"], ...list] : list, both && !q.site ? "" : d.site, "学校及食堂")}
 ${!both ? tag(d.enabled ? "已授权" : "云端未启用") : ""}</div>
 <div class="pa-actions">${small("更新 " + d.now.slice(11))}${btn("refresh", "刷新", "", "", false, "refresh-cw")}${tools}</div></div>
 <div class="pa-message" role="status" hidden></div>`;
    let content;
    if (overview) content = home(d, ctx, layout, offset);
    else if (both) content = analytics(d, v);
    else if (d.settings) content = settings(d, v);
    else if (v === "test")
      content = `<div class="pa-stack">${section("单次图片检测", (!d.ready ? explain("请先在 Flow Provider 中配置 DeepSeek。") : "") + trialForm(d.ready && (ctx.can.manage || d.enabled)), ctx.can.manage ? go("rules", "按规则试测", "link") : "")}
  ${section("试测记录", records(d, v) + footer(d))}</div>`;
    else if (v === "reports")
      content = `<div class="pa-stack">${section(
        "DeepSeek 汇总分析",
        `<form class="pa-body" data-form="question">
   ${small("按所选日期分析当前食堂的匿名汇总。日报选 1 天，周报最多选 7 天。记录按统计结束日期查询。")}
   <div class="pa-actions">${input("question", "", "text", 'maxlength="180" required placeholder="例如，本周哪类问题最多？" aria-label="巡检问题"')}
   <button class="primary" type="submit" ${d.enabled && d.ready ? "" : "disabled"}>提问</button></div>${small("提问会发送至 DeepSeek，请勿填写姓名、电话等个人信息。")}</form>`,
        btn("report", "生成日报", "日报", "", !d.enabled || !d.ready) +
          btn("report", "生成周报", "周报", "primary", !d.enabled || !d.ready),
      )}
   ${section("报告与问答记录", records(d, v) + footer(d))}</div>`;
    else content = section(title[v], records(d, v) + footer(d), "", "pa-fill");
    return main + (panels.includes(v) ? filters(d, v, q) : "") + content;
  }

  const save = (label = "保存") =>
    `<div class="pa-dialog-foot">${btn("close", "取消")}<button type="submit" class="primary">${esc(label)}</button></div>`;
  function editCamera(p = {}) {
    return `<form data-form="camera" class="pa-body" data-key="${esc(p.id)}">
 <div class="pa-fields">${field("点位名称", input("label", p.label, "text", 'required maxlength="45" placeholder="例如，分餐间东侧"'))}
 ${field("安装区域", input("zone", p.zone, "text", 'required maxlength="32" placeholder="例如，分餐间"'))}
 ${field("视频平台通道编号", input("channel", p.channel, "text", 'required maxlength="96" ' + (p.id ? "readonly" : "")), true)}</div>
 ${p.id ? explain("上报点位 ID　" + p.id) + tick("disabled", "停用该点位", p.disabled) : ""}
 ${small("与区域监管中心共用摄像头。这里只填写通道编号，视频地址和密码留在学校采集端。")}${save("保存点位")}</form>`;
  }
  function editPlan(p, s) {
    const plan = s.config.cameras[p.id] || s.default_camera;
    return `<form data-form="plan" class="pa-body" data-key="${esc(p.id)}">
 <b>${esc(p.label)} · ${esc(p.zone)}</b>
 ${tick("enabled", "允许在此点位采集", plan.enabled)}
 <div class="pa-fields">
 ${field("开始时间", input("start", plan.start, "time", "required"))}${field("结束时间（同一时间代表全天）", input("end", plan.end, "time", "required"))}
 ${field("巡检间隔（秒）", num("interval", plan.interval, 10, 3600))}${field("静止画面最长间隔（周期数）", num("quiet", plan.quiet, 1, 12))}
 </div>${tick("motion", "画面变化时加拍", plan.motion)}
 <div class="pa-fields">${field("像素变化比例（%）", num("change", plan.change, 1, 100))}${field("变化触发最短间隔（秒）", num("motion_gap", plan.motion_gap, 10, 3600))}</div>
 ${tick("local_motion", "局部灵敏模式（墙角、地面等小范围变化也会触发加拍）", plan.local_motion)}
 ${small("灵敏模式需同时开启画面变化加拍，可能增加用量。")}
 <b>画面保护</b>
 ${small("在图中拖动鼠标或手指划定范围。默认使用合成示意图，可选本机截图作参照，参照图仅在浏览器中显示。")}
 <div class="pa-actions">${select(
   "draw",
   [
     ["crop", "划定检查范围"],
     ["mask", "添加遮挡"],
   ],
   "crop",
   "画面标注",
 )}
 <button type="button" data-undo>撤销遮挡</button><button type="button" data-all>全画面检查</button></div>
 <label class="pa-check">本机参照图<input type="file" name="guide" accept="image/jpeg,image/png,image/webp"></label>
 <div class="pa-crop"><img alt="检查区域参照图" draggable="false" src="/assets/tongjianyun/images/patrol-training.svg?v=20261227.1"><div class="pa-overlay"></div></div>
 <small role="status" class="pa-coords"></small>${small("坐标以画面左上角为原点。依次填写左、上、右、下的百分比。采集端会先遮挡再传输。")}
 ${field("检查范围", input("crop", plan.crop.join(","), "text", "required"))}
 ${field("遮挡区域（每行一组，最多 8 组）", area("masks", plan.masks.map((x) => x.join(",")).join("\n")))}
 <b>适用规则</b>${small("不勾选时自动使用所有已启用且适用该区域的规则。")}
 ${checklist(
   "rules",
   s.config.rules.map((x) => [x.id, x.title + (x.enabled ? "" : " · 已停用")]),
   plan.rule_ids,
 )}
 ${save("保存点位策略")}</form>`;
  }
  function editRule(rule) {
    const x = rule || { enabled: true, risk: "一般", recheck: true };
    return `<form class="pa-body" data-form="rule" data-key="${esc(x.id)}">
 <div class="pa-fields">${field("规则名称", input("label", x.title, "text", 'required maxlength="30"'))}
 ${field("风险等级", select("risk", types, x.risk))}
 ${field("适用区域（留空适用全部，多项用逗号隔开）", input("zones", x.zones, "text", 'maxlength="120"'), true)}
 ${field("检查要求（不包含学校和个人信息）", area("prompt", x.prompt, 180), true)}</div>
 ${tick("recheck", "疑似时连续复拍两张", x.recheck)}${tick("enabled", "启用该规则", x.enabled)}
 ${explain("高风险疑似事件首次发现就生成预警。初检无法判断时自动要求复拍。规则保存后可单独试测。")}
 ${save("保存规则")}</form>`;
  }
  function previewContent(rows, images) {
    return `<div class="pa-shots">${rows
      .map(
        (x) =>
          `<button type="button" data-op="alarm" data-val="${esc(x.id)}">
        ${images[x.id] ? `<img src="data:image/jpeg;base64,${esc(images[x.id])}" alt="预警抓拍">` : small("图片暂不可用")}
        <strong>${esc(x.kind)}</strong>${small(x.label + " · " + x.time.slice(11))}${tag(x.status)}</button>`,
      )
      .join("")}</div>`;
  }

  function taskContent(t, can) {
    const m = t.result;
    const proof = t.frames
      .map(
        (f, i) =>
          `<figure>${f.available ? `<img data-frame="${i}" alt="正在载入检查图片">` : small("图片已到期")}<figcaption>第 ${i + 1} 张 · ${esc(f.at)}</figcaption></figure>`,
      )
      .join("");
    const tests = (m.rounds || [])
      .map((rows, i) =>
        section(
          i ? "连续复查" : "检查结果",
          rows
            .map(
              (row) =>
                `<div class="pa-result"><b>${esc(t.checks.find((x) => x.id === row.id)?.title)} ${tag(row.status)}</b>${row.frame ? small("依据第 " + row.frame + " 张") : ""}<p>${esc(row.reason)}</p>${["疑似", "无法判断"].includes(row.status) ? small(row.advice) : ""}</div>`,
            )
            .join(""),
        ),
      )
      .join("");
    const comparison = m.labels
      ? section(
          "已授权学校 · 代号仅用于本次分析",
          table(
            ["代号", "学校", "完成", "待确认", "已确认", "逾期"],
            Object.entries(m.labels).map(([k, v]) => {
              const x = m.facts.各校[k];
              return [esc(k), esc(v), x.done, x.pending, x.confirmed, x.late];
            }),
          ),
        )
      : "";
    const facts = m.facts
      ? section(
          "分析依据",
          `<div class="pa-facts">${Object.entries(m.facts)
            .filter(([k]) => k !== "各校")
            .map(([k, value]) =>
              block(
                k,
                typeof value === "object"
                  ? Object.entries(value)
                      .map(([a, b]) => a + " " + b)
                      .join("、") || "无"
                  : value,
              ),
            )
            .join("")}</div>`,
        )
      : "";
    const report = m.summary
      ? section("DeepSeek 分析建议", `<p class="pa-prose">${esc(m.summary)}</p>`, btn("print", "打印"))
      : "";
    const links = Object.entries(m.alarms || {})
      .map(([id, alarm]) =>
        btn("alarm", "查看预警 · " + (t.checks.find((x) => x.id === id)?.title || ""), alarm, "link"),
      )
      .join("");
    const available = t.frames.flatMap((f, i) =>
      f.available ? [[String(i + 1), "第 " + (i + 1) + " 张 · " + f.at]] : [],
    );
    const resolve =
      t.state === "待核查" && can.handle
        ? `<form class="pa-body" data-form="resolve"><b>人工核查</b>
 ${!available.length ? small("原图已到期，仍可记录人工核查结果。") : ""}
 ${field("处置", select("rule", [["", "记录核查结果并结束核查"], ...t.checks.filter((x) => available.length && !m.alarms?.[x.id]).map((x) => [x.id, "转预警 · " + x.title])]))}
 ${available.length && t.frames.length > 1 ? field("转预警时采用的证据", select("frame", available, available[0][0])) : ""}
 ${field("核查说明", area("note"))}<button type="submit" class="primary">提交核查</button></form>`
        : "";
    return `<div class="pa-body"><div class="pa-line"><h3>${esc(t.kind)} ${tag(t.state)}</h3>${date(t.occurred_at)}</div>
 ${small([t.zone, t.point_label, t.note].filter(Boolean).join(" · "))}
 ${t.costs.length ? small(t.costs.map((x) => `${x.state} · 输入 ${x.tokens_in} / 输出 ${x.tokens_out} · ${Number(x.duration_ms) / 1000} 秒`).join("　")) : ""}
 ${pending.includes(t.state) ? explain(t.state === "待复拍" ? "等待同一摄像头连续复拍，超过时限转人工核查。" : "任务状态会自动刷新，可以关闭后查看。") : ""}
 ${proof ? `<div class="pa-images">${proof}</div>` : ""}${links}${comparison}${facts}${report}${tests}
 ${m.manual ? explain("人工核查 · " + m.manual.at + " · " + m.manual.note) : ""}${resolve}</div>`;
  }
  function alarmContent(x, ctx, today) {
    const history = (x.history || [])
      .map((h) => `<li><b>${esc(h.action)}</b> ${esc(h.note)}${small(h.at + " · " + h.by)}</li>`)
      .join("");
    const controls = x.actions.length
      ? `<form data-form="decision" class="pa-body">
 ${
   x.actions.some((k) => k.includes("整改"))
     ? `<div class="pa-fields">
 ${field("下发责任人", select("assignee", [["", "请选择责任人"], ...(x.candidates || []).map((p) => [p.value, p.label || p.value])]))}
 ${field("整改期限", input("due", today, "date", `min="${today}"`))}</div>`
     : ""
 }
 ${field("办理说明（误报、退回、通过时必填）", area("note"))}
 <div class="pa-dialog-foot">${x.actions.map((v) => `<button type="submit" value="${v}" ${["误报", "退回"].includes(v) ? 'class="danger"' : 'class="primary"'} disabled>${v}</button>`).join("")}</div></form>`
      : "";
    return `<div class="pa-body"><div class="pa-line"><h3>${esc(x.kind)} ${tag(x.severity)}</h3>${tag(x.status)}</div>
 <div class="pa-facts">${block("发生时间", x.time)}${block("安装区域", x.zone + " · " + x.label)}${block("最近发现", x.recent)}${block("合并提醒", x.repeated + " 次")}</div>
 ${
   x.images
     ? `<div class="pa-images"><figure><img data-proof="抓拍" alt="正在载入抓拍图片"><figcaption>抓拍图片</figcaption></figure>
 ${x.evidence ? '<figure><img data-proof="整改" alt="正在载入整改图片"><figcaption>整改证据</figcaption></figure>' : ""}</div>
 ${(x.observations || []).map((o) => `<div class="pa-result">${tag(o.status)} ${esc(o.reason)}${small(o.advice)}</div>`).join("")}
 <div class="pa-actions">${btn("task", "巡检记录", x.task, "link")}${x.evidence && ctx.can.patrol && (ctx.can.review || ctx.can.handle) ? btn("compare", "AI 整改对比") : ""}</div>
 ${x.finding ? explain("整改责任人 " + x.owner + " · 期限 " + x.due + (x.rectification ? " · " + x.rectification : "") + (x.review_note ? " · " + x.review_note : "")) : ""}
 ${history ? `<ol class="pa-timeline">${history}</ol>` : ""}
 ${
   x.can_submit
     ? `<form data-form="fix" class="pa-body">${field("整改说明", area("note"))}<input name="images" type="file" accept="image/jpeg,image/png,image/webp" required><div class="pa-previews"></div>
 <button type="submit" class="primary">提交整改</button></form>`
     : ""
 }${controls}`
     : explain("当前账号无图片调阅及处置权限。")
 }</div>`;
  }
  async function fileData(input, max) {
    const files = Array.from(input.files || []);
    if (
      !files.length ||
      files.length > max ||
      files.some((x) => x.size > 2097152 || !["image/png", "image/jpeg", "image/webp"].includes(x.type))
    )
      throw Error("请提交 1 至 " + max + " 张 JPEG、PNG 或 WebP 图片，每张不超过 2 MB。");
    return Promise.all(
      files.map(
        (file) =>
          new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onerror = () => reject(Error("图片读取失败"));
            reader.onload = () => resolve(reader.result);
            reader.readAsDataURL(file);
          }),
      ),
    );
  }
  function mountRegions(form) {
    const box = form.querySelector(".pa-crop"),
      image = box.querySelector("img"),
      overlay = box.querySelector(".pa-overlay");
    const prompt = form.querySelector(".pa-coords"),
      { masks, crop, guide, draw } = form.elements;
    function region(coords, cls) {
      const [left, top, right, bottom] = coords;
      const el = document.createElement("span");
      el.className = "pa-" + cls;
      Object.assign(el.style, {
        left: left + "%",
        top: top + "%",
        width: right - left + "%",
        height: bottom - top + "%",
      });
      overlay.append(el);
    }
    function paint(temp) {
      overlay.replaceChildren();
      try {
        const areas = parseRects(crop.value),
          hidden = parseRects(masks.value);
        if (areas.length !== 1 || hidden.length > 8) throw Error("请划定一个检查范围，最多八个遮挡区。");
        region(areas[0], "region");
        for (const rect of hidden) region(rect, "mask");
        if (temp) region(temp, "draft");
        prompt.textContent = temp
          ? "当前选择　" + temp.join(", ")
          : "绿色框内为检查区域，已遮挡 " + hidden.length + " 处。";
      } catch (err) {
        prompt.textContent = err.message;
      }
    }
    form.querySelector("[data-all]").onclick = () => {
      crop.value = "0,0,100,100";
      paint();
    };
    form.querySelector("[data-undo]").onclick = () => {
      masks.value = masks.value
        .trim()
        .split(/\n|;|；/)
        .slice(0, -1)
        .join("\n");
      paint();
    };
    guide.onchange = async () => {
      try {
        const src = guide.files.length
          ? (await fileData(guide, 1))[0]
          : "/assets/tongjianyun/images/patrol-training.svg?v=20261227.1";
        image.src = src;
        await image.decode();
        paint();
      } catch {
        prompt.textContent = "请选用不超过 2 MB 的有效截图。";
      }
    };
    let start = null;
    function coord(e) {
      const rect = box.getBoundingClientRect();
      return [
        Math.min(100, Math.max(0, (100 * (e.clientX - rect.left)) / rect.width)),
        Math.min(100, Math.max(0, (100 * (e.clientY - rect.top)) / rect.height)),
      ];
    }
    function selection(e) {
      const end = coord(e);
      return [
        Math.floor(Math.min(start[0], end[0])),
        Math.floor(Math.min(start[1], end[1])),
        Math.ceil(Math.max(start[0], end[0])),
        Math.ceil(Math.max(start[1], end[1])),
      ];
    }
    box.onpointerdown = (e) => {
      if (e.button !== 0 || !e.isPrimary) return;
      e.preventDefault();
      start = coord(e);
      box.setPointerCapture(e.pointerId);
    };
    box.onpointermove = (e) => {
      if (start && e.isPrimary) paint(selection(e));
    };
    box.onpointercancel = () => {
      start = null;
      paint();
    };
    box.onpointerup = (e) => {
      if (!start || !e.isPrimary) return;
      const rect = selection(e);
      start = null;
      if (rect[2] - rect[0] < 2 || rect[3] - rect[1] < 2) {
        paint();
        return;
      }
      if (draw.value === "crop") crop.value = rect.join(",");
      else if (masks.value.trim().split(/\n|;|；/).length >= 8) {
        paint();
        prompt.textContent = "最多添加八处遮挡。";
        return;
      } else masks.value = [masks.value.trim(), rect.join(",")].filter(Boolean).join("\n");
      paint();
    };
    crop.oninput = masks.oninput = () => paint();
    paint();
  }
  if (typeof module !== "undefined" && module.exports)
    module.exports = {
      tab,
      percent,
      money,
      parseRects,
      esc,
      render,
      taskContent,
      previewContent,
      alarmContent,
      editPlan,
    };
  if (typeof frappe === "undefined") return;

  function setup(wrapper) {
    const page = frappe.ui.make_app_page({ parent: wrapper, title: "AI 智能巡检中心", single_column: true });
    const guide = frappe.tjySuite?.setupGuide?.(page, PAGE);
    if (guide) {
      wrapper.patrolShow = guide;
      return;
    }
    const root = document.createElement("main");
    root.className = "tjy-patrol";
    const dialog = document.createElement("dialog");
    dialog.className = "tjy-patrol pa-drawer";
    page.main.empty().append(root, dialog);
    let d,
      ctx,
      query = {},
      view = "",
      layout = 4,
      offset = 0,
      serial = 0,
      detailId = 0,
      busy = false,
      streams = [],
      refreshTimer,
      detailTimer,
      record;
    function active() {
      return frappe.get_route()[0] === PAGE;
    }
    const call = async (method, args = {}, type = "POST") => {
      const rep = await frappe.call({ method: API + method, type, args, freeze: false });
      if (rep.exc) throw Error("操作未完成，请刷新确认。");
      return rep.message;
    };
    function message(v, bad = false) {
      const target = (dialog.open ? dialog : root).querySelector(".pa-message");
      if (target) {
        target.textContent = v;
        target.classList.toggle("pa-error", bad);
        target.hidden = false;
      }
    }
    function fail(err) {
      message(err instanceof Error ? err.message : "操作未完成，请核对权限和输入。", true);
    }
    function close() {
      clearTimeout(detailTimer);
      detailId++;
      if (dialog.open) dialog.close();
      dialog.replaceChildren();
      record = null;
    }
    function show(heading, html) {
      clearTimeout(detailTimer);
      detailId++;
      dialog.innerHTML = `<header><h2>${esc(heading)}</h2>${btn("close", "关闭")}</header><div class="pa-message" role="alert" hidden></div><article>${html}</article>`;
      if (!dialog.open) dialog.showModal();
      return detailId;
    }
    function stop() {
      const old = streams;
      streams = [];
      old.forEach((s) => s.halt?.("已结束"));
    }
    async function play() {
      stop();
      if (!ctx.can.live || !d.gateway || document.hidden) return;
      const held = streams,
        site = ctx.id,
        start = Date.now(),
        nodes = Array.from(root.querySelectorAll(".pa-screen"));
      if (!nodes.length) return;
      const items = nodes
        .map((n) => d.cameras.find((p) => p.id === n.dataset.camera))
        .map(({ id, version }) => ({ id, version }));
      await frappe.require("/assets/tongjianyun/js/camera_session.js?v=20261227.js");
      if (held !== streams) return;
      const tickets = await call("api.play", { site, items: JSON.stringify(items) });
      if (held !== streams || !active()) return;
      for (const node of nodes) {
        const video = node.querySelector("video"),
          tip = node.querySelector(".pa-feed"),
          label = tip.querySelector("span");
        const stream = tickets.find((s) => s.id === node.dataset.camera);
        if (!stream?.url) {
          label.textContent = "未取得视频，请核对通道";
          continue;
        }
        const slot = { video, control: new AbortController() };
        held.push(slot);
        function report(result) {
          call("api.playback", { site, log: stream.log, result }).catch(() => {});
        }
        slot.halt = (text) => {
          if (slot.control.signal.aborted) return;
          clearTimeout(slot.timeout);
          slot.control.abort();
          if (slot.resource)
            fetch(slot.resource, {
              method: "DELETE",
              credentials: "omit",
              redirect: "error",
              referrerPolicy: "no-referrer",
            }).catch(() => {});
          slot.peer?.close();
          video.onerror = null;
          video.onplaying = null;
          video.pause();
          video.srcObject = null;
          video.removeAttribute("src");
          video.load();
          tip.hidden = false;
          label.textContent = text;
        };
        slot.fail = () => {
          if (!slot.control.signal.aborted) {
            report("播放失败");
            slot.halt("通道或视频格式不可用");
          }
        };
        video.onerror = slot.fail;
        video.onplaying = () => {
          tip.hidden = true;
          if (!slot.started) {
            slot.started = true;
            report("开始播放");
          }
        };
        slot.timeout = setTimeout(
          () => {
            slot.halt("调阅凭证已到期");
            if (held === streams && active() && !document.hidden) play().catch(fail);
          },
          Math.max(0, stream.ttl * 1000 - (Date.now() - start) - 1500),
        );
        label.textContent = "连接中…";
        window.tjyConnectCamera(slot, stream).catch(slot.fail);
      }
    }
    function nextRefresh() {
      clearTimeout(refreshTimer);
      if (!active() || !["", "live", "tasks", "records", "alarms", "follow", "reports", "test"].includes(view))
        return;
      if (["reports", "test"].includes(view) && !d?.rows.some((x) => pending.includes(x.state))) return;
      refreshTimer = setTimeout(
        () => {
          if (!active() || !d) return;
          if (
            busy ||
            dialog.open ||
            document.hidden ||
            root.querySelector("form:focus-within") ||
            root.querySelector('[type="file"]')?.files?.length
          )
            return nextRefresh();
          refresh(true);
        },
        ["", "live"].includes(view) ? 15000 : 10000,
      );
    }
    async function refresh(quiet = false) {
      const pos = ++serial;
      if (!quiet) {
        clearTimeout(refreshTimer);
        stop();
        close();
        root.innerHTML = empty("正在载入巡检信息…");
      }
      try {
        const v = tab(frappe.get_route());
        if (view !== v) {
          query = { site: query.site || d?.site || "" };
          offset = 0;
        }
        view = v;
        if (!panels.includes(view)) {
          query = { site: query.site || "" };
        }
        const data = await call("api.board", { ...query, view }, "GET");
        if (pos !== serial || !active()) return;
        if (quiet && (dialog.open || busy || root.querySelector("form:focus-within"))) return nextRefresh();
        const old = d;
        const same =
          quiet &&
          ["", "live"].includes(view) &&
          old?.site === data.site &&
          old?.gateway === data.gateway &&
          JSON.stringify(old.cameras?.map((c) => [c.id, c.version, c.active, c.state, c.scheduled])) ===
            JSON.stringify(data.cameras?.map((c) => [c.id, c.version, c.active, c.state, c.scheduled]));
        d = data;
        if (!["risk", "stats"].includes(view)) query.site = d.site;
        ctx = d.sites.find((x) => x.id === d.site);
        if (offset >= d.cameras?.filter((x) => !x.disabled).length) offset = 0;
        const html = render(d, view, query, layout, offset);
        if (same) {
          const clone = document.createElement("div");
          clone.innerHTML = html;
          const previous = root.querySelector(".pa-monitor");
          if (previous) {
            root.querySelector(".pa-kpis").replaceWith(clone.querySelector(".pa-kpis"));
            root.querySelector(".pa-bar").replaceWith(clone.querySelector(".pa-bar"));
            root.querySelector(".pa-feed-list").replaceWith(clone.querySelector(".pa-feed-list"));
            root.querySelector(".pa-footnote").replaceWith(clone.querySelector(".pa-footnote"));
            root.querySelector(".pa-banner")?.remove();
            if (clone.querySelector(".pa-banner"))
              root.querySelector(".pa-kpis").after(clone.querySelector(".pa-banner"));
          }
        } else {
          stop();
          const scroll = root.querySelector(".pa-scroll")?.scrollTop;
          root.innerHTML = html;
          if (quiet && scroll && root.querySelector(".pa-scroll"))
            root.querySelector(".pa-scroll").scrollTop = scroll;
        }
        nextRefresh();
      } catch (err) {
        if (pos !== serial) return;
        stop();
        d = null;
        root.innerHTML = empty(
          "无法加载巡检信息",
          "请核对学校、食堂、巡检菜单权限或网络。",
          btn("refresh", "重新加载", "", "primary"),
        );
      }
    }
    function goTo(path) {
      if (path === view) return refresh();
      return path ? frappe.set_route(PAGE, path) : frappe.set_route(PAGE);
    }
    async function openTask(id, repeat = false, site = ctx.id) {
      const ticket = repeat ? detailId : show("巡检详情", empty("正在读取…"));
      const t = await call("api.detail", { site, task_id: id }, "GET");
      if (detailId !== ticket || !active()) return;
      record = t;
      const current = show(t.kind + " · 巡检详情", taskContent(t, ctx.can));
      if (pending.includes(t.state)) {
        detailTimer = setTimeout(() => {
          if (dialog.open && detailId === current) openTask(id, true, site).catch(fail);
        }, 3000);
      } else {
        await Promise.all(
          Array.from(dialog.querySelectorAll("[data-frame]")).map(async (img) => {
            const body = await call("api.image", { site, task_id: id, index: img.dataset.frame });
            if (current === detailId) img.src = "data:image/jpeg;base64," + body;
          }),
        );
      }
    }
    async function openAlarm(id) {
      const ticket = show("预警详情", empty("正在读取…"));
      const site = ctx.id;
      const x = await call("alerts.detail", { site, alarm: id }, "GET");
      if (detailId !== ticket || !active()) return;
      record = x;
      const current = show("预警详情", alarmContent(x, ctx, d.today));
      await Promise.all(
        Array.from(dialog.querySelectorAll("[data-proof]")).map(async (img) => {
          const body = await call("alerts.picture", {
            site,
            alarm: id,
            version: x.version,
            kind: img.dataset.proof,
          });
          if (current !== detailId) return;
          img.src = "data:image/jpeg;base64," + body;
          await img.decode();
        }),
      );
      if (current === detailId)
        dialog
          .querySelectorAll('[data-form="decision"] button[type="submit"]')
          .forEach((b) => (b.disabled = false));
    }
    async function savePolicy(cfg, enabled = d.enabled) {
      const site = ctx.id,
        revision = d.settings.revision;
      let approved = "";
      if (
        enabled &&
        (!d.enabled ||
          JSON.stringify(cfg.cameras) !== JSON.stringify(d.settings.config.cameras) ||
          (cfg.cross_reports && !d.settings.config.cross_reports))
      ) {
        if (
          !window.confirm(
            "确认本校有权将启用点位的检查图片与规则发送至 DeepSeek 进行付费分析？请先确认隐私遮挡与接收范围。",
          )
        )
          return;
        approved = "本校同意发送巡检图片至DeepSeek";
      }
      if (
        !enabled &&
        d.enabled &&
        !window.confirm("确认关闭本校云端巡检？所有点位将停止新分析，已发送的请求无法撤回。")
      )
        return;
      await call("access.save_policy", {
        site,
        config: JSON.stringify(cfg),
        revision,
        enabled: enabled ? 1 : 0,
        consent: approved,
      });
      await refresh();
      message("已保存本校设置。");
    }
    function selectedPeriod() {
      const fields = root.querySelector('form[data-form="filter"]').elements;
      const start = fields.start.value,
        end = fields.end.value;
      if (!start || !end || end < start || end > d.today || Date.parse(end) - Date.parse(start) >= 93 * 86400000)
        throw Error("请选截至今天、最长 93 天的日期范围。");
      return { start, end };
    }
    async function report(kind, question = "") {
      const { start, end } = selectedPeriod();
      if (kind === "日报" && start !== end) throw Error("请先选择同一天并查询。");
      if (kind === "周报" && (Date.parse(end) - Date.parse(start)) / 86400000 > 6)
        throw Error("请先选择最多七天并查询。");
      if (
        !window.confirm(
          "确认提交 " +
            start +
            " 至 " +
            end +
            " 的汇总数据" +
            (question ? "和问题" : "") +
            "进行 DeepSeek 分析？本次调用计入学校预算。",
        )
      )
        return;
      const id = await call("reports.generate", { site: ctx.id, kind, start, end, question });
      query = { ...query, start, end, page: 1 };
      return openTask(id);
    }
    async function loadIllustration(form) {
      const img = new Image();
      img.src = "/assets/tongjianyun/images/patrol-training.svg?v=20261227.1";
      try {
        await img.decode();
      } catch {
        throw Error("合成图载入失败，请刷新后再试。");
      }
      const canvas = document.createElement("canvas");
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      canvas.getContext("2d").drawImage(img, 0, 0);
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
      if (!blob || !form.isConnected) return;
      const items = new DataTransfer();
      items.items.add(new File([blob], "合成厨房试测.png", { type: "image/png" }));
      form.elements.images.files = items.files;
      form.elements.images.dispatchEvent(new Event("change", { bubbles: true }));
    }
    async function operate(act, val) {
      if (act === "close") {
        close();
        if (["tasks", "reports", "test", "records", "alarms", "false", "follow"].includes(view)) await refresh();
        return;
      }
      if (act === "preview" && ctx.can.images && d.rows.length) {
        const rows = d.rows.slice(0, 8);
        const ticket = show("最新预警抓拍", empty("正在读取…"));
        const images = await call("alerts.previews", {
          site: ctx.id,
          alarms: JSON.stringify(rows.map((x) => x.id)),
        });
        if (detailId === ticket && active()) show("最新预警抓拍", previewContent(rows, images));
        return;
      }
      if (act === "go") return goTo(val);
      if (act === "refresh") return refresh();
      if (act === "page") {
        query.page = d.page + Number(val);
        return refresh();
      }
      if (act === "range") {
        const date = new Date(d.today + "T00:00:00Z");
        const ago = (n) => new Date(date.getTime() - n * 86400000).toISOString().slice(0, 10);
        query = {
          ...query,
          page: 1,
          start: ago(val === "prev" ? 1 : val === "week" ? (date.getUTCDay() + 6) % 7 : 6),
          end: ago(val === "prev" ? 1 : 0),
        };
        return refresh();
      }
      if (act === "clear") {
        query = { site: query.site };
        return refresh();
      }
      if (act === "full") {
        const block = root.querySelector(".pa-monitor");
        if (document.fullscreenElement) return document.exitFullscreen();
        return block.requestFullscreen();
      }
      if (act === "layout" || act === "switch") {
        if (act === "layout") {
          layout = Number(val);
          offset = 0;
        } else {
          offset += layout;
          if (offset >= d.cameras.filter((c) => !c.disabled).length) offset = 0;
        }
        const resume = streams.length > 0;
        stop();
        root.innerHTML = render(d, view, query, layout, offset);
        if (resume) return play();
        return;
      }
      if (act === "play") return play();
      if (act === "revoke") {
        if (!window.confirm("立即停止本校所有点位的云端巡检？已发送至 DeepSeek 的请求无法撤回。")) return;
        await call("access.revoke", { site: ctx.id, revision: d.settings.revision });
        await refresh();
        message("已撤回本校云端巡检授权。");
        return;
      }
      if (act === "manual") {
        if (
          !window.confirm(
            val
              ? "向该摄像头发送即时抓拍请求？"
              : "向本食堂所有已启用且就绪的摄像头发送即时抓拍请求？费用计入本校预算。",
          )
        )
          return;
        const ret = await call("capture.request", { site: ctx.id, camera: val });
        if (ret.tasks.length === 1 && !ret.skipped.length) return openTask(ret.tasks[0]);
        message("已请求 " + ret.tasks.length + " 路。" + ret.skipped.join("，") + " 查看巡检任务可跟踪进度。");
        return;
      }
      if (act === "task") return openTask(val);
      if (act === "alarm") return openAlarm(val);
      if (act === "report") return report(val);
      if (act === "print") return window.print();
      if (act === "compare") {
        if (!window.confirm("确认已获授权，将原预警和整改照片发送给 DeepSeek 辅助复核？仍需人工给出复核结论。"))
          return;
        return openTask(
          await call("alerts.compare", { site: ctx.id, alarm: record.id, version: record.version, consent }),
        );
      }
      const s = d.settings;
      if (act === "camera")
        return show(val ? "编辑摄像头" : "新增摄像头", editCamera(s.cameras.find((c) => c.id === val)));
      if (act === "plan") {
        show(
          "点位巡检策略",
          editPlan(
            s.cameras.find((c) => c.id === val),
            s,
          ),
        );
        return mountRegions(dialog.querySelector('form[data-form="plan"]'));
      }
      if (act === "rule")
        return show(val ? "编辑检查规则" : "新增检查规则", editRule(s.config.rules.find((x) => x.id === val)));
      if (act === "trial")
        return show(s.config.rules.find((x) => x.id === val).title + " · 试测", trialForm(d.ready, val));
      if (act === "reconcile")
        return show(
          "核对服务商账单",
          `<form class="pa-body" data-form="reconcile" data-key="${esc(val)}">${field("实际扣费（元）", input("amount", "", "number", 'required min="0" max="20" step="0.00000001"'))}${field("核对依据（不填写密钥）", input("proof", "", "text", 'maxlength="100" required'))}${save("确认费用")}</form>`,
        );
    }

    async function submit(form, submitter) {
      const { form: mode, key, rule } = form.dataset;
      const data = new FormData(form),
        g = (k) => String(data.get(k) || "").trim(),
        both = (k) => data.getAll(k),
        checked = (k) => data.has(k),
        n = (k) => Number(g(k));
      const site = ctx.id,
        s = d.settings,
        c = s ? JSON.parse(JSON.stringify(s.config)) : null;
      if (mode === "filter") {
        query = { ...Object.fromEntries(data), site: query.site, page: 1 };
        return refresh();
      }
      if (mode === "compare") {
        const { start, end } = selectedPeriod();
        const billing = d.comparison.find((x) => x.id === g("billing"));
        if (
          !billing ||
          !window.confirm(
            "确认向 DeepSeek 发送 " +
              start +
              " 至 " +
              end +
              " 共 " +
              d.comparison.length +
              " 所学校的匿名统计与问题？本次费用计入" +
              billing.company +
              "的巡检预算。",
          )
        )
          return;
        const id = await call("reports.compare", {
          site: billing.id,
          start,
          end,
          question: g("question"),
        });
        return openTask(id, false, billing.id);
      }
      if (mode === "question") return report("问答", g("question"));
      if (mode === "reconcile") {
        await call("budget.reconcile", { site, record: key, amount: g("amount"), proof: g("proof") });
        return refresh();
      }
      if (mode === "camera") {
        const p = s.cameras.find((x) => x.id === key);
        await call("access.save_camera", {
          site,
          camera: key || "",
          label: g("label"),
          zone: g("zone"),
          channel: g("channel"),
          disabled: checked("disabled") ? 1 : 0,
          version: p?.version || "",
        });
        await refresh();
        message("点位已保存。请绑定采集端，并配置点位策略。");
        return;
      }
      if (mode === "plan") {
        const crop = parseRects(g("crop"));
        if (crop.length !== 1) throw Error("需要一组完整的检查区域。");
        c.cameras[key] = {
          enabled: checked("enabled"),
          start: g("start"),
          end: g("end"),
          interval: n("interval"),
          quiet: n("quiet"),
          motion: checked("motion"),
          change: n("change"),
          motion_gap: n("motion_gap"),
          local_motion: checked("local_motion"),
          rule_ids: both("rules"),
          crop: crop[0],
          masks: parseRects(g("masks")),
        };
        return savePolicy(c);
      }
      if (mode === "notify") {
        c.alert_users = both("users");
        c.notify = both("notify");
        return savePolicy(c);
      }
      if (mode === "policy") {
        for (const k of ["daily", "monthly", "keep_days", "repeat_minutes"]) c[k] = n(k);
        c.reports = checked("reports");
        c.cross_reports = checked("cross_reports");
        return savePolicy(c, checked("enabled"));
      }
      if (mode === "rule") {
        const id = key || "custom_" + crypto.randomUUID().replaceAll("-", "");
        const x = {
          id,
          title: g("label"),
          risk: g("risk"),
          zones: g("zones"),
          prompt: g("prompt"),
          recheck: checked("recheck"),
          enabled: checked("enabled"),
        };
        if (!x.prompt) throw Error("请填写检查要求。");
        if (key) c.rules = c.rules.map((y) => (y.id === key ? x : y));
        else c.rules.push(x);
        return savePolicy(c);
      }
      if (mode === "test") {
        if (!checked("consent")) throw Error("请先确认本次测试的图片授权。");
        const frames = (await fileData(form.elements.images, 3)).map((x) => x.split(",")[1]);
        const args = { site, consent, frames: JSON.stringify(frames) };
        if (rule) args.rule = JSON.stringify(s.config.rules.find((x) => x.id === rule));
        const task = await call("capture.test_image", args);
        form.reset();
        form.querySelector(".pa-previews").replaceChildren();
        return openTask(task);
      }
      if (mode === "resolve") {
        if (!g("note")) throw Error("请填写人工核查说明。");
        await call("alerts.resolve", {
          site,
          task_id: record.name,
          version: record.version,
          note: g("note"),
          rule_id: g("rule"),
          frame: g("frame") || "1",
        });
        return refresh();
      }
      if (mode === "decision" || mode === "fix") {
        const args = { site, alarm: record.id, version: record.version, note: g("note") };
        if (mode === "fix") {
          if (!args.note) throw Error("请填写整改说明。");
          args.image = (await fileData(form.elements.images, 1))[0].split(",")[1];
          await call("alerts.submit", args);
        } else {
          args.action = submitter?.value;
          if (!record.actions.includes(args.action)) return;
          if (["通过", "退回", "误报"].includes(args.action) && !args.note)
            throw Error("请填写误报原因或复核意见。");
          if (args.action.includes("整改") && (!g("assignee") || !g("due")))
            throw Error("请指定整改责任人与期限。");
          if (!window.confirm("确认办理「" + args.action + "」？")) return;
          await call("alerts.handle", { ...args, due: g("due"), assignee: g("assignee") });
        }
        await refresh();
        message("处置进度已更新。");
      }
    }
    async function safe(fn) {
      if (busy) return;
      busy = true;
      root.setAttribute("aria-busy", "true");
      dialog.setAttribute("aria-busy", "true");
      try {
        await fn();
      } catch (err) {
        fail(err);
      } finally {
        busy = false;
        root.removeAttribute("aria-busy");
        dialog.removeAttribute("aria-busy");
      }
    }
    for (const el of [root, dialog]) {
      el.addEventListener("click", (e) => {
        const button = e.target.closest("[data-op]");
        if (button && !button.disabled)
          safe(() =>
            button.dataset.op === "demo"
              ? loadIllustration(button.form)
              : operate(button.dataset.op, button.dataset.val),
          );
        if (e.target.matches(".pa-images img[src]")) e.target.classList.toggle("pa-zoom");
      });
      el.addEventListener("submit", (e) => {
        e.preventDefault();
        safe(() => submit(e.target, e.submitter));
      });
      el.addEventListener("change", async (e) => {
        if (e.target.name === "site") {
          query = { site: e.target.value };
          offset = 0;
          await refresh();
        }
        if (e.target.name === "images") {
          const agreement = e.target.form.elements.consent;
          if (agreement) agreement.checked = false;
          const preview = e.target.form.querySelector(".pa-previews");
          preview.replaceChildren();
          if (!e.target.files.length) return;
          try {
            const imgs = await fileData(e.target, e.target.multiple ? 3 : 1);
            for (const src of imgs) {
              const img = new Image();
              img.src = src;
              img.alt = "待检测图片";
              preview.append(img);
            }
          } catch (err) {
            e.target.value = "";
            fail(err);
          }
        }
      });
    }
    dialog.addEventListener("cancel", (e) => {
      e.preventDefault();
      if (!busy) safe(() => operate("close"));
    });
    const refreshHint = () => {
      if (active() && d && !view && !busy && !dialog.open && !document.hidden) refresh(true);
    };
    function leave() {
      serial++;
      clearTimeout(refreshTimer);
      stop();
      close();
      root.replaceChildren();
      query = {};
      d = ctx = null;
      view = "";
      offset = 0;
      frappe.realtime.off("tjy_patrol_refresh", refreshHint);
    }
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) stop();
      else if (active()) refreshHint();
    });
    wrapper.patrolShow = () => {
      const terminalSite = new URLSearchParams(location.search).get("terminal_site");
      if (terminalSite && !query.site) query = {site:terminalSite};
      if (frappe.tjyIntelligenceSource?.page === "ai-patrol") {
        const { site, day } = frappe.tjyIntelligenceSource;
        view = tab(frappe.get_route());
        query = view === "alarms" ? { site, start: day, end: day } : { site };
        delete frappe.tjyIntelligenceSource;
      }
      frappe.realtime.off("tjy_patrol_refresh", refreshHint);
      frappe.realtime.on("tjy_patrol_refresh", refreshHint);
      refresh();
    };
    frappe.router.on("change", () => {
      if (!active()) leave();
    });
  }
  frappe.pages[PAGE].on_page_load = setup;
  frappe.pages[PAGE].on_page_show = (wrapper) => wrapper.patrolShow();
})();
