'use strict';
const $ = id => document.getElementById(id);
const maps = JSON.parse($('maps-data').textContent);
const esriEnabled = JSON.parse($('esri-enabled').textContent);
const money = n => new Intl.NumberFormat('vi-VN').format(n) + ' đ';
const key = a => JSON.stringify([a.province, a.ward, a.ptype, a.bucket]);
let data = {listings: [], bands: [], updated: null}, selectedWard = null, selectedArea = null, selectedListing = null;
let map, tiles = [], markers, originMarker, generation = 0;
const params = new URLSearchParams(location.search);
$('kind').value = ['ve_tinh','duong_xa'].includes(params.get('kieu')) ? params.get('kieu') : 've_tinh';
$('theme').value = ['sang','toi'].includes(params.get('nen')) ? params.get('nen') : 'sang';

function setStyle() {
  const kind = $('kind').value, theme = $('theme').value, cfg = maps[`${kind}_${theme}`];
  $('theme').disabled = !esriEnabled || kind === 've_tinh';
  const p = new URLSearchParams(location.search); p.set('kieu', kind); p.set('nen', theme);
  history.replaceState(null, '', '?' + p);
  tiles.forEach(t => map.removeLayer(t)); tiles = [];
  $('map-error').hidden = true;
  if (!esriEnabled) return;
  for (const url of [cfg.tiles, cfg.labels].filter(Boolean)) {
    const tile = L.tileLayer(url, {maxNativeZoom: cfg.native_zoom, maxZoom: 19, attribution: url === cfg.tiles ? cfg.attr : ''});
    tile.on('tileerror', () => { $('map-error').hidden = false; });
    tile.addTo(map); tiles.push(tile);
  }
}
function distance(lat1, lon1, lat2, lon2) {
  const rad = Math.PI / 180, dlat = (lat2-lat1)*rad, dlon = (lon2-lon1)*rad;
  const a = Math.sin(dlat/2)**2 + Math.cos(lat1*rad)*Math.cos(lat2*rad)*Math.sin(dlon/2)**2;
  return 12742.0176 * Math.asin(Math.min(1, Math.sqrt(a)));
}
function visible() {
  const budget = Number($('budget').value), tol = Number($('tolerance').value)/100;
  const types = [...document.querySelectorAll('[name=ptype]:checked')].map(e => e.value), province = $('province').value;
  const lat = $('lat').value, lon = $('lon').value, radius = Number($('radius').value);
  return data.listings.filter(a => a.price >= Math.round(budget*(1-tol)) && a.price <= Math.round(budget*(1+tol)) &&
    types.includes(a.ptype) && (!province || province === a.province) &&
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
  add('Chưa đủ dữ liệu để kết luận tiềm năng tăng giá hoặc thanh khoản. Cần kiểm tra pháp lý, quy hoạch và thực địa.');
}
function render() {
  const budget = Number($('budget').value), tol = Number($('tolerance').value)/100;
  const latText = $('lat').value, lonText = $('lon').value;
  const invalid = !$('budget').checkValidity() || !$('tolerance').checkValidity() || !$('radius').checkValidity() ||
    (!!latText !== !!lonText) || (latText && (Math.abs(+latText) > 90 || Math.abs(+lonText) > 180));
  $('filter-error').textContent = invalid ? 'Kiểm tra ngân sách, biên độ, bán kính và nhập đủ tọa độ hợp lệ.' : '';
  if (invalid) return;
  $('band').textContent = `${money(Math.round(budget*(1-tol)))} – ${money(Math.round(budget*(1+tol)))}`;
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
  $('area-count').textContent = `(${groups.size})`;
  const areaBody = $('areas'); areaBody.replaceChildren();
  for (const [k, list] of [...groups].sort((a,b) => b[1].length-a[1].length)) {
    const a = list[0], tr = document.createElement('tr');
    if (selectedWard && JSON.stringify([a.province, a.ward]) !== selectedWard) continue;
    cell(tr, button(`${a.ward}, ${a.province}`, () => { selectedArea = selectedArea === k ? null : k; selectedListing = null; render(); }, selectedArea === k, `area:${k}`));
    cell(tr,a.type_label); cell(tr,a.bucket); cell(tr,String(list.length)); areaBody.append(tr);
  }
  const shown = selectedArea ? items.filter(a => key(a) === selectedArea) :
    selectedWard ? items.filter(a => JSON.stringify([a.province, a.ward]) === selectedWard) : items;
  $('listing-count').textContent = `(${shown.length})`; const listBody = $('listings'); listBody.replaceChildren();
  for (const a of shown) {
    const tr = document.createElement('tr');
    cell(tr, button(money(a.price) + (a.previously_missing ? ' · không thấy trong lượt cũ' : ''), () => { selectedListing = selectedListing === a.id ? null : a.id; render(); }, selectedListing === a.id, `listing:${a.id}`));
    cell(tr, `${a.size} m²`); cell(tr,a.ward); listBody.append(tr);
  }
  detail(items);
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
    $('update').disabled = s.running;
    $('progress').textContent = [...s.messages, s.error ? `Cập nhật lỗi: ${s.error}. Dữ liệu trước vẫn được giữ.` : ''].filter(Boolean).join('\n');
    if (s.generation !== generation) { generation = s.generation; await load(); }
    if (s.running) setTimeout(poll, 1000);
  } catch { $('progress').textContent = 'Không đọc được tiến độ cập nhật.'; }
}
function init() {
  map = L.map('map').setView([16.1,107.8], 5); markers = L.layerGroup().addTo(map); setStyle();
  map.on('click', e => { $('lat').value = e.latlng.lat.toFixed(5); $('lon').value = e.latlng.lng.toFixed(5); selectedWard = selectedArea = selectedListing = null; render(); });
  $('kind').addEventListener('change',setStyle); $('theme').addEventListener('change',setStyle);
  for (const e of document.querySelectorAll('.filters input,.filters select')) e.addEventListener('change', () => { selectedWard = selectedArea = selectedListing = null; render(); });
  $('clear').onclick = () => { selectedWard = selectedArea = selectedListing = null; render(); };
  $('clear-origin').onclick = () => { $('lat').value = $('lon').value = ''; selectedWard = selectedArea = selectedListing = null; render(); };
  $('update').onclick = async () => {
    try { const r = await fetch('/api/update', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({budget:Number($('budget').value),tolerance:Number($('tolerance').value)/100})});
      if (!r.ok) { const e = await r.json(); throw new Error(e.detail || 'Không thể cập nhật'); } await poll();
    } catch (e) { $('progress').textContent = e.message; }
  };
  load(); poll();
}
init();
