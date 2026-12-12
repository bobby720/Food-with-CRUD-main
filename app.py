import os
import sqlite3
from functools import wraps
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from database import get_db_connection, init_db

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "foodie-secret-key-change-in-production")

UPLOAD_FOLDER = os.path.join("static", "uploads")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}
DELIVERY_FEE = 40.0
VALID_STATUSES = [
    "Pending",
    "Confirmed",
    "Preparing",
    "Out for Delivery",
    "Delivered",
    "Cancelled",
]

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
init_db()


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def save_uploaded_image(file_storage, default_path):
    if not file_storage or not file_storage.filename:
        return default_path
    if not allowed_file(file_storage.filename):
        return None
    safe_name = secure_filename(file_storage.filename)
    target_path = os.path.join(UPLOAD_FOLDER, safe_name)
    file_storage.save(target_path)
    return "/" + target_path.replace("\\", "/")


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login", next=request.path))
        return f(*args, **kwargs)

    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in as an administrator.", "warning")
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            flash("Admin access is required for that page.", "error")
            return redirect(url_for("customer_dashboard"))
        return f(*args, **kwargs)

    return decorated


def get_cart_count(conn, user_id):
    row = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) AS total_qty FROM cart WHERE user_id = ?;",
        (user_id,),
    ).fetchone()
    return int(row["total_qty"]) if row else 0


@app.context_processor
def inject_globals():
    cart_count = 0
    user_id = session.get("user_id")
    if user_id and session.get("role") != "admin":
        try:
            conn = get_db_connection()
            cart_count = get_cart_count(conn, user_id)
            conn.close()
        except sqlite3.Error:
            cart_count = 0
    return {
        "cart_count": cart_count,
        "current_user_name": session.get("user_name"),
        "current_user_role": session.get("role"),
    }


# -------------------- Auth Routes (Integrates with Existing users Table) --------------------


