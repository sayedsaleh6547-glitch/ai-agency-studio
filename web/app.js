const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
let STATUS = {};

function toast(msg, ms = 2600) {
  const t = document.createElement('div');
  t.className = 'toast'; t.textContent = msg; document.body.appendChild(t);
  setTimeout(() => t.remove(), ms);
}

async function api(path, method = 'GET', body) {
  const opt = { method, headers: {} };
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  const ct = r.headers.get('content-type') || '';
  if (!ct.includes('json')) return r;
  const j = await r.json();
  if (!r.ok) throw new Error(j.detail || j.error || 'خطأ ' + r.status);
  return j;
}

function go(r) {
  location.hash = r;
}

function route() {
  const r = (location.hash || '#home').slice(1);
  $$('main section').forEach(s => s.classList.add('hide'));
  const el = $('#s-' + r) || $('#s-home');
  el.classList.remove('hide');
  $$('nav a').forEach(a => a.classList.toggle('on', a.dataset.r === r));
  window.scrollTo({ top: 0 });
  if (r === 'agent') { loadApprovals(); loadSkills(); loadSched(); agMon(); agWs(); }
  if (r === 'money') loadMoney();
  if (r === 'crm') loadCrm();
  if (r === 'settings') loadSettings();
  if (r === 'leads') loadSavedLeads();
}
window.addEventListener('hashchange', route);

/* ---------------- boot ---------------- */
async function boot() {
  try { STATUS = await api('/api/status'); } catch (e) { console.error(e); }
  const b = STATUS.brain === 'cloud';
  $('#brainPill').textContent = b ? 'ذكاء سحابي' : 'دماغ محلي';
  $('#brainPill').className = 'pill ' + (b ? 'ok' : '');
  const pv = STATUS.providers || {};
  const on = Object.entries(pv).filter(([, v]) => v).map(([k]) => k).join(' · ') || 'لا يوجد';
  $('#statusBox').innerHTML = `
    <div class="kv"><span>الموديلات المتصلة</span><b>${esc(on)}</b></div>
    <div class="kv"><span>الكاش</span><b>${STATUS.cache?.entries ?? 0} عنصر</b></div>
    <div class="kv"><span>عملاء في القاعدة</span><b>${STATUS.counts?.leads ?? 0}</b></div>
    <div class="kv"><span>نسخة مجانية 100%</span><b>شغالة</b></div>`;

  const c = STATUS.countries || {};
  $('#ldCountry').innerHTML = Object.entries(c).map(([k, v]) => `<option value="${k}">${esc(v.name)}</option>`).join('');
  fillCities();
  $('#ldSector').innerHTML = Object.entries(STATUS.sectors || {}).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
  const dsel = Object.entries(STATUS.tts?.dialects || {}).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
  $('#vdDialect').innerHTML = dsel;
  $('#pDialect').innerHTML = dsel;
  await loadChat();
  await loadLatest();
  loadMemory();
}

function fillCities() {
  const c = (STATUS.countries || {})[$('#ldCountry').value] || { cities: [] };
  $('#ldCity').innerHTML = c.cities.map(x => `<option value="${x}">${esc(x)}</option>`).join('');
}

/* ---------------- chat ---------------- */
let chatVoice = false;
async function loadChat() {
  const { messages } = await api('/api/history');
  const box = $('#chatBox');
  box.innerHTML = '';
  if (!messages.length) {
    box.innerHTML = `<div class="msg ai">أهلاً 👋 اكتب أي طلب: «اعمل إعلان لمطعم مشويات» أو «عايز عملاء في دبي».</div>`;
    return;
  }
  messages.forEach(m => addMsg(m.content, m.role === 'user' ? 'me' : 'ai'));
  box.scrollTop = box.scrollHeight;
}
function fmt(text) {
  return esc(text).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/\n/g, '<br>');
}
function addMsg(text, cls) {
  const d = document.createElement('div');
  d.className = 'msg ' + cls;
  d.innerHTML = cls === 'ai' ? fmt(text) : esc(text).replace(/\n/g, '<br>');
  $('#chatBox').appendChild(d);
  $('#chatBox').scrollTop = $('#chatBox').scrollHeight;
  return d;
}
let audioEl = null;
async function sendChat() {
  const inp = $('#chatInput');
  const text = inp.value.trim();
  if (!text) return;
  inp.value = '';
  addMsg(text, 'me');
  const wait = addMsg('…', 'ai');
  wait.innerHTML = '<span class="spin"></span>';
  try {
    const r = await api('/api/chat', 'POST', { text, voice: chatVoice });
    wait.innerHTML = fmt(r.reply);
    if (r.audio) { play(r.audio); }
    $('#chatMeta').textContent = `من ${r.provider || '—'} · ${r.ms || 0}ms${r.cached ? ' · من الكاش ⚡' : ''}`;
  } catch (e) {
    wait.textContent = 'مشكلة: ' + e.message;
  }
  $('#chatBox').scrollTop = $('#chatBox').scrollHeight;
}
function play(url) {
  if (!url) return;
  if (audioEl) { audioEl.pause(); }
  audioEl = new Audio(url);
  audioEl.play().catch(() => { });
}

