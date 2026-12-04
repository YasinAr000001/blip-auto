#!/usr/bin/env python3
"""
Blip Cards Auto Script using Playwright
No anon key needed - real browser handles Supabase auth automatically
"""

import asyncio
import json
import random
import re
import string
import sys
import time
import argparse
import imaplib
import email
import hashlib
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
from pathlib import Path

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("Playwright not installed. Run: pip install playwright && playwright install chromium")
    sys.exit(1)

# ============================================================
# CONFIGURATION
# ============================================================
API_BASE = "https://c--1c150028-eec8-4763-b460-4f3bf105925c-prod.lovable.cloud"
SESSION_URL = f"{API_BASE}/auth/v1/user"
MAILTICKING = "https://www.mailticking.com"
TEMPMAIL_PLUS = "https://tempmail.plus"
TMPLUS_DOMS = ["mailto.plus", "fexpost.com", "fexbox.org", "mailbox.in.ua"]

XPT_VERIFY = "https://blipcards.app/_serverFn"

UAS = [
    "Mozilla/5.0 (Linux; Android 14; SM-A546B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
]

# Gmail IMAP for verification codes
GMAIL_USER = ""
GMAIL_APP_PASS = ""

# Load Gmail credentials from mail_config.json
def load_mail_config():
    global GMAIL_USER, GMAIL_APP_PASS
    try:
        import os
        config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mail_config.json")
        if os.path.exists(config_path):
            with open(config_path) as f:
                config = json.load(f)
                globals()['GMAIL_USER'] = config.get("gmail", "")
                globals()['GMAIL_APP_PASS'] = config.get("app_pass", "")
    except Exception as e:
        pass  # log not defined yet, just pass

CODE_RE = re.compile(r"\b(\d{6})\b")
TAG_RE = re.compile(r"<[^>]+>")

# Code input field selectors
CODE_SELECTORS = [
    'input[type="text"][placeholder*="code" i]',
    'input[placeholder*="code" i]',
    'input[placeholder*="Code" i]',
    'input[name*="code" i]',
    'input[id*="code" i]',
    'input[placeholder*="verification" i]',
    'input[placeholder*="Verification" i]',
]

# Send code button selectors
SEND_CODE_SELECTORS = [
    'button:has-text("Send code")',
    'button:has-text("Send Code")',
    'button:has-text("Get code")',
    'button:has-text("Get Code")',
    'button:has-text("Send verification")',
    'button:has-text("Send Verification")',
]

STATS = {"ok": 0, "fail": 0}
DELAY = 6.0
OUT_FILE = "accounts.txt"
JSONL_FILE = "accounts.jsonl"

# ============================================================
# GMAIL IMAP FOR VERIFICATION CODES
# ============================================================
class GmailIMAP:
    """Read verification codes from Gmail via IMAP"""
    
    def __init__(self, email_user, app_password):
        self.email_user = email_user
        self.app_password = app_password
        self.imap = None
    
    def connect(self):
        """Connect to Gmail IMAP"""
        try:
            self.imap = imaplib.IMAP4_SSL("imap.gmail.com", 993)
            self.imap.login(self.email_user, self.app_password)
            return True
        except Exception as e:
            log(f"IMAP connection failed: {e}", "ERROR")
            return False
    
    def disconnect(self):
        """Close IMAP connection"""
        if self.imap:
            try:
                self.imap.close()
                self.imap.logout()
            except:
                pass
    
    def wait_for_code(self, timeout=120, interval=5, since=None):
        """
        Wait for verification code from Blip Cards emails
        since: datetime - only check emails after this time
        """
        if not self.connect():
            return None
        
        try:
            start_time = time.time()
            end_time = start_time + timeout
            
            while time.time() < end_time:
                try:
                    # Search for unseen emails from Blip Cards
                    self.imap.select("INBOX", readonly=True)
                    
                    # Search for unread emails from blipcards
                    search_criteria = '(UNSEEN FROM "blipcards" OR FROM "blipcards.app" OR SUBJECT "verify" OR SUBJECT "verification" OR SUBJECT "code")'
                    typ, data = self.imap.search(None, search_criteria)
                    
                    if typ == "OK" and data[0]:
                        email_ids = data[0].split()
                        # Get the latest email
                        for email_id in reversed(email_ids[-5:]):
                            typ, msg_data = self.imap.fetch(email_id, "(RFC822)")
                            if typ != "OK":
                                continue
                            
                            raw_email = msg_data[0][1]
                            msg = email.message_from_bytes(raw_email)
                            
                            # Check email date
                            email_date = msg.get("Date")
                            if email_date:
                                try:
                                    email_dt = parsedate_to_datetime(email_date).replace(tzinfo=None)
                                    if since and email_dt < since:
                                        continue
                                except:
                                    pass
                            
                            # Extract code from email
                            code = self._extract_code_from_email(msg)
                            if code:
                                # Mark as read
                                self.imap.store(email_id, "+FLAGS", "\\Seen")
                                return code
                    
                    log(f"  Waiting for verification code... ({int(end_time - time.time())}s left)")
                    time.sleep(interval)
                    
                except Exception as e:
                    log(f"IMAP search error: {e}", "WARN")
                    time.sleep(interval)
            
            return None
        finally:
            self.disconnect()
    
    def _extract_code_from_email(self, msg):
        """Extract 6-digit code from email"""
        body = ""
        
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() in ["text/plain", "text/html"]:
                    try:
                        payload = part.get_payload(decode=True)
                        if payload:
                            body += payload.decode("utf-8", errors="ignore")
                    except:
                        pass
        else:
            try:
                payload = msg.get_payload(decode=True)
                if payload:
                    body = payload.decode("utf-8", errors="ignore")
            except:
                pass
        
        # Also check subject
        subject = msg.get("Subject", "")
        body = subject + " " + body
        
        # Find 6-digit code
        match = re.search(r"\b(\d{6})\b", body)
        if match:
            code = match.group(1)
            # Basic validation - not all same digits
            if len(set(code)) > 1:
                return code
        return None


