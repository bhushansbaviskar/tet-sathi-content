#!/usr/bin/env python3
"""Official-source watcher for TET Sathi.

Reads ONLY the two official exam sites (mahatet.in for MAHA TET, ctet.nic.in for CTET) and the files
those sites link to directly. Writes official/notices.json: every notice / paper / answer-key link with
its official title, URL, the page it was found on, when it was first and last seen and (for files) the
SHA-256 of the file. Nothing is summarised or rewritten: the app shows the official title + link.

  python3 tools/official_watch.py                 # refresh official/notices.json
  python3 tools/official_watch.py --mirror DIR    # also download every paper/key file into DIR
"""
import hashlib, html, json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone

UA = 'Mozilla/5.0 (Linux; Android 13) TETSathiWatcher/1.0'
OUT = os.path.join(os.path.dirname(__file__), '..', 'official', 'notices.json')

# Hosts a recorded link may point to. Anything else is dropped.
ALLOWED = ('mahatet.in', 'www.mahatet.in', 'mscepune.in', 'www.mscepune.in', 'ctet.nic.in',
           'cdnbbsr.s3waas.gov.in', 'results.cbse.nic.in', 'cbse.gov.in', 'www.cbse.gov.in',
           'drive.google.com')

# (site, page, section) -- pages read on every run.
PAGES = [
    ('mahatet', 'https://mahatet.in/', 'home'),
    ('mahatet', 'https://mahatet.in/Notices/QuestionPaper/ShowPreviousQuestionPapers', 'papers'),
    ('mahatet', 'https://mahatet.in/Notices/TimeTable/ShowTimeTable', 'timetable'),
    ('mahatet', 'https://mahatet.in/Notices/Advertisement/ShowAdvertisement', 'advertisement'),
    ('mahatet', 'https://mahatet.in/Notices/GovtResolutions/ShowGovernmentResolutions', 'gr'),
    ('ctet', 'https://ctet.nic.in/', 'home'),
    ('ctet', 'https://ctet.nic.in/archive/', 'papers'),
    ('ctet', 'https://ctet.nic.in/previous-year-final-answer-key/', 'keys'),
    ('ctet', 'https://ctet.nic.in/information-bulletin/', 'bulletin'),
]
# On-site pages linked from the pages above that are read too (one level deep).
FOLLOW = re.compile(r'^https://ctet\.nic\.in/(question-paper-[a-z0-9-]+|.*answer-key.*|.*public-notice.*)/?$', re.I)
SKIP = re.compile(r'(login|registration|forgot|authenticate|admitcard|helpline|examfee|#|javascript:|mailto:|'
                  r'about-nic|contact-us|copyright|privacy|hyperlink|terms|help/?$|sitemap|feedback|accessibility|'
                  r'/wp-content/themes|\.(css|js|png|jpg|jpeg|gif|svg|ico)(\?|$))', re.I)
FILE = re.compile(r'(\.pdf($|\?)|DownloadMedia|drive\.google\.com/file/d/|/uploads/\d{4}/\d{2}/)', re.I)

def now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

def get(url, binary=False, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'mr,hi;q=0.8,en;q=0.7'})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
                return data if binary else data.decode(r.headers.get_content_charset() or 'utf-8', 'replace')
        except Exception as e:
            last = e; time.sleep(3 * (i + 1))
    raise last

def host_ok(u):
    h = urllib.parse.urlsplit(u).hostname or ''
    return h in ALLOWED

def links(page_url, text):
    out = []
    for m in re.finditer(r'<a\b[^>]*?href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>', text, re.S | re.I):
        href = html.unescape(m.group(1)).strip()
        title = ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', m.group(2))).split())
        title = re.sub(r'\s*\bNEW\b\s*$', '', title).strip()
        u = urllib.parse.urljoin(page_url, href).replace(' ', '%20')
        if not u.startswith('http') or SKIP.search(u) or not host_ok(u):
            continue
        out.append((u, title))
    return out

def drive_id(u):
    m = re.search(r'/file/d/([\w-]+)', u) or re.search(r'[?&]id=([\w-]+)', u)
    return m.group(1) if m else None

