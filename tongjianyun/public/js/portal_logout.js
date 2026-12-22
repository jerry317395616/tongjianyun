// Website account pages and the family portal use the same supported sign-out action.
(() => {
  let pending = false;
  document.addEventListener("click", async (event) => {
    const link = event.target.closest('a[href="/logout"]');
    if (!link || event.defaultPrevented) return;
    event.preventDefault();
    if (pending) return;
    pending = true;
    const label = link.textContent;
    link.setAttribute("aria-busy", "true");
    link.textContent = "正在退出…";
    try {
      const response = await fetch("/api/method/logout", {
        method: "POST", credentials: "same-origin",
        headers: {"X-Frappe-CSRF-Token": window.frappe?.csrf_token || window.csrf_token || ""},
      });
      if (!response.ok) throw new Error("Logout failed");
      window.location.replace("/login");
    } catch {
      pending = false;
      link.removeAttribute("aria-busy");
      link.textContent = label;
      window.alert("退出失败，当前账号可能仍在线，请检查网络后重试。");
    }
  }, true);
})();
