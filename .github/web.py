"""Stahne web z Wixu, vykresli kazdou stranku do hotoveho HTML a pripravi soubory pro vyhledavace.

Diky tomu text stranek vidi i roboti, kteri nespousteji JavaScript (GPTBot, OAI-SearchBot, ClaudeBot...).
Spousti ho .github/workflows/aktualizace.yml. Zdroj je v promenne ZDROJ, domena v souboru CNAME.
"""
import base64, datetime, functools, hashlib, http.server, json, os, re, shutil, subprocess, sys, tempfile, threading, time, urllib.request

ZDROJ = os.environ['ZDROJ'].rstrip('/')
DOMENA = open('CNAME').read().strip()
WEB = 'https://' + DOMENA
KLIC = hashlib.sha256(('indexnow ' + DOMENA).encode()).hexdigest()[:32]
ROBOTI = ['OAI-SearchBot', 'ChatGPT-User', 'GPTBot', 'Claude-SearchBot', 'Claude-User', 'ClaudeBot',
          'Googlebot', 'Google-Extended', 'Bingbot', 'PerplexityBot', 'Perplexity-User', 'Applebot', 'SeznamBot']


# Z jakych adres smi stranka neco nacist. Cokoli jineho prohlizec zablokuje.
CSP = ("default-src 'none'; script-src {skripty}; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data: https://static.wixstatic.com https://i.ytimg.com; "
       "connect-src 'self' https://www.wixapis.com https://api.country.is {zdroj}; base-uri 'none'; form-action 'none'; object-src 'none'")


def bezpecne(data, kde):
    """V datech smi byt jen obycejny text a odkazy https (u nekterych uradu http)."""
    if isinstance(data, dict):
        for k, v in data.items():
            bezpecne(v, f'{kde}.{k}')
    elif isinstance(data, list):
        for i, v in enumerate(data):
            bezpecne(v, f'{kde}[{i}]')
    elif isinstance(data, str):
        assert not re.search(r'<\s*(script|iframe|object|embed|svg|img|link|meta)|\bon[a-z]+\s*=\s*["\']', data, re.I), f'Podezrely obsah: {kde}'
        assert not re.match(r'[\s\x00-\x20]*(javascript|data|vbscript|file|blob)\s*:', data, re.I), f'Podezrely odkaz: {kde}'


def zabezpec(html):
    """Prida pravidla CSP: spusti se jen skripty, ktere ve strance opravdu jsou."""
    skripty = [m[1] for m in re.finditer(r'<script(?![^>]*(?:src=|ld\+json))[^>]*>(.*?)</script>', html, re.S)]
    otisky = ' '.join("'sha256-" + base64.b64encode(hashlib.sha256(x.encode()).digest()).decode() + "'" for x in skripty) or "'none'"
    znacky = (f'<meta http-equiv="Content-Security-Policy" content="{CSP.format(skripty=otisky, zdroj=ZDROJ)}">'
              '<meta name="referrer" content="strict-origin-when-cross-origin">')
    html, n = re.subn(r'(<head>)', lambda m: m[1] + '\n' + znacky, html, count=1)
    assert n == 1
    return html


def stahni(cesta):
    dotaz = urllib.request.Request(f'{ZDROJ}/{cesta}?t={time.time_ns()}',
                                   headers={'User-Agent': 'Mozilla/5.0', 'Cache-Control': 'no-cache'})
    time.sleep(1)
    for cekat in (15, 30, 60, 120, 240, 0):  # Wix obcas omezi pocet stahovani, pak staci pockat
        try:
            return urllib.request.urlopen(dotaz, timeout=60).read()
        except OSError as chyba:
            if not cekat or getattr(chyba, 'code', 500) == 404:
                raise
            print(f'{cesta}: {chyba}, zkusim to znovu za {cekat} s', flush=True)
            time.sleep(cekat)


def uloz(cesta, obsah):
    if isinstance(obsah, str):
        obsah = obsah.encode()
    if os.path.dirname(cesta):
        os.makedirs(os.path.dirname(cesta), exist_ok=True)
    open(cesta, 'wb').write(obsah)


def zdroje():
    seznam = json.loads(stahni('soubory.json'))
    assert 'index.html' in seznam and len(seznam) < 200
    nove = {}
    for cesta in seznam:
        assert re.fullmatch(r'[a-z0-9][a-z0-9/_-]*\.(html|json|svg|css|js|txt)', cesta), cesta
        obsah = stahni(cesta)
        if cesta.endswith('.json'):
            bezpecne(json.loads(obsah), cesta)
        if cesta.endswith('.html'):
            text = re.sub(r'<script id="wix-site-script".*?</script>\s*', '', obsah.decode(), flags=re.S)
            assert text.lstrip().lower().startswith('<!doctype html') and '</html>' in text and len(text) > 5000, cesta
            obsah = text.encode()
        nove[cesta] = obsah
    return nove


