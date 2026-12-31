import os
import secrets

from flask import (Flask, render_template, abort, request, redirect,
                   url_for, session , render_template_string)
import psycopg
from psycopg.rows import dict_row

app = Flask(__name__)
app.secret_key = os.urandom(24)

# ====== APNI DETAILS (purani wali hi likhein) ======
DB_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "Ecommerce_Analytics",
    "user": "postgres",
    "password": "****",   # <-- yahan apna password likhein
}
# ===================================================

TABLES = {
    "products": "📦",
    "categories": "🗂️",
    "customers": "👥",
    "orders": "🧾",
    "order_details": "📋",
    "payments": "💳",
    "reviews": "⭐",
}

# ID column: (kis table se naam lena hai, naam wala column, nayi heading)
LOOKUPS = {
    "category_id": ("categories", "category_name", "category"),
    "product_id": ("products", "product_name", "product"),
    "customer_id": ("customers", "customer_name", "customer"),
}


def run_query(sql):
    conn = psycopg.connect(**DB_CONFIG, row_factory=dict_row)
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
            cols = [d.name for d in cur.description]
        return cols, rows
    finally:
        conn.close()


# Jin tables mein Add / Edit / Delete ho sakta hai
EDITABLE = {
    "products": ("product_id",
                 ["product_name", "category_id", "price", "stock_quantity"]),
    "categories": ("category_id", ["category_name"]),
    "customers": ("customer_id",
                  ["customer_name", "email", "phone", "address"]),
}


def run_change(sql, params):
    # "with" kaam theek ho to commit karta hai, warna rollback
    with psycopg.connect(**DB_CONFIG) as conn:
        conn.execute(sql, params)


@app.context_processor
def csrf():
    if "token" not in session:
        session["token"] = secrets.token_hex(16)
    return {"token": session["token"], "editable": EDITABLE}


def check_token():
    if request.form.get("token") != session.get("token"):
        abort(400)


@app.route("/<table_name>/new", methods=["GET", "POST"])
@app.route("/<table_name>/edit/<int:row_id>", methods=["GET", "POST"])
def edit_row(table_name, row_id=None):
    if table_name not in EDITABLE:
        abort(404)
    pk, fields = EDITABLE[table_name]
    values, categories, error = {}, [], None
    try:
        if "category_id" in fields:
            _, categories = run_query(
                "SELECT category_id, category_name FROM categories "
                "ORDER BY category_name;"
            )
        if request.method == "POST":
            check_token()
            values = {f: request.form.get(f, "").strip() for f in fields}
            params = [values[f] or None for f in fields]
            if row_id is None:
                cols = ", ".join(fields)
                marks = ", ".join(["%s"] * len(fields))
                run_change(
                    f"INSERT INTO {table_name} ({cols}) VALUES ({marks});",
                    params)
            else:
                sets = ", ".join(f"{f} = %s" for f in fields)
                run_change(
                    f"UPDATE {table_name} SET {sets} WHERE {pk} = %s;",
                    params + [row_id])
            return redirect(url_for("show_table", table_name=table_name))
        if row_id is not None:
            _, rows = run_query(
                f"SELECT * FROM {table_name} WHERE {pk} = {int(row_id)};")
            if not rows:
                abort(404)
            values = rows[0]
    except psycopg.Error as e:
        error = str(e)
    return render_template(
        "index.html", page="form", tables=TABLES, current=table_name,
        fields=fields, values=values, categories=categories,
        row_id=row_id, form_error=error, error=None,
    )


@app.route("/<table_name>/delete/<int:row_id>", methods=["POST"])
def delete_row(table_name, row_id):
    if table_name not in EDITABLE:
        abort(404)
    check_token()
    pk = EDITABLE[table_name][0]
    try:
        run_change(f"DELETE FROM {table_name} WHERE {pk} = %s;", [row_id])
    except psycopg.errors.ForeignKeyViolation:
        return render_template(
            "index.html", page="table", tables=TABLES, current=table_name,
            columns=[], rows=[],
            error="Ye record delete nahi ho sakta kyun ke doosri table "
                  "mein is ka data maujood hai. Browser mein Back dabayein.",
        )
    return redirect(url_for("show_table", table_name=table_name))


def add_names(table_name, columns, rows):
    for id_col, (source, name_col, label) in LOOKUPS.items():
        # Apni hi table mein ID ko waise hi rehne dein
        if id_col not in columns or table_name == source:
            continue
        _, found = run_query(f"SELECT {id_col}, {name_col} FROM {source};")
        names = {r[id_col]: r[name_col] for r in found}
        rows = [
            {(label if k == id_col else k): (names.get(v) if k == id_col else v)
             for k, v in r.items()}
            for r in rows
        ]
        columns = [label if c == id_col else c for c in columns]
    return columns, rows


