"""
WhatsApp automation for the tailor shop system.

This file supports TWO sending methods, chosen in whatsapp_config.py:

1. "pywhatkit"  — Free, browser-based automation of WhatsApp Web.
2. "cloud_api"  — Official Meta WhatsApp Business Cloud API (reliable).

Read whatsapp_config.py to switch between them. Both share the same
message-building logic so the slip text looks identical either way.

WHY MESSAGES SOMETIMES DON'T DELIVER WITH "pywhatkit":
--------------------------------------------------------
pywhatkit doesn't actually call a WhatsApp delivery API — it opens
WhatsApp Web in your browser and *simulates typing and pressing Enter*,
like a robot using your keyboard. This means it can fail silently if:
  - the customer's number is in the wrong format (most common cause)
  - the browser window loses focus or another window pops up on top
  - WhatsApp Web hasn't fully loaded the contact's chat before typing starts
  - your computer is slow and the timing assumptions don't hold
  - your WhatsApp Web session expired

This version adds: phone number validation BEFORE attempting to send,
a persistent log file so failures are visible, and longer/safer default
timing. These fixes reduce failures but cannot make browser automation
100% reliable — that reliability gap is exactly why the official Cloud
API method exists below as a switchable alternative.

WHATSAPP'S OWN RULES:
Automating personal WhatsApp Web this way is against WhatsApp's terms of
service if used at high volume / commercially, and accounts that send many
automated messages risk being temporarily restricted. For a small shop
sending slips to its own customers occasionally, risk is low, but the
client should be aware. The Cloud API method is the WhatsApp-sanctioned
way to automate at any real scale.
"""

import os
import re
import time
import traceback
from datetime import datetime

import requests

import whatsapp_config as cfg

try:
    import pywhatkit as kit
except Exception:
    # pywhatkit (via pyautogui/mouseinfo) requires a real display (screen).
    # This import is wrapped broadly because on headless servers it raises
    # KeyError('DISPLAY') rather than ImportError. On a real desktop/laptop
    # with a screen, this import succeeds normally.
    kit = None


LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), cfg.WHATSAPP_LOG_FILE)


