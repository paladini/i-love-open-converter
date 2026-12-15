const input = document.querySelector('#page-input');
const pagesElement = document.querySelector('#scan-pages');
const emptyState = document.querySelector('#empty-state');
const addButton = document.querySelector('#add-pages');
const submit = document.querySelector('#submit');
const message = document.querySelector('#message');
const guidance = document.querySelector('#scan-guidance');
const download = document.querySelector('#download');
const language = document.querySelector('#language');
const layoutFields = document.querySelectorAll('#page-size, #page-orientation, #page-margin');
const PRESETS = ['color', 'grayscale', 'black_white'];
const FULL_FRAME = [[0, 0], [1, 0], [1, 1], [0, 1]];
const MAX_PREVIEW_SIDE = 1600;
const MAX_SCAN_PIXELS = 40_000_000;
const MAX_SCAN_SIDE = 16_000;
const strings = {
  'pt-BR': {
    page: 'Página', up: 'Subir página', down: 'Descer página', rotate: 'Girar página', remove: 'Remover página',
    empty: 'Adicione pelo menos uma página para criar o PDF.', queued: 'Na fila…', working: 'Criando seu PDF…',
    done: 'PDF pronto. Confira o resultado antes de usar.', error: 'Não foi possível criar o PDF. Confira as imagens e tente novamente.',
    source: 'Original e recorte', result: 'Prévia para o PDF', preset: 'Aparência desta página',
    color: 'Colorido', grayscale: 'Tons de cinza', black_white: 'Preto e branco',
    useOriginal: 'Usar imagem original, sem limpeza', reset: 'Redetectar recorte',
    autoReady: 'Bordas detectadas. Confira a prévia ou ajuste os cantos.',
    autoUncertain: 'Não foi possível detectar as bordas com segurança. A imagem original foi mantida; ajuste os cantos se quiser recortar.',
    manualReady: 'Recorte ajustado. A rotação será aplicada depois da correção da perspectiva.',
    previewing: 'Preparando prévia…', previewError: 'Não foi possível preparar a prévia. A imagem original continua disponível.',
    invalidCrop: 'Os cantos precisam formar um quadrilátero válido. Ajuste os pontos e tente novamente.',
    busy: 'A prévia está ocupada. Tente novamente em instantes.', tooLarge: 'A imagem excede o limite de 40 megapixels ou 16.000 pixels por lado.',
    invalidImage: 'Escolha uma imagem JPG, PNG, WebP, BMP ou TIFF válida.',
    failed: 'Não foi possível criar o PDF. Confira as imagens e tente novamente.',
    keyboard: 'Use as setas do teclado para ajustar o canto; Shift move em passos maiores.',
    adding: 'Lendo a imagem…',
  },
  en: {
    page: 'Page', up: 'Move page up', down: 'Move page down', rotate: 'Rotate page', remove: 'Remove page',
    empty: 'Add at least one page to create a PDF.', queued: 'Queued…', working: 'Creating your PDF…',
    done: 'PDF ready. Review the result before using it.', error: 'Could not create the PDF. Check the images and try again.',
    source: 'Original and crop', result: 'PDF preview', preset: 'Appearance for this page',
    color: 'Color', grayscale: 'Grayscale', black_white: 'Black and white',
    useOriginal: 'Use original image without cleanup', reset: 'Redetect crop',
    autoReady: 'Page edges detected. Review the preview or adjust the corners.',
    autoUncertain: 'Page edges could not be detected confidently. The original is kept; adjust the corners if you want to crop it.',
    manualReady: 'Crop adjusted. Rotation is applied after perspective correction.',
    previewing: 'Preparing preview…', previewError: 'Could not prepare a preview. The original image is still available.',
    invalidCrop: 'The corners must form a valid quadrilateral. Adjust the points and try again.',
    busy: 'The preview is busy. Try again in a moment.', tooLarge: 'The image exceeds the limit of 40 megapixels or 16,000 pixels per side.',
    invalidImage: 'Choose a valid JPG, PNG, WebP, BMP, or TIFF image.',
    failed: 'Could not create the PDF. Check your images and try again.',
    keyboard: 'Use the arrow keys to adjust a corner; Shift moves it in larger steps.',
    adding: 'Reading image…',
  },
};
let lang = localStorage.getItem('i-love-open-converter-language') === 'pt-BR' ? 'pt-BR' : 'en';
let pages = [];
let nextPageId = 1;
let busy = false;

