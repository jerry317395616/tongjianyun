/* No automatic uploads, submissions, approvals or changes to recognition results. */
window.tjyMobileAssistant = function (ui) {
  "use strict";
  const { q, e, icon, btn, hint, card, empty, opts, get, tell, fail, rpc, open, render, changed } = ui;
  const act = (t, k, id = "", cls = "") => btn(t, "ai." + k, cls, id);
  let recognizer = null,
    poll = 0;
  function stop() {
    clearTimeout(poll);
    if (recognizer) {
      recognizer.abort();
      recognizer = null;
    }
  }
  const imgInput = (title, field) =>
    `<label class="mw-file">${icon("photo")}${e(title)}<input data-extra="${field}" type="file" accept="image/*"></label>`;
  function view(p) {
    const topics = Object.entries(p.topics || {}),
      speech = !!(p.speech && (window.SpeechRecognition || window.webkitSpeechRecognition));
    const modes = { brief: "工作简报", ocr: "单据识别", voice: "语音速记", vision: "图片巡查" };
    const mode = p.mode || "brief";
    const head = ui.ws.sub(modes, mode, "aimode");
    if (mode === "brief") {
      return (
        head +
        card(
          "工作简报",
          topics.length
            ? `<label class="mw-field"><span>解读主题</span><select data-extra="topic">${opts(p.topics, p.topic || "today", "")}</select></label>
        <textarea id="ai-query" placeholder="可选，例如今天有哪些异常，或直接选择主题" maxlength="180" rows="2">${e(p.question)}</textarea>
        <div class="actions">${speech ? act(icon("mic") + "语音提问", "dictate", "ai-query") : ""}${act("查看业务依据", "preview", "", "primary")}</div>` +
                hint("先在本站核对汇总，再由本人决定是否交给 Flow 解读。不要输入姓名、证件号码或密钥。")
            : empty("当前岗位没有可用的解读主题。"),
        ) +
        (p.report
          ? card(
              e(p.report.title),
              hint(p.report.period) +
                (p.report.lines || []).map((x) => `<p>${e(ui.fmt(x))}</p>`).join("") +
                hint(p.report.note || "仅供核对，以业务单据为准。") +
                (p.report.available && !p.run
                  ? act(icon("assistant") + "生成智能解读", "generate", "", "primary")
                  : !p.report.available
                    ? hint("当前无可解读的汇总或尚未配置 Flow。")
                    : ""),
            )
          : "") +
        (p.run
          ? card(
              "智能解读",
              `<div class="mw-answer">${e(p.answer || p.status || "正在生成…")}</div>` +
                (!p.answer ? act("刷新结果", "result") : "") +
                hint("内容由模型生成，请人工核实。"),
            )
          : "")
      );
    }
    if (mode === "ocr") {
      return (
        head +
        card(
          "单据文字与数量",
          p.ocr
            ? hint("选择单页送货单、票据或标签。本站本地识别，不发送第三方，不留存原图。") +
                imgInput("选择照片", "ocr") +
                (p.photo
                  ? `<img class="mw-ocr" alt="待识别单据" src="data:image/jpeg;base64,${e(p.photo)}">${act("开始识别", "read", "", "primary")}`
                  : "")
            : empty("本站尚未安装本地识别组件，可手动录入。"),
        ) +
        (p.recognized
          ? card(
              "识别候选 · 请核对",
              hint((p.recognized.dates || []).join(" · ")) +
                p.recognized.values
                  .map((r, i) => act(e(r.value + " " + r.unit) + " · 复制", "value", i, "mw-tag"))
                  .join("") +
                `<textarea rows="8" id="ai-text">${e(p.recognized.lines.join("\n"))}</textarea>` +
                act("复制已核对文字", "copy") +
                hint("核实单位、数量和小数点后再录入原单。"),
            )
          : "")
      );
    }
    if (mode === "voice") {
      return (
        head +
        card(
          "现场速记",
          hint(
            speech
              ? "点击麦克风开始，确认文字后可复制到检查总结或备注。"
              : "浏览器语音输入未启用，可以使用手机键盘的语音按钮或手工输入。",
          ) +
            `<textarea id="ai-text" rows="7" maxlength="1500" placeholder="记录现场情况与处理建议">${e(p.memo)}</textarea><div class="actions">
        ${speech ? act(icon("mic") + "开始听写", "dictate", "ai-text") : ""}${act("复制文字", "copy")}</div>`,
        )
      );
    }
    return (
      head +
      card(
        "单次图片巡查",
        p.vision
          ? hint(
              "使用本校 AI 巡检规则。请先遮挡人脸、姓名等个人信息。上传后计入巡检用量并保留巡检记录，不自动定性、创建预警或销项。",
            ) +
              imgInput("选择现场照片", "vision") +
              (p.photo
                ? `<img class="mw-ocr" alt="巡查照片" src="data:image/jpeg;base64,${e(p.photo)}">
          <label class="mw-switch"><span>${e(p.consent)}</span><input type="checkbox" id="mw-consent"></label>
          ${act("提交图片分析", "inspect", "", "primary")}`
                : "")
          : hint("当前未开放。需同时具备巡检和图片权限，由学校启用图片分析，并完成巡检规则与模型配置。"),
      ) +
      (p.task
        ? card(
            "巡查结果",
            hint(p.status || "正在排队处理…") +
              (p.checks || [])
                .map(
                  (r) =>
                    `<article><h3>${e(r.title)}<em>${e(r.state)}</em></h3>${hint(r.detail)}${hint(r.info)}</article>`,
                )
                .join("") +
              act("刷新结果", "check") +
              ui.tools.links(["daily", "fix"]),
          )
        : "")
    );
  }
  async function copy(text) {
    if (!text) fail("请先填写需要复制的内容。");
    if (!navigator.clipboard?.writeText) fail("当前浏览器请长按文字复制");
    await navigator.clipboard.writeText(text);
    tell("已复制，请核实后使用");
  }
  async function pollOnce(action, p, retries = 15) {
    clearTimeout(poll);
    if (get().panel !== p || get().kind !== "assistant") return;
    const { company, canteen } = get().place;
    const r =
      action === "check"
        ? await rpc("assistant.inspect_photo", { company, canteen, task: p.task }, true)
        : await rpc("assistant.analyze", { company, canteen, action, run: p.run }, true);
    if (get().panel !== p) return;
    if (action === "check") {
      p.status = [r.state, r.note].filter(Boolean).join(" · ");
      p.checks = r.rows;
    } else {
      p.answer = r.text;
      p.status = r.message || "正在生成，请稍候…";
    }
    if (retries > 0 && (r.status === "Running" || ["排队中", "分析中", "执行中", "处理中"].includes(r.state))) {
      poll = setTimeout(() => pollOnce(action, p, retries - 1).catch(ui.problem), 3500);
    }
    render();
  }
  function switchMode(target) {
    const { panel: p } = get();
    if (target === p.mode) return;
    if (!ui.leave()) return;
    changed(false);
    stop();
    p.mode = target;
    p.photo = "";
    p.status = "";
    render();
    if (target === "brief" && p.run && !p.answer) pollOnce("result", p).catch(ui.problem);
    if (target === "vision" && p.task) pollOnce("check", p).catch(ui.problem);
  }
  async function click(act, id) {
    const { place, panel: p } = get(),
      { company, canteen } = place;
    if (act === "value") return copy(p.recognized.values[id].value);
    if (act === "copy") {
      await copy(q("#ai-text")?.value);
      changed(false);
      return;
    }
    if (act === "dictate") {
      if (recognizer) {
        recognizer.stop();
        return;
      }
      if (!confirm("使用浏览器语音服务，音频可能由设备服务商处理。请勿口述个人资料。确认开始？")) return;
      const node = q("#" + id),
        rec = new (window.SpeechRecognition || window.webkitSpeechRecognition)();
      rec.lang = "zh-CN";
      rec.onresult = (ev) => {
        if (node.isConnected) {
          node.value = (node.value + ev.results[0][0].transcript).slice(
            0,
            node.maxLength > 0 ? node.maxLength : 1500,
          );
          node.dispatchEvent(new Event("input", { bubbles: true }));
          tell("请核对识别内容。");
        }
      };
      rec.onend = () => {
        recognizer = null;
      };
      rec.onerror = () => tell("未获取语音，可用键盘录入。");
      rec.start();
      recognizer = rec;
      tell("正在听写…");
      return;
    }
    if (act === "preview") {
      p.topic = q('[data-extra="topic"]').value;
      p.question = q("#ai-query").value.trim();
      const report = await rpc(
        "assistant.analyze",
        { ...place, topic: p.topic, question: p.question, action: "preview" },
        true,
      );
      Object.assign(p, { outdated: false, report, topic: report.topic, run: null, answer: "" });
      changed(false);
      render();
      return;
    }
    if (act === "generate") {
      if (p.outdated) fail("提问已变更，请重新查看业务依据。");
      if (!confirm("将授权范围内的业务汇总交给本站配置的 Flow 模型生成简报，确认继续？")) return;
      const r = await rpc(
        "assistant.analyze",
        {
          company,
          canteen,
          topic: p.report.topic,
          day: p.report.date,
          fingerprint: p.report.fingerprint,
          action: "generate",
        },
        true,
      );
      p.run = r.run;
      p.status = "正在生成…";
      p.answer = "";
      render();
      return pollOnce("result", p);
    }
    if (act === "read") {
      p.recognized = await rpc("assistant.recognize", { company, canteen, photo: p.photo }, true);
      p.photo = "";
      render();
      return;
    }
    if (act === "inspect") {
      if (!q("#mw-consent").checked) fail("请确认本次图片分析的授权。");
      const out = await rpc(
        "assistant.inspect_photo",
        { company, canteen, photo: p.photo, consent: p.consent },
        true,
      );
      p.task = out.task;
      p.photo = "";
      p.status = "正在排队…";
      changed(false);
      render();
      return pollOnce("check", p);
    }
    if (act === "check" || act === "result") return pollOnce(act, p);
  }
  async function file(t) {
    const { panel: p } = get();
    if (!t.files?.[0]) return;
    stop();
    p.photo = await ui.compress(t.files[0]);
    p.checks = [];
    p.task = null;
    p.recognized = null;
    changed(true);
    render();
  }
  return { view, stop, switchMode, click, file };
};
