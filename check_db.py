#!/usr/bin/env python3
import sqlite3

conn = sqlite3.connect('instance/blog.db')
c = conn.cursor()

c.execute("SELECT name FROM sqlite_master WHERE type='table';")
tables = c.fetchall()
print("Tables in database:")
for table in tables:
    print(f"  - {table[0]}")
    
# Check users table
c.execute("SELECT id, username, is_admin FROM users LIMIT 10;")
users = c.fetchall()
print("\nUsers in database:")
for user in users:
    admin_status = " (ADMIN)" if user[2] else ""
    print(f"  - ID {user[0]}: {user[1]}{admin_status}")

# Check posts table
c.execute("SELECT id, user_id, title FROM posts LIMIT 10;")
posts = c.fetchall()
print("\nPosts in database:")
for post in posts:
    print(f"  - ID {post[0]}: '{post[2]}' (by user {post[1]})")

conn.close()
