(() => {
  const PRESET_COORDS = {
    top_left: [0.16, 0.14],
    top_center: [0.5, 0.14],
    top_right: [0.84, 0.14],
    center_left: [0.16, 0.5],
    center: [0.5, 0.5],
    center_right: [0.84, 0.5],
    bottom_left: [0.16, 0.86],
    bottom_center: [0.5, 0.86],
    bottom_right: [0.84, 0.86],
  };

  const copy = {
    "pt-BR": {
      hint: "Arraste a marca d'água na prévia ou use os pontos da grade 3×3.",
      snapLabel: "Alinhamento rápido",
      scaleLabel: "Tamanho",
      overlayAria: "Posição da marca d'água; use as setas para ajustar",
    },
    en: {
      hint: "Drag the watermark on the preview or click a 3×3 snap point.",
      snapLabel: "Quick snap",
      scaleLabel: "Size",
      overlayAria: "Watermark position; use arrow keys to nudge",
    },
  };

  window.createWatermarkPreview = function createWatermarkPreview({
    container,
    positionSelect,
    lang = "pt-BR",
    onChange,
  }) {
    let currentLang = lang === "en" ? "en" : "pt-BR";
    let coords = [...(PRESET_COORDS[positionSelect?.value || "center"] || [0.5, 0.5])];
    let scale = 1.0;
    let customMoved = false;
    let state = { kind: "text", text: "CONFIDENCIAL", imageUrl: null, opacity: 0.3, color: "#ffffff" };

    const t = (key) => copy[currentLang][key] || copy["pt-BR"][key] || key;

    container.replaceChildren();
    container.hidden = false;

    const hint = document.createElement("p");
    hint.className = "wm-hint";
    hint.textContent = t("hint");

    const stage = document.createElement("div");
    stage.className = "wm-stage";

    const bgImg = document.createElement("img");
    bgImg.className = "wm-bg";
    bgImg.alt = "";
    bgImg.draggable = false;

    const overlay = document.createElement("div");
    overlay.className = "wm-overlay";
    overlay.tabIndex = 0;
    overlay.setAttribute("role", "application");
    overlay.setAttribute("aria-label", t("overlayAria"));

    const overlayText = document.createElement("span");
    overlayText.className = "wm-overlay-text";

    const overlayImg = document.createElement("img");
    overlayImg.className = "wm-overlay-img";
    overlayImg.alt = "";
    overlayImg.draggable = false;
    overlayImg.hidden = true;

    overlay.append(overlayText, overlayImg);
    stage.append(bgImg, overlay);

    const controls = document.createElement("div");
    controls.className = "wm-controls";

    const snapWrap = document.createElement("div");
    snapWrap.className = "wm-snap-wrap";
    const snapLabel = document.createElement("span");
    snapLabel.className = "wm-label";
    snapLabel.textContent = t("snapLabel");

    const snapGrid = document.createElement("div");
    snapGrid.className = "wm-snap-grid";
    snapGrid.setAttribute("role", "group");
    snapGrid.setAttribute("aria-label", t("snapLabel"));

    const snapButtons = new Map();
    for (const preset of Object.keys(PRESET_COORDS)) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "wm-snap-dot";
      btn.dataset.preset = preset;
      btn.setAttribute("aria-label", preset.replace("_", " "));
      btn.addEventListener("click", () => {
        if (positionSelect) positionSelect.value = preset;
        coords = [...PRESET_COORDS[preset]];
        customMoved = false;
        renderOverlay();
        emit();
      });
      snapButtons.set(preset, btn);
      snapGrid.append(btn);
    }
    snapWrap.append(snapLabel, snapGrid);

    const scaleWrap = document.createElement("label");
    scaleWrap.className = "wm-scale-wrap";
    const scaleLabel = document.createElement("span");
    scaleLabel.className = "wm-label";
    scaleLabel.textContent = t("scaleLabel");
    const scaleInput = document.createElement("input");
    scaleInput.type = "range";
    scaleInput.className = "wm-scale-input";
    scaleInput.min = "0.4";
    scaleInput.max = "2";
    scaleInput.step = "0.1";
    scaleInput.value = "1";
    const scaleOut = document.createElement("output");
    scaleOut.textContent = "1.0×";
    scaleInput.addEventListener("input", () => {
      scale = Number(scaleInput.value) || 1.0;
      scaleOut.textContent = `${scale.toFixed(1)}×`;
      renderOverlay();
      emit();
    });
    scaleWrap.append(scaleLabel, scaleInput, scaleOut);

    controls.append(snapWrap, scaleWrap);
    container.append(hint, stage, controls);

    function emit() {
      if (onChange) onChange({ x: coords[0], y: coords[1], scale, customMoved });
    }

    function renderOverlay() {
      overlay.style.left = `${(coords[0] * 100).toFixed(2)}%`;
      overlay.style.top = `${(coords[1] * 100).toFixed(2)}%`;
      overlay.style.opacity = String(state.opacity ?? 0.3);
      overlay.style.transform = `translate(-50%, -50%) scale(${scale})`;

      const isImage = state.kind === "image" && Boolean(state.imageUrl);
      overlayText.hidden = isImage;
      overlayImg.hidden = !isImage;
      if (isImage) {
        overlayImg.src = state.imageUrl;
      } else {
        overlayText.textContent = state.text || "WATERMARK";
        overlayText.style.color = state.color || "#ffffff";
      }

      const activePreset = !customMoved ? (positionSelect?.value || "center") : null;
      snapButtons.forEach((btn, key) => {
        const active = key === activePreset;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-pressed", String(active));
      });
    }

    overlay.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      const box = stage.getBoundingClientRect();
      if (!box.width || !box.height) return;
      const move = (moveEvent) => {
        coords = [
          Math.min(0.96, Math.max(0.04, (moveEvent.clientX - box.left) / box.width)),
          Math.min(0.96, Math.max(0.04, (moveEvent.clientY - box.top) / box.height)),
        ];
        customMoved = true;
        renderOverlay();
        emit();
      };
      move(event);
      window.addEventListener("pointermove", move);
      const stop = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", stop);
        window.removeEventListener("pointercancel", stop);
      };
      window.addEventListener("pointerup", stop);
      window.addEventListener("pointercancel", stop);
    });

    overlay.addEventListener("keydown", (event) => {
      const step = event.shiftKey ? 0.005 : 0.02;
      const deltas = {
        ArrowLeft: [-step, 0],
        ArrowRight: [step, 0],
        ArrowUp: [0, -step],
        ArrowDown: [0, step],
      }[event.key];
      if (!deltas) return;
      event.preventDefault();
      coords = [
        Math.min(0.96, Math.max(0.04, coords[0] + deltas[0])),
        Math.min(0.96, Math.max(0.04, coords[1] + deltas[1])),
      ];
      customMoved = true;
      renderOverlay();
      emit();
    });

    if (positionSelect) {
      positionSelect.addEventListener("change", () => {
        const preset = positionSelect.value;
        if (PRESET_COORDS[preset]) {
          coords = [...PRESET_COORDS[preset]];
          customMoved = false;
          renderOverlay();
          emit();
        }
      });
    }

    renderOverlay();

    return {
      setBackgroundUrl(url) {
        if (url) {
          bgImg.src = url;
          stage.hidden = false;
        } else {
          bgImg.removeAttribute("src");
          stage.hidden = true;
        }
      },
      setWatermark(next) {
        state = { ...state, ...next };
        renderOverlay();
      },
      setLanguage(nextLang) {
        currentLang = nextLang === "en" ? "en" : "pt-BR";
        hint.textContent = t("hint");
        snapLabel.textContent = t("snapLabel");
        scaleLabel.textContent = t("scaleLabel");
        overlay.setAttribute("aria-label", t("overlayAria"));
      },
      getPlacement() {
        return {
          x: Number(coords[0].toFixed(4)),
          y: Number(coords[1].toFixed(4)),
          scale: Number(scale.toFixed(2)),
          customMoved,
        };
      },
      destroy() {
        container.replaceChildren();
        container.hidden = true;
      },
    };
  };
})();
