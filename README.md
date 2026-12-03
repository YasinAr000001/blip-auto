# Blip Cards Auto Script

## VPS/Server (Ubuntu/Debian)

```bash
# 1. Update system
sudo apt update && sudo apt upgrade -y

# 2. Install system dependencies
sudo apt install -y \
  xvfb \
  libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 \
  libcups2 libdrm2 libxkbcommon0 libxcomposite1 \
  libxdamage1 libxfixes3 libxrandr2 libgbm1 libasound2 \
  fonts-liberation libappindicator3-1

# 3. Install Python
sudo apt install -y python3 python3-pip python3-venv

# 4. Create project directory
mkdir -p ~/blip-auto && cd ~/blip-auto

# 5. Create virtual environment
python3 -m venv venv
source venv/bin/activate

# 5. Install Playwright
pip install playwright

# 6. Install Chromium
playwright install chromium
playwright install-deps chromium

# 6. Verify
python -c "from playwright.async_api import async_playwright; print('OK')"
```

## Termux (Android)

```bash
# 1. Install proot-distro
pkg install proot-distro

# 2. Install Ubuntu
proot-distro install ubuntu

# 3. Enter Ubuntu
proot-distro login ubuntu

# 4. Inside Ubuntu, run the VPS commands above
```

## Run Script

```bash
# Activate venv (if using venv)
source venv/bin/activate

# Run with code
python blip_auto_playwright.py --code 4523F5 --target 10 --delay 6

# Debug mode (visible browser)
python blip_auto_playwright.py --no-headless --target 1
```

## Required Files in ~/blip-auto/

- `blip_auto_playwright.py` - Main script
- `venv/` - Virtual environment (auto-created)

That's it. No other setup needed.