function text(key) {
  return strings[lang][key];
}

function localize() {
  language.value = lang;
  document.documentElement.lang = lang;
  document.querySelectorAll('[data-pt][data-en]').forEach(element => {
    element.textContent = lang === 'en' ? element.dataset.en : element.dataset.pt;
  });
  pagesElement.setAttribute('aria-label', lang === 'en' ? 'Pages' : 'Páginas');
  render();
}

language.addEventListener('change', () => {
  lang = language.value;
  localStorage.setItem('i-love-open-converter-language', lang);
  localize();
});

input.addEventListener('change', () => {
  const added = Array.from(input.files || []);
  input.value = '';
  if (!added.length) return;
  invalidateResult();
  for (const file of added) {
    const page = {
      id: nextPageId++, file, rotation: 0, sourceUrl: URL.createObjectURL(file), previewUrl: null,
      previewFile: null, previewSize: null, outputSize: null, corners: FULL_FRAME.map(point => [...point]),
      autoConfidence: null, cleanup: false, useOriginal: true, preset: 'color', previewing: true,
      initializing: true, revision: 0, controller: null, keyTimer: null, error: '',
    };
    pages.push(page);
    void initializePage(page);
  }
  render();
});

addButton.addEventListener('click', () => input.click());

async function initializePage(page) {
  try {
    let proxy;
    try {
      proxy = await makePreviewProxy(page.file);
    } catch (error) {
      if (!['client_preview_unsupported', 'invalid_image'].includes(error?.message)) throw error;
      proxy = await makeServerPreviewProxy(page.file);
      if (!pages.includes(page)) return;
      URL.revokeObjectURL(page.sourceUrl);
      page.sourceUrl = URL.createObjectURL(proxy.blob);
      page.previewFile = new File([proxy.blob], 'scan-preview.jpg', { type: 'image/jpeg' });
      page.previewSize = { width: proxy.width, height: proxy.height };
      page.outputSize = page.previewSize;
      page.corners = proxy.corners;
      page.autoConfidence = proxy.confidence;
      page.cleanup = page.autoConfidence === 'high';
      page.useOriginal = page.autoConfidence !== 'high';
      page.initializing = false;
      page.previewing = false;
      if (page.cleanup) {
        await requestPreview(page, { corners: page.corners, cleanup: true });
      } else {
        render();
      }
      return;
    }
    if (!pages.includes(page)) return;
    page.previewFile = new File([proxy.blob], 'scan-preview.jpg', { type: 'image/jpeg' });
    page.previewSize = { width: proxy.width, height: proxy.height };
    page.initializing = false;
    await requestPreview(page, { updateDetection: true });
  } catch (error) {
    if (!pages.includes(page)) return;
    page.initializing = false;
    page.previewing = false;
    page.useOriginal = true;
    page.error = error?.message === 'scan_too_large' ? text('tooLarge') : text('invalidImage');
    render();
  }
}

async function makePreviewProxy(file) {
  const sourceSize = await readImageHeaderDimensions(file);
  if (!sourceSize) throw new Error('invalid_image');
  if (
    sourceSize.width > MAX_SCAN_SIDE
    || sourceSize.height > MAX_SCAN_SIDE
    || sourceSize.width * sourceSize.height > MAX_SCAN_PIXELS
  ) throw new Error('scan_too_large');
  const scale = Math.min(1, MAX_PREVIEW_SIDE / Math.max(sourceSize.width, sourceSize.height));
  const targetSize = {
    width: Math.max(2, Math.round(sourceSize.width * scale)),
    height: Math.max(2, Math.round(sourceSize.height * scale)),
  };
  const needsResize = targetSize.width !== sourceSize.width || targetSize.height !== sourceSize.height;
  const bitmap = await loadOrientedBitmap(file, targetSize, needsResize);
  try {
    if (bitmap.width > MAX_PREVIEW_SIDE || bitmap.height > MAX_PREVIEW_SIDE) {
      throw new Error('preview_resize_unavailable');
    }
    const width = bitmap.width;
    const height = bitmap.height;
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d', { alpha: false });
    if (!context) throw new Error('canvas_unavailable');
    context.fillStyle = '#fff';
    context.fillRect(0, 0, width, height);
    context.drawImage(bitmap, 0, 0, width, height);
    const blob = await new Promise((resolve, reject) => {
      canvas.toBlob(value => value ? resolve(value) : reject(new Error('canvas_unavailable')), 'image/jpeg', 0.86);
    });
    return { blob, width, height };
  } finally {
    bitmap.close?.();
  }
}

