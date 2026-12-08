# -*- coding: utf-8 -*-
"""Поиск камер Владлинк. Не зависит от Kodi (чтобы можно было тестировать отдельно)."""
import base64
import gzip
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = 'https://vladlink.ru'
API_URL = 'https://api.vladlink.ru/v1/cameras/sections/by-type/city'
STREAM_TPL = 'https://hls7.vladlink.ru/live/vlcam_%s/playlist.m3u8'
# slug страницы -> id города (как в скрипте сайта)
CITY_IDS = {'vdk': 2, 'art': 3, 'uss': 4, 'ars': 50, 'nhk': 48, 'bkm': 51, 'fo': 49, 'tr': 47}
# код camera_city в WordPress -> id города
CITY_CODES = {'vl': 2, 'art': 3, 'uss': 4, 'us': 4, 'ars': 50, 'nhk': 48, 'na': 48, 'bkm': 51, 'fo': 49, 'tr': 47}
UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/124.0 Safari/537.36')
NAME_KEYS = ('name', 'title', 'label', 'caption', 'description', 'address', 'place', 'location')
SNAP_KEY = re.compile(r'snap|shot|frame|still|live', re.I)


def kind_of(u):
    if re.search(r'\.m3u8(\?|#|$)', u, re.I):
        return 'hls'
    if re.search(r'\.mpd(\?|#|$)', u, re.I):
        return 'dash'
    if re.search(r'\.(mp4|webm)(\?|#|$)', u, re.I):
        return 'video'
    if re.search(r'\.(jpe?g|png|webp)(\?|#|$)', u, re.I):
        return 'image'
    return None


def looks_url(v):
    return bool(re.match(r'^(https?:)?//', v, re.I) or
                (' ' not in v and re.match(r'^(/\S+|[\w.\-~%]+/\S*)$', v)))


def key_of(u):
    return re.sub(r'\?.*$', '', u.split('#')[0])


def http_get(url, timeout=10, referer=None, deadline=None):
    """Возвращает (текст, content-type, заголовки). deadline — общее время на запрос, секунд."""
    req = urllib.request.Request(url, headers={
        'User-Agent': UA, 'Accept': 'application/json, */*', 'Accept-Language': 'ru,en;q=0.8',
        'Accept-Encoding': 'gzip', 'Referer': referer or (BASE + '/')})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        chunks = []
        while True:
            c = r.read1(65536)
            if not c:
                break
            chunks.append(c)
            if deadline and time.time() - t0 > deadline:
                raise IOError('превышено время загрузки (%d с)' % deadline)
        raw = b''.join(chunks)
        if r.headers.get('Content-Encoding') == 'gzip':
            raw = gzip.decompress(raw)
        return raw.decode('utf-8', 'replace'), r.headers.get('Content-Type', ''), r.headers


def _d(v):
    return v if isinstance(v, dict) else {}


def _int(v, default=500):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


class Finder(object):
    """Повторяет логику скрипта сайта (wp-plugin-cities):
    список камер = REST WordPress /wp-json/wp/v2/cameras, превью = api.vladlink.ru,
    поток = custom_url либо https://hls7.vladlink.ru/live/vlcam_<id>/playlist.m3u8"""

    def __init__(self, log=None):
        self.lines = []
        self._log = log

    def log(self, msg):
        self.lines.append(msg)
        if self._log:
            self._log(msg)

    def get_json(self, url, deadline=15):
        t0 = time.time()
        self.log('GET %s ...' % url)
        try:
            text, ct, hdrs = http_get(url, deadline=deadline)
            self.log('   -> %d байт за %.1f с, %s' % (len(text), time.time() - t0, ct.split(';')[0]))
            return json.loads(text), hdrs
        except urllib.error.HTTPError as e:
            self.log('   -> HTTP %s' % e.code)
        except Exception as e:  # noqa
            self.log('   -> ОШИБКА %s' % e)
        return None, None

    def load_api(self):
        data, _ = self.get_json(API_URL)
        cams = _d(_d(data).get('data')).get('cameras') or []
        self.log('api.vladlink.ru: камер %d' % len(cams))
        return cams

    def load_wp(self, previews):
        posts = []
        t_start = time.time()
        for page in range(1, 11):
            if time.time() - t_start > 20:
                self.log('WordPress: общий лимит времени')
                break
            url = '%s/wp-json/wp/v2/cameras?per_page=100&page=%d&status=publish&orderby=menu_order&order=asc' % (BASE, page)
            data, hdrs = self.get_json(url, deadline=8)
            if not isinstance(data, list):
                break
            posts += data
            total = _int(hdrs.get('X-WP-TotalPages') if hdrs else None, 1)
            if page >= total or not data:
                break
        self.log('WordPress: записей %d' % len(posts))
        out = []
        for p in posts:
            acf, meta = _d(p.get('acf')), _d(p.get('meta'))

            def f(key):
                return acf.get(key) or meta.get(key)
            if (f('camera_status') or 'active') != 'active':
                continue
            title = html.unescape(_d(p.get('title')).get('rendered') or 'Камера без названия')
            code = f('camera_city') or ''
            slug = (p.get('slug') or p.get('link') or '').lower()
            if code == 'vl' and ('trudov' in slug or 'трудов' in title.lower()):
                code = 'tr'
            code = code or 'vl'
            cid = f('camera_stream_id') or p.get('id')
            ext = f('camera_external_id')
            prev = previews.get(str(f('camera_stream_id'))) or previews.get(str(ext)) or f('camera_preview_image') or ''
            custom = f('camera_custom_url') or ''
            out.append({'id': cid, 'name': title, 'url': custom or STREAM_TPL % cid, 'kind': 'hls',
                        'poster': prev if isinstance(prev, str) else '',
                        'city_id': CITY_CODES.get(code, 2), 'sort': _int(f('camera_sort_order'))})
        return out

    def find_all(self):
        api = self.load_api()
        previews = {str(c.get('id')): c.get('preview') or '' for c in api}
        cams = self.load_wp(previews)
        if not cams and api:
            self.log('WordPress ничего не дал — беру список из api.vladlink.ru')
            for c in api:
                if c.get('is_active', True) and c.get('is_public', True):
                    cams.append({'id': c['id'], 'name': (c.get('name') or '').strip(), 'url': STREAM_TPL % c['id'],
                                 'kind': 'hls', 'poster': c.get('preview') or '', 'city_id': c.get('city_id'), 'sort': 500})
        cams.sort(key=lambda c: c['sort'])
        by = {}
        for c in cams:
            by[c['city_id']] = by.get(c['city_id'], 0) + 1
        self.log('ИТОГО камер: %d; по городам (id: число): %s' % (len(cams), by))
        return cams