/* mic */
let rec = null, recording = false;
function toggleMic() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { toast('المتصفح ده مش بيدعم المايك — استخدم Chrome'); return; }
  if (recording) { rec.stop(); return; }
  rec = new SR();
  rec.lang = 'ar-EG'; rec.interimResults = true; rec.continuous = false;
  rec.onresult = (e) => {
    let t = '';
    for (let i = e.resultIndex; i < e.results.length; i++) t += e.results[i][0].transcript;
    $('#chatInput').value = t;
  };
  rec.onend = () => { recording = false; $('#micBtn').classList.remove('rec'); if ($('#chatInput').value.trim()) sendChat(); };
  rec.onerror = () => { recording = false; $('#micBtn').classList.remove('rec'); };
  recording = true; $('#micBtn').classList.add('rec'); rec.start();
}

/* ---------------- leads ---------------- */
async function searchLeads() {
  const btn = $('#ldSearch'); btn.disabled = true; btn.innerHTML = '<span class="spin"></span>';
  $('#ldProg').classList.remove('hide');
  $('#ldOut').innerHTML = '';
  try {
    const r = await api('/api/leads/search', 'POST', {
      country: $('#ldCountry').value, city: $('#ldCity').value,
      sector: $('#ldSector').value, limit: +$('#ldLimit').value
    });
    renderLeads(r);
  } catch (e) { toast('فشل: ' + e.message); }
  btn.disabled = false; btn.textContent = 'ابحث';
  $('#ldProg').classList.add('hide');
}

function leadCard(l) {
  return `<div class="item">
    <div class="t"><span class="n">${esc(l.name)}</span><span class="score">${l.score}%</span></div>
    <div class="m">${esc(l.category || '')} · ${esc(l.city || '')} ${l.phone ? '· ' + esc(l.phone) : ''}</div>
    <div class="m">${esc(l.reason || '')}</div>
    <details><summary>الرسالة الجاهزة</summary>
      <div style="white-space:pre-wrap;font-size:13.5px" id="msg-${esc(l.id || l.oid)}">${esc(l.message || '')}</div>
      <div class="row" style="margin-top:8px">
        ${l.wa ? `<a href="${esc(l.wa)}" target="_blank"><button class="small teal">واتساب</button></a>` : ''}
        <button class="small ghost" onclick="copyText(${JSON.stringify(l.message || '').replace(/"/g, '&quot;')})">كوبي</button>
        ${l.website ? `<a href="${esc(l.website)}" target="_blank" class="muted">الموقع</a>` : ''}
        ${l.instagram ? `<a href="https://instagram.com/${esc(String(l.instagram).replace('@', ''))}" target="_blank" class="muted">إنستجرام</a>` : ''}
      </div></details>
  </div>`;
}
function renderLeads(r) {
  $('#ldOut').innerHTML = `<div class="card tight"><b>${r.count}</b> عميل في ${esc(r.city_ar || r.city)} — المصدر: ${esc(r.source)}</div>`
    + r.leads.map(leadCard).join('');
}
async function loadSavedLeads() {
  const { leads } = await api('/api/leads?limit=40');
  if (leads.length && !$('#ldOut').innerHTML.trim()) {
    $('#ldOut').innerHTML = `<div class="card tight muted">آخر ${leads.length} عميل محفوظين</div>` + leads.map(leadCard).join('');
  }
}
function copyText(t) {
  navigator.clipboard?.writeText(t).then(() => toast('اتنسخ ✅')).catch(() => toast('مش قادر أنسخ'));
}

