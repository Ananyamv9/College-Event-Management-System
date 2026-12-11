import os
import json
import urllib.request
import urllib.error
import sqlite3
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "college_event_management_secret_key"
DATABASE = "college_events.db"


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def send_slack_notification(message):
    """Send a message to the Slack channel using the Jenkins-injected webhook."""
    webhook_url = os.environ.get("SLACK_WEBHOOK")

    if not webhook_url:
        app.logger.error("SLACK_WEBHOOK environment variable is not configured.")
        return False

    payload = json.dumps({"text": message}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            app.logger.info("Slack notification response: %s", response.status)
            return 200 <= response.status < 300
    except Exception:
        app.logger.exception("Could not send Slack notification.")
        return False


def init_db():
    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            date TEXT NOT NULL,
            venue TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS registrations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            event_id INTEGER NOT NULL,
            UNIQUE(student_id, event_id),
            FOREIGN KEY(student_id) REFERENCES students(id),
            FOREIGN KEY(event_id) REFERENCES events(id)
        )
    """)

    conn.commit()
    conn.close()


def student_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "student_id" not in session:
            flash("Please login first.")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("admin"):
            flash("Admin login required.")
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapper


@app.route("/")
def home():
    conn = get_db()
    events = conn.execute(
        "SELECT * FROM events ORDER BY date"
    ).fetchall()
    conn.close()
    return render_template("index.html", events=events)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        if not name or not email or not password:
            flash("Please fill all fields.")
            return redirect(url_for("register"))

        conn = get_db()
        try:
            conn.execute(
                "INSERT INTO students (name, email, password) VALUES (?, ?, ?)",
                (name, email, generate_password_hash(password))
            )
            conn.commit()
            flash("Registration successful. Please login.")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email already registered.")
        finally:
            conn.close()

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        conn = get_db()
        student = conn.execute(
            "SELECT * FROM students WHERE email = ?", (email,)
        ).fetchone()
        conn.close()

        if student and check_password_hash(student["password"], password):
            session.clear()
            session["student_id"] = student["id"]
            session["student_name"] = student["name"]
            return redirect(url_for("dashboard"))

        flash("Invalid email or password.")

    return render_template("login.html")


@app.route("/dashboard")
@student_required
def dashboard():
    conn = get_db()
    events = conn.execute("""
        SELECT e.*,
        (SELECT COUNT(*) FROM registrations r
         WHERE r.event_id = e.id) AS registrations
        FROM events e ORDER BY e.date
    """).fetchall()
    conn.close()
    return render_template("dashboard.html", events=events)


@app.route("/register_event/<int:event_id>", methods=["POST"])
@student_required
def register_event(event_id):
    conn = get_db()

    try:
        # Get the student and event details for the Slack message.
        student = conn.execute(
            "SELECT name, email FROM students WHERE id = ?",
            (session["student_id"],)
        ).fetchone()

        event = conn.execute(
            "SELECT title, date, venue FROM events WHERE id = ?",
            (event_id,)
        ).fetchone()

        if student is None:
            flash("Student account not found. Please login again.")
            return redirect(url_for("login"))

        if event is None:
            flash("Event not found.")
            return redirect(url_for("dashboard"))

        # Insert first. The unique constraint prevents duplicate registrations.
        conn.execute(
            "INSERT INTO registrations (student_id, event_id) VALUES (?, ?)",
            (session["student_id"], event_id)
        )
        conn.commit()

        # Notify Slack only after the database confirms the new registration.
        message = (
            "*NEW EVENT REGISTRATION*\n\n"
            "*Student Details*\n"
            f"Name: {student['name']}\n"
            f"Email: {student['email']}\n\n"
            "*Event Details*\n"
            f"Event: {event['title']}\n"
            f"Date: {event['date']}\n"
            f"Venue: {event['venue']}\n\n"
            "*Registration Status:* Successfully Registered"
        )

        slack_sent = send_slack_notification(message)

        if slack_sent:
            flash("Successfully registered! Slack notification sent.")
        else:
            flash("Successfully registered, but the Slack notification could not be sent. Please check the server logs.")

    except sqlite3.IntegrityError:
        flash("You have already registered for this event. No new Slack notification was sent.")
    finally:
        conn.close()

    return redirect(url_for("dashboard"))


@app.route("/my_events")
@student_required
def my_events():
    conn = get_db()
    events = conn.execute("""
        SELECT e.* FROM events e
        JOIN registrations r ON e.id = r.event_id
        WHERE r.student_id = ?
        ORDER BY e.date
    """, (session["student_id"],)).fetchall()
    conn.close()
    return render_template("my_events.html", events=events)


@app.route("/cancel_registration/<int:event_id>", methods=["POST"])
@student_required
def cancel_registration(event_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM registrations WHERE student_id = ? AND event_id = ?",
        (session["student_id"], event_id)
    )
    conn.commit()
    conn.close()
    flash("Event registration cancelled.")
    return redirect(url_for("my_events"))


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("home"))


# ADMIN LOGIN
@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]

        if username == "admin" and password == "admin123":
            session.clear()
            session["admin"] = True
            return redirect(url_for("admin"))

        flash("Invalid admin username or password.")

    return render_template("admin_login.html")


@app.route("/admin")
@admin_required
def admin():
    conn = get_db()

    events = conn.execute("""
        SELECT e.*,
        (SELECT COUNT(*) FROM registrations r
         WHERE r.event_id = e.id) AS registrations
        FROM events e ORDER BY e.date
    """).fetchall()

    students = conn.execute(
        "SELECT COUNT(*) AS total FROM students"
    ).fetchone()["total"]

    registrations = conn.execute(
        "SELECT COUNT(*) AS total FROM registrations"
    ).fetchone()["total"]

    conn.close()

    return render_template(
        "admin.html",
        events=events,
        students=students,
        registrations=registrations
    )


@app.route("/add_event", methods=["GET", "POST"])
@admin_required
def add_event():
    if request.method == "POST":
        title = request.form["title"].strip()
        description = request.form["description"].strip()
        date = request.form["date"]
        venue = request.form["venue"].strip()

        if not title or not description or not date or not venue:
            flash("Please fill all fields.")
            return redirect(url_for("add_event"))

        conn = get_db()
        conn.execute("""
            INSERT INTO events (title, description, date, venue)
            VALUES (?, ?, ?, ?)
        """, (title, description, date, venue))
        conn.commit()
        conn.close()

        flash("Event added successfully.")
        return redirect(url_for("admin"))

    return render_template("add_event.html", event=None)


@app.route("/edit_event/<int:event_id>", methods=["GET", "POST"])
@admin_required
def edit_event(event_id):
    conn = get_db()
    event = conn.execute(
        "SELECT * FROM events WHERE id = ?", (event_id,)
    ).fetchone()

    if event is None:
        conn.close()
        flash("Event not found.")
        return redirect(url_for("admin"))

    if request.method == "POST":
        conn.execute("""
            UPDATE events
            SET title = ?, description = ?, date = ?, venue = ?
            WHERE id = ?
        """, (
            request.form["title"].strip(),
            request.form["description"].strip(),
            request.form["date"],
            request.form["venue"].strip(),
            event_id
        ))
        conn.commit()
        conn.close()
        flash("Event updated successfully.")
        return redirect(url_for("admin"))

    conn.close()
    return render_template("add_event.html", event=event)


@app.route("/delete_event/<int:event_id>", methods=["POST"])
@admin_required
def delete_event(event_id):
    conn = get_db()
    conn.execute(
        "DELETE FROM registrations WHERE event_id = ?", (event_id,)
    )
    conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
    conn.commit()
    conn.close()

    flash("Event deleted successfully.")
    return redirect(url_for("admin"))


@app.route("/event_registrations/<int:event_id>")
@admin_required
def event_registrations(event_id):
    conn = get_db()

    event = conn.execute(
        "SELECT * FROM events WHERE id = ?", (event_id,)
    ).fetchone()

    students = conn.execute("""
        SELECT s.name, s.email
        FROM students s
        JOIN registrations r ON s.id = r.student_id
        WHERE r.event_id = ?
    """, (event_id,)).fetchall()

    conn.close()

    if event is None:
        flash("Event not found.")
        return redirect(url_for("admin"))

    return render_template(
        "event_registrations.html",
        event=event,
        students=students
    )


init_db()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5002)
