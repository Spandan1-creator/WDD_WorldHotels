from flask import Flask, render_template, request, redirect, session, url_for
from werkzeug.security import generate_password_hash, check_password_hash
from db import get_connection
from datetime import date
import uuid

# Flask Application
app=Flask(__name__)

app.secret_key = "world_hotels_secret_key"

# Homepage route
@app.route('/')
def home():

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute("SELECT * FROM hotels")
    hotels = cursor.fetchall()

    cursor.execute("SELECT * FROM currencies")
    currencies = cursor.fetchall()

    cursor.close()
    connection.close()

    return render_template("index.html", hotels=hotels, currencies = currencies)


# Hotel Search
@app.route("/search")
def search():

    city = request.args.get("city")
    check_in = request.args.get("check_in")
    check_out = request.args.get("check_out")
    rooms = request.args.get("rooms")
    room_type = request.args.get("room_type")
    guests = request.args.get("guests")
    currency = request.args.get("currency", "GBP")


    if not all([city, check_in, check_out, rooms, room_type, guests]):
        return "Please complete all search fields. "

    try:
        check_in = date.fromisoformat(check_in)
        check_out = date.fromisoformat(check_out)
        rooms = int(rooms)
        guests = int(guests)

    except ValueError:
        return " Invalid search information. "

    today = date.today()
    stay_days = (check_out - check_in).days

    if check_in < today:
        return "Check-in date cannot be in the past."
    
    if check_out < check_in:
        return "Check-in date muct be after check-in."

    if stay_days > 30:
        return "Maximum stay is 30 days. "
    
    advance_days = (check_out - today).days

    if advance_days > 90:
        return "Bookings can only be made 90 days in advance."


    # Room type rules
    room_limits = {
        "Standard": 1,
        "Double": 2,
        "Family": 4
    }

    if room_type not in room_limits:
        return "Invalid room type. "

    if guests > rooms * room_limits[room_type]:
        return "Too many guests. "

    # Connect to MYSQL
    connection = get_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute(
        "SELECT * FROM hotels WHERE city = %s",(city,)
    )
    hotels = cursor.fetchall()


    cursor.execute(
            "SELECT * FROM currencies WHERE currency_code = %s",(currency,)
        )
    selected_currency = cursor.fetchone()

    if selected_currency is None:
        cursor.close()
        connection.close()
        return "Selected currency is unavailable."

    currency_id = selected_currency["currency_id"]

    if currency == "GBP":

        exchange_rate = 1.0

    else:
        cursor.execute(
            """SELECT er.exchange_rate
               FROM exchange_rates er
               JOIN currencies c
               On er.from_currency_id = c.currency_id
               WHERE c.currency_code ='GBP'
               AND er.to_currency_id = %s""",
               (currency_id,)          
        )

        rate = cursor.fetchone()

        if rate is None:
            cursor.close()
            connection.close()
            return "Exchange rate is not available for this currency."

        exchange_rate = float(rate["exchange_rate"])

    results = []

    for hotel in hotels:

        # Check available room allocation by type
        cursor.execute(
            """
            SELECT COUNT(*) AS available_count
            FROM rooms r
            JOIN room_types rt
            ON r.room_type_id = rt.room_type_id
            WHERE r.hotel_id = %s
            AND rt.type_name = %s
            AND r.status = 'available'
            AND r.room_id NOT IN (
                SELECT room_id
                FROM bookings
                WHERE booking_status != 'cancelled'
                AND check_in < %s
                AND check_out > %s
            )
            """,
            (hotel["hotel_id"], room_type, check_out, check_in)
        )

        available = cursor.fetchone()["available_count"]

        if rooms > available:
            continue

        # Peak or off-peak price
        if check_in.month in [4, 5, 6, 7, 8, 11, 12]:
            base_price = float(hotel["peak_price"])
        else:
            base_price = float(hotel["offpeak_price"])

        # Room type price
        if room_type == "Standard":
            price = base_price

        elif room_type == "Double":
            price = base_price * 1.20

            if guests > rooms:
                price += base_price * 0.10

        else:
            price = base_price * 1.50

        # Total price
        total_price = price * rooms * stay_days

        # Advance booking discount
        if 80 <= advance_days <= 90:
            discount = 30
        elif 60 <= advance_days <= 79:
            discount = 20
        elif 45 <= advance_days <= 59:
            discount = 10
        else:
            discount = 0

        total_price -= total_price * discount / 100

        # Currency conversion
        converted_price = total_price * exchange_rate

        results.append({
            "hotel_id": hotel["hotel_id"],
            "hotel_name": hotel["hotel_name"],
            "city": hotel["city"],
            "room_type": room_type,
            "rooms": rooms,
            "stay_days": stay_days,
            "discount": discount,
            "total_price": round(converted_price, 2),
            "currency": currency
        })

    return render_template(
        "search_results.html",
        hotels=results,
        check_in=check_in,
        check_out=check_out,
        rooms=rooms,
        guests=guests,
        room_type=room_type,
        currency=currency
    )

