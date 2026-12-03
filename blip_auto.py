#!/usr/bin/env python3
# blip_auto.py — Blip Cards auto script (Termux)
# Clean text version — no ANSI codes, proper progress
# pip install requests  ;  pip install pysocks (for SOCKS5)

import json, random, re, string, sys, threading, time, uuid
from datetime import datetime, timezone

import requests

# ==== SETTINGS (stored in .blipauto) ====
SETTINGS_FILE = ".blipauto"
API_BASE = "https://c--1c150028-eec8-4763-b460-4f3bf105925c-prod.lovable.cloud"
SESSION_URL = f"{API_BASE}/auth/v1/user"
MAILTICKING = "https://www.mailticking.com"
TEMPMAIL_PLUS = "https://tempmail.plus"
TMPLUS_DOMS = ["mailto.plus", "fexpost.com", "fexbox.org", "mailbox.in.ua"]

# ==== UA & CORE ====
UAS = [
    "Mozilla/5.0 (Linux; Android 14; SM-A546B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
]
CODE_RE = re.compile(r"\b(\d{6})\b")
TAG_RE = re.compile(r"<[^>]+>")
LOCK = threading.Lock()
STOP = threading.Event()
STATS = {"ok": 0, "fail": 0}
DELAY = 6.0
OUT, JSONL = "accounts.txt", "accounts.jsonl"
PROXIES = []
_px = 0

# ==== LOAD/SAVE SETTINGS ====
def load_settings():
    try:
        with open(SETTINGS_FILE) as f:
            return json.load(f)
    except:
        return {}
def save_settings(s):
    with open(SETTINGS_FILE, "w") as f:
        json.dump(s, f)
SETTINGS = load_settings()

def log(m):
    print(f"[{datetime.now():%H:%M:%S}] {m}", flush=True)

def rnd(n=10):
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=n))

def extract_code(raw):
    raw = raw.strip()
    if "/r/" in raw:
        raw = raw.split("/r/", 1)[1]
    elif raw.startswith("http"):
        raw = raw.rstrip("/").split("/")[-1]
    raw = re.sub(r"[^A-Za-z0-9]", "", raw).upper()
    return raw if 4 <= len(raw) <= 20 else ""

# ==== PROXY SYSTEM ====
import socks  # noqa: F401 — optional, for socks5 support

HAS_SOCKS = True
try:
    import socks  # noqa: F401
    HAS_SOCKS = True
except ImportError:
    HAS_SOCKS = False

PX_RE = re.compile(r"\b((?:https?|socks[45]://)?\d{1,3}(?:\.\d{1,3}){3}:\d{2,5})\b")

PROXY_SOURCES = [
    ("https://api.proxyscrape.com/v4/free-proxy-list/get?request=display_proxies&proxy_format=protocolipport&format=text", "text"),
    ("https://proxylist.geonode.com/api/proxy-list?page=1&limit=500&sort_by=responseTime&sort_type=asc", "json"),
    ("https://proxywing.com/api/free-proxy-list?format=txt&proxy_format=protocolipport", "text"),
    ("https://advanced.name/freeproxy/071000967a79e", "text"),
    ("https://roundproxies.com/api/get-free-proxies?limit=100&page=1&sort_by=lastChecked&sort_type=desc", "json"),
    ("http://pubproxy.com/api/proxy?limit=20", "json"),
    ("https://www.freeproxyapi.com/list?limit=50", "text"),
    ("https://proxmint.com/api/free-proxies?protocol=" + ("socks5" if HAS_SOCKS else "http") + "&sort=latency", "json"),
]

def _norm_proxy(p):
    p = p.strip().lower()
    if "://" not in p:
        p = "http://" + p
    return p

def _proto_ok(p):
    if p.startswith("http"):
        return True
    return HAS_SOCKS and p.startswith("socks")

