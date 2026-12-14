from flask import Flask, render_template, request, redirect, url_for
from db import get_connection


# Flask Application
app=Flask(__name__)

# Homepage route
@app.route('/')
def home():

    connection = get_connection()

    cursor = connection.cursor(dictionary=True)

    cursor.execute("SELECT * FROM hotels")

    hotels = cursor.fetchall()

    cursor.close()
    connection.close()

    return render_template("index.html", hotels=hotels)

# Run the application
if __name__=="__main__":
    app.run(debug=True)