def vykresli(nove, stranky):
    prohlizec = next(p for p in ('google-chrome', 'chromium', 'chromium-browser') if shutil.which(p))
    with tempfile.TemporaryDirectory() as slozka:
        for cesta, obsah in nove.items():
            uloz(os.path.join(slozka, cesta), obsah)

        class Tichy(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Tichy, directory=slozka))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        hotove = {}
        for klic, cesta in stranky:
            assert re.fullmatch(r'([a-z0-9-]+/)*', cesta), cesta
            adresa = f'http://127.0.0.1:{server.server_port}/index.html?predkresli={klic}'
            html = subprocess.run([prohlizec, '--headless=new', '--no-sandbox', '--disable-gpu', '--window-size=1280,1000',
                                   '--virtual-time-budget=8000', '--dump-dom', adresa],
                                  capture_output=True, text=True, timeout=120).stdout
            assert '<h1' in html and '</html>' in html and 'rel="canonical"' in html, klic
            assert '127.0.0.1' not in html and html.count('<head>') == 1, klic
            html = re.sub(r'((?:href|src)=")(?=[a-z0-9_-]+(?:/[a-z0-9_-]+)*\.(?:svg|png|jpg|css|js)")', r'\1/', html)
            hotove[cesta + 'index.html'] = zabezpec(html.strip() + '\n')
        server.shutdown()
        return hotove


def main():
    nove = zdroje()
    stav = hashlib.sha256(b''.join(k.encode() + v for k, v in sorted(nove.items())) + open(__file__, 'rb').read()).hexdigest()
    if os.path.exists('.stav') and open('.stav').read() == stav:
        print('Zdroj se nezmenil.')
        return
    vystup = dict(nove)
    stranky = json.loads(nove['stranky.json']) if 'stranky.json' in nove else None
    for cesta in nove:
        if cesta.endswith('.html'):
            vystup[cesta] = zabezpec(nove[cesta].decode())
    if stranky:
        vystup.update(vykresli(nove, stranky))
        adresy = [WEB + '/' + cesta for _, cesta in stranky]
    else:
        adresy = [WEB + '/' + ('' if c == 'index.html' else c) for c in nove if c.endswith('.html')]
    dnes = datetime.date.today().isoformat()
    vystup['sitemap.xml'] = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                             + ''.join(f'<url><loc>{a}</loc><lastmod>{dnes}</lastmod></url>\n' for a in adresy) + '</urlset>\n')
    vystup['robots.txt'] = ('# Vyhledavace i AI asistenti jsou tu vitani.\n' + ''.join(f'User-agent: {r}\n' for r in ROBOTI)
                            + 'Allow: /\n\nUser-agent: *\nAllow: /\n\nSitemap: ' + WEB + '/sitemap.xml\n')
    vystup[KLIC + '.txt'] = KLIC
    for cesta, obsah in vystup.items():
        uloz(cesta, obsah)
    uloz('kontrola.json', json.dumps(sorted(vystup)))
    uloz('.nojekyll', '')
    uloz('.stav', stav)
    uloz(os.path.join(os.environ.get('RUNNER_TEMP', '/tmp'), 'indexnow.json'),
         json.dumps({'host': DOMENA, 'key': KLIC, 'keyLocation': f'{WEB}/{KLIC}.txt', 'urlList': adresy}))
    print('Pripraveno:', len(vystup), 'souboru')


def over():
    import socket
    if not any(ip.startswith('185.199.') for ip in socket.gethostbyname_ex(DOMENA)[2]):
        print(f'::notice::Domena {DOMENA} jeste nemiri na GitHub, kontrolu preskakuji.')
        return
    soubory = json.load(open('kontrola.json'))
    spatne = soubory
    for pokus in range(24):
        spatne = []
        for soubor in soubory:
            adresa = WEB + '/' + re.sub(r'(^|/)index\.html$', r'\1', soubor)
            try:
                dotaz = urllib.request.Request(f'{adresa}?t={time.time_ns()}', headers={'User-Agent': 'Mozilla/5.0'})
                if urllib.request.urlopen(dotaz, timeout=30).read() != open(soubor, 'rb').read():
                    spatne.append(soubor)
            except OSError:
                spatne.append(soubor)
        if not spatne:
            print(f'Ziva domena {DOMENA} ukazuje aktualni verzi, zkontrolovano {len(soubory)} souboru.')
            return
        time.sleep(30)
    print(f'::error::Ziva domena {DOMENA} neukazuje aktualni verzi: {", ".join(spatne[:5])}')
    sys.exit(1)


if __name__ == '__main__':
    over() if 'over' in sys.argv else main()
