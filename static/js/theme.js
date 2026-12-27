// The template applies the saved theme before the first paint.
(() => {
  const root = document.documentElement;
  const buttons = document.querySelectorAll('[data-toggle="dark-mode"]');

  function apply(dark) {
    root.dataset.theme = dark ? "dark" : "light";
    for (const button of buttons) {
      button.setAttribute("aria-pressed", String(dark));
      button.title = dark ? "Switch to light mode" : "Switch to dark mode";
    }
  }

  for (const button of buttons) {
    button.addEventListener("click", () => {
      const dark = root.dataset.theme !== "dark";
      apply(dark);
      const secure = location.protocol === "https:" ? "; Secure" : "";
      // Keep the domain and path of preferences set by previous releases.
      document.cookie = `dark-mode=${dark}; Domain=${location.hostname}; Path=/; Max-Age=2592000; SameSite=Lax${secure}`;
    });
  }

  apply(root.dataset.theme === "dark");
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) apply(document.cookie.split(/;\s*/).includes("dark-mode=true"));
  });
})();