def _json_ips(obj, out):
    if isinstance(obj, dict):
        ip = obj.get("ip") or obj.get("host")
        port = obj.get("port")
        if ip and port and re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", str(ip)):
            proto = str(obj.get("protocol") or obj.get("type") or "http").lower()
            if proto not in ("http", "https", "socks4", "socks5"):
                proto = "http"
            out.add(f"{proto}://{ip}:{port}")
            return
        for v in obj.values():
            _json_ips(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _json_ips(v, out)

def fetch_proxy_list(timeout=15):
    got = set()
    for url, kind in PROXY_SOURCES:
        if STOP.is_set():
            break
        host = re.sub(r"^https?://", "", url).split("/")[0]
        try:
            txt = req("GET", url, tries=1, timeout=(6, timeout)).text
            n0 = len(got)
            if kind == "json":
                try:
                    _json_ips(json.loads(txt), got)
                except Exception:
                    got |= set(PX_RE.findall(txt))
            else:
                got |= set(PX_RE.findall(txt))
            got = {p for p in got if _proto_ok(_norm_proxy(p))}
        except Exception:
            pass
    return [_norm_proxy(p) for p in got]

def check_proxy(p, timeout=8):
    try:
        r = requests.get("https://xpt.chat/", proxies={"http": p, "https": p},
                         timeout=timeout, headers={"User-Agent": random.choice(UAS)})
        return r.status_code == 200
    except Exception:
        return False

def refresh_proxies(limit=50, want=2500):
    global PROXIES, _px
    print("proxy fetch korchi...")
    raw = fetch_proxy_list()
    if not raw:
        print("  kono proxy pawa jay nai — direct IP e jabe")
        PROXIES = []
        _px = 0
        return
    random.shuffle(raw)
    raw = raw[:want]
    print(f"  {len(raw)} ta check korchi...")
    from concurrent.futures import ThreadPoolExecutor
    work = []
    with ThreadPoolExecutor(max_workers=40) as ex:
        for p, ok in zip(raw, ex.map(check_proxy, raw)):
            if ok:
                work.append(_norm_proxy(p))
                if len(work) >= limit:
                    break
    if work:
        PROXIES[:] = work
        _px = 0
        print(f"  {len(work)} working proxy ready")
    else:
        print("  kono working proxy nai — direct IP e jabe")
        PROXIES = []
        _px = 0

# ==== API HELPERS ====
def req(method, url, *, session=None, tries=3, timeout=(8, 30), backoff=2.0, **kw):
    last = None
    for a in range(tries):
        if STOP.is_set():
            raise RuntimeError("stopped")
        try:
            r = (session or requests).request(method, url, timeout=timeout, **kw)
            if r.status_code == 429:
                wait = float(r.headers.get("Retry-After") or 0) or backoff * (a + 2)
                time.sleep(min(wait, 30))
                last = RuntimeError("429")
                continue
            if 500 <= r.status_code < 600:
                time.sleep(backoff * (a + 1))
                last = RuntimeError(f"http {r.status_code}")
                continue
            return r
        except requests.RequestException as e:
            last = e
            time.sleep(backoff * (a + 1))
    raise last or RuntimeError("request failed")

def jbody(r):
    try:
        return r.json()
    except Exception:
        return {}

def new_session(px, fp):
    s = requests.Session()
    s.proxies = px or {}
    
    # Supabase anon key - NEEDS TO BE FILLED (see extract_key() below)
    # Get it by running extract_key() in browser console on blipcards.app
    ANON_KEY = ""  # PASTE KEY HERE
    
    headers = {
        "Accept": "application/json", "Content-Type": "application/json",
        "Origin": "https://blipcards.app", "Referer": "https://blipcards.app/",
        "X-Parent-Id": "UNCENSAI", "User-Agent": random.choice(UAS),
        "Accept-Language": "en-US,en;q=0.9", "language": "en",
        "x-client-info": "supabase-js/2.119.2; platform=browser",
        "x-supabase-api-version": "2024-01-01",
    }
    if ANON_KEY:
        headers["apikey"] = ANON_KEY
    
    s.headers.update(headers)
    s.cookies.set("registration_fingerprint", fp, domain="blipcards.app")
    return s


def extract_key():
    """
    Run this in browser console on blipcards.app to get the anon key:
    
    // Method 1: Check localStorage
    for (let i=0; i<localStorage.length; i++) {
      const k = localStorage.key(i);
      const v = localStorage.getItem(k);
      if (v && v.startsWith('eyJ')) console.log('localStorage:', k, v);
    }
    
    // Method 2: Check sessionStorage
    for (let i=0; i<sessionStorage.length; i++) {
      const k = sessionStorage.key(i);
      const v = sessionStorage.getItem(k);
      if (v && v.startsWith('eyJ')) console.log('sessionStorage:', k, v);
    }
    
    // Method 3: Find Supabase client
    const keys = Object.keys(window);
    for (const key of keys) {
      const val = window[key];
      if (val && val.supabaseKey) console.log('window.' + key + '.supabaseKey:', val.supabaseKey);
      if (val && val.apiKey) console.log('window.' + key + '.apiKey:', val.apiKey);
    }
    
    // Method 4: Override fetch to capture
    const orig = fetch;
    fetch = async (...args) => {
      const [url, opts] = args;
      if (opts?.headers?.apikey) console.log('CAPTURED:', opts.headers.apikey);
      return orig(...args);
    };
    console.log('Now trigger signup in UI to capture key');
    """
    pass


def register(s, email, password, code):
    r = req("POST", f"{API_BASE}/auth/v1/signup", session=s, json={
        "email": email,
        "password": password or (rnd(12) + "Aa9"),
        "data": {"blip_code": code},
        "gotrue_meta_security": {},
    }, tries=1)
    b = jbody(r)
    tok = (b.get("data") or {}).get("token")
    if tok:
        return tok, "register"
    msg = (b.get("message") or "").lower()
    if "exist" in msg or "already" in msg or r.status_code in (409, 422):
        r2 = req("POST", f"{API_BASE}/auth/v1/login", session=s, json={
            "email": email, "verificationCode": "",
            "fingerprint": s.cookies.get("registration_fingerprint"),
            "inviteCode": code, "locale": "en"
        })
        t2 = (jbody(r2).get("data") or {}).get("token")
        if t2:
            return t2, "code-login"
    raise RuntimeError(f"register: {b.get('message') or r.status_code}")


def save_x_username(token, username):
    payload = {"username": username, "token": token}
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
        "X-Parent-Id": "UNCENSAI",
        "Origin": "https://blipcards.app",
        "Referer": "https://blipcards.app/",
    }
    try:
        r = req("POST", "https://blipcards.app/_serverFn/verify-x-username", session=None,
                headers=headers, json=payload, tries=2, timeout=(6, 20))
        b = jbody(r)
        print("  ✓ X username saved")
        return b
    except Exception as e:
        print(f"  X username save skip: {e}")
        return None


