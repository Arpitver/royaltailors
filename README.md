# Royal Tailors — Shop Management System

A complete tailor shop website: customers browse your cloth catalog online,
and you (the tailor) take orders from an admin panel that automatically
sends the order slip to the customer on WhatsApp.

---

## What's included

- **Public website** — customers see your catalog (photos, prices, categories) and can track an order by token number.
- **Admin panel** (password protected) — manage the catalog, create new orders, track status (Pending → Stitching → Ready → Delivered), and resend WhatsApp slips.
- **Automatic WhatsApp slip** — when you create an order, a slip with the customer's name, cloth, price, measurements, delivery date, and a unique token number is sent to their WhatsApp number automatically.
- **Warehouse / inventory management** — track raw materials (fabric, buttons, thread...) and ready-made stock separately. Set a "recipe" for each cloth item so raw materials are automatically deducted whenever a custom order is created. Every stock change is logged with what, how much, why, and when.
- **SQLite database** — no separate database software to install. Your data is stored in a single file (`tailor_shop.db`) that's created automatically the first time you run the app.

---

## 1. Requirements

- A Windows, Mac, or Linux computer.
- **Python 3.10 or newer** installed. Check by opening a terminal/command prompt and typing:
  ```
  python --version
  ```
  If you don't have Python, download it from [python.org/downloads](https://python.org/downloads) (on Windows, tick "Add Python to PATH" during install).
- **Google Chrome or another browser** installed, with **WhatsApp Web logged in** (open web.whatsapp.com once and scan the QR code with your phone — after that it stays logged in).
- An internet connection.

---

## 2. First-time setup

1. Unzip this folder somewhere on your computer, e.g. `Desktop/tailor_shop`.
2. Open a terminal/command prompt **inside that folder**.
   - Windows: open the folder in File Explorer, click the address bar, type `cmd`, press Enter.
   - Mac: right-click the folder → "New Terminal at Folder" (or use `cd` to navigate there).
