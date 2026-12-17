'use strict';
const $ = id => document.getElementById(id);
const tileUrl = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
const money = n => new Intl.NumberFormat('vi-VN').format(n) + ' đ';
const key = a => JSON.stringify([a.province, a.ward, a.ptype, a.bucket]);
let data = {listings: [], bands: [], updated: null}, selectedWard = null, selectedArea = null, selectedListing = null;
let map, markers, originMarker, generation = 0;
let profiles = {}, profileBand = null, profileError = false, horizon = '5';
let projectView = null, projectProvince = null, running = false;
function distance(lat1, lon1, lat2, lon2) {
  const rad = Math.PI / 180, dlat = (lat2-lat1)*rad, dlon = (lon2-lon1)*rad;
  const a = Math.sin(dlat/2)**2 + Math.cos(lat1*rad)*Math.cos(lat2*rad)*Math.sin(dlon/2)**2;
  return 12742.0176 * Math.asin(Math.min(1, Math.sqrt(a)));
}
function visible() {
  const budget = Number($('budget').value), tol = Number($('tolerance').value)/100;
  const types = [...document.querySelectorAll('[name=ptype]:checked')].map(e => e.value);
  const provinces = [...$('province').selectedOptions].map(option => option.value);
  const lat = $('lat').value, lon = $('lon').value, radius = Number($('radius').value);
  return data.listings.filter(a => a.price >= Math.round(budget*(1-tol)) && a.price <= Math.round(budget*(1+tol)) &&
    types.includes(a.ptype) && (!provinces.length || provinces.includes(a.province)) &&
    (!(lat && lon) || (a.lat !== null && a.lon !== null && distance(+lat,+lon,a.lat,a.lon) <= radius)));
}
function button(text, action, selected, focusKey) {
  const b = document.createElement('button'); b.type = 'button'; b.textContent = text;
  b.dataset.focusKey = focusKey;
  b.setAttribute('aria-pressed', selected ? 'true' : 'false');
  b.addEventListener('click', () => {
    action();
    const replacement = [...document.querySelectorAll('[data-focus-key]')].find(e => e.dataset.focusKey === focusKey);
    if (replacement) replacement.focus();
  });
  return b;
}
function cell(row, value) { const td = document.createElement('td'); if (value instanceof Node) td.append(value); else td.textContent = value; row.append(td); }
async function loadProfiles(lo, hi) {
  const band = `lo=${lo}&hi=${hi}`;
  if (band === profileBand) return;
  profileBand = band; profiles = {}; profileError = false;
  try {
    const response = await fetch('/api/profiles?' + band);
    if (!response.ok) throw new Error(response.status);
    const body = await response.json();
    if (band !== profileBand) return;
    profiles = body.profiles;
  } catch {
    if (band !== profileBand) return;
    profileError = true;
  }
  render();
}
function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function list(lines) { const ul = el('ul'); lines.forEach(line => ul.append(el('li', line))); return ul; }
function viDate(iso) { const [y, m, d] = iso.split('-').map(Number); return `${d}/${m}/${y}`; }
function usd(n) { return n.toLocaleString('vi-VN', {minimumFractionDigits: 2, maximumFractionDigits: 2}) + ' USD'; }
function link(text, url) {
  if (!/^https?:\/\//.test(url)) return el('span', text);
  const a = el('a', text); a.href = url; a.target = '_blank'; a.rel = 'noopener noreferrer'; return a;
}
function evidenceBlock(title, label, part) {
  const section = el('section', undefined, 'why-part');
  section.append(el('h4', `${title}: ${label}`));
  section.append(list(part.status === 'insufficient' ? part.reasons : part.facts));
  section.append(el('p', `Độ tin cậy: ${part.confidence}.`, 'muted'));
  return section;
}
function infraBlock(infra) {
  const section = el('section', undefined, 'why-part');
  section.append(el('h4', 'Hạ tầng có nguồn chính thức'));
  if (infra.note) section.append(el('p', infra.note));
  for (const p of infra.projects) {
    const h = p.horizons[horizon], km = String(p.km).replace('.', ',');
    if (!p.within) {
      section.append(el('p', `${p.name}: ${p.point} gần nhất là ${p.station}, cách khoảng ${km} km đường chim bay. Ngoài tầm 1 km nên không tính cho khu này.`));
      continue;
    }
    section.append(el('p', `${p.name}: ${p.point} ${p.station}${p.auto ? '' : ` (${p.station_id})`}, cách khoảng ${km} km đường chim bay.`));
    section.append(list([
      `Trạng thái: ${p.status_note} ${p.milestone_note}`,
      `Đúng tiến độ: ${h.counted ? 'tính là có tiếp cận.' : 'chưa tính.'} ${h.on_time}`,
      `Nếu trễ 2 năm: ${h.delayed_counted ? 'vẫn tính là có tiếp cận.' : 'không tính.'} ${h.delayed}`,
    ]));
    const source = el('p', undefined, 'muted');
    source.append('Nguồn: ', link(p.source.title, p.source.url), ` · ${p.source.publisher} · ${p.source.published ? `đăng ${viDate(p.source.published)}` : 'trang không ghi ngày đăng'} · kiểm ${viDate(p.checked)}. ${p.coordinates_note}`);
    section.append(source);
  }
  const others = infra.others || [];
  if (others.length) {
    const more = el('details');
    more.append(el('summary', `Dự án khác trong tỉnh, chưa tính (${others.length})`),
      list(others.map(p => `${p.kind_label}: ${p.name}. ${p.reason}`)));
    section.append(more);
  }
  return section;
}
function why(box, areaKey) {
  const section = el('section', undefined, 'why');
  section.setAttribute('aria-labelledby', 'why-title');
  const title = el('h3', 'Vì sao xem khu này?'); title.id = 'why-title'; section.append(title);
  const p = profiles[areaKey];
  if (!p) {
    section.append(el('p', profileError ? 'Không đọc được hồ sơ của khu này. Danh sách tin vẫn dùng được.' : 'Đang đọc hồ sơ khu…'));
    box.append(section); return;
  }
  const toggle = el('div', undefined, 'horizon');
  toggle.setAttribute('role', 'group'); toggle.setAttribute('aria-label', 'Mốc nắm giữ');
  toggle.append(el('span', 'Mốc'));
  for (const years of ['2', '5'])
    toggle.append(button(`${years} năm`, () => { horizon = years; render(); }, horizon === years, `horizon:${years}`));
  section.append(toggle);
  const view = p.horizons[horizon];
  const answer = el('div', undefined, `answer tier-${view.tier}`);
  answer.append(el('strong', view.tier_label), el('p', view.answer));
  section.append(answer);
  section.append(evidenceBlock('Tăng giá', view.growth_label, p.price));
  const resale = evidenceBlock('Bán lại', p.resale.label, p.resale);
  resale.append(list(p.resale_unknowns));
  section.append(resale, infraBlock(p.infra));
  const support = el('section', undefined, 'why-part');
  support.append(el('h4', 'Bằng chứng ủng hộ'), view.support.length ? list(view.support) : el('p', 'Chưa có.'));
  const against = el('section', undefined, 'why-part');
  against.append(el('h4', 'Có thể làm đổi kết luận'), view.against.length ? list(view.against) : el('p', 'Chưa đủ dữ liệu để nêu.'));
  const checks = el('section', undefined, 'why-part');
  checks.append(el('h4', 'Cần kiểm trước khi đi xem hoặc đặt cọc'), list(p.checklist));
  const method = el('details');
  method.append(el('summary', 'Mẫu, cách tính và cho thuê'), list([
    ...p.sample,
    'Tăng giá cần hai kỳ 90 ngày, mỗi kỳ từ 20 tin phân biệt ở khu và ở nhóm đối chứng.',
    'Bán lại cần từ 3 đợt quét đầy đủ cùng phạm vi, trải từ 8 tuần, và 20 tin theo dõi.',
    'Mọi số giá là giá rao. Tin không còn thấy không được tính là giao dịch.',
    `Cho thuê (chỉ tham khảo, không tính vào kết luận): ${p.rent}`,
  ]));
  section.append(support, against, checks, method);
  box.append(section);
}
function detail(items) {
  const box = $('detail'); box.replaceChildren();
  const chosen = items.find(a => a.id === selectedListing);
  const areaItems = selectedArea ? items.filter(a => key(a) === selectedArea) :
    selectedWard ? items.filter(a => JSON.stringify([a.province, a.ward]) === selectedWard) : [];
  if (!chosen && !areaItems.length) { box.textContent = 'Chọn một khu hoặc một tin để xem thông tin đã lưu.'; return; }
  const add = text => { const p = document.createElement('p'); p.textContent = text; box.append(p); };
  const a = chosen || areaItems[0];
  add(`${a.ward}, ${a.province} · ${a.type_label} · ${a.bucket}`);
  if (chosen) {
    add(`Giá rao ${money(a.price)} · ${a.size} m² · Giấy tờ theo người đăng: ${a.legal}.`);
    add(`Lần cuối thấy tin: ${a.seen || 'Chưa rõ'}.`);
    if (a.previously_missing) add('Không thấy tin trong lần quét cũ; chưa xác nhận tin đã bán hay còn rao.');
    if (/^https:\/\/www\.chotot\.com\/\d+\.htm$/.test(a.url)) {
      const link = document.createElement('a'); link.href = a.url; link.target = '_blank'; link.rel = 'noopener noreferrer'; link.textContent = 'Mở tin gốc'; box.append(link);
    }
  } else {
    const range = areaItems.reduce(([lo, hi], item) => [Math.min(lo, item.price), Math.max(hi, item.price)], [Infinity, 0]);
    add(`${areaItems.length} tin phù hợp; giá rao ${money(range[0])} – ${money(range[1])}. Đây không phải giá chốt.`);
  }
  if (chosen || selectedArea) why(box, key(a));
  else add('Chọn một dòng ở bảng Khu vực để xem vì sao nên hoặc chưa nên xem khu đó.');
}
function render() {
  const budget = Number($('budget').value), tol = Number($('tolerance').value)/100;
  const latText = $('lat').value, lonText = $('lon').value;
  const invalid = !$('budget').checkValidity() || !$('tolerance').checkValidity() || !$('radius').checkValidity() ||
    (!!latText !== !!lonText) || (latText && (Math.abs(+latText) > 90 || Math.abs(+lonText) > 180));
  $('filter-error').textContent = invalid ? 'Kiểm tra ngân sách, biên độ, bán kính và nhập đủ tọa độ hợp lệ.' : '';
  if (invalid) return;
  $('band').textContent = `${money(Math.round(budget*(1-tol)))} – ${money(Math.round(budget*(1+tol)))}`;
  loadProfiles(Math.round(budget*(1-tol)), Math.round(budget*(1+tol)));
  const items = visible(), groups = new Map();
  $('empty').hidden = items.length !== 0;
  items.forEach(a => { const k = key(a); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(a); });
  if (selectedWard && !items.some(a => JSON.stringify([a.province, a.ward]) === selectedWard)) selectedWard = null;
  if (selectedArea && !groups.has(selectedArea)) selectedArea = null;
  if (selectedListing && !items.some(a => a.id === selectedListing)) selectedListing = null;
  const lo = Math.round(budget*(1-tol)), hi = Math.round(budget*(1+tol));
  $('coverage').textContent = data.bands.some(([a,b]) => a <= lo && b >= hi) ?
    'Phạm vi giá đã được quét; dữ liệu vẫn có thể thiếu tin hoặc không còn mới.' :
    'Khoảng giá này chưa được quét đầy đủ; danh sách có thể thiếu.';
  $('summary').textContent = `${items.length} tin · ${groups.size} nhóm khu · Cập nhật: ${data.updated ? new Date(data.updated).toLocaleString('vi-VN') : 'Chưa rõ'}`;
  const areaBody = $('areas'); areaBody.replaceChildren();
  const rank = k => profiles[k] ? profiles[k].horizons[horizon].tier_order : Infinity;
  const ordered = [...groups].sort((a,b) => (rank(a[0]) - rank(b[0]) || 0) || b[1].length-a[1].length);
  for (const [k, members] of ordered) {
    const a = members[0], tr = document.createElement('tr');
    if (selectedWard && JSON.stringify([a.province, a.ward]) !== selectedWard) continue;
    const b = button(`${a.ward}, ${a.province}`, () => { selectedArea = selectedArea === k ? null : k; selectedListing = null; render(); }, selectedArea === k, `area:${k}`);
    if (profiles[k]) { const view = profiles[k].horizons[horizon]; b.append(el('small', view.tier_label, `tier tier-${view.tier}`)); }
    cell(tr, b);
    cell(tr,a.type_label); cell(tr,a.bucket); cell(tr,String(members.length)); areaBody.append(tr);
  }
  $('area-count').textContent = `(${areaBody.children.length})`;
  const shown = selectedArea ? items.filter(a => key(a) === selectedArea) :
    selectedWard ? items.filter(a => JSON.stringify([a.province, a.ward]) === selectedWard) : items;
  $('listing-count').textContent = `(${shown.length})`; const listBody = $('listings'); listBody.replaceChildren();
  for (const a of shown) {
    const tr = document.createElement('tr');
    cell(tr, button(money(a.price) + (a.previously_missing ? ' · không thấy trong lượt cũ' : ''), () => { selectedListing = selectedListing === a.id ? null : a.id; render(); }, selectedListing === a.id, `listing:${a.id}`));
    cell(tr, `${a.size} m²`); cell(tr,a.ward); listBody.append(tr);
  }
  detail(items);
  syncProjects();
  markers.clearLayers();
  for (const a of items) if (a.lat !== null && a.lon !== null) {
    const m = L.circleMarker([a.lat,a.lon], {radius: selectedListing === a.id ? 7 : 4, color:'#fff', weight:1, fillColor: selectedListing === a.id ? '#de5c25' : '#1d78ad', fillOpacity:.85});
    m.on('click', e => { L.DomEvent.stopPropagation(e); selectedWard = JSON.stringify([a.province, a.ward]); selectedArea = null; selectedListing = a.id; render(); });
    const tip = document.createElement('span'); tip.textContent = `${a.ward} · ${money(a.price)}`;
    m.bindTooltip(tip); markers.addLayer(m);
  }
  if (originMarker) { map.removeLayer(originMarker); originMarker = null; }
  if ($('lat').value && $('lon').value) originMarker = L.marker([+$('lat').value,+$('lon').value]).addTo(map).bindTooltip('Chỗ tôi');
}
function quoteLine(label, c) {
  const p = el('p', undefined, 'quote');
  p.append(el('span', `${label}: `), el('q', c.quote), ' ',
    link(c.tier === 'A' ? 'nguồn chính thức' : 'nguồn báo chí', c.url),
    ` · ${c.published ? `đăng ${viDate(c.published)}` : 'không ghi ngày đăng'}`);
  return p;
}
function projectCard(p) {
  const card = el('article', undefined, 'project');
  const head = el('div', undefined, 'project-head');
  head.append(el('h3', p.name), el('span', p.manual ? 'Đang tính (bản kiểm tay)' : p.counted ? 'Đang tính' : 'Chưa tính', `badge ${p.counted ? 'badge-on' : 'badge-off'}`));
  card.append(head);
  const facts = [p.kind_label, p.status_label, p.milestone ? `mốc ${viDate(p.milestone)}` : 'chưa có mốc từ nguồn chính thức', `kiểm ${viDate(p.checked)}`];
  card.append(el('p', facts.join(' · '), 'muted'));
  for (const reason of p.reasons) card.append(el('p', `Chưa tính vì: ${reason}`, 'reason'));
  if (p.history.length > 1) {
    const steps = p.history.map(h => viDate(h.date)).join(' → ');
    card.append(el('p', `Lịch sử mốc: ${steps}${p.delays ? ` (đã lùi ${p.delays} lần)` : ''}`, 'history'));
  }
  if (p.bad_news.length) card.append(el('p', `Tin xấu: «${p.bad_news[0].quote}»${p.bad_news.length > 1 ? ` và ${p.bad_news.length - 1} câu khác` : ''}`, 'bad'));
  const more = el('details');
  more.append(el('summary', `Nguồn và câu trích (${p.sources.length} trang)`));
  if (p.status_evidence) more.append(quoteLine(p.manual ? 'Trạng thái tự động (tham khảo)' : 'Trạng thái', p.status_evidence));
  if (p.milestone_evidence) more.append(quoteLine(p.manual ? 'Mốc tự động (tham khảo)' : 'Mốc', p.milestone_evidence));
  for (const c of p.other) more.append(quoteLine(`Nguồn khác nói «${c.label}»`, c));
  for (const c of p.bad_news) more.append(quoteLine('Tin xấu', c));
  for (const pt of p.points) {
    const line = el('p', undefined, 'quote');
    line.append(`Toạ độ ${pt.kind === 'station' ? 'ga' : 'nút giao'} ${pt.name}: `, link('OpenStreetMap', pt.osm));
    more.append(line);
  }
  const sources = el('ul');
  for (const s of p.sources) {
    const li = el('li'); li.append(`${s.tier} · `, link(s.title || s.url, s.url)); sources.append(li);
  }
  more.append(sources);
  card.append(more);
  return card;
}
function renderProjects() {
  const section = $('projects'), body = $('projects-body');
  section.hidden = !projectProvince;
  const hint = $('project-hint');
  if (!projectProvince) { hint.textContent = 'Chọn đúng một tỉnh để cập nhật dự án.'; $('project-update').disabled = true; return; }
  $('projects-title').textContent = `Dự án hạ tầng: ${projectProvince}`;
  body.replaceChildren();
  if (!projectView) { hint.textContent = ''; $('project-update').disabled = true; body.append(el('p', 'Đang đọc danh sách dự án…')); return; }
  if (projectView.error) { hint.textContent = projectView.error; $('project-update').disabled = true; body.append(el('p', projectView.error)); return; }
  $('project-update').disabled = running || !!projectView.key_missing;
  hint.textContent = projectView.key_missing || '';
  const run = projectView.last_run;
  if (!run) body.append(el('p', 'Tỉnh này chưa cập nhật dự án lần nào. Bấm «Cập nhật dự án» để tìm.'));
  else {
    body.append(el('p', `Cập nhật lần cuối ${viDate(run.date)}, tốn ${usd(run.cost_usd)}. ${projectView.projects.length} dự án, ${projectView.projects.filter(p => p.counted).length} dự án đang tính vào hồ sơ khu.`, 'muted'));
    const news = el('details', undefined, 'news'); news.open = run.changes.length > 0 && run.changes.length <= 8;
    news.append(el('summary', `Có gì mới (${run.changes.length})`), run.changes.length ? list(run.changes) : el('p', 'Lượt này không thấy gì mới so với lần trước.'));
    body.append(news);
  }
  const grid = el('div', undefined, 'project-grid');
  projectView.projects.forEach(p => grid.append(projectCard(p)));
  body.append(grid);
}
async function loadProjects() {
  const province = projectProvince;
  if (!province) return;
  try {
    const response = await fetch('/api/projects?province=' + encodeURIComponent(province));
    if (!response.ok) throw new Error(response.status);
    const body = await response.json();
    if (province !== projectProvince) return;
    projectView = body;
  } catch {
    if (province !== projectProvince) return;
    projectView = {error: 'Không đọc được danh sách dự án của tỉnh này.'};
  }
  renderProjects();
}
function syncProjects() {
  const chosen = [...$('province').selectedOptions].map(option => option.value);
  const province = chosen.length === 1 ? chosen[0] : null;
  if (province === projectProvince) return;
  projectProvince = province; projectView = null;
  renderProjects(); loadProjects();
}
async function load() {
  try {
    const response = await fetch('/api/listings'); if (!response.ok) throw new Error('Không đọc được dữ liệu');
    data = await response.json(); render();
    const points = visible().filter(a => a.lat !== null && a.lon !== null).map(a => [a.lat, a.lon]);
    if (points.length) map.fitBounds(L.latLngBounds(points), {padding: [20, 20], maxZoom: 12, animate: false});
  }
  catch (error) { $('coverage').textContent = `Không đọc được dữ liệu: ${error.message}`; }
}
async function poll() {
  try {
    const response = await fetch('/api/update'), s = await response.json();
    $('update').disabled = running = s.running;
    $('project-update').disabled = running || !projectProvince || !projectView || !!projectView.key_missing || !!projectView.error;
    $('progress').textContent = [...s.messages, s.error ? `Cập nhật lỗi: ${s.error}. Dữ liệu trước vẫn được giữ.` : ''].filter(Boolean).join('\n');
    if (s.generation !== generation) { generation = s.generation; profileBand = null; await load(); await loadProjects(); }
    if (s.running) setTimeout(poll, 1000);
  } catch { $('progress').textContent = 'Không đọc được tiến độ cập nhật.'; }
}
function init() {
  const params = new URLSearchParams(location.search);
  $('theme').value = params.get('nen') === 'toi' ? 'toi' : 'sang';
  const setTheme = () => {
    document.getElementById('map').classList.toggle('map-dark', $('theme').value === 'toi');
    const query = new URLSearchParams(location.search); query.set('nen', $('theme').value);
    history.replaceState(null, '', '?' + query);
  };
  setTheme();
  $('theme').addEventListener('change', setTheme);
  map = L.map('map', {preferCanvas: true}).setView([16.1,107.8], 5); markers = L.layerGroup().addTo(map);
  const tile = L.tileLayer(tileUrl, {maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'});
  tile.on('tileerror', () => { $('map-error').hidden = false; });
  tile.addTo(map);
  map.on('click', e => { $('lat').value = e.latlng.lat.toFixed(5); $('lon').value = e.latlng.lng.toFixed(5); selectedWard = selectedArea = selectedListing = null; render(); });
  for (const e of document.querySelectorAll('.filters input,.filters select')) e.addEventListener('change', () => { selectedWard = selectedArea = selectedListing = null; render(); });
  $('clear-province').onclick = () => {
    for (const option of $('province').options) option.selected = false;
    selectedWard = selectedArea = selectedListing = null; render();
  };
  $('clear').onclick = () => { selectedWard = selectedArea = selectedListing = null; render(); };
  $('clear-origin').onclick = () => { $('lat').value = $('lon').value = ''; selectedWard = selectedArea = selectedListing = null; render(); };
  $('update').onclick = async () => {
    try { const r = await fetch('/api/update', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({budget:Number($('budget').value),tolerance:Number($('tolerance').value)/100})});
      if (!r.ok) { const e = await r.json(); throw new Error(e.detail || 'Không thể cập nhật'); } await poll();
    } catch (e) { $('progress').textContent = e.message; }
  };
  const dialog = $('project-dialog');
  $('project-update').onclick = () => {
    $('project-dialog-title').textContent = `Cập nhật dự án hạ tầng: ${projectProvince}`;
    $('project-estimate').textContent = usd(projectView.estimate_usd);
    $('project-cap').value = projectView.cap_usd.toFixed(2);
    dialog.returnValue = '';
    dialog.showModal();
  };
  dialog.addEventListener('close', async () => {
    if (dialog.returnValue !== 'run') return;
    try { const r = await fetch('/api/projects/update', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({province:projectProvince,cap_usd:Number($('project-cap').value)})});
      if (!r.ok) { const e = await r.json(); throw new Error(typeof e.detail === 'string' ? e.detail : 'Không thể cập nhật'); } await poll();
    } catch (e) { $('progress').textContent = e.message; }
  });
  load(); poll();
}
init();