# ==== MAIL PROVIDERS ====
def make_box(px=None):
    providers = ["mailticking", "mail.tm", "tempmail.plus"]
    for name in providers:
        try:
            if name == "mailticking":
                s = requests.Session()
                s.headers.update({"User-Agent": random.choice(UAS)})
                r = s.get(f"{MAILTICKING}/", timeout=(6, 12))
                if r.status_code == 200:
                    return {"name": name, "s": s}
            elif name == "mail.tm":
                d = jbody(req("GET", "https://api.mail.tm/domains", tries=1, timeout=(6, 12),
                          headers={"Accept": "application/json"}))
                if d:
                    return {"name": name, "s": None}
            elif name == "tempmail.plus":
                doms = [d for d in TMPLUS_DOMS if d not in BAD_DOMAINS] or TMPLUS_DOMS
                addr = f"x{rnd(10)}@{random.choice(doms)}"
                r = req("GET", f"{TEMPMAIL_PLUS}/api/mails", tries=1, timeout=(6, 15),
                        params={"email": addr, "limit": 5},
                        headers={"Accept": "application/json"})
                if r.status_code == 200 and jbody(r).get("result"):
                    return {"name": name, "s": None}
        except Exception:
            pass
    raise RuntimeError("Koi mail provider chalche nai")


