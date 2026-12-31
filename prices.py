"""Makes a small price list from the government's Fuel Finder (Open Government Licence v3.0).

prices.py <out.json>
The key comes from FUEL_CLIENT_ID and FUEL_CLIENT_SECRET, or from fuel-key.txt beside this file. Never publish it, and only one request at a time is allowed for each key.
Out: {"at": when, "s": [[lat, lon, brand, street and town, flags, [E10, diesel, E5, premium diesel], [hours since each was last changed], open], …]}
Prices are tenths of a penny, 0 where a fuel isn't sold. Flags: 1 motorway, 2 supermarket, 4 open all hours every day, 8 shut for now."""
import collections, datetime as D, json, os, re, signal, sys, time, urllib.error, urllib.request
here = os.path.dirname(os.path.abspath(__file__)); B = 'https://www.fuel-finder.service.gov.uk/api/v1/'
K = {'client_id': os.environ.get('FUEL_CLIENT_ID', ''), 'client_secret': os.environ.get('FUEL_CLIENT_SECRET', '')}
if not all(K.values()): K = dict(l.strip().split('=', 1) for l in open(os.path.join(here, 'fuel-key.txt')) if '=' in l)
def slow(*a): raise OSError('too slow')
signal.signal(signal.SIGALRM, slow)  # a connection that dribbles or dies is dropped and tried again
def ask(path, body=None, token=None):
    for go in range(4):
        try:
            signal.alarm(40); h = {'User-Agent': 'map-app/0.1', 'Accept': 'application/json', 'Content-Type': 'application/json'}
            if token: h['Authorization'] = 'Bearer '+token
            return json.load(urllib.request.urlopen(urllib.request.Request(B+path, data=body and json.dumps(body).encode(), headers=h), timeout=60))
        except urllib.error.HTTPError as e:
            if e.code in (404, 400) and token: return []  # past the last page
            if go == 3: sys.exit('Fuel Finder answered %d (%s): %s' % (e.code, e.headers.get('server', ''), re.sub(r'<[^>]*>|\s+', ' ', e.read(3000).decode('utf-8', 'replace'))[:300]))
        except OSError:
            if go == 3: sys.exit('Fuel Finder could not be reached')
        finally: signal.alarm(0)
        time.sleep(5*(go+1))
j = ask('oauth/generate_access_token', {**K, 'grant_type': 'client_credentials', 'scope': 'fuelfinder.read'}); token = j.get('data', j)['access_token']
def pages(path):
    out = []
    for n in range(1, 60):
        l = ask('%s?batch-number=%d' % (path, n), token=token); l = l if isinstance(l, list) else l.get('data', [])
        out += l; time.sleep(.65)  # no more than 100 a minute, one at a time
        if len(l) < 500: break
    return out
now = D.datetime.now(D.timezone.utc); sites, prices = pages('pfs'), {x['node_id']: x.get('fuel_prices') or [] for x in pages('pfs/fuel-prices')}
def when(t): return D.datetime.fromisoformat(t.replace('Z', '+00:00')) if t else None
NAMES = {'bp': 'BP', 'jet': 'JET', 'sainsburys': "Sainsbury's", "sainsbury's": "Sainsbury's", 'asda fuel': 'Asda', 'asda express': 'Asda Express', 'eg on the move': 'EG On the Move', 'essar': 'Essar', 'go': 'GO', 'mfg': 'MFG', 'spar': 'SPAR'}
KINDS = ['E10', 'B7_STANDARD', 'E5', 'B7_PREMIUM']; days = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']; out, why = [], collections.Counter()
def tidy(s): s = re.sub(r'\s+', ' ', s or '').strip(); return ' '.join(w if len(w) <= 3 and w.isupper() and w not in ('THE', 'AND', 'NEW', 'OLD') else w[:1].upper()+w[1:].lower() for w in s.split(' ')) if s.isupper() or s.islower() else s
def short(b):
    b = NAMES.get(b.lower(), b); low = b.lower()
    for k in ('Asda Express', 'Asda', 'Tesco', 'Morrisons', "Sainsbury's", 'Costco', 'Texaco', 'Gulf', 'Esso', 'Shell'):
        if low == k.lower() or low.startswith(k.lower()+' '): return k
    return re.sub(r'\s+(petrol )?(filling|service|petrol) station$', '', b, flags=re.I)[:40]
def brand(x): return short(tidy(x.get('brand_name') or x.get('trading_name')))
def where(l, x):
    "The street and the town, or the station's own name if it gave no street."
    a, c = tidy(l.get('address_line_1')).strip(' ,'), tidy(l.get('city')).strip(' ,'); a = a or tidy(x.get('trading_name')); return (a if not c or c.lower() in a.lower() else a+', '+c)[:70]
for x in sites:
    l = x.get('location') or {}
    try: la, lo = float(l['latitude']), float(l['longitude'])
    except (KeyError, TypeError, ValueError): why['no place'] += 1; continue
    if x.get('permanent_closure'): why['shut for good'] += 1; continue
    if -11 < la < 3 and 49 < lo < 61: la, lo = lo, la; why['place was back to front'] += 1
    if not (49 < la < 61.5 and -9 < lo < 2.5): why['not in the UK'] += 1; continue
    P, H = [0]*4, [0]*4
    for p in prices.get(x['node_id'], []):
        if p.get('fuel_type') not in KINDS: continue
        try: v = float(p['price'])
        except (TypeError, ValueError, KeyError): continue
        if 0.8 < v < 4: v *= 100; why['given in pounds'] += 1
        if not 80 <= v <= 400: why['price makes no sense'] += 1; continue
        t = when(p.get('price_last_updated')); k = KINDS.index(p['fuel_type']); P[k] = round(v*10); H[k] = max(0, int((now-t).total_seconds()//3600)) if t else 9999
    if not any(P): why['no prices'] += 1; continue
    o = ((x.get('opening_times') or {}).get('usual_days') or {}); hrs = [o.get(d) or {} for d in days]
    allday = len(hrs) == 7 and all(h.get('is_24_hours') for h in hrs)
    mins = lambda t: int(t[:2])*60+int(t[3:5]) if t and re.match(r'\d\d:\d\d', t) else 0
    week = [] if allday else [[0, 1440] if h.get('is_24_hours') else [mins(h.get('open')), mins(h.get('close'))] for h in hrs]
    out.append([round(la, 5), round(lo, 5), brand(x), ('Members only, ' if brand(x) == 'Costco' else '')+where(l, x), (1 if x.get('is_motorway_service_station') else 0)+(2 if x.get('is_supermarket_service_station') else 0)+(4 if allday else 0)+(8 if x.get('temporary_closure') else 0), P, H, week])
if len(out) < 4000: sys.exit('Only %d stations came back, so the old list stays' % len(out))
tmp = sys.argv[1]+'.part'; json.dump({'at': int(now.timestamp()), 's': out}, open(tmp, 'w'), separators=(',', ':'), ensure_ascii=False); os.replace(tmp, sys.argv[1])
print(len(sites), 'stations,', len(out), 'kept,', dict(why), os.path.getsize(sys.argv[1])//1000, 'KB')