# ============================================================
# ALTCHA SOLVER (Proof-of-Work CAPTCHA)
# ============================================================
class AltchaSolver:
    """Solve Altcha proof-of-work CAPTCHA (SHA-256)"""
    
    @staticmethod
    def solve_challenge(challenge, algorithm, maxnumber, salt):
        """
        Solve Altcha proof-of-work challenge
        Returns the solved number (nonce) or None if failed
        """
        if algorithm.upper() != "SHA-256":
            log(f"Unsupported algorithm: {algorithm}", "ERROR")
            return None
        
        # The challenge format: find nonce such that 
        # SHA256(challenge + salt + nonce) has enough leading zeros
        # The "challenge" in Altcha is actually the target hash prefix
        # We need to find nonce such that SHA256(salt + nonce) starts with challenge
        
        # The challenge is the target hash prefix we need to match
        # Actually in Altcha: find nonce such that hash(salt + nonce) starts with challenge
        # But the challenge string itself IS the target prefix
        
        # Let's decode the challenge - it's the target hash prefix
        target_prefix = challenge
        max_nonce = maxnumber
        
        log(f"Solving Altcha: target={target_prefix[:20]}..., salt={salt[:20]}..., max_nonce={max_nonce}")
        
        # Try nonces from 0 to maxnumber
        for nonce in range(max_nonce + 1):
            # Create the string to hash: salt + nonce
            data = salt + str(nonce)
            hash_result = hashlib.sha256(data.encode()).hexdigest()
            
            # Check if hash starts with the target prefix
            if hash_result.startswith(target_prefix):
                log(f"✓ Altcha solved: nonce={nonce}, hash={hash_result[:32]}...")
                return nonce
            
            # Progress logging
            if nonce % 10000 == 0 and nonce > 0:
                elapsed = time.time() - start_time if 'start_time' in locals() else 0
                log(f"  Progress: {nonce}/{max_nonce} ({100*nonce/maxnumber:.1f}%)")
        
        log("Altcha solve failed: max nonce reached", "ERROR")
        return None
    
    @staticmethod
    async def solve_from_page(page):
        """
        Solve Altcha challenge from the page
        Clicks the widget to start proof-of-work, waits for completion
        """
        try:
            log("Looking for Altcha CAPTCHA...")
            
            # Wait longer for Altcha widget to load
            await asyncio.sleep(5)
            
            # Debug: dump page HTML for analysis
            await dump_page_info(page, "captcha_debug")
            
            # Also check page content for altcha
            page_html = await page.content()
            if 'altcha' in page_html.lower():
                log("Found 'altcha' in page HTML")
            else:
                log("WARNING: 'altcha' NOT found in page HTML", "WARN")
            
            # Check for altcha script
            if 'altcha' in page_html.lower():
                log("Found altcha reference in HTML")
                # Try to find the widget script
                altcha_scripts = await page.query_selector_all('script[src*="altcha"]')
                if altcha_scripts:
                    log(f"Found {len(altcha_scripts)} altcha script(s)")
                    for script in altcha_scripts:
                        src = await script.get_attribute('src')
                        log(f"Altcha script: {src}")
            else:
                log("No altcha reference found in HTML", "WARN")
            
            # Method 1: Try to find widget in main document with multiple selectors
            widget = None
            selectors = [
                'altcha-widget',
                '.altcha-widget',
                '[altcha]',
                'altcha',
                'altcha-form',
                '.altcha',
                '[class*="altcha"]',
                'altcha-form',
                'div[altcha]',
            ]
            
            for selector in ['altcha-widget', '.altcha-widget', '[altcha]', 'altcha', 'altcha-form', '.altcha', '[class*="altcha"]', 'altcha-form', 'div[altcha]']:
                try:
                    widget = await page.query_selector(selector)
                    if widget:
                        log(f"Found Altcha widget with selector: {selector}")
                        break
                except:
                    continue
            
            # Check iframes
            if not widget:
                frames = page.frames
                for frame in frames:
                    try:
                        for selector in ['altcha-widget', '.altcha-widget', '[altcha]', 'altcha', '.altcha', '[class*="altcha"]']:
                            widget = await frame.query_selector(selector)
                            if widget:
                                log(f"Found Altcha widget in iframe with selector: {selector}")
                                break
                        if widget:
                            break
                    except:
                        continue
            
            # Try shadow DOM
            if not widget:
                try:
                    widget = await page.evaluate("""() => {
                        // Check shadow DOM
                        const allElements = document.querySelectorAll('*');
                        for (const el of allElements) {
                            if (el.shadowRoot) {
                                const widget = el.shadowRoot.querySelector('altcha-widget, .altcha-widget, [altcha], .altcha, [class*="altcha"]');
                                if (widget) return widget;
                            }
                        }
                        return null;
                    }""")
                if widget:
                    log("Found Altcha widget in shadow DOM")
            except:
                pass
            
            # Try to find via Altcha script loading
            if not widget:
                log("Trying to find Altcha via script analysis...")
                widget = await page.evaluate("""() => {
                    // Check for Altcha in scripts
                    const scripts = document.querySelectorAll('script');
                    for (const script of scripts) {
                        if (script.src && script.src.includes('altcha')) {
                            return { type: 'script', src: script.src };
                        }
                    }
                    // Check for altcha element
                    const el = document.querySelector('altcha-widget, [altcha], altcha, .altcha-widget, .altcha, [class*="altcha"]');
                    if (el) return el;
                    // Check for iframe
                    const iframes = document.querySelectorAll('iframe');
                    for (const iframe of iframes) {
                        try {
                            const doc = iframe.contentDocument || iframe.contentWindow.document;
                            if (doc) {
                                const w = doc.querySelector('altcha-widget, [altcha], .altcha-widget, .altcha, [class*="altcha"]');
                                if (w) return { type: 'iframe', element: w };
                            }
                        } catch (e) {}
                    }
                    return null;
                }""")
                if widget:
                    log("Found Altcha via script analysis")
            
            # If still not found, try to get challenge from network
            if not widget:
                log("Widget not found in DOM, trying to intercept challenge from network...")
                # Try to get challenge from the server function directly
                # Based on capture, function ID 127 returns the challenge
                challenge_data = await page.evaluate("""async () => {
                    try {
                        // Try to call the server function directly
                        const response = await fetch('https://blipcards.app/_serverFn/127', {
                            method: 'POST',
                            headers: {
                                'Content-Type': 'application/json',
                                'X-Parent-Id': 'UNCENSAI',
                                'X-TSR-ServerFn': 'true',
                                'Origin': 'https://blipcards.app',
                                'Referer': 'https://blipcards.app/',
                            },
                            body: JSON.stringify({
                                "t": 10,
                                "i": 0,
                                "p": {
                                    "k": ["data"],
                                    "v": [{
                                        "t": 10,
                                        "i": 2,
                                        "p": {
                                            "k": ["algorithm", "challenge", "maxnumber", "salt", "signature"],
                                            "v": [
                                                {"t": 1, "s": "SHA-256"},
                                                {"t": 1, "s": ""},
                                                {"t": 0, "s": 100000},
                                                {"t": 1, "s": ""},
                                                {"t": 1, "s": ""}
                                            ]
                                        },
                                        "o": 0
                                    }],
                                    "o": 0
                                },
                                "f": 127,
                                "m": []
                            });
                        const result = await response.json();
                        return result;
                    } catch (e) {
                        return { error: e.message };
                    }
                }""")
                
                if challenge_data and not challenge_data.get('error'):
                    # Parse the response
                    try:
                        # The response format from capture: {t:10, i:0, p:{k:["result","error","context"],v:[{t:10,i:1,p:{k:["id","challenge"],v:[{t:1,s:"id"},{t:10,i:2,p:{k:["algorithm","challenge","maxnumber","salt","signature"],v:[...]}}]}}]}
                        if challenge_data.get('p') and challenge_data['p'].get('v'):
                            for item in challenge_data['p']['v']:
                                if item.get('p') and item['p'].get('k') == ['id', 'challenge']:
                                    challenge_v = item['p']['v']
                                    if challenge_v and len(challenge_v) > 1 and challenge_v[1].get('p'):
                                        challenge_data_inner = challenge_v[1]['p']
                                        challenge = None
                                        algorithm = 'SHA-256'
                                        maxnumber = 100000
                                        salt = ''
                                        signature = ''
                                        
                                        for item2 in challenge_data_inner.get('v', []):
                                            if item2.get('p') and item2['p'].get('k'):
                                                k = item2['p']['k']
                                                v = item2['p']['v']
                                                if k == ['algorithm']:
                                                    algorithm = v[0].get('s', 'SHA-256')
                                                elif k == ['challenge']:
                                                    challenge = v[0].get('s', '')
                                                elif k == ['maxnumber']:
                                                    maxnumber = int(v[0].get('s', 100000))
                                                elif k == ['salt']:
                                                    salt = v[0].get('s', '')
                                                elif k == ['signature']:
                                                    signature = v[0].get('s', '')
                                        
                                        if challenge:
                                            log(f"Got challenge from server: {challenge[:20]}...")
                                            solver = AltchaSolver()
                                            nonce = solver.solve_challenge(challenge, algorithm, maxnumber, salt)
                                            
                                            if nonce is not None:
                                                # Submit solution by setting nonce on widget
                                                # Try to find widget and set nonce
                                                await page.evaluate(f"""
                                    (() => {{
                                        const widget = document.querySelector('altcha-widget, .altcha-widget, [altcha], .altcha, [class*="altcha"]');
                                        if (widget) {{
                                            widget.setAttribute('nonce', '{nonce}');
                                            widget.dispatchEvent(new CustomEvent('altcha-solved', {{ detail: {{ nonce: '{nonce}' }} }));
                                        }}
                                    }})()
                                """)
                        log(f"✓ Altcha solved: nonce={nonce}")
                        return True
                    except Exception as e:
                        log(f"Failed to parse challenge: {e}", "WARN")
            
            if not widget:
                log("Could not find Altcha widget on page", "ERROR")
                # Try to wait a bit more and check again
                await asyncio.sleep(5)
                # Final attempt - check all elements
                widget = await page.query_selector('altcha-widget, .altcha-widget, [altcha], altcha, .altcha, [class*="altcha"]')
                if not widget:
                    # Try to find any element with altcha attribute
                    widget = await page.evaluate("""() => {
                        const all = document.querySelectorAll('*');
                        for (const el of all) {
                            if (el.hasAttribute('altcha') || 
                                el.tagName.toLowerCase().includes('altcha') ||
                                (el.className && el.className.toString().includes('altcha'))) {
                                return el;
                            }
                            if (el.shadowRoot) {
                                const w = el.shadowRoot.querySelector('[altcha], altcha-widget, .altcha-widget, .altcha, [class*="altcha"]');
                                if (w) return w;
                            }
                        }
                        return null;
                    }""")
                if widget:
                    log("Found Altcha widget on final attempt")
                else:
                    log("Could not find Altcha widget on page", "ERROR")
                    return False
            
            log("Found Altcha widget, clicking to start proof-of-work...")
            
            # CLICK THE WIDGET to start proof-of-work
            try:
                await widget.click()
                log("Clicked Altcha widget, waiting for proof-of-work to complete...")
            except Exception as e:
                log(f"Failed to click widget: {e}", "ERROR")
                return False
            
            # Wait for proof-of-work to complete
            max_wait = 90  # seconds
            start_time = time.time()
            
            while time.time() - start_time < max_wait:
                # Check if widget has nonce attribute set
                nonce = await widget.get_attribute('nonce')
                if nonce and nonce.strip():
                    log(f"✓ Altcha completed: nonce={nonce}")
                    return True
                
                # Check for altcha-solved event by checking if widget has data-state="verified"
                state = await widget.get_attribute('data-state')
                if state == 'verified' or state == 'completed':
                    log("✓ Altcha completed (verified state)")
                    return True
                
                # Check if widget has class indicating completion
                class_attr = await widget.get_attribute('class')
                if class_attr and ('verified' in class_attr or 'completed' in class_attr):
                    log("✓ Altcha completed (class indicates verified)")
                    return True
                
                # Check if widget has a child input with the solution
                try:
                    solution_input = await widget.query_selector('input[type="hidden"][name="altcha"], input[name="altcha"]')
                    if solution_input:
                        nonce = await solution_input.get_attribute('value')
                        if nonce:
                            log(f"✓ Altcha completed via hidden input: nonce={nonce}")
                            return True
                except:
                    pass
                
                await asyncio.sleep(1)
            
            log("Altcha solve timeout", "ERROR")
            return False
            
        except Exception as e:
            log(f"Altcha solve error: {e}", "ERROR")
            return False