async function makeServerPreviewProxy(file) {
  const body = new FormData();
  body.append('files', file);
  body.append('preset', 'color');
  body.append('cleanup', 'false');
  const response = await fetch('/api/scan/preview', { method: 'POST', body });
  if (!response.ok) {
    let code = '';
    try { code = (await response.json())?.error?.code || ''; } catch { /* use a safe fallback */ }
    throw new Error(code === 'scan_image_too_large' ? 'scan_too_large' : 'invalid_image');
  }
  const blob = await response.blob();
  const bitmap = await loadOrientedBitmap(blob, null, false);
  try {
    let corners = FULL_FRAME.map(point => [...point]);
    try {
      const parsed = JSON.parse(response.headers.get('x-scan-corners') || 'null');
      if (Array.isArray(parsed) && parsed.length === 4) corners = parsed;
    } catch { /* keep the safe full-frame fallback */ }
    return {
      blob,
      width: bitmap.width,
      height: bitmap.height,
      corners,
      confidence: response.headers.get('x-scan-confidence') === 'high' ? 'high' : 'low',
    };
  } finally {
    bitmap.close?.();
  }
}

async function readImageHeaderDimensions(file) {
  return window.ScanImageMetadata.readDimensions(file);
}
async function loadOrientedBitmap(file, targetSize, needsResize) {
  if (typeof createImageBitmap === 'function') {
    try {
      const options = { imageOrientation: 'from-image' };
      if (needsResize) {
        options.resizeWidth = targetSize.width;
        options.resizeHeight = targetSize.height;
        options.resizeQuality = 'high';
      }
      const bitmap = await createImageBitmap(file, options);
      if (needsResize && (bitmap.width > MAX_PREVIEW_SIDE || bitmap.height > MAX_PREVIEW_SIDE)) {
        bitmap.close();
        throw new Error('client_preview_unsupported');
      }
      return bitmap;
    } catch {
      if (needsResize) throw new Error('client_preview_unsupported');
    }
  }
  if (needsResize) throw new Error('client_preview_unsupported');
  const url = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.src = url;
    if (typeof image.decode === 'function') await image.decode();
    else await new Promise((resolve, reject) => {
      image.onload = resolve;
      image.onerror = () => reject(new Error('invalid_image'));
    });
    image.close = () => URL.revokeObjectURL(url);
    return image;
  } catch (error) {
    URL.revokeObjectURL(url);
    throw new Error('client_preview_unsupported', { cause: error });
  }
}