3. Install the required packages:
   ```
   pip install -r requirements.txt
   ```
   (On Mac/Linux, if `pip` isn't found, try `pip3` instead.)
4. Start the app:
   ```
   python app.py
   ```
   (Use `python3` instead of `python` if needed.)
5. You'll see a message like `Running on http://127.0.0.1:5000`. Leave this terminal window open — closing it stops the website.
6. Open your browser and go to: **http://127.0.0.1:5000**

That's your public catalog page. To manage the shop, go to:
**http://127.0.0.1:5000/admin/login**

**Default login:**
- Username: `admin`
- Password: `admin123`

⚠️ **Change this password immediately** after first login (Admin → Settings → Change Password).

---

## 3. Day-to-day use

### Adding cloths to your catalog
Admin panel → **Manage Cloths** → **+ Add Cloth/Item**. Add a name, category, price, a starting ready-made stock count (if you sell off-the-rack too — leave at 0 if not), a short description, and a photo if you have one. This appears instantly on your public website.

After adding an item, you're taken straight to its **recipe** page — see Section 4 below.

### Taking a new custom (stitched-to-order) order
Admin panel → **+ New Custom Order**:
1. Enter the customer's name and phone number (this is the WhatsApp number the slip goes to).
2. Select which cloth/item they want stitched.
3. Enter measurements (chest, waist, hip, length, shoulder, sleeve, collar — leave blank any you don't need).
4. Set a delivery date and any notes.
5. Click **Create order & send WhatsApp slip**.

The system generates a unique token number (like `TLR-2026-X7K9`), saves the order, **automatically deducts the raw materials this item's recipe calls for** (see Section 4), and sends the slip to the customer's WhatsApp.

### Selling a ready-made item off the rack
Admin panel → **+ Sell Ready-Made**: pick the customer, the item, and quantity. This deducts from that item's ready-made stock count (not raw materials, since it's already made) and sends a slip just like a custom order.

### Updating order status
Open any order from **All Orders** and use the status dropdown to move it from Pending → Stitching → Ready → Delivered.

### Customers tracking their own order
Customers can go to your website → **Track Order** → enter their token number + phone number to see their order status anytime, without calling the shop.

---

## 4. Warehouse: raw materials, recipes, and stock

This is the part that keeps your stock numbers honest without you having to update them by hand every time you stitch something.

### The three pieces, and how they connect

1. **Raw materials** (Admin → **Raw Materials & Stock**) — things you buy in bulk and use across many items: fabric, thread, buttons, zippers, lining, etc. Each has a unit (meters, pcs, kg...), a current quantity, and a low-stock alert threshold.

2. **Recipes** (Catalog → any item → **Recipe**) — for each cloth/item in your catalog, you say which raw materials (and how much of each) it takes to make ONE unit. For example, "1 Cotton Kurta = 2.5 meters Cotton Fabric + 8 Buttons."

3. **Ready-made (finished goods) stock** — a separate number per catalog item for ready-to-sell stock, completely independent from custom orders. Adjust it from Catalog → edit item → **Ready-made stock**.

### What happens automatically

- **Create a custom order** → the system looks up that item's recipe and deducts the raw materials used, tagged with that order's token number, logged in the **Stock Movement Log**.
- **Sell a ready-made item** → only the ready-made stock count goes down. Raw materials are untouched (the item was already made, nothing new was cut or stitched).
- **Stock running low** → if a raw material drops to or below its alert threshold, you'll see a red warning banner right on the Dashboard, plus a small red count badge next to "Raw Materials & Stock" in the sidebar.

### An important design choice: orders are never blocked by low stock

If you create a custom order for an item whose recipe needs more material than you currently have logged, the order still goes through — you'll just get a warning that stock has gone negative for that material. This is intentional: a tailor often has material on hand that just hasn't been logged into the system yet (a new bolt of fabric that arrived this morning, for instance), and blocking real customer orders over a bookkeeping gap would cause more harm than the gap itself. The shortage is fully visible afterward on the Dashboard and the Stock Movement Log, so you can fix the numbers (or actually reorder) without the order itself getting stuck.

### Setting up your first recipe (example)

1. Add raw materials: Admin → **+ Add Raw Material** → "Cotton Fabric", unit "meters", starting stock 50, low-stock alert at 10. Repeat for "Buttons" (unit "pcs", stock 200, alert 20).
2. Go to Catalog → your "Cotton Kurta" item → **Recipe**.
3. Add "Cotton Fabric" with quantity 2.5, then add "Buttons" with quantity 8.
4. From now on, every custom Cotton Kurta order automatically takes 2.5 meters of fabric and 8 buttons off your stock.

### Stock Movement Log
Admin → **Stock Movement Log** shows every single stock change — additions, custom-order deductions, ready-made sales, manual corrections — each with a timestamp, the reason, and (for order-related changes) the order's token number. Filter by Raw Materials or Finished Goods using the tabs at the top.

---

## 5. Two ways to send WhatsApp messages — pick one

The system supports **two methods**. You choose which one is active by editing one line in `whatsapp_config.py`:

```python
WHATSAPP_METHOD = "pywhatkit"   # or "cloud_api"
```

### Method A: "pywhatkit" — Free, browser automation (the default)

This is what's switched on out of the box.

- ✅ **Free** — no account or per-message charges.
- ⚠️ **Your computer must be on, unlocked, and have a browser available** at the moment you click "Create order." The app briefly opens a WhatsApp Web browser tab, types the message, and sends it — this takes about 25-30 seconds and you'll see it happen on screen.
- ⚠️ **WhatsApp Web must already be logged in** on that browser (scan the QR code once at web.whatsapp.com, it stays logged in for weeks).
- ⚠️ Don't close the browser tab while it's sending, and don't click into other windows — it's literally typing with your mouse/keyboard simulated, so anything that steals focus can break it.
- ⚠️ Create orders one at a time, not back-to-back, so the automation doesn't overlap.

**Why messages sometimes don't deliver with this method:** `pywhatkit` doesn't talk to a WhatsApp delivery server — it opens your browser and simulates a person typing the message and pressing Enter. It can fail silently if the customer's number is in the wrong format, the browser window loses focus, the chat hasn't fully loaded yet, or your computer is a bit slow. This is the nature of browser automation, not a bug that gets "fixed" once and for all — it's why Method B below exists.

**What's been added to reduce these failures:**
- The phone number is checked and cleaned up *before* anything is sent. If it looks invalid, you get an immediate clear error instead of a silent failure.
- Every attempt — success, failure, or "ran but unconfirmed" — is written to a log you can check anytime: Admin → **WhatsApp Log**.
- After sending, glance at the screen to confirm the message actually appears in the chat. The system tells you "browser step completed" rather than claiming delivery, because browser automation can run all its steps and still not land in the chat if something shifted at the wrong moment.
- If a send fails, the order is still saved — click **"Resend WhatsApp slip"** from the order page to try again.

### Method B: "cloud_api" — Official WhatsApp Business API (reliable)

This is the WhatsApp-sanctioned way to send automated messages. It sends silently in the background — no browser, no screen needed, works even if the shop computer is asleep.

- ✅ Free for normal shop message volumes (Meta's free tier covers thousands of messages/month for typical small business use).
- ✅ Reliable — when it returns success, WhatsApp's servers have actually accepted the message.
- ⚠️ One-time setup required (15-30 minutes), and Meta needs to verify your business phone number.

**Setup steps:**
1. Go to [developers.facebook.com](https://developers.facebook.com) and create a free developer account (use the shop's email).
2. Click **My Apps → Create App → choose "Business"** as the app type.
3. In your new app's dashboard, find **WhatsApp** in the product list and click **Set up**.
4. Meta gives you a **test phone number** and a **temporary access token** immediately — good enough to test with right away (token expires in 24 hours, just for testing).
5. Under **WhatsApp → API Setup**, copy:
   - **Phone number ID**
   - **Temporary access token** (or generate a permanent one under **System Users** for production use)
6. Open `whatsapp_config.py` in this project and fill in:
   ```python
   WHATSAPP_METHOD = "cloud_api"
   CLOUD_API_ACCESS_TOKEN = "paste your token here"
   CLOUD_API_PHONE_NUMBER_ID = "paste your phone number ID here"
   ```
7. Save, restart the app (`python app.py`), and create a test order — check the **WhatsApp Log** page in admin to confirm it shows "SUCCESS."
8. To move from a test number to your shop's actual WhatsApp number, follow Meta's **"Add a phone number"** flow in the same dashboard — this requires verifying the number by SMS/call and may need basic business details.

If a step in the Meta dashboard looks different from what's described here (Meta updates their UI periodically), search "WhatsApp Cloud API quickstart" for the current screens, or ask your developer to walk through it with you.

---

## 6. Backing up your data

Everything (catalog, orders, customer phone numbers, raw materials, stock levels, and the full stock movement history) lives in one file: **`tailor_shop.db`** in this folder. To back up, just copy that file somewhere safe (a USB drive, Google Drive, etc.) regularly. To restore, replace it with the backup copy while the app is stopped.

---

## 7. Troubleshooting

| Problem | Fix |
|---|---|
| "Port 5000 already in use" | Close any other running copy of the app, or another program using that port, then try again. |
| WhatsApp message never sends | Check Admin → **WhatsApp Log** first — it tells you exactly why (bad number, browser issue, etc). Make sure web.whatsapp.com is logged in and your phone has internet. Try "Resend WhatsApp slip." If this keeps happening, consider switching to Method B (Cloud API) in Section 5. |
| Forgot admin password | Stop the app, delete `tailor_shop.db`, restart — this resets everything to default (admin/admin123) but **also erases all your orders, catalog, and stock data**, so only do this if you have no real data yet. (Ask your developer for a safer password-reset script if you already have live data.) |
| Photos not showing | Check the image file is under 5 MB and is a .jpg, .png, or .webp file. |
| Raw material stock looks wrong / went negative | Check the **Stock Movement Log** — every change is listed with a reason and timestamp, so you can trace exactly what happened. Negative stock is allowed on purpose (see Section 4) so orders aren't blocked, but it's a sign to do a manual recount and adjust. |
| Can't sell more ready-made stock than shown | This is intentional — ready-made sales are capped at what's actually in stock. Add more stock from Catalog → edit item → "Ready-made stock" first. |

---

## 8. Security note for going live

This setup (`python app.py`) is meant for **local use on the shop's own computer**, which is what was requested. If you ever want this accessible from outside the shop (e.g., a real public website address), it needs a few additional production steps — a proper web server, HTTPS, and a stronger secret key — which your developer can set up when you're ready for that step.