def download(u):
    d = drive_id(u) if 'drive.google.com' in u else None
    src = f'https://drive.usercontent.google.com/download?id={d}&export=download&confirm=t' if d else u
    return get(src, binary=True)

def main():
    mirror = sys.argv[sys.argv.index('--mirror') + 1] if '--mirror' in sys.argv else None
    recheck = '--recheck' in sys.argv      # re-download files already fingerprinted (default: new files only)
    msites = sys.argv[sys.argv.index('--sites') + 1].split(',') if '--sites' in sys.argv else None
    prev = {}
    if os.path.exists(OUT):
        try:
            prev = {it['url']: it for it in json.load(open(OUT, encoding='utf8')).get('items', [])}
        except Exception:
            prev = {}
    t = now()
    sites = {}
    found = {}   # url -> item
    queue = list(PAGES)
    seen_pages = set()
    while queue:
        site, page, section = queue.pop(0)
        if page in seen_pages:
            continue
        seen_pages.add(page)
        try:
            body = get(page)
            sites.setdefault(site, {'ok': True, 'checked': t, 'errors': []})
        except Exception as e:
            s = sites.setdefault(site, {'ok': True, 'checked': t, 'errors': []})
            s['errors'].append(f'{page}: {e}')
            if section == 'home':
                s['ok'] = False
            continue
        for u, title in links(page, body):
            if FOLLOW.match(u) and u not in seen_pages and site == 'ctet':
                queue.append((site, u, 'papers' if 'question-paper' in u else 'notice-page'))
            is_file = bool(FILE.search(u))
            if not is_file and not (section == 'home' and re.search(r'result', u, re.I)):
                continue
            it = found.get(u)
            if it:
                if title and len(title) > len(it['title']):
                    it['title'] = title
                continue
            old = prev.get(u, {})
            found[u] = {'site': site, 'section': section, 'page': page, 'title': title or old.get('title', ''),
                        'url': u, 'file': is_file, 'firstSeen': old.get('firstSeen', t), 'lastSeen': t,
                        'sha256': old.get('sha256'), 'size': old.get('size')}
    # Items not seen this run stay listed (marked gone) unless their whole site failed to load.
    for u, old in prev.items():
        if not old.get('file') and not re.search(r'result', u, re.I):
            continue
        if u not in found:
            o = dict(old)
            if sites.get(o['site'], {}).get('ok'):
                o['gone'] = o.get('gone') or t
            found[u] = o
    if mirror:
        os.makedirs(mirror, exist_ok=True)
        for it in found.values():
            if not it.get('file') or it.get('gone') or (msites and it['site'] not in msites):
                continue
            if it.get('sha256') and not recheck:
                continue
            if it['section'] not in ('papers', 'keys', 'notice-page', 'home', 'bulletin', 'advertisement', 'timetable', 'gr'):
                continue
            try:
                data = download(it['url'])
            except Exception as e:
                it['error'] = str(e)[:200]
                continue
            sha = hashlib.sha256(data).hexdigest()
            if it.get('sha256') and it['sha256'] != sha:
                it['changed'] = t
            it['sha256'], it['size'] = sha, len(data)
            it.pop('error', None)
            ext = '.pdf' if data[:4] == b'%PDF' else '.bin'
            p = os.path.join(mirror, sha[:16] + ext)
            if not os.path.exists(p):
                open(p, 'wb').write(data)
    items = sorted(found.values(), key=lambda x: (x['site'], x.get('gone') is not None, x['firstSeen'], x['url']), reverse=False)
    doc = {'schema': 1, 'checked': t,
           'note': 'Collected only from mahatet.in and ctet.nic.in and files they link to. Titles are as published.',
           'sites': sites, 'items': items}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(doc, open(OUT, 'w', encoding='utf8'), ensure_ascii=False, indent=1)
    print(json.dumps({k: (v['ok'], len(v['errors'])) for k, v in sites.items()}), len(items), 'items')

if __name__ == '__main__':
    main()
