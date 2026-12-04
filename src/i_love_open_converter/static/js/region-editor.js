(() => {
  function clamp01(v) {
    return Math.min(1, Math.max(0, v));
  }

  function mapPointerToNormalized(clientX, clientY, rect) {
    if (!rect || !rect.width || !rect.height) return { x: 0, y: 0 };
    return {
      x: clamp01((clientX - rect.left) / rect.width),
      y: clamp01((clientY - rect.top) / rect.height),
    };
  }

  function normalizeBox(a, b) {
    const x = Math.min(a.x, b.x);
    const y = Math.min(a.y, b.y);
    const width = Math.abs(b.x - a.x);
    const height = Math.abs(b.y - a.y);
    return { x, y, width, height };
  }

  window.createRegionEditor = function createRegionEditor({
    canvas,
    maxRegions = 20,
    minSidePx = 4,
    strokeColor = "#2457ff",
    fillColor = "rgba(36, 87, 255, .28)",
    onChange,
    onTooSmall,
    onLimit,
  }) {
    const ctx = canvas.getContext("2d");
    let bitmap = null;
    let regions = [];
    let pointerStart = null;
    let previewBox = null;

    function render() {
      if (!bitmap) return;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      ctx.lineWidth = Math.max(2, canvas.width / 500);
      regions.forEach((region, index) => {
        const x = region.x * canvas.width;
        const y = region.y * canvas.height;
        const w = region.width * canvas.width;
        const h = region.height * canvas.height;
        ctx.fillStyle = fillColor;
        ctx.strokeStyle = strokeColor;
        ctx.fillRect(x, y, w, h);
        ctx.strokeRect(x, y, w, h);
        ctx.fillStyle = "#fff";
        ctx.fillText(String(index + 1), x + 4, y + 16);
      });
      if (previewBox) {
        ctx.save();
        ctx.setLineDash([6, 4]);
        ctx.strokeStyle = strokeColor;
        ctx.fillStyle = fillColor;
        const x = previewBox.x * canvas.width;
        const y = previewBox.y * canvas.height;
        const w = previewBox.width * canvas.width;
        const h = previewBox.height * canvas.height;
        ctx.fillRect(x, y, w, h);
        ctx.strokeRect(x, y, w, h);
        ctx.restore();
      }
    }

    canvas.addEventListener("pointerdown", (event) => {
      if (!bitmap) return;
      if (regions.length >= maxRegions) {
        if (onLimit) onLimit();
        return;
      }
      try { canvas.setPointerCapture(event.pointerId); } catch {}
      pointerStart = mapPointerToNormalized(event.clientX, event.clientY, canvas.getBoundingClientRect());
      previewBox = null;
    });

    canvas.addEventListener("pointermove", (event) => {
      if (!pointerStart || !bitmap) return;
      const cur = mapPointerToNormalized(event.clientX, event.clientY, canvas.getBoundingClientRect());
      previewBox = normalizeBox(pointerStart, cur);
      render();
    });

    const finishDrag = (event) => {
      if (!pointerStart || !bitmap) return;
      const end = mapPointerToNormalized(event.clientX, event.clientY, canvas.getBoundingClientRect());
      const box = normalizeBox(pointerStart, end);
      pointerStart = null;
      previewBox = null;
      if (
        box.width * (bitmap.naturalWidth || bitmap.width) < minSidePx
        || box.height * (bitmap.naturalHeight || bitmap.height) < minSidePx
      ) {
        render();
        if (onTooSmall) onTooSmall();
        return;
      }
      regions.push(box);
      render();
      if (onChange) onChange([...regions]);
    };

    canvas.addEventListener("pointerup", finishDrag);
    canvas.addEventListener("pointercancel", () => {
      pointerStart = null;
      previewBox = null;
      render();
    });

    return {
      setBitmap(nextBitmap, maxSide = 1600) {
        bitmap = nextBitmap;
        if (!bitmap) return;
        const bw = bitmap.naturalWidth || bitmap.width;
        const bh = bitmap.naturalHeight || bitmap.height;
        const scale = Math.min(1, maxSide / Math.max(bw, bh));
        canvas.width = Math.max(1, Math.round(bw * scale));
        canvas.height = Math.max(1, Math.round(bh * scale));
        render();
      },
      setRegions(nextRegions) {
        regions = (nextRegions || []).map((r) => ({ ...r }));
        render();
      },
      getRegions() {
        return regions.map((r) => ({ ...r }));
      },
      removeAt(index) {
        regions.splice(index, 1);
        render();
        if (onChange) onChange([...regions]);
      },
      clear() {
        regions = [];
        render();
        if (onChange) onChange([]);
      },
      render,
    };
  };

  window.RegionEditorUtils = { clamp01, mapPointerToNormalized, normalizeBox };
})();