# ============================================================
# UTILITIES
# ============================================================
def log(msg, level="INFO"):
    timestamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{timestamp}] [{level}] {msg}", flush=True)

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

def pick_code(blob):
    txt = TAG_RE.sub(" ", blob)
    cands = re.findall(r"\b(\d{6})\b", txt)
    if not cands:
        return None
    near = re.search(r"(?:code|otp|verification)[^0-9]{0,25}(\d{6})", txt, re.I)
    if near:
        return near.group(1)
    for c in cands:
        if len(set(c)) > 1:
            return c
    return cands[0]

# ============================================================
# ROBUST SELECTORS
# ============================================================
EMAIL_SELECTORS = [
    'input[type="email"]',
    'input[name="email"]',
    'input[placeholder*="email" i]',
    'input[placeholder*="Email" i]',
    'input[autocomplete="email"]',
    'input[id*="email" i]',
    'input[name*="email" i]',
]

PASSWORD_SELECTORS = [
    'input[type="password"]',
    'input[name="password"]',
    'input[placeholder*="password" i]',
    'input[placeholder*="Password" i]',
    'input[autocomplete="current-password"]',
    'input[id*="password" i]',
    'input[name*="password" i]',
]

JOIN_SELECTORS = [
    'button:has-text("Join whitelist")',
    'a:has-text("Join whitelist")',
    'button:has-text("Join")',
    'a:has-text("Join")',
    'button:has-text("Sign up")',
    'a:has-text("Sign up")',
    '[href*="whitelist"]',
    'button:has-text("Get started")',
    'a:has-text("Get started")',
]

