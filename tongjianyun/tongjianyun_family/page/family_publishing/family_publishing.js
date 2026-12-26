(() => {
  "use strict";
  const PAGE = "family-publishing",
    api = "tongjianyun.tongjianyun_family.publishing.";
  const esc = (x) => frappe.utils.escape_html(String(x ?? ""));
  const options = (items, val) =>
    Object.entries(items)
      .map(([k, t]) => `<option value="${esc(k)}" ${k === val ? "selected" : ""}>${esc(t)}</option>`)
      .join("");
  const btn = (k, t, val = "", cls = "") =>
    `<button type="button" data-do="${k}" data-val="${esc(val)}" class="${cls}">${esc(t)}</button>`;
  const empty = (t) => `<div class="fm-empty" role="status">${esc(t)}</div>`;
  const input = (k, t, type = "text", attrs = "") =>
    `<label>${esc(t)}<input name="${k}" type="${type}" ${attrs}></label>`;
  const call = async (method, args = {}, post = false) =>
    (await frappe.call({ method: api + method, args, type: post ? "POST" : "GET" })).message;
  const table = (headers, rows) =>
    `<div class="fp-scroll"><table><thead><tr>${headers
      .map((t) => `<th>${t}</th>`)
      .join("")}</tr></thead><tbody>${rows
      .map((row) => `<tr>${row.map((c) => `<td>${c}</td>`).join("")}</tr>`)
      .join("")}</tbody></table></div>`;
  const records = (rows) =>
    rows.length
      ? table(
          ["公示项目", "说明", "公示内容"],
          rows.map((r) => [
            `<b>${esc(r.title)}</b>${r.ref ? `<br><small>${esc(r.ref)}</small>` : ""}`,
            esc(r.meta),
            Object.entries(r.fields)
              .map(([k, v]) => `<span class="fp-field"><small>${esc(k)}</small> ${esc(v)}</span>`)
              .join(""),
          ])
        )
      : empty("该日期暂无符合条件的业务记录，请核对日期和原始单据。");
  const period = (r) => esc(r.day) + (r.day === r.until ? "" : " 至 " + esc(r.until));
  function mount(wrapper) {
    const page = frappe.ui.make_app_page({ parent: wrapper, title: "家校公示管理", single_column: true });
    const root = document.createElement("div");
    root.className = "tjy-pub";
    page.main.empty().append(root);
    const $ = (s) => root.querySelector(s);
    let config,
      company,
      canteen,
      stage = "",
      kind = "",
      number = 1,
      desk,
      seq = 0,
      current,
      snapshot,
      files = [],
      busy = false;
    const scope = () => ({ company, canteen });
    const tools =
      () => `<header class="fm-line"><div><h2>家长监督中心</h2><small>核对内容和范围后送审，另一位负责人复核后生效。</small></div>
 <div class="fm-actions">${desk.admin ? btn("users", "家长账号") : ""}${btn("qr", "家长入口码")}${
        desk.manager ? btn("logs", "访问记录") : ""
      }${btn("new", "＋ 新建公示", "", "fm-primary")}</div></header>
 <div class="fm-actions fp-tools"><select name="company" aria-label="学校">${options(
   Object.fromEntries(Object.keys(config.schools).map((k) => [k, k])),
   company
 )}</select>
 <select name="canteen" aria-label="食堂">${options(config.schools[company], canteen)}</select>
 <select name="kind" aria-label="类别">${options({ "": "全部类别", ...desk.kinds }, kind)}</select>
 <select name="stage" aria-label="状态">${options(
   { "": "全部状态", 待审核: "待审核", 已发布: "已发布", 已撤回: "已撤回", 已退回: "已退回" },
   stage
 )}</select>${btn("refresh", "刷新")}</div>`;
    function draw() {
      const list = desk.rows.map((r) => [
        `<b>${esc(r.title)}</b>`,
        period(r),
        esc(r.scope),
        `<span class="fp-badge" data-done="${r.stage === "已发布"}">${esc(r.stage)}</span>`,
        esc(r.owner),
        esc(r.version.slice(0, 16)),
        btn("detail", r.review ? "去审核" : "查看", r.key, "fm-link"),
      ]);
      root.innerHTML =
        tools() +
        `<div class="fp-body">${
          list.length
            ? table(["类别", "业务日期 / 有效期", "可见范围", "状态", "提交人", "更新于", "操作"], list)
            : empty("没有符合条件的公示。食谱由原有「食谱公示」流程管理。")
        }
 <div class="fm-line fp-pager"><small>共 ${desk.total} 条 · 第 ${number} 页</small><div>${
          number > 1 ? btn("prev", "上一页") : ""
        } ${number * 30 < desk.total ? btn("next", "下一页") : ""}</div></div></div>
 <div class="fm-actions">${desk.kinds.visits ? btn("route", "陪餐计划与审核", "meal-companion-booking") : ""}${
          desk.kinds.food ? btn("route", "晒饭台账", "school-ledgers") : ""
        }${
          desk.manager || desk.kinds.clean ? btn("route", "本校投诉办理", "school-complaints") : ""
        }</div><dialog></dialog>`;
    }
    function close() {
      seq++;
      $("dialog")?.close();
      $("dialog")?.replaceChildren();
      files = [];
      current = snapshot = null;
    }
    function modal(title, html) {
      const el = $("dialog");
      el.innerHTML = `<header class="fm-line"><h2>${esc(title)}</h2>${btn("back", "关闭")}</header><p>${esc(
        company
      )} · ${esc(config.schools[company][canteen])}</p>${html}`;
      el.oncancel = (e) => {
        e.preventDefault();
        if (!busy) close();
      };
      el.show();
      el.focus();
    }
    async function load(start = false) {
      close();
      const tick = seq;
      root.innerHTML = empty("正在核对公示权限…");
      try {
        if (start) {
          await frappe.require("/assets/tongjianyun/css/family_center.css?v=20261221.1.css");
          const opts = await call("options");
          if (tick !== seq) return;
          config = opts;
          const jump = frappe.route_options || {};
          frappe.route_options = null;
          company = jump.company || company;
          canteen = jump.canteen || canteen;
          kind = stage = "";
          number = 1;
        }
        if (!Object.hasOwn(config.schools, company)) company = Object.keys(config.schools)[0];
        if (!Object.hasOwn(config.schools[company], canteen)) canteen = Object.keys(config.schools[company])[0];
        const result = await call("desk", { ...scope(), stage, kind, page: number });
        if (tick === seq) {
          desk = result;
          draw();
        }
      } catch {
        if (tick === seq)
          root.innerHTML = empty("暂时无法读取公示，请核对学校与岗位权限。") + btn("retry", "重新加载");
      }
    }
    function create() {
      modal(
        "新建公示",
        `<form id="fp-form"><div class="fp-form"><label>业务类别<select name="topic">${options(
          desk.kinds,
          kind || "notice"
        )}</select></label>
 <label>业务日 / 开始日期<input type="date" required name="first" value="${esc(config.today)}"></label>
 <label>截止日期<input name="last" type="date" value="${esc(config.today)}"></label>
 <label>可见范围<select name="audience"><option>本校家长</option><option>家委会</option></select></label></div>
 <div id="fp-more" class="fp-form"></div><p id="fp-hint"></p>
 <button class="fm-primary" type="submit">预览公示内容</button></form><div id="fp-preview"></div>`
      );
      return extra();
    }
    function invalidate() {
      seq++;
      snapshot = null;
      files = [];
      $("#fp-preview")?.replaceChildren();
    }
    async function extra() {
      invalidate();
      const form = $("#fp-form"),
        topic = form.elements.topic.value;
      const special = ["committee", "child"].includes(topic);
      const a = form.elements.audience;
      a.closest("label").hidden = special;
      a.value = ["live", "receipt", "cert"].includes(topic) ? "家委会" : "本校家长";
      form.elements.last.closest("label").hidden = !config.ranged.includes(topic);
      form.elements.last.disabled = !config.ranged.includes(topic);
      $("#fp-hint").textContent =
        {
          child: "仅供该学生当前绑定的监护人查看。",
          committee: "审核后该家长在有效期内可查看本食堂家委会专属内容。",
          notice: "通知仅在所选日期范围内列出。",
          live: "按学校时间开放指定点位，须已接入视频网关。",
          env: "允许查看所选日期内的当日环境设备读数。",
          counts: "请填确认过的去重人数。留空时不把各餐供餐人次相加。",
          market: "按所选食材的库存单位录入，市场参考价最多有效 7 天。",
          food: "每条记录均须附经校方确认的公示照片。",
        }[topic] || "公示内容取自所选业务日期，送审后不随原单据自动更新。";
      const targets = { child: "在读学生", committee: "家长", market: "食材与单位", live: "授权点位" };
      const fields = {
        counts: input("people", "核实当日就餐人数（选填）", "number", 'min="1" max="1000000"'),
        live: input("opens", "开始时间", "time", "required") + input("closes", "结束时间", "time", "required"),
        market:
          input("rate", "市场参考单价", "number", 'min="0.000001" step="0.000001" required') +
          input("source", "采价来源", "text", 'required maxlength="120"'),
      };
      let html = fields[topic] || "";
      if (topic === "child" || topic === "notice") {
        html =
          input("title", topic === "child" ? "营养餐项目" : "通知标题", "text", 'required maxlength="75"') +
          (topic === "child" ? input("slot", "餐次", "text", 'required maxlength="45"') : "") +
          `<label class="fp-full">${
            topic === "child" ? "供餐安排" : "通知正文"
          }<textarea name="body" required rows="3" maxlength="${
            topic === "child" ? 240 : 600
          }"></textarea></label>`;
      }
      $("#fp-more").innerHTML = html;
      if (targets[topic]) {
        const picker = document.createElement("label");
        picker.className = "fp-full";
        picker.innerHTML = `${targets[topic]}<select name="subject" required><option value="">正在读取…</option></select>`;
        $("#fp-more").prepend(picker);
        const values = await call("choices", { ...scope(), kind: topic });
        if (picker.isConnected)
          picker.querySelector("select").innerHTML =
            `<option value="">${Object.keys(values).length ? "请选择" : "暂无可选对象"}</option>` +
            options(values);
      }
    }
    async function preview() {
      invalidate();
      const tick = seq;
      const { topic, first, last, audience, ...form } = Object.fromEntries(new FormData($("#fp-form")));
      const args = { ...scope(), kind: topic, first, last: last || first, form: JSON.stringify(form) };
      const data = await call("preview", args, true);
      if (seq !== tick) return;
      snapshot = { ...args, audience, revision: data.stamp };
      const labels = config.media[topic];
      const media = labels
        ? `<h3>公示影像</h3><small>只选已脱敏、可公示的图片或收货短视频，最多 12 份，合计 6 MB。</small>
 <div class="fm-actions">${
   Object.keys(data.refs).length
     ? `<select aria-label="关联单据" id="fp-ref">${options(data.refs)}</select>${btn("original", "核对原图")}`
     : ""
 }
 <select id="fp-label" aria-label="影像用途">${options(Object.fromEntries(labels.map((k) => [k, k])))}</select>
 <input id="fp-upload" type="file" aria-label="上传公示副本" accept="image/jpeg,image/png,image/webp,video/mp4,video/webm"></div><div id="fp-original"></div><div id="fp-files" class="fp-files"></div>`
        : "";
      $("#fp-preview").innerHTML =
        records(data.rows) +
        (data.rows.length
          ? media +
            `<footer><label><input type="checkbox" id="fp-check"> 已核对内容、受众和影像隐私，确认可以送审</label>${btn(
              "send",
              "提交审核",
              "",
              "fm-primary"
            )}</footer>`
          : "");
      $("#fp-preview").scrollIntoView({ block: "nearest" });
    }

    const ref = () => $("#fp-ref")?.value || "";
    const mediaTag = (mime, body) =>
      mime.startsWith("video/")
        ? `<video controls playsinline src="data:${esc(mime)};base64,${esc(body)}"></video>`
        : `<img src="data:${esc(mime)};base64,${esc(body)}" alt="公示影像">`;
    function fileList() {
      $("#fp-check").checked = false;
      $("#fp-files").innerHTML = files
        .map(
          (f, i) =>
            `<div>${mediaTag(f.mime, f.body)}<small>${esc(f.ref)} · ${esc(f.label)}</small> ${btn(
              "remove",
              "移除",
              i,
              "fm-link"
            )}</div>`
        )
        .join("");
    }
    function add(file) {
      if (files.length >= 12 || [...files, file].reduce((s, f) => s + f.body.length * 0.75, 0) > 6291458)
        return frappe.msgprint("公示影像超出 12 份或 6 MB，请压缩后再试。");
      files.push(file);
      fileList();
      $("#fp-original").replaceChildren();
    }
    async function upload(el) {
      const selected = el.files[0];
      if (!selected) return;
      const label = $("#fp-label").value,
        source = ref(),
        tick = seq;
      el.value = "";
      if (
        selected.size > 6291456 ||
        !(label === "收货视频" ? ["video/mp4", "video/webm"] : ["image/jpeg", "image/png", "image/webp"]).includes(
          selected.type
        )
      )
        return frappe.msgprint("请按影像类别上传 6 MB 以内的 JPG、PNG、WebP 图片或 MP4、WebM 视频。");
      const reader = new FileReader();
      reader.onload = () => {
        if (tick === seq) add({ label, ref: source, body: reader.result.split(",")[1], mime: selected.type });
      };
      reader.onerror = () => frappe.msgprint("读取文件失败");
      reader.readAsDataURL(selected);
    }
    async function action(k, v) {
      const tick = seq;
      if (k === "retry") return load(true);
      if (k === "next" || k === "prev") {
        number += k === "next" ? 1 : -1;
        return load();
      }
      if (k === "refresh") return load();
      if (k === "new") return create();
      if (k === "back") return close();
      if (k === "route") return frappe.set_route(v);
      if (k === "users") {
        await frappe.require("/assets/tongjianyun/js/regional_accounts.js?v=20261226.teachers.js");
        if (tick === seq) return frappe.tjySchoolAccounts(company, "users", () => load(true));
        return;
      }
      if (k === "qr") {
        const q = await call("qr", scope());
        if (tick !== seq) return;
        modal(
          "家长登录入口",
          `<canvas></canvas><p>扫码后仍需登录并核对在读学生与监护人关系。二维码不包含授权信息。</p><input readonly aria-label="家长入口地址" value="${esc(
            q.link
          )}"> ${btn("copy", "复制地址")} ${btn("save", "下载二维码")}`
        );
        const canvas = $("canvas");
        canvas.width = canvas.height = (q.matrix.length + 8) * 8;
        const ctx = canvas.getContext("2d");
        ctx.fillStyle = "#fff";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = "#123c29";
        q.matrix.forEach((row, i) =>
          row.forEach((c, j) => {
            if (Number(c)) ctx.fillRect((j + 4) * 8, (i + 4) * 8, 8, 8);
          })
        );
        return;
      }
      if (k === "save") {
        const a = document.createElement("a");
        a.href = $("canvas").toDataURL();
        a.download = "家长监督中心.png";
        a.click();
        return;
      }
      if (k === "copy") {
        const field = $("dialog input");
        field.select();
        await navigator.clipboard.writeText(field.value);
        return frappe.show_alert("已复制");
      }
      if (k === "logs") {
        const rows = await call("logs", scope());
        if (tick !== seq) return;
        return modal(
          "最近 100 条记录",
          table(
            ["时间", "操作", "访问者", "对象", "说明"],
            rows.map((r) => [r.at, r.action, r.user, r.target, r.summary].map(esc))
          )
        );
      }
      if (k === "original") {
        const { kind, first } = snapshot,
          source = ref();
        const body = await call("original", { ...scope(), kind, first, ref: source }, true);
        if (tick !== seq || ref() !== source) return;
        $("#fp-original").innerHTML = mediaTag("image/jpeg", body) + btn("add", "确认原图无需脱敏并加入公示");
        return;
      }
      if (k === "add") {
        const label = config.media[snapshot.kind][0];
        return add({ label, ref: ref(), body: $("#fp-original img").src.split(",")[1], mime: "image/jpeg" });
      }
      if (k === "remove") {
        files.splice(Number(v), 1);
        return fileList();
      }
      if (k === "send") {
        if (!$("#fp-check").checked) return window.alert("请先核对公示内容和隐私处理。");
        await call(
          "submit",
          {
            ...snapshot,
            confirmed: 1,
            attachments: JSON.stringify(files.map(({ label, ref, body }) => ({ label, ref, body }))),
          },
          true
        );
        if (seq === tick) {
          stage = kind = "";
          number = 1;
          frappe.show_alert("已送审，等待独立复核");
          return load();
        }
        return;
      }
      if (k === "detail") {
        const d = await call("detail", { ...scope(), key: v }, true);
        if (seq !== tick) return;
        current = d;
        modal(
          d.title,
          `<div class="fm-line"><b>${period(d)} · ${esc(d.scope)} · ${esc(d.stage)}</b><small>${esc(
            d.owner
          )} 提交</small></div>
 ${
   d.form.subject
     ? `<p>关联对象　${esc(d.rows[0].target || d.form.subject)} ${
         d.form.opens ? esc(d.form.opens + " 至 " + d.form.closes) : ""
       }</p>`
     : ""
 }
 ${records(d.rows)}
 <div class="fm-actions">${d.media
   .map((m, i) => btn("proof", m.label + " " + m.ref, i))
   .join("")}</div><div id="fp-proof"></div>
 <h3>操作记录</h3>${d.history
   .map((r) => `<p>${esc(r.at)} · ${esc(r.user)} · ${esc(r.action)}　${esc(r.note)}</p>`)
   .join("")}
 ${
   d.review || d.withdraw
     ? `<footer><input id="fp-note" maxlength="240" placeholder="处理意见（退回必填）" aria-label="处理意见">${
         d.withdraw ? btn("decide", "撤回", "撤回") : ""
       }${
         d.review ? btn("decide", "退回", "退回") + btn("decide", "审核发布", "审核发布", "fm-primary") : ""
       }</footer>`
     : ""
 }`
        );
        return;
      }
      if (k === "proof") {
        const file = await call("proof", { ...scope(), key: current.key, index: v }, true);
        if (tick === seq) $("#fp-proof").innerHTML = mediaTag(file.mime, file.body);
        return;
      }
      if (k === "decide") {
        const note = $("#fp-note").value.trim();
        if (v === "退回" && !note) return window.alert("请填写退回原因。");
        if (
          !window.confirm(
            `确认${v}「${current.title}」？\n${company} · ${config.schools[company][canteen]} · ${current.scope}`
          )
        )
          return;
        await call("decide", { ...scope(), key: current.key, version: current.version, action: v, note }, true);
        if (seq === tick) {
          frappe.show_alert("已完成" + v);
          return load();
        }
        return;
      }
    }
    async function run(fn) {
      if (busy) return;
      busy = true;
      try {
        await fn();
      } catch (err) {
        const dialog = $("dialog");
        if (dialog?.open) {
          const warning = document.createElement("p");
          warning.setAttribute("role", "alert");
          warning.textContent = "操作未完成，请核对权限、来源数据和填写内容。";
          dialog.querySelector('[role="alert"]')?.remove();
          dialog.append(warning);
          warning.scrollIntoView({ block: "nearest" });
        } else if (!err?.responseJSON) frappe.msgprint("操作未完成，请刷新后重试。");
      } finally {
        busy = false;
      }
    }
    root.addEventListener("click", (e) => {
      const b = e.target.closest("[data-do]");
      if (b) run(() => action(b.dataset.do, b.dataset.val));
    });
    root.addEventListener("submit", (e) => {
      e.preventDefault();
      run(preview);
    });
    root.addEventListener("input", (e) => {
      if (e.target.closest("#fp-form") && (snapshot || busy)) invalidate();
    });
    root.addEventListener("change", (e) => {
      const el = e.target;
      if (el.name === "topic") return extra().catch(() => frappe.show_alert("请核对当前业务权限"));
      if (el.id === "fp-ref") return $("#fp-original").replaceChildren();
      if (el.id === "fp-upload") return upload(el);
      if (!el.closest(".fp-tools")) return;
      if (el.name === "company") {
        company = el.value;
        canteen = "";
        kind = "";
      }
      if (el.name === "canteen") {
        canteen = el.value;
        kind = "";
      }
      if (el.name === "stage") stage = el.value;
      if (el.name === "kind") kind = el.value;
      number = 1;
      load();
    });
    wrapper.showPublishing = () => load(true);
    frappe.router.on("change", () => {
      if (frappe.get_route()[0] !== PAGE) {
        close();
        root.replaceChildren();
        desk = null;
      }
    });
  }
  frappe.pages[PAGE].on_page_load = mount;
  frappe.pages[PAGE].on_page_show = (w) => w.showPublishing();
})();
