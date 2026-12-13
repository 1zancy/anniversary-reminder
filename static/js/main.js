(() => {
  "use strict";

  /* 顶部消息面板 */
  const toggle = document.getElementById("message-toggle");
  const panel = document.getElementById("message-panel");

  if (toggle && panel) {
    const setOpen = (open) => {
      panel.hidden = !open;
      toggle.setAttribute("aria-expanded", String(open));
    };

    toggle.addEventListener("click", (event) => {
      event.stopPropagation();
      setOpen(panel.hidden);
    });

    document.addEventListener("click", (event) => {
      if (!panel.hidden && !panel.contains(event.target) && !toggle.contains(event.target)) {
        setOpen(false);
      }
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !panel.hidden) {
        setOpen(false);
        toggle.focus();
      }
    });
  }

  /* 删除等敏感操作二次确认 */
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm(form.dataset.confirm || "确定要执行此操作吗？")) {
        event.preventDefault();
      }
    });
  });

  /* 可选：首页当日提醒使用浏览器 Notification API，失败时静默降级 */
  const notifyData = document.getElementById("notify-data");
  if (!notifyData || notifyData.dataset.enabled !== "1") {
    return;
  }
  if (!("Notification" in window)) {
    return;
  }

  const storageKey = `anniversary-notified-${notifyData.dataset.today || "today"}`;
  let alreadyNotified = false;
  try {
    alreadyNotified = window.localStorage.getItem(storageKey) === "1";
  } catch (_error) {
    alreadyNotified = false;
  }
  if (alreadyNotified) {
    return;
  }

  const markNotified = () => {
    try {
      window.localStorage.setItem(storageKey, "1");
    } catch (_error) {
      /* 隐私模式等场景下无法写入，也不影响页面 */
    }
  };

  const showNotification = () => {
    try {
      new Notification(notifyData.dataset.title || "拾光纪念日", {
        body: notifyData.dataset.body || "今天有值得记住的事。",
        tag: storageKey,
      });
      markNotified();
    } catch (_error) {
      /* 浏览器限制通知时保持静默 */
    }
  };

  try {
    if (Notification.permission === "granted") {
      showNotification();
    } else if (Notification.permission === "default") {
      Notification.requestPermission()
        .then((permission) => {
          if (permission === "granted") {
            showNotification();
          } else {
            markNotified();
          }
        })
        .catch(() => {
          /* 授权失败不打扰用户 */
        });
    }
  } catch (_error) {
    /* 不支持或权限异常时静默降级 */
  }
})();