async function requestPreview(page, { corners, cleanup, updateDetection = false } = {}) {
  if (!page.previewFile || !pages.includes(page)) return;
  page.controller?.abort();
  const revision = ++page.revision;
  const controller = new AbortController();
  page.controller = controller;
  page.previewing = true;
  page.error = '';
  invalidateResult();
  render();

  const body = new FormData();
  body.append('files', page.previewFile);
  body.append('preset', page.useOriginal ? 'color' : page.preset);
  if (corners !== undefined && corners !== null) body.append('corners', JSON.stringify(corners));
  if (cleanup !== undefined) body.append('cleanup', String(cleanup));

  try {
    let response;
    for (let attempt = 0; attempt < 4; attempt += 1) {
      response = await fetch('/api/scan/preview', { method: 'POST', body, signal: controller.signal });
      if (response.status !== 429 || attempt === 3) break;
      await new Promise(resolve => setTimeout(resolve, 250 * (attempt + 1)));
    }
    if (!response.ok) {
      let code = '';
      try { code = (await response.json())?.error?.code || ''; } catch { /* use the safe fallback */ }
      if (code === 'scan_preview_busy') throw new Error('scan_preview_busy');
      if (code === 'scan_image_too_large') throw new Error('scan_too_large');
      throw new Error('preview_failed');
    }
    const blob = await response.blob();
    const output = await createImageBitmap(blob);
    const outputSize = { width: output.width, height: output.height };
    output.close?.();
    const previewUrl = URL.createObjectURL(blob);
    if (revision !== page.revision || !pages.includes(page)) {
      URL.revokeObjectURL(previewUrl);
      return;
    }
    if (page.previewUrl) URL.revokeObjectURL(page.previewUrl);
    page.previewUrl = previewUrl;
    page.outputSize = outputSize;
    if (updateDetection) {
      try {
        const detected = JSON.parse(response.headers.get('x-scan-corners') || 'null');
        if (Array.isArray(detected) && detected.length === 4) page.corners = detected;
      } catch { /* keep the full-frame manual crop */ }
      page.autoConfidence = response.headers.get('x-scan-confidence') === 'high' ? 'high' : 'low';
      page.cleanup = page.autoConfidence === 'high';
      page.useOriginal = page.autoConfidence !== 'high';
      if (page.useOriginal) {
        if (page.previewUrl) URL.revokeObjectURL(page.previewUrl);
        page.previewUrl = null;
        page.outputSize = page.previewSize;
      }
    }
  } catch (error) {
    if (error?.name === 'AbortError' || revision !== page.revision) return;
    page.error = error?.message === 'scan_too_large'
      ? text('tooLarge')
      : error?.message === 'scan_preview_busy' ? text('busy') : text('previewError');
  } finally {
    if (revision === page.revision && pages.includes(page)) {
      page.previewing = false;
      page.controller = null;
      render();
    }
  }
}

function render() {
  const active = document.activeElement;
  const activePageId = active?.closest('[data-page-id]')?.dataset.pageId;
  const activeFocusKey = active?.dataset.focusKey;
  pagesElement.replaceChildren();
  pagesElement.hidden = pages.length === 0;
  emptyState.hidden = pages.length > 0;
  guidance.hidden = pages.length === 0;
  guidance.textContent = text('keyboard');
  addButton.hidden = pages.length === 0;
  submit.disabled = busy || pages.length === 0 || pages.some(page => page.initializing || page.previewing || !page.previewFile);
  input.disabled = busy;
  addButton.disabled = busy;
  language.disabled = busy;
  layoutFields.forEach(field => { field.disabled = busy; });

  for (const [index, page] of pages.entries()) {
    const item = document.createElement('li');
    item.className = 'scan-page';
    item.dataset.pageId = String(page.id);

    const header = document.createElement('div');
    header.className = 'scan-page-header';
    const title = document.createElement('strong');
    title.className = 'scan-page-name';
    title.textContent = `${text('page')} ${index + 1}: ${page.file.name}`;
    const status = document.createElement('span');
    status.className = 'scan-page-status';
    status.setAttribute('role', 'status');
    status.textContent = page.error || (page.previewing || page.initializing
      ? text('previewing')
      : page.autoConfidence === 'high' ? text('autoReady')
        : page.autoConfidence === 'low' ? text('autoUncertain')
          : page.autoConfidence === 'manual' ? text('manualReady') : text('adding'));
    header.append(title, status);

    const comparison = document.createElement('div');
    comparison.className = 'scan-comparison';
    comparison.append(
      createOriginalPreview(page),
      createResultPreview(page),
    );

    const toolbar = createPageToolbar(page, index);
    item.append(header, comparison, toolbar);
    pagesElement.append(item);
  }

  if (activePageId && activeFocusKey) {
    pagesElement.querySelector(`[data-page-id="${activePageId}"] [data-focus-key="${activeFocusKey}"]`)
      ?.focus({ preventScroll: true });
  }
}

