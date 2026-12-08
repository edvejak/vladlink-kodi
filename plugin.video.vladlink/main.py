# -*- coding: utf-8 -*-
import json
import os
import sys
import threading
import time
import urllib.parse

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

ADDON = xbmcaddon.Addon()
if len(sys.argv) < 3:
    # запуск не как плагина (например, из общего списка дополнений) — открываем раздел видео
    xbmc.executebuiltin('ActivateWindow(videos,plugin://plugin.video.vladlink/,return)')
    sys.exit(0)
HANDLE = int(sys.argv[1])
BASEURL = sys.argv[0]
PROFILE = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
sys.path.insert(0, os.path.join(xbmcvfs.translatePath(ADDON.getAddonInfo('path')), 'resources', 'lib'))
import vladlink  # noqa: E402
import proxy  # noqa: E402


def url(**kw):
    return BASEURL + '?' + urllib.parse.urlencode(kw)


def klog(msg):
    xbmc.log('[vladlink] ' + msg, xbmc.LOGINFO)


OLD_SLUGS = ('artem', 'ussuriysk', 'arsenyev', 'nakhodka', 'bolshoy-kamen', 'fokino', 'trudovoe')


def cities():
    res = []
    raw = ADDON.getSetting('cities') or ''
    if any('|' + s in raw for s in OLD_SLUGS):  # старые угаданные slug-и из версии 1.0.0
        raw = ''
    if not raw.strip():
        raw = ('Владивосток|vdk\nАртем|art\nУссурийск|uss\nАрсеньев|ars\n'
               'Находка|nhk\nБольшой Камень|bkm\nФокино|fo\nТрудовое|tr')
    for line in raw.splitlines():
        if '|' in line:
            n, s = line.split('|', 1)
            if n.strip() and s.strip():
                res.append((n.strip(), s.strip()))
    return res


def cache_path():
    if not xbmcvfs.exists(PROFILE):
        xbmcvfs.mkdirs(PROFILE)
    return os.path.join(PROFILE, 'cameras.json')


def load_cams(slug, force=False):
    p = cache_path()
    ttl = int(ADDON.getSetting('cache_min') or 10) * 60
    cams = None
    if not force and os.path.exists(p) and time.time() - os.path.getmtime(p) < ttl:
        try:
            with open(p, encoding='utf-8') as f:
                cams = json.load(f)
        except Exception:
            cams = None
    if cams is None:
        finder = vladlink.Finder(klog)
        box = {}

        def work():
            try:
                box['cams'] = finder.find_all()
            except Exception as e:  # noqa
                finder.log('ОШИБКА: %r' % (e,))

        th = threading.Thread(target=work)
        th.daemon = True
        th.start()
        th.join(40)
        if th.is_alive():
            finder.log('Сервер не ответил за 40 секунд')
        cams = box.get('cams') or []
        with open(os.path.join(PROFILE, 'diag.txt'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(finder.lines))
        if cams:
            with open(p, 'w', encoding='utf-8') as f:
                json.dump(cams, f, ensure_ascii=False)
    cid = vladlink.CITY_IDS.get(slug)
    return [c for c in cams if cid is None or c.get('city_id') == cid], None


def root():
    for name, slug in cities():
        li = xbmcgui.ListItem(name)
        li.setArt({'icon': 'DefaultVideo.png'})
        xbmcplugin.addDirectoryItem(HANDLE, url(a='city', slug=slug, name=name), li, True)
    li = xbmcgui.ListItem('Диагностика (последний поиск)')
    xbmcplugin.addDirectoryItem(HANDLE, url(a='diag'), li, False)
    xbmcplugin.endOfDirectory(HANDLE)


def city(slug, name, force=False):
    cams, lines = load_cams(slug, force)
    if not cams:
        xbmcgui.Dialog().ok('Владлинк', 'Камеры для «%s» не найдены.\n'
                            'Откройте «Диагностика» в главном меню и пришлите её разработчику.' % name)
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        return
    for c in cams:
        li = xbmcgui.ListItem(c['name'])
        if c.get('poster'):
            li.setArt({'thumb': c['poster'], 'poster': c['poster']})
        li.setProperty('IsPlayable', 'true')
        try:
            li.getVideoInfoTag().setTitle(c['name'])   # Kodi 20+
        except AttributeError:
            li.setInfo('video', {'title': c['name']})  # Kodi 19
        xbmcplugin.addDirectoryItem(HANDLE, url(a='play', u=c['url'], k=c['kind']), li, False)
    li = xbmcgui.ListItem('Обновить список')
    xbmcplugin.addDirectoryItem(HANDLE, url(a='refresh', slug=slug, name=name), li, True)
    xbmcplugin.endOfDirectory(HANDLE)


def diag_log(msg):
    klog(msg)
    try:
        if not xbmcvfs.exists(PROFILE):
            xbmcvfs.mkdirs(PROFILE)
        with open(os.path.join(PROFILE, 'diag.txt'), 'a', encoding='utf-8') as f:
            f.write(msg + '\n')
    except Exception:
        pass


def play(u, kind):
    if kind == 'image':
        xbmc.executebuiltin('ShowPicture(%s)' % u)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    diag_log('--- воспроизведение: %s' % u)
    port = xbmcgui.Window(10000).getProperty('vladlink.proxy_port')
    if kind == 'hls' and port:
        purl = 'http://127.0.0.1:%s/pl/%s.m3u8' % (port, proxy.b64e(u))
        diag_log('режим: через локальный прокси :%s' % port)
        li = xbmcgui.ListItem(path=purl)
        li.setMimeType('application/vnd.apple.mpegurl')
        li.setContentLookup(False)
        xbmcplugin.setResolvedUrl(HANDLE, True, li)
        return
    if kind == 'hls':
        diag_log('прокси не запущен (перезапустите Kodi) — играю напрямую')
    hdr = urllib.parse.urlencode({'User-Agent': vladlink.UA, 'Referer': vladlink.BASE + '/'},
                                 quote_via=urllib.parse.quote)
    li = xbmcgui.ListItem(path=u + '|' + hdr)
    if kind == 'hls':
        li.setMimeType('application/vnd.apple.mpegurl')
        li.setContentLookup(False)
    xbmcplugin.setResolvedUrl(HANDLE, True, li)


def diag():
    p = os.path.join(PROFILE, 'diag.txt')
    txt = 'Поиск ещё не запускался.'
    if os.path.exists(p):
        with open(p, encoding='utf-8') as f:
            txt = f.read()
    pl = os.path.join(PROFILE, 'proxy.log')
    if os.path.exists(pl):
        with open(pl, encoding='utf-8') as f:
            txt += '\n\n=== прокси (последние строки) ===\n' + '\n'.join(f.read().splitlines()[-40:])
    txt += '\n\nФайл: ' + p
    xbmcgui.Dialog().textviewer('Диагностика Владлинк', txt)


try:
    klog('start %s' % (sys.argv[2:3],))
    params = dict(urllib.parse.parse_qsl(sys.argv[2][1:]))
    act = params.get('a')
    if act == 'city':
        city(params['slug'], params.get('name', ''))
    elif act == 'refresh':
        city(params['slug'], params.get('name', ''), force=True)
    elif act == 'play':
        play(params['u'], params.get('k', 'hls'))
    elif act == 'diag':
        diag()
    else:
        root()
except Exception:
    import traceback
    klog(traceback.format_exc())
    xbmcgui.Dialog().notification('Владлинк', 'Ошибка, подробности в kodi.log', xbmcgui.NOTIFICATION_ERROR)
    try:
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
    except Exception:
        pass
