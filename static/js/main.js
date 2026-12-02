/* Shared risk-band colours. Must live here (loaded synchronously) because
   page-level inline scripts for charts/maps call it immediately; app.js is deferred. */
window.CLRI = window.CLRI || {};
window.CLRI.bands = ["Low", "Medium", "High", "Critical"];
window.CLRI.band = function (name) {
  var v = "";
  try { v = getComputedStyle(document.documentElement).getPropertyValue("--band-" + String(name).toLowerCase()).trim(); } catch (e) {}
  return v || { Low: "#4C8B6B", Medium: "#E3A63D", High: "#B24A3C", Critical: "#8C3627" }[name];
};

(function () {
  var root = document.documentElement;
  var saved = localStorage.getItem("clri-theme");
  if (saved) root.setAttribute("data-theme", saved);

  document.addEventListener("DOMContentLoaded", function () {
    var toggle = document.getElementById("theme-toggle");
    if (toggle) {
      toggle.addEventListener("click", function () {
        var current = root.getAttribute("data-theme") === "dark" ? "dark" : "light";
        var next = current === "dark" ? "light" : "dark";
        root.setAttribute("data-theme", next);
        localStorage.setItem("clri-theme", next);
      });
    }

    // Promote server-rendered flash messages into auto-dismissing toasts,
    // so a successful action (complaint submitted, record saved, status
    // updated) reads as a toast instead of a banner that lingers.
    var flashStack = document.getElementById("flash-stack");
    if (flashStack) {
      Array.prototype.forEach.call(flashStack.querySelectorAll(".flash-note"), function (node) {
        var isSuccess = node.classList.contains("success");
        window.showToast(node.textContent.trim(), isSuccess ? "success" : "error");
      });
      flashStack.remove();
    }
  });

  window.showToast = function (message, type) {
    var stack = document.getElementById("toast-stack");
    if (!stack) return;
    var toast = document.createElement("div");
    toast.className = "toast" + (type ? " " + type : "");
    toast.innerHTML =
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
      (type === "error"
        ? '<path d="M12 9v4M12 17h.01"/><circle cx="12" cy="12" r="10"/>'
        : '<path d="M20 6 9 17l-5-5"/>') +
      "</svg><span></span>";
    toast.querySelector("span").textContent = message;
    stack.appendChild(toast);
    setTimeout(function () {
      toast.style.transition = "opacity 0.3s ease";
      toast.style.opacity = "0";
      setTimeout(function () { toast.remove(); }, 320);
    }, 5000);
  };
})();
