(() => {
  const DB_NAME = "ilovepdf-handoff";
  const STORE_NAME = "files";
  const RECORD_KEY = "pending";
  const MAX_AGE_MS = 5 * 60 * 1000;

  const PDF_SUGGESTIONS = [
    { tool: "pdf.compress", href: "/?tool=pdf.compress", pt: "Comprimir PDF", en: "Compress PDF" },
    { tool: "pdf.rotate", href: "/?tool=pdf.rotate", pt: "Girar PDF", en: "Rotate PDF" },
    { tool: "pdf.split", href: "/?tool=pdf.split", pt: "Dividir PDF", en: "Split PDF" },
    { tool: "pdf.watermark", href: "/tools/pdf-watermark", pt: "Marca d'água", en: "Watermark" },
    { tool: "pdf.protect", href: "/tools/pdf-protect", pt: "Proteger PDF", en: "Protect PDF" },
  ];

  const IMAGE_SUGGESTIONS = [
    { tool: "image.resize", href: "/?tool=image.resize", pt: "Redimensionar", en: "Resize" },
    { tool: "image.crop", href: "/?tool=image.crop", pt: "Recortar", en: "Crop" },
    { tool: "image.compress", href: "/?tool=image.compress", pt: "Comprimir", en: "Compress" },
    { tool: "image.watermark", href: "/?tool=image.watermark", pt: "Marca d'água", en: "Watermark" },
    { tool: "image.to_pdf", href: "/?tool=image.to_pdf", pt: "JPG para PDF", en: "Images to PDF" },
  ];

  const HEADINGS = {
    "pt-BR": "Continuar com outra ferramenta",
    en: "Continue with another tool",
  };

  function openDb() {
    return new Promise((resolve, reject) => {
      if (typeof indexedDB === "undefined") {
        reject(new Error("indexedDB unavailable"));
        return;
      }
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE_NAME)) db.createObjectStore(STORE_NAME);
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  async function saveHandoff(file) {
    const db = await openDb();
    try {
      await new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_NAME, "readwrite");
        tx.objectStore(STORE_NAME).put(
          { file, name: file.name, type: file.type, createdAt: Date.now() },
          RECORD_KEY,
        );
        tx.oncomplete = resolve;
        tx.onerror = () => reject(tx.error);
      });
    } finally {
      db.close();
    }
  }

  async function consumeHandoff() {
    try {
      const db = await openDb();
      try {
        const record = await new Promise((resolve, reject) => {
          const tx = db.transaction(STORE_NAME, "readwrite");
          const store = tx.objectStore(STORE_NAME);
          const getReq = store.get(RECORD_KEY);
          getReq.onsuccess = () => {
            store.delete(RECORD_KEY);
            resolve(getReq.result || null);
          };
          getReq.onerror = () => reject(getReq.error);
        });
        if (!record || !record.file || Date.now() - (record.createdAt || 0) > MAX_AGE_MS) {
          return null;
        }
        return record.file instanceof File
          ? record.file
          : new File([record.file], record.name || "document", { type: record.type || "" });
      } finally {
        db.close();
      }
    } catch {
      return null;
    }
  }

  async function clearHandoff() {
    try {
      const db = await openDb();
      try {
        await new Promise((resolve) => {
          const tx = db.transaction(STORE_NAME, "readwrite");
          tx.objectStore(STORE_NAME).delete(RECORD_KEY);
          tx.oncomplete = resolve;
          tx.onerror = resolve;
        });
      } finally {
        db.close();
      }
    } catch {
      // Ignore unavailable IndexedDB
    }
  }

  function suggestNextTools(filename, currentTool) {
    const ext = (filename || "").split(".").pop()?.toLowerCase() || "";
    const pool = ext === "pdf"
      ? PDF_SUGGESTIONS
      : ["png", "jpg", "jpeg", "webp", "gif", "bmp"].includes(ext)
        ? IMAGE_SUGGESTIONS
        : [];
    return pool.filter((item) => item.tool !== currentTool).slice(0, 4);
  }

  function renderNextTools({
    container,
    downloadUrl,
    filename,
    currentTool,
    lang = "pt-BR",
    onSelectHomeTool,
  }) {
    if (!container) return;
    container.replaceChildren();
    const suggestions = suggestNextTools(filename, currentTool);
    if (!suggestions.length || !downloadUrl) {
      container.hidden = true;
      return;
    }

    const currentLang = lang === "en" ? "en" : "pt-BR";
    const heading = document.createElement("span");
    heading.className = "next-tools-title";
    heading.textContent = HEADINGS[currentLang];

    const list = document.createElement("div");
    list.className = "next-tools-list";

    for (const item of suggestions) {
      const link = document.createElement("a");
      link.className = "next-tool-pill";
      link.href = item.href;
      link.dataset.nextTool = item.tool;
      link.textContent = currentLang === "en" ? item.en : item.pt;
      link.addEventListener("click", async (event) => {
        event.preventDefault();
        link.setAttribute("aria-busy", "true");
        try {
          const res = await fetch(downloadUrl);
          if (!res.ok) throw new Error("fetch failed");
          const blob = await res.blob();
          const file = new File([blob], filename || "output", { type: blob.type || "" });
          if (onSelectHomeTool && item.href.startsWith("/?tool=")) {
            onSelectHomeTool(item.tool, file);
            return;
          }
          await saveHandoff(file);
        } catch {
          // Graceful fallback: still navigate to the target tool
          await clearHandoff();
        }
        window.location.assign(item.href);
      });
      list.append(link);
    }

    container.append(heading, list);
    container.hidden = false;
  }

  function populateFileInput(input, file) {
    if (!input || !file || typeof DataTransfer === "undefined") return false;
    const transfer = new DataTransfer();
    transfer.items.add(file);
    input.files = transfer.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  window.ToolChaining = {
    suggestNextTools,
    renderNextTools,
    saveHandoff,
    consumeHandoff,
    clearHandoff,
    populateFileInput,
  };
})();