@app.route("/")
def dashboard():
    try:
        counts = {}
        for t in TABLES:
            _, r = run_query(f'SELECT COUNT(*) AS total FROM "{t}";')
            counts[t] = int(r[0]["total"])

        products = []
        try:
            _, rows = run_query(
                "SELECT product_name AS name, MAX(price) AS price, "
                "SUM(stock_quantity) AS stock FROM products "
                "GROUP BY product_name ORDER BY product_name;"
            )
            products = [
                {"name": r["name"], "price": float(r["price"] or 0),
                 "stock": int(r["stock"] or 0)}
                for r in rows
            ]
        except Exception:
            products = []

        chart_data = {
            "tables": list(counts.keys()),
            "counts": list(counts.values()),
            "products": products,
        }
        return render_template(
            "index.html", page="dashboard", tables=TABLES,
            current="dashboard", counts=counts,
            chart_data=chart_data, error=None,
        )
    except Exception as e:
        return render_template(
            "index.html", page="dashboard", tables=TABLES,
            current="dashboard", counts={}, chart_data={},
            error=str(e),
        )


@app.route("/<table_name>")
def show_table(table_name):
    if table_name not in TABLES:
        abort(404)
    try:
        sort = {"orders": " ORDER BY order_id DESC",
                "order_details": " ORDER BY order_id DESC",
                "payments": " ORDER BY 1 DESC"}.get(table_name, " ORDER BY 1")
        columns, rows = run_query(
            f'SELECT * FROM "{table_name}"{sort} LIMIT 500;')
        columns, rows = add_names(table_name, columns, rows)
        error = None
    except Exception as e:
        columns, rows, error = [], [], str(e)

    return render_template(
        "index.html", page="table", tables=TABLES, current=table_name,
        columns=columns, rows=rows, error=error,
        pk=EDITABLE.get(table_name, (None,))[0],
    )


@app.route("/sales")
def sales():
    try:
        _, total = run_query(
            "SELECT COALESCE(SUM(quantity * unit_price), 0) AS revenue, "
            "COALESCE(SUM(quantity), 0) AS sold FROM order_details;"
        )
        _, top = run_query(
            "SELECT p.product_name, SUM(d.quantity) AS sold, "
            "SUM(d.quantity * d.unit_price) AS revenue "
            "FROM order_details d JOIN products p USING (product_id) "
            "GROUP BY p.product_name ORDER BY revenue DESC LIMIT 5;"
        )
        _, monthly = run_query(
            "SELECT to_char(o.order_date, 'YYYY-MM') AS label, "
            "SUM(d.quantity * d.unit_price) AS revenue "
            "FROM order_details d JOIN orders o USING (order_id) "
            "GROUP BY 1 ORDER BY 1;"
        )
        _, cities = run_query(
            "SELECT c.address AS label, "
            "SUM(d.quantity * d.unit_price) AS revenue "
            "FROM order_details d JOIN orders o USING (order_id) "
            "JOIN customers c USING (customer_id) "
            "GROUP BY 1 ORDER BY 2 DESC;"
        )
        sales_data = {
            key: {
                "labels": [r["label"] for r in data],
                "values": [float(r["revenue"] or 0) for r in data],
            }
            for key, data in (("monthly", monthly), ("cities", cities))
        }
        return render_template(
            "index.html", page="sales", tables=TABLES, current="sales",
            total=total[0], top=top, sales_data=sales_data, error=None,
        )
    except Exception as e:
        return render_template(
            "index.html", page="sales", tables=TABLES, current="sales",
            error=str(e),
        )

@app.route("/manage")
@app.route("/manage/<table_name>")
def manage(table_name="products"):
    if table_name not in EDITABLE:
        abort(404)
    columns, rows = run_query(
        f'SELECT * FROM "{table_name}" ORDER BY 1 LIMIT 500;')
    columns, rows = add_names(table_name, columns, rows)
    return render_template(
        "manage.html", current=table_name, columns=columns,
        rows=rows, pk=EDITABLE[table_name][0])
APP_USER = "admin"
APP_PASSWORD = "admin123"


@app.before_request
def require_login():
    if request.endpoint not in ("login", "static", "shop") and not session.get("user"):
        return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        check_token()
        if (request.form["username"] == APP_USER
                and request.form["password"] == APP_PASSWORD):
            session["user"] = APP_USER
            return redirect(url_for("dashboard"))
        error = "Username ya password ghalat hai."
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))
@app.route("/new-order", methods=["GET", "POST"])
def new_order():
    message = error = None
    if request.method == "POST":
        check_token()
        customer = request.form.get("customer", type=int)
        product = request.form.get("product", type=int)
        qty = request.form.get("qty", type=int)
        try:
            if not qty or qty < 1:
                raise ValueError("Quantity 1 ya zyada likhein.")
            with psycopg.connect(**DB_CONFIG) as conn:
                row = conn.execute(
                    "UPDATE products SET stock_quantity = stock_quantity - %s "
                    "WHERE product_id = %s AND stock_quantity >= %s "
                    "RETURNING price;", (qty, product, qty)).fetchone()
                if row is None:
                    raise ValueError("Itna stock maujood nahi.")
                order_id = conn.execute(
                    "INSERT INTO orders (customer_id, order_date) "
                    "VALUES (%s, CURRENT_DATE) RETURNING order_id;",
                    (customer,)).fetchone()[0]
                conn.execute(
                    "INSERT INTO order_details "
                    "(order_id, product_id, quantity, unit_price) "
                    "VALUES (%s, %s, %s, %s);",
                    (order_id, product, qty, row[0]))
            message = f"Order #{order_id} save ho gaya."
        except (ValueError, psycopg.Error) as e:
            error = str(e)

    _, customers = run_query(
        "SELECT customer_id, customer_name FROM customers ORDER BY 2;")
    _, products = run_query(
        "SELECT product_id, product_name, pric..."
        "FROM products ORDER BY 2;"
    )
    return render_template("new_order.html", customers=customers,
                           products=products, message=message, error=error)