SUBMIT_SELECTORS = [
    'button[type="submit"]',
    'button:has-text("Sign up")',
    'button:has-text("Join")',
    'button:has-text("Continue")',
    'button:has-text("Submit")',
    'input[type="submit"]',
]

# ============================================================
# UTILITIES
# ============================================================
def log(msg, level="INFO"):
    timestamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{timestamp}] [{level}] {msg}", flush=True)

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

def pick_code(blob):
    txt = TAG_RE.sub(" ", blob)
    cands = re.findall(r"\b(\d{6})\b", txt)
    if not cands:
        return None
    near = re.search(r"(?:code|otp|verification)[^0-9]{0,25}(\d{6})", txt, re.I)
    if near:
        return near.group(1)
    for c in cands:
        if len(set(c)) > 1:
            return c
    return cands[0]

async def wait_and_click(page, selectors, timeout=10000, description="element"):
    """Try multiple selectors to find and click an element"""
    for selector in selectors:
        try:
            element = page.locator(selector).first
            if await element.is_visible(timeout=timeout):
                await element.click()
                log(f"Clicked {description}: {selector}", "DEBUG")
                return True
        except Exception as e:
            log(f"Selector failed {selector}: {e}", "DEBUG")
            continue
    return False

async def wait_and_fill(page, selectors, value, timeout=10000, description="field"):
    """Try multiple selectors to find and fill an input"""
    for selector in selectors:
        try:
            element = page.locator(selector).first
            if await element.is_visible(timeout=timeout):
                await element.fill(value)
                log(f"Filled {description}: {selector}", "DEBUG")
                return True
        except Exception as e:
            log(f"Selector failed {selector}: {e}", "DEBUG")
            continue
    return False