function createOriginalPreview(page) {
  const figure = document.createElement('figure');
  figure.className = 'scan-preview-card';
  const caption = document.createElement('figcaption');
  caption.textContent = text('source');
  const stage = document.createElement('div');
  stage.className = 'scan-crop-stage';
  const size = page.previewSize || { width: 4, height: 5 };
  stage.style.setProperty('--scan-ratio', String(size.width / size.height));
  stage.style.width = `${Math.min(480, 480 * size.width / size.height)}px`;
  stage.style.aspectRatio = `${size.width} / ${size.height}`;
  const image = document.createElement('img');
  image.src = page.sourceUrl;
  image.alt = `${text('page')} original: ${page.file.name}`;
  image.draggable = false;
  const overlay = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  overlay.setAttribute('viewBox', '0 0 1 1');
  overlay.setAttribute('preserveAspectRatio', 'none');
  overlay.setAttribute('aria-hidden', 'true');
  const polygon = document.createElementNS('http://www.w3.org/2000/svg', 'polygon');
  polygon.setAttribute('points', page.corners.map(([x, y]) => `${x},${y}`).join(' '));
  overlay.append(polygon);
  const handles = [];
  page.corners.forEach((point, cornerIndex) => {
    const handle = document.createElement('button');
    handle.type = 'button';
    handle.className = 'scan-crop-handle';
    handle.dataset.corner = String(cornerIndex);
    handle.dataset.focusKey = `crop-${cornerIndex}`;
    handle.style.left = `${point[0] * 100}%`;
    handle.style.top = `${point[1] * 100}%`;
    handle.setAttribute('aria-label', cropHandleLabel(cornerIndex, page));
    handle.setAttribute('aria-describedby', 'scan-guidance');
    handle.disabled = busy || page.previewing;
    handle.title = text('keyboard');
    stage.append(handle);
    handles.push(handle);
  });
  handles.forEach(handle => attachCropHandle(handle, stage, page, polygon, handles));
  figure.append(caption, stage);
  stage.prepend(image, overlay);
  return figure;
}

function createResultPreview(page) {
  const figure = document.createElement('figure');
  figure.className = 'scan-preview-card';
  const caption = document.createElement('figcaption');
  caption.textContent = text('result');
  const stage = document.createElement('div');
  stage.className = 'scan-result-stage';
  const output = page.outputSize || page.previewSize || { width: 4, height: 5 };
  const rotated = page.rotation === 90 || page.rotation === 270;
  const displaySize = rotated ? { width: output.height, height: output.width } : output;
  stage.style.setProperty('--scan-ratio', String(displaySize.width / displaySize.height));
  stage.style.width = `${Math.min(480, 480 * displaySize.width / displaySize.height)}px`;
  stage.style.aspectRatio = rotated
    ? `${output.height} / ${output.width}`
    : `${output.width} / ${output.height}`;
  const image = document.createElement('img');
  image.src = page.previewUrl || page.sourceUrl;
  image.alt = `${text('result')}: ${page.file.name}`;
  image.draggable = false;
  if (rotated) {
    image.style.width = `${(output.width / output.height) * 100}%`;
    image.style.height = `${(output.height / output.width) * 100}%`;
    image.style.left = '50%';
    image.style.top = '50%';
    image.style.transform = `translate(-50%, -50%) rotate(${page.rotation}deg)`;
  } else {
    image.style.transform = 'none';
  }
  figure.append(caption, stage);
  stage.append(image);
  return figure;
}

function createPageToolbar(page, index) {
  const toolbar = document.createElement('div');
  toolbar.className = 'scan-page-toolbar';
  const settings = document.createElement('div');
  settings.className = 'scan-page-settings';

  const originalLabel = document.createElement('label');
  originalLabel.className = 'scan-original-option';
  const original = document.createElement('input');
  original.type = 'checkbox';
  original.checked = page.useOriginal;
  original.disabled = busy || page.previewing;
  original.dataset.focusKey = 'original';
  const originalText = document.createElement('span');
  originalText.textContent = text('useOriginal');
  originalLabel.append(original, originalText);
  original.addEventListener('change', () => {
    page.useOriginal = original.checked;
    invalidateResult();
    void requestPreview(page, {
      corners: page.corners,
      cleanup: page.useOriginal ? false : page.cleanup,
    });
  });

  const presetLabel = document.createElement('label');
  presetLabel.className = 'scan-preset-option';
  const presetText = document.createElement('span');
  presetText.textContent = text('preset');
  const preset = document.createElement('select');
  preset.dataset.focusKey = 'preset';
  preset.setAttribute('aria-label', text('preset'));
  preset.disabled = busy || page.previewing || page.useOriginal;
  for (const value of PRESETS) {
    const option = document.createElement('option');
    option.value = value;
    option.textContent = text(value);
    preset.append(option);
  }
  preset.value = page.preset;
  preset.addEventListener('change', () => {
    page.preset = preset.value;
    page.useOriginal = false;
    invalidateResult();
    void requestPreview(page, { corners: page.corners, cleanup: page.cleanup });
  });
  presetLabel.append(presetText, preset);

  const reset = makeButton(text('reset'), '↺', 'scan-reset-button');
  reset.dataset.focusKey = 'reset';
  reset.disabled = busy || page.previewing;
  reset.addEventListener('click', () => {
    page.useOriginal = false;
    page.error = '';
    void requestPreview(page, { updateDetection: true });
  });

  settings.append(originalLabel, presetLabel, reset);
  const controls = document.createElement('div');
  controls.className = 'scan-page-controls';
  controls.append(
    makeAction(text('up'), '↑', () => move(index, -1), index === 0),
    makeAction(text('down'), '↓', () => move(index, 1), index === pages.length - 1),
    makeAction(text('rotate'), '↻', () => rotate(page)),
    makeAction(text('remove'), '×', () => remove(index)),
  );
  toolbar.append(settings, controls);
  return toolbar;
}

