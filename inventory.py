"""
Inventory (warehouse) module for the tailor shop system.

Covers three things, kept deliberately separate so each is easy to reason
about on its own:

1. RAW MATERIALS — fabric, buttons, thread, zippers, etc. Tracked by unit
   (meters, pieces, kg...) with a quantity in stock and a low-stock
   threshold for warnings.

2. RECIPES — each cloth/catalog item can list which raw materials (and how
   much of each) it consumes to make ONE unit. This is what lets the system
   auto-deduct stock when a custom order is created.

3. FINISHED GOODS STOCK — a separate ready-made stock count per catalog
   item, for shops that also sell off-the-rack clothing (not just custom
   stitching). Selling from this stock does NOT touch raw materials, since
   the item was already made.

Every change to either raw materials or finished stock is written to
stock_movement, so the shop has a full audit trail: what changed, by how
much, why, and when.
"""

from datetime import datetime


class InsufficientStockError(Exception):
    """Raised when an action would take a stock quantity below zero."""
    pass


def record_movement(db, item_type, item_id, item_name, change_qty, resulting_qty, reason, reference=""):
    """Writes one row to stock_movement. item_type is 'raw_material' or 'finished_good'."""
    db.execute(
        """INSERT INTO stock_movement
           (item_type, item_id, item_name_snapshot, change_qty, resulting_qty, reason, reference, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (item_type, item_id, item_name, change_qty, resulting_qty, reason, reference, datetime.now().isoformat()),
    )


# ---------------------------------------------------------------------------
# Raw materials
# ---------------------------------------------------------------------------

def adjust_raw_material_stock(db, material_id, change_qty, reason, reference="", allow_negative=False):
    """
    Adds (positive) or removes (negative) stock for a raw material and logs it.
    Raises InsufficientStockError if this would go below zero, unless allow_negative=True.
    Returns the new quantity.
    """
    material = db.execute("SELECT * FROM raw_material WHERE id = ?", (material_id,)).fetchone()
    if not material:
        raise ValueError(f"Raw material {material_id} not found.")

    new_qty = material["quantity_in_stock"] + change_qty
    if new_qty < 0 and not allow_negative:
        raise InsufficientStockError(
            f"Not enough '{material['name']}' in stock: have {material['quantity_in_stock']} "
            f"{material['unit']}, need {abs(change_qty)} {material['unit']} more."
        )

    db.execute(
        "UPDATE raw_material SET quantity_in_stock = ? WHERE id = ?",
        (new_qty, material_id),
    )
    record_movement(db, "raw_material", material_id, material["name"], change_qty, new_qty, reason, reference)
    return new_qty


def get_recipe_for_cloth(db, cloth_item_id):
    """Returns list of recipe rows (joined with material name/unit) for a cloth item."""
    return db.execute(
        """SELECT cr.id, cr.raw_material_id, cr.quantity_required,
                  rm.name AS material_name, rm.unit AS material_unit, rm.quantity_in_stock
           FROM cloth_recipe cr
           JOIN raw_material rm ON rm.id = cr.raw_material_id
           WHERE cr.cloth_item_id = ?
           ORDER BY rm.name""",
        (cloth_item_id,),
    ).fetchall()


def check_recipe_availability(db, cloth_item_id, multiplier=1):
    """
    Checks if there's enough raw material stock to make `multiplier` units
    of this cloth item. Returns (is_available: bool, shortages: list of dicts).
    """
    recipe = get_recipe_for_cloth(db, cloth_item_id)
    shortages = []
    for row in recipe:
        needed = row["quantity_required"] * multiplier
        have = row["quantity_in_stock"]
        if have < needed:
            shortages.append({
                "material_name": row["material_name"],
                "unit": row["material_unit"],
                "needed": needed,
                "have": have,
                "short_by": needed - have,
            })
    return (len(shortages) == 0, shortages)


def consume_recipe_for_order(db, cloth_item_id, token_number, multiplier=1, allow_negative=True):
    """
    Deducts every raw material listed in this cloth item's recipe, scaled by
    `multiplier` (normally 1 per order), and logs each deduction tagged with
    the order's token number.

    allow_negative defaults to True here: an order should not be blocked
    outright by a stock shortfall (the tailor may have untracked extra
    material on hand) — but the shortage IS still visible afterward via
    stock_movement and the low/negative stock warning on the inventory page.
    Call check_recipe_availability() beforehand if you want to warn the
    tailor before committing the order.
    """
    recipe = get_recipe_for_cloth(db, cloth_item_id)
    results = []
    for row in recipe:
        qty = row["quantity_required"] * multiplier
        if qty <= 0:
            continue
        new_qty = adjust_raw_material_stock(
            db,
            row["raw_material_id"],
            -qty,
            reason="Used in custom order",
            reference=token_number,
            allow_negative=allow_negative,
        )
        results.append({
            "material_name": row["material_name"],
            "used": qty,
            "remaining": new_qty,
        })
    return results


# ---------------------------------------------------------------------------
# Finished goods (ready-made stock)
# ---------------------------------------------------------------------------

def adjust_finished_stock(db, cloth_item_id, change_qty, reason, reference="", allow_negative=False):
    """
    Adds or removes ready-made stock for a catalog item and logs it.
    Raises InsufficientStockError if this would go below zero, unless allowed.
    Returns the new quantity.
    """
    item = db.execute("SELECT * FROM cloth_item WHERE id = ?", (cloth_item_id,)).fetchone()
    if not item:
        raise ValueError(f"Cloth item {cloth_item_id} not found.")

    new_qty = item["finished_stock_qty"] + change_qty
    if new_qty < 0 and not allow_negative:
        raise InsufficientStockError(
            f"Not enough ready-made '{item['name']}' in stock: have {item['finished_stock_qty']}, "
            f"need {abs(change_qty)} more."
        )

    db.execute(
        "UPDATE cloth_item SET finished_stock_qty = ? WHERE id = ?",
        (new_qty, cloth_item_id),
    )
    record_movement(db, "finished_good", cloth_item_id, item["name"], change_qty, new_qty, reason, reference)
    return new_qty


# ---------------------------------------------------------------------------
# Dashboard helpers
# ---------------------------------------------------------------------------

def get_low_stock_materials(db):
    """Returns raw materials at or below their low-stock threshold."""
    return db.execute(
        """SELECT * FROM raw_material
           WHERE quantity_in_stock <= low_stock_threshold
           ORDER BY (quantity_in_stock - low_stock_threshold) ASC"""
    ).fetchall()


def get_recent_movements(db, limit=30, item_type=None):
    """Returns recent stock movements, newest first. Optionally filter by item_type."""
    if item_type:
        return db.execute(
            "SELECT * FROM stock_movement WHERE item_type = ? ORDER BY created_at DESC LIMIT ?",
            (item_type, limit),
        ).fetchall()
    return db.execute(
        "SELECT * FROM stock_movement ORDER BY created_at DESC LIMIT ?", (limit,)
    ).fetchall()
