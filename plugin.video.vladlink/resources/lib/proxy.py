# -*- coding: utf-8 -*-
"""Локальный HLS-прокси: переписывает адреса сегментов (добавляет .ts), подставляет заголовки сайта и cookie.
Не зависит от Kodi — логирование через переданную функцию."""
import base64
import http.cookiejar
import http.server
import re
import socketserver
import urllib.error
import urllib.parse
import urllib.request

UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/124.0 Safari/537.36')
SITE = 'https://vladlink.ru'


def b64e(s):
    return base64.urlsafe_b64encode(s.encode('utf-8')).decode().rstrip('=')


def b64d(t):
    return base64.urlsafe_b64decode(t + '=' * (-len(t) % 4)).decode('utf-8')


def make_server(port, log):
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def fetch(url, rng=None):
        hdr = {'User-Agent': UA, 'Referer': SITE + '/', 'Origin': SITE, 'Accept': '*/*',
               'Accept-Language': 'ru,en;q=0.8'}
        if rng:
            hdr['Range'] = rng
        return opener.open(urllib.request.Request(url, headers=hdr), timeout=15)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def fail(self, code, msg=''):
            try:
                self.send_response(code)
                self.send_header('Content-Length', '0')
                self.end_headers()
            except Exception:
                pass

        def do_GET(self):
            m = re.match(r'^/(pl|seg)/([A-Za-z0-9_\-]+)\.(?:m3u8|ts)$', self.path)
            if not m:
                return self.fail(404)
            try:
                url = b64d(m.group(2))
            except Exception:
                return self.fail(400)
            try:
                if m.group(1) == 'pl':
                    self.playlist(url)
                else:
                    self.segment(url)
            except urllib.error.HTTPError as e:
                body = b''
                try:
                    body = e.read(200)
                except Exception:
                    pass
                log('%s %s -> HTTP %s; server=%s; body=%r' % (m.group(1), url, e.code,
                                                              e.headers.get('Server'), body))
                self.fail(e.code)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:  # noqa
                log('%s %s -> ОШИБКА %r' % (m.group(1), url, e))
                self.fail(502)

        def rewrite(self, base, text):
            def conv(u):
                absu = urllib.parse.urljoin(base, u)
                path = urllib.parse.urlparse(absu).path.lower()
                if path.endswith('.m3u8'):
                    return '/pl/%s.m3u8' % b64e(absu)
                return '/seg/%s.ts' % b64e(absu)
            out = []
            for line in text.splitlines():
                s = line.strip()
                if not s:
                    continue
                if s.startswith('#'):
                    line = re.sub(r'URI="([^"]+)"', lambda mm: 'URI="%s"' % conv(mm.group(1)), line)
                else:
                    line = conv(s)
                out.append(line)
            return '\n'.join(out) + '\n'

        def playlist(self, url):
            r = fetch(url)
            text = r.read().decode('utf-8', 'replace')
            final = r.geturl()
            if not text.lstrip().startswith('#EXTM3U'):
                log('playlist %s -> не HLS: %r' % (url, text[:120]))
                return self.fail(502)
            body = self.rewrite(final, text).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/vnd.apple.mpegurl')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
            self.wfile.write(body)
            log('playlist ok %s (%d сегм.)' % (url, sum(1 for l in text.splitlines() if l and not l.startswith('#'))))

        def segment(self, url):
            r = fetch(url, self.headers.get('Range'))
            self.send_response(r.status if r.status in (200, 206) else 200)
            ct = r.headers.get('Content-Type') or 'video/mp2t'
            self.send_header('Content-Type', 'video/mp2t' if ct.startswith('application/octet') else ct)
            for h in ('Content-Length', 'Content-Range'):
                if r.headers.get(h):
                    self.send_header(h, r.headers.get(h))
            self.end_headers()
            n = 0
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                n += len(chunk)
                self.wfile.write(chunk)
            log('segment ok %s (%d байт)' % (url[-60:], n))

    class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    return Server(('127.0.0.1', port), Handler)