def _log(message):
    """Append a timestamped line to the WhatsApp send log file."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{timestamp}] {message}\n"
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass  # never let logging itself crash the order flow
    print(line, end="")


# ---------------------------------------------------------------------------
# Shared: message text + phone number validation
# ---------------------------------------------------------------------------

def build_slip_message(order, shop):
    """Build the text message body for the order slip."""
    lines = [
        f"*{shop['shop_name']}*",
        f"_{shop['shop_address']}_" if shop["shop_address"] else "",
        "",
        "🧵 *ORDER SLIP* 🧵",
        f"Token No: *{order['token_number']}*",
        "",
        f"Customer: {order['customer_name']}",
        f"Item: {order['cloth_name_snapshot']}",
        f"Price: ₹{order['price_snapshot']:.2f}",
        f"Order Date: {order['order_date']}",
    ]
    if order["delivery_date"]:
        lines.append(f"Delivery Date: {order['delivery_date']}")

    measurements = []
    for label, key in [
        ("Chest", "chest"), ("Waist", "waist"), ("Hip", "hip"),
        ("Length", "length"), ("Shoulder", "shoulder"),
        ("Sleeve", "sleeve"), ("Collar", "collar"),
    ]:
        val = order[key]
        if val:
            measurements.append(f"{label}: {val}\"")

    if measurements:
        lines.append("")
        lines.append("*Measurements:*")
        lines.append(" | ".join(measurements))

    if order["extra_notes"]:
        lines.append("")
        lines.append(f"Notes: {order['extra_notes']}")

    lines.append("")
    lines.append(f"Status: *{order['status']}*")
    lines.append("")
    lines.append("Please keep this token number safe — you'll need it to collect your order.")
    if shop["shop_phone"]:
        lines.append(f"Contact: {shop['shop_phone']}")

    return "\n".join([l for l in lines if l is not None])


class PhoneValidationError(Exception):
    pass


def normalize_and_validate_phone(phone):
    """
    Cleans up a phone number and ensures it has a country code.
    Raises PhoneValidationError with a clear message if the number looks
    invalid, INSTEAD OF silently sending to a wrong/garbled number.
    """
    raw = phone
    phone = re.sub(r"[\s\-()]", "", phone or "")

    if not phone:
        raise PhoneValidationError("Phone number is empty.")

    if not re.match(r"^\+?\d+$", phone):
        raise PhoneValidationError(
            f"'{raw}' contains letters or invalid characters — only digits and an optional + are allowed."
        )

    if phone.startswith("+"):
        digits = phone[1:]
    elif phone.startswith("0"):
        digits = phone[1:]
        phone = f"+{cfg.DEFAULT_COUNTRY_CODE}{digits}"
    else:
        digits = phone

    if not phone.startswith("+"):
        if len(digits) == 10:
            phone = f"+{cfg.DEFAULT_COUNTRY_CODE}{digits}"
        else:
            phone = f"+{digits}"

    digit_count = len(re.sub(r"\D", "", phone))
    if digit_count < 8 or digit_count > 15:
        raise PhoneValidationError(
            f"'{raw}' doesn't look like a valid phone number (got {digit_count} digits after cleanup). "
            "Double-check the number includes the area/country code if needed."
        )

    return phone


# ---------------------------------------------------------------------------
# Method 1: pywhatkit (free, browser automation)
# ---------------------------------------------------------------------------

def _send_via_pywhatkit(order, shop):
    if kit is None:
        msg = "pywhatkit is not available (not installed, or no display/screen on this machine)."
        _log(f"FAILED [{order['token_number']}] via pywhatkit: {msg}")
        return {"success": False, "error": msg}

    try:
        phone = normalize_and_validate_phone(order["customer_phone"])
    except PhoneValidationError as exc:
        _log(f"FAILED [{order['token_number']}] via pywhatkit: invalid phone — {exc}")
        return {"success": False, "error": str(exc)}

    message = build_slip_message(order, shop)

    now = datetime.now()
    send_minute = now.minute + 1
    send_hour = now.hour
    if send_minute >= 60:
        send_minute -= 60
        send_hour = (send_hour + 1) % 24

    _log(
        f"ATTEMPT [{order['token_number']}] via pywhatkit -> {phone} "
        f"(scheduled {send_hour:02d}:{send_minute:02d}, wait_time={cfg.PYWHATKIT_WAIT_TIME}s)"
    )

    try:
        kit.sendwhatmsg(
            phone_no=phone,
            message=message,
            time_hour=send_hour,
            time_min=send_minute,
            wait_time=cfg.PYWHATKIT_WAIT_TIME,
            tab_close=True,
            close_time=cfg.PYWHATKIT_CLOSE_TIME,
        )
        _log(f"BROWSER STEP COMPLETED [{order['token_number']}] -> {phone}. "
             f"NOTE: this confirms the browser automation ran without crashing — "
             f"it does NOT confirm WhatsApp actually delivered the message. "
             f"Please verify on screen that the message appeared in the chat.")
        return {
            "success": True,
            "note": "Browser automation completed. Please visually confirm the message sent correctly.",
        }
    except Exception as exc:
        traceback.print_exc()
        _log(f"FAILED [{order['token_number']}] via pywhatkit: {exc}")
        return {"success": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Method 2: Official WhatsApp Business Cloud API (reliable)
# ---------------------------------------------------------------------------

def _send_via_cloud_api(order, shop):
    if not cfg.CLOUD_API_ACCESS_TOKEN or not cfg.CLOUD_API_PHONE_NUMBER_ID:
        msg = (
            "Cloud API credentials are not configured. Set CLOUD_API_ACCESS_TOKEN "
            "and CLOUD_API_PHONE_NUMBER_ID in whatsapp_config.py — see README."
        )
        _log(f"FAILED [{order['token_number']}] via cloud_api: {msg}")
        return {"success": False, "error": msg}

    try:
        phone = normalize_and_validate_phone(order["customer_phone"])
    except PhoneValidationError as exc:
        _log(f"FAILED [{order['token_number']}] via cloud_api: invalid phone — {exc}")
        return {"success": False, "error": str(exc)}

    message = build_slip_message(order, shop)
    to_number = phone.lstrip("+")  # Cloud API wants digits only, no +

    url = (
        f"https://graph.facebook.com/{cfg.CLOUD_API_VERSION}/"
        f"{cfg.CLOUD_API_PHONE_NUMBER_ID}/messages"
    )
    headers = {
        "Authorization": f"Bearer {cfg.CLOUD_API_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "text",
        "text": {"body": message},
    }

    _log(f"ATTEMPT [{order['token_number']}] via cloud_api -> {phone}")

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=15)
        data = response.json()
        if response.status_code == 200 and "messages" in data:
            wamid = data["messages"][0].get("id", "")
            _log(f"SUCCESS [{order['token_number']}] via cloud_api -> {phone} (id={wamid})")
            return {"success": True}
        else:
            error_detail = data.get("error", {}).get("message", str(data))
            _log(f"FAILED [{order['token_number']}] via cloud_api: {error_detail}")
            return {"success": False, "error": error_detail}
    except requests.exceptions.RequestException as exc:
        _log(f"FAILED [{order['token_number']}] via cloud_api: network error — {exc}")
        return {"success": False, "error": f"Network error: {exc}"}
    except Exception as exc:
        traceback.print_exc()
        _log(f"FAILED [{order['token_number']}] via cloud_api: {exc}")
        return {"success": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Public entry point used by app.py — picks the method from config
# ---------------------------------------------------------------------------

def send_order_slip_whatsapp(order, shop):
    """
    Sends the order slip via WhatsApp using whichever method is configured
    in whatsapp_config.WHATSAPP_METHOD.

    Returns: {"success": True} or {"success": False, "error": "..."}
    """
    if cfg.WHATSAPP_METHOD == "cloud_api":
        return _send_via_cloud_api(order, shop)
    return _send_via_pywhatkit(order, shop)


def get_recent_log_lines(n=20):
    """Returns the last n lines of the WhatsApp send log, newest last."""
    if not os.path.exists(LOG_PATH):
        return []
    try:
        with open(LOG_PATH, "r", encoding="utf-8") as f:
            lines = f.readlines()
        return [l.rstrip("\n") for l in lines[-n:]]
    except Exception:
        return []
