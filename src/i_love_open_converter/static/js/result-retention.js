export function showRetention(container, link, job, onDeleted) {
  container.querySelector(".result-retention")?.remove();
  delete link.dataset.revoked;
  const expires = new Date(job?.expires_at);
  if (!job?.expires_at || !Number.isFinite(expires.getTime())) return;
  const url = new URL(link.href, location.href);
  if (url.origin !== location.origin || !/^\/api\/jobs\/[a-f0-9-]{36}\/download$/.test(url.pathname)) return;
  const pt = document.documentElement.lang === "pt-BR";
  const format = new Intl.DateTimeFormat(pt ? "pt-BR" : "en", {
    dateStyle: "medium", timeStyle: "short",
  });
  const row = document.createElement("div");
  row.className = "result-retention";
  const message = document.createElement("span");
  message.setAttribute("role", "status");
  message.textContent = (pt ? "Disponível até " : "Available until ") + format.format(expires);
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = pt ? "Excluir agora" : "Delete now";
  row.append(message, button);
  container.append(row);

  button.addEventListener("click", async () => {
    if (!confirm(pt ? "Excluir o resultado do servidor? Esta ação é permanente." :
      "Delete this result from the server? This cannot be undone.")) return;
    button.disabled = true;
    try {
      const response = await fetch(url.pathname.slice(0, -"/download".length), {
        method: "DELETE", headers: { "X-Delete-Result": "1" },
        credentials: "same-origin", redirect: "error",
      });
      if (!response.ok) throw new Error();
      if (link.href !== url.href) return;
      onDeleted?.();
      if (!row.isConnected) {
        container.querySelector(".result-retention")?.replaceWith(row);
      }
      link.dataset.revoked = "true";
      link.removeAttribute("href");
      const report = document.querySelector("#report-download");
      if (report) report.hidden = true;
      const nextTools = container.querySelector("#next-tools-bar");
      if (nextTools) {
        nextTools.replaceChildren();
        nextTools.hidden = true;
      }
      button.remove();
      message.textContent = response.status === 202
        ? (pt ? "Acesso revogado. Exclusão pendente." : "Access revoked. Cleanup pending.")
        : (pt ? "Resultado excluído do servidor." : "Result deleted from the server.");
    } catch {
      button.disabled = false;
      message.textContent = pt ? "Não foi possível excluir. Verifique a sessão e o prazo."
        : "Could not delete. Check your session and expiry time.";
    }
  });
}
