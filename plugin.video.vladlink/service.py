# -*- coding: utf-8 -*-
import os
import sys
import threading
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON = xbmcaddon.Addon()
sys.path.insert(0, os.path.join(xbmcvfs.translatePath(ADDON.getAddonInfo('path')), 'resources', 'lib'))
import proxy  # noqa: E402

PROFILE = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
LOG = os.path.join(PROFILE, 'proxy.log')
PROP = 'vladlink.proxy_port'
lock = threading.Lock()


def plog(msg):
    line = time.strftime('%H:%M:%S ') + msg
    xbmc.log('[vladlink-proxy] ' + msg, xbmc.LOGINFO)
    with lock:
        try:
            old = []
            if os.path.exists(LOG):
                with open(LOG, encoding='utf-8') as f:
                    old = f.read().splitlines()[-150:]
            with open(LOG, 'w', encoding='utf-8') as f:
                f.write('\n'.join(old + [line]) + '\n')
        except Exception:
            pass


def main():
    if not xbmcvfs.exists(PROFILE):
        xbmcvfs.mkdirs(PROFILE)
    win = xbmcgui.Window(10000)
    srv = None
    for port in (18099, 0):
        try:
            srv = proxy.make_server(port, plog)
            break
        except OSError as e:
            plog('порт %s занят: %s' % (port, e))
    if not srv:
        return
    port = srv.server_address[1]
    win.setProperty(PROP, str(port))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    plog('прокси запущен на 127.0.0.1:%d' % port)
    monitor = xbmc.Monitor()
    while not monitor.waitForAbort(2):
        pass
    win.clearProperty(PROP)
    srv.shutdown()


main()
