(() => {
  const main = document.querySelector("main");
  if (!main || document.querySelector("#worker-status-banner")) return;

  const banner = document.createElement("p");
  banner.id = "worker-status-banner";
  banner.className = "worker-status-banner";
  banner.setAttribute("role", "status");
  banner.setAttribute("aria-live", "polite");
  banner.hidden = true;
  main.prepend(banner);

  function getLanguage() {
    const selectedLanguage = document.querySelector("#language")?.value;
    if (selectedLanguage === "pt-BR") return "pt-BR";
    return document.documentElement.lang === "pt-BR" ? "pt-BR" : "en";
  }

  function updateBanner(available) {
    if (available) {
      banner.hidden = true;
      banner.textContent = "";
      return;
    }

    banner.textContent = getLanguage() === "pt-BR"
      ? "As conversões estão pausadas: o worker está indisponível. Os jobs que aguardam na fila são mantidos neste servidor e começam quando o worker voltar."
      : "Conversions are paused: the worker is unavailable. Jobs waiting in the queue are kept on this server and will start when it returns.";
    banner.hidden = false;
  }

  let lastAvailability = null;
  let requestPending = false;

  async function checkAvailability() {
    if (document.hidden || requestPending) return;
    requestPending = true;
    try {
      const response = await fetch("/api/worker-status", {
        cache: "no-store",
        credentials: "same-origin",
      });
      if (!response.ok) return;
      const status = await response.json();
      if (typeof status.available !== "boolean") return;
      lastAvailability = status.available;
      updateBanner(lastAvailability);
    } catch {
      // A failed status request does not prove that the worker is unavailable.
    } finally {
      requestPending = false;
    }
  }

  const refreshLanguage = () => {
    if (lastAvailability === false) updateBanner(false);
  };
  document.querySelector("#language")?.addEventListener("change", refreshLanguage);
  new MutationObserver(refreshLanguage).observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["lang"],
  });

  void checkAvailability();
  window.setInterval(() => void checkAvailability(), 5000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) void checkAvailability();
  });
})();