function makeButton(label, symbol, className = '') {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = className;
  button.textContent = symbol;
  button.setAttribute('aria-label', label);
  button.title = label;
  return button;
}

function makeAction(label, symbol, action, disabled = false) {
  const button = makeButton(label, symbol);
  button.disabled = busy || disabled;
  button.addEventListener('click', action);
  return button;
}

function cropHandleLabel(index, page) {
  const names = lang === 'en'
    ? ['Top left', 'Top right', 'Bottom right', 'Bottom left']
    : ['Superior esquerdo', 'Superior direito', 'Inferior direito', 'Inferior esquerdo'];
  return lang === 'en'
    ? `Page ${pages.indexOf(page) + 1}, ${names[index]} crop corner`
    : `Página ${pages.indexOf(page) + 1}, canto ${names[index]} do recorte`;
}

function attachCropHandle(handle, stage, page, polygon, allHandles) {
  const updatePoint = event => {
    const rect = stage.getBoundingClientRect();
    const index = Number(handle.dataset.corner);
    page.corners[index] = [
      Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
      Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height)),
    ];
    updateCropOverlay(page, polygon, allHandles);
  };
  handle.addEventListener('pointerdown', event => {
    if (busy || page.previewing) return;
    event.preventDefault();
    const originalCorners = page.corners.map(point => [...point]);
    handle.setPointerCapture(event.pointerId);
    const movePoint = moveEvent => {
      if (moveEvent.pointerId === event.pointerId) updatePoint(moveEvent);
    };
    const finish = finishEvent => {
      if (finishEvent.pointerId !== event.pointerId) return;
      handle.removeEventListener('pointermove', movePoint);
      handle.removeEventListener('pointerup', finish);
      handle.removeEventListener('pointercancel', finish);
      if (!validCrop(page.corners, page.previewSize)) {
        page.corners = originalCorners;
        page.error = text('invalidCrop');
        render();
        return;
      }
      page.cleanup = true;
      page.useOriginal = false;
      page.autoConfidence = 'manual';
      void requestPreview(page, { corners: page.corners, cleanup: true });
    };
    handle.addEventListener('pointermove', movePoint);
    handle.addEventListener('pointerup', finish);
    handle.addEventListener('pointercancel', finish);
  });
  handle.addEventListener('keydown', event => {
    const steps = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
    const direction = steps[event.key];
    if (!direction || busy || page.previewing) return;
    event.preventDefault();
    const rect = stage.getBoundingClientRect();
    const step = event.shiftKey ? 0.05 : 0.01;
    const index = Number(handle.dataset.corner);
    const point = page.corners[index];
    page.corners[index] = [
      Math.max(0, Math.min(1, point[0] + direction[0] * step)),
      Math.max(0, Math.min(1, point[1] + direction[1] * step * rect.width / rect.height)),
    ];
    if (!validCrop(page.corners, page.previewSize)) {
      page.corners[index] = point;
      return;
    }
    page.cleanup = true;
    page.useOriginal = false;
    page.autoConfidence = 'manual';
    updateCropOverlay(page, polygon, allHandles);
    invalidateResult();
    clearTimeout(page.keyTimer);
    page.keyTimer = setTimeout(() => {
      void requestPreview(page, { corners: page.corners, cleanup: true });
    }, 350);
  });
}