/* ---------------- video ---------------- */
async function planVideo() {
  const idea = $('#vdIdea').value.trim();
  if (!idea) { toast('اكتب الفكرة الأول'); return; }
  const b = $('#vdPlanBtn'); b.disabled = true; b.innerHTML = '<span class="spin"></span>';
  try {
    const p = await api('/api/video/plan', 'POST', {
      idea, shots: +$('#vdShots').value, dialect: $('#vdDialect').value,
      style: $('#vdStyle').value, brand: $('#vdBrand').value, aspect: $('#vdAspect').value
    });
    $('#vdPlan').innerHTML = `<div class="card"><h3>${esc(p.title)}</h3>
      <p class="muted">${esc(p.style)} · ${esc(p.aspect)} · مخرج: ${esc(p.director?.provider || 'local')}</p>
      <div class="list">${p.shots.map(s => `<div class="item"><div class="t"><b>${s.index}. ${esc(s.kind)}</b><span class="badge">${s.duration}ث</span></div>
        <div class="m">${esc(s.subject)}</div>
        <div class="m">🎥 ${esc(s.camera)} · 💡 ${esc(s.lighting)}</div>
        <div class="m">🗣️ ${esc(s.narration || '')}</div></div>`).join('')}</div></div>`;
  } catch (e) { toast(e.message); }
  b.disabled = false; b.textContent = 'شوف خطة المشاهد';
}

async function renderVideo() {
  const idea = $('#vdIdea').value.trim();
  if (!idea) { toast('اكتب الفكرة الأول'); return; }
  const fileInput = $('#vdFiles');
  let uploads = [];
  if (fileInput.files.length) {
    const fd = new FormData();
    [...fileInput.files].forEach(f => fd.append('files', f));
    const up = await api('/api/upload', 'POST', fd);
    uploads = up.paths;
  }
  const btn = $('#vdGo'); btn.disabled = true; btn.innerHTML = '<span class="spin"></span>';
  $('#vdProg').classList.remove('hide');
  $('#vdOut').innerHTML = '';
  try {
    const { job } = await api('/api/video/render', 'POST', {
      idea, shots: +$('#vdShots').value, dialect: $('#vdDialect').value, style: $('#vdStyle').value,
      brand: $('#vdBrand').value, aspect: $('#vdAspect').value, uploads,
      use_stock: $('#vdStock').value === '1'
    });
    $('#vdMeta').textContent = 'Job: ' + job;
    pollJob(job, '#vdOut', '#vdProg');
  } catch (e) { toast(e.message); }
  btn.disabled = false; btn.textContent = 'أنتج الفيديو';
}

function pollJob(job, outSel, progSel) {
  const t0 = Date.now();
  const iv = setInterval(async () => {
    let j;
    try { j = await api('/api/job/' + job); } catch (e) { clearInterval(iv); return; }
    const p = j.progress || 0;
    const bar = $(progSel);
    if (bar) { bar.classList.remove('hide'); bar.querySelector('i').style.width = p + '%'; }
    if (j.status === 'done') {
      clearInterval(iv);
      const r = j.result_obj || {};
      $(outSel).innerHTML = `<div class="card">
        <h3>✅ ${esc(r.title || 'جاهز')}</h3>
        <video src="${esc(r.video)}" controls playsinline poster="${esc(r.thumb || '')}"></video>
        <div class="row" style="margin-top:10px">
          <a href="${esc(r.video)}" download><button class="small">تحميل MP4</button></a>
          ${r.srt ? `<a href="${esc(r.srt)}" download><button class="small ghost">الترجمة SRT</button></a>` : ''}
          <a href="${esc(r.shotlist || '#')}" target="_blank"><button class="small ghost">خطة المشاهد</button></a>
        </div>
        <p class="muted">مدة ${r.qc?.duration ?? '?'}ث · سطوع ${r.qc?.brightness ?? '?'} · جودة ${r.qc?.ok ? 'مقبولة ✅' : 'تحتاج مراجعة'}</p>
        <details><summary>سجل الإنتاج</summary><pre>${esc((r.log || []).join('\n'))}</pre></details></div>`;
      toast('الفيديو خلص 🎬');
      loadLatest();
    } else if (j.status === 'failed') {
      clearInterval(iv);
      $(outSel).innerHTML = `<div class="card"><b>فشل:</b> ${esc(j.error || '')}</div>`;
    } else if (Date.now() - t0 > 900000) { clearInterval(iv); toast('خد وقت طويل — راجع السجل'); }
  }, 2500);
}

/* ---------------- agent ---------------- */
let AG = { run: null, last: 0, timer: null };

function agPick(t) { $('#agGoal').value = t; $('#agGoal').focus(); }

async function agStart(goals) {
  $('#agState').textContent = 'بيخطط…';
  try {
    const r = goals ? await api('/api/agent/parallel', 'POST', { goals })
                    : await api('/api/agent/run', 'POST', { goal: $('#agGoal').value.trim() });
    const rid = r.run || (r.runs || [])[0];
    if (!rid) throw new Error('مفيش تشغيل');
    $('#agState').textContent = goals ? `شغّل ${goals.length} مهام متوازية` : '';
    agWatch(rid);
    if (goals) (r.runs || []).slice(1).forEach(x => setTimeout(() => agWatch(x, true), 800));
  } catch (e) { $('#agState').textContent = e.message; }
}

