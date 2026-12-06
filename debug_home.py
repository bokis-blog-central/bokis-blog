#!/usr/bin/env python3
import os
os.environ["SECRET_KEY"] = "test-secret-key-at-least-32-bytes-long!!!!"

import tempfile
import sqlite3
from pathlib import Path
from werkzeug.security import generate_password_hash
from datetime import datetime

temp_dir = tempfile.TemporaryDirectory()
db_path = str(Path(temp_dir.name) / "test.db")
upload_dir = str(Path(temp_dir.name) / "uploads")
Path(upload_dir).mkdir()

os.environ.update({
    "BLOG_DATA_DIR": temp_dir.name,
    "BLOG_DB": db_path,
})

import app as blog
blog.app.config.update(TESTING=True)
blog.DB_PATH = db_path
blog.UPLOAD_DIR = upload_dir
blog._schema_checked.clear()
blog.migrate_db()

client = blog.app.test_client()

# Create user
password_hash = generate_password_hash("test")
with sqlite3.connect(db_path) as conn:
    with conn:
        user_id = conn.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            ("user", password_hash)
        ).lastrowid
        
        post_id = conn.execute(
            "INSERT INTO posts (user_id, title, body) VALUES (?, ?, ?)",
            (user_id, "Test", "[b]bold[/b] [font=jokerman]jokerman[/font]")
        ).lastrowid
        
        # Like the post
        conn.execute(
            "INSERT INTO likes (user_id, post_id) VALUES (?, ?)",
            (user_id, post_id)
        )

# Set session
with client.session_transaction() as sess:
    sess['user_id'] = 1

# Get home
response = client.get('/')
html = response.get_data(as_text=True)

# Save to file for inspection
with open('C:\\Users\\serma\\Desktop\\bokiblog\\debug_home.html', 'w') as f:
    f.write(html)

print(f"HTML saved. Length: {len(html)}")
print(f"Has post-font: {'post-font' in html}")
print(f"Has jokerman: {'jokerman' in html}")
print(f"Has strong: {'<strong>' in html}")
print(f"Has longest_post: {'longest_post' in html}")
print(f"Has longest-title: {'longest-title' in html}")

temp_dir.cleanup()