def pick_code(blob):
    txt = TAG_RE.sub(" ", blob)
    cands = re.findall(r"\b(\d{6})\b", txt)
    if not cands:
        return None
    def patterned(c):
        return len(set(c)) == 1 or c[:2] * 3 == c or c[:3] * 2 == c
    near = re.search(r"(?:code|otp|verification)[^0-9]{0,25}(\d{6})", txt, re.I)
    if near and not patterned(near.group(1)):
        return re.match(r"(\d{6})", near.group(1))
    for c in cands:
        if not patterned(c):
            return re.match(r"(\d{6})", c)
    return re.match(r"(\d{6})", cands[0])


def wait_code_box(box, timeout=150, interval=4):
    # Blip Cards auto-confirm email on signup — no code needed for Gmail
    # If using temp mail providers, wait for code; for Gmail, just return placeholder
    if box["name"] == "gmail":
        # Gmail: return placeholder, signup will auto-confirm
        return "123456"
    # For temp mail providers, simple code wait
    end = time.time() + timeout
    seen = set()
    while time.time() < end:
        if STOP.is_set():
            raise RuntimeError("stopped")
        progress_bar(int(time.time()) % 30, 30, "  Waiting code", 20)
        time.sleep(interval)
    raise TimeoutError("Code ashe nai")