function agWatch(rid, quiet) {
  if (!quiet) { AG = { run: rid, last: 0, timer: null }; $('#agRunCard').style.display = ''; $('#agSteps').innerHTML = ''; }
  clearInterval(AG.timer);
  const tick = async () => {
    try {
      const r = await api(`/api/agent/run/${rid}?after=${AG.run === rid ? AG.last : 0}`);
      if (AG.run !== rid) return;
      AG.last = r.events.length ? r.events[r.events.length - 1].id : AG.last;
      renderRun(r);
      const st = r.run.status;
      if (st === 'done' || st === 'failed' || st === 'waiting_approval') {
        clearInterval(AG.timer);
        if (st === 'waiting_approval') loadApprovals();
      }
    } catch (e) { /* keep polling */ }
  };
  tick();
  AG.timer = setInterval(tick, 1400);
}

const TOOL_ICON = { browse: '🌐', click: '👆', type: '⌨️', search_web: '🔎', shell: '⌘', python: '🐍',
  write_file: '📝', write_report: '📄', read_file: '📖', find_leads: '🎯', make_video: '🎬',
  remember: '🧠', recall: '🧠', list_files: '📁' };

function evLine(e) {
  let out = {};
  try { out = JSON.parse(e.out || '{}'); } catch (_) { out = {}; }
  const icon = TOOL_ICON[e.tool] || '⚙️';
  const ms = e.ms ? `<span class="muted">${e.ms}ms</span>` : '';
  if (e.kind === 'start') return `<div class="item"><b>🎬 بدأ التشغيل</b><div class="m">${esc(out.steps || '')} خطوة · ${esc(out.provider || '')}</div></div>`;
  if (e.kind === 'parallel') return `<div class="item"><b>⚡ خطوات متوازية</b><div class="m">${esc(out.count || 2)} في نفس الوقت</div></div>`;
  if (e.kind === 'approval') return `<div class="item"><b>⏳ محتاج موافقتك</b><div class="m">${esc(e.tool)} · موافقة #${esc(out.approval_id || '')}</div></div>`;
  const title = out.title || out.url || out.path || out.clicked || out.typed || out.query || out.count || '';
  let extra = '';
  if (out.screenshot) extra = `<div style="margin-top:6px"><img src="${esc(out.screenshot)}" style="width:100%;border-radius:10px" loading="lazy"></div>`;
  if (out.text) extra += `<div class="m" style="margin-top:4px">${esc(String(out.text).slice(0, 180))}…</div>`;
  if (out.results && out.results.length) extra += `<div class="m">${out.results.slice(0, 3).map(r => '• ' + esc(r.title || '')).join('<br>')}</div>`;
  if (out.leads && out.leads.length) extra += `<div class="m">${out.leads.slice(0, 4).map(l => '• ' + esc(l.name || '')).join('<br>')}</div>`;
  if (out.preview) extra += `<div class="m">${esc(String(out.preview).slice(0, 200))}…</div>`;
  if (out.error) extra += `<div class="m" style="color:#ff8a8a">${esc(out.error)}</div>`;
  return `<div class="item"><div class="t"><b>${icon} ${esc(e.tool)}</b> ${ms}</div>
    <div class="m">${esc(String(title).slice(0, 120))}</div>${extra}</div>`;
}

function renderRun(r) {
  const st = r.run.status;
  const map = { running: 'شغّال…', done: 'خلص ✅', failed: 'فشل', waiting_approval: 'مستني موافقة ⏳' };
  $('#agPill').textContent = map[st] || st;
  $('#agPill').className = 'badge ' + (st === 'done' ? 'ok' : '');
  const box = $('#agSteps');
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  if (r.events.length) box.insertAdjacentHTML('beforeend', r.events.map(evLine).join(''));
  if (atBottom) box.scrollTop = box.scrollHeight;
  if (st === 'done' && r.run.result_obj && r.run.result_obj.steps) {
    const files = r.run.result_obj.steps.filter(s => s.summary && /\.(md|txt|csv|mp4|png)$/.test(s.summary));
    if (files.length) box.insertAdjacentHTML('beforeend',
      `<div class="item"><b>الملفات الناتجة</b>${files.map(f => `<div class="m">📎 <a href="/api/agent/workspace/file?path=${encodeURIComponent(f.summary)}" target="_blank">${esc(f.summary)}</a></div>`).join('')}</div>`);
  }
}

