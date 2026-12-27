(() => {
  "use strict";
  async function request(method, args) {
    const response = await fetch("/api/method/tongjianyun.portal_flow." + method, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Frappe-CSRF-Token": window.frappe?.csrf_token || window.csrf_token || "",
      },
      body: JSON.stringify(args),
    });
    const data = await response.json();
    if (!response.ok || !data.message) throw new Error("unavailable");
    return data.message;
  }

  document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-tjy-flow]");
    if (!button || document.querySelector(".tjy-flow-dialog")) return;
    event.preventDefault();
    const dialog = document.createElement("dialog");
    dialog.className = "tjy-flow-dialog";
    dialog.setAttribute("aria-labelledby", "tjy-flow-title");
    dialog.innerHTML = `<header><h2 id="tjy-flow-title">智能解读</h2>
      <form method="dialog"><button aria-label="关闭">×</button></form></header>
      <div class="tjy-flow-summary"></div>
      <p role="status">正在核对可见数据…</p>
      <footer><button type="button" disabled>生成解读</button></footer>`;
    document.body.append(dialog);
    dialog.addEventListener("close", () => { dialog.remove(); button.focus(); }, {once:true});
    dialog.showModal();
    const status = dialog.querySelector("p");
    const action = dialog.querySelector("footer button");
    const summary = dialog.querySelector(".tjy-flow-summary");
    try {
      const data = await request("preview", {key: button.dataset.tjyFlow, day: button.dataset.day || ""});
      if (!dialog.open) return;
      dialog.querySelector("h2").textContent = data.title;
      for (const [name, value] of Object.entries({查看日期: data.date, ...data.facts})) {
        const row = document.createElement("div");
        const count = document.createElement("strong");
        count.textContent = value;
        row.append(name, count);
        summary.append(row);
      }
      status.textContent = "点击生成后，Flow 会将以上汇总和标题发送给 DeepSeek 解读。请以原始记录为准。";
      action.disabled = false;
      action.onclick = async () => {
        action.disabled = true;
        status.textContent = "Flow 正在解读…";
        try {
          const {run} = await request("generate", {token: data.token});
          for (let i = 0; i < 48 && dialog.open; i++) {
            await new Promise(resolve => setTimeout(resolve, 1800));
            if (!dialog.open) return;
            const reply = await request("result", {run});
            if (reply.status === "Running") continue;
            if (reply.status !== "Completed") break;
            status.textContent = reply.text + "\n\n内容由 AI 生成，仅供参考。";
            action.textContent = "完成";
            action.onclick = () => dialog.close();
            action.disabled = false;
            return;
          }
        } catch {
          // Keep raw server errors out of the portal.
        }
        status.textContent = "未能生成解读，请重新打开核对数据或稍后再试。";
        action.textContent = "重新核对";
        action.disabled = false;
        action.onclick = () => {
          dialog.addEventListener("close", () => button.click(), {once:true});
          dialog.close();
        };
      };
    } catch {
      action.hidden = true;
      status.textContent = "暂时无法读取汇总，请核对登录身份和授权，或联系管理员检查 Flow 配置。";
    }
  });
})();
