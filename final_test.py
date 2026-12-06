#!/usr/bin/env python3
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

# Create user with password
password_hash = generate_password_hash("test")
with sqlite3.connect(db_path) as conn:
    with conn:
        user_id = conn.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            ("testuser", password_hash)
        ).lastrowid
        
        # Create a post
        post_id = conn.execute(
            "INSERT INTO posts (user_id, title, body) VALUES (?, ?, ?)",
            (user_id, "Test Post", "[b]This is bold[/b] and [font=jokerman]this is jokerman[/font]")
        ).lastrowid
        
        # Like the post so it shows in home
        conn.execute(
            "INSERT INTO likes (user_id, post_id) VALUES (?, ?)",
            (user_id, post_id)
        )

# Login by posting to /login
response = client.post('/login', data={'username': 'testuser', 'password': 'test'}, follow_redirects=False)
print(f"Login response: {response.status_code}")

# Now get home
response = client.get('/')
html = response.get_data(as_text=True)

print(f"\nHome page check:")
print(f"  Has post-font CSS: {'post-font' in html}")
print(f"  Has @font-face: {'@font-face' in html}")
print(f"  Has jokerman: {'jokerman' in html}")
print(f"  Has <strong> (bold): {'<strong>' in html}")
print(f"  HTML length: {len(html)}")

if 'post-font' not in html:
    print(f"\nDEBUG: Looking for 'post-fonts' context variable...")
    # Check if _post_fonts.html is included
    if '{% include "_post_fonts.html"' in html:
        print("  - Found _post_fonts.html include directive")
    else:
        print("  - _post_fonts.html include directive NOT found")
        
    # Check the head section
    head_start = html.find('<head>')
    head_end = html.find('</head>')
    if head_start >= 0 and head_end >= 0:
        head = html[head_start:head_end+7]
        if '<style>' in head:
            print("  - Found <style> tag in head")
        else:
            print("  - NO <style> tag in head!")

temp_dir.cleanup()