async def wait_for_element(page, selectors, timeout=10000, description="element"):
    """Wait for any of the selectors to be visible"""
    for selector in selectors:
        try:
            element = page.locator(selector).first
            await element.wait_for(state="visible", timeout=timeout)
            log(f"Found {description}: {selector}", "DEBUG")
            return element
        except Exception as e:
            log(f"Selector not found {selector}: {e}", "DEBUG")
            continue
    return None

async def dump_page_info(page, prefix="debug"):
    """Dump page info for debugging"""
    try:
        html = await page.content()
        with open(f"{prefix}_{int(time.time())}.html", "w") as f:
            f.write(html)
        log(f"Saved page HTML to {prefix}.html", "DEBUG")
    except:
        pass

async def wait_for_verification_code(email_user, app_password, timeout=120):
    """Wait for 6-digit verification code via Gmail IMAP"""
    if not GMAIL_USER or not GMAIL_APP_PASS:
        log("Gmail credentials not configured, skipping email code wait", "WARN")
        return None
    
    log(f"Waiting for verification code via Gmail IMAP...")
    imap = GmailIMAP(GMAIL_USER, GMAIL_APP_PASS)
    
    # Time since script started - only look for codes after this
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=2)
    
    code = imap.wait_for_code(timeout=timeout, interval=5, since=since)
    
    if code:
        log(f"Got verification code: {code}")
        return code
    else:
        log("Timeout waiting for verification code", "ERROR")
        return None


