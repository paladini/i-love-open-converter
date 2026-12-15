(() => {
  const PAGE_WINDOW = 12;
  const MAX_VISUAL_PAGES = 1000;

  const copy = {
    "pt-BR": {
      loading: "Carregando miniaturas…",
      selectAll: "Selecionar todas",
      clearSelection: "Limpar seleção",
      selectedCount: "{count} de {total} páginas selecionadas",
      rotateLeft: "Girar página {page} 90° à esquerda",
      rotateRight: "Girar página {page} 90° à direita",
      pageLabel: "Pág. {page}",
      rotatedCount: "{count} página(s) girada(s)",
      selectionLabel: "Seleção de páginas do PDF",
      tooManyPagesSelect: "A lista visual exibe até {limit} páginas. Use intervalos manuais ou um PDF menor.",
      tooManyPagesRotate: "A lista visual exibe até {limit} páginas. Para girar o documento inteiro, escolha uma rotação geral; para girar páginas individualmente, use um PDF menor.",
    },
    en: {
      loading: "Loading thumbnails…",
      selectAll: "Select all",
      clearSelection: "Clear selection",
      selectedCount: "{count} of {total} pages selected",
      rotateLeft: "Rotate page {page} 90° left",
      rotateRight: "Rotate page {page} 90° right",
      pageLabel: "Page {page}",
      rotatedCount: "{count} page(s) rotated",
      selectionLabel: "PDF page selection",
      tooManyPagesSelect: "The visual page list supports up to {limit} pages. Use manual ranges or a smaller PDF.",
      tooManyPagesRotate: "The visual page list supports up to {limit} pages. Use whole-document rotation or a smaller PDF.",
    },
  };

  function formatRanges(pages) {
    const sorted = Array.from(pages).sort((a, b) => a - b);
    if (!sorted.length) return "";
    const parts = [];
    let start = sorted[0];
    let prev = sorted[0];
    for (let i = 1; i < sorted.length; i++) {
      if (sorted[i] === prev + 1) {
        prev = sorted[i];
      } else {
        parts.push(start === prev ? `${start}` : `${start}-${prev}`);
        start = prev = sorted[i];
      }
    }
    parts.push(start === prev ? `${start}` : `${start}-${prev}`);
    return parts.join(",");
  }

  function parseRanges(text, maxPage) {
    const set = new Set();
    if (!text || !text.trim()) return set;
    for (const raw of text.split(",")) {
      const m = raw.trim().match(/^(\d+)(?:\s*-\s*(\d+))?$/);
      if (!m) return null;
      const a = Number(m[1]);
      const b = Number(m[2] || m[1]);
      if (a < 1 || b < a || b > maxPage) return null;
      for (let p = a; p <= b; p++) set.add(p);
    }
    return set;
  }

  window.createPdfThumbnailGrid = function createPdfThumbnailGrid({
    container,
    file,
    mode, // "select" | "rotate"
    initialRanges = "",
    lang = "pt-BR",
    getPassword,
    onPasswordError,
    onRangesChange,
    onRotationsChange,
  }) {
    let currentLang = lang === "en" ? "en" : "pt-BR";
    let destroyed = false;
    let totalPages = 0;
    let selected = new Set();
    let rotations = new Map();
    let lastClicked = null;
    let visualPageLimitExceeded = false;
    const loadedWindows = new Set();
    const pendingWindows = new Set();
    const cardMap = new Map();
    let observer = null;

    const t = (key) => copy[currentLang][key] || copy["pt-BR"][key] || key;
    const pageLimitMessage = () => t(
      mode === "rotate" ? "tooManyPagesRotate" : "tooManyPagesSelect",
    ).replace("{limit}", String(MAX_VISUAL_PAGES));
    async function notifyPasswordError(response) {
      if (!onPasswordError || destroyed) return;
      try {
        const payload = await response.json();
        const code = payload.error?.code;
        if (!destroyed && ["pdf_password_required", "pdf_password_invalid"].includes(code)) {
          onPasswordError(code, payload.error?.file_index);
        }
      } catch {
        // Keep the visual fallback available when the response has no JSON body.
      }
    }
    function appendPassword(body) {
      const password = typeof getPassword === "function" ? getPassword() || "" : "";
      body.append("password", password);
    }

    container.replaceChildren();
    container.hidden = false;

    const toolbar = document.createElement("div");
    toolbar.className = "pdf-thumb-toolbar";

    const status = document.createElement("span");
    status.className = "pdf-thumb-status";
    status.textContent = t("loading");
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");

    const actions = document.createElement("div");
    actions.className = "pdf-thumb-actions";

    const selectAllBtn = document.createElement("button");
    selectAllBtn.type = "button";
    selectAllBtn.id = "pdf-thumb-select-all";
    selectAllBtn.className = "crop-aspect-btn";
    selectAllBtn.textContent = t("selectAll");

    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.id = "pdf-thumb-clear-selection";
    clearBtn.className = "crop-aspect-btn";
    clearBtn.textContent = t("clearSelection");

    if (mode === "select") {
      actions.append(selectAllBtn, clearBtn);
    }
    toolbar.append(status, actions);

    const grid = document.createElement("div");
    grid.className = "pdf-thumb-grid";
    grid.setAttribute("role", mode === "select" ? "group" : "list");
    if (mode === "select") grid.setAttribute("aria-label", t("selectionLabel"));
    container.append(toolbar, grid);

    function updateStatus() {
      if (visualPageLimitExceeded) {
        status.textContent = pageLimitMessage();
        return;
      }
      if (!totalPages) {
        status.textContent = t("loading");
        return;
      }
      if (mode === "select") {
        status.textContent = t("selectedCount")
          .replace("{count}", String(selected.size))
          .replace("{total}", String(totalPages));
      } else {
        const rotated = Array.from(rotations.values()).filter((deg) => deg !== 0).length;
        status.textContent = t("rotatedCount").replace("{count}", String(rotated));
      }
    }

    function updateCardState(pageNum) {
      const entry = cardMap.get(pageNum);
      if (!entry) return;
      const { card, imgWrap, degBadge } = entry;
      if (mode === "select") {
        const isSelected = selected.has(pageNum);
        card.classList.toggle("is-selected", isSelected);
        card.setAttribute("aria-pressed", String(isSelected));
      } else {
        const deg = rotations.get(pageNum) || 0;
        imgWrap.style.transform = deg ? `rotate(${deg}deg)` : "";
        degBadge.textContent = deg ? `${deg}°` : "";
        degBadge.hidden = !deg;
      }
    }

    function emitRanges() {
      updateStatus();
      if (onRangesChange) onRangesChange(formatRanges(selected));
    }

    function emitRotations() {
      updateStatus();
      if (!onRotationsChange) return;
      const out = {};
      for (const [p, deg] of rotations.entries()) {
        if (deg && deg !== 0) out[String(p)] = deg;
      }
      onRotationsChange(out);
    }

    selectAllBtn.addEventListener("click", () => {
      for (let p = 1; p <= totalPages; p++) selected.add(p);
      cardMap.forEach((_, p) => updateCardState(p));
      emitRanges();
    });

    clearBtn.addEventListener("click", () => {
      selected.clear();
      cardMap.forEach((_, p) => updateCardState(p));
      emitRanges();
    });

    async function fetchWindow(startPage) {
      const windowStart = Math.floor((startPage - 1) / PAGE_WINDOW) * PAGE_WINDOW + 1;
      if (loadedWindows.has(windowStart) || pendingWindows.has(windowStart) || destroyed) return;
      pendingWindows.add(windowStart);
      try {
        const body = new FormData();
        body.append("files", file, file.name);
        body.append("start", String(windowStart));
        body.append("count", String(PAGE_WINDOW));
        appendPassword(body);
        const res = await fetch("/api/pdf/thumbnails", { method: "POST", body });
        if (!res.ok) {
          await notifyPasswordError(res);
          return;
        }
        if (destroyed) return;
        const data = await res.json();
        if (destroyed) return;
        loadedWindows.add(windowStart);
        for (const item of data.thumbnails || []) {
          const entry = cardMap.get(item.page);
          if (entry) {
            entry.img.src = item.src;
            entry.img.classList.add("is-loaded");
          }
        }
      } catch {
        // Ignore transient thumbnail errors; numeric fallback remains usable.
      } finally {
        pendingWindows.delete(windowStart);
      }
    }

    function buildCards(count, firstThumbnails) {
      totalPages = count;
      if (totalPages > MAX_VISUAL_PAGES) {
        visualPageLimitExceeded = true;
        status.textContent = pageLimitMessage();
        actions.hidden = true;
        grid.hidden = true;
        return;
      }
      if (mode === "select") {
        const parsed = parseRanges(initialRanges, totalPages);
        if (parsed && parsed.size) {
          selected = parsed;
        } else {
          for (let p = 1; p <= totalPages; p++) selected.add(p);
        }
      }

      const preloaded = new Map((firstThumbnails || []).map((tItem) => [tItem.page, tItem.src]));
      if (preloaded.size) loadedWindows.add(1);

      if (typeof IntersectionObserver !== "undefined") {
        observer = new IntersectionObserver(
          (entries) => {
            for (const entry of entries) {
              if (!entry.isIntersecting) continue;
              const pageNum = Number(entry.target.dataset.page);
              void fetchWindow(pageNum);
            }
          },
          { root: grid, rootMargin: "200px" },
        );
      }

      for (let p = 1; p <= totalPages; p++) {
        const card = document.createElement(mode === "select" ? "button" : "div");
        if (mode === "select") card.type = "button";
        card.className = "pdf-thumb-card";
        card.dataset.page = String(p);
        if (mode === "select") {
          card.setAttribute("aria-label", t("pageLabel").replace("{page}", String(p)));
        } else {
          card.setAttribute("role", "listitem");
        }

        const stage = document.createElement("div");
        stage.className = "pdf-thumb-stage";

        const imgWrap = document.createElement("div");
        imgWrap.className = "pdf-thumb-img-wrap";

        const img = document.createElement("img");
        img.alt = t("pageLabel").replace("{page}", String(p));
        img.decoding = "async";
        img.draggable = false;
        if (preloaded.has(p)) {
          img.src = preloaded.get(p);
          img.classList.add("is-loaded");
        }
        imgWrap.append(img);
        stage.append(imgWrap);

        const degBadge = document.createElement("span");
        degBadge.className = "pdf-thumb-deg";
        degBadge.hidden = true;
        stage.append(degBadge);

        const footer = document.createElement("div");
        footer.className = "pdf-thumb-footer";
        const label = document.createElement("span");
        label.className = "pdf-thumb-num";
        label.textContent = String(p);
        footer.append(label);

        if (mode === "rotate") {
          const rotGroup = document.createElement("div");
          rotGroup.className = "pdf-thumb-rot";
          for (const [symbol, delta, key] of [
            ["↺", 270, "rotateLeft"],
            ["↻", 90, "rotateRight"],
          ]) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.textContent = symbol;
            btn.setAttribute("aria-label", t(key).replace("{page}", String(p)));
            btn.addEventListener("click", () => {
              const next = ((rotations.get(p) || 0) + delta) % 360;
              if (next === 0) rotations.delete(p);
              else rotations.set(p, next);
              updateCardState(p);
              emitRotations();
            });
            rotGroup.append(btn);
          }
          footer.append(rotGroup);
        } else {
          card.addEventListener("click", (event) => {
            if (event.shiftKey && lastClicked !== null) {
              const lo = Math.min(lastClicked, p);
              const hi = Math.max(lastClicked, p);
              for (let k = lo; k <= hi; k++) selected.add(k);
            } else if (selected.has(p)) {
              selected.delete(p);
            } else {
              selected.add(p);
            }
            lastClicked = p;
            cardMap.forEach((_, pageNum) => updateCardState(pageNum));
            emitRanges();
          });
        }

        card.append(stage, footer);
        grid.append(card);
        cardMap.set(p, { card, img, imgWrap, degBadge });
        updateCardState(p);
        if (observer && p > PAGE_WINDOW) observer.observe(card);
      }

      updateStatus();
      if (mode === "select" && onRangesChange && !initialRanges) {
        onRangesChange(formatRanges(selected));
      }
    }

    (async () => {
      try {
        const body = new FormData();
        body.append("files", file, file.name);
        body.append("start", "1");
        body.append("count", String(PAGE_WINDOW));
        appendPassword(body);
        const res = await fetch("/api/pdf/thumbnails", { method: "POST", body });
        if (!res.ok) {
          await notifyPasswordError(res);
          if (!destroyed) container.hidden = true;
          return;
        }
        if (destroyed) {
          container.hidden = true;
          return;
        }
        const data = await res.json();
        if (destroyed) return;
        buildCards(data.page_count || 0, data.thumbnails || []);
      } catch {
        if (!destroyed) container.hidden = true;
      }
    })();

    return {
      syncFromRanges(text) {
        if (mode !== "select" || !totalPages) return;
        const parsed = parseRanges(text, totalPages);
        if (!parsed) return;
        selected = parsed;
        cardMap.forEach((_, p) => updateCardState(p));
        updateStatus();
      },
      setLanguage(nextLang) {
        currentLang = nextLang === "en" ? "en" : "pt-BR";
        selectAllBtn.textContent = t("selectAll");
        clearBtn.textContent = t("clearSelection");
        if (mode === "select") grid.setAttribute("aria-label", t("selectionLabel"));
        if (visualPageLimitExceeded) {
          status.textContent = pageLimitMessage();
        } else {
          updateStatus();
        }
        cardMap.forEach((entry, page) => {
          const label = t("pageLabel").replace("{page}", String(page));
          entry.img.alt = label;
          if (mode === "select") entry.card.setAttribute("aria-label", label);
        });
      },
      getRotations() {
        const out = {};
        for (const [p, deg] of rotations.entries()) {
          if (deg && deg !== 0) out[String(p)] = deg;
        }
        return out;
      },
      focusSelectAll() {
        if (visualPageLimitExceeded) return false;
        selectAllBtn.focus();
        return true;
      },
      destroy() {
        destroyed = true;
        if (observer) observer.disconnect();
        container.replaceChildren();
        container.hidden = true;
      },
    };
  };
})();
