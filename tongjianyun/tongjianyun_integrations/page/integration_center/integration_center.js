(() => {
  "use strict";
  const PAGE = "integration-center";
  const esc = value => String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
  const glyphs = {
    link: "M9 15l6-6M10 6l2-2a5.66 5.66 0 0 1 8 8l-3 3M14 18l-2 2a5.66 5.66 0 0 1-8-8l3-3",
    branch: "M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4",
    people: "M15 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M12.5 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M16 4a4 4 0 0 1 0 7.5M18 15a4 4 0 0 1 4 4v2",
    check: "M22 11v1a10 10 0 1 1-6-9M8 11l4 4L22 4",
    refresh: "M20 4v5h-5M4 20v-5h5M20 9a8.5 8.5 0 0 0-16-1M4 15a8.5 8.5 0 0 0 16 1",
    arrow: "M4 12h16M14 6l6 6-6 6",
    shield: "M12 2l8 3v6c0 5-4 9-8 11-4-2-8-6-8-11V5zM8.5 11.5l2.5 2.5 5-5",
  };
  const icon = key => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${glyphs[key]}"/></svg>`;
  const tag = (label, tone = "") => `<span class="ti-label ${tone}">${esc(label)}</span>`;
  const retry = `<button type="button" data-do="refresh">${icon("refresh")}重新检查</button>`;
  const count = n => n == null ? "—" : Number(n).toLocaleString("zh-CN");
  const stat = (label, n, unit, symbol) => `<article><span class="ti-icon">${icon(symbol)}</span>
    <div><small>${label}</small><strong>${count(n)}</strong>${n == null ? "" : unit}</div></article>`;
  const line = (label, text, status, tone) => `<li><div><b>${label}</b><small>${esc(text)}</small></div>${tag(status, tone)}</li>`;

  function mappingPanel(employees) {
    const map = employees?.mapping;
    if (!map || !employees.active) {
      const reason = employees?.notice || (employees ? "暂无在职员工，请先完善本园员工档案。" : "当前学校无法读取员工统计。");
      return `<div class="ti-empty">${icon("people")}${esc(reason)}</div>`;
    }
    const percent = Math.round(map.mapped / employees.active * 1000) / 10;
    return `<div class="ti-coverage"><div class="ti-ring" style="--done:${percent}%">
      <div><strong>${percent}%</strong><small>映射完整率</small></div></div>
      <dl>${[["唯一 ID", map.mapped], ["未填写", map.missing], ["ID 重复", map.conflicts]].map(
        ([label, n]) => `<div><dt>${label}</dt><dd>${count(n)} 人</dd></div>`).join("")}</dl></div>`;
  }

  function summary(data) {
    const staff = data.employees, mapping = staff?.mapping;
    return `<section class="ti-banner"><span class="ti-icon">${icon("link")}</span>
      <div><h3>钉钉通讯录 ${tag("未接入")}</h3><p>先核对本园已有部门和员工资料。本次检查不访问钉钉。</p></div>
      <button type="button" class="ti-main" data-do="dingtalk">查看接入检查 ${icon("arrow")}</button></section>
      <div class="ti-stats">${stat("启用部门", data.departments, "个", "branch")}
        ${stat("在职员工", staff?.active, "人", "people")}
        ${stat("已填唯一钉钉 ID", mapping?.mapped, "人", "check")}</div>
      <div class="ti-columns">
        <section><h3>人员映射</h3>${mappingPanel(staff)}
          <p>仅统计本园在职员工档案。已填 ID 的有效性仍需钉钉授权后核验。</p></section>
        <section><h3>接入范围</h3><ul>
          ${line("组织与人员", "只读取童健云本地统计，不导入或改写档案。", "仅检查", "ok")}
          ${line("账号与权限", "保留现有登录方式、角色和审批权限。", "保持不变")}
          ${line("考勤与打卡", "现有考勤配置及任务继续由原功能管理。", "保持不变")}
        </ul></section>
      </div>`;
  }

  function checks(data) {
    const staff = data.employees, map = staff?.mapping;
    const hasStaff = staff?.active > 0;
    const check = (label, n, unit, empty) => n == null
      ? line(label, "无可见统计，请核对菜单权限和模块安装情况。", "未核对")
      : n ? line(label, `本园共 ${n} ${unit}。`, "已有档案", "ok") : line(label, empty, "待准备", "warn");
    return `<section class="ti-checks"><div class="ti-heading">
      <h3>本园资料检查 ${tag("只读", "ok")}</h3><button type="button" data-do="home">返回总览</button></div>
      <ul>
        ${check("组织架构", data.departments, "个启用部门", "请先在部门档案中维护本园组织架构。")}
        ${check("人员档案", staff?.active, "名在职员工", "请核对员工所属园所和在职状态。")}
        ${!map || !hasStaff ? line("钉钉 ID", staff?.notice || "暂无可核对的员工资料。", "未核对") :
          line("ID 完整性", map.missing ? `有 ${map.missing} 人未填写。授权前请勿用手机号或姓名代填。` : "均已填写。", map.missing ? "待补充" : "通过", map.missing ? "warn" : "ok") +
          line("ID 唯一性", map.conflicts ? `有 ${map.conflicts} 人共用了 ID，请核对档案归属。` : "已填写的 ID 在本园内没有重复。", map.conflicts ? "需核对" : map.mapped ? "通过" : "暂无 ID", map.conflicts ? "warn" : map.mapped ? "ok" : "")}
      </ul><div class="ti-note">${icon("shield")}<span>仅检查本地资料，不验证企业授权或在线连接。检查结果不会触发账号创建、授权或同步。</span></div>
    </section>`;
  }

  function render(data, detail) {
    if (!data.company) return `<section class="ti-empty">尚无可用园所，请先在学校管理中关联业务公司。${retry}</section>`;
    const options = data.schools.map(co => `<option ${co === data.company ? "selected" : ""} value="${esc(co)}">${esc(co)}</option>`).join("");
    return `<header><h2>${detail ? "钉钉接入检查" : "集成总览"}</h2>
      ${data.schools.length > 1 ? `<select aria-label="选择园所">${options}</select>` : `<span class="ti-school">${esc(data.company)}</span>`}
      <small>检查时间　${esc(data.checked_at)}</small>
      <button type="button" data-do="refresh">${icon("refresh")}刷新</button></header>
      ${detail ? checks(data) : summary(data)}`;
  }

  function setup(wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: "第三方集成中心", single_column: true});
    const root = document.createElement("main");
    root.className = "tjy-integrations";
    page.main.empty().append(root);
    let serial = 0, company = "";
    async function refresh() {
      const id = ++serial;
      const detail = frappe.get_route()[1] === "dingtalk";
      root.innerHTML = '<div class="ti-empty" role="status">正在核对园所资料…</div>';
      try {
        const {message} = await frappe.call({
          method: "tongjianyun.tongjianyun_integrations.api.overview", type: "GET", args: {company},
        });
        if (id !== serial) return;
        company = message.company;
        root.innerHTML = render(message, detail);
      } catch {
        if (id !== serial) return;
        company = "";
        root.innerHTML = `<section class="ti-empty" role="alert">无法加载资料，请核对园所权限或重试。${retry}</section>`;
      }
    }
    root.addEventListener("change", event => {
      if (event.target.tagName !== "SELECT") return;
      company = event.target.value;
      return refresh();
    });
    root.addEventListener("click", event => {
      const action = event.target.closest("[data-do]")?.dataset.do;
      if (action === "refresh") return refresh();
      if (action === "home") return frappe.set_route(PAGE);
      if (action === "dingtalk") return frappe.set_route(PAGE, "dingtalk");
    });
    wrapper.integrationShow = refresh;
    frappe.router.on("change", () => {
      if (frappe.get_route()[0] !== PAGE) {
        serial++;
        company = "";
        root.replaceChildren();
      }
    });
  }
  frappe.pages[PAGE].on_page_load = setup;
  frappe.pages[PAGE].on_page_show = wrapper => wrapper.integrationShow();
})();
