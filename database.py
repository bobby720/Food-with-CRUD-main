import sqlite3
from werkzeug.security import generate_password_hash

DB_NAME = "foodie.db"


def get_db_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()

    # Existing users table compatibility (creates if missing so app runs standalone too)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'customer',
            phone TEXT DEFAULT '',
            address TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    # Add missing columns if an existing users table comes from an older schema
    existing_user_cols = [
        row["name"] for row in cursor.execute("PRAGMA table_info(users);").fetchall()
    ]
    if "password_hash" not in existing_user_cols:
        cursor.execute("ALTER TABLE users ADD COLUMN password_hash TEXT NOT NULL DEFAULT '';")
    if "phone" not in existing_user_cols:
        cursor.execute("ALTER TABLE users ADD COLUMN phone TEXT DEFAULT '';")
    if "address" not in existing_user_cols:
        cursor.execute("ALTER TABLE users ADD COLUMN address TEXT DEFAULT '';")
    if "role" not in existing_user_cols:
        cursor.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'customer';")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS restaurants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            cuisine TEXT NOT NULL,
            description TEXT NOT NULL,
            image_url TEXT NOT NULL,
            rating REAL NOT NULL DEFAULT 4.5,
            delivery_time TEXT NOT NULL DEFAULT '25-35 min',
            is_open INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS food_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            restaurant_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'Mains',
            description TEXT NOT NULL,
            price REAL NOT NULL,
            image_url TEXT NOT NULL,
            is_available INTEGER NOT NULL DEFAULT 1,
            is_veg INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cart (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            food_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, food_id),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (food_id) REFERENCES food_items(id) ON DELETE CASCADE
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            restaurant_id INTEGER NOT NULL,
            total_amount REAL NOT NULL,
            delivery_fee REAL NOT NULL DEFAULT 40.0,
            payment_method TEXT NOT NULL DEFAULT 'COD',
            status TEXT NOT NULL DEFAULT 'Pending',
            delivery_address TEXT NOT NULL,
            phone TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            food_id INTEGER NOT NULL,
            food_name TEXT NOT NULL,
            food_image TEXT NOT NULL,
            unit_price REAL NOT NULL,
            quantity INTEGER NOT NULL,
            subtotal REAL NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
            FOREIGN KEY (food_id) REFERENCES food_items(id) ON DELETE RESTRICT
        );
    """)

    conn.commit()
    seed_sample_data(conn)
    conn.close()


def seed_sample_data(conn):
    cursor = conn.cursor()

    # Seed demo accounts if not already present
    demo_users = [
        ("Admin User", "admin@foodie.local", generate_password_hash("Admin@123"), "admin", "9876543210", "Foodie HQ, Main Street"),
        ("Riya Sharma", "riya@foodie.local", generate_password_hash("User@123"), "customer", "9123456780", "42 MG Road, Apt 4B"),
    ]
    for name, email, pw_hash, role, phone, address in demo_users:
        cursor.execute(
            """
            INSERT OR IGNORE INTO users (name, email, password_hash, role, phone, address)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (name, email, pw_hash, role, phone, address),
        )

    # Only seed restaurants and foods if restaurants table is empty
    count = cursor.execute("SELECT COUNT(*) AS cnt FROM restaurants;").fetchone()["cnt"]
    if count > 0:
        conn.commit()
        return

    restaurants = [
        (
            "Spice Route Kitchen",
            "Indian & Mughlai",
            "Slow-simmered curries, aromatic biryanis, and crisp tandoori breads.",
            "/static/images/restaurants/spice-route.jpg",
            4.8,
            "25-35 min",
            1,
        ),
        (
            "Napoli Fire & Dough",
            "Italian & Wood-Fired Pizza",
            "Hand-stretched sourdough pizzas, creamy pastas, and classic tiramisu.",
            "/static/images/restaurants/napoli-pizza.jpg",
            4.7,
            "30-40 min",
            1,
        ),
        (
            "Tokyo Bento & Bowl",
            "Japanese & Asian",
            "Rich ramen broths, crispy katsu bowls, and savory dumplings.",
            "/static/images/restaurants/tokyo-bowl.jpg",
            4.6,
            "20-30 min",
            1,
        ),
        (
            "Burger & Brew Co.",
            "American & Smash Burgers",
            "Juicy double smash burgers, loaded fries, and thick shakes.",
            "/static/images/restaurants/burger-brew.jpg",
            4.5,
            "20-30 min",
            1,
        ),
    ]

    for r in restaurants:
        cursor.execute(
            """
            INSERT INTO restaurants (name, cuisine, description, image_url, rating, delivery_time, is_open)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            r,
        )

    r_rows = cursor.execute("SELECT id, name FROM restaurants ORDER BY id ASC;").fetchall()
    r_map = {row["name"]: row["id"] for row in r_rows}

    foods = [
        # Spice Route Kitchen
        (r_map["Spice Route Kitchen"], "Hyderabadi Chicken Dum Biryani", "Biryani", "Fragrant basmati rice layered with spiced chicken, saffron, and mint.", 280.0, "/static/images/foods/chicken-biryani.jpg", 1, 0),
        (r_map["Spice Route Kitchen"], "Paneer Butter Masala", "Curries", "Soft paneer cubes in a velvety tomato-cashew gravy with butter.", 240.0, "/static/images/foods/paneer-butter-masala.jpg", 1, 1),
        (r_map["Spice Route Kitchen"], "Garlic Butter Naan", "Breads", "Char-grilled leavened flatbread brushed with roasted garlic and herb butter.", 65.0, "/static/images/foods/garlic-naan.jpg", 1, 1),
        (r_map["Spice Route Kitchen"], "Tandoori Chicken Tikka", "Starters", "Charcoal-roasted chicken chunks marinated in yogurt and warm spices.", 260.0, "/static/images/foods/chicken-tikka.jpg", 1, 0),

        # Napoli Fire & Dough
        (r_map["Napoli Fire & Dough"], "Classic Margherita Pizza", "Pizza", "San Marzano tomato sauce, fresh mozzarella, sweet basil, and olive oil.", 320.0, "/static/images/foods/margherita-pizza.jpg", 1, 1),
        (r_map["Napoli Fire & Dough"], "Truffle Mushroom Pizza", "Pizza", "Roasted cremini mushrooms, fontina cheese, thyme, and truffle drizzle.", 390.0, "/static/images/foods/mushroom-pizza.jpg", 1, 1),
        (r_map["Napoli Fire & Dough"], "Creamy Alfredo Penne", "Pasta", "Penne tossed in parmesan cream sauce with cracked black pepper and parsley.", 270.0, "/static/images/foods/alfredo-pasta.jpg", 1, 1),
        (r_map["Napoli Fire & Dough"], "Classic Tiramisu", "Desserts", "Espresso-soaked savoiardi layered with whipped mascarpone and cocoa.", 180.0, "/static/images/foods/tiramisu.jpg", 1, 1),

        # Tokyo Bento & Bowl
        (r_map["Tokyo Bento & Bowl"], "Tonkotsu Ramen Bowl", "Ramen", "12-hour pork bone broth, springy noodles, chashu, soft egg, and nori.", 340.0, "/static/images/foods/tonkotsu-ramen.jpg", 1, 0),
        (r_map["Tokyo Bento & Bowl"], "Crispy Chicken Katsu Don", "Rice Bowls", "Golden panko chicken cutlet over steamed rice with savory egg-onion sauce.", 295.0, "/static/images/foods/katsu-don.jpg", 1, 0),
        (r_map["Tokyo Bento & Bowl"], "Pan-Seared Gyoza (6 pcs)", "Appetizers", "Juicy pork and cabbage dumplings pan-crisped to golden perfection.", 210.0, "/static/images/foods/gyoza.jpg", 1, 0),
        (r_map["Tokyo Bento & Bowl"], "Matcha Cheesecake", "Desserts", "Creamy baked cheesecake infused with ceremonial-grade green tea.", 195.0, "/static/images/foods/matcha-cake.jpg", 1, 1),

        # Burger & Brew Co.
        (r_map["Burger & Brew Co."], "Double Smash Cheeseburger", "Burgers", "Two crispy-edged beef patties, melted cheddar, pickles, and house sauce.", 260.0, "/static/images/foods/smash-burger.jpg", 1, 0),
        (r_map["Burger & Brew Co."], "Crispy Veggie Crunch Burger", "Burgers", "Spiced potato-pea patty, lettuce, tomato, and chipotle mayo on brioche.", 210.0, "/static/images/foods/veggie-burger.jpg", 1, 1),
        (r_map["Burger & Brew Co."], "Peri-Peri Loaded Fries", "Sides", "Golden skin-on fries dusted with tangy peri-peri spice and cheese dip.", 150.0, "/static/images/foods/peri-fries.jpg", 1, 1),
        (r_map["Burger & Brew Co."], "Belgian Chocolate Shake", "Beverages", "Thick blended milk shake made with dark chocolate ice cream and cream.", 170.0, "/static/images/foods/choco-shake.jpg", 1, 1),
    ]

    for f in foods:
        cursor.execute(
            """
            INSERT INTO food_items (restaurant_id, name, category, description, price, image_url, is_available, is_veg)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            f,
        )

    conn.commit()