async function loadApprovals() {
  const { approvals } = await api('/api/agent/approvals');
  $('#agApprovals').innerHTML = approvals.length ? approvals.map(a => `<div class="item">
    <div class="t"><b>#${a.id} ${esc(a.title)}</b></div>
    <pre style="white-space:pre-wrap;font-size:12px">${esc((a.payload || '').slice(0, 400))}</pre>
    <button class="small" onclick="approve(${a.id})">موافقة وتنفيذ</button></div>`).join('')
    : '<span class="muted">مفيش حاجة معلّقة</span>';
}
async function approve(id) {
  await api('/api/agent/approve/' + id, 'POST', {});
  toast('تمت الموافقة'); loadApprovals(); agMon();
}

async function loadSkills() {
  const { skills } = await api('/api/agent/skills');
  $('#agSkills').innerHTML = skills.length ? skills.map(s => `<div class="item"><div class="t"><b>${esc(s.name)}</b>
    <button class="small ghost" onclick="runSkill(${s.id})">تشغيل</button></div>
    <div class="m">${esc(s.description || '')} · استُخدمت ${s.uses} مرة</div></div>`).join('')
    : '<span class="muted">مفيش مهارات لسه — أي مهمة تنجح بتتحفظ لوحدها</span>';
}
async function runSkill(id) {
  const r = await api(`/api/agent/skills/${id}/run`, 'POST', {});
  if (r.run) agWatch(r.run);
  toast('اتنفذت');
}

async function loadSched() {
  const { schedules } = await api('/api/agent/schedules');
  $('#agSched').innerHTML = schedules.length ? schedules.map(s => `<div class="item"><div class="t">
    <b>${esc(s.name)}</b><span class="badge ${s.enabled ? 'ok' : ''}">${s.enabled ? 'مفعّلة' : 'متوقفة'}</span></div>
    <div class="m">كل ${s.every_min} دقيقة · ${esc(s.task)}</div>
    <button class="small ghost" onclick="toggleSched(${s.id},${s.enabled ? 0 : 1})">${s.enabled ? 'إيقاف' : 'تشغيل'}</button></div>`).join('')
    : '<span class="muted">مفيش مهام مجدولة</span>';
}
async function toggleSched(id, en) { await api(`/api/agent/schedules/${id}/toggle`, 'POST', { enabled: !!en }); loadSched(); }
async function addSched() {
  await api('/api/agent/schedules', 'POST', {
    name: $('#scName').value || 'مهمة', every_min: +$('#scEvery').value || 60, task: $('#scTask').value
  });
  toast('اتضافت'); loadSched();
}

async function agMon() {
  try {
    const m = await api('/api/agent/monitor');
    const s = m.system || {}, c = m.counts || {};
    $('#agMon').innerHTML = `<div class="kv"><span>CPU</span><b>${s.cpu_load ?? '—'}</b></div>
      <div class="kv"><span>الرامة</span><b>${s.mem_used_pct ?? '—'}%</b></div>
      <div class="kv"><span>حجم البيانات</span><b>${esc(s.data_size || '—')}</b></div>
      <div class="kv"><span>تشغيلات / أحداث</span><b>${c.runs || 0} / ${c.events || 0}</b></div>
      <div class="kv"><span>مهارات / ذاكرة</span><b>${c.skills || 0} / ${c.memory || 0}</b></div>
      <div class="kv"><span>شغّال الآن</span><b>${(m.active || []).length}</b></div>`;
    $('#agTools').innerHTML = (m.tools || []).map(t =>
      `<span class="chip" title="${esc(t.desc)}">${TOOL_ICON[t.tool] || '⚙️'} ${esc(t.tool)}${t.risk === 'approval' ? ' 🔒' : ''}</span>`).join('');
  } catch (e) { $('#agMon').textContent = e.message; }
}

async function agWs() {
  try {
    const { files } = await api('/api/agent/workspace');
    $('#agWs').innerHTML = files.length ? files.slice(0, 20).map(f =>
      `<div class="m">📄 <a href="/api/agent/workspace/file?path=${encodeURIComponent(f.path)}" target="_blank">${esc(f.path)}</a> · ${f.size}b</div>`).join('')
      : 'فاضية';
  } catch (e) { $('#agWs').textContent = e.message; }
}

