import mysql.connector

def get_connection():
    connection = mysql.connector.connect(
        host="localhost",
        user="root",
        password="mysqlroot",
        database="world_hotels"
    )

    return connection