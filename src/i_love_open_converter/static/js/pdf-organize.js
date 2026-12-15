const primary = document.querySelector('#primary');
const secondary = document.querySelector('#secondary');
const primaryPassword = document.querySelector('#primary-password');
const secondaryPassword = document.querySelector('#secondary-password');
const editor = document.querySelector('#editor');
const list = document.querySelector('#pages');
const message = document.querySelector('#message');
const download = document.querySelector('#download');
const submit = document.querySelector('#submit');
const language = document.querySelector('#language');
let lang = localStorage.getItem('i-love-open-converter-language') === 'pt-BR' ? 'pt-BR' : 'en';
let pages = [];
let files = [];
let revision = 0, secondaryCount = 0;
let selectedPrimaryFile = null, selectedSecondaryFile = null;
const words = { 'pt-BR': {page:'Página',up:'Subir',down:'Descer',remove:'Remover',loading:'Lendo PDF…',error:'Não foi possível ler ou processar o PDF. Confira os arquivos e tente novamente.',passwordRequired:'Informe a senha deste PDF.',passwordInvalid:'A senha informada não foi aceita. Confira e tente novamente.',handoffExpired:'A senha temporária expirou. Envie os arquivos novamente para continuar.',empty:'Mantenha pelo menos uma página.',queued:'Processando…',done:'Seu PDF está pronto.'}, en:{page:'Page',up:'Move up',down:'Move down',remove:'Remove',loading:'Reading PDF…',error:'Could not read or process the PDF. Check your files and try again.',passwordRequired:'Enter this PDF password.',passwordInvalid:'The password was not accepted. Check it and try again.',handoffExpired:'The temporary password expired. Upload the files again to continue.',empty:'Keep at least one page.',queued:'Processing…',done:'Your PDF is ready.'} };
function localize() {
  language.value = lang; document.documentElement.lang = lang;
  document.querySelectorAll('[data-pt][data-en]').forEach(el => { el.textContent = lang === 'en' ? el.dataset.en : el.dataset.pt; });
  render();
}
language.addEventListener('change', () => { lang = language.value; localStorage.setItem('i-love-open-converter-language', lang); localize(); });
function render() {
  list.replaceChildren();
  pages.forEach((page, index) => {
    const li = document.createElement('li');
    const label = document.createElement('span'); label.textContent = `${files[page[0]-1].name} — ${words[lang].page} ${page[1]} `; li.append(label);
    for (const [key, delta] of [['up',-1],['down',1],['remove',0]]) {
      const button = document.createElement('button'); button.type = 'button'; button.textContent = words[lang][key];
      button.setAttribute('aria-label', `${words[lang][key]} ${label.textContent}`);
      button.disabled = (delta === -1 && index === 0) || (delta === 1 && index === pages.length - 1);
      button.addEventListener('click', () => {
        const nextIndex = delta ? index + delta : Math.min(index, pages.length - 2);
        if (delta) [pages[index],pages[nextIndex]] = [pages[nextIndex],pages[index]];
        else pages.splice(index,1);
        download.hidden = true; message.textContent = ''; render();
        const row = list.children[nextIndex];
        const nextButton = row?.querySelectorAll('button')[delta ? (delta < 0 ? 0 : 1) : 2];
        if (nextButton && !nextButton.disabled) nextButton.focus();
        else row?.querySelector('button:not(:disabled)')?.focus();
      });
      li.append(button);
    }
    list.append(li);
  });
}
async function addFile(file, isPrimary, preserve = false) {
  const current = ++revision;
  if (isPrimary && !preserve) { files = []; pages = []; secondary.value = ''; secondaryPassword.value = ''; selectedSecondaryFile = null; secondaryCount = 0; document.querySelector('#insert-options').hidden = true; editor.hidden = true; render(); }
  if (!file) return;
  message.textContent = words[lang].loading; submit.disabled = true; download.hidden = true;
  const body = new FormData(); body.append('files',file); body.append('password',(isPrimary ? primaryPassword : secondaryPassword).value);
  try {
    const response = await fetch('/api/pdf/pages',{method:'POST',body}); const result = await response.json();
    if (!response.ok) {const error = new Error(result.error?.code || 'invalid_file'); error.fileIndex = result.error?.file_index; throw error;}
    if (current !== revision) return;
    if (isPrimary && preserve && files[0]) files[0] = file;
    else if (isPrimary) {files = [file]; for (let n=1;n<=result.page_count;n++) pages.push([1,n]);}
    else if (preserve && files[1]) {files[1] = file; secondaryCount = result.page_count;}
    else {pages = pages.filter(p => p[0] === 1); files = [files[0],file]; secondaryCount = result.page_count; document.querySelector('#insert-ranges').value = secondaryCount === 1 ? '1' : `1-${secondaryCount}`; document.querySelector('#insert-position').value = pages.length + 1; document.querySelector('#insert-options').hidden = false;}
    editor.hidden = false; message.textContent = ''; render();
  } catch (error) { if (current === revision) { message.textContent = error.message === 'pdf_password_required' ? words[lang].passwordRequired : error.message === 'pdf_password_invalid' ? words[lang].passwordInvalid : words[lang].error; (isPrimary ? primaryPassword : secondaryPassword).focus(); } }
  finally { if (current === revision) submit.disabled = false; }
}
primary.addEventListener('change', () => {const file = primary.files[0] || null; if (selectedPrimaryFile && file !== selectedPrimaryFile) primaryPassword.value = ''; selectedPrimaryFile = file; addFile(file,true);});
secondary.addEventListener('change', () => {const file = secondary.files[0] || null; if (selectedSecondaryFile && file !== selectedSecondaryFile) secondaryPassword.value = ''; selectedSecondaryFile = file; addFile(file,false);});
primaryPassword.addEventListener('change', () => {if (primary.files[0]) addFile(primary.files[0],true,true);});
secondaryPassword.addEventListener('change', () => {if (secondary.files[0]) addFile(secondary.files[0],false,true);});
document.querySelector('#insert').addEventListener('click', () => {
  const base = pages.filter(item => item[0] === 1), position = Number(document.querySelector('#insert-position').value), selected = [], used = new Set();
  const parts = document.querySelector('#insert-ranges').value.split(',');
  for (const part of parts) {const match = part.match(/^\s*(\d+)(?:\s*-\s*(\d+))?\s*$/); if (!match) {message.textContent = words[lang].error; return;} const first = Number(match[1]), last = Number(match[2] || match[1]); if (first < 1 || last < first || last > secondaryCount) {message.textContent = words[lang].error; return;} for (let n=first;n<=last;n++) {if (used.has(n)) {message.textContent = words[lang].error; return;} used.add(n); selected.push([2,n]);}}
  if (!Number.isInteger(position) || position < 1 || position > base.length + 1 || !selected.length) {message.textContent = words[lang].error; return;}
  pages = [...base.slice(0,position-1),...selected,...base.slice(position-1)]; download.hidden = true; message.textContent = ''; render();
});
submit.addEventListener('click', async () => {
  if (!pages.length) { message.textContent = words[lang].empty; return; }
  const body = new FormData(); body.append('operation','pdf.organize'); body.append('options',JSON.stringify({pages})); files.forEach(file => body.append('files',file)); files.forEach((_, index) => body.append('pdf_passwords',(index === 0 ? primaryPassword : secondaryPassword).value));
  submit.disabled = true; primary.disabled = true; secondary.disabled = true; language.disabled = true; document.querySelectorAll('#insert-options input,#insert-options button').forEach(el => {el.disabled = true;});
  list.querySelectorAll('button').forEach(button => { button.disabled = true; });
  download.hidden = true; message.textContent = words[lang].queued;
  try {
    const response = await fetch('/api/jobs',{method:'POST',body}); const job = await response.json(); if (!response.ok) {const error = new Error(job.error?.code || 'invalid_file'); error.fileIndex = job.error?.file_index; throw error;}
    primaryPassword.value = ''; secondaryPassword.value = '';
    while (true) { await new Promise(resolve => setTimeout(resolve,800)); const result = await fetch(job.status_url); const state = await result.json(); if (!result.ok) throw new Error(); if (state.state === 'failed') {const error = new Error(state.error?.code || 'invalid_file'); throw error;} if (state.state === 'succeeded') { download.href = state.download_url; download.hidden = false; message.textContent = words[lang].done; break; } }
  } catch (error) { message.textContent = error.message === 'pdf_password_required' ? words[lang].passwordRequired : error.message === 'pdf_password_invalid' ? words[lang].passwordInvalid : error.message === 'credential_handoff_expired' ? words[lang].handoffExpired : words[lang].error; if (error.fileIndex === 1) secondaryPassword.focus(); else if (error.message === 'pdf_password_required' || error.message === 'pdf_password_invalid') primaryPassword.focus(); } finally { submit.disabled = false; primary.disabled = false; secondary.disabled = false; language.disabled = false; document.querySelectorAll('#insert-options input,#insert-options button').forEach(el => {el.disabled = false;}); render(); }
});
localize();
