"""
Tailor Shop Management System
------------------------------
Flask app with:
 - Public catalog (customers browse cloths/services)
 - Admin panel (login protected): manage catalog, create orders, track status
 - WhatsApp automation: sends an order slip to the customer automatically
 - SQLite database (no external DB server needed)

Run with: python app.py
Then open: http://127.0.0.1:5000
Admin login: http://127.0.0.1:5000/admin/login
"""

import os
import sqlite3
import random
import string
from datetime import datetime, date
from functools import wraps

from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, g, send_from_directory, jsonify
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

from whatsapp_sender import send_order_slip_whatsapp, get_recent_log_lines
import whatsapp_config
import inventory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "tailor_shop.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
ALLOWED_EXT = {"png", "jpg", "jpeg", "webp"}

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-this-secret-key-in-production"
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB upload limit

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS admin_user (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS shop_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            shop_name TEXT NOT NULL DEFAULT 'Royal Tailors',
            shop_address TEXT DEFAULT '',
            shop_phone TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS cloth_item (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'Other',
            description TEXT DEFAULT '',
            price REAL NOT NULL DEFAULT 0,
            image_filename TEXT DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1,
            finished_stock_qty REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS raw_material (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            unit TEXT NOT NULL DEFAULT 'pcs',
            quantity_in_stock REAL NOT NULL DEFAULT 0,
            low_stock_threshold REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS cloth_recipe (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cloth_item_id INTEGER NOT NULL,
            raw_material_id INTEGER NOT NULL,
            quantity_required REAL NOT NULL DEFAULT 0,
            FOREIGN KEY (cloth_item_id) REFERENCES cloth_item (id) ON DELETE CASCADE,
            FOREIGN KEY (raw_material_id) REFERENCES raw_material (id) ON DELETE CASCADE,
            UNIQUE (cloth_item_id, raw_material_id)
        );

        CREATE TABLE IF NOT EXISTS stock_movement (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_type TEXT NOT NULL,
            item_id INTEGER NOT NULL,
            item_name_snapshot TEXT NOT NULL,
            change_qty REAL NOT NULL,
            resulting_qty REAL NOT NULL,
            reason TEXT NOT NULL,
            reference TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS customer_order (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token_number TEXT UNIQUE NOT NULL,
            customer_name TEXT NOT NULL,
            customer_phone TEXT NOT NULL,
            cloth_item_id INTEGER,
            cloth_name_snapshot TEXT NOT NULL,
            price_snapshot REAL NOT NULL DEFAULT 0,
            chest TEXT DEFAULT '',
            waist TEXT DEFAULT '',
            hip TEXT DEFAULT '',
            length TEXT DEFAULT '',
            shoulder TEXT DEFAULT '',
            sleeve TEXT DEFAULT '',
            collar TEXT DEFAULT '',
            extra_notes TEXT DEFAULT '',
            order_date TEXT NOT NULL,
            delivery_date TEXT,
            status TEXT NOT NULL DEFAULT 'Pending',
            order_type TEXT NOT NULL DEFAULT 'Custom',
            whatsapp_sent INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (cloth_item_id) REFERENCES cloth_item (id) ON DELETE SET NULL
        );
        """
    )
    # Migration: add columns to tables that may already exist from an earlier version
    existing_cols = [r[1] for r in db.execute("PRAGMA table_info(cloth_item)").fetchall()]
    if "finished_stock_qty" not in existing_cols:
        db.execute("ALTER TABLE cloth_item ADD COLUMN finished_stock_qty REAL NOT NULL DEFAULT 0")
    existing_order_cols = [r[1] for r in db.execute("PRAGMA table_info(customer_order)").fetchall()]
    if "order_type" not in existing_order_cols:
        db.execute("ALTER TABLE customer_order ADD COLUMN order_type TEXT NOT NULL DEFAULT 'Custom'")
    # Default shop settings row
    db.execute(
        "INSERT OR IGNORE INTO shop_settings (id, shop_name, shop_address, shop_phone) "
        "VALUES (1, 'Royal Tailors', 'Main Market, Lucknow', '9999999999')"
    )
    # Default admin user: username=admin password=admin123 (CHANGE THIS)
    cur = db.execute("SELECT COUNT(*) FROM admin_user")
    if cur.fetchone()[0] == 0:
        db.execute(
            "INSERT INTO admin_user (username, password_hash) VALUES (?, ?)",
            ("admin", generate_password_hash("admin123")),
        )
    db.commit()
    db.close()


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXT


def generate_token():
    """Generate a unique order token like TLR-2026-X7K9."""
    chars = string.ascii_uppercase + string.digits
    suffix = "".join(random.choices(chars, k=4))
    return f"TLR-{date.today().year}-{suffix}"


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("admin_login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


@app.before_request
def load_sidebar_low_stock_count():
    """Makes a low-stock count available to base_admin.html on every admin
    page, without each route having to fetch it individually."""
    if session.get("admin_logged_in"):
        try:
            db = get_db()
            g.sidebar_low_stock_count = len(inventory.get_low_stock_materials(db))
        except Exception:
            g.sidebar_low_stock_count = 0


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute(
            "SELECT * FROM admin_user WHERE username = ?", (username,)
        ).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session["admin_logged_in"] = True
            session["admin_username"] = user["username"]
            flash("Welcome back!", "success")
            next_url = request.args.get("next") or url_for("admin_dashboard")
            return redirect(next_url)
        flash("Wrong username or password.", "error")
    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("admin_login"))


# ---------------------------------------------------------------------------
# Public site
# ---------------------------------------------------------------------------

@app.route("/")
def public_home():
    db = get_db()
    shop = db.execute("SELECT * FROM shop_settings WHERE id = 1").fetchone()
    category = request.args.get("category", "All")
    if category and category != "All":
        items = db.execute(
            "SELECT * FROM cloth_item WHERE is_active = 1 AND category = ? ORDER BY created_at DESC",
            (category,),
        ).fetchall()
    else:
        items = db.execute(
            "SELECT * FROM cloth_item WHERE is_active = 1 ORDER BY created_at DESC"
        ).fetchall()
    categories = db.execute(
        "SELECT DISTINCT category FROM cloth_item WHERE is_active = 1 ORDER BY category"
    ).fetchall()
    return render_template(
        "public_catalog.html",
        shop=shop,
        items=items,
        categories=[c["category"] for c in categories],
        active_category=category,
    )


@app.route("/track")
def public_track():
    """Customer can check order status by token number + phone."""
    token = request.args.get("token", "").strip()
    phone = request.args.get("phone", "").strip()
    order = None
    searched = bool(token or phone)
    if token and phone:
        db = get_db()
        order = db.execute(
            "SELECT * FROM customer_order WHERE token_number = ? AND customer_phone = ?",
            (token, phone),
        ).fetchone()
    return render_template("public_track.html", order=order, searched=searched, token=token, phone=phone)


@app.route("/static/uploads/<filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


# ---------------------------------------------------------------------------
# Admin: dashboard
# ---------------------------------------------------------------------------

@app.route("/admin")
@login_required
def admin_dashboard():
    db = get_db()
    stats = {
        "total_items": db.execute("SELECT COUNT(*) FROM cloth_item").fetchone()[0],
        "total_orders": db.execute("SELECT COUNT(*) FROM customer_order").fetchone()[0],
        "pending": db.execute("SELECT COUNT(*) FROM customer_order WHERE status='Pending'").fetchone()[0],
        "stitching": db.execute("SELECT COUNT(*) FROM customer_order WHERE status='Stitching'").fetchone()[0],
        "ready": db.execute("SELECT COUNT(*) FROM customer_order WHERE status='Ready'").fetchone()[0],
        "delivered": db.execute("SELECT COUNT(*) FROM customer_order WHERE status='Delivered'").fetchone()[0],
        "total_materials": db.execute("SELECT COUNT(*) FROM raw_material").fetchone()[0],
    }
    recent_orders = db.execute(
        "SELECT * FROM customer_order ORDER BY created_at DESC LIMIT 8"
    ).fetchall()
    low_stock = inventory.get_low_stock_materials(db)
    return render_template(
        "admin_dashboard.html", stats=stats, recent_orders=recent_orders, low_stock=low_stock
    )


# ---------------------------------------------------------------------------
# Admin: catalog (cloth items) management
# ---------------------------------------------------------------------------

@app.route("/admin/catalog")
@login_required
def admin_catalog():
    db = get_db()
    items = db.execute("SELECT * FROM cloth_item ORDER BY created_at DESC").fetchall()
    return render_template("admin_catalog.html", items=items)


@app.route("/admin/catalog/new", methods=["GET", "POST"])
@login_required
def admin_catalog_new():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        category = request.form.get("category", "Other").strip() or "Other"
        description = request.form.get("description", "").strip()
        price = request.form.get("price", "0").strip()
        finished_stock = request.form.get("finished_stock_qty", "0").strip()
        try:
            price_val = float(price)
        except ValueError:
            price_val = 0.0
        try:
            finished_stock_val = float(finished_stock)
        except ValueError:
            finished_stock_val = 0.0

        if not name:
            flash("Cloth/item name is required.", "error")
            return render_template("admin_catalog_form.html", item=None)

        filename = ""
        file = request.files.get("image")
        if file and file.filename and allowed_file(file.filename):
            filename = secure_filename(f"{int(datetime.now().timestamp())}_{file.filename}")
            file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))

        db = get_db()
        cur = db.execute(
            """INSERT INTO cloth_item (name, category, description, price, image_filename,
               is_active, finished_stock_qty, created_at)
               VALUES (?, ?, ?, ?, ?, 1, ?, ?)""",
            (name, category, description, price_val, filename, finished_stock_val, datetime.now().isoformat()),
        )
        db.commit()
        new_id = cur.lastrowid
        if finished_stock_val > 0:
            inventory.record_movement(
                db, "finished_good", new_id, name, finished_stock_val, finished_stock_val,
                "Initial stock on creation",
            )
            db.commit()
        flash(f'"{name}" added to catalog. Set up its material recipe next if it needs raw materials.', "success")
        return redirect(url_for("admin_catalog_recipe", item_id=new_id))

    return render_template("admin_catalog_form.html", item=None)


@app.route("/admin/catalog/<int:item_id>/edit", methods=["GET", "POST"])
@login_required
def admin_catalog_edit(item_id):
    db = get_db()
    item = db.execute("SELECT * FROM cloth_item WHERE id = ?", (item_id,)).fetchone()
    if not item:
        flash("Item not found.", "error")
        return redirect(url_for("admin_catalog"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        category = request.form.get("category", "Other").strip() or "Other"
        description = request.form.get("description", "").strip()
        price = request.form.get("price", "0").strip()
        is_active = 1 if request.form.get("is_active") == "on" else 0
        try:
            price_val = float(price)
        except ValueError:
            price_val = 0.0

        filename = item["image_filename"]
        file = request.files.get("image")
        if file and file.filename and allowed_file(file.filename):
            filename = secure_filename(f"{int(datetime.now().timestamp())}_{file.filename}")
            file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))

        db.execute(
            """UPDATE cloth_item SET name=?, category=?, description=?, price=?,
               image_filename=?, is_active=? WHERE id=?""",
            (name, category, description, price_val, filename, is_active, item_id),
        )
        db.commit()
        flash(f'"{name}" updated.', "success")
        return redirect(url_for("admin_catalog"))

    return render_template("admin_catalog_form.html", item=item)


@app.route("/admin/catalog/<int:item_id>/delete", methods=["POST"])
@login_required
def admin_catalog_delete(item_id):
    db = get_db()
    item = db.execute("SELECT * FROM cloth_item WHERE id = ?", (item_id,)).fetchone()
    if item:
        db.execute("DELETE FROM cloth_item WHERE id = ?", (item_id,))
        db.commit()
        flash(f'"{item["name"]}" removed from catalog.', "success")
    return redirect(url_for("admin_catalog"))


@app.route("/admin/catalog/<int:item_id>/recipe", methods=["GET", "POST"])
@login_required
def admin_catalog_recipe(item_id):
    db = get_db()
    item = db.execute("SELECT * FROM cloth_item WHERE id = ?", (item_id,)).fetchone()
    if not item:
        flash("Item not found.", "error")
        return redirect(url_for("admin_catalog"))

    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            material_id = request.form.get("raw_material_id", "").strip()
            quantity = request.form.get("quantity_required", "").strip()
            try:
                qty_val = float(quantity)
            except ValueError:
                qty_val = 0
            if material_id and qty_val > 0:
                try:
                    db.execute(
                        "INSERT INTO cloth_recipe (cloth_item_id, raw_material_id, quantity_required) VALUES (?, ?, ?)",
                        (item_id, material_id, qty_val),
                    )
                    db.commit()
                    flash("Material added to recipe.", "success")
                except sqlite3.IntegrityError:
                    flash("That material is already in this recipe. Edit its quantity instead.", "error")
            else:
                flash("Select a material and enter a quantity greater than 0.", "error")
        elif action == "remove":
            recipe_id = request.form.get("recipe_id", "")
            db.execute("DELETE FROM cloth_recipe WHERE id = ? AND cloth_item_id = ?", (recipe_id, item_id))
            db.commit()
            flash("Material removed from recipe.", "success")
        return redirect(url_for("admin_catalog_recipe", item_id=item_id))

    recipe = inventory.get_recipe_for_cloth(db, item_id)
    materials = db.execute("SELECT * FROM raw_material ORDER BY name").fetchall()
    used_material_ids = {r["raw_material_id"] for r in recipe}
    available_materials = [m for m in materials if m["id"] not in used_material_ids]
    return render_template(
        "admin_catalog_recipe.html", item=item, recipe=recipe, available_materials=available_materials
    )


@app.route("/admin/catalog/<int:item_id>/stock", methods=["POST"])
@login_required
def admin_catalog_stock_adjust(item_id):
    db = get_db()
    item = db.execute("SELECT * FROM cloth_item WHERE id = ?", (item_id,)).fetchone()
    if not item:
        flash("Item not found.", "error")
        return redirect(url_for("admin_catalog"))

    change = request.form.get("change_qty", "0").strip()
    reason = request.form.get("reason", "Manual adjustment").strip() or "Manual adjustment"
    try:
        change_val = float(change)
    except ValueError:
        change_val = 0

    if change_val == 0:
        flash("Enter a non-zero quantity to add or remove.", "error")
        return redirect(url_for("admin_catalog_edit", item_id=item_id))

    try:
        new_qty = inventory.adjust_finished_stock(db, item_id, change_val, reason, allow_negative=False)
        db.commit()
        flash(f'Ready-made stock for "{item["name"]}" updated to {new_qty:.0f}.', "success")
    except inventory.InsufficientStockError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin_catalog_edit", item_id=item_id))


# ---------------------------------------------------------------------------
# Admin: orders (the "enter customer + cloth" screen)
# ---------------------------------------------------------------------------

@app.route("/admin/orders")
@login_required
def admin_orders():
    db = get_db()
    status_filter = request.args.get("status", "All")
    if status_filter and status_filter != "All":
        orders = db.execute(
            "SELECT * FROM customer_order WHERE status = ? ORDER BY created_at DESC",
            (status_filter,),
        ).fetchall()
    else:
        orders = db.execute(
            "SELECT * FROM customer_order ORDER BY created_at DESC"
        ).fetchall()
    return render_template("admin_orders.html", orders=orders, status_filter=status_filter)


@app.route("/admin/orders/new", methods=["GET", "POST"])
@login_required
def admin_orders_new():
    db = get_db()
    cloth_items = db.execute(
        "SELECT * FROM cloth_item WHERE is_active = 1 ORDER BY category, name"
    ).fetchall()
    shop = db.execute("SELECT * FROM shop_settings WHERE id = 1").fetchone()

    if request.method == "POST":
        customer_name = request.form.get("customer_name", "").strip()
        customer_phone = request.form.get("customer_phone", "").strip()
        cloth_item_id = request.form.get("cloth_item_id", "").strip()
        delivery_date = request.form.get("delivery_date", "").strip()
        measurements = {
            field: request.form.get(field, "").strip()
            for field in ["chest", "waist", "hip", "length", "shoulder", "sleeve", "collar"]
        }
        extra_notes = request.form.get("extra_notes", "").strip()

        errors = []
        if not customer_name:
            errors.append("Customer name is required.")
        if not customer_phone:
            errors.append("Customer phone number is required.")
        if not cloth_item_id:
            errors.append("Please select a cloth/item.")

        cloth = None
        if cloth_item_id:
            cloth = db.execute("SELECT * FROM cloth_item WHERE id = ?", (cloth_item_id,)).fetchone()
            if not cloth:
                errors.append("Selected cloth item not found.")

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template(
                "admin_order_form.html", cloth_items=cloth_items, form=request.form
            )

        # Generate a unique token
        token = generate_token()
        db_check = db.execute("SELECT id FROM customer_order WHERE token_number = ?", (token,)).fetchone()
        while db_check:
            token = generate_token()
            db_check = db.execute("SELECT id FROM customer_order WHERE token_number = ?", (token,)).fetchone()

        order_date = date.today().isoformat()

        cur = db.execute(
            """INSERT INTO customer_order
               (token_number, customer_name, customer_phone, cloth_item_id, cloth_name_snapshot,
                price_snapshot, chest, waist, hip, length, shoulder, sleeve, collar,
                extra_notes, order_date, delivery_date, status, order_type, whatsapp_sent, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', 'Custom', 0, ?)""",
            (
                token, customer_name, customer_phone, cloth["id"], cloth["name"],
                cloth["price"], measurements["chest"], measurements["waist"], measurements["hip"],
                measurements["length"], measurements["shoulder"], measurements["sleeve"],
                measurements["collar"], extra_notes, order_date, delivery_date or None,
                datetime.now().isoformat(),
            ),
        )
        db.commit()
        order_id = cur.lastrowid

        # Auto-deduct raw materials per this cloth item's recipe. Stock is
        # allowed to go negative rather than blocking the order outright —
        # the tailor may have material on hand that just isn't logged yet —
        # but the shortage becomes visible on the Inventory page either way.
        is_available, shortages = inventory.check_recipe_availability(db, cloth["id"])
        inventory.consume_recipe_for_order(db, cloth["id"], token, allow_negative=True)
        db.commit()
        if not is_available:
            short_list = ", ".join(
                f"{s['material_name']} (short by {s['short_by']:.1f} {s['unit']})" for s in shortages
            )
            flash(
                f"Heads up: this order used more raw material than you have in stock — {short_list}. "
                f"Stock now shows negative for these. Restock soon from the Inventory page.",
                "warning",
            )

        # Attempt WhatsApp send
        order = db.execute("SELECT * FROM customer_order WHERE id = ?", (order_id,)).fetchone()
        result = send_order_slip_whatsapp(order, shop)
        if result.get("success"):
            db.execute("UPDATE customer_order SET whatsapp_sent = 1 WHERE id = ?", (order_id,))
            db.commit()
            if result.get("note"):
                flash(
                    f"Order {token} created. {result['note']} "
                    f"Check the WhatsApp Log page if you're unsure.",
                    "warning",
                )
            else:
                flash(f"Order {token} created and WhatsApp slip sent to {customer_phone}.", "success")
        else:
            flash(
                f"Order {token} created, but WhatsApp could not be sent automatically: "
                f"{result.get('error', 'unknown error')}. You can resend it from the order page, "
                f"or check the WhatsApp Log page for details.",
                "warning",
            )

        return redirect(url_for("admin_order_detail", order_id=order_id))

    return render_template("admin_order_form.html", cloth_items=cloth_items, form={})


@app.route("/admin/orders/<int:order_id>")
@login_required
def admin_order_detail(order_id):
    db = get_db()
    order = db.execute("SELECT * FROM customer_order WHERE id = ?", (order_id,)).fetchone()
    shop = db.execute("SELECT * FROM shop_settings WHERE id = 1").fetchone()
    if not order:
        flash("Order not found.", "error")
        return redirect(url_for("admin_orders"))
    return render_template("admin_order_detail.html", order=order, shop=shop)


@app.route("/admin/orders/<int:order_id>/status", methods=["POST"])
@login_required
def admin_order_status(order_id):
    new_status = request.form.get("status")
    valid_statuses = {"Pending", "Stitching", "Ready", "Delivered"}
    if new_status not in valid_statuses:
        flash("Invalid status.", "error")
        return redirect(url_for("admin_order_detail", order_id=order_id))
    db = get_db()
    db.execute("UPDATE customer_order SET status = ? WHERE id = ?", (new_status, order_id))
    db.commit()
    flash(f"Status updated to {new_status}.", "success")
    return redirect(url_for("admin_order_detail", order_id=order_id))


@app.route("/admin/orders/<int:order_id>/resend", methods=["POST"])
@login_required
def admin_order_resend(order_id):
    db = get_db()
    order = db.execute("SELECT * FROM customer_order WHERE id = ?", (order_id,)).fetchone()
    shop = db.execute("SELECT * FROM shop_settings WHERE id = 1").fetchone()
    if not order:
        flash("Order not found.", "error")
        return redirect(url_for("admin_orders"))
    result = send_order_slip_whatsapp(order, shop)
    if result.get("success"):
        db.execute("UPDATE customer_order SET whatsapp_sent = 1 WHERE id = ?", (order_id,))
        db.commit()
        flash("WhatsApp slip sent again.", "success")
    else:
        flash(f"Could not send WhatsApp: {result.get('error', 'unknown error')}", "error")
    return redirect(url_for("admin_order_detail", order_id=order_id))


@app.route("/admin/orders/<int:order_id>/delete", methods=["POST"])
@login_required
def admin_order_delete(order_id):
    db = get_db()
    db.execute("DELETE FROM customer_order WHERE id = ?", (order_id,))
    db.commit()
    flash("Order deleted.", "success")
    return redirect(url_for("admin_orders"))


@app.route("/admin/orders/sell-ready-made", methods=["GET", "POST"])
@login_required
def admin_orders_sell_ready_made():
    """A lighter-weight flow for selling off-the-rack stock — no measurements,
    no recipe deduction (the item was already made), just finished-stock
    deduction and a slip."""
    db = get_db()
    items_with_stock = db.execute(
        "SELECT * FROM cloth_item WHERE is_active = 1 AND finished_stock_qty > 0 ORDER BY name"
    ).fetchall()
    shop = db.execute("SELECT * FROM shop_settings WHERE id = 1").fetchone()

    if request.method == "POST":
        customer_name = request.form.get("customer_name", "").strip()
        customer_phone = request.form.get("customer_phone", "").strip()
        cloth_item_id = request.form.get("cloth_item_id", "").strip()
        quantity = request.form.get("quantity", "1").strip()

        try:
            qty_val = int(float(quantity))
        except ValueError:
            qty_val = 0

        errors = []
        if not customer_name:
            errors.append("Customer name is required.")
        if not customer_phone:
            errors.append("Customer phone number is required.")
        if not cloth_item_id:
            errors.append("Please select an item.")
        if qty_val <= 0:
            errors.append("Quantity must be at least 1.")

        cloth = None
        if cloth_item_id:
            cloth = db.execute("SELECT * FROM cloth_item WHERE id = ?", (cloth_item_id,)).fetchone()
            if not cloth:
                errors.append("Selected item not found.")
            elif cloth["finished_stock_qty"] < qty_val:
                errors.append(
                    f'Only {cloth["finished_stock_qty"]:.0f} of "{cloth["name"]}" left in ready-made stock.'
                )

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template(
                "admin_order_sell_form.html", items=items_with_stock, form=request.form
            )

        token = generate_token()
        while db.execute("SELECT id FROM customer_order WHERE token_number = ?", (token,)).fetchone():
            token = generate_token()

        cur = db.execute(
            """INSERT INTO customer_order
               (token_number, customer_name, customer_phone, cloth_item_id, cloth_name_snapshot,
                price_snapshot, order_date, status, order_type, whatsapp_sent, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'Delivered', 'Ready-made', 0, ?)""",
            (
                token, customer_name, customer_phone, cloth["id"], cloth["name"],
                cloth["price"] * qty_val, date.today().isoformat(), datetime.now().isoformat(),
            ),
        )
        db.commit()
        order_id = cur.lastrowid

        inventory.adjust_finished_stock(
            db, cloth["id"], -qty_val, "Sold off-the-rack", reference=token, allow_negative=False
        )
        db.commit()

        order = db.execute("SELECT * FROM customer_order WHERE id = ?", (order_id,)).fetchone()
        result = send_order_slip_whatsapp(order, shop)
        if result.get("success"):
            db.execute("UPDATE customer_order SET whatsapp_sent = 1 WHERE id = ?", (order_id,))
            db.commit()
            flash(f"Sale recorded ({token}) and slip sent to {customer_phone}.", "success")
        else:
            flash(
                f"Sale recorded ({token}), but WhatsApp could not be sent: {result.get('error', 'unknown error')}.",
                "warning",
            )
        return redirect(url_for("admin_order_detail", order_id=order_id))

    return render_template("admin_order_sell_form.html", items=items_with_stock, form={})


# ---------------------------------------------------------------------------
# Admin: warehouse / inventory — raw materials and stock movements
# ---------------------------------------------------------------------------

@app.route("/admin/inventory")
@login_required
def admin_inventory():
    db = get_db()
    materials = db.execute("SELECT * FROM raw_material ORDER BY name").fetchall()
    low_stock_ids = {m["id"] for m in inventory.get_low_stock_materials(db)}
    finished_goods = db.execute(
        "SELECT * FROM cloth_item WHERE is_active = 1 ORDER BY name"
    ).fetchall()
    return render_template(
        "admin_inventory.html",
        materials=materials,
        low_stock_ids=low_stock_ids,
        finished_goods=finished_goods,
    )


@app.route("/admin/inventory/materials/new", methods=["GET", "POST"])
@login_required
def admin_material_new():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        unit = request.form.get("unit", "pcs").strip() or "pcs"
        quantity = request.form.get("quantity_in_stock", "0").strip()
        threshold = request.form.get("low_stock_threshold", "0").strip()
        try:
            qty_val = float(quantity)
        except ValueError:
            qty_val = 0.0
        try:
            threshold_val = float(threshold)
        except ValueError:
            threshold_val = 0.0

        if not name:
            flash("Material name is required.", "error")
            return render_template("admin_material_form.html", material=None)

        db = get_db()
        cur = db.execute(
            """INSERT INTO raw_material (name, unit, quantity_in_stock, low_stock_threshold, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (name, unit, qty_val, threshold_val, datetime.now().isoformat()),
        )
        db.commit()
        if qty_val > 0:
            inventory.record_movement(db, "raw_material", cur.lastrowid, name, qty_val, qty_val, "Initial stock on creation")
            db.commit()
        flash(f'"{name}" added to raw materials.', "success")
        return redirect(url_for("admin_inventory"))

    return render_template("admin_material_form.html", material=None)


@app.route("/admin/inventory/materials/<int:material_id>/edit", methods=["GET", "POST"])
@login_required
def admin_material_edit(material_id):
    db = get_db()
    material = db.execute("SELECT * FROM raw_material WHERE id = ?", (material_id,)).fetchone()
    if not material:
        flash("Material not found.", "error")
        return redirect(url_for("admin_inventory"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        unit = request.form.get("unit", "pcs").strip() or "pcs"
        threshold = request.form.get("low_stock_threshold", "0").strip()
        try:
            threshold_val = float(threshold)
        except ValueError:
            threshold_val = 0.0

        if not name:
            flash("Material name is required.", "error")
            return render_template("admin_material_form.html", material=material)

        db.execute(
            "UPDATE raw_material SET name=?, unit=?, low_stock_threshold=? WHERE id=?",
            (name, unit, threshold_val, material_id),
        )
        db.commit()
        flash(f'"{name}" updated.', "success")
        return redirect(url_for("admin_inventory"))

    return render_template("admin_material_form.html", material=material)


@app.route("/admin/inventory/materials/<int:material_id>/restock", methods=["POST"])
@login_required
def admin_material_restock(material_id):
    db = get_db()
    material = db.execute("SELECT * FROM raw_material WHERE id = ?", (material_id,)).fetchone()
    if not material:
        flash("Material not found.", "error")
        return redirect(url_for("admin_inventory"))

    change = request.form.get("change_qty", "0").strip()
    reason = request.form.get("reason", "").strip()
    try:
        change_val = float(change)
    except ValueError:
        change_val = 0.0

    if change_val == 0:
        flash("Enter a non-zero quantity.", "error")
        return redirect(url_for("admin_inventory"))

    final_reason = reason or ("Manual restock" if change_val > 0 else "Manual stock removal")
    try:
        new_qty = inventory.adjust_raw_material_stock(
            db, material_id, change_val, final_reason, allow_negative=False
        )
        db.commit()
        flash(f'"{material["name"]}" stock updated to {new_qty:.1f} {material["unit"]}.', "success")
    except inventory.InsufficientStockError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin_inventory"))


@app.route("/admin/inventory/materials/<int:material_id>/delete", methods=["POST"])
@login_required
def admin_material_delete(material_id):
    db = get_db()
    material = db.execute("SELECT * FROM raw_material WHERE id = ?", (material_id,)).fetchone()
    if material:
        db.execute("DELETE FROM raw_material WHERE id = ?", (material_id,))
        db.commit()
        flash(f'"{material["name"]}" removed from raw materials.', "success")
    return redirect(url_for("admin_inventory"))


@app.route("/admin/inventory/movements")
@login_required
def admin_inventory_movements():
    db = get_db()
    item_type = request.args.get("item_type", "All")
    filter_type = None if item_type == "All" else item_type
    movements = inventory.get_recent_movements(db, limit=100, item_type=filter_type)
    return render_template("admin_inventory_movements.html", movements=movements, item_type=item_type)


# ---------------------------------------------------------------------------
# Admin: shop settings
# ---------------------------------------------------------------------------

@app.route("/admin/settings", methods=["GET", "POST"])
@login_required
def admin_settings():
    db = get_db()
    if request.method == "POST":
        shop_name = request.form.get("shop_name", "").strip()
        shop_address = request.form.get("shop_address", "").strip()
        shop_phone = request.form.get("shop_phone", "").strip()
        db.execute(
            "UPDATE shop_settings SET shop_name=?, shop_address=?, shop_phone=? WHERE id=1",
            (shop_name, shop_address, shop_phone),
        )
        db.commit()
        flash("Shop settings updated.", "success")
        return redirect(url_for("admin_settings"))
    shop = db.execute("SELECT * FROM shop_settings WHERE id = 1").fetchone()
    return render_template("admin_settings.html", shop=shop)


@app.route("/admin/settings/password", methods=["POST"])
@login_required
def admin_change_password():
    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")
    db = get_db()
    user = db.execute(
        "SELECT * FROM admin_user WHERE username = ?", (session["admin_username"],)
    ).fetchone()
    if not user or not check_password_hash(user["password_hash"], current):
        flash("Current password is incorrect.", "error")
    elif len(new) < 6:
        flash("New password must be at least 6 characters.", "error")
    elif new != confirm:
        flash("New password and confirmation do not match.", "error")
    else:
        db.execute(
            "UPDATE admin_user SET password_hash=? WHERE id=?",
            (generate_password_hash(new), user["id"]),
        )
        db.commit()
        flash("Password changed successfully.", "success")
    return redirect(url_for("admin_settings"))


@app.route("/admin/whatsapp-log")
@login_required
def admin_whatsapp_log():
    log_lines = get_recent_log_lines(60)
    log_lines.reverse()  # newest first
    return render_template(
        "admin_whatsapp_log.html",
        log_lines=log_lines,
        method=whatsapp_config.WHATSAPP_METHOD,
    )


def ensure_db_ready():
    """Create tables/default data if they don't exist yet. Safe to call repeatedly."""
    db = sqlite3.connect(DB_PATH)
    cur = db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='shop_settings'"
    ).fetchone()
    db.close()
    if cur is None:
        init_db()


# Initialize the database as soon as the module is imported, so this works
# whether the app is started with `python app.py` or via a WSGI server
# (gunicorn/waitress) that imports `app` directly without running __main__.
ensure_db_ready()


if __name__ == "__main__":
    # Render provides a PORT env var and expects the app to listen on 0.0.0.0
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=False, host="0.0.0.0", port=port)