/* ---------------- money ---------------- */
const FACTORIES = {
  story_video: { label: 'فيديو قصة / UGC', fields: [['idea', 'فكرة القصة'], ['hero', 'اسم الشخصية', 'أرنوب'], ['dialect', 'اللهجة', 'eg']] },
  brand_kit: { label: 'هوية بصرية', fields: [['name', 'اسم البراند'], ['sector', 'المجال', 'restaurant'], ['city', 'المدينة', 'الرياض'], ['dialect', 'اللهجة', 'sa']] },
  exam: { label: 'امتحان جاهز', fields: [['topic', 'الموضوع'], ['n', 'عدد الأسئلة', 10], ['level', 'المستوى', 'متوسط'], ['subject', 'المادة', '']] },
  invoice_chaser: { label: 'تحصيل فواتير', fields: [['client', 'اسم العميل'], ['amount', 'المبلغ', 0], ['days', 'أيام التأخير', 7], ['currency', 'العملة', 'SAR'], ['dialect', 'اللهجة', 'sa']] },
  content_calendar: { label: 'خطة محتوى', fields: [['sector', 'المجال', 'restaurant'], ['city', 'المدينة', 'الرياض'], ['days', 'عدد الأيام', 30], ['dialect', 'اللهجة', 'sa']] },
  whatsapp_agent: { label: 'وكيل واتساب', fields: [['business', 'اسم المشروع'], ['products', 'المنتجات (بفاصلة)'], ['tone', 'النبرة', 'ودود'], ['phone', 'رقم واتساب', '']] },
  podcast: { label: 'بودكاست', fields: [['topic', 'الموضوع'], ['turns', 'عدد المداخلات', 8]] },
  audiobook: { label: 'كتاب صوتي', fields: [['title', 'العنوان', 'كتابي'], ['text', 'النص', '', 'textarea'], ['voice', 'الصوت', 'ar-EG-SalmaNeural']] },
  persona: { label: 'مؤثر افتراضي', fields: [['name', 'اسم المؤثر'], ['niche', 'المجال', 'مطاعم'], ['city', 'المدينة', 'الرياض']] },
};
let MONEY = [];
async function loadMoney() {
  if (!MONEY.length) { const r = await api('/api/money/ideas'); MONEY = r.ideas; }
  $('#mnList').innerHTML = MONEY.map((m, i) => `<div class="item" onclick="openFactory('${m.id}',${i})">
    <div class="t"><b>${esc(m.name)}</b><span class="badge gold">${esc(m.factory)}</span></div>
    <div class="m">${esc(m.why)}</div></div>`).join('')
    + `<div class="item" onclick="openDub()"><div class="t"><b>دبلجة فيديو</b><span class="badge gold">dub</span></div>
       <div class="m">حوّل صوت أي فيديو لأي لغة</div></div>
       <div class="item" onclick="go('video')"><div class="t"><b>فيديو ذكريات العائلة</b><span class="badge gold">slideshow</span></div>
       <div class="m">ارفع صور من صفحة الفيديو</div></div>`;
}
async function openFactory(id) {
  const map = { ugc: 'story_video', dub: null, video: null, avatar: 'story_video', wa: 'whatsapp_agent', story: 'story_video', persona: 'persona', calendar: 'content_calendar', brand: 'brand_kit', exam: 'exam', podcast: 'podcast', audio: 'audiobook', invoice: 'invoice_chaser', memory: null, rights: null };
  const f = map[id] || (FACTORIES[id] ? id : null);
  if (!f) { go('video'); return; }
  buildForm(f);
}
function buildForm(key) {
  const spec = FACTORIES[key];
  const box = $('#mnForm');
  box.classList.remove('hide');
  box.innerHTML = `<h3>${esc(spec.label)}</h3>` + spec.fields.map(([k, lbl, def = '', type]) =>
    `<label>${esc(lbl)}</label>` + (type === 'textarea'
      ? `<textarea id="f_${k}" placeholder="${esc(lbl)}"></textarea>`
      : `<input id="f_${k}" value="${esc(def)}" placeholder="${esc(lbl)}">`)).join('')
    + `<div class="row" style="margin-top:10px"><button onclick="submitFactory('${key}')">نفّذ</button></div>
       <div id="fOut"></div>`;
  box.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
async function submitFactory(key) {
  const spec = FACTORIES[key];
  const body = {};
  spec.fields.forEach(([k]) => {
    const v = $('#f_' + k).value;
    body[k] = isNaN(+v) || v === '' ? v : +v;
  });
  $('#fOut').innerHTML = '<span class="spin"></span> شغال…';
  try {
    const r = await api('/api/factory/' + key, 'POST', body);
    $('#fOut').innerHTML = renderResult(r);
    if (r.files?.mp3) play(r.files.mp3);
    loadLatest();
  } catch (e) { $('#fOut').innerHTML = '<p class="muted">' + esc(e.message) + '</p>'; }
}
function renderResult(r) {
  let h = '<div class="card tight">';
  if (r.files) {
    h += '<div class="row">' + Object.entries(r.files).map(([k, v]) =>
      `<a href="${esc(v)}" target="_blank"><button class="small ${k === 'html' || k === 'sheet' ? '' : 'ghost'}">${esc(k)}</button></a>`).join('') + '</div>';
    if (r.files.html || r.files.sheet) h += `<p class="muted">افتح الملف من الزر — تقدر تحفظه PDF من المتصفح.</p>`;
  }
  if (r.video) h += `<video src="${esc(r.video)}" controls playsinline></video>`;
  if (r.messages) h += Object.entries(r.messages).map(([k, v]) => `<details><summary>${esc(k)}</summary><div style="white-space:pre-wrap">${esc(v)}</div>
    <button class="small ghost" onclick="copyText(${JSON.stringify(v).replace(/"/g, '&quot;')})">كوبي</button></details>`).join('');
  if (r.prompt) h += `<details><summary>برومبت الوكيل</summary><pre>${esc(r.prompt)}</pre></details>`;
  if (r.flags) h += '<ul>' + r.flags.map(f => `<li>${esc(f)}</li>`).join('') + '</ul>';
  h += `<p class="muted">${r.duration ? 'مدة ' + Math.round(r.duration) + 'ث · ' : ''}${r.count ? r.count + ' عنصر · ' : ''}${esc(r.provider || '')}</p>`;
  return h + '</div>';
}
function openDub() {
  const box = $('#mnForm');
  box.classList.remove('hide');
  box.innerHTML = `<h3>دبلجة فيديو</h3>
    <label>الفيديو</label><input type="file" id="dbFile" accept="video/*">
    <label>النص الجديد</label><textarea id="dbText" placeholder="نص التعليق الصوتي الجديد"></textarea>
    <label>اللغة</label><select id="dbLang">${(STATUS.tts?.dub || []).map(d => `<option value="${d.code}">${d.label}</option>`).join('')}</select>
    <button style="margin-top:10px" onclick="runDub()">ادبلج</button><div id="fOut"></div>`;
}
async function runDub() {
  const f = $('#dbFile').files[0];
  if (!f) { toast('اختار فيديو'); return; }
  const fd = new FormData(); fd.append('files', f);
  const up = await api('/api/upload', 'POST', fd);
  $('#fOut').innerHTML = '<span class="spin"></span>';
  const { job } = await api('/api/dub', 'POST', { video_path: up.paths[0], text: $('#dbText').value, lang: $('#dbLang').value });
  pollJob(job, '#fOut', '#mnForm');
}

/* ---------------- CRM ---------------- */
async function loadCrm() {
  const r = await api('/api/crm');
  $('#crmOut').innerHTML = `<div class="card"><h3>العملاء (${r.clients.length})</h3><div class="list">`
    + (r.clients.map(c => `<div class="item"><div class="t"><b>${esc(c.name)}</b><span class="badge">${esc(c.stage)}</span></div>
      <div class="m">${esc(c.phone || '')} · ${esc(c.city || '')}</div></div>`).join('') || '<span class="muted">مفيش</span>')
    + `</div></div><div class="card"><h3>الفواتير (${r.invoices.length})</h3><div class="list">`
    + (r.invoices.map(i => `<div class="item"><div class="t"><b>${esc(i.client)} · ${i.amount} ${esc(i.currency)}</b>
      <span class="badge ${i.status === 'paid' ? 'ok' : 'warn'}">${esc(i.status)}</span></div>
      <div class="m">${esc(i.number)} ${i.due ? '· ' + esc(i.due) : ''}</div>
      ${i.status !== 'paid' ? `<button class="small ghost" onclick="markPaid(${i.id})">تم الدفع</button>` : ''}</div>`).join('') || '<span class="muted">مفيش</span>')
    + '</div></div>';
}
async function addClient() {
  await api('/api/crm/clients', 'POST', { name: $('#clName').value, phone: $('#clPhone').value, city: $('#clCity').value, stage: $('#clStage').value });
  toast('اتضاف'); loadCrm();
}
async function addInvoice() {
  await api('/api/crm/invoices', 'POST', { client: $('#inClient').value, amount: +$('#inAmount').value, currency: $('#inCur').value, due: $('#inDue').value });
  toast('اتضافت'); loadCrm();
}
async function markPaid(id) { await api(`/api/crm/invoices/${id}/status`, 'POST', { status: 'paid' }); loadCrm(); }

/* ---------------- settings ---------------- */
async function loadSettings() {
  const s = await api('/api/settings');
  const fill = (id, k) => { const el = $(id); if (el) el.value = s[k] || ''; };
  fill('#pBrand', 'BRAND_NAME'); fill('#pDialect', 'DIALECT');
  fill('#kGroq', 'GROQ_API_KEY'); fill('#kGemini', 'GEMINI_API_KEY'); fill('#kOpenrouter', 'OPENROUTER_API_KEY');
  fill('#kCfAcct', 'CLOUDFLARE_ACCOUNT_ID'); fill('#kCfToken', 'CLOUDFLARE_API_TOKEN'); fill('#kHf', 'HF_TOKEN');
  fill('#kPexels', 'PEXELS_API_KEY'); fill('#kPixabay', 'PIXABAY_API_KEY');
  $('#kState').textContent = ['GROQ_API_KEY', 'GEMINI_API_KEY', 'OPENROUTER_API_KEY', 'CLOUDFLARE_API_TOKEN']
    .map(k => k.replace('_API_KEY', '') + ': ' + (s[k + '__set'] ? '✅' : '—')).join('  ·  ');
  loadMemory();
}
async function saveKeys() {
  await api('/api/settings', 'POST', {
    GROQ_API_KEY: $('#kGroq').value.trim(), GEMINI_API_KEY: $('#kGemini').value.trim(),
    OPENROUTER_API_KEY: $('#kOpenrouter').value.trim(),
    CLOUDFLARE_ACCOUNT_ID: $('#kCfAcct').value.trim(), CLOUDFLARE_API_TOKEN: $('#kCfToken').value.trim(),
    HF_TOKEN: $('#kHf').value.trim(), PEXELS_API_KEY: $('#kPexels').value.trim(),
    PIXABAY_API_KEY: $('#kPixabay').value.trim()
  });
  toast('اتحفظت ✅'); boot();
}
async function savePrefs() {
  await api('/api/settings', 'POST', { BRAND_NAME: $('#pBrand').value, DIALECT: $('#pDialect').value });
  toast('اتحفظ'); boot();
}
async function rightsCheck() {
  const r = await api('/api/rights/check', 'POST', { text: $('#rcText').value });
  $('#rcOut').innerHTML = `<div class="card tight"><b>${r.ok ? 'سليم ✅' : 'في ملاحظات ⚠️'}</b><ul>${r.flags.map(f => `<li>${esc(f)}</li>`).join('')}</ul></div>`;
}
async function loadMemory() {
  const { memory } = await api('/api/memory');
  $('#memList').innerHTML = memory.length ? memory.slice(0, 12).map(m =>
    `<div class="item"><div class="m">${esc(new Date(m.ts * 1000).toLocaleString('ar-EG'))} · ${esc(m.kind)}</div>${esc(m.text)}</div>`).join('')
    : '<span class="muted">الذاكرة فاضية</span>';
}
async function loadLatest() {
  try {
    const { outputs } = await api('/api/agent/files');
    $('#latestOut').innerHTML = outputs.slice(0, 6).map(o => o.video
      ? `<div class="item"><div class="t"><b>${esc(o.job)}</b><a href="${esc(o.video)}" target="_blank" class="badge gold">تشغيل</a></div></div>`
      : `<div class="item">${esc(o.job)}</div>`).join('') || '<span class="muted">مفيش مخرجات</span>';
  } catch (e) { }
}

/* ---------------- wire ---------------- */
document.addEventListener('DOMContentLoaded', () => {
  route(); boot();
  $('#sendBtn').onclick = sendChat;
  $('#chatInput').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(); } });
  $('#micBtn').onclick = toggleMic;
  $('#voiceReply').onchange = e => { chatVoice = e.target.checked; };
  $('#ldCountry').onchange = fillCities;
  $('#ldSearch').onclick = searchLeads;
  $('#vdPlanBtn').onclick = planVideo;
  $('#vdGo').onclick = renderVideo;
  $('#agGo').onclick = () => agStart();
  $('#agPar').onclick = () => agStart([
    'صيد 10 عملاء مطاعم في جدة واكتب تقرير',
    'صيد 10 عملاء عيادات في الرياض واكتب تقرير',
    'ابحث عن أفضل طرق تسويق الصالونات واكتب تقرير',
  ]);
  $('#scAdd').onclick = addSched;
  $('#clAdd').onclick = addClient;
  $('#inAdd').onclick = addInvoice;
  $('#kSave').onclick = saveKeys;
  $('#pSave').onclick = savePrefs;
  $('#rcGo').onclick = rightsCheck;
});