@app.route("/shop", methods=["GET", "POST"])
def shop():
    error = None
    if request.method == "POST":
        check_token()
        info = [request.form.get(f, "").strip()
                for f in ("name", "email", "phone", "address")]
        ids = request.form.getlist("product", type=int)
        qtys = request.form.getlist("qty", type=int)
        try:
            if not all(info) or not ids or len(ids) != len(qtys) or min(qtys) < 1:
                raise ValueError("Cart aur details check karein.")
            with psycopg.connect(**DB_CONFIG) as conn:
                found = conn.execute(
                    "SELECT customer_id FROM customers WHERE customer_name = %s "
                    "AND email = %s AND phone = %s AND address = %s;",
                    info).fetchone()
                if found is None:
                    found = conn.execute(
                        "INSERT INTO customers (customer_name, email, phone, address) "
                        "VALUES (%s, %s, %s, %s) RETURNING customer_id;",
                        info).fetchone()
                order_id = conn.execute(
                    "INSERT INTO orders (customer_id, order_date) "
                    "VALUES (%s, CURRENT_DATE) RETURNING order_id;",
                    (found[0],)).fetchone()[0]
                for product, qty in zip(ids, qtys):
                    row = conn.execute(
                        "UPDATE products SET stock_quantity = stock_quantity - %s "
                        "WHERE product_id = %s AND stock_quantity >= %s "
                        "RETURNING price;", (qty, product, qty)).fetchone()
                    if row is None:
                        raise ValueError("Itna stock maujood nahi.")
                    conn.execute(
                        "INSERT INTO order_details "
                        "(order_id, product_id, quantity, unit_price) "
                        "VALUES (%s, %s, %s, %s);",
                        (order_id, product, qty, row[0]))
            return redirect(url_for("shop", order=order_id))
        except ValueError as e:
            error = str(e)
        except psycopg.Error as e:
            print(e)
            error = "plz Try Again."

    _, products = run_query(
        "SELECT p.product_id, p.product_name, p.price, p.stock_quantity, "
        "COALESCE(c.category_name, 'Other') AS category_name "
        "FROM products p LEFT JOIN categories c USING (category_id) "
        "WHERE p.stock_quantity > 0 ORDER BY category_name, p.product_name;")
    return render_template("shop.html", products=products, error=error,
                           order=request.args.get("order", type=int))
@app.route("/order-alerts")
def order_alerts():
    since = request.args.get("since", 0, type=int)
    _, rows = run_query(
        "SELECT COALESCE(MAX(order_id), 0) AS latest, "
        f"COUNT(*) FILTER (WHERE order_id > {int(since)}) AS new FROM orders;")
    return rows[0]
@app.route("/status", methods=["GET", "POST"])
def order_status():
    if request.method == "POST":
        check_token()
        order_id = request.form.get("order_id", type=int)
        if request.form.get("action") == "delivered":
            run_change("UPDATE orders SET delivery_status = 'Delivered' "
                       "WHERE order_id = %s;", [order_id])
        else:
            run_change("UPDATE orders SET payment_status = 'Paid' "
                       "WHERE order_id = %s;", [order_id])
        return redirect(url_for("order_status"))

    _, rows = run_query(
        "SELECT order_id, order_date, delivery_status, payment_status "
        "FROM orders ORDER BY order_id DESC;")
    page = """
    <body style="font-family:Arial;padding:20px">
    <h2>Order Status</h2><a href="/">Back to Dashboard</a>
    <table border="1" cellpadding="10" style="border-collapse:collapse;margin-top:15px">
      <tr><th>Order</th><th>Date</th><th>Delivery</th><th>Payment</th><th>Update</th></tr>
      {% for r in rows %}
      <tr>
        <td>#{{ r.order_id }}</td><td>{{ r.order_date }}</td>
        <td>{{ r.delivery_status }}</td><td>{{ r.payment_status }}</td>
        <td><form method="post" style="margin:0">
          <input type="hidden" name="token" value="{{ token }}">
          <input type="hidden" name="order_id" value="{{ r.order_id }}">
          <button name="action" value="delivered">Delivered</button>
          <button name="action" value="paid">Paid</button>
        </form></td>
      </tr>
      {% endfor %}
    </table></body>
    """
    return render_template_string(page, rows=rows)
if __name__ == "__main__":
    app.run(debug=True)