function updateCropOverlay(page, polygon, handles) {
  polygon.setAttribute('points', page.corners.map(([x, y]) => `${x},${y}`).join(' '));
  handles.forEach((handle, index) => {
    const [x, y] = page.corners[index];
    handle.style.left = `${x * 100}%`;
    handle.style.top = `${y * 100}%`;
  });
}

function validCrop(corners, size) {
  if (
    !Array.isArray(corners)
    || corners.length !== 4
    || !size?.width
    || !size?.height
  ) return false;
  let twiceArea = 0;
  const crosses = [];
  for (let index = 0; index < 4; index += 1) {
    const point = corners[index];
    const next = corners[(index + 1) % 4];
    const after = corners[(index + 2) % 4];
    if (point.some(value => !Number.isFinite(value) || value < 0 || value > 1)) return false;
    twiceArea += point[0] * next[1] - next[0] * point[1];
    crosses.push((next[0] - point[0]) * (after[1] - next[1]) - (next[1] - point[1]) * (after[0] - next[0]));
    if (Math.hypot((next[0] - point[0]) * size.width, (next[1] - point[1]) * size.height) < 16) return false;
  }
  const area = (twiceArea / 2) * size.width * size.height;
  return area >= Math.max(256, size.width * size.height * 0.02)
    && crosses.every(value => value > 0.0001);
}

function move(index, amount) {
  const target = index + amount;
  if (target < 0 || target >= pages.length) return;
  [pages[index], pages[target]] = [pages[target], pages[index]];
  invalidateResult();
  render();
}

function rotate(page) {
  page.rotation = (page.rotation + 90) % 360;
  invalidateResult();
  render();
}

function remove(index) {
  const [page] = pages.splice(index, 1);
  page.controller?.abort();
  clearTimeout(page.keyTimer);
  URL.revokeObjectURL(page.sourceUrl);
  if (page.previewUrl) URL.revokeObjectURL(page.previewUrl);
  invalidateResult();
  render();
}

function invalidateResult() {
  message.textContent = '';
  download.hidden = true;
  download.removeAttribute('href');
}

submit.addEventListener('click', async () => {
  if (busy || pages.length === 0 || pages.some(page => page.initializing || page.previewing || !page.previewFile)) {
    if (!pages.length) message.textContent = text('empty');
    return;
  }
  busy = true;
  language.disabled = true;
  input.disabled = true;
  addButton.disabled = true;
  download.hidden = true;
  render();
  const body = new FormData();
  body.append('operation', 'image.to_pdf');
  body.append('options', JSON.stringify({
    page_size: document.querySelector('#page-size').value,
    orientation: document.querySelector('#page-orientation').value,
    margin: document.querySelector('#page-margin').value,
    rotations: pages.map(page => page.rotation),
    scan_pages: pages.map(page => ({
      cleanup: page.useOriginal ? false : page.cleanup,
      preset: page.useOriginal ? 'color' : page.preset,
      corners: page.useOriginal ? null : page.corners,
    })),
  }));
  pages.forEach(page => body.append('files', page.file));
  try {
    const response = await fetch('/api/jobs', { method: 'POST', body });
    const job = await response.json();
    if (!response.ok) throw new Error(job?.error?.code || 'failed');
    message.textContent = text('queued');
    while (true) {
      await new Promise(resolve => setTimeout(resolve, 900));
      const statusResponse = await fetch(job.status_url);
      const state = await statusResponse.json();
      if (!statusResponse.ok || state.state === 'failed') throw new Error(state?.error?.code || 'failed');
      if (state.state === 'queued') message.textContent = text('queued');
      if (state.state === 'processing') message.textContent = text('working');
      if (state.state === 'succeeded') {
        download.href = state.download_url;
        download.hidden = false;
        message.textContent = text('done');
        break;
      }
    }
  } catch (error) {
    message.textContent = error?.message === 'scan_image_too_large' ? text('tooLarge') : text('failed');
  } finally {
    busy = false;
    language.disabled = false;
    input.disabled = false;
    addButton.disabled = false;
    render();
  }
});

localize();
