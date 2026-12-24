const $ = selector => document.querySelector(selector);
const file = $('#file'), editor = $('#editor'), language = $('#language'), message = $('#message');
const preview = $('#preview'), selection = $('#edit-selection'), image = $('#image'), download = $('#download');
const controls = ['left','top','right','bottom'].map(id => $(`#${id}`));
const isSign = $('.pdf-tool').dataset.sign === 'true';
const canvas = $('#signature');
let lang = localStorage.getItem('i-love-open-converter-language') === 'pt-BR' ? 'pt-BR' : 'en';
let page = 1, count = 0, generation = 0, imageUrl = null, overlayUrl = null, drawn = false, previewReady = false;
const words = {'pt-BR':{loading:'Carregando prévia…',error:'Não foi possível processar o PDF. Confira o arquivo, a área e as opções.',invalid:'Preencha os campos e escolha uma área com largura e altura maiores que zero.',working:'Processando…',done:'Seu PDF está pronto.',page:'Página',of:'de',alt:'Prévia da página PDF',note:'Anotação'},en:{loading:'Loading preview…',error:'Could not process the PDF. Check the file, area and options.',invalid:'Complete the fields and choose an area with positive width and height.',working:'Processing…',done:'Your PDF is ready.',page:'Page',of:'of',alt:'PDF page preview',note:'Note'}};
const textWords = {
  en: {
    noText: 'This page has no selectable text.',
    allUnsupported: 'Text is present, but this page layout cannot be edited safely.',
    tooMany: 'This page has too many text runs to edit here.',
    signed: 'This PDF has digital signatures. Editing would invalidate them.',
    signatureStateUnknown: 'The PDF signature state could not be confirmed, so editing is disabled.',
    tagged: 'This PDF has accessibility structure that this editor cannot update safely.',
    blocked: 'This text overlaps other content and cannot be edited safely.',
    fontUnsupported: 'The font cannot add some characters. You can still remove this text.',
    tooLong: 'This text run is too long to edit here.',
    select: 'Select a text run first.',
    unchanged: 'Enter a different replacement text.',
    queued: 'Change added to the review list.',
    removed: 'Text removal added to the review list.',
    pending: 'pending change(s)',
    replace: 'Replace',
    remove: 'Remove',
    page: 'Page',
    deleted: 'remove this run',
    apply: 'Apply changes',
    working: 'Preparing edited pages…',
    review: 'Review each changed page before downloading.',
    reviewDone: 'All changed pages are ready. Review the result, then download the PDF.',
    reviewPage: 'Review page',
    resultError: 'The edited PDF could not be prepared. Your original file is unchanged.',
    unsafe: 'The selected content is not safe to edit. Select another text run.',
    signedJob: 'This PDF contains digital signatures. Editing would invalidate them.',
    stale: 'The selected text changed. Select it again.',
    wide: 'The replacement is wider than the original space. Use shorter text.',
    unsupportedFont: 'The selected font cannot insert those characters.',
    verification: 'The original text could not be confirmed as removed. No edited file was made available.',
    scanFallback: 'This page has no selectable text. For scans, use',
    clear: 'Remove change',
    tooManyChanges: 'You can queue up to 50 text changes per PDF.',
  },
  'pt-BR': {
    noText: 'Esta página não contém texto selecionável.',
    allUnsupported: 'Há texto, mas o layout desta página não pode ser editado com segurança.',
    tooMany: 'Esta página contém texto demais para editar aqui.',
    signed: 'Este PDF contém assinaturas digitais. A edição invalidaria essas assinaturas.',
    signatureStateUnknown: 'Não foi possível confirmar se este PDF contém assinaturas digitais. A edição foi bloqueada.',
    tagged: 'Este PDF contém estrutura de acessibilidade que a edição não pode atualizar com segurança.',
    blocked: 'Este texto se sobrepõe a outro conteúdo e não pode ser editado com segurança.',
    fontUnsupported: 'A fonte não aceita alguns caracteres. Ainda é possível remover este texto.',
    tooLong: 'Este trecho é longo demais para editar aqui.',
    select: 'Selecione um trecho de texto primeiro.',
    unchanged: 'Digite um texto diferente para substituir o trecho.',
    queued: 'Alteração adicionada à lista de revisão.',
    removed: 'Remoção adicionada à lista de revisão.',
    pending: 'alteração(ões) pendente(s)',
    replace: 'Substituir',
    remove: 'Remover',
    page: 'Página',
    deleted: 'remover este trecho',
    apply: 'Aplicar alterações',
    working: 'Preparando as páginas editadas…',
    review: 'Revise cada página alterada antes de baixar.',
    reviewDone: 'Todas as páginas alteradas estão prontas. Confira o resultado e baixe o PDF.',
    reviewPage: 'Revise a página',
    resultError: 'Não foi possível preparar o PDF editado. O arquivo original não foi alterado.',
    unsafe: 'O conteúdo selecionado não pode ser editado com segurança. Escolha outro trecho.',
    signedJob: 'Este PDF contém assinaturas digitais. A edição invalidaria essas assinaturas.',
    stale: 'O texto selecionado mudou. Escolha o trecho novamente.',
    wide: 'O novo texto é mais largo que o espaço original. Use um texto menor.',
    unsupportedFont: 'A fonte do trecho não permite inserir os caracteres escolhidos.',
    verification: 'Não foi possível confirmar a remoção do texto original. Nenhum arquivo editado foi disponibilizado.',
    scanFallback: 'Esta página não contém texto selecionável. Para digitalizações, use',
    clear: 'Remover alteração',
    tooManyChanges: 'Você pode adicionar até 50 alterações de texto por PDF.',
  },
};
const textRunOverlay = $('#text-run-overlay');
const textRunList = $('#text-run-list');
const textEditMessage = $('#text-edit-message');
const selectedTextPanel = $('#selected-text-panel');
const replacementText = $('#replacement-text');
const pendingTextList = $('#pending-text-edits');
const applyTextEditsButton = $('#apply-text-edits');
const scanNextSteps = $('#scan-next-steps');
let editorMode = 'add', pageTextRuns = [], selectedRun = null, pendingTextEdits = new Map();
let activeReview = false, reviewJobId = null, reviewPages = [], reviewIndex = 0, reviewedPages = new Set();
function translate() { document.documentElement.lang = lang; language.value = lang; document.querySelectorAll('[data-pt][data-en]').forEach(el => {el.textContent = lang === 'en' ? el.dataset.en : el.dataset.pt;}); for (const [value,name] of Object.entries({helv:'DejaVu Sans',tiro:'DejaVu Serif',cour:'DejaVu Sans Mono'})) $(`#font option[value="${value}"]`).textContent = name; if (isSign) $('#submit').textContent = lang === 'en' ? 'Apply signature' : 'Aplicar assinatura'; preview.alt = words[lang].alt; showPage(); draw(); if (textRunOverlay) {renderTextRuns(); renderPendingTextEdits(); if (activeReview) loadReviewPage().catch(() => {message.textContent = textWords[lang].resultError;});} }
function showPage() { if (activeReview) {$('#page-label').textContent = `${textWords[lang].reviewPage} ${reviewIndex + 1} ${words[lang].of} ${reviewPages.length}`; $('#previous').disabled = reviewIndex <= 0; $('#next').disabled = reviewIndex >= reviewPages.length - 1; return;} $('#page-label').textContent = `${words[lang].page} ${page} ${words[lang].of} ${count}`; $('#previous').disabled = page <= 1; $('#next').disabled = page >= count; }
language.addEventListener('change', () => {lang = language.value; localStorage.setItem('i-love-open-converter-language',lang); translate();});
if (textRunOverlay) {
  $('#mode-add-content').addEventListener('click', () => setEditorMode('add'));
  $('#mode-existing-text').addEventListener('click', () => setEditorMode('existing'));
  $('#queue-replacement').addEventListener('click', () => queueTextEdit(replacementText.value));
  $('#queue-removal').addEventListener('click', () => queueTextEdit(''));
  applyTextEditsButton.addEventListener('click', submitTextEdits);
  $('#clear-text-edits').addEventListener('click', () => {
    pendingTextEdits.clear();
    selectedRun = null;
    selectedTextPanel.hidden = true;
    textEditMessage.textContent = '';
    renderPendingTextEdits();
    renderTextRuns();
  });
}
function rectangle() { return controls.map(input => Number(input.value)); }
function draw() {
  const [left,top,right,bottom] = rectangle(), kind = $('#kind').value, color = $('#color').value;
  const valid = controls.every(el => el.validity.valid && el.value !== '') && left < right && top < bottom;
  selection.hidden = !valid; if (!valid) return false;
  Object.assign(selection.style,{left:`${left}%`,top:`${top}%`,width:`${right-left}%`,height:`${bottom-top}%`,borderColor:color,borderRadius:kind === 'shape' && $('#shape').value === 'ellipse' ? '50%' : '0',color});
  const text = $('#edit-preview-text'); text.textContent = ['text','note'].includes(kind) ? $('#text').value : '';
  text.style.fontFamily = {helv:'Converter Sans',tiro:'Converter Serif',cour:'Converter Mono'}[$('#font').value];
  text.style.fontSize = `${$('#font-size').value}px`;
  $('#edit-preview-image').hidden = kind !== 'image' || !overlayUrl;
  return true;
}
function mode() { const kind = $('#kind').value; $('#text-field').hidden = !['text','note'].includes(kind); $('#image-field').hidden = kind !== 'image'; $('#shape-field').hidden = kind !== 'shape'; $('#font-field').hidden = kind !== 'text'; $('#size-field').hidden = kind !== 'text'; draw(); }
function textErrorMessage(code) {
  const messages = textWords[lang];
  if (code === 'pdf_password_required' || code === 'pdf_password_invalid') return lang === 'en' ? 'Unlock this PDF before editing it.' : 'Desbloqueie este PDF antes de editá-lo.';
  if (code === 'invalid_file') return words[lang].error;
  if (code === 'signed_document') return messages.signedJob;
  if (code === 'signature_state_unknown') return messages.signatureStateUnknown;
  if (code === 'tagged_document') return messages.tagged;
  if (code === 'unsafe_selection') return messages.unsafe;
  if (code === 'stale_selection') return messages.stale;
  if (code === 'unsupported_font') return messages.unsupportedFont;
  if (code === 'replacement_too_wide') return messages.wide;
  if (code === 'too_many_text_runs') return messages.tooMany;
  if (code === 'verification_failed') return messages.verification;
  return code ? messages.resultError : words[lang].resultError;
}
function runReasonMessage(run) {
  const map = {
    signed_document: textWords[lang].signed,
    signature_state_unknown: textWords[lang].signatureStateUnknown,
    tagged_document: textWords[lang].tagged,
    overlapping_text: textWords[lang].blocked,
    overlapping_image: textWords[lang].blocked,
    overlapping_drawing: textWords[lang].blocked,
    overlapping_annotation: textWords[lang].blocked,
    overlapping_form_field: textWords[lang].blocked,
    overlapping_link: textWords[lang].blocked,
    unsupported_page_structure: textWords[lang].blocked,
    unsupported_text_direction: textWords[lang].blocked,
    unsupported_text_geometry: textWords[lang].blocked,
    unsupported_text_rendering: textWords[lang].blocked,
    unsupported_font: textWords[lang].fontUnsupported,
    text_run_too_long: textWords[lang].tooLong,
  };
  return map[run.reason] || textWords[lang].blocked;
}
function renderTextRuns() {
  if (!textRunList || !textRunOverlay) return;
  if (editorMode !== 'existing') {
    textRunOverlay.hidden = true;
    textRunOverlay.replaceChildren();
    return;
  }
  textRunList.replaceChildren();
  textRunOverlay.replaceChildren();
  const data = pageTextRuns;
  for (const run of data.runs || []) {
    if (run.rectangle) {
      const hit = document.createElement('button');
      hit.type = 'button';
      hit.className = 'text-run-hitbox';
      hit.dataset.index = String(run.index);
      hit.style.left = `${run.rectangle[0] * 100}%`;
      hit.style.top = `${run.rectangle[1] * 100}%`;
      hit.style.width = `${(run.rectangle[2] - run.rectangle[0]) * 100}%`;
      hit.style.height = `${(run.rectangle[3] - run.rectangle[1]) * 100}%`;
      hit.setAttribute('aria-label', `${textWords[lang].select} ${run.text}`);
      hit.title = run.text;
      hit.disabled = !run.can_delete;
      hit.addEventListener('click', () => selectTextRun(run.index));
      textRunOverlay.append(hit);
    }
    const item = document.createElement('li');
    item.className = 'text-run-item';
    const select = document.createElement('button');
    select.type = 'button';
    select.className = 'secondary-button text-run-choice';
    select.dataset.index = String(run.index);
    select.textContent = `${run.text}${run.can_replace ? '' : run.can_delete ? ` (${textWords[lang].remove})` : ` (${runReasonMessage(run)})`}`;
    select.disabled = !run.can_delete;
    select.addEventListener('click', () => selectTextRun(run.index));
    item.append(select);
    textRunList.append(item);
  }
  textRunOverlay.hidden = !data.runs?.some(run => run.rectangle && run.can_delete);
  const allRuns = data.runs || [];
  if (data.status === 'no_text') {
    textEditMessage.textContent = textWords[lang].noText;
    scanNextSteps.hidden = false;
  } else if (data.status === 'too_many_runs') {
    textEditMessage.textContent = textWords[lang].tooMany;
  } else if (allRuns.some(run => run.reason === 'signed_document')) {
    textEditMessage.textContent = textWords[lang].signed;
  } else if (allRuns.some(run => run.reason === 'signature_state_unknown')) {
    textEditMessage.textContent = textWords[lang].signatureStateUnknown;
  } else if (allRuns.some(run => run.reason === 'tagged_document')) {
    textEditMessage.textContent = textWords[lang].tagged;
  } else if (!allRuns.some(run => run.can_delete)) {
    textEditMessage.textContent = textWords[lang].allUnsupported;
  } else {
    textEditMessage.textContent = '';
  }
  if (data.status !== 'no_text') {
    scanNextSteps.hidden = !(allRuns.length > 0 && allRuns.every(run => run.reason === 'overlapping_image'));
  }
  renderPendingTextEdits();
}
function selectTextRun(index) {
  if (editorMode !== 'existing' || activeReview) return;
  selectedRun = pageTextRuns.runs?.find(run => run.index === index) || null;
  if (!selectedRun) return;
  const existing = pendingTextEdits.get(`${page}:${index}`);
  selectedTextPanel.hidden = !selectedRun.can_delete;
  $('#selected-text-source').textContent = selectedRun.text;
  replacementText.value = existing ? existing.text : selectedRun.text;
  $('#queue-replacement').disabled = !selectedRun.can_replace;
  $('#queue-removal').disabled = !selectedRun.can_delete;
  if (selectedRun.reason) textEditMessage.textContent = runReasonMessage(selectedRun);
  textRunOverlay.querySelectorAll('.text-run-hitbox').forEach(button => {
    button.classList.toggle('selected', Number(button.dataset.index) === index);
  });
  textRunList.querySelectorAll('.text-run-choice').forEach(button => {
    button.classList.toggle('selected', Number(button.dataset.index) === index);
  });
}
function renderPendingTextEdits() {
  if (!pendingTextList) return;
  pendingTextList.replaceChildren();
  for (const [key, item] of pendingTextEdits) {
    const row = document.createElement('li');
    const summary = document.createElement('span');
    const pageLabel = lang === 'en' ? `Page ${item.page}` : `Página ${item.page}`;
    const resultLabel = item.text ? `→ ${item.text}` : textWords[lang].deleted;
    summary.textContent = `${pageLabel}: ${item.originalText} ${resultLabel}`;
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'secondary-button';
    remove.textContent = textWords[lang].clear;
    remove.setAttribute('aria-label', `${textWords[lang].clear}: ${item.originalText}`);
    remove.addEventListener('click', () => {
      pendingTextEdits.delete(key);
      renderPendingTextEdits();
      if (selectedRun && `${page}:${selectedRun.index}` === key) selectTextRun(selectedRun.index);
    });
    row.append(summary, remove);
    pendingTextList.append(row);
  }
  applyTextEditsButton.disabled = pendingTextEdits.size === 0 || activeReview;
  $('#clear-text-edits').disabled = pendingTextEdits.size === 0 || activeReview;
  applyTextEditsButton.textContent = `${textWords[lang].apply} (${pendingTextEdits.size} ${textWords[lang].pending})`;
}
function queueTextEdit(text) {
  if (!selectedRun) { textEditMessage.textContent = textWords[lang].select; return; }
  if (text !== '' && text === selectedRun.text) { textEditMessage.textContent = textWords[lang].unchanged; return; }
  const key = `${page}:${selectedRun.index}`;
  if (!pendingTextEdits.has(key) && pendingTextEdits.size >= 50) { textEditMessage.textContent = textWords[lang].tooManyChanges; return; }
  pendingTextEdits.set(key, {page, index:selectedRun.index, text, originalText:selectedRun.text});
  textEditMessage.textContent = text === '' ? textWords[lang].removed : textWords[lang].queued;
  renderPendingTextEdits();
}
async function loadTextRuns(current = generation) {
  if (!file.files.length || !textRunOverlay) return;
  pageTextRuns = {runs:[]};
  selectedRun = null;
  selectedTextPanel.hidden = true;
  $('#queue-replacement').disabled = true;
  $('#queue-removal').disabled = true;
  textRunList.replaceChildren();
  textRunOverlay.replaceChildren();
  textRunOverlay.hidden = true;
  message.textContent = words[lang].loading;
  previewReady = false;
  $('#submit').disabled = true;
  const body = new FormData();
  body.append('files', file.files[0]);
  body.append('page', String(page));
  try {
    const response = await fetch('/api/pdf/text-runs', {method:'POST', body});
    const data = await response.json();
    if (!response.ok) throw Object.assign(new Error(), {code:data.error?.code || data.detail?.error?.code});
    if (current !== generation || activeReview || editorMode !== 'existing') return;
    pageTextRuns = data;
    preview.src = `data:image/png;base64,${data.preview}`;
    preview.parentElement.style.visibility = '';
    previewReady = true;
    $('#submit').disabled = false;
    message.textContent = '';
    showPage();
    renderTextRuns();
  } catch (error) {
    if (current === generation) {
      textEditMessage.textContent = textErrorMessage(error.code);
      message.textContent = '';
      scanNextSteps.hidden = true;
    }
  }
}
function setEditorMode(nextMode) {
  if (!textRunOverlay || activeReview) return;
  const current = ++generation;
  editorMode = nextMode;
  $('#add-content-controls').hidden = nextMode !== 'add';
  $('#existing-text-controls').hidden = nextMode !== 'existing';
  $('#mode-add-content').setAttribute('aria-pressed', String(nextMode === 'add'));
  $('#mode-existing-text').setAttribute('aria-pressed', String(nextMode === 'existing'));
  textRunOverlay.hidden = nextMode !== 'existing';
  if (nextMode === 'existing') loadTextRuns(current);
  else {
    selectedRun = null;
    selectedTextPanel.hidden = true;
    textRunOverlay.replaceChildren();
    if (!previewReady && file.files.length) showPreview(current);
  }
}
function readErrorCode(data) { return data?.error?.code || data?.detail?.error?.code || ''; }
async function loadReviewPage() {
  if (!activeReview || !reviewJobId || !reviewPages.length) return;
  const reviewPage = reviewPages[reviewIndex];
  page = reviewPage;
  showPage();
  message.textContent = words[lang].loading;
  const response = await fetch(`/api/jobs/${reviewJobId}/preview?page=${reviewPage}`);
  if (!response.ok) {
    let data = {};
    try { data = await response.json(); } catch {}
    throw Object.assign(new Error(), {code:readErrorCode(data)});
  }
  const blob = await response.blob();
  const nextUrl = URL.createObjectURL(blob);
  if (imageUrl) URL.revokeObjectURL(imageUrl);
  imageUrl = nextUrl;
  preview.src = nextUrl;
  await preview.decode();
  reviewedPages.add(reviewPage);
  message.textContent = '';
  const done = reviewedPages.size === reviewPages.length;
  $('#download').hidden = !done;
  $('#download').href = `/api/jobs/${reviewJobId}/download`;
  $('#review-text').hidden = false;
  $('#review-text').textContent = done ? textWords[lang].reviewDone : `${textWords[lang].review} ${reviewIndex + 1}/${reviewPages.length}`;
}
async function submitTextEdits() {
  if (pendingTextEdits.size === 0 || !file.files.length || file.disabled || activeReview) return;
  const changes = Array.from(pendingTextEdits.values(), item => ({page:item.page, run_index:item.index, text:item.text}));
  const changedPages = [...new Set(changes.map(item => item.page))].sort((a,b) => a-b);
  const body = new FormData();
  body.append('files', file.files[0]);
  body.append('operation', 'pdf.edit_text');
  body.append('options', JSON.stringify({changes, language:lang}));
  applyTextEditsButton.disabled = true;
  file.disabled = true;
  language.disabled = true;
  $('#previous').disabled = true;
  $('#next').disabled = true;
  message.textContent = textWords[lang].working;
  try {
    const response = await fetch('/api/jobs', {method:'POST', body});
    const job = await response.json();
    if (!response.ok) throw Object.assign(new Error(), {code:readErrorCode(job)});
    while (true) {
      await new Promise(resolve => setTimeout(resolve, 800));
      const statusResponse = await fetch(job.status_url);
      const state = await statusResponse.json();
      if (!statusResponse.ok || state.state === 'failed') throw Object.assign(new Error(), {code:readErrorCode(state)});
      if (state.state === 'succeeded') break;
    }
    activeReview = true;
    reviewJobId = job.job_id;
    reviewPages = changedPages;
    reviewIndex = 0;
    reviewedPages = new Set();
    editorMode = 'review';
    $('#edit-modes').hidden = true;
    $('#add-content-controls').hidden = true;
    $('#existing-text-controls').hidden = false;
    textRunList.hidden = true;
    selectedTextPanel.hidden = true;
    $('#text-edit-message').hidden = true;
    $('#pending-text-edits').hidden = true;
    $('#apply-text-edits').hidden = true;
    $('#clear-text-edits').hidden = true;
    textRunOverlay.hidden = true;
    $('#review-text').hidden = false;
    $('#download').hidden = true;
    await loadReviewPage();
    renderPendingTextEdits();
  } catch (error) {
    message.textContent = textErrorMessage(error.code) || textWords[lang].resultError;
  } finally {
    file.disabled = false;
    language.disabled = false;
    $('#previous').disabled = false;
    $('#next').disabled = false;
    if (!activeReview) renderPendingTextEdits();
    showPage();
  }
}
editor.addEventListener('input', () => {download.hidden = true; mode();});
image.addEventListener('change', () => {if (overlayUrl) URL.revokeObjectURL(overlayUrl); if (canvas) {canvas.getContext('2d').clearRect(0,0,canvas.width,canvas.height); drawn = false;} overlayUrl = image.files.length ? URL.createObjectURL(image.files[0]) : null; $('#edit-preview-image').src = overlayUrl || ''; mode();});
if (canvas) {
  const context = canvas.getContext('2d'); context.strokeStyle = '#151515'; context.lineWidth = 3; context.lineCap = 'round';
  const point = event => {const bounds = canvas.getBoundingClientRect(); return [(event.clientX-bounds.left)*canvas.width/bounds.width,(event.clientY-bounds.top)*canvas.height/bounds.height];};
  canvas.addEventListener('pointerdown', event => {if (file.disabled) return; event.preventDefault(); download.hidden = true; image.value = ''; canvas.setPointerCapture(event.pointerId); const [x,y] = point(event); context.beginPath(); context.moveTo(x,y); context.lineTo(x+0.01,y); context.stroke(); drawn = true; overlayUrl = canvas.toDataURL('image/png'); $('#edit-preview-image').src = overlayUrl; mode();});
  canvas.addEventListener('pointermove', event => {if (!canvas.hasPointerCapture(event.pointerId)) return; const [x,y] = point(event); context.lineTo(x,y); context.stroke(); overlayUrl = canvas.toDataURL('image/png'); $('#edit-preview-image').src = overlayUrl; mode();});
  $('#clear-signature').addEventListener('click', () => {download.hidden = true; context.clearRect(0,0,canvas.width,canvas.height); drawn = false; overlayUrl = image.files.length ? URL.createObjectURL(image.files[0]) : null; $('#edit-preview-image').src = overlayUrl || ''; mode();});
}
async function showPreview(current) { message.textContent = words[lang].loading; previewReady = false; $('#submit').disabled = true; preview.parentElement.style.visibility = 'hidden'; const body = new FormData(); body.append('files',file.files[0]); body.append('page',String(page)); try {const response = await fetch('/api/pdf/preview',{method:'POST',body}); if (!response.ok) throw new Error(); const blob = await response.blob(); if (current !== generation) return; const nextUrl = URL.createObjectURL(blob); const nextImage = new Image(); nextImage.src = nextUrl; try {await nextImage.decode();} catch (error) {URL.revokeObjectURL(nextUrl); throw error;} if (current !== generation) {URL.revokeObjectURL(nextUrl); return;} if (imageUrl) URL.revokeObjectURL(imageUrl); imageUrl = nextUrl; preview.src = imageUrl; preview.parentElement.style.visibility = ''; previewReady = true; $('#submit').disabled = false; message.textContent = ''; showPage();} catch {if (current === generation) message.textContent = words[lang].error;} }
file.addEventListener('change', async () => {const current = ++generation; editor.hidden = true; download.hidden = true; activeReview = false; reviewJobId = null; reviewPages = []; reviewedPages = new Set(); pendingTextEdits.clear(); selectedRun = null; pageTextRuns = []; editorMode = 'add'; if (textRunOverlay) {$('#edit-modes').hidden = false; $('#existing-text-controls').hidden = true; $('#add-content-controls').hidden = false; textRunList.hidden = false; $('#review-text').hidden = true; $('#text-edit-message').hidden = false; scanNextSteps.hidden = true; renderPendingTextEdits();} page = 1; count = 0; if (imageUrl) {URL.revokeObjectURL(imageUrl); imageUrl = null; preview.removeAttribute('src');} if (!file.files.length) return; message.textContent = words[lang].loading; const body = new FormData(); body.append('files',file.files[0]); try {const response = await fetch('/api/pdf/pages',{method:'POST',body}); const data = await response.json(); if (!response.ok) throw Object.assign(new Error(),{code:readErrorCode(data)}); if (current !== generation) return; count = data.page_count; $('#filename').textContent = file.files[0].name; editor.hidden = false; mode(); if (textRunOverlay && $('#mode-add-content').hidden) setEditorMode('existing'); else await showPreview(current);} catch (error) {if (current === generation) message.textContent = error.code ? textErrorMessage(error.code) : words[lang].error;} });
for (const [id,delta] of [['previous',-1],['next',1]]) $(`#${id}`).addEventListener('click', () => {download.hidden = true; if (activeReview) {reviewIndex = Math.max(0,Math.min(reviewPages.length - 1,reviewIndex + delta)); loadReviewPage().catch(error => {message.textContent = textErrorMessage(error.code);}); return;} page += delta; showPage(); const current = ++generation; if (editorMode === 'existing') loadTextRuns(current); else showPreview(current);});
editor.addEventListener('submit', async event => {
  event.preventDefault(); if (editorMode !== 'add' || activeReview || !previewReady || file.disabled || $('#submit').disabled) return; const kind = $('#kind').value;
  if (!draw() || (['text','note'].includes(kind) && !$('#text').value.trim()) || (kind === 'image' && !image.files.length && !drawn) || (kind === 'text' && !$('#font-size').validity.valid)) {message.textContent = words[lang].invalid; return;}
  const options = {kind,page,rectangle:rectangle().map(n => n/100),color:$('#color').value,text:$('#text').value,font:$('#font').value,font_size:Number($('#font-size').value),shape:$('#shape').value};
  $('#submit').disabled = true;
  const body = new FormData(); body.append('files',file.files[0]); if (kind === 'image') {const signature = drawn ? await new Promise(resolve => canvas.toBlob(resolve,'image/png')) : image.files[0]; if (!signature) {message.textContent = words[lang].error; $('#submit').disabled = false; return;} body.append('files',signature,drawn ? 'signature.png' : signature.name);} body.append('operation',isSign ? 'pdf.sign' : 'pdf.edit'); body.append('options',JSON.stringify(options));
  file.disabled = true; language.disabled = true; editor.querySelectorAll('input,select,button').forEach(el => {el.disabled = true;}); download.hidden = true; message.textContent = words[lang].working;
  try {const response = await fetch('/api/jobs',{method:'POST',body}); const job = await response.json(); if (!response.ok) throw new Error(); while (true) {await new Promise(resolve => setTimeout(resolve,800)); const response = await fetch(job.status_url); const state = await response.json(); if (!response.ok || state.state === 'failed') throw new Error(); if (state.state === 'succeeded') {download.href = state.download_url; download.hidden = false; message.textContent = words[lang].done; break;}}} catch {message.textContent = words[lang].error;} finally {file.disabled = false; language.disabled = false; editor.querySelectorAll('input,select,button').forEach(el => {el.disabled = false;}); showPage();}
});
translate(); mode();