# ============================================================
# ============================================================
async def signup_account(page, code, email, password):
    """Complete signup flow using Playwright"""
    try:
        # Go to page with code
        log(f"Navigating to https://blipcards.app/{code}")
        await page.goto(f"https://blipcards.app/{code}", wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_load_state("networkidle", timeout=15000)
        await page.wait_for_timeout(3000)
        
        # Debug: log current URL and title
        log(f"Page URL: {page.url}")
        log(f"Page title: {await page.title()}")
        
        # Wait for page to fully load
        await page.wait_for_timeout(3000)
        
        # Debug: dump page for analysis
        await dump_page_info(page, "page_load")

        # ============================================================
        # STEP 1: SOLVE ALTCHA CAPTCHA FIRST (appears before any fields)
        # ============================================================
        log("Solving Altcha CAPTCHA...")
        captcha_solved = await AltchaSolver.solve_from_page(page)
        if not captcha_solved:
            log("Altcha CAPTCHA solve failed", "ERROR")
            await dump_page_info(page, "captcha_failed")
            return False
        log("✓ Altcha CAPTCHA solved")
        await page.wait_for_timeout(2000)
        await dump_page_info(page, "after_captcha")

        # Step 2: Fill email
        log("Filling email...")
        filled = await wait_and_fill(page, EMAIL_SELECTORS, email, timeout=15000, description="email")
        if not filled:
            await dump_page_info(page, "email_not_found")
            log("Email field not found", "ERROR")
            return False
        await page.wait_for_timeout(500)

        # Step 3: Fill password
        log("Filling password...")
        filled = await wait_and_fill(page, PASSWORD_SELECTORS, password, timeout=10000, description="password")
        if not filled:
            await dump_page_info(page, "password_not_found")
            log("Password field not found", "ERROR")
            return False
        await page.wait_for_timeout(500)

        # Step 3: Click "Join whitelist" - this triggers code field to appear
        log("Clicking Join whitelist...")
        clicked = await wait_and_click(page, JOIN_SELECTORS, timeout=10000, description="Join button")
        if not clicked:
            await dump_page_info(page, "join_not_found")
            log("Join button not found", "ERROR")
            return False
        log("Clicked Join whitelist")
        await page.wait_for_timeout(3000)
        await dump_page_info(page, "after_join_click")

        # Step 4: Wait for code field to appear, then wait for code via Gmail IMAP
        log("Waiting for code field to appear...")
        code_field = await wait_for_element(page, CODE_SELECTORS, timeout=10000, description="code field")
        if not code_field:
            await dump_page_info(page, "code_field_not_appeared")
            log("Code field did not appear after clicking Join", "ERROR")
            return False
        
        log("Code field appeared, waiting for verification code via Gmail IMAP...")
        code = await wait_for_verification_code(GMAIL_USER, GMAIL_APP_PASS, timeout=120)
        if code:
            log(f"Filling verification code: {code}")
            filled = await wait_and_fill(page, CODE_SELECTORS, code, timeout=15000, description="verification code")
            if not filled:
                await dump_page_info(page, "code_not_found")
                log("Code input field not found", "ERROR")
                return False
            await page.wait_for_timeout(500)
        else:
            log("Could not get verification code", "ERROR")
            return False

        # Step 5: Submit
        log("Clicking submit...")
        clicked = await wait_and_click(page, SUBMIT_SELECTORS, timeout=10000, description="Submit button")
        if not clicked:
            await dump_page_info(page, "submit_not_found")
            log("Submit button not found", "ERROR")
            return False

        # Wait for signup to complete - MUST reach dashboard
        log("Waiting for signup completion...")
        signup_completed = False
        try:
            await page.wait_for_url("**/dashboard**", timeout=45000)
            await page.wait_for_timeout(3000)
            signup_completed = True
        except:
            # Check if we're already on dashboard
            if "dashboard" in page.url or await page.locator('text="Dashboard"').is_visible(timeout=5000):
                log("Already on dashboard")
                signup_completed = True
            else:
                log(f"Signup did not complete - dashboard not reached. Current URL: {page.url}", "ERROR")
                await dump_page_info(page, "signup_failed")
        
        if not signup_completed:
            log("Signup incomplete - dashboard not reached", "ERROR")
            return False

        # Check for X/Twitter task (pass email/password for username generation)
        await handle_x_task(page, email, password)

        log("Signup completed successfully")
        return True

    except Exception as e:
        log(f"Signup failed: {e}", "ERROR")
        await dump_page_info(page, f"error_{int(time.time())}")
        return False

async def handle_x_task(page, email, password):
    """Handle X/Twitter task - save username via server function"""
    try:
        # Find X connect button
        x_selectors = [
            'button:has-text("Connect X")',
            'button:has-text("Connect Twitter")',
            'button:has-text("Twitter")',
            'a:has-text("Connect X")',
            'button:has-text("Link X")',
            'button:has-text("Link Twitter")',
        ]
        
        x_btn = None
        for selector in x_selectors:
            try:
                btn = page.locator(selector).first
                if await btn.is_visible(timeout=3000):
                    log(f"Found X button: {selector}")
                    x_btn = btn
                    break
            except:
                continue
        
        if not x_btn:
            log("No X/Twitter connect button found - may already be done")
            return True
        
        log("Clicking X/Twitter connect button...")
        await x_btn.click()
        await page.wait_for_timeout(3000)
        
        # Generate username (without @)
        username = f"user{rnd(8)}"
        log(f"Saving X username: {username}")
        
        # Get auth token from Supabase
        try:
            token = await page.evaluate("""() => {
                return localStorage.getItem('supabase.auth.token') || 
                       localStorage.getItem('sb-access-token') ||
                       sessionStorage.getItem('supabase.auth.token') ||
                       '';
            }""")
            
            if not token:
                log("No auth token found", "WARN")
                return await click_save_fallback(page)
            
            try:
                token_data = json.loads(token)
                access_token = token_data.get('access_token') or token_data.get('accessToken') or token
            except:
                access_token = token
            
            # Call server function with exact format from capture
            # Function ID 127, request format: {"t":10,"i":0,"p":{"k":["data"],"v":[{"t":10,"i":1,"p":{"k":["username"],"v":[{"t":1,"s":"username"}]}]},"o":0},"f":127,"m":[]}
            request_payload = {
                "t": 10,
                "i": 0,
                "p": {
                    "k": ["data"],
                    "v": [{
                        "t": 10,
                        "i": 1,
                        "p": {
                            "k": ["username"],
                            "v": [{"t": 1, "s": username}]
                        }
                    }],
                    "o": 0
                },
                "f": 127,
                "m": []
            }
            
            # Build JSON string for JavaScript
            payload_json = json.dumps(request_payload)
            
            result = await page.evaluate(f"""async () => {{
                try {{
                    const response = await fetch('https://blipcards.app/_serverFn/127', {{
                        method: 'POST',
                        headers: {{
                            'Content-Type': 'application/json',
                            'Authorization': 'Bearer {access_token}',
                            'X-Parent-Id': 'UNCENSAI',
                            'X-TSR-ServerFn': 'true',
                            'Origin': 'https://blipcards.app',
                            'Referer': 'https://blipcards.app/',
                        }},
                        body: '{payload_json}'
                    }});
                    return await response.json();
                }} catch (e) {{
                    return {{ error: e.message }};
                }}
            }}""")
            
            if result and not result.get('error'):
                # Check if successful
                if result.get('ok') == True or (result.get('p') and result.get('p', {}).get('v', [{}])[0].get('p', {}).get('k') == ['ok']):
                    log(f"✓ X username saved: {username}")
                    return True
                log(f"Server function response: {result}", "WARN")
            else:
                log(f"Server function failed: {result}", "WARN")
        except Exception as e:
            log(f"Server function call failed: {e}", "WARN")
        
        # Fallback: click save button
        return await click_save_fallback(page)
        
    except Exception as e:
        log(f"X task handling failed: {e}", "ERROR")
        return False


async def click_save_fallback(page):
    """Fallback: click save/continue button"""
    save_selectors = [
        'button:has-text("Save")',
        'button:has-text("Save username")',
        'button:has-text("Submit")',
        'button:has-text("Continue")',
        'button:has-text("Done")',
    ]
    
    for selector in save_selectors:
        try:
            btn = page.locator(selector).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                await page.wait_for_timeout(2000)
                log(f"Clicked save button: {selector}")
                return True
        except:
            continue
    
    log("X task completed (no save button found)", "INFO")
    return True

# ============================================================
# MAIN ORCHESTRATOR
# ============================================================
async def run_auto(code, target=0, delay=6.0, headless=True, proxy=None):
    """Main automation loop"""
    async with async_playwright() as p:
        # Launch browser
        browser = await p.chromium.launch(
            headless=headless,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--no-first-run",
                "--no-zygote",
                "--single-process",
            ] + ([f"--proxy-server={proxy}"] if proxy else [])
        )

        context = await browser.new_context(
            user_agent=random.choice(UAS),
            viewport={"width": 1280, "height": 720},
        )

        stats = {"ok": 0, "fail": 0}
        n = 0

        log(f"Starting auto bot - Target: {'unlimited' if target == 0 else target} - Delay: {delay}s")

        try:
            while True:
                n += 1
                log(f"[{n}] Starting account creation...")

                # Generate credentials
                email = f"user{rnd(10)}@gmail.com"
                pw_len = random.choice([16, 18, 20])
                password = rnd(pw_len)

                # Create page for this account
                page = await context.new_page()
                page.set_default_timeout(30000)
                
                try:
                    success = await signup_account(page, code, email, password)
                    # X task is handled inside signup_account
                    
                    if success:
                        stats["ok"] += 1
                        save_account(email, password)
                        log(f"[{n}] ✓ Success - {email} - Total: {stats['ok']}")
                    else:
                        stats["fail"] += 1
                        log(f"[{n}] ✗ Failed - Total fails: {stats['fail']}")

                except Exception as e:
                    stats["fail"] += 1
                    log(f"[{n}] ✗ Error: {e}", "ERROR")
                finally:
                    await page.close()

                # Check target
                if target > 0 and stats["ok"] >= target:
                    log(f"Target reached: {target} accounts")
                    break

                # Delay between accounts
                await asyncio.sleep(delay + random.uniform(0, 2))

        except KeyboardInterrupt:
            log("Interrupted by user")
        finally:
            await browser.close()
            log(f"Done - Success: {stats['ok']}, Failed: {stats['fail']}")