#Booking
@app.route("/book", methods=["POST"])
def book():

    # Check whether user is logged in
    if "user_id" not in session:
        return redirect("/login")

    hotel_id = request.form.get("hotel_id")
    check_in = request.form.get("check_in")
    check_out = request.form.get("check_out")
    rooms = request.form.get("rooms")
    rooms = int(rooms)
    guests = int(guests)
    room_type = request.form.get("room_type")
    guests = request.form.get("guests")
    currency = request.form.get("currency", "GBP")
    total_price = float(request.form.get("total_price"))

    # Connect to the database
    connection = get_connection()
    cursor = connection.cursor(dictionary=True)

    # Get room type ID
    cursor.execute(
        "SELECT room_type_id FROM room_types WHERE type_name = %s",
        (room_type,)
    )
    room_type_data = cursor.fetchone()

    if room_type_data is None:
        cursor.close()
        connection.close()
        return "Invalid room type."

    room_type_id = room_type_data["room_type_id"]

    # Currency ID
    cursor.execute(
        "SELECT currency_id FROM currencies WHERE currency_code = %s",(currency,)
    )
    currency_data = cursor.fetchone()

    if currency_data is None:
        cursor.close()
        connection.close()
        return "Invalid currency."

    currency_id = currency_data["currency_id"]

    # Find availability of rooms
    cursor.execute(
        """SELECT room_id FROM rooms
           WHERE hotel_id = %s
           AND room_type_id = %s
           AND status = 'available'
           LIMIT %s""",
        (hotel_id, room_type_id, rooms)
    )

    available_rooms = cursor.fetchall()

    if len(available_rooms) < rooms:
        cursor.close()
        connection.close()
        return "Not enough available rooms."

    # Calculate price for each room
    price_per_room = total_price / rooms

    # Create one booking for each room
    for room in available_rooms:

        booking_code = "WH" + uuid.uuid4().hex[:10].upper()

        cursor.execute(
            """INSERT INTO bookings
            (booking_code, user_id, room_id, currency_id,
             check_in, check_out, guests, total_price, booking_status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",

            (
                booking_code,
                session["user_id"],
                room["room_id"],
                currency_id,
                check_in,
                check_out,
                guests,
                price_per_room,
                "pending"
            )
        )

        # Update room status
        cursor.execute(
            "UPDATE rooms SET status = 'booked' WHERE room_id = %s",
            (room["room_id"],)
        )
 
    connection.commit()

    cursor.close()
    connection.close()

    return "Booking created successfully."

#User Registration
@app.route("/register", methods = ["GET", "POST"])
def register():

    if request.method == "POST":

        full_name = request.form["name"]
        email = request.form["email"]
        password = request.form["password"]

        #Hash password
        password_hash = generate_password_hash(password)

        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """INSERT INTO users
                (full_name, email, password_hash)
                VALUES (%s, %s, %s)""",
                (full_name, email, password_hash)
            )

            connection.commit()

            return redirect("/login")

        except Exception:
            connection.rollback()
            return "Email already exists or registration failed."

        finally:
            cursor.close()
            connection.close()

    return render_template("register.html")

#User Login
@app.route("/login", methods = ["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form["email"]
        password = request.form["password"]

        connection = get_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            "SELECT * FROM users WHERE email = %s",
            (email,)
        )

        user = cursor.fetchone()

        cursor.close()
        connection.close()

        if user and check_password_hash(
            user["password_hash"], password
        ):

            session["user_id"] = user["user_id"]
            session["full_name"] = user["full_name"]
            session["role"] = user["role"]

            return redirect("/")

        return "Invalid email or passsword. "

    return render_template("login.html")

#User Logout
@app.route("/logout")
def logout():

    session.clear()

    return redirect("/")

    


# Run the application
if __name__=="__main__":
    app.run(debug=True)