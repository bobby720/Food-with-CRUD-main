from database import get_db_connection
from werkzeug.security import generate_password_hash

name = "Foodie Admin"
email = "admin@foodie.com"
phone = "9876543210"
password = "Admin@123"

conn = get_db_connection()

existing = conn.execute(
    "SELECT id FROM users WHERE email = ?",
    (email,)
).fetchone()

if existing:

    conn.execute("""
        UPDATE users
        SET role = 'admin'
        WHERE email = ?
    """, (email,))

    print("Existing account updated to admin!")

else:

    hashed_password = generate_password_hash(password)

    conn.execute("""
        INSERT INTO users
        (name, email, phone, password, role)
        VALUES (?, ?, ?, ?, 'admin')
    """, (name, email, phone, hashed_password))

    print("Admin account created successfully!")

conn.commit()
conn.close()
