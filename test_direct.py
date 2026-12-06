#!/usr/bin/env python3
"""Direct test to check home.html rendering with post_fonts."""
import os
os.environ["SECRET_KEY"] = "test-secret-key-at-least-32-bytes-long!!!!"

import tempfile
import sqlite3
from pathlib import Path
from werkzeug.security import generate_password_hash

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
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            ("user", password_hash)
        ).lastrowid
        
        # Create a post
        conn.execute(
            "INSERT INTO posts (user_id, title, body) VALUES (?, ?, ?)",
            (user_id, "Test", "[b]bold[/b] [font=jokerman]jokerman[/font]")
        )

# Try logging in with direct session
with client.session_transaction() as sess:
    sess['user_id'] = 1

# Make request to home
response = client.get('/')
html = response.get_data(as_text=True)

print("Checks:")
print(f"  post-font in HTML: {'post-font' in html}")
print(f"  jokerman in HTML: {'jokerman' in html}")
print(f"  strong tag in HTML: {'<strong>' in html}")
print(f"  HTML length: {len(html)}")

# Show first 1500 chars of body content
if '<body>' in html:
    start = html.find('<body>')
    end = html.find('<main>') + 500
    print("\nHTML snippet:")
    print(html[start:end])

temp_dir.cleanup(ignore_errors=True)
