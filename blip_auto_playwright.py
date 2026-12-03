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
from datetime import datetime, timezone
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

CODE_RE = re.compile(r"\b(\d{6})\b")
TAG_RE = re.compile(r"<[^>]+>")

STATS = {"ok": 0, "fail": 0}
DELAY = 6.0
OUT_FILE = "accounts.txt"
JSONL_FILE = "accounts.jsonl"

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

# ============================================================
# MAIN SIGNUP FLOW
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

        # Step 1: Click "Join whitelist" if present
        log("Looking for Join button...")
        clicked = await wait_and_click(page, JOIN_SELECTORS, timeout=10000, description="Join button")
        if clicked:
            log("Clicked Join button")
            await page.wait_for_load_state("networkidle", timeout=15000)
            await page.wait_for_timeout(3000)
            await dump_page_info(page, "after_join_click")
        else:
            log("Join button not found, checking if already on form", "WARN")
            # Check if email field is already visible
            email_field = await wait_for_element(page, EMAIL_SELECTORS, timeout=5000, description="email field")
            if not email_field:
                await dump_page_info(page, "no_join_no_email")
                log("No Join button and no email field found", "ERROR")
                return False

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

        # Step 4: Submit
        log("Clicking submit...")
        clicked = await wait_and_click(page, SUBMIT_SELECTORS, timeout=10000, description="Submit button")
        if not clicked:
            await dump_page_info(page, "submit_not_found")
            log("Submit button not found", "ERROR")
            return False

        # Wait for signup to complete
        log("Waiting for signup completion...")
        try:
            await page.wait_for_url("**/dashboard**", timeout=45000)
            await page.wait_for_timeout(3000)
        except:
            # Check if we're already on dashboard
            if "dashboard" in page.url or await page.locator('text="Dashboard"').is_visible(timeout=5000):
                log("Already on dashboard")
            else:
                log(f"Signup may not have completed. Current URL: {page.url}", "WARN")
                await dump_page_info(page, "signup_complete")

        # Check for X/Twitter task (pass email/password for username generation)
        await handle_x_task(page, email, password)

        log("Signup completed successfully")
        return True

    except Exception as e:
        log(f"Signup failed: {e}", "ERROR")
        await dump_page_info(page, f"error_{int(time.time())}")
        return False

async def handle_x_task(page, email, password):
    """Handle X/Twitter verification task and save username"""
    try:
        # Check for X connect button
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
                    x_btn = btn
                    log(f"Found X button: {selector}")
                    break
            except:
                continue
        
        if not x_btn:
            log("No X/Twitter connect button found")
            return False
        
        log("Clicking X/Twitter connect button...")
        await x_btn.click()
        await page.wait_for_timeout(3000)
        
        # Handle OAuth popup - it might open in new tab/window
        # Wait for x.com OAuth page
        oauth_handled = False
        for _ in range(10):
            try:
                # Check all pages in context
                pages = page.context.pages
                for p in pages:
                    if "x.com" in p.url or "twitter.com" in p.url:
                        log(f"Found OAuth page: {p.url}")
                        # Wait for authorization
                        await p.wait_for_url("**/blipcards.app/**", timeout=60000)
                        log("OAuth completed, returned to app")
                        oauth_handled = True
                        break
                if oauth_handled:
                    break
            except:
                pass
            await asyncio.sleep(2)
        
        if not oauth_handled:
            # Try waiting on main page for redirect
            try:
                await page.wait_for_url("**/dashboard**", timeout=30000)
                log("Returned to dashboard after OAuth")
                oauth_handled = True
            except:
                pass
        
        # Wait for dashboard to fully load
        await page.wait_for_load_state("networkidle", timeout=15000)
        await page.wait_for_timeout(3000)
        
        # Now save X username via server function
        # The page should have the user's X username available
        # Try to find username input or get it from page
        username = None
        
        # Try to find username input field
        username_selectors = [
            'input[name="username"]',
            'input[placeholder*="username" i]',
            'input[placeholder*="Twitter" i]',
            'input[placeholder*="X username" i]',
            'input[id*="username" i]',
        ]
        
        for selector in username_selectors:
            try:
                inp = page.locator(selector).first
                if await inp.is_visible(timeout=2000):
                    # Get value or fill with generated username
                    val = await inp.input_value()
                    if val and val.strip():
                        username = val.strip()
                        break
                    else:
                        # Generate and fill username
                        username = f"user{rnd(8)}"
                        await inp.fill(username)
                        log(f"Filled X username: {username}")
                        break
            except:
                continue
        
        if not username:
            # Generate username
            username = f"user{rnd(8)}"
        
        # Call server function to save X username
        # Need to get auth token from page
        try:
            # Get token from localStorage
            token = await page.evaluate("""() => {
                return localStorage.getItem('supabase.auth.token') || 
                       localStorage.getItem('sb-access-token') ||
                       sessionStorage.getItem('supabase.auth.token') ||
                       '';
            }""")
            
            if token:
                # Parse token to get access_token
                try:
                    token_data = json.loads(token)
                    access_token = token_data.get('access_token') or token_data.get('accessToken') or token
                except:
                    access_token = token
                
                # Call server function
                result = await page.evaluate(f"""async () => {{
                    try {{
                        const response = await fetch('https://blipcards.app/_serverFn/verify-x-username', {{
                            method: 'POST',
                            headers: {{
                                'Content-Type': 'application/json',
                                'Authorization': 'Bearer {access_token}',
                                'X-Parent-Id': 'UNCENSAI',
                                'Origin': 'https://blipcards.app',
                                'Referer': 'https://blipcards.app/',
                            }},
                            body: JSON.stringify({{ username: '{username}' }})
                        }});
                        return await response.json();
                    }} catch (e) {{
                        return {{ error: e.message }};
                    }}
                }}""")
                
                if result and not result.get('error'):
                    log(f"✓ X username saved: {username} - {result}")
                    return True
                else:
                    log(f"Server function failed: {result}", "WARN")
        except Exception as e:
            log(f"Server function call failed: {e}", "WARN")
        
        # Fallback: Try clicking save button if exists
        save_selectors = [
            'button:has-text("Save")',
            'button:has-text("Save username")',
            'button:has-text("Submit")',
            'button:has-text("Continue")',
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
        
        log(f"X task completed (username: {username})", "INFO")
        return True
        
    except Exception as e:
        log(f"X task handling failed: {e}", "ERROR")
        return False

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