def save_account(email, password):
    """Save account credentials to files"""
    record = {
        "email": email,
        "password": password,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    
    with open(OUT_FILE, "a") as f:
        f.write(f"{email}:{password}\n")
    
    with open(JSONL_FILE, "a") as f:
        f.write(json.dumps(record) + "\n")

# ============================================================
# CLI INTERFACE
# ============================================================
def main():
    parser = argparse.ArgumentParser(description="Blip Cards Auto Script with Playwright")
    parser.add_argument("--code", help="Code (e.g., 4523F5)")
    parser.add_argument("--target", type=int, default=0, help="Number of accounts (0=unlimited)")
    parser.add_argument("--delay", type=float, default=6.0, help="Delay between accounts (seconds)")
    parser.add_argument("--headless", action="store_true", default=True, help="Run headless")
    parser.add_argument("--no-headless", action="store_false", dest="headless", help="Show browser")
    parser.add_argument("--proxy", help="Proxy URL (http://user:pass@ip:port)")
    parser.add_argument("--proxy-file", help="File with proxy list")
    
    args = parser.parse_args()

    # Get code
    code = args.code
    if not code:
        code = input("Code/link: ").strip()
    code = extract_code(code)
    if not code:
        print("Invalid code")
        return

    # Load proxies if file provided
    proxies = []
    if args.proxy_file:
        with open(args.proxy_file) as f:
            proxies = [l.strip() for l in f if l.strip() and not l.startswith("#")]

    # Run
    asyncio.run(run_auto(
        code=code,
        target=args.target,
        delay=args.delay,
        headless=args.headless,
        proxy=args.proxy
    ))

if __name__ == "__main__":
    main()