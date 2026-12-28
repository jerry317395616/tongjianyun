(() => {
  "use strict";
  const PAGE = "ai-center",
    labels = {
      "": "智能总览",
      agents: "数字员工管理",
      abilities: "岗位与能力",
      tasks: "智能任务",
      runs: "执行记录",
      scenario: "业务推演",
      menu: "食谱优化",
      stock: "采购与库存优化",
      cost: "经营与成本分析",
      check: "多源数据核验",
      funds: "膳食经费审计",
      risk: "综合风险分析",
      trace: "应急事件追溯",
      report: "智能监管报告",
      knowledge: "知识库",
      experience: "业务经验库",
      feedback: "持续优化建议",
      scenes: "自动化场景",
      schedule: "定时任务",
      rules: "触发规则",
      services: "AI 服务配置",
      tools: "工具与权限",
      usage: "用量与费用",
      audit: "授权与审计",
    },
    API = "tongjianyun.tongjianyun_intelligence.api.";
  const esc = (x) => frappe.utils.escape_html(String(x ?? "—"));
  const icon = (name, size = "sm") => frappe.utils.icon(name, size);
  const button = (text, cmd, id = "", primary = false) =>
    `<button type="button" data-cmd="${cmd}" data-id="${esc(id)}" class="${primary ? "ac-main" : ""}">${esc(text)}</button>`;
  const go = (tab, title = labels[tab]) => button(title, "go", tab);
  const tip = (s) => `<p class="ac-note">${esc(s)}</p>`;
  const badge = (s, warn) => `<span class="ac-tag ${warn ? "ac-amber" : ""}">${esc(s)}</span>`;
  const empty = (s) => `<div class="ac-empty">${esc(s)}</div>`;
  const panel = (title, body, action = "", extra = "") =>
    `<section class="ac-panel ${extra}"><header><b>${esc(title)}</b>${action}</header>${body}</section>`;
  const grid = (...parts) => `<div class="ac-grid">${parts.filter(Boolean).join("")}</div>`;
  const link = (url, text) => `<a href="${esc(url)}">${esc(text)} ↗</a>`;
  const metrics = (data = {}) =>
    `<div class="ac-facts">${Object.entries(data)
      .map(([key, value]) => `<div><small>${esc(key)}</small><strong>${esc(value)}</strong></div>`)
      .join("")}</div>`;
  const table = (head, rows, missing = "当前范围暂无记录", cls = "") =>
    rows.length
      ? `<div class="ac-scroll ${cls}"><table><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((row) => `<tr>${row.map((v) => `<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
      : empty(missing);
  const books = { knowledge: "知识", experience: "业务经验", feedback: "改进建议" };
  const help = {
    menu: [
      ["待编排餐次", "先补齐缺餐，停供餐次单独核对。"],
      ["待补或待编排指标", "检查缺失的食材营养值、供餐人数及带量配方。"],
      ["偏离参考指标", "在周食谱的营养提醒里定位偏离项，调整份量后重新校验。"],
      ["含估算指标", "优先核实含估算的食材档案，再判断营养差异。"],
      ["周内重复菜品种数", "可在菜品库筛选同类替换，替换前复核过敏原。"],
    ],
    stock: [
      ["采购单位待核对行", "先核对包装和库存单位的换算。"],
      ["预测缺口品种", "按需求日核对缺口和在途量后再补单。"],
      ["待确认配送行", "与供应商确认配送，预计到货不等于已入库。"],
    ],
    funds: [
      ["当前未对账入库明细", "先核对入库票证和验收数量。"],
      ["暂缓对账明细", "复查退补货及暂缓原因。"],
      ["待开票明细", "核对发票和采购单。"],
      ["票款差额待复查", "应付金额减未结、已结后仍有差额，请核对抵扣和舍入。"],
      ["应付未结", "按供应商核对已付、应付和付款审批，未结不等于逾期。"],
    ],
    cost: [
      ["所选月待核对天数", "月成本只含已日结数据，请先核对未日结记录。"],
      ["每餐成本变化", "较上月增加，建议分开核对采购价格、损耗和就餐人次。"],
    ],
  };
  function facts(code, row, title) {
    if (!row?.facts) return panel(title, empty(row?.error ? "读取未完成，请刷新重试" : "没有可用资料或未获授权"));
    const suggestions = (help[code] || []).filter(([key]) => row.facts[key] > 0);
    return panel(
      title,
      metrics(row.facts) +
        suggestions.map(([key, text]) => tip(key + " " + row.facts[key] + " · " + text)).join("") +
        `<div class="ac-links">${(row.links || []).map((url) => link(url, url.split("/").pop())).join("")}</div>`,
      row.period ? badge(row.period) : "",
    );
  }
  function render(d) {
    const { tab, data = {}, config: cfg, profiles = [], rows = [] } = d;
    const profile = (k) => profiles.find((x) => x.code === k);
    const active = profiles.filter((x) => !cfg.disabled.includes(x.code));
    const report = (k) => `<div data-section="${k}">${facts(k, data[k], profile(k)?.title || "巡检跟进")}</div>`;
    const metric = (code, name) => data[code]?.facts?.[name];
    const sources = `<div class="ac-links">${d.visual ? button("视觉核验", "source", "ai-visual/pending") : ""}${d.patrol || d.regional ? button("智能巡检", "source", "ai-patrol/alarms") : ""}${d.flow ? link("/flow", "原生 Flow") : ""}</div>`;
    const print = button("打印 / 存为 PDF", "print");
    const head = `<div class="ac-top"><div><h2>${esc(labels[tab])}</h2><select aria-label="学校及食堂" name="site">${d.sites.map((x) => `<option value="${esc(x.id)}" ${d.site === x.id ? "selected" : ""}>${esc(x.co)} · ${esc(x.title)}</option>`).join("")}</select>
      ${data && Object.keys(data).length ? `<input aria-label="业务日期" name="day" type="date" value="${esc(d.day)}">` : ""}</div>
      <div><small>更新于 ${esc(d.now.slice(11, 19))}</small>${button("刷新", "refresh")}${tab === "report" ? print : ""}${!d.regional && ["", "runs", "tasks"].includes(tab) ? button("运行今日检查", "run", "", true) : ""}</div></div>`;
    const library = d.library?.length
      ? panel(
          "已复核的本食堂参考资料",
          d.library.map((x) => `<details><summary>${esc(x.label)}</summary>${tip(x.text)}</details>`).join(""),
        )
      : "";
    if (d.regional)
      return (
        head +
        tip("监管只读 · 按已授权巡检范围汇总，未执行不表示安全。") +
        report("patrol") +
        panel(
          "授权学校巡检对比",
          table(
            ["学校", "正式任务", "已执行", "待确认", "逾期", "已闭环"],
            d.regions.map((x) => [x.company, x.planned, x.done, x.pending, x.late, x.closed].map(esc)),
          ),
          sources,
        )
      );
    const risks = (limit) =>
      table(
        ["领域", "需跟进", "数量", ""],
        (d.findings || [])
          .slice(0, limit)
          .map((x) => [
            esc(profile(x.code).title),
            esc(x.label),
            badge(x.count, true),
            tab === x.tab ? button("定位", "focus", x.code) : go(x.tab, "核对"),
          ]),
        "当前规则未触发，请同时检查数据覆盖范围",
      );
    const missing = Object.keys(data).filter((k) => !data[k]?.facts);
    const coverage = tip(
      "已获取 " +
        (Object.keys(data).length - missing.length) +
        " / " +
        Object.keys(data).length +
        " 项汇总" +
        (missing.length ? " · 缺数或未授权 " + missing.map((k) => profile(k).title).join("、") : "") +
        "。未采集或缺少记录时，不能据此判定正常。",
    );
    const serviceList = () => [
      ["原生 Flow · 本人", d.flow ? "可以使用" : "未开放", d.flow ? link("/flow", "打开") : ""],
      ...d.services.map((x) => [
        x.title,
        x.enabled ? "策略已开" : "策略未开",
        button("设置", "source", x.link + (x.link === "ai-patrol" ? "/policy" : "/privacy")),
      ]),
      [
        "本食堂定时检查",
        cfg.enabled && d.registered ? String(cfg.hour).padStart(2, "0") + ":00" : "未启用",
        go("schedule", "设置"),
      ],
    ];
    const stack = (entries) =>
      entries
        .map(
          ([name, value, action]) =>
            `<div class="ac-line"><div>${esc(name)}</div><small>${esc(value)}</small>${action}</div>`,
        )
        .join("");
    function page() {
      if (!tab) {
        const tasks = rows.filter((r) => r.kind === "task" && r.state === "待跟进");
        const cards = [
          ["bot", "已启用助手", active.length + " / " + profiles.length, "agents"],
          ["clipboard-list", "待跟进提醒", tasks.length, "tasks"],
          ["scan-eye", "待人工核验", metric("vision", "待核验"), "check"],
          ["shield-check", "正式巡检已执行", metric("patrol", "已执行"), "risk"],
          ["triangle-alert", "规则触发项", d.findings.length, "risk"],
        ];
        const intro =
          d.findings
            .slice(0, 3)
            .map((x) => x.label + " " + x.count)
            .join("　·　") || "暂无规则触发项，请核对数据覆盖范围";
        return (
          `<div class="ac-banner"><div>${icon("sparkles", "md")}<div><b>${esc(d.day)}　管理简报</b><p>${esc(intro)}</p></div></div>${sources}</div>
          <div class="ac-kpis">${cards.map(([i, t, v, k]) => `<button type="button" data-cmd="go" data-id="${k}"><span>${icon(i, "md")}</span><div>${esc(t)}<strong>${esc(v)}</strong></div></button>`).join("")}</div>` +
          grid(
            panel("优先核对", risks(5), go("risk", "查看全部")),
            panel("服务状态", stack(serviceList()), go("usage", "用量与费用")),
          ) +
          grid(
            panel(
              "人工跟进",
              tasks.length
                ? stack(tasks.slice(0, 3).map((x) => [x.label, x.day, go(profile(x.payload.code).tab, "核对")]))
                : empty("运行今日检查后，达到阈值的项目会进入这里"),
              go("tasks", "任务清单"),
            ),
            panel(
              "最近执行",
              stack(
                rows
                  .filter((x) => x.kind === "run")
                  .slice(0, 3)
                  .map((x) => [x.label, x.creation.slice(5, 16), badge(x.state)]),
              ) || empty("尚未运行，浏览页面不会创建任务"),
              go("runs", "执行记录"),
            ),
          ) +
          coverage
        );
      }
      if (["agents", "abilities", "scenes", "rules", "schedule", "tools"].includes(tab)) {
        const edit = tab === "agents" || tab === "rules" || tab === "schedule";
        const save = button("保存设置", "save", "", true);
        if (tab === "schedule")
          return panel(
            "本食堂每日简报",
            `<label><input type="checkbox" name="enabled" ${cfg.enabled ? "checked" : ""}> 每天运行</label>
          <label>时刻（${esc(d.timezone)}）<select name="hour">${Array.from({ length: 24 }, (_, i) => `<option value="${i}" ${cfg.hour === i ? "selected" : ""}>${String(i).padStart(2, "0")}:00</option>`).join("")}</select></label>` +
              tip(
                (d.registered ? "已登记定时任务。" : "未登记定时任务。") +
                  "在所选小时内检查一次。按最后保存人的有效权限生成站内提醒，不调用外部模型，不发送消息。",
              ) +
              go("runs"),
            save,
          );
        if (tab === "tools")
          return (
            panel(
              "调用边界",
              table(
                ["工具", "用途", "范围"],
                [
                  [
                    "原生 Flow",
                    d.flow ? "本人可使用" : "未开放",
                    "本人可见的业务汇总与原单链接，主动提问才调用模型",
                  ],
                  ["本地规则", "简报、推演和建议", "仅当前学校和食堂，不代审核、付款、下单"],
                  ...d.services.map((x) => [
                    esc(x.title),
                    x.enabled ? "策略已开" : "策略未开",
                    button("查看原授权", "source", x.link + (x.link === "ai-patrol" ? "/policy" : "/privacy")),
                  ]),
                ],
              ),
              go("audit"),
            ) + tip("岗位模板不授予系统权限。图片、姓名和业务备注不会进入本中心的 Flow 简报。")
          );
        const triggers = tab === "rules" || tab === "scenes";
        return (
          panel(
            labels[tab],
            (tab === "rules"
              ? `<label>单项达到 <input type="number" min="1" max="999" name="limit" value="${cfg.limit}"> 条时生成跟进任务</label>`
              : "") +
              table(
                [
                  "本地助手",
                  "协作岗位",
                  triggers ? "单项触发条件" : "核对内容",
                  edit ? "启用" : tab === "abilities" ? "当前可读" : "状态",
                  "",
                ],
                profiles
                  .filter((p) => !triggers || p.tests.length)
                  .map((p) => [
                    esc(p.title),
                    esc(p.role),
                    esc(triggers ? p.tests.join("、") : p.desc),
                    edit
                      ? `<input type="checkbox" aria-label="${p.title}" data-code="${p.code}" ${(triggers ? cfg.triggers.includes(p.code) : !cfg.disabled.includes(p.code)) ? "checked" : ""}>`
                      : badge(
                          tab === "abilities"
                            ? data[p.code]?.facts
                              ? "有汇总"
                              : "不可用"
                            : !cfg.disabled.includes(p.code) && (!triggers || cfg.triggers.includes(p.code))
                              ? "已启用"
                              : "未启用",
                        ),
                    tab === "agents" && !cfg.disabled.includes(p.code)
                      ? button("今日检查", "run", p.code)
                      : go(p.tab, "查看"),
                  ]),
              ),
            edit ? save : go("rules"),
          ) +
          tip(
            "启停只影响本中心的本地检查与提醒，不改变原生 Flow、业务权限或设备策略。同一食堂同一天同一问题只创建一次任务。",
          )
        );
      }

      if (tab === "tasks") {
        const tasks = rows.sort((a, b) => Number(b.state === "待跟进") - Number(a.state === "待跟进"));
        return (
          panel(
            "本食堂跟进任务",
            table(
              ["日期", "事项", "触发值", "协作岗位", "状态", "记录", "操作"],
              tasks.map((x) => {
                const p = profile(x.payload.code);
                return [
                  esc(x.day),
                  esc(x.label),
                  esc(x.payload.count),
                  esc(p.role),
                  badge(x.state, x.state === "待跟进"),
                  esc(x.payload.reason),
                  go(p.tab, "核对") + (x.state === "待跟进" ? button("登记跟进", "review", x.name) : ""),
                ];
              }),
            ),
            go("rules"),
          ) + tip("跟进记录只用于协作，不会关闭原单或替代业务复核。")
        );
      }
      if (tab === "runs")
        return panel(
          "最近 100 次检查",
          table(
            ["执行时间", "方式", "状态", "读取", "规则触发", "新增提醒", "缺数或未授权", ""],
            rows.map((x) => [
              esc(x.creation.slice(0, 19)),
              esc(x.label),
              badge(x.state),
              x.payload.available.length + " / " + x.payload.codes.length,
              esc(x.payload.hits),
              esc(x.payload.created),
              esc(x.payload.missing.map((k) => profile(k).title).join("、") || "—"),
              button("查看简报", "snapshot", x.name),
            ]),
          ),
        );
      if (tab === "audit")
        return (
          panel(
            "本食堂操作记录",
            table(
              ["时间", "操作人", "操作", "详情"],
              rows.map((x) => [
                esc(x.creation.slice(0, 19)),
                esc(x.actor),
                esc(x.label),
                x.payload.before
                  ? `<details><summary>查看变动</summary>${Object.keys(x.payload.before)
                      .filter((k) => String(x.payload.before[k]) !== String(x.payload.after[k]))
                      .map((k) =>
                        tip(
                          {
                            hour: "时刻",
                            limit: "阈值",
                            disabled: "停用助手",
                            triggers: "启用规则",
                            enabled: "定时",
                          }[k] +
                            "　" +
                            x.payload.before[k] +
                            " → " +
                            x.payload.after[k],
                        ),
                      )
                      .join("")}</details>`
                  : esc([x.payload.reference, x.payload.reason].filter(Boolean).join(" · ")),
              ]),
            ),
            go("tools"),
          ) + tip("显示最近 100 项变动。设备和人员授权留在相应专业中心核查。")
        );
      if (books[tab])
        return (
          panel(
            labels[tab],
            table(
              ["标题", "内容", "提交人", "日期", "状态", "复核说明", "操作"],
              rows.map((x) => [
                esc(x.label),
                esc(x.payload.text),
                esc(x.actor),
                esc(x.day),
                badge(x.state),
                esc(x.payload.reason),
                x.actor !== frappe.session.user
                  ? x.state === "待复核"
                    ? button("采纳", "review", x.name) + button("退回", "reject", x.name)
                    : x.state === "已采纳"
                      ? button("归档", "review", x.name)
                      : "—"
                  : "—",
              ]),
            ),
            button("新增" + books[tab], "new", "", true),
          ) + tip("最近 100 条。本食堂另一位管理人员复核采纳后，在决策页面作为参考。不会自动修改规则或训练模型。")
        );
      if (tab === "services")
        return (
          panel("服务与配置", stack(serviceList()), go("tools")) +
          tip("这里显示已登记策略。实时在线状态、预算和授权请进入对应中心核对。原生 Flow 沿用站点模型与账号设置。")
        );
      if (tab === "usage")
        return (
          panel(
            "当前用量与预算 · 元",
            table(
              ["统计范围", "今日调用", "今日占用 / 上限", "本月占用 / 上限", "其中预占", "其中待核对", "明细"],
              d.services.map((x) => [
                esc(x.title),
                esc(x.calls),
                esc(x.today + " / " + x.daily),
                esc(x.month + " / " + x.monthly),
                esc(x.hold),
                esc(x.unknown),
                button("查看", "source", x.link + "/usage"),
              ]),
            ),
          ) +
          tip("占用包含预占和待核对金额，可能含测试调用。全校巡检费用不按食堂重复累加。") +
          panel(
            "原生 Flow · 本人",
            d.personal
              ? metrics(d.personal) + tip("原生运行尚无可靠的学校分摊与币种依据，不计入上表。")
              : empty("当前账号未开通"),
          )
        );
      if (tab === "scenario")
        return (
          panel(
            "按人数推演食材预算",
            `<form class="ac-form">${[
              ["persons", "每餐人数", "", "1", 100000],
              ["meals", "供餐次数", 1, "1", 93],
              ["price", "基准每人每餐（元）", metric("cost", "所选月每餐成本") ?? "", "0.01", 10000],
              ["change", "价格变化（%）", 0, "-100", 500],
              ["waste", "额外损耗率（%）", 0, "0", 50],
            ]
              .map(
                ([k, l, v, min, max]) =>
                  `<label>${l}<input type="number" required step="${k === "persons" || k === "meals" ? 1 : "any"}" min="${min}" max="${max}" name="${k}" value="${v}"></label>`,
              )
              .join("")}${button("计算", "simulate", "", true)}</form><div id="ac-answer"></div>` +
              tip("按人数 × 餐次 × 基准成本 ×（1 + 价格变化率）÷（1 − 额外损耗率）计算，仅作预算比较。"),
          ) + report("cost")
        );
      if (tab === "check") {
        const v = data.vision;
        return (
          panel(
            "班级填报与厨房记录",
            metrics(v?.facts) +
              table(
                ["餐次", "覆盖班级", "班级填报", "视觉计数", "厨房计划", "确认人数", "确认 − 填报"],
                (v?.totals || []).map((x) =>
                  [x.meal, x.coverage, x.reported, x.detected, x.plan, x.actual, x.gap].map(esc),
                ),
                "尚无可比餐次",
              ) +
              tip(
                "全校考勤仅作背景。班级未覆盖或数据缺失时不汇总。人数差异需核对就餐范围和教职工用餐，不更新考勤、日结或经费。",
              ),
            sources,
          ) +
          panel(
            "分班查看",
            table(
              ["班级", "餐次", "预计", "填报", "视觉计数", "有效采样", "人工结果", "状态"],
              (v?.rows || []).map((x) =>
                [x.label, x.meal, x.expected, x.reported, x.detected, x.valid, x.final, x.status].map(esc),
              ),
            ),
          ) +
          report("kitchen")
        );
      }
      if (tab === "stock")
        return (
          report("stock") +
          panel(
            "需要核对的供货明细",
            table(
              ["日期", "食材", "单位", "需求", "可用", "在途预期", "已申请", "缺口", "建议采购"],
              (d.materials || []).map((x) =>
                [
                  x.date,
                  x.item_name,
                  x.uom,
                  x.required,
                  x.available,
                  x.expected,
                  x.requested,
                  x.shortage,
                  x.review ? "核对单位" : x.purchase_qty + " " + (x.purchase_uom || ""),
                ].map(esc),
              ),
              "暂无可见的缺口或预计到货明细",
            ),
          ) +
          report("buyer")
        );
      if (tab === "trace")
        return (
          panel(
            "按入库凭证追溯",
            `<form class="ac-form"><input name="search" placeholder="批号、食材、供应商、单号" maxlength="100" value="${esc(d.search || "")}">${button("查询", "search", "", true)}</form>` +
              table(
                ["日期", "类型", "食材", "批号", "数量", "供应商", "凭证", "订单", "计划食谱"],
                d.receipts.map((x) => [
                  esc(x.day),
                  esc(x.kind),
                  esc(x.item),
                  esc(x.batch || "—"),
                  esc(x.qty + " " + x.uom),
                  esc(x.supplier),
                  ...[
                    ["purchase-receipt", x.receipt],
                    ["purchase-order", x.order],
                    ["meal-planning-week", x.week],
                  ].map(([t, n]) => link("/desk/" + t + "/" + encodeURIComponent(n), n)),
                ]),
              ),
          ) +
          tip(
            "截至所选日期近 30 天，仅包括可验证订单行、食堂和周食谱归属的已提交凭证。计划关联不证明已实际食用。",
          ) +
          report("delivery")
        );
      if (tab === "risk" || tab === "report")
        return (
          panel("重点跟进", risks(), sources) +
          coverage +
          `<div class="ac-grid">${Object.keys(data).map(report).join("")}</div>`
        );
      return Object.keys(data).map(report).join("");
    }
    const guide =
      d.flow && ["report", "risk"].includes(tab)
        ? panel(
            "在原生 Flow 中继续分析",
            tip(
              "向童健云业务助手提问「请用 intelligence 查询 " +
                d.day +
                " 的多源风险简报，按责任岗位列出优先核对的三件事」。多校账号请在 Flow 中指定学校和食堂。",
            ) + tip("打开 Flow 不会自动发起模型请求。"),
            link("/flow", "打开 Flow"),
          )
        : "";
    return head + page() + library + guide;
  }

  frappe.pages[PAGE].on_page_load = (wrapper) => {
    const page = frappe.ui.make_app_page({ parent: wrapper, title: "AI 智能管理中心", single_column: true });
    if (frappe.boot?.tjy_flow_setup) page.set_secondary_action("配置 Flow", frappe.tjySuite.configureFlow);
    const guide = frappe.tjySuite?.setupGuide?.(page, PAGE);
    if (guide) {
      wrapper.aiShow = guide;
      return;
    }
    const root = document.createElement("main");
    root.className = "tjy-ac";
    page.main.empty().append(root);
    let d,
      site = "",
      day = "",
      search = "",
      serial = 0,
      busy = false;
    const active = () => frappe.get_route()[0] === PAGE;
    const tab = () => frappe.get_route()[1] || "";
    const call = async (method, args) => (await frappe.call({ method: API + method, type: "POST", args })).message;
    async function load() {
      const n = ++serial;
      root.innerHTML = empty("正在核对授权范围和业务数据…");
      try {
        const model = await call("view", { site, tab: tab(), day, search });
        if (!active() || serial !== n) return;
        site = model.site;
        day = model.day;
        d = { ...model, search };
        root.innerHTML = render(d);
      } catch (err) {
        if (n === serial)
          root.innerHTML = empty("未能读取，请核对学校、食堂或当前功能权限。") + button("返回总览", "reset");
        console.error(err);
      }
    }
    async function change(action, args, origin = d) {
      if (busy || origin !== d || origin.tab !== tab() || !active()) return;
      busy = true;
      try {
        const result = await call("change", { site: origin.site, action, args: JSON.stringify(args) });
        if (!active() || origin !== d || origin.tab !== tab()) return;
        if (action === "simulate") {
          root.querySelector("#ac-answer").innerHTML = metrics(result);
          return;
        }
        if (action === "snapshot") {
          const detail = Object.entries(result)
            .map(([code, row]) => facts(code, row, d.profiles.find((x) => x.code === code).title))
            .join("");
          frappe.msgprint({
            title: "执行时的可见汇总",
            message: `<div class="tjy-ac">${detail || empty("没有可见汇总")}</div>`,
            wide: true,
          });
          return;
        }
        if (action === "run") {
          const details = Object.entries(result.results)
            .map(([code, row]) => facts(code, row, d.profiles.find((x) => x.code === code).title))
            .join("");
          frappe.msgprint({
            title: "今日检查 · 新增 " + result.created + " 项提醒",
            message: `<div class="tjy-ac">${details}</div>`,
            wide: true,
          });
        } else frappe.show_alert({ message: "已保存", indicator: "green" });
        await load();
      } finally {
        busy = false;
      }
    }
    const field = (k) => root.querySelector('[name="' + k + '"]');
    root.addEventListener("change", (e) => {
      if (e.target.name === "site") {
        site = e.target.value;
        search = "";
        load();
      }
      if (e.target.name === "day" && e.target.value) {
        day = e.target.value;
        load();
      }
    });
    root.addEventListener("submit", (e) => {
      e.preventDefault();
      e.target.querySelector("button")?.click();
    });
    root.addEventListener("click", (e) => {
      const b = e.target.closest("[data-cmd]");
      if (!b || busy) return;
      const { cmd, id } = b.dataset,
        origin = d;
      if (cmd === "reset") {
        site = day = search = "";
        return tab() ? frappe.set_route(PAGE) : load();
      }
      if (cmd === "refresh") return load();
      if (cmd === "focus") {
        const section = root.querySelector('[data-section="' + id + '"]');
        section?.scrollIntoView({ behavior: "smooth", block: "center" });
        section?.animate([{ opacity: 0.4 }, { opacity: 1 }], 450);
        return;
      }
      if (cmd === "snapshot") return change("snapshot", { name: id });
      if (cmd === "go") return frappe.set_route(PAGE, ...(id ? [id] : []));
      if (cmd === "source") {
        const route = id.split("/");
        frappe.tjyIntelligenceSource = { page: route[0], site: d.site, day: d.day };
        const shell = route[0] === "ai-visual" ? "AI 视觉核验中心" : "AI 智能巡检中心";
        return frappe.set_route("/desk/" + frappe.router.shell_slug(shell) + "/" + id);
      }
      if (cmd === "print") return window.print();
      if (cmd === "search") {
        search = field("search").value.trim();
        return load();
      }
      if (cmd === "simulate") {
        const f = b.closest("form");
        if (f.reportValidity())
          return change("simulate", Object.fromEntries([...new FormData(f)].map(([k, v]) => [k, Number(v)])));
        return;
      }
      if (cmd === "run") return change("run", { code: id });
      if (cmd === "save") {
        const config = { ...d.config };
        const checks = [...root.querySelectorAll("[data-code]")];
        if (d.tab === "agents") config.disabled = checks.filter((x) => !x.checked).map((x) => x.dataset.code);
        if (d.tab === "rules") {
          config.triggers = checks.filter((x) => x.checked).map((x) => x.dataset.code);
          config.limit = Number(field("limit").value);
        }
        if (d.tab === "schedule") {
          config.enabled = field("enabled").checked;
          config.hour = Number(field("hour").value);
        }
        return change("configure", { config, revision: d.revision });
      }
      if (cmd === "new")
        return frappe.prompt(
          [
            { fieldname: "label", label: "标题", fieldtype: "Data", reqd: 1 },
            { fieldname: "text", label: "内容及依据（请勿填写个人信息或密钥）", fieldtype: "Small Text", reqd: 1 },
          ],
          (x) => change("submit", { kind: origin.tab, ...x }, origin),
          "新增" + books[d.tab],
          "提交复核",
        );
      if (cmd === "review" || cmd === "reject") {
        const x = d.rows.find((r) => r.name === id);
        const state =
          cmd === "reject" ? "已退回" : x.kind === "task" ? "已跟进" : x.state === "已采纳" ? "已归档" : "已采纳";
        return frappe.prompt(
          [{ fieldname: "reason", label: "处理说明", fieldtype: "Small Text", reqd: 1 }],
          (v) => change("review", { name: id, state, reason: v.reason }, origin),
          "登记为" + state,
          "确认",
        );
      }
    });
    wrapper.aiShow = () => {
      search = "";
      load();
    };
    frappe.router.on("change", () => {
      if (!active()) {
        serial++;
        root.replaceChildren();
        d = null;
        site = day = search = "";
      }
    });
  };
  frappe.pages[PAGE].on_page_show = (w) => w.aiShow();
})();
