"""Replace the menu in the Supabase database with The Wanderer's Table menu.

Usage (from the project folder, with .env filled in):
    python scripts/reset_menu.py          shows what would change (nothing is written)
    python scripts/reset_menu.py --yes    backs up the current menu, then replaces it

Before changing anything it saves the current menu (items, categories and any
uploaded photos) to backups/menu_backup_<date-time>.json. Everything happens in
one transaction: if any step fails, the old menu stays as it was.

Reservations and staff accounts are not touched.
"""

import base64
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CATEGORIES = ["Starters", "Mains", "Desserts", "Drinks"]

# (category, name, description, price in PHP, image under static/)
MENU = [
    ("Starters", "Burrata & Heirloom Tomato", "Creamy burrata, heirloom tomatoes, basil oil and toasted pine nuts.", 420.00, "images/resto/menu/burrata.jpg"),
    ("Starters", "Beef Carpaccio", "Thinly sliced beef tenderloin, shaved parmesan, capers and lemon.", 480.00, "images/resto/menu/carpaccio.jpg"),
    ("Starters", "Seared Scallops", "Pan-seared scallops with brown butter and herb crumb.", 560.00, "images/resto/menu/scallops.jpg"),
    ("Mains", "Grilled Steak", "Char-grilled beef, cooked to your liking, with garden greens and red wine jus.", 1450.00, "images/resto/menu/steak.jpg"),
    ("Mains", "Catch of the Day", "Pan-seared fish fillet, olive oil, charred onions and wild rocket.", 890.00, "images/resto/menu/fish.jpg"),
    ("Mains", "Wild Mushroom Risotto", "Slow-cooked grains, roasted mushrooms, parmesan and fresh herbs.", 680.00, "images/resto/menu/risotto.jpg"),
    ("Desserts", "Chocolate Soufflé", "Warm dark chocolate soufflé with vanilla ice cream.", 360.00, "images/resto/menu/souffle.jpg"),
    ("Desserts", "Crème Brûlée", "Classic vanilla custard with a caramelized sugar crust.", 320.00, "images/resto/menu/creme-brulee.jpg"),
    ("Desserts", "Panna Cotta", "Silky vanilla panna cotta with seasonal fruit compote.", 300.00, "images/resto/menu/panna-cotta.jpg"),
    ("Drinks", "House Red Wine", "A glass of our sommelier's red of the week.", 280.00, "images/resto/menu/red-wine.jpg"),
    ("Drinks", "Classic Negroni", "Gin, sweet vermouth and bitter aperitivo with an orange twist.", 350.00, "images/resto/menu/negroni.jpg"),
    ("Drinks", "Sparkling Orange Spritz", "Non-alcoholic: fresh orange, sparkling water and a hint of rosemary.", 220.00, "images/resto/menu/spritz.jpg"),
]


def backup(conn):
    items = conn.execute("select * from menu_items order by category, sort_order, id").fetchall()
    categories = conn.execute("select * from menu_categories order by sort_order, id").fetchall()
    for item in items:
        if item.get("image_data") is not None:
            item["image_data"] = base64.b64encode(bytes(item["image_data"])).decode("ascii")
    folder = os.path.join(PROJECT, "backups")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"menu_backup_{datetime.now():%Y%m%d_%H%M%S}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"menu_items": items, "menu_categories": categories}, f, indent=2, default=str, ensure_ascii=False)
    return path, len(items), len(categories)


def main():
    apply = "--yes" in sys.argv[1:]
    load_dotenv(os.path.join(PROJECT, ".env"))
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        sys.exit("DATABASE_URL is not set in .env.")

    missing = [img for *_, img in MENU if not os.path.exists(os.path.join(PROJECT, "static", img))]
    if missing:
        sys.exit("Missing photo files: " + ", ".join(missing))

    with psycopg.connect(database_url, connect_timeout=10, prepare_threshold=None, row_factory=dict_row) as conn:
        current = conn.execute("select category, name from menu_items order by category, sort_order, id").fetchall()
        print(f"Current menu: {len(current)} items")
        for row in current:
            print(f"  - [{row['category']}] {row['name']}")
        print(f"\nNew menu: {len(MENU)} items in {', '.join(CATEGORIES)}")
        for category, name, _, price, _ in MENU:
            print(f"  + [{category}] {name}  (PHP {price:,.2f})")

        if not apply:
            print("\nNothing changed. Run again with --yes to back up and replace the menu.")
            return

        path, n_items, n_cats = backup(conn)
        print(f"\nBacked up {n_items} items and {n_cats} categories to {path}")

        with conn.transaction():
            conn.execute("delete from menu_items")
            conn.execute("delete from menu_categories")
            for position, name in enumerate(CATEGORIES, start=1):
                conn.execute("insert into menu_categories (name, sort_order) values (%s, %s)", [name, position])
            order = {}
            for category, name, description, price, image in MENU:
                order[category] = order.get(category, 0) + 1
                conn.execute(
                    """insert into menu_items (category, name, description, price, image, sort_order, available)
                       values (%s, %s, %s, %s, %s, %s, true)""",
                    [category, name, description, price, image, order[category]],
                )
        print("Menu replaced.")


if __name__ == "__main__":
    main()
