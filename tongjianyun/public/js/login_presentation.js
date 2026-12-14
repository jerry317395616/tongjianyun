(() => {
  const panel = document.querySelector(".tjy-login__forms");
  if (!panel) return;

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
