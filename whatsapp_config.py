"""
Configuration for WhatsApp sending.

Pick ONE method by setting WHATSAPP_METHOD below:

  "pywhatkit"  -> Free, uses your browser + WhatsApp Web. No setup needed
                  beyond being logged into WhatsApp Web. Less reliable —
                  depends on browser timing, screen being on, focus, etc.

  "cloud_api"  -> Official Meta WhatsApp Business Cloud API. Reliable,
                  sends silently in the background, no browser needed.
                  Free for normal shop message volumes, but requires a
                  one-time setup (Meta Business account + phone number).
                  See README.md section "Setting up the official WhatsApp
                  Business API" for step-by-step instructions.

Both methods share the exact same message text — only the delivery
mechanism changes.
"""

# Change this to "cloud_api" once you've completed the Meta setup steps
# in the README.
WHATSAPP_METHOD = "pywhatkit"

# --- Settings for the pywhatkit (free) method ---
PYWHATKIT_WAIT_TIME = 25      # seconds to wait for WhatsApp Web to load before typing
PYWHATKIT_CLOSE_TIME = 5      # seconds to wait before auto-closing the browser tab
DEFAULT_COUNTRY_CODE = "91"   # used when a customer's number has no country code (India = 91)

# --- Settings for the official Cloud API method ---
# Get these from https://developers.facebook.com/apps after setting up a
# WhatsApp Business app (see README for the full walkthrough).
CLOUD_API_ACCESS_TOKEN = ""          # e.g. "EAAxxxxxxxxxxxx..."
CLOUD_API_PHONE_NUMBER_ID = ""       # e.g. "123456789012345"
CLOUD_API_VERSION = "v21.0"          # Graph API version, update if Meta deprecates an old one

# Where every WhatsApp send attempt (success or failure) gets logged, so you
# can see exactly what happened without digging through the terminal.
WHATSAPP_LOG_FILE = "whatsapp_send_log.txt"