def probe(url, log):
    """Проверка потока из питона (те же заголовки, что отдаём плееру):
    плейлист -> вложенный плейлист -> первый сегмент. Возвращает (ok, сообщение)."""
    def fetch(u, rng=False):
        hdr = {'User-Agent': UA, 'Referer': BASE + '/', 'Accept': '*/*'}
        if rng:
            hdr['Range'] = 'bytes=0-1023'
        req = urllib.request.Request(u, headers=hdr)
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read(65536 if not rng else 1024)
            return r.status, r.geturl(), r.headers.get('Content-Type', ''), data
    try:
        st, final, ct, data = fetch(url)
    except urllib.error.HTTPError as e:
        log('probe: плейлист HTTP %s (%s)' % (e.code, url))
        return False, 'HTTP %s' % e.code, None
    except Exception as e:  # noqa
        log('probe: плейлист ОШИБКА %s (%s)' % (e, url))
        return False, str(e), None
    text = data.decode('utf-8', 'replace')
    log('probe: плейлист %s, %s, %d байт, url=%s' % (st, ct.split(';')[0], len(data), final))
    log('probe: начало: %r' % text[:160])
    if not text.lstrip().startswith('#EXTM3U'):
        return False, 'ответ не похож на HLS-плейлист', None
    base = final
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if any(l.startswith('#EXT-X-STREAM-INF') for l in lines):
        sub = next((l for l in lines if not l.startswith('#')), None)
        if sub:
            sub = urllib.parse.urljoin(base, sub)
            try:
                st, base, ct, data = fetch(sub)
                lines = [l.strip() for l in data.decode('utf-8', 'replace').splitlines() if l.strip()]
                log('probe: вложенный плейлист %s, %d байт' % (st, len(data)))
            except Exception as e:  # noqa
                log('probe: вложенный плейлист ОШИБКА %s (%s)' % (e, sub))
                return False, 'вложенный плейлист: %s' % e, None
    seg = next((l for l in lines if not l.startswith('#')), None)
    if not seg:
        log('probe: в плейлисте нет сегментов')
        return False, 'в плейлисте нет сегментов', None
    seg = urllib.parse.urljoin(base, seg)
    try:
        st, final, ct, data = fetch(seg, rng=True)
        log('probe: сегмент %s, %s, %d байт, %s' % (st, ct.split(';')[0], len(data), seg))
    except Exception as e:  # noqa
        log('probe: сегмент ОШИБКА %s (%s)' % (e, seg))
        return False, 'сегмент: %s' % e, seg
    return True, 'ok', seg


def upstream_playlists(seg_url):
    """Сегменты embed-плейлиста — base64 от настоящего адреса .../vlcam_<id>/seg-*.ts.
    Из него получаем адрес прямого плейлиста."""
    m = re.search(r'/segments/([A-Za-z0-9_\-+/=]+)', seg_url or '')
    if not m:
        return []
    tok = m.group(1)
    try:
        raw = base64.urlsafe_b64decode(tok + '=' * (-len(tok) % 4)).decode('utf-8')
    except Exception:  # noqa
        return []
    if not raw.startswith('http') or '/' not in raw[8:]:
        return []
    base = raw.rsplit('/', 1)[0]
    out = []
    for b in (base.replace('http://', 'https://', 1), base):
        u = b + '/playlist.m3u8'
        if u not in out:
            out.append(u)
    return out


def resolve_stream(url, log):
    """Возвращает (url_для_плеера, сообщение_об_ошибке|None)."""
    ok, msg, seg = probe(url, log)
    if re.search(r'\.(ts|m4s|aac|mp4)(\?|$)', seg or '', re.I):
        return url, None if ok else msg
    for cand in upstream_playlists(seg):
        log('сегменты без расширения; пробую прямой адрес %s' % cand)
        ok2, msg2, seg2 = probe(cand, log)
        if ok2 and re.search(r'\.(ts|m4s|aac|mp4)(\?|$)', seg2 or '', re.I):
            log('используем прямой адрес %s' % cand)
            return cand, None
    return url, (None if ok else msg)
