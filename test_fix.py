#!/usr/bin/env python3
"""Test that post_fonts context is now available on home page."""
import os
os.environ["SECRET_KEY"] = "test-secret-key-at-least-32-bytes-long!!!!"

import tempfile
import sqlite3
from pathlib import Path
from werkzeug.security import generate_password_hash

# Set up temporary database
temp_dir = tempfile.TemporaryDirectory()
db_path = str(Path(temp_dir.name) / "test.db")
upload_dir = str(Path(temp_dir.name) / "uploads")
Path(upload_dir).mkdir()

os.environ.update({
    "BLOG_DATA_DIR": temp_dir.name,
    "BLOG_DB": db_path,
})

# Import app after setting environment
import app as blog
blog.app.config.update(TESTING=True)
blog.DB_PATH = db_path
blog.UPLOAD_DIR = upload_dir
blog._schema_checked.clear()
blog.migrate_db()

# Create test client
client = blog.app.test_client()

# Add admin user
password_hash = generate_password_hash("test-password")
with sqlite3.connect(db_path) as conn:
    with conn:
        admin_id = conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            ("TestAdmin", password_hash)
        ).lastrowid

# Create a post with formatted text
post_body = "This is [b]bold[/b] text. This has [font=jokerman]Jokerman font[/font]. And [size=24]large text[/size]."

with sqlite3.connect(db_path) as conn:
    with conn:
        post_id = conn.execute(
            "INSERT INTO posts (user_id, title, body) VALUES (?, ?, ?)",
            (admin_id, "Test Post", post_body)
        ).lastrowid

# Log in and get home page
response = client.post('/login', data={'username': 'TestAdmin', 'password': 'test-password'}, follow_redirects=True)
response = client.get('/')
html = response.get_data(as_text=True)

print("=" * 70)
print("POST_FONTS CONTEXT VERIFICATION")
print("=" * 70)
print()

checks = {
    "post-font CSS class in HTML": "post-font-" in html,
    "@font-face in HTML": "@font-face" in html,
    "jokerman font in HTML": "jokerman" in html.lower(),
    "Excerpt with bold tag": "<strong>" in html,
    "Excerpt with size tag": "font-size:" in html,
}

for check_name, result in checks.items():
    status = "YES" if result else "NO"
    print(f"{check_name:40} {status}")

print()
print("=" * 70)

if "post-font-" in html:
    # Find and show a snippet
    start = html.find(".post-font-")
    if start > 0:
        snippet = html[start:start+200]
        print("Font CSS snippet:")
        print(snippet[:200])
        print()

temp_dir.cleanup()
