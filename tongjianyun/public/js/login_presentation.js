(() => {
  const panel = document.querySelector(".tjy-login__forms");
  if (!panel) return;

  // A portal user cannot resume the previous operator's Desk page.
  function portalLanding() {
    const handlers = window.login?.login_handlers;
    if (!handlers?.[200]) return;
    const success = handlers[200];
    handlers[200] = function (data, ...args) {
      if (data?.message === "No App" && /^\/?(?:family_center|meal-supplier)\/?$/.test(data.home_page)) {
        const deskPage = value => {
          if (!value) return false;
          try {
            const target = new URL(value, window.location.origin);
            return target.origin === window.location.origin && /^\/(?:desk|app|apps|suite)(?:\/|$)/.test(target.pathname);
          } catch { return false; }
        };
        try {
          if (deskPage(localStorage.getItem("last_visited"))) localStorage.removeItem("last_visited");
        } catch { /* Storage may be unavailable in private browsing. */ }
        const current = new URL(window.location.href);
        if (deskPage(current.searchParams.get("redirect-to"))) {
          current.searchParams.delete("redirect-to");
          window.history.replaceState(window.history.state, "", current);
        }
        if (deskPage(data.redirect_to)) data = { ...data, redirect_to: data.home_page };
      }
      return success.call(this, data, ...args);
    };
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", portalLanding, { once: true });
  else portalLanding();

  function rememberAccount(form, submit) {
    const field = form.querySelector("#login_email");
    if (!field || !submit) return;
    field.placeholder = panel.dataset.identifier;
    const key = "tjy.remembered-account";
    const label = document.createElement("label");
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.id = "tjy-remember";
    label.className = "tjy-remember";
    const chinese = panel.dataset.identifier.startsWith("请输入");
    label.append(checkbox, chinese ? "记住账号" : "Remember account");
    try {
      const saved = localStorage.getItem(key);
      if (saved && !field.value) field.value = saved;
      checkbox.checked = Boolean(saved && saved === field.value);
    } catch {
      return;
    }
    submit.before(label);
    const update = () => {
      try {
        if (checkbox.checked && field.value.trim()) localStorage.setItem(key, field.value.trim());
        else localStorage.removeItem(key);
      } catch {
        checkbox.checked = false;
      }
    };
    checkbox.addEventListener("change", update);
    form.addEventListener("submit", update, true);
    const forgot = panel.querySelector(".form-forgot");
    if (forgot && chinese) {
      const hint = document.createElement("small");
      hint.textContent = "未填写邮箱的用户，请联系本园管理员获取一次性设置链接。";
      forgot.append(hint);
    }
  }

  for (const form of panel.querySelectorAll(".form-login")) {
    const card = form.closest(".login-content");
    const oldHeading = card.querySelector(".page-card-head h4");
    if (oldHeading) {
      const heading = document.createElement("h1");
      heading.textContent = panel.dataset.heading;
      oldHeading.replaceWith(heading);
    }
    const password = form.querySelector("input[autocomplete='current-password']");
    if (password) password.placeholder = panel.dataset.password;
    const submit = form.querySelector("button[type='submit']");
    if (submit) submit.textContent = panel.dataset.submit;

    rememberAccount(form, submit);

    // Frappe still handles the click and owns the actual password input.
    const eye = form.querySelector("svg.toggle-password");
    if (!eye || !password) continue;
    const updateEyeLabel = () => {
      eye.setAttribute("aria-label", password.type === "password" ? panel.dataset.show : panel.dataset.hide);
    };
    eye.setAttribute("tabindex", "0");
    eye.setAttribute("role", "button");
    updateEyeLabel();
    eye.addEventListener("click", () => queueMicrotask(updateEyeLabel));
    eye.addEventListener("keydown", (event) => {
      if (event.key === " " || event.key === "Enter") {
        event.preventDefault();
        eye.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      }
    });
  }
})();