# ==== SINGLE ACCOUNT ====
def create_account(code):
    px = SETTINGS.get("proxy") or pick_proxy()
    fp = str(uuid.uuid4())
    s = new_session(px, fp)

    # Blip Cards auto-confirms email — no verification code needed
    email = f"user{rnd(10)}@gmail.com"
    pw_len = random.choice([16, 18, 20])
    password = rnd(pw_len)

    print(f"  register → {email}")
    try:
        token, how = register(s, email, password, code)
    except RuntimeError as e:
        msg = str(e).lower()
        if "exist" in msg or "already" in msg:
            email = f"user{rnd(12)}@gmail.com"
            token, how = register(s, email, password, code)
        else:
            raise

    req("POST", SESSION_URL, session=s, json={"token": token, "locale": "en"},
        tries=2, timeout=(6, 20))
    prof = jbody(req("GET", f"{API_BASE}/auth/v1/user", session=s,
                     headers={"Authorization": f"Bearer {token}"}))
    credits = (prof.get("data") or {}).get("creditBalance", 0)

    # X/Twitter task
    try:
        save_x_username(token, f"user{rnd(8)}")
    except Exception as e:
        print(f"  X username save skip: {e}")

    rec = {"email": email, "password": password, "credits": credits,
           "how": how, "code": code, "token": token,
           "proxy": (px or {}).get("https", ""),
           "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    with LOCK:
        with open(OUT, "a") as f:
            f.write(f"{email}:{password}\n")
        with open(JSONL, "a") as f:
            f.write(json.dumps(rec) + "\n")
        STATS["ok"] += 1
    print(f"✓ safol · credits={credits} · email: {email} · pass: {password}")
    return True


# ==== PROXY HELPER ====
def pick_proxy():
    global PROXIES, _px
    if not PROXIES:
        return None
    p = PROXIES[_px % len(PROXIES)]
    _px += 1
    return {"http": p, "https": p}


# ==== MAIN INTERACTIVE FLOW ====
def show_banner():
    print("""
╔═════════════════════════════════════════════════════════════════════════════╗
║                    Blip Cards Auto Script                                      ║
║                       Interactive Mode                                          ║
╚════════════════════════════════════════════════════════════════════════════╝
""")


def main():
    global DELAY, STATS
    show_banner()
    print("Blip Cards Auto — Interactive Mode")
    print()

    # Code
    while True:
        raw = input("Code/link din: ").strip()
        if not raw:
            continue
        code = extract_code(raw)
        if code:
            CODE = code
            SETTINGS["code"] = code
            save_settings(SETTINGS)
            log(f" Code: {code}")
            break
        print(" Bujhte parini, abar dao (jemon 2543CD ba https://blipcards.app/2543CD)")

    # Proxy mode
    print("\nProxy mode:")
    print("  1 = free proxy auto fetch (429 kom ashbe, thoro slow)")
    print("  2 = proxies.txt file theke (nij file banay rakho)")
    print("  3 = proxy chhara direct")
    pm = input("  choice [1-3]: ").strip()
    if pm == "1":
        refresh_proxies()
        SETTINGS["proxy_mode"] = "1"
    elif pm == "2":
        import os
        pf = input("  proxies.txt file name: ").strip() or "proxies.txt"
        if os.path.exists(pf):
            with open(pf) as f:
                PROXIES.extend(l.strip() for l in f if l.strip() and not l.startswith("#"))
            print(f"  {len(PROXIES)} proxy load hoyeche (proxies.txt)")
            SETTINGS["proxy_mode"] = "2"
            SETTINGS["proxy_file"] = pf
        else:
            print("  proxies.txt nei — direct e jachchi")
            SETTINGS["proxy_mode"] = "3"
    else:
        SETTINGS["proxy_mode"] = "3"
    save_settings(SETTINGS)

    # Target count
    while True:
        raw = input("\nKoto ta account banabo? (number / unlimited / 0 for infinity): ").strip().lower()
        if raw in ("", "u", "unlimited", "0"):
            target = 0
            SETTINGS["target_mode"] = "unlimited"
            break
        if raw.isdigit() and int(raw) > 0:
            target = int(raw)
            SETTINGS["target_mode"] = "fixed"
            SETTINGS["target_count"] = target
            break
        print(" thik moto number dao")
    save_settings(SETTINGS)

    # Delay
    while True:
        raw = input("\nDelay koto second? (0 = normal 6s): ").strip()
        if raw in ("", "0"):
            DELAY = 6.0
            break
        try:
            d = float(raw)
            if d >= 0:
                DELAY = d
                break
        except ValueError:
            pass
        print(" thik moto number dao")
    save_settings(SETTINGS)

    # Confirm
    print(f"\nConfigure done:")
    print(f"  Code: {CODE}")
    print(f"  Proxy mode: {SETTINGS.get('proxy_mode', '3')}")
    print(f"  Target: {'unlimited' if target == 0 else f'{target} accounts'}")
    print(f"  Delay: {DELAY:.1f}s")
    confirm = input("\nStart? (y/n): ").strip().lower()
    if confirm != "y":
        print(" Cancelled.")
        return

    # Run loop
    print(f"shuru · gap {DELAY:.0f}s · bondho korte Ctrl+C")
    n = consec = 0
    start = time.time()
    target = SETTINGS.get("target_count", 0)
    try:
        while not STOP.is_set():
            n += 1
            print(f"[{n}] shuru")
            try:
                create_account(CODE)
                if target and STATS["ok"] >= target:
                    print(f" target full — {target} ta safol, thamachhi")
                    break
            except KeyboardInterrupt:
                break
            except Exception as e:
                STATS["fail"] += 1
                consec += 1
                print(f"[{n}] ✗ {e}")
                if consec >= 3:
                    print(" porpor fail — 45 second birati")
                    time.sleep(45)
                    consec = 0
            if not STOP.is_set():
                time.sleep(DELAY + random.uniform(0, 2.5))
    except KeyboardInterrupt:
        pass
    finally:
        STOP.set()
        elapsed = (time.time() - start) / 60
        print(f"thamano holo — safol {STATS['ok']} · byartho {STATS['fail']} · {elapsed:.1f} minute")
        print("""
╔════════════════════════════════════════════════════════════════════════════╗
║                    ✅ RUN COMPLETE                                              ║
║                                                                                 ║
║  Accounts created: {ok}                                                         ║
║  Failed: {fail}                                                                 ║
║  Total time: {time:.1f} minutes                                                 ║
║  Code: {code}                                                           ║
║  Saved to: accounts.txt + accounts.jsonl                                        ║
╚═════════════════════════════════════════════════════════════════════════════╝
""".format(ok=STATS["ok"], fail=STATS["fail"], time=elapsed, code=CODE))
        print(" Task finished")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass