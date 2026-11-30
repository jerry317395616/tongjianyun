(() => {
  const panel = document.querySelector(".tjy-login__forms");
  if (!panel) return;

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
