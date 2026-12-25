(() => {
  "use strict";
  frappe.tjyOrganization = ({ host, company, day, start, call, esc, printGrid, empty }) => {
    const order = {
      tree: "组织架构",
      list: "部门列表",
      staff: "员工档案",
      jobs: "岗位管理",
      attendance: "员工考勤",
      ding: "钉钉部门比对",
      history: "操作记录",
    };
    const status = { Active: "在职", Left: "已离职", Inactive: "非在职", Suspended: "暂停" };
    const btn = (action, label, key = "", cls = "") =>
      `<button type="button" data-org="${action}" data-ref="${esc(key)}" class="${cls}">${esc(label)}</button>`;
    const field = (label, html) => `<label>${esc(label)}${html}</label>`;
    const input = (name, value = "", type = "text", props = "") =>
      `<input name="${name}" type="${type}" value="${esc(value)}" ${props}>`;
    const select = (name, options, value, required = false) =>
      `<select name="${name}" ${required ? "required" : ""}>${options.map(([k, v]) => `<option value="${esc(k)}" ${k === value ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
    const setMap = (rows) => new Map(rows.map((r) => [r.id, r]));
    const rpc = (method, args = {}, post = false) =>
      call("organization." + method, { company, ...args }, post);
    let disposed = false,
      mode = start,
      treeId = "",
      detail = "members",
      find = "",
      treeSearch = "",
      busy = false;
    let data,
      rights,
      deps,
      employees,
      jobs,
      active,
      linked,
      grid,
      sheet,
      sequence = 0,
      segment = "active";
    let marks = [],
      history = [],
      send,
      tabs,
      children,
      counts;
    const folded = new Set();
    const dept = (key) => deps.get(key)?.title || (key ? "未找到部门" : "未分配");
    const job = (key) => jobs.get(key)?.title || key || "—";
    const leader = (key) => employees.get(data.leads[key])?.name || "未设置";
    const openDepts = () => data.departments.filter((r) => !r.disabled).map((r) => [r.id, r.title]);
    const matches = (row) =>
      row.some((x) =>
        String(x || "")
          .toLowerCase()
          .includes(find.trim().toLowerCase())
      );
    const current = () => deps.get(treeId);
    const onTree = () => mode === "tree";
    const was = (r) => ({ id: r.id, version: r.version });

    function rows(title, headers, source, cells, actions, hint = "当前范围暂无记录") {
      const found = source.map((r) => [r, cells(r)]).filter(([, values]) => matches(values));
      grid = { title, headers, rows: found.map(([, values]) => values) };
      if (!found.length) return empty(hint);
      return `<div class="sc-table"><table><thead><tr>${headers.map((v) => `<th>${esc(v)}</th>`).join("")}${actions ? "<th>操作</th>" : ""}</tr></thead><tbody>
        ${found.map(([row, values]) => `<tr>${values.map((v) => `<td>${esc(v)}</td>`).join("")}${actions ? `<td>${actions(row)}</td>` : ""}</tr>`).join("")}</tbody></table></div>`;
    }

    function renderTree() {
      const query = treeSearch.trim().toLowerCase(),
        visited = new Set();
      function node(row, level) {
        if (visited.has(row.id)) return "";
        visited.add(row.id);
        const sub = children.get(row.id) || [],
          expanded = !!query || !folded.has(row.id);
        const branch = expanded ? sub.map((r) => node(r, level + 1)).join("") : "";
        if (query && !row.title.toLowerCase().includes(query) && !branch) return "";
        return `<div class="so-node ${treeId === row.id ? "selected" : ""} ${row.disabled ? "off" : ""}" style="--level:${Math.min(level, 7)}">
          ${sub.length ? `<button type="button" data-org="fold" data-ref="${esc(row.id)}" aria-expanded="${expanded}" aria-label="展开或收起${esc(row.title)}">${expanded ? "▾" : "▸"}</button>` : '<span class="so-dot">·</span>'}
          <button type="button" data-org="select" data-ref="${esc(row.id)}"><span>${esc(row.title)}${row.disabled ? "（停用）" : ""}</span>
          <small>${rights.staff ? counts.get(row.id) || 0 : ""}</small></button></div>${branch}`;
      }
      const result = (children.get("") || []).map((r) => node(r, 0)).join("");
      return `<div class="so-root">${btn("select", company, "", treeId ? "" : "on")}</div>${result || empty(query ? "未找到部门" : "暂无部门")}`;
    }

    function departmentGrid(source) {
      return rows(
        "部门列表",
        ["部门", "上级部门", ...(rights.staff ? ["负责人", "直属人数"] : []), "状态"],
        source,
        (r) => [
          r.title,
          r.parent ? dept(r.parent) : company,
          ...(rights.staff ? [leader(r.id), counts.get(r.id) || 0] : []),
          r.disabled ? "已停用" : "启用",
        ],
        (r) =>
          btn("select", "查看", r.id, "link") +
          (rights.manage && !r.disabled ? btn("edit", "编辑", r.id, "link") : "")
      );
    }

    function memberGrid() {
      const list = onTree()
        ? active.filter((r) => !treeId || r.dept === treeId)
        : data.employees.filter(
            (r) =>
              segment === "all" ||
              (segment === "free" ? r.status === "Active" && !r.dept : r.status === "Active")
          );
      return rows(
        "员工名册",
        ["姓名", "部门", ...(rights.jobs ? ["岗位"] : []), "状态", "入职日期"],
        list,
        (r) => [
          r.name,
          dept(r.dept),
          ...(rights.jobs ? [job(r.job)] : []),
          status[r.status] || r.status,
          r.joined,
        ],
        (r) =>
          btn("card", "详情", r.id, "link") +
          (rights.transfer && r.status === "Active" ? btn("move", "调动", r.id, "link") : ""),
        treeId && onTree() ? "暂无直属人员。" : "暂无符合条件的员工"
      );
    }

    function content() {
      const d = current();
      if (mode === "list") return departmentGrid(data.departments);
      if (mode === "staff") return memberGrid();
      if (mode === "jobs")
        return rows(
          "岗位",
          ["岗位名称", "在岗人数", "状态"],
          data.jobs,
          (r) => [r.title, active.filter((e) => e.job === r.id).length, r.disabled ? "已停用" : "启用"],
          rights.positions ? (r) => btn("toggleJob", r.disabled ? "启用" : "停用", r.id, "link") : null,
          "尚未设置本校岗位。"
        );
      if (mode === "attendance") {
        const byId = new Map();
        for (const r of marks)
          byId.set(r.employee, [...(byId.get(r.employee) || []), r.status + (r.draft ? "（草稿）" : "")]);
        const roster = data.employees.filter((r) => r.joined <= day && (r.status === "Active" || r.left >= day));
        const submitted = new Set(marks.filter((r) => !r.draft).map((r) => r.employee));
        const done = roster.filter((r) => submitted.has(r.id)).length;
        const unmarked = roster.filter((r) => !byId.has(r.id)).length;
        return `<p class="text-muted">当日名册 ${roster.length} 人 · 已提交 ${done} 人 · 仅草稿 ${roster.length - done - unmarked} 人 · 未登记 ${unmarked} 人</p>` + rows(
          "员工考勤 " + day,
          ["姓名", "部门", "考勤日期", "考勤结果"],
          roster,
          (r) => [r.name, dept(r.dept), day, byId.get(r.id)?.join(" / ") || "未登记"],
          rights.mark
            ? (r) => (!byId.has(r.id) && r.status === "Active" ? btn("mark", "登记", r.id, "link") : "—")
            : null
        );
      }
      if (mode === "history" || (mode === "tree" && detail === "history"))
        return rows("最近 100 条记录", ["时间", "操作", "内容", "操作人"], history, (r) => [
          String(r.creation).slice(0, 19),
          r.title,
          r.detail,
          r.owner,
        ]);
      if (mode === "ding")
        return rows(
          "钉钉部门比对",
          ["钉钉部门", "上级部门", "本校部门", "关联状态"],
          data.ding.rows,
          (r) => [
            r.title,
            r.parentTitle || "—",
            r.local ? dept(r.local) : r.suggestion ? dept(r.suggestion) + "（建议）" : "—",
            r.state,
          ],
          (r) =>
            r.local
              ? btn("unlink", "解除关联", r.id, "link")
              : btn("match", "选择部门", r.id, "link") + btn("make", "确认新建", r.id, "link"),
          data.ding.synced ? "暂无需要关联的子部门" : "请先在第三方集成中心同步本校钉钉通讯录。"
        );
      if (!rights.staff || detail === "children") return departmentGrid(children.get(d?.id || "") || []);
      return memberGrid();
    }

    function renderHead() {
      const d = current();
      if (!onTree()) return "";
      const edit =
        d && rights.manage
          ? (d.disabled ? "" : btn("edit", "编辑部门", treeId)) +
            btn("toggle", d.disabled ? "启用" : "停用", treeId, "link")
          : "";
      const info = d
        ? [
            "上级　" + (d.parent ? dept(d.parent) : company),
            d.group ? "部门组" : "普通部门",
            ...(rights.staff ? ["负责人　" + leader(treeId)] : []),
            ...(rights.integration ? ["钉钉　" + (linked.get(treeId) || "未关联")] : []),
          ]
        : [rights.staff ? "选择左侧部门可查看直属员工" : "选择左侧部门查看下级部门"];
      return `<div class="so-detail"><div><h3>${esc(d?.title || company)} ${d?.disabled ? "（停用）" : ""}</h3><small>${info.map(esc).join("　 ·　")}</small></div>
        <div>${rights.integration && rights.staff && !d?.disabled ? btn("provision", "人员快速开通", treeId || "") : ""}${edit}</div></div><div class="so-sub">
        ${rights.staff ? btn("detail", "部门人员", "members", detail === "members" ? "on" : "") : ""}
        ${btn("detail", "下级部门", "children", !rights.staff || detail === "children" ? "on" : "")}
        ${rights.staff ? btn("detail", "操作记录", "history", detail === "history" ? "on" : "") : ""}</div>`;
    }

    function draw() {
      if (disposed) return;
      const stats = [["启用部门", data.departments.filter((r) => !r.disabled).length, "list"]];
      if (rights.staff)
        stats.push(
          ["在职员工", active.length, "staff"],
          ["未分配部门", active.filter((r) => !r.dept).length, "free"]
        );
      if (rights.integration) {
        const pending = data.ding.rows.filter((r) => r.state !== "已关联").length;
        stats.push(pending ? ["钉钉部门待核对", pending, "ding"] : ["已关联钉钉部门", linked.size, "ding"]);
      }
      const actions =
        rights.create && ["tree", "list"].includes(mode)
          ? btn("new", "＋ 新增部门", "", "primary")
          : mode === "jobs" && rights.positions
            ? btn("newJob", "＋ 新增岗位", "", "primary")
            : mode === "staff" && rights.hire
              ? btn("hire", "＋ 员工入职", "", "primary")
              : "";
      host.innerHTML = `<section class="so-layout">
        <div class="so-stats">${stats.map(([label, n, key]) => `<button type="button" data-org="tab" data-ref="${key}"><span>${esc(label)}</span><strong>${n}</strong></button>`).join("")}</div>
        <div class="so-bar"><div>${tabs.map((k) => btn("tab", order[k], k, mode === k ? "on" : "")).join("")}</div><div>${btn("export", "导出当前表")}${actions}</div></div>
        <div class="so-body ${onTree() ? "split" : ""}">${onTree() ? `<div class="so-left"><input type="search" name="treeSearch" placeholder="搜索部门" aria-label="搜索部门" value="${esc(treeSearch)}"><div class="so-tree">${renderTree()}</div></div>` : ""}
          <div class="so-right">${renderHead()}<div class="so-filter">
          ${
            mode === "staff"
              ? select(
                  "segment",
                  [
                    ["active", "在职员工"],
                    ["free", "未分配部门"],
                    ["all", "全部档案"],
                  ],
                  segment
                )
              : ""
          }
          ${mode === "attendance" ? input("day", day, "date", `max="${esc(data.today)}" aria-label="考勤日期"`) : ""}
          ${mode === "ding" ? `<small>${data.ding.synced ? "上次同步　" + esc(data.ding.synced) + "　·　逐项确认，不改变原部门层级。" : "等待同步"}</small>` : ""}
          <input type="search" name="find" value="${esc(find)}" placeholder="搜索当前表格" aria-label="搜索当前表格"></div>
          <div class="so-result">${content()}</div></div>
        </div></section>`;
    }

    async function redraw() {
      const n = ++sequence;
      const log = mode === "history" || (onTree() && detail === "history");
      if (log || mode === "attendance") {
        host.innerHTML = empty("正在读取" + (log ? "操作记录" : "考勤") + "…");
        try {
          const result = await (log
            ? rpc("history", { department: onTree() ? treeId : "" })
            : rpc("attendance", { day }));
          if (disposed || sequence !== n) return;
          if (log) history = result;
          else marks = result;
        } catch (e) {
          if (!disposed && n === sequence)
            host.innerHTML = empty("读取失败，请重试。") + btn("tab", "返回组织架构", "tree");
          return;
        }
      }
      draw();
    }

    async function load() {
      const n = ++sequence;
      const res = await rpc("overview");
      if (disposed || n !== sequence) return;
      data = res;
      rights = data.rights;
      deps = setMap(data.departments);
      employees = setMap(data.employees);
      jobs = setMap(data.jobs);
      active = data.employees.filter((r) => r.status === "Active");
      linked = new Map((data.ding?.rows || []).filter((r) => r.local).map((r) => [r.local, r.title]));
      children = new Map();
      counts = new Map();
      for (const row of data.departments) {
        if (!children.has(row.parent)) children.set(row.parent, []);
        children.get(row.parent).push(row);
      }
      for (const r of active) counts.set(r.dept, (counts.get(r.dept) || 0) + 1);
      tabs = Object.keys(order).filter(
        (k) => ["tree", "list"].includes(k) || rights[{ ding: "integration", history: "staff" }[k] || k]
      );
      if (!tabs.includes(mode)) mode = "tree";
      if (!rights.staff || !tabs.includes("history")) detail = "children";
      if (!current()) treeId = "";
      if (!day || day > data.today) day = data.today;
      await redraw();
    }

    function dismiss() {
      if (sheet) {
        sheet.close();
        sheet.remove();
        sheet = null;
      }
      send = null;
    }
    function show(title, body, submit, save, extra = "") {
      dismiss();
      sheet = document.createElement("dialog");
      sheet.className = "sc-dialog so-dialog";
      sheet.setAttribute("aria-label", title);
      sheet.innerHTML = `<header><h3>${esc(title)}</h3>${btn("cancel", "关闭")}</header>
        <div class="sc-scroll"><p>${esc(company)}</p><form>${body}</form><div class="so-error" role="alert"></div></div>
        <footer>${extra}${save ? btn("save", submit, "", "primary") : ""}</footer>`;
      send = save;
      sheet.addEventListener("cancel", (e) => {
        e.preventDefault();
        if (!busy) dismiss();
      });
      sheet.querySelector("form").addEventListener("submit", (e) => {
        e.preventDefault();
        if (send) submitSheet();
      });
      host.appendChild(sheet);
      sheet.showModal();
    }

    async function submitSheet() {
      if (busy || !send || !sheet) return;
      const form = sheet.querySelector("form");
      if (!form.reportValidity()) return;
      const err = sheet.querySelector(".so-error");
      err.textContent = "";
      const save = sheet.querySelector('[data-org="save"]');
      save.disabled = busy = true;
      try {
        await send(Object.fromEntries(new FormData(form)));
        if (disposed) return;
        dismiss();
        frappe.show_alert({ message: "操作已完成", indicator: "green" });
        await load();
      } catch (e) {
        if (disposed) return;
        if (!sheet) {
          host.innerHTML = empty("保存成功，数据刷新失败，请刷新页面。");
          return;
        }
        let message = "操作未完成，请核对资料和权限后重试。";
        try {
          const m = JSON.parse(e.responseJSON?._server_messages || "[]").at(-1);
          message = (typeof m === "string" ? JSON.parse(m) : m)?.message || message;
        } catch {}
        err.textContent = message;
        save.disabled = false;
      } finally {
        busy = false;
      }
    }
    const post = (method, values) => rpc(method, { data: values }, true);
    const hint = (t) => `<p>${esc(t)}</p>`;
    function editDepartment(d) {
      const groups = data.departments
        .filter((r) => r.group && !r.disabled && r.id !== d?.id)
        .map((r) => [r.id, r.title]);
      const parent = d ? d.parent : current()?.group && !current().disabled ? treeId : "";
      show(
        d ? "编辑部门" : "新增部门",
        field("部门名称 *", input("title", d?.title, "text", 'required maxlength="100"')) +
          field("上级部门", select("parent", [["", company], ...groups], parent)) +
          field(
            "允许设置下级部门",
            select(
              "group",
              [
                ["0", "否，普通部门"],
                ["1", "是，部门组"],
              ],
              d?.group ? "1" : "0"
            )
          ) +
          (rights.staff
            ? field(
                "部门负责人",
                select(
                  "lead",
                  [["", "暂不指定"], ...active.map((r) => [r.id, r.name + " · " + r.id])],
                  data.leads[d?.id]
                )
              )
            : "") +
          hint("上级只可选择已启用的部门组。指定负责人不会变更员工所属部门或登录权限。"),
        "保存部门",
        async (f) => {
          treeId = await post("save_department", { ...(d ? was(d) : {}), ...f, group: f.group === "1" });
          folded.delete(f.parent);
          treeSearch = find = "";
          mode = "tree";
          detail = "members";
        }
      );
    }
    function employeeCard(r) {
      const fields = [
        ["档案编号", r.id],
        ["部门", dept(r.dept)],
        ...(rights.jobs ? [["岗位", job(r.job)]] : []),
        ["状态", status[r.status] || r.status],
        ["入职日期", r.joined],
        ["离职日期", r.left || "—"],
        ["登录账号", r.linked ? "已关联" : "未关联"],
      ];
      show(
        r.name,
        `<dl>${fields.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>`,
        "",
        null,
        rights.transfer && r.status === "Active"
          ? btn("leave", "登记离职", r.id) + btn("move", "调动", r.id, "primary")
          : ""
      );
    }
    function staffing(r) {
      const options = data.jobs.filter((v) => !v.disabled).map((v) => [v.id, v.title]);
      const genders = data.genders.map((k) => [k, { Male: "男", Female: "女", Other: "其他" }[k] || k]);
      const date = `required max="${esc(data.today)}"`;
      show(
        r ? "人员调动" : "员工入职",
        (r
          ? hint(r.name + " · 现属 " + dept(r.dept) + (rights.jobs ? " · " + job(r.job) : ""))
          : field("姓名 *", input("name", "", "text", 'required maxlength="60"')) +
            field("性别 *", select("gender", [["", "请选择"], ...genders], "", true)) +
            field("出生日期 *", input("birth", "", "date", date)) +
            field("入职日期 *", input("joined", data.today, "date", date))) +
          field("部门 *", select("dept", [["", "请选择"], ...openDepts()], r?.dept || "", true)) +
          (rights.jobs
            ? field("岗位", select("job", [["", r ? "保留现有岗位" : "暂不指定"], ...options], ""))
            : "") +
          hint(
            r
              ? "确认后当天生效，同时保留调动记录。登录账号及角色保持不变。"
              : "仅建立员工档案。需要登录时，请在用户管理中关联账号。"
          ),
        r ? "确认调动" : "保存档案",
        (f) => post("staffing", { ...f, ...(r ? was(r) : {}), action: r ? "transfer" : "hire" })
      );
    }
    function compare(action, key) {
      const r = data.ding.rows.find((v) => v.id === key);
      const choices = openDepts().filter(([id]) => !linked.has(id));
      const title = { match: "关联本校部门", make: "新建并关联本校部门", unlink: "解除关联" }[action];
      show(
        title,
        hint("钉钉部门　" + r.title + (r.parentTitle ? "　·　上级 " + r.parentTitle : "")) +
          (action === "match"
            ? field(
                "本校部门 *",
                select("target", [["", "请选择本校对应部门"], ...choices], r.suggestion, true)
              )
            : hint(
                action === "make"
                  ? r.parent == null
                    ? "请先关联上级部门。"
                    : "将在 " + (r.parent ? dept(r.parent) : company) + " 下新建同名部门组。"
                  : "本校部门　" + dept(r.local)
              )) +
          hint("仅变更本校部门关联，不修改钉钉通讯录、员工档案和登录账号。"),
        "确认" + (action === "make" ? "新建" : action === "match" ? "关联" : "解除"),
        (f) =>
          post("associate", {
            ...f,
            id: key,
            revision: data.ding.revision,
            action: { match: "link", make: "create", unlink: "unlink" }[action],
          })
      );
    }

    async function click(e) {
      const b = e.target.closest("button[data-org]");
      if (!b || busy || disposed) return;
      const { org: action, ref: key } = b.dataset;
      const d = deps.get(key),
        r = employees.get(key),
        j = jobs.get(key);
      switch (action) {
        case "tab":
          mode = key === "free" ? "staff" : key;
          segment = key === "free" ? "free" : "active";
          find = "";
          detail = "members";
          return redraw();
        case "select":
          treeId = key;
          mode = "tree";
          detail = "members";
          find = "";
          return redraw();
        case "fold":
          if (folded.has(key)) folded.delete(key);
          else folded.add(key);
          host.querySelector(".so-tree").innerHTML = renderTree();
          return;
        case "detail":
          detail = key;
          find = "";
          return redraw();
        case "export":
          return printGrid(grid.title, grid, company, "导出");
        case "new":
          return editDepartment();
        case "edit":
          return editDepartment(d);
        case "toggle":
          return show(
            d.disabled ? "启用部门" : "停用部门",
            hint(d.title) + hint("停用将保留原有记录，有在职人员、启用中下级或钉钉关联时需先调整。"),
            d.disabled ? "确认启用" : "确认停用",
            () => rpc("toggle_department", { key, version: d.version }, true)
          );
        case "provision":
          return frappe.tjyOpenProvisioning(company, {department:key, refresh:load});
        case "hire":
          return staffing();
        case "move":
          return staffing(r);
        case "card":
          return employeeCard(r);
        case "leave":
          return show(
            "登记离职",
            hint(r.name + " · " + dept(r.dept)) +
              field(
                "离职日期 *",
                input(
                  "date",
                  data.today,
                  "date",
                  `min="${esc(r.joined)}" max="${esc(data.today)}" required`
                )
              ) +
              hint("请先完成部门负责人和账号交接。已关联的登录账号需由管理员先行停用。"),
            "确认离职",
            (f) => post("staffing", { ...f, ...was(r), action: "leave" })
          );
        case "mark":
          return show(
            "登记考勤",
            hint(day + "　·　" + r.name + "　·　" + dept(r.dept)) +
              field(
                "考勤结果 *",
                select(
                  "status",
                  [
                    ["", "请选择"],
                    ["Present", "出勤"],
                    ["Absent", "缺勤"],
                    ["Work From Home", "居家办公"],
                  ],
                  "",
                  true
                )
              ) +
              hint("确认后直接提交当日考勤，请先核对日期与人员。"),
            "提交考勤",
            (f) => post("mark", { ...f, ...was(r), date: day })
          );
        case "newJob":
          return show(
            "新增岗位",
            field("岗位名称 *", input("title", "", "text", 'required maxlength="72"')) +
              hint("岗位用于员工档案和在岗人数统计，系统权限在用户管理中分配。"),
            "保存岗位",
            (f) => post("position", f)
          );
        case "toggleJob":
          return show(
            j.disabled ? "启用岗位" : "停用岗位",
            hint(j.title) + hint("岗位设置仅对当前学校生效。"),
            "确认" + (j.disabled ? "启用" : "停用"),
            () => post("position", was(j))
          );
        case "match":
        case "make":
        case "unlink":
          return compare(action, key);
        case "save":
          return submitSheet();
        case "cancel":
          return dismiss();
      }
    }
    function change({ target: t }) {
      if (t.name === "segment") {
        segment = t.value;
        find = "";
        return redraw();
      }
      if (t.name === "day") {
        day = t.value || data.today;
        return redraw();
      }
    }
    function search({ target: t }) {
      if (t.name === "treeSearch") {
        treeSearch = t.value;
        host.querySelector(".so-tree").innerHTML = renderTree();
      }
      if (t.name === "find") {
        find = t.value;
        host.querySelector(".so-result").innerHTML = content();
      }
    }
    const handlers = { click, input: search, change };
    for (const [key, fn] of Object.entries(handlers)) host.addEventListener(key, fn);
    return {
      load,
      dispose() {
        disposed = true;
        sequence++;
        dismiss();
        for (const [key, fn] of Object.entries(handlers)) host.removeEventListener(key, fn);
      },
    };
  };
})();