@app.route("/")
def index():
    if "user_id" in session:
        if session.get("role") == "admin":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("customer_dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Email and password are required.", "error")
            return render_template("login.html")

        conn = get_db_connection()
        user = conn.execute(
            "SELECT id, name, email, password_hash, role FROM users WHERE LOWER(email) = ?;",
            (email,),
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["user_email"] = user["email"]
            session["role"] = (user["role"] or "customer").lower()
            flash(f"Welcome back, {user['name']}!", "success")

            next_url = request.form.get("next") or request.args.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)
            if session["role"] == "admin":
                return redirect(url_for("admin_dashboard"))
            return redirect(url_for("customer_dashboard"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()

        if len(name) < 2:
            flash("Please enter your full name.", "error")
            return render_template("register.html")
        if "@" not in email or "." not in email:
            flash("Please enter a valid email address.", "error")
            return render_template("register.html")
        if len(password) < 6:
            flash("Password must be at least 6 characters.", "error")
            return render_template("register.html")

        conn = get_db_connection()
        existing = conn.execute(
            "SELECT id FROM users WHERE LOWER(email) = ?;", (email,)
        ).fetchone()
        if existing:
            conn.close()
            flash("An account with that email already exists.", "error")
            return render_template("register.html")

        pw_hash = generate_password_hash(password)
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO users (name, email, password_hash, role, phone, address)
            VALUES (?, ?, ?, 'customer', ?, ?);
            """,
            (name, email, pw_hash, phone, address),
        )
        conn.commit()
        user_id = cursor.lastrowid
        conn.close()

        session.clear()
        session["user_id"] = user_id
        session["user_name"] = name
        session["user_email"] = email
        session["role"] = "customer"
        flash("Account created successfully!", "success")
        return redirect(url_for("customer_dashboard"))

    return render_template("register.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# -------------------- Customer Module --------------------


@app.route("/customer/dashboard")
@login_required
def customer_dashboard():
    conn = get_db_connection()
    restaurants = conn.execute(
        "SELECT * FROM restaurants ORDER BY is_open DESC, rating DESC;"
    ).fetchall()
    popular_foods = conn.execute(
        """
        SELECT f.*, r.name AS restaurant_name, r.delivery_time
        FROM food_items f
        JOIN restaurants r ON f.restaurant_id = r.id
        WHERE f.is_available = 1 AND r.is_open = 1
        ORDER BY f.id ASC
        LIMIT 8;
        """
    ).fetchall()
    active_order = conn.execute(
        """
        SELECT o.*, r.name AS restaurant_name
        FROM orders o
        JOIN restaurants r ON o.restaurant_id = r.id
        WHERE o.user_id = ? AND o.status NOT IN ('Delivered', 'Cancelled')
        ORDER BY o.id DESC
        LIMIT 1;
        """,
        (session["user_id"],),
    ).fetchone()
    conn.close()

    return render_template(
        "customer/dashboard.html",
        restaurants=restaurants,
        popular_foods=popular_foods,
        active_order=active_order,
    )


@app.route("/customer/restaurants")
@login_required
def customer_restaurants():
    cuisine = request.args.get("cuisine", "").strip()
    conn = get_db_connection()
    cuisines = [
        row["cuisine"]
        for row in conn.execute(
            "SELECT DISTINCT cuisine FROM restaurants ORDER BY cuisine ASC;"
        ).fetchall()
    ]
    if cuisine and cuisine.lower() != "all":
        restaurants = conn.execute(
            "SELECT * FROM restaurants WHERE LOWER(cuisine) = LOWER(?) ORDER BY rating DESC;",
            (cuisine,),
        ).fetchall()
    else:
        restaurants = conn.execute(
            "SELECT * FROM restaurants ORDER BY is_open DESC, rating DESC;"
        ).fetchall()
    conn.close()

    return render_template(
        "customer/restaurants.html",
        restaurants=restaurants,
        cuisines=cuisines,
        selected_cuisine=cuisine or "All",
    )


@app.route("/customer/menu/<int:restaurant_id>")
@login_required
def restaurant_menu(restaurant_id):
    conn = get_db_connection()
    restaurant = conn.execute(
        "SELECT * FROM restaurants WHERE id = ?;", (restaurant_id,)
    ).fetchone()
    if not restaurant:
        conn.close()
        flash("Restaurant not found.", "error")
        return redirect(url_for("customer_restaurants"))

    foods = conn.execute(
        "SELECT * FROM food_items WHERE restaurant_id = ? ORDER BY category ASC, name ASC;",
        (restaurant_id,),
    ).fetchall()
    cart_rows = conn.execute(
        "SELECT food_id, quantity FROM cart WHERE user_id = ?;", (session["user_id"],)
    ).fetchall()
    conn.close()

    cart_qty_map = {row["food_id"]: row["quantity"] for row in cart_rows}
    return render_template(
        "customer/menu.html",
        restaurant=restaurant,
        foods=foods,
        cart_qty_map=cart_qty_map,
    )


@app.route("/customer/search")
@login_required
def search():
    q = request.args.get("q", "").strip()
    restaurants = []
    foods = []

    if q:
        like_q = f"%{q}%"
        conn = get_db_connection()
        restaurants = conn.execute(
            """
            SELECT * FROM restaurants
            WHERE name LIKE ? OR cuisine LIKE ? OR description LIKE ?
            ORDER BY rating DESC;
            """,
            (like_q, like_q, like_q),
        ).fetchall()
        foods = conn.execute(
            """
            SELECT f.*, r.name AS restaurant_name, r.is_open AS restaurant_open
            FROM food_items f
            JOIN restaurants r ON f.restaurant_id = r.id
            WHERE f.name LIKE ? OR f.category LIKE ? OR f.description LIKE ? OR r.name LIKE ?
            ORDER BY f.is_available DESC, f.name ASC;
            """,
            (like_q, like_q, like_q, like_q),
        ).fetchall()
        conn.close()

    return render_template(
        "customer/search.html",
        q=q,
        restaurants=restaurants,
        foods=foods,
    )


@app.route("/customer/cart")
@login_required
def view_cart():
    conn = get_db_connection()
    items = conn.execute(
        """
        SELECT c.id AS cart_id, c.food_id, c.quantity,
               f.name, f.description, f.price, f.image_url, f.is_available, f.restaurant_id,
               r.name AS restaurant_name, r.is_open AS restaurant_open
        FROM cart c
        JOIN food_items f ON c.food_id = f.id
        JOIN restaurants r ON f.restaurant_id = r.id
        WHERE c.user_id = ?
        ORDER BY c.id ASC;
        """,
        (session["user_id"],),
    ).fetchall()
    conn.close()

    subtotal = sum(float(row["price"]) * int(row["quantity"]) for row in items)
    delivery_fee = DELIVERY_FEE if items else 0.0
    grand_total = round(subtotal + delivery_fee, 2)

    return render_template(
        "customer/cart.html",
        items=items,
        subtotal=round(subtotal, 2),
        delivery_fee=round(delivery_fee, 2),
        grand_total=grand_total,
    )


@app.route("/customer/cart/add/<int:food_id>", methods=["POST"])
@login_required
def add_to_cart(food_id):
    try:
        qty = max(1, int(request.form.get("quantity", 1)))
    except ValueError:
        qty = 1

    conn = get_db_connection()
    food = conn.execute(
        """
        SELECT f.*, r.is_open
        FROM food_items f
        JOIN restaurants r ON f.restaurant_id = r.id
        WHERE f.id = ?;
        """,
        (food_id,),
    ).fetchone()

    if not food or not food["is_available"] or not food["is_open"]:
        conn.close()
        flash("This food item is currently unavailable.", "error")
        return redirect(request.referrer or url_for("customer_restaurants"))

    # Keep cart focused on a single restaurant for clean COD fulfillment
    existing_rest = conn.execute(
        """
        SELECT DISTINCT f.restaurant_id
        FROM cart c
        JOIN food_items f ON c.food_id = f.id
        WHERE c.user_id = ?;
        """,
        (session["user_id"],),
    ).fetchone()

    if existing_rest and existing_rest["restaurant_id"] != food["restaurant_id"]:
        conn.close()
        flash(
            "Your cart has items from another restaurant. Clear your cart first to switch restaurants.",
            "warning",
        )
        return redirect(request.referrer or url_for("view_cart"))

    current_item = conn.execute(
        "SELECT id, quantity FROM cart WHERE user_id = ? AND food_id = ?;",
        (session["user_id"], food_id),
    ).fetchone()

    if current_item:
        new_qty = current_item["quantity"] + qty
        conn.execute(
            "UPDATE cart SET quantity = ? WHERE id = ?;",
            (new_qty, current_item["id"]),
        )
    else:
        conn.execute(
            "INSERT INTO cart (user_id, food_id, quantity) VALUES (?, ?, ?);",
            (session["user_id"], food_id, qty),
        )

    conn.commit()
    conn.close()
    flash(f"Added '{food['name']}' to cart.", "success")
    return redirect(request.referrer or url_for("view_cart"))


@app.route("/customer/cart/update/<int:cart_id>", methods=["POST"])
@login_required
def update_cart(cart_id):
    try:
        qty = int(request.form.get("quantity", 1))
    except ValueError:
        qty = 1

    conn = get_db_connection()
    item = conn.execute(
        "SELECT id FROM cart WHERE id = ? AND user_id = ?;",
        (cart_id, session["user_id"]),
    ).fetchone()

    if not item:
        conn.close()
        flash("Cart item not found.", "error")
        return redirect(url_for("view_cart"))

    if qty <= 0:
        conn.execute("DELETE FROM cart WHERE id = ?;", (cart_id,))
        flash("Item removed from cart.", "success")
    else:
        conn.execute("UPDATE cart SET quantity = ? WHERE id = ?;", (qty, cart_id))
        flash("Cart quantity updated.", "success")

    conn.commit()
    conn.close()
    return redirect(url_for("view_cart"))


@app.route("/customer/cart/remove/<int:cart_id>", methods=["POST"])
@login_required
def remove_cart_item(cart_id):
    conn = get_db_connection()
    conn.execute(
        "DELETE FROM cart WHERE id = ? AND user_id = ?;",
        (cart_id, session["user_id"]),
    )
    conn.commit()
    conn.close()
    flash("Removed item from cart.", "success")
    return redirect(url_for("view_cart"))


@app.route("/customer/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    conn = get_db_connection()
    items = conn.execute(
        """
        SELECT c.food_id, c.quantity, f.name, f.price, f.image_url, f.is_available, f.restaurant_id,
               r.name AS restaurant_name, r.is_open
        FROM cart c
        JOIN food_items f ON c.food_id = f.id
        JOIN restaurants r ON f.restaurant_id = r.id
        WHERE c.user_id = ?;
        """,
        (session["user_id"],),
    ).fetchall()

    if not items:
        conn.close()
        flash("Your cart is empty.", "warning")
        return redirect(url_for("customer_restaurants"))

    user_row = conn.execute(
        "SELECT phone, address FROM users WHERE id = ?;", (session["user_id"],)
    ).fetchone()
    default_phone = user_row["phone"] if user_row and user_row["phone"] else ""
    default_address = user_row["address"] if user_row and user_row["address"] else ""

    # Backend calculation & verification from DB prices
    subtotal = 0.0
    for row in items:
        if not row["is_available"] or not row["is_open"] or int(row["quantity"]) <= 0:
            conn.close()
            flash(f"'{row['name']}' is unavailable. Please update your cart.", "error")
            return redirect(url_for("view_cart"))
        subtotal += float(row["price"]) * int(row["quantity"])

    verified_total = round(subtotal + DELIVERY_FEE, 2)

    if request.method == "POST":
        delivery_address = request.form.get("delivery_address", "").strip()
        phone = request.form.get("phone", "").strip()

        if len(delivery_address) < 8:
            conn.close()
            flash("Please enter a complete delivery address.", "error")
            return render_template(
                "customer/checkout.html",
                items=items,
                subtotal=round(subtotal, 2),
                delivery_fee=DELIVERY_FEE,
                grand_total=verified_total,
                phone=phone or default_phone,
                address=delivery_address or default_address,
            )

        clean_digits = "".join(ch for ch in phone if ch.isdigit())
        if len(clean_digits) < 10:
            conn.close()
            flash("Please enter a valid 10-digit phone number.", "error")
            return render_template(
                "customer/checkout.html",
                items=items,
                subtotal=round(subtotal, 2),
                delivery_fee=DELIVERY_FEE,
                grand_total=verified_total,
                phone=phone or default_phone,
                address=delivery_address or default_address,
            )

        restaurant_id = items[0]["restaurant_id"]
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO orders (
                user_id, restaurant_id, total_amount, delivery_fee,
                payment_method, status, delivery_address, phone
            )
            VALUES (?, ?, ?, ?, 'COD', 'Pending', ?, ?);
            """,
            (
                session["user_id"],
                restaurant_id,
                verified_total,
                DELIVERY_FEE,
                delivery_address,
                phone,
            ),
        )
        order_id = cursor.lastrowid

        for row in items:
            unit_price = float(row["price"])
            qty = int(row["quantity"])
            line_subtotal = round(unit_price * qty, 2)
            cursor.execute(
                """
                INSERT INTO order_items (
                    order_id, food_id, food_name, food_image, unit_price, quantity, subtotal
                )
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    order_id,
                    row["food_id"],
                    row["name"],
                    row["image_url"],
                    unit_price,
                    qty,
                    line_subtotal,
                ),
            )

        # Save latest phone/address to profile for convenience
        cursor.execute(
            "UPDATE users SET phone = ?, address = ? WHERE id = ?;",
            (phone, delivery_address, session["user_id"]),
        )
        # Clear cart
        cursor.execute("DELETE FROM cart WHERE user_id = ?;", (session["user_id"],))
        conn.commit()
        conn.close()

        flash("Order placed with Cash on Delivery!", "success")
        return redirect(url_for("order_success", order_id=order_id))

    conn.close()
    return render_template(
        "customer/checkout.html",
        items=items,
        subtotal=round(subtotal, 2),
        delivery_fee=DELIVERY_FEE,
        grand_total=verified_total,
        phone=default_phone,
        address=default_address,
    )


@app.route("/customer/order-success/<int:order_id>")
@login_required
def order_success(order_id):
    conn = get_db_connection()
    order = conn.execute(
        """
        SELECT o.*, r.name AS restaurant_name, r.image_url AS restaurant_image
        FROM orders o
        JOIN restaurants r ON o.restaurant_id = r.id
        WHERE o.id = ? AND o.user_id = ?;
        """,
        (order_id, session["user_id"]),
    ).fetchone()
    if not order:
        conn.close()
        flash("Order not found.", "error")
        return redirect(url_for("order_history"))

    order_items = conn.execute(
        "SELECT * FROM order_items WHERE order_id = ? ORDER BY id ASC;",
        (order_id,),
    ).fetchall()
    conn.close()

    return render_template(
        "customer/order_success.html",
        order=order,
        order_items=order_items,
    )


@app.route("/customer/track-order/<int:order_id>")
@login_required
def track_order(order_id):
    conn = get_db_connection()
    order = conn.execute(
        """
        SELECT o.*, r.name AS restaurant_name, r.delivery_time
        FROM orders o
        JOIN restaurants r ON o.restaurant_id = r.id
        WHERE o.id = ? AND o.user_id = ?;
        """,
        (order_id, session["user_id"]),
    ).fetchone()
    if not order:
        conn.close()
        flash("Order not found.", "error")
        return redirect(url_for("order_history"))

    order_items = conn.execute(
        "SELECT * FROM order_items WHERE order_id = ? ORDER BY id ASC;",
        (order_id,),
    ).fetchall()
    conn.close()

    return render_template(
        "customer/track_order.html",
        order=order,
        order_items=order_items,
    )


@app.route("/api/orders/<int:order_id>/status")
@login_required
def api_order_status(order_id):
    conn = get_db_connection()
    order = conn.execute(
        "SELECT id, status, updated_at FROM orders WHERE id = ? AND user_id = ?;",
        (order_id, session["user_id"]),
    ).fetchone()
    conn.close()
    if not order:
        return jsonify({"error": "Not found"}), 404
    return jsonify({
        "id": order["id"],
        "status": order["status"],
        "updated_at": order["updated_at"],
    })


@app.route("/customer/orders")
@login_required
def order_history():
    conn = get_db_connection()
    orders = conn.execute(
        """
        SELECT o.*, r.name AS restaurant_name, r.image_url AS restaurant_image
        FROM orders o
        JOIN restaurants r ON o.restaurant_id = r.id
        WHERE o.user_id = ?
        ORDER BY o.id DESC;
        """,
        (session["user_id"],),
    ).fetchall()

    items_by_order = {}
    for o in orders:
        items_by_order[o["id"]] = conn.execute(
            "SELECT * FROM order_items WHERE order_id = ? ORDER BY id ASC;",
            (o["id"],),
        ).fetchall()
    conn.close()

    return render_template(
        "customer/order_history.html",
        orders=orders,
        items_by_order=items_by_order,
    )


@app.route("/customer/profile", methods=["GET", "POST"])
@login_required
def profile():
    conn = get_db_connection()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        if len(name) < 2:
            flash("Name must be at least 2 characters.", "error")
        else:
            conn.execute(
                "UPDATE users SET name = ?, phone = ?, address = ? WHERE id = ?;",
                (name, phone, address, session["user_id"]),
            )
            conn.commit()
            session["user_name"] = name
            flash("Profile updated.", "success")

    user = conn.execute(
        "SELECT id, name, email, role, phone, address FROM users WHERE id = ?;",
        (session["user_id"],),
    ).fetchone()
    conn.close()
    return render_template("customer/profile.html", user=user)


# -------------------- Admin Module --------------------


import os
import sqlite3
from functools import wraps
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from database import get_db_connection, init_db

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "foodie-secret-key-change-in-production")

UPLOAD_FOLDER = os.path.join("static", "uploads")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}
DELIVERY_FEE = 40.0
VALID_STATUSES = [
    "Pending",
    "Confirmed",
    "Preparing",
    "Out for Delivery",
    "Delivered",
    "Cancelled",
]

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
init_db()


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def save_uploaded_image(file_storage, default_path):
    if not file_storage or not file_storage.filename:
        return default_path
    if not allowed_file(file_storage.filename):
        return None
    safe_name = secure_filename(file_storage.filename)
    target_path = os.path.join(UPLOAD_FOLDER, safe_name)
    file_storage.save(target_path)
    return "/" + target_path.replace("\\", "/")


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login", next=request.path))
        return f(*args, **kwargs)

    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in as an administrator.", "warning")
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            flash("Admin access is required for that page.", "error")
            return redirect(url_for("customer_dashboard"))
        return f(*args, **kwargs)

    return decorated


def get_cart_count(conn, user_id):
    row = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) AS total_qty FROM cart WHERE user_id = ?;",
        (user_id,),
    ).fetchone()
    return int(row["total_qty"]) if row else 0


@app.context_processor
def inject_globals():
    cart_count = 0
    user_id = session.get("user_id")
    if user_id and session.get("role") != "admin":
        try:
            conn = get_db_connection()
            cart_count = get_cart_count(conn, user_id)
            conn.close()
        except sqlite3.Error:
            cart_count = 0
    return {
        "cart_count": cart_count,
        "current_user_name": session.get("user_name"),
        "current_user_role": session.get("role"),
    }


# -------------------- Auth Routes (Integrates with Existing users Table) --------------------


@app.route("/")
def index():
    if "user_id" in session:
        if session.get("role") == "admin":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("customer_dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Email and password are required.", "error")
            return render_template("login.html")

        conn = get_db_connection()
        user = conn.execute(
            "SELECT id, name, email, password_hash, role FROM users WHERE LOWER(email) = ?;",
            (email,),
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["user_email"] = user["email"]
            session["role"] = (user["role"] or "customer").lower()
            flash(f"Welcome back, {user['name']}!", "success")

            next_url = request.form.get("next") or request.args.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)
            if session["role"] == "admin":
                return redirect(url_for("admin_dashboard"))
            return redirect(url_for("customer_dashboard"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()

        if len(name) < 2:
            flash("Please enter your full name.", "error")
            return render_template("register.html")
        if "@" not in email or "." not in email:
            flash("Please enter a valid email address.", "error")
            return render_template("register.html")
        if len(password) < 6:
            flash("Password must be at least 6 characters.", "error")
            return render_template("register.html")

        conn = get_db_connection()
        existing = conn.execute(
            "SELECT id FROM users WHERE LOWER(email) = ?;", (email,)
        ).fetchone()
        if existing:
            conn.close()
            flash("An account with that email already exists.", "error")
            return render_template("register.html")

        pw_hash = generate_password_hash(password)
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO users (name, email, password_hash, role, phone, address)
            VALUES (?, ?, ?, 'customer', ?, ?);
            """,
            (name, email, pw_hash, phone, address),
        )
        conn.commit()
        user_id = cursor.lastrowid
        conn.close()

        session.clear()
        session["user_id"] = user_id
        session["user_name"] = name
        session["user_email"] = email
        session["role"] = "customer"
        flash("Account created successfully!", "success")
        return redirect(url_for("customer_dashboard"))

    return render_template("register.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# -------------------- Customer Module --------------------


@app.route("/customer/dashboard")
@login_required
def customer_dashboard():
    conn = get_db_connection()
    restaurants = conn.execute(
        "SELECT * FROM restaurants ORDER BY is_open DESC, rating DESC;"
    ).fetchall()
    popular_foods = conn.execute(
        """
        SELECT f.*, r.name AS restaurant_name, r.delivery_time
        FROM food_items f
        JOIN restaurants r ON f.restaurant_id = r.id
        WHERE f.is_available = 1 AND r.is_open = 1
        ORDER BY f.id ASC
        LIMIT 8;
        """
    ).fetchall()
    active_order = conn.execute(
        """
        SELECT o.*, r.name AS restaurant_name
        FROM orders o
        JOIN restaurants r ON o.restaurant_id = r.id
        WHERE o.user_id = ? AND o.status NOT IN ('Delivered', 'Cancelled')
        ORDER BY o.id DESC
        LIMIT 1;
        """,
        (session["user_id"],),
    ).fetchone()
    conn.close()

    return render_template(
        "customer/dashboard.html",
        restaurants=restaurants,
        popular_foods=popular_foods,
        active_order=active_order,
    )


@app.route("/customer/restaurants")
@login_required
def customer_restaurants():
    cuisine = request.args.get("cuisine", "").strip()
    conn = get_db_connection()
    cuisines = [
        row["cuisine"]
        for row in conn.execute(
            "SELECT DISTINCT cuisine FROM restaurants ORDER BY cuisine ASC;"
        ).fetchall()
    ]
    if cuisine and cuisine.lower() != "all":
        restaurants = conn.execute(
            "SELECT * FROM restaurants WHERE LOWER(cuisine) = LOWER(?) ORDER BY rating DESC;",
            (cuisine,),
        ).fetchall()
    else:
        restaurants = conn.execute(
            "SELECT * FROM restaurants ORDER BY is_open DESC, rating DESC;"
        ).fetchall()
    conn.close()

    return render_template(
        "customer/restaurants.html",
        restaurants=restaurants,
        cuisines=cuisines,
        selected_cuisine=cuisine or "All",
    )


@app.route("/customer/menu/<int:restaurant_id>")
@login_required
def restaurant_menu(restaurant_id):
    conn = get_db_connection()
    restaurant = conn.execute(
        "SELECT * FROM restaurants WHERE id = ?;", (restaurant_id,)
    ).fetchone()
    if not restaurant:
        conn.close()
        flash("Restaurant not found.", "error")
        return redirect(url_for("customer_restaurants"))

    foods = conn.execute(
        "SELECT * FROM food_items WHERE restaurant_id = ? ORDER BY category ASC, name ASC;",
        (restaurant_id,),
    ).fetchall()
    cart_rows = conn.execute(
        "SELECT food_id, quantity FROM cart WHERE user_id = ?;", (session["user_id"],)
    ).fetchall()
    conn.close()

    cart_qty_map = {row["food_id"]: row["quantity"] for row in cart_rows}
    return render_template(
        "customer/menu.html",
        restaurant=restaurant,
        foods=foods,
        cart_qty_map=cart_qty_map,
    )


@app.route("/customer/search")
@login_required
def search():
    q = request.args.get("q", "").strip()
    restaurants = []
    foods = []

    if q:
        like_q = f"%{q}%"
        conn = get_db_connection()
        restaurants = conn.execute(
            """
            SELECT * FROM restaurants
            WHERE name LIKE ? OR cuisine LIKE ? OR description LIKE ?
            ORDER BY rating DESC;
            """,
            (like_q, like_q, like_q),
        ).fetchall()
        foods = conn.execute(
            """
            SELECT f.*, r.name AS restaurant_name, r.is_open AS restaurant_open
            FROM food_items f
            JOIN restaurants r ON f.restaurant_id = r.id
            WHERE f.name LIKE ? OR f.category LIKE ? OR f.description LIKE ? OR r.name LIKE ?
            ORDER BY f.is_available DESC, f.name ASC;
            """,
            (like_q, like_q, like_q, like_q),
        ).fetchall()
        conn.close()

    return render_template(
        "customer/search.html",
        q=q,
        restaurants=restaurants,
        foods=foods,
    )


@app.route("/customer/cart")
@login_required
def view_cart():
    conn = get_db_connection()
    items = conn.execute(
        """
        SELECT c.id AS cart_id, c.food_id, c.quantity,
               f.name, f.description, f.price, f.image_url, f.is_available, f.restaurant_id,
               r.name AS restaurant_name, r.is_open AS restaurant_open
        FROM cart c
        JOIN food_items f ON c.food_id = f.id
        JOIN restaurants r ON f.restaurant_id = r.id
        WHERE c.user_id = ?
        ORDER BY c.id ASC;
        """,
        (session["user_id"],),
    ).fetchall()
    conn.close()

    subtotal = sum(float(row["price"]) * int(row["quantity"]) for row in items)
    delivery_fee = DELIVERY_FEE if items else 0.0
    grand_total = round(subtotal + delivery_fee, 2)

    return render_template(
        "customer/cart.html",
        items=items,
        subtotal=round(subtotal, 2),
        delivery_fee=round(delivery_fee, 2),
        grand_total=grand_total,
    )


@app.route("/customer/cart/add/<int:food_id>", methods=["POST"])
@login_required
def add_to_cart(food_id):
    try:
        qty = max(1, int(request.form.get("quantity", 1)))
    except ValueError:
        qty = 1

    conn = get_db_connection()
    food = conn.execute(
        """
        SELECT f.*, r.is_open
        FROM food_items f
        JOIN restaurants r ON f.restaurant_id = r.id
        WHERE f.id = ?;
        """,
        (food_id,),
    ).fetchone()

    if not food or not food["is_available"] or not food["is_open"]:
        conn.close()
        flash("This food item is currently unavailable.", "error")
        return redirect(request.referrer or url_for("customer_restaurants"))

    # Keep cart focused on a single restaurant for clean COD fulfillment
    existing_rest = conn.execute(
        """
        SELECT DISTINCT f.restaurant_id
        FROM cart c
        JOIN food_items f ON c.food_id = f.id
        WHERE c.user_id = ?;
        """,
        (session["user_id"],),
    ).fetchone()

    if existing_rest and existing_rest["restaurant_id"] != food["restaurant_id"]:
        conn.close()
        flash(
            "Your cart has items from another restaurant. Clear your cart first to switch restaurants.",
            "warning",
        )
        return redirect(request.referrer or url_for("view_cart"))

    current_item = conn.execute(
        "SELECT id, quantity FROM cart WHERE user_id = ? AND food_id = ?;",
        (session["user_id"], food_id),
    ).fetchone()

    if current_item:
        new_qty = current_item["quantity"] + qty
        conn.execute(
            "UPDATE cart SET quantity = ? WHERE id = ?;",
            (new_qty, current_item["id"]),
        )
    else:
        conn.execute(
            "INSERT INTO cart (user_id, food_id, quantity) VALUES (?, ?, ?);",
            (session["user_id"], food_id, qty),
        )

    conn.commit()
    conn.close()
    flash(f"Added '{food['name']}' to cart.", "success")
    return redirect(request.referrer or url_for("view_cart"))


@app.route("/customer/cart/update/<int:cart_id>", methods=["POST"])
@login_required
def update_cart(cart_id):
    try:
        qty = int(request.form.get("quantity", 1))
    except ValueError:
        qty = 1

    conn = get_db_connection()
    item = conn.execute(
        "SELECT id FROM cart WHERE id = ? AND user_id = ?;",
        (cart_id, session["user_id"]),
    ).fetchone()

    if not item:
        conn.close()
        flash("Cart item not found.", "error")
        return redirect(url_for("view_cart"))

    if qty <= 0:
        conn.execute("DELETE FROM cart WHERE id = ?;", (cart_id,))
        flash("Item removed from cart.", "success")
    else:
        conn.execute("UPDATE cart SET quantity = ? WHERE id = ?;", (qty, cart_id))
        flash("Cart quantity updated.", "success")

    conn.commit()
    conn.close()
    return redirect(url_for("view_cart"))


@app.route("/customer/cart/remove/<int:cart_id>", methods=["POST"])
@login_required
def remove_cart_item(cart_id):
    conn = get_db_connection()
    conn.execute(
        "DELETE FROM cart WHERE id = ? AND user_id = ?;",
        (cart_id, session["user_id"]),
    )
    conn.commit()
    conn.close()
    flash("Removed item from cart.", "success")
    return redirect(url_for("view_cart"))


@app.route("/customer/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    conn = get_db_connection()
    items = conn.execute(
        """
        SELECT c.food_id, c.quantity, f.name, f.price, f.image_url, f.is_available, f.restaurant_id,
               r.name AS restaurant_name, r.is_open
        FROM cart c
        JOIN food_items f ON c.food_id = f.id
        JOIN restaurants r ON f.restaurant_id = r.id
        WHERE c.user_id = ?;
        """,
        (session["user_id"],),
    ).fetchall()

    if not items:
        conn.close()
        flash("Your cart is empty.", "warning")
        return redirect(url_for("customer_restaurants"))

    user_row = conn.execute(
        "SELECT phone, address FROM users WHERE id = ?;", (session["user_id"],)
    ).fetchone()
    default_phone = user_row["phone"] if user_row and user_row["phone"] else ""
    default_address = user_row["address"] if user_row and user_row["address"] else ""

    # Backend calculation & verification from DB prices
    subtotal = 0.0
    for row in items:
        if not row["is_available"] or not row["is_open"] or int(row["quantity"]) <= 0:
            conn.close()
            flash(f"'{row['name']}' is unavailable. Please update your cart.", "error")
            return redirect(url_for("view_cart"))
        subtotal += float(row["price"]) * int(row["quantity"])

    verified_total = round(subtotal + DELIVERY_FEE, 2)

    if request.method == "POST":
        delivery_address = request.form.get("delivery_address", "").strip()
        phone = request.form.get("phone", "").strip()

        if len(delivery_address) < 8:
            conn.close()
            flash("Please enter a complete delivery address.", "error")
            return render_template(
                "customer/checkout.html",
                items=items,
                subtotal=round(subtotal, 2),
                delivery_fee=DELIVERY_FEE,
                grand_total=verified_total,
                phone=phone or default_phone,
                address=delivery_address or default_address,
            )

        clean_digits = "".join(ch for ch in phone if ch.isdigit())
        if len(clean_digits) < 10:
            conn.close()
            flash("Please enter a valid 10-digit phone number.", "error")
            return render_template(
                "customer/checkout.html",
                items=items,
                subtotal=round(subtotal, 2),
                delivery_fee=DELIVERY_FEE,
                grand_total=verified_total,
                phone=phone or default_phone,
                address=delivery_address or default_address,
            )

        restaurant_id = items[0]["restaurant_id"]
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO orders (
                user_id, restaurant_id, total_amount, delivery_fee,
                payment_method, status, delivery_address, phone
            )
            VALUES (?, ?, ?, ?, 'COD', 'Pending', ?, ?);
            """,
            (
                session["user_id"],
                restaurant_id,
                verified_total,
                DELIVERY_FEE,
                delivery_address,
                phone,
            ),
        )
        order_id = cursor.lastrowid

        for row in items:
            unit_price = float(row["price"])
            qty = int(row["quantity"])
            line_subtotal = round(unit_price * qty, 2)
            cursor.execute(
                """
                INSERT INTO order_items (
                    order_id, food_id, food_name, food_image, unit_price, quantity, subtotal
                )
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    order_id,
                    row["food_id"],
                    row["name"],
                    row["image_url"],
                    unit_price,
                    qty,
                    line_subtotal,
                ),
            )

        # Save latest phone/address to profile for convenience
        cursor.execute(
            "UPDATE users SET phone = ?, address = ? WHERE id = ?;",
            (phone, delivery_address, session["user_id"]),
        )
        # Clear cart
        cursor.execute("DELETE FROM cart WHERE user_id = ?;", (session["user_id"],))
        conn.commit()
        conn.close()

        flash("Order placed with Cash on Delivery!", "success")
        return redirect(url_for("order_success", order_id=order_id))

    conn.close()
    return render_template(
        "customer/checkout.html",
        items=items,
        subtotal=round(subtotal, 2),
        delivery_fee=DELIVERY_FEE,
        grand_total=verified_total,
        phone=default_phone,
        address=default_address,
    )


@app.route("/customer/order-success/<int:order_id>")
@login_required
def order_success(order_id):
    conn = get_db_connection()
    order = conn.execute(
        """
        SELECT o.*, r.name AS restaurant_name, r.image_url AS restaurant_image
        FROM orders o
        JOIN restaurants r ON o.restaurant_id = r.id
        WHERE o.id = ? AND o.user_id = ?;
        """,
        (order_id, session["user_id"]),
    ).fetchone()
    if not order:
        conn.close()
        flash("Order not found.", "error")
        return redirect(url_for("order_history"))

    order_items = conn.execute(
        "SELECT * FROM order_items WHERE order_id = ? ORDER BY id ASC;",
        (order_id,),
    ).fetchall()
    conn.close()

    return render_template(
        "customer/order_success.html",
        order=order,
        order_items=order_items,
    )


@app.route("/customer/track-order/<int:order_id>")
@login_required
def track_order(order_id):
    conn = get_db_connection()
    order = conn.execute(
        """
        SELECT o.*, r.name AS restaurant_name, r.delivery_time
        FROM orders o
        JOIN restaurants r ON o.restaurant_id = r.id
        WHERE o.id = ? AND o.user_id = ?;
        """,
        (order_id, session["user_id"]),
    ).fetchone()
    if not order:
        conn.close()
        flash("Order not found.", "error")
        return redirect(url_for("order_history"))

    order_items = conn.execute(
        "SELECT * FROM order_items WHERE order_id = ? ORDER BY id ASC;",
        (order_id,),
    ).fetchall()
    conn.close()

    return render_template(
        "customer/track_order.html",
        order=order,
        order_items=order_items,
    )


@app.route("/api/orders/<int:order_id>/status")
@login_required
def api_order_status(order_id):
    conn = get_db_connection()
    order = conn.execute(
        "SELECT id, status, updated_at FROM orders WHERE id = ? AND user_id = ?;",
        (order_id, session["user_id"]),
    ).fetchone()
    conn.close()
    if not order:
        return jsonify({"error": "Not found"}), 404
    return jsonify({
        "id": order["id"],
        "status": order["status"],
        "updated_at": order["updated_at"],
    })


@app.route("/customer/orders")
@login_required
def order_history():
    conn = get_db_connection()
    orders = conn.execute(
        """
        SELECT o.*, r.name AS restaurant_name, r.image_url AS restaurant_image
        FROM orders o
        JOIN restaurants r ON o.restaurant_id = r.id
        WHERE o.user_id = ?
        ORDER BY o.id DESC;
        """,
        (session["user_id"],),
    ).fetchall()

    items_by_order = {}
    for o in orders:
        items_by_order[o["id"]] = conn.execute(
            "SELECT * FROM order_items WHERE order_id = ? ORDER BY id ASC;",
            (o["id"],),
        ).fetchall()
    conn.close()

    return render_template(
        "customer/order_history.html",
        orders=orders,
        items_by_order=items_by_order,
    )


@app.route("/customer/profile", methods=["GET", "POST"])
@login_required
def profile():
    conn = get_db_connection()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        if len(name) < 2:
            flash("Name must be at least 2 characters.", "error")
        else:
            conn.execute(
                "UPDATE users SET name = ?, phone = ?, address = ? WHERE id = ?;",
                (name, phone, address, session["user_id"]),
            )
            conn.commit()
            session["user_name"] = name
            flash("Profile updated.", "success")

    user = conn.execute(
        "SELECT id, name, email, role, phone, address FROM users WHERE id = ?;",
        (session["user_id"],),
    ).fetchone()
    conn.close()
    return render_template("customer/profile.html", user=user)


# -------------------- Admin Module --------------------


@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    conn = get_db_connection()
    stats = {
        "restaurants": conn.execute("SELECT COUNT(*) AS c FROM restaurants;").fetchone()["c"],
        "foods": conn.execute("SELECT COUNT(*) AS c FROM food_items;").fetchone()["c"],
        "orders": conn.execute("SELECT COUNT(*) AS c FROM orders;").fetchone()["c"],
        "revenue": conn.execute(
            "SELECT COALESCE(SUM(total_amount), 0) AS r FROM orders WHERE status != 'Cancelled';"
        ).fetchone()["r"],
    }
    recent_orders = conn.execute(
        """
        SELECT o.*, u.name AS customer_name, r.name AS restaurant_name
        FROM orders o
        JOIN users u ON o.user_id = u.id
        JOIN restaurants r ON o.restaurant_id = r.id
        ORDER BY o.id DESC
        LIMIT 8;
        """
    ).fetchall()
    conn.close()

    return render_template(
        "admin/dashboard.html",
        stats=stats,
        recent_orders=recent_orders,
        valid_statuses=VALID_STATUSES,
    )


@app.route("/admin/restaurants")
@admin_required
def admin_restaurants():
    conn = get_db_connection()
    restaurants = conn.execute("SELECT * FROM restaurants ORDER BY id DESC;").fetchall()
    conn.close()
    return render_template("admin/restaurants.html", restaurants=restaurants)


@app.route("/admin/restaurants/add", methods=["GET", "POST"])
@admin_required
def add_restaurant():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        cuisine = request.form.get("cuisine", "").strip()
        description = request.form.get("description", "").strip()
        delivery_time = request.form.get("delivery_time", "25-35 min").strip()
        is_open = 1 if request.form.get("is_open") == "1" else 0
        image_url = request.form.get("image_url", "").strip() or "/static/images/restaurants/spice-route.jpg"

        uploaded_path = save_uploaded_image(request.files.get("image_file"), image_url)
        if uploaded_path is None:
            flash("Invalid image format. Use PNG, JPG, JPEG, WEBP, or GIF.", "error")
            return render_template("admin/add_restaurant.html")

        if not name or not cuisine or not description:
            flash("Name, cuisine, and description are required.", "error")
            return render_template("admin/add_restaurant.html")

        conn = get_db_connection()
        conn.execute(
            """
            INSERT INTO restaurants (name, cuisine, description, image_url, delivery_time, is_open)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (name, cuisine, description, uploaded_path, delivery_time, is_open),
        )
        conn.commit()
        conn.close()
        flash("Restaurant added successfully.", "success")
        return redirect(url_for("admin_restaurants"))

    return render_template("admin/add_restaurant.html")


@app.route("/admin/restaurants/edit/<int:restaurant_id>", methods=["GET", "POST"])
@admin_required
def edit_restaurant(restaurant_id):
    conn = get_db_connection()
    restaurant = conn.execute(
        "SELECT * FROM restaurants WHERE id = ?;", (restaurant_id,)
    ).fetchone()
    if not restaurant:
        conn.close()
        flash("Restaurant not found.", "error")
        return redirect(url_for("admin_restaurants"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        cuisine = request.form.get("cuisine", "").strip()
        description = request.form.get("description", "").strip()
        delivery_time = request.form.get("delivery_time", "25-35 min").strip()
        is_open = 1 if request.form.get("is_open") == "1" else 0
        image_url = request.form.get("image_url", "").strip() or restaurant["image_url"]

        uploaded_path = save_uploaded_image(request.files.get("image_file"), image_url)
        if uploaded_path is None:
            conn.close()
            flash("Invalid image format.", "error")
            return render_template("admin/edit_restaurant.html", restaurant=restaurant)

        if not name or not cuisine or not description:
            conn.close()
            flash("Name, cuisine, and description are required.", "error")
            return render_template("admin/edit_restaurant.html", restaurant=restaurant)

        conn.execute(
            """
            UPDATE restaurants
            SET name = ?, cuisine = ?, description = ?, image_url = ?, delivery_time = ?, is_open = ?
            WHERE id = ?;
            """,
            (name, cuisine, description, uploaded_path, delivery_time, is_open, restaurant_id),
        )
        conn.commit()
        conn.close()
        flash("Restaurant updated.", "success")
        return redirect(url_for("admin_restaurants"))

    conn.close()
    return render_template("admin/edit_restaurant.html", restaurant=restaurant)


@app.route("/admin/restaurants/delete/<int:restaurant_id>", methods=["POST"])
@admin_required
def delete_restaurant(restaurant_id):
    conn = get_db_connection()
    conn.execute("DELETE FROM restaurants WHERE id = ?;", (restaurant_id,))
    conn.commit()
    conn.close()
    flash("Restaurant deleted.", "success")
    return redirect(url_for("admin_restaurants"))


@app.route("/admin/foods")
@admin_required
def admin_foods():
    conn = get_db_connection()
    foods = conn.execute(
        """
        SELECT f.*, r.name AS restaurant_name
        FROM food_items f
        JOIN restaurants r ON f.restaurant_id = r.id
        ORDER BY f.id DESC;
        """
    ).fetchall()
    conn.close()
    return render_template("admin/foods.html", foods=foods)


@app.route("/admin/foods/add", methods=["GET", "POST"])
@admin_required
def add_food():
    conn = get_db_connection()
    restaurants = conn.execute("SELECT id, name FROM restaurants ORDER BY name ASC;").fetchall()

    if request.method == "POST":
        try:
            restaurant_id = int(request.form.get("restaurant_id", 0))
            price = float(request.form.get("price", 0))
        except ValueError:
            conn.close()
            flash("Please enter valid restaurant and price values.", "error")
            return render_template("admin/add_food.html", restaurants=restaurants)

        name = request.form.get("name", "").strip()
        category = request.form.get("category", "Mains").strip()
        description = request.form.get("description", "").strip()
        is_available = 1 if request.form.get("is_available") == "1" else 0
        is_veg = 1 if request.form.get("is_veg") == "1" else 0
        image_url = request.form.get("image_url", "").strip() or "/static/images/foods/chicken-biryani.jpg"

        uploaded_path = save_uploaded_image(request.files.get("image_file"), image_url)
        if uploaded_path is None:
            conn.close()
            flash("Invalid image format.", "error")
            return render_template("admin/add_food.html", restaurants=restaurants)

        if not name or not description or price <= 0 or restaurant_id <= 0:
            conn.close()
            flash("Please fill all required fields with a positive price.", "error")
            return render_template("admin/add_food.html", restaurants=restaurants)

        conn.execute(
            """
            INSERT INTO food_items (
                restaurant_id, name, category, description, price, image_url, is_available, is_veg
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (restaurant_id, name, category, description, price, uploaded_path, is_available, is_veg),
        )
        conn.commit()
        conn.close()
        flash("Food item added.", "success")
        return redirect(url_for("admin_foods"))

    conn.close()
    return render_template("admin/add_food.html", restaurants=restaurants)


@app.route("/admin/foods/edit/<int:food_id>", methods=["GET", "POST"])
@admin_required
def edit_food(food_id):
    conn = get_db_connection()
    food = conn.execute("SELECT * FROM food_items WHERE id = ?;", (food_id,)).fetchone()
    restaurants = conn.execute("SELECT id, name FROM restaurants ORDER BY name ASC;").fetchall()

    if not food:
        conn.close()
        flash("Food item not found.", "error")
        return redirect(url_for("admin_foods"))

    if request.method == "POST":
        try:
            restaurant_id = int(request.form.get("restaurant_id", food["restaurant_id"]))
            price = float(request.form.get("price", food["price"]))
        except ValueError:
            conn.close()
            flash("Invalid price or restaurant.", "error")
            return render_template("admin/edit_food.html", food=food, restaurants=restaurants)

        name = request.form.get("name", "").strip()
        category = request.form.get("category", "Mains").strip()
        description = request.form.get("description", "").strip()
        is_available = 1 if request.form.get("is_available") == "1" else 0
        is_veg = 1 if request.form.get("is_veg") == "1" else 0
        image_url = request.form.get("image_url", "").strip() or food["image_url"]

        uploaded_path = save_uploaded_image(request.files.get("image_file"), image_url)
        if uploaded_path is None:
            conn.close()
            flash("Invalid image format.", "error")
            return render_template("admin/edit_food.html", food=food, restaurants=restaurants)

        if not name or not description or price <= 0:
            conn.close()
            flash("Name, description, and a positive price are required.", "error")
            return render_template("admin/edit_food.html", food=food, restaurants=restaurants)

        conn.execute(
            """
            UPDATE food_items
            SET restaurant_id = ?, name = ?, category = ?, description = ?,
                price = ?, image_url = ?, is_available = ?, is_veg = ?
            WHERE id = ?;
            """,
            (restaurant_id, name, category, description, price, uploaded_path, is_available, is_veg, food_id),
        )
        conn.commit()
        conn.close()
        flash("Food item updated.", "success")
        return redirect(url_for("admin_foods"))

    conn.close()
    return render_template("admin/edit_food.html", food=food, restaurants=restaurants)


@app.route("/admin/foods/toggle/<int:food_id>", methods=["POST"])
@admin_required
def toggle_food_availability(food_id):
    conn = get_db_connection()
    food = conn.execute("SELECT is_available FROM food_items WHERE id = ?;", (food_id,)).fetchone()
    if food:
        new_val = 0 if food["is_available"] else 1
        conn.execute("UPDATE food_items SET is_available = ? WHERE id = ?;", (new_val, food_id))
        conn.commit()
        flash("Food availability updated.", "success")
    conn.close()
    return redirect(url_for("admin_foods"))


@app.route("/admin/foods/delete/<int:food_id>", methods=["POST"])
@admin_required
def delete_food(food_id):
    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM food_items WHERE id = ?;", (food_id,))
        conn.commit()
        flash("Food item deleted.", "success")
    except sqlite3.IntegrityError:
        conn.execute("UPDATE food_items SET is_available = 0 WHERE id = ?;", (food_id,))
        conn.commit()
        flash("Item is part of past orders, so it was marked unavailable instead of deleted.", "warning")
    conn.close()
    return redirect(url_for("admin_foods"))


@app.route("/admin/orders")
@admin_required
def admin_orders():
    conn = get_db_connection()
    orders = conn.execute(
        """
        SELECT o.*, u.name AS customer_name, u.email AS customer_email, r.name AS restaurant_name
        FROM orders o
        JOIN users u ON o.user_id = u.id
        JOIN restaurants r ON o.restaurant_id = r.id
        ORDER BY o.id DESC;
        """
    ).fetchall()

    items_by_order = {}
    for o in orders:
        items_by_order[o["id"]] = conn.execute(
            "SELECT * FROM order_items WHERE order_id = ? ORDER BY id ASC;",
            (o["id"],),
        ).fetchall()
    conn.close()

    return render_template(
        "admin/orders.html",
        orders=orders,
        items_by_order=items_by_order,
        valid_statuses=VALID_STATUSES,
    )


@app.route("/admin/orders/status/<int:order_id>", methods=["POST"])
@admin_required
def update_order_status(order_id):
    new_status = request.form.get("status", "").strip()
    if new_status not in VALID_STATUSES:
        flash("Invalid order status.", "error")
        return redirect(url_for("admin_orders"))

    conn = get_db_connection()
    conn.execute(
        """
        UPDATE orders
        SET status = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?;
        """,
        (new_status, order_id),
    )
    conn.commit()
    conn.close()
    flash(f"Order #{order_id} status updated to {new_status}.", "success")
    return redirect(request.referrer or url_for("admin_orders"))


if __name__ == "__main__":
    app.run(debug=True)