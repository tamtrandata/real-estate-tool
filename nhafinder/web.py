"""Local web application for browsing saved asking prices."""
from __future__ import annotations

import math
import threading
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from . import db, profile
from .config import DB_PATH, TYPE_LABEL
from .projects import deepseek, store as project_store
from .projects.provinces import OLD_PROVINCES
from .projects.run import DEFAULT_CAP_USD, estimate_usd, update_province
from .normalize import LEGAL_LABEL, PROVINCES_34
from .publication import writer
from .score import SALE_PPM2_RANGE, area_bucket
from .update import run_update

HERE = Path(__file__).parent
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount('/static', StaticFiles(directory=HERE / 'static'), name='static')
templates = Jinja2Templates(directory=HERE / 'templates')
status_lock = threading.Lock()
status = {'running': False, 'messages': [], 'error': None, 'generation': 0}


@app.middleware('http')
async def local_only(request: Request, call_next):
    host = request.headers.get('host', '').split(':')[0]
    origin = request.headers.get('origin')
    if host not in ('localhost', '127.0.0.1') or (origin and origin not in (
            'http://localhost:8501', 'http://127.0.0.1:8501', f'http://{request.headers.get("host")}')):
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse('Chỉ dùng trên máy này', status_code=403)
    return await call_next(request)


@app.get('/', response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request=request, name='index.html', context={
        'provinces': PROVINCES_34, 'types': TYPE_LABEL,
    })


@app.get('/api/listings')
def listings():
    if not DB_PATH.exists():
        return {'listings': [], 'bands': [], 'updated': None}
    con = db.connect(DB_PATH, read_only=True)
    try:
        rows = con.execute('''SELECT listing_id, ptype, price, size, lat, lon, province, ward,
            legal, url, last_seen, active FROM listings WHERE kind='sale' ''').fetchall()
        bands = con.execute("SELECT band_lo, band_hi FROM update_log WHERE band_lo IS NOT NULL "
                            "AND note LIKE '%;complete_sales=1'").fetchall()
        updated = con.execute('SELECT max(run_at) FROM update_log').fetchone()[0]
    finally:
        con.close()
    items = []
    for listing_id, ptype, price, size, lat, lon, province, ward, legal, url, last_seen, active in rows:
        if not all((ptype, price, size, province, ward)) or ptype not in TYPE_LABEL:
            continue
        if not SALE_PPM2_RANGE[0] <= price / size <= SALE_PPM2_RANGE[1]:
            continue
        items.append({'id': listing_id, 'ptype': ptype, 'type_label': TYPE_LABEL.get(ptype, ptype),
                      'price': price, 'size': size,
                      'lat': lat if lat is not None and math.isfinite(lat) and -90 <= lat <= 90 else None,
                      'lon': lon if lon is not None and math.isfinite(lon) and -180 <= lon <= 180 else None,
                      'province': province, 'ward': ward, 'bucket': area_bucket(ptype, size),
                      'legal': LEGAL_LABEL.get(legal, 'Chưa rõ'), 'url': url,
                      'seen': last_seen.isoformat() if last_seen else None, 'previously_missing': active is False})
    return {'listings': items, 'bands': bands, 'updated': updated.isoformat() if updated else None}


def today() -> date:
    return date.today()


@app.get('/api/profiles')
def profiles(lo: int = Query(ge=0), hi: int = Query(ge=0)):
    if not DB_PATH.exists():
        return {'profiles': {}}
    con = db.connect(DB_PATH, read_only=True)
    try:
        return {'profiles': profile.build(con, lo, hi, today())}
    finally:
        con.close()


class UpdateRequest(BaseModel):
    budget: int = Field(ge=100_000_000, le=100_000_000_000)
    tolerance: float = Field(ge=0, le=0.4)


def _manual_project(project: dict, found: dict | None) -> dict:
    source = project['source']
    details = {'history': [], 'delays': 0, 'other': [], 'bad_news': [], 'points': [],
               'status_evidence': None, 'milestone_evidence': None, 'sources': []}
    details.update(found or {})
    manual_source = {'url': source['url'], 'title': source['title'], 'tier': 'A', 'published': source['published']}
    sources = [manual_source] + [s for s in details['sources'] if s['url'] != source['url']]
    return {**details, 'id': project['id'], 'name': project['name'], 'kind_label': 'Đường sắt đô thị',
            'provinces': sorted(set(project['provinces']) | set(details.get('provinces', []))),
            'status': project['status'], 'status_label': project['status_note'], 'milestone': project['milestone'],
            'checked': project['checked'], 'counted': True, 'manual': True, 'reasons': [], 'sources': sources}


@app.get('/api/projects')
def projects(province: str):
    if province not in OLD_PROVINCES:
        raise HTTPException(404, 'Không có tỉnh/thành này.')
    now = datetime.now(timezone.utc)
    official = profile.official_projects()
    manual = [p for p in official if province in p['provinces']]
    out = {'province': province, 'projects': [_manual_project(p, None) for p in manual], 'last_run': None, 'cap_usd': DEFAULT_CAP_USD,
           'key_missing': None if deepseek.key_available() else deepseek.missing_key_reason()}
    if not DB_PATH.exists():
        return {**out, 'estimate_usd': estimate_usd(None, province, now)}
    con = db.connect(DB_PATH, read_only=True)
    try:
        found = project_store.load(con, today(), official)
        by_id = {p['id']: p for p in found if province in p['provinces']}
        for p in official:
            if province in p['provinces'] or p['id'] in by_id:
                by_id[p['id']] = _manual_project(p, by_id.get(p['id']))
        out['projects'] = sorted(by_id.values(), key=lambda p: (not p['counted'], p['name']))
        out['last_run'] = project_store.last_run(con, province)
        out['estimate_usd'] = estimate_usd(con, province, now)
    finally:
        con.close()
    return out


def log(message):
    with status_lock:
        status['messages'].append(message)
        status['messages'] = status['messages'][-30:]


def do_update(work):
    try:
        with writer(DB_PATH) as con:
            work(con)
        with status_lock:
            status['generation'] += 1
            status['messages'].append('Cập nhật thành công.')
    except Exception as exc:
        with status_lock:
            status['error'] = str(exc)
    finally:
        with status_lock:
            status['running'] = False


def start(request: Request, work):
    if request.headers.get('content-type', '').split(';')[0] != 'application/json':
        raise HTTPException(415, 'Cần yêu cầu JSON')
    with status_lock:
        if status['running']:
            raise HTTPException(409, 'Một lượt cập nhật khác đang chạy.')
        status.update(running=True, messages=[], error=None)
    threading.Thread(target=do_update, args=(work,), daemon=True).start()
    return {'started': True}


@app.post('/api/update')
def start_update(data: UpdateRequest, request: Request):
    return start(request, lambda con: run_update(con, data.budget, data.tolerance, log=log))


class ProjectUpdateRequest(BaseModel):
    province: str
    cap_usd: float = Field(default=DEFAULT_CAP_USD, gt=0, le=DEFAULT_CAP_USD, allow_inf_nan=False)


@app.post('/api/projects/update')
def start_project_update(data: ProjectUpdateRequest, request: Request):
    if data.province not in OLD_PROVINCES:
        raise HTTPException(404, 'Không có tỉnh/thành này.')
    return start(request, lambda con: update_province(con, data.province, data.cap_usd, today=today(), log=log))


@app.get('/api/update')
def update_status():
    with status_lock:
        return dict(status)
