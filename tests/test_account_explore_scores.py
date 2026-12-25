import importlib
import io
import json
import os
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from werkzeug.security import generate_password_hash


class AccountExploreScoresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.import_dir = tempfile.TemporaryDirectory()
        with patch.dict(os.environ, {
            "BLOG_DATA_DIR": cls.import_dir.name,
            "BLOG_DB": str(Path(cls.import_dir.name) / "import.db"),
            "SECRET_KEY": "test-secret-key-" * 3,
            "SIGNUP_PASSWORD": "test-signup-password",
        }):
            cls.blog = importlib.import_module("app")
        cls.blog.app.config.update(TESTING=True)
        cls.password_hash = generate_password_hash("test-password")

    @classmethod
    def tearDownClass(cls):
        cls.import_dir.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.blog.DB_PATH = str(Path(self.temp.name) / "test.db")
        self.blog.UPLOAD_DIR = str(Path(self.temp.name) / "uploads")
        Path(self.blog.UPLOAD_DIR).mkdir()
        self.blog._schema_checked.clear()
        with patch.dict(os.environ, {"SIGNUP_PASSWORD": "test-signup-password"}):
            self.blog.migrate_db()
        self.client = self.blog.app.test_client()
        self.admin_id = self.add_user("Admin", admin=1)
        self.login(self.client, self.admin_id)

    def execute(self, query, params=()):
        with closing(sqlite3.connect(self.blog.DB_PATH)) as conn:
            with conn:
                return conn.execute(query, params).fetchall()

    def add_user(self, username, admin=0, word=0, connections=0, avatar=None):
        with closing(sqlite3.connect(self.blog.DB_PATH)) as conn:
            with conn:
                cursor = conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin, "
                    "bokword_victories, boknections_victories, avatar) VALUES (?, ?, ?, ?, ?, ?)",
                    (username, self.password_hash, admin, word, connections, avatar))
                return cursor.lastrowid

    def login(self, client, user_id):
        with self.blog.app.app_context():
            user = self.blog.db().execute(
                "SELECT id, password_hash, session_nonce FROM users WHERE id = ?", (user_id,)).fetchone()
            binding = self.blog.user_auth_binding(user)
        with client.session_transaction() as session:
            session["user_id"] = user_id
            session["auth_binding"] = binding
            session["csrf"] = "test-csrf"

    def post(self, client, path, **data):
        return client.post(path, data={"csrf_token": "test-csrf", **data})

    def test_calendar_access_grants_revocation_and_entry_ownership(self):
        author = self.add_user("CalendarAuthor")
        other = self.add_user("CalendarOther")
        author_client = self.blog.app.test_client()
        other_client = self.blog.app.test_client()
        self.login(author_client, author)
        self.login(other_client, other)
        self.assertNotIn('aria-label="Boki&#39;s calendar"', author_client.get("/games").get_data(as_text=True))
        self.assertEqual(author_client.get("/calendar").status_code, 403)
        self.assertEqual(author_client.get("/calendar/day/2026-12-25").status_code, 403)
        self.assertEqual(self.post(author_client, "/u/CalendarAuthor/calendar-access").status_code, 403)
        self.assertIn("Grant calendar access", self.client.get("/u/CalendarAuthor").get_data(as_text=True))
        self.assertNotIn("Grant calendar access", other_client.get("/u/CalendarAuthor").get_data(as_text=True))
        self.post(self.client, "/u/CalendarAuthor/calendar-access")
        self.post(self.client, "/u/CalendarOther/calendar-access")
        self.assertIn("Remove calendar access", self.client.get("/u/CalendarAuthor").get_data(as_text=True))
        self.assertIn('href="/calendar"', author_client.get("/games").get_data(as_text=True))
        day_url = "/calendar/day/2026-12-25"
        self.assertEqual(self.post(author_client, day_url + "/new", title="First",
                                   body="[b]Secret body[/b] <script>").status_code, 302)
        self.post(other_client, day_url + "/new", title="Second", body="Other body")
        month = author_client.get("/calendar?month=2026-12").get_data(as_text=True)
        self.assertIn("First", month)
        self.assertIn("Second", month)
        self.assertNotIn("Secret body", month)
        page = author_client.get(day_url).get_data(as_text=True)
        self.assertIn("<strong>Secret body</strong> &lt;script&gt;", page)
        self.assertIn("Other body", page)
        self.assertEqual(other_client.get("/calendar/entry/1/edit").status_code, 403)
        self.assertEqual(self.post(other_client, "/calendar/entry/1/edit", title="No", body="No").status_code, 403)
        self.assertEqual(self.post(other_client, "/calendar/entry/1/delete").status_code, 403)
        self.assertEqual(self.post(author_client, "/calendar/entry/1/edit", title="Mine",
                                   body="My edit").status_code, 302)
        self.assertIn("My edit", other_client.get(day_url).get_data(as_text=True))
        self.assertEqual(self.post(self.client, "/calendar/entry/1/edit", title="Revised",
                                   body="[i]Updated[/i]").status_code, 302)
        self.assertIn("<em>Updated</em>", author_client.get(day_url).get_data(as_text=True))
        self.post(self.client, "/u/CalendarAuthor/calendar-access")
        self.assertEqual(author_client.get("/calendar").status_code, 403)
        self.assertEqual(self.post(author_client, "/calendar/entry/1/delete").status_code, 403)
        self.assertIn("Revised", other_client.get(day_url).get_data(as_text=True))
        self.assertEqual(self.post(self.client, "/calendar/entry/1/delete").status_code, 302)
        self.assertNotIn("Revised", other_client.get(day_url).get_data(as_text=True))
        self.assertIn("Second", other_client.get(day_url).get_data(as_text=True))

    def test_calendar_dates_and_entry_validation(self):
        self.assertEqual(self.client.get("/calendar?month=2026-13").status_code, 400)
        self.assertEqual(self.client.get("/calendar?month=not-a-date").status_code, 400)
        self.assertEqual(self.client.get("/calendar/day/2026-02-29").status_code, 404)
        self.assertEqual(self.post(self.client, "/calendar/day/2026-02-29/new",
                                   title="Bad", body="Bad").status_code, 404)
        page = self.client.get("/calendar?month=2028-02").get_data(as_text=True)
        self.assertIn("2028-02-29", page)
        self.assertIn("month=2028-01", page)
        self.assertIn("month=2028-03", page)
        response = self.post(self.client, "/calendar/day/2028-02-29/new",
                             title=" ", body="Body retained")
        self.assertIn("Enter a title", response.get_data(as_text=True))
        self.assertIn("Body retained", response.get_data(as_text=True))
        self.assertEqual(self.execute("SELECT COUNT(*) FROM calendar_entries"), [(0,)])
        self.post(self.client, "/calendar/day/2028-02-29/new", title="T" * 121, body="Body")
        self.post(self.client, "/calendar/day/2028-02-29/new", title="Title", body="X" * 20001)
        self.assertEqual(self.execute("SELECT COUNT(*) FROM calendar_entries"), [(0,)])
        guest = self.blog.app.test_client()
        self.assertEqual(guest.get("/calendar").status_code, 302)

    def test_calendar_today_entries_remain_visible_while_browsing_other_months(self):
        self.post(self.client, "/calendar/day/2026-12-25/new", title="Today one", body="Hidden one")
        self.post(self.client, "/calendar/day/2026-12-25/new", title="Today two", body="Hidden two")
        self.post(self.client, "/calendar/day/2027-01-03/new", title="January event", body="Hidden three")
        with patch.object(self.blog, "datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 12, 25, 12, 0)
            page = self.client.get("/calendar?month=2027-01").get_data(as_text=True)
            section = page.split('<section class="calendar-today"', 1)[1].split("</section>", 1)[0]
            self.assertIn("Today one", section)
            self.assertIn("Today two", section)
            self.assertNotIn("January event", section)
            self.assertIn("/calendar/day/2026-12-25#entry-1", section)
            self.assertIn("January event", page)
            self.assertNotIn("Hidden one", page)
            self.assertNotIn('class="is-today"', page)
            current = self.client.get("/calendar?month=2026-12").get_data(as_text=True)
            self.assertEqual(current.count('class="is-today"'), 1)
            self.assertRegex(current, r'<td class="is-today">\s*<a[^>]*aria-current="date"[^>]*aria-label="2026-12-25, 2 events"')
            self.assertIn("Hidden one", self.client.get("/calendar/day/2026-12-25").get_data(as_text=True))
            clock.now.return_value = datetime(2026, 12, 26, 12, 0)
            empty = self.client.get("/calendar?month=2027-01").get_data(as_text=True)
            self.assertIn("No events today.", empty)

    def test_calendar_entries_survive_author_account_deletion(self):
        author = self.add_user("CalendarAuthor")
        author_client = self.blog.app.test_client()
        self.login(author_client, author)
        self.post(self.client, "/u/CalendarAuthor/calendar-access")
        self.post(author_client, "/calendar/day/2028-02-29/new", title="Event", body="Details")
        self.blog.migrate_db()
        self.assertEqual(self.post(author_client, "/settings/delete",
                                   current_password="test-password").status_code, 302)
        self.assertFalse(self.execute("SELECT user_id FROM calendar_access WHERE user_id = ?", (author,)))
        page = self.client.get("/calendar/day/2028-02-29").get_data(as_text=True)
        self.assertIn("Details", page)
        self.assertIn("Originally by CalendarAuthor", page)

    def test_scores_show_each_enabled_leaderboard_and_keep_rankings_separate(self):
        self.add_user("Zero")
        self.add_user("WordWinner", word=2)
        self.add_user("ConnectionWinner", connections=1)
        self.add_user("HiddenAdmin", admin=1, word=9, connections=9)
        self.post(self.client, "/admin/boknections/toggle", enabled="1")
        page = self.client.get("/scores?game=boknections").get_data(as_text=True)
        word = re.search(r'<section class="score-board" aria-labelledby="score-bokword">(.*?)</section>', page, re.S)
        connections = re.search(
            r'<section class="score-board is-selected" aria-labelledby="score-boknections">(.*?)</section>',
            page, re.S)
        self.assertIsNotNone(word)
        self.assertIsNotNone(connections)
        self.assertIn("WordWinner", word.group(1))
        self.assertIn("2 wins", word.group(1))
        self.assertNotIn("ConnectionWinner", word.group(1))
        self.assertIn("ConnectionWinner", connections.group(1))
        self.assertIn("1 win", connections.group(1))
        self.assertNotIn("WordWinner", connections.group(1))
        self.assertNotIn("Zero", page)
        self.assertNotIn("HiddenAdmin", page)
        self.assertNotIn('id="score-bokopsaraki"', page)

    def test_leaderboards_stop_at_rank_100_with_ties(self):
        with closing(sqlite3.connect(self.blog.DB_PATH)) as conn:
            with conn:
                conn.executemany(
                    "INSERT INTO users (username, password_hash, bokword_victories, "
                    "boknections_victories, bokopsaraki_victories) VALUES (?, ?, 1, 1, 1)",
                    [(f"Player{i:03}", self.password_hash) for i in range(102)])
        self.post(self.client, "/admin/boknections/toggle", enabled="1")
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="1")
        page = self.client.get("/scores").get_data(as_text=True)
        for game in ("bokword", "boknections", "bokopsaraki"):
            board = re.search(rf'<section class="score-board[^"]*" aria-labelledby="score-{game}">(.*?)</section>',
                              page, re.S)
            self.assertIsNotNone(board)
            self.assertEqual(board.group(1).count("<li>"), 100)
            self.assertIn("Player099", board.group(1))
            self.assertNotIn("Player100", board.group(1))
            self.assertIn('<strong class="score-rank">100</strong>', board.group(1))
            self.assertIn("1 win", board.group(1))

    def test_score_tabs_follow_game_toggles_without_changing_scores(self):
        self.add_user("Winner", connections=2)
        page = self.client.get("/scores").get_data(as_text=True)
        self.assertIn('href="/scores?game=bokword"', page)
        self.assertNotIn('href="/scores?game=boknections"', page)
        self.assertNotIn('href="/scores?game=bokopsaraki"', page)
        self.post(self.client, "/admin/boknections/toggle", enabled="1")
        page = self.client.get("/scores?game=boknections").get_data(as_text=True)
        self.assertIn('href="/scores?game=boknections" aria-current="page"', page)
        self.assertNotIn('href="/scores?game=bokopsaraki"', page)
        self.assertIn("Winner", page)
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="1")
        page = self.client.get("/scores?game=bokopsaraki").get_data(as_text=True)
        self.assertIn('href="/scores?game=boknections"', page)
        self.assertIn('href="/scores?game=bokopsaraki" aria-current="page"', page)
        self.post(self.client, "/admin/boknections/toggle", enabled="0")
        page = self.client.get("/scores").get_data(as_text=True)
        self.assertNotIn('href="/scores?game=boknections"', page)
        self.assertIn('href="/scores?game=bokopsaraki"', page)
        self.assertIn("Winner", self.client.get("/scores?game=boknections").get_data(as_text=True))
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="0")
        page = self.client.get("/scores").get_data(as_text=True)
        self.assertNotIn('href="/scores?game=boknections"', page)
        self.assertNotIn('href="/scores?game=bokopsaraki"', page)

    def test_games_navigation_precedes_page_content(self):
        for path, heading in (("/games", "Games"), ("/scores", "Scores")):
            page = self.client.get(path).get_data(as_text=True)
            self.assertLess(page.index('aria-label="Games"'), page.index(f'<h1 class="page-title">{heading}</h1>'))

    def test_header_logout_is_separate_from_navigation_for_logged_in_users(self):
        guest_id = self.add_user("GameGuest")
        self.execute("INSERT INTO settings (key, value) VALUES ('guest_author_bokword', ?)",
                     (str(guest_id),))
        client = self.blog.app.test_client()
        self.login(client, guest_id)
        header = client.get("/").get_data(as_text=True).split("</header>", 1)[0]
        self.assertEqual(header.count('action="/logout"'), 1)
        self.assertLess(header.index('action="/logout"'), header.index('<nav class="site-nav"'))
        self.assertIn('name="csrf_token" value="test-csrf"', header)
        self.assertIn('href="/guest"', header)
        self.assertIn('href="/u/GameGuest" title="GameGuest"', header)
        self.assertNotIn('action="/logout"', self.blog.app.test_client().get("/").get_data(as_text=True))
        self.assertEqual(self.post(client, "/logout").status_code, 302)
        self.assertNotIn('action="/logout"', client.get("/").get_data(as_text=True))

    def test_guest_bokword_hint_post_preserves_progress_and_is_archived(self):
        guest = self.add_user("WordAuthor")
        self.execute("INSERT INTO settings (key, value) VALUES ('guest_author_bokword', ?)", (str(guest),))
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Word hint', 'Hint text')", (guest,))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Word hint'")[0][0]
        client = self.blog.app.test_client()
        self.login(client, guest)
        grid = "\n".join(["AB" + "#" * 13, "#" * 15, "CD" + "#" * 13] + ["#" * 15] * 12)
        clues = {"A-0-0": "First", "A-2-0": "Second"}
        form = dict(grid=grid, clues=json.dumps(clues))
        self.post(client, "/admin/crossword", **form)
        page = self.client.get("/games").get_data(as_text=True)
        self.assertNotIn(f'href="/post/{post_id}">Hint</a>', page)
        self.assertNotIn("Show alternate hints", page)
        self.post(self.client, "/crossword/progress", version="1", answers='{"0":"A"}')
        form["post_id"] = str(post_id)
        form["clues"] = json.dumps({"A-0-0": "Corrected", "A-2-0": "Second"})
        form["grid"] = grid.replace("AB", "AC")
        self.post(client, "/admin/crossword", **form)
        self.assertEqual(self.execute("SELECT version FROM crossword_state"), [(1,)])
        self.assertEqual(json.loads(self.execute("SELECT answers FROM crossword_progress WHERE user_id = ?",
                                                 (self.admin_id,))[0][0]), {"0": "A"})
        self.assertIn("Word hint (by WordAuthor)", client.get("/guest").get_data(as_text=True))
        self.assertIn(f'href="/post/{post_id}">Hint</a>', self.client.get("/games").get_data(as_text=True))
        self.post(self.client, "/admin/crossword/archive")
        page = self.client.get("/bokword-archive/1").get_data(as_text=True)
        self.assertIn(f'href="/post/{post_id}">Hint</a>', page)
        self.assertIn("Related post:", page)
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Revised hint', 'Hint')", (guest,))
        revised_id = self.execute("SELECT id FROM posts WHERE title = 'Revised hint'")[0][0]
        self.post(client, "/admin/crossword", **{**form, "post_id": str(revised_id)})
        self.post(self.client, "/admin/crossword/archive")
        self.assertEqual(self.execute("SELECT post_id FROM bokword_archive"), [(revised_id,)])
        self.assertEqual(json.loads(self.execute("SELECT state FROM archive_progress WHERE game = 'bokword'")[0][0])
                         ["answers"], {"0": "A"})
        form["post_id"] = "999999"
        self.post(client, "/admin/crossword", **form)
        self.assertEqual(self.execute("SELECT post_id FROM crossword_state"), [(revised_id,)])
        self.post(client, "/admin/crossword/reset")
        self.assertEqual(self.execute("SELECT post_id FROM crossword_state"), [(None,)])

    def test_guest_boknections_hint_post_and_edits_keep_progress(self):
        guest = self.add_user("ConnectionsAuthor")
        self.execute("INSERT INTO settings (key, value) VALUES ('guest_author_boknections', ?)", (str(guest),))
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Connections hint', 'Hint')", (guest,))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Connections hint'")[0][0]
        client = self.blog.app.test_client()
        self.login(client, guest)
        form = {f"cat{i}_{field}": value for i in range(1, 5)
                for field, value in [("title", f"Category {i}"),
                                     *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)]]}
        form.update(wild="wildcard")
        self.post(client, "/admin/boknections", **form)
        self.post(client, "/admin/boknections/toggle", enabled="1")
        self.assertEqual(client.get("/admin/search/posts?q=Connections").status_code, 200)
        page = self.client.get("/games").get_data(as_text=True)
        self.assertNotIn(f'href="/post/{post_id}">Hint</a>', page)
        placement = {"groups": [["word11", "word12", None]], "wild": "wildcard"}
        self.execute("INSERT INTO boknections_progress (user_id, puzzle_version, attempts_used, placement) "
                     "VALUES (?, 1, 3, ?)", (self.admin_id, json.dumps(placement)))
        self.post(self.client, "/admin/boknections/archive")
        form["post_id"] = str(post_id)
        form["cat1_word1"] = "corrected"
        form["cat1_title"] = "Corrected category"
        form["wild"] = "new wildcard"
        self.post(client, "/admin/boknections", **form)
        self.assertEqual(self.execute("SELECT version FROM boknections_state"), [(1,)])
        self.assertEqual(self.execute("SELECT attempts_used FROM boknections_progress"), [(3,)])
        self.assertIn("Connections hint (by ConnectionsAuthor)", client.get("/guest").get_data(as_text=True))
        self.assertIn(f'href="/post/{post_id}">Hint</a>', self.client.get("/games").get_data(as_text=True))
        expected = {"groups": [["corrected", "word12", None]], "wild": "new wildcard"}
        self.assertEqual(json.loads(self.execute("SELECT placement FROM boknections_progress")[0][0]), expected)
        state = json.loads(self.execute("SELECT state FROM archive_progress WHERE game = 'boknections'")[0][0])
        self.assertEqual(state["placement"], expected)
        self.assertEqual(state["attempts_used"], 3)
        page = self.client.get("/boknections-archive/1").get_data(as_text=True)
        self.assertIn(f'href="/post/{post_id}">Hint</a>', page)
        self.assertIn("Related post:", page)
        self.assertEqual(self.execute("SELECT post_id FROM boknections_archive"), [(post_id,)])
        self.post(client, "/admin/boknections", **{**form, "post_id": "999999"})
        self.assertEqual(self.execute("SELECT post_id FROM boknections_state"), [(post_id,)])
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Next hint', 'Hint')", (guest,))
        next_id = self.execute("SELECT id FROM posts WHERE title = 'Next hint'")[0][0]
        self.post(client, "/admin/boknections", **{**form, "post_id": str(next_id), "action": "publish"})
        self.assertEqual(self.execute("SELECT version, post_id FROM boknections_state"), [(2, next_id)])
        self.assertEqual(self.execute("SELECT post_id FROM boknections_archive"), [(post_id,)])
        self.assertFalse(self.execute("SELECT * FROM boknections_progress"))
        self.assertEqual(json.loads(self.execute("SELECT state FROM archive_progress WHERE game = 'boknections'")[0][0])
                         ["placement"], expected)

    def test_changing_only_live_hint_posts_keeps_puzzle_and_progress(self):
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Hint one', 'One')", (self.admin_id,))
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Hint two', 'Two')", (self.admin_id,))
        post_ids = [row[0] for row in self.execute("SELECT id FROM posts ORDER BY id")]
        grid = "\n".join(["AB" + "#" * 13] + ["#" * 15] * 14)
        crossword = {"grid": grid, "clues": '{"A-0-0":"Clue"}'}
        boknections = {f"cat{i}_{field}": value for i in range(1, 5)
                       for field, value in [("title", f"Category {i}"),
                                            *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)]]}
        boknections["wild"] = "wildcard"
        self.post(self.client, "/admin/crossword", **crossword)
        self.post(self.client, "/admin/boknections", **boknections)
        self.post(self.client, "/crossword/progress", version="1", answers='{"0":"A"}')
        placement = {"groups": [["word11", None, None]], "wild": None}
        self.execute("INSERT INTO boknections_progress (user_id, puzzle_version, attempts_used, locked, placement) "
                     "VALUES (?, 1, 3, '[1]', ?)", (self.admin_id, json.dumps(placement)))
        self.post(self.client, "/admin/boknections/archive")
        original_word = self.execute("SELECT solution, clues, version FROM crossword_state")
        original_connections = self.execute("SELECT puzzle, version FROM boknections_state")
        original_progress = self.execute("SELECT answers FROM crossword_progress")
        original_connections_progress = self.execute(
            "SELECT attempts_used, locked, placement FROM boknections_progress")
        archive_progress = self.execute("SELECT state, won FROM archive_progress WHERE game = 'boknections'")

        for selected in (str(post_ids[0]), str(post_ids[1]), ""):
            self.post(self.client, "/admin/crossword", **{**crossword, "post_id": selected})
            self.post(self.client, "/admin/boknections", **{**boknections, "post_id": selected})
            expected = int(selected) if selected else None
            self.assertEqual(self.execute("SELECT post_id FROM crossword_state"), [(expected,)])
            self.assertEqual(self.execute("SELECT post_id FROM boknections_state"), [(expected,)])
            self.assertEqual(self.execute("SELECT post_id FROM boknections_archive"), [(expected,)])
            self.assertEqual(self.execute("SELECT solution, clues, version FROM crossword_state"), original_word)
            self.assertEqual(self.execute("SELECT puzzle, version FROM boknections_state"), original_connections)
            self.assertEqual(self.execute("SELECT answers FROM crossword_progress"), original_progress)
            self.assertEqual(self.execute("SELECT attempts_used, locked, placement FROM boknections_progress"),
                             original_connections_progress)
            self.assertEqual(self.execute("SELECT state, won FROM archive_progress WHERE game = 'boknections'"),
                             archive_progress)

    def test_game_hint_controls_are_next_to_check_buttons(self):
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Hint post', 'Hint')", (self.admin_id,))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Hint post'")[0][0]
        grid = "\n".join(["AB" + "#" * 13] + ["#" * 15] * 14)
        self.post(self.client, "/admin/crossword", grid=grid, clues='{"A-0-0":"Clue"}', post_id=str(post_id))
        connections = {f"cat{i}_{field}": value for i in range(1, 5)
                       for field, value in [("title", f"Category {i}"),
                                            *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)]]}
        self.post(self.client, "/admin/boknections", **{**connections, "wild": "wildcard", "post_id": str(post_id)})
        self.post(self.client, "/admin/boknections/toggle", enabled="1")
        self.post(self.client, "/admin/bokopsaraki", answer="Answer", hint="Primary", alternate_hint="Alternate")
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="1")
        self.post(self.client, "/admin/hidden-bok/hint")
        self.post(self.client, "/admin/crossword/archive")
        self.post(self.client, "/admin/boknections/archive")
        page = self.client.get("/games").get_data(as_text=True)
        hint_link = rf'<a class="button secondary" href="/post/{post_id}">Hint</a>'
        self.assertRegex(page, rf'Check answers</button>\s*{hint_link}')
        self.assertRegex(page, rf'data-bokn-check disabled>Check</button>\s*{hint_link}')
        self.assertRegex(page, r'form="hidden-bok-answer-form" data-hidden-check>Check answer</button>\s*'
                               r'<form[^>]*data-hidden-hint-form>')
        self.assertRegex(self.client.get("/bokword-archive/1").get_data(as_text=True),
                         rf'Check answers</button>\s*{hint_link}')
        self.assertRegex(self.client.get("/boknections-archive/1").get_data(as_text=True),
                         rf'data-bokn-check disabled>Check</button>\s*{hint_link}')

        self.execute("INSERT INTO crossword_completions (user_id, puzzle_version) VALUES (?, 1)", (self.admin_id,))
        self.execute("INSERT INTO boknections_progress (user_id, puzzle_version, solved) VALUES (?, 1, 1)",
                     (self.admin_id,))
        self.execute("INSERT INTO hidden_bok_progress (user_id, puzzle_version, solved) VALUES (?, 1, 1)",
                     (self.admin_id,))
        solved_page = self.client.get("/games").get_data(as_text=True)
        self.assertEqual(len(re.findall(hint_link, solved_page)), 2)
        self.assertIn("data-hidden-hint-form", solved_page)
        for game in ("bokword", "boknections"):
            self.execute("INSERT INTO archive_progress (user_id, game, entry_id, state, won) "
                         "VALUES (?, ?, 1, ?, 1)", (self.admin_id, game, '{"solved": true}'))
            self.assertRegex(self.client.get(f"/{game}-archive/1").get_data(as_text=True), hint_link)

    def test_manual_boknections_archive_hint_and_corrections_preserve_attempt(self):
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Archive hint', 'Hint')", (self.admin_id,))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Archive hint'")[0][0]
        form = {f"cat{i}_{field}": value for i in range(1, 5)
                for field, value in [("title", f"Category {i}"),
                                     *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)]]}
        form.update(wild="wildcard", post_id=str(post_id))
        self.post(self.client, "/admin/archive/boknections/add", **form)
        placement = {"groups": [["word11", None, None]], "wild": "wildcard"}
        state = {"attempts_used": 4, "locked": [1], "wild_found": False,
                 "solved": False, "placement": placement}
        self.execute("INSERT INTO archive_progress (user_id, game, entry_id, state, won) "
                     "VALUES (?, 'boknections', 1, ?, 1)", (self.admin_id, json.dumps(state)))
        form.update(cat1_word1="fixed", wild="fixed wild", cleared_date="2024-01-01")
        self.post(self.client, "/admin/archive/boknections/1/update", **form)
        saved, won = self.execute("SELECT state, won FROM archive_progress")[0]
        saved = json.loads(saved)
        self.assertEqual(saved["placement"], {"groups": [["fixed", None, None]], "wild": "fixed wild"})
        self.assertEqual(saved["attempts_used"], 4)
        self.assertEqual(saved["locked"], [1])
        self.assertEqual(won, 1)
        page = self.client.get("/boknections-archive/1").get_data(as_text=True)
        self.assertIn(f'href="/post/{post_id}">Hint</a>', page)
        self.post(self.client, f"/post/{post_id}/delete")
        self.assertEqual(self.execute("SELECT post_id FROM boknections_archive"), [(None,)])
        self.assertNotIn(f'href="/post/{post_id}">Hint</a>',
                         self.client.get("/boknections-archive/1").get_data(as_text=True))

    def test_game_hint_post_columns_are_added_for_existing_databases(self):
        for table in ("crossword_state", "boknections_state", "boknections_archive"):
            self.execute(f"ALTER TABLE {table} DROP COLUMN post_id")
        self.blog.migrate_db()
        for table in ("crossword_state", "boknections_state", "boknections_archive"):
            self.assertIn("post_id", [row[1] for row in self.execute(f"PRAGMA table_info({table})")])

    def test_snake_clue_keeps_connection_marker(self):
        grid = "\n".join(["AB" + "#" * 13, "C" + "#" * 14] + ["#" * 15] * 13)
        clues = {"A-0-0": "Primary ~!connD1", "D-0-0": ""}
        self.post(self.client, "/admin/crossword", grid=grid, clues=json.dumps(clues),
                  alternate_clues=json.dumps({"A-0-0": "Alternate"}))
        page = self.client.get("/games").get_data(as_text=True)
        self.assertIn("Primary", page)
        self.assertNotIn("Show alternate hints", page)
        self.assertIn('data-next="D-0-0"', page)

    def test_existing_crosswords_gain_empty_alternate_clues_on_migration(self):
        self.execute("INSERT INTO crossword_state (id, solution, clues) VALUES (1, ?, ?)",
                     ("AB" + "#" * 223, '{"A-0-0":"Old clue"}'))
        self.execute("INSERT INTO bokword_archive (solution, clues) VALUES (?, ?)",
                     ("AB" + "#" * 223, '{"A-0-0":"Old clue"}'))
        self.execute("ALTER TABLE crossword_state DROP COLUMN alternate_clues")
        self.execute("ALTER TABLE bokword_archive DROP COLUMN alternate_clues")
        self.blog.migrate_db()
        self.assertIn("Old clue", self.client.get("/games").get_data(as_text=True))
        page = self.client.get("/bokword-archive/1").get_data(as_text=True)
        self.assertIn("Old clue", page)
        self.assertNotIn("Show alternate hints", page)

    def test_replacing_boknections_archives_old_puzzle_and_victors(self):
        winner = self.add_user("Winner", connections=3)
        player = self.add_user("Player")
        form = {
            f"cat{i}_{field}": value
            for i in range(1, 5)
            for field, value in [
                ("title", f"Category {i}"),
                *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)],
            ]
        }
        form["wild"] = "wildcard"
        self.assertEqual(self.post(self.client, "/admin/boknections", **form).status_code, 302)
        original = json.loads(self.execute("SELECT puzzle FROM boknections_state")[0][0])
        self.execute("INSERT INTO boknections_progress (user_id, puzzle_version, solved) VALUES (?, 1, 1)",
                     (winner,))
        self.execute("INSERT INTO boknections_progress (user_id, puzzle_version, solved) VALUES (?, 1, 0)",
                     (player,))
        form["wild"] = "newwildcard"
        self.assertEqual(self.post(self.client, "/admin/boknections", **{**form, "action": "publish"}).status_code, 302)
        puzzle, version = self.execute("SELECT puzzle, version FROM boknections_state")[0]
        self.assertEqual(json.loads(puzzle)["wild"], "newwildcard")
        self.assertEqual(version, 2)
        archived, victors = self.execute("SELECT puzzle, victors FROM boknections_archive")[0]
        self.assertEqual(json.loads(archived), original)
        self.assertEqual(json.loads(victors), ["Winner"])
        self.assertFalse(self.execute("SELECT * FROM boknections_progress"))
        self.assertEqual(self.execute("SELECT boknections_victories FROM users WHERE id = ?", (winner,)), [(3,)])
        self.assertEqual(self.post(self.client, "/admin/boknections", **form).status_code, 302)
        self.assertEqual(self.execute("SELECT COUNT(*) FROM boknections_archive"), [(1,)])
        self.assertEqual(self.execute("SELECT version FROM boknections_state"), [(2,)])

    def test_archiving_bokword_copies_attempts_and_completions(self):
        player = self.add_user("Player")
        solver = self.add_user("Solver")
        later = self.add_user("Later")
        first = self.blog.app.test_client()
        second = self.blog.app.test_client()
        self.login(first, player)
        self.login(second, solver)
        grid = "\n".join(["ABC" + "#" * 12] + ["#" * 15] * 14)
        self.post(self.client, "/admin/crossword", grid=grid, clues='{"A-0-0":"Clue"}')
        self.post(first, "/crossword/progress", version="1", answers='{"0":"A","2":"C"}')
        self.post(second, "/crossword/solve", version="1", guess="ABC" + "#" * 222)
        self.post(self.client, "/admin/crossword/archive")
        page = first.get("/bokword-archive/1").get_data(as_text=True)
        self.assertIn('"0": "A"', page)
        self.assertIn('"2": "C"', page)
        solved_page = second.get("/bokword-archive/1").get_data(as_text=True)
        self.assertIn("Archive victory earned", solved_page)
        self.assertIn("Solved!", solved_page)
        self.post(first, "/archive/bokword/1/progress", answers='{"1":"B"}')
        self.execute("INSERT INTO crossword_progress (user_id, puzzle_version, answers) VALUES (?, 1, ?)",
                     (later, '{"0":"Z"}'))
        self.post(self.client, "/admin/crossword/archive")
        rows = self.execute("SELECT user_id, state, won FROM archive_progress WHERE game = 'bokword'")
        states = {user_id: (json.loads(state), won) for user_id, state, won in rows}
        self.assertEqual(states[player], ({"answers": {"1": "B"}}, 0))
        self.assertEqual(states[later], ({"answers": {"0": "Z"}}, 0))
        self.assertEqual(states[solver][1], 1)
        self.post(self.client, "/admin/crossword/reset")
        self.assertIn('"1": "B"', first.get("/bokword-archive/1").get_data(as_text=True))

    def test_archiving_boknections_copies_saved_placements_and_attempts(self):
        player = self.add_user("Player")
        solver = self.add_user("Solver")
        first = self.blog.app.test_client()
        second = self.blog.app.test_client()
        self.login(first, player)
        self.login(second, solver)
        form = {
            f"cat{i}_{field}": value
            for i in range(1, 5)
            for field, value in [("title", f"Category {i}"),
                                 *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)]]
        }
        form["wild"] = "wildcard"
        self.post(self.client, "/admin/boknections", **form)
        self.post(self.client, "/admin/boknections/toggle", enabled="1")
        placement = {"groups": [["word11", "word12", "word13"], ["word21", None, None]],
                     "wild": "wildcard"}
        self.assertEqual(self.post(first, "/boknections/progress", version="1",
                                   state=json.dumps(placement)).status_code, 200)
        result = self.post(first, "/boknections/check", placement=json.dumps(
            {"groups": [placement["groups"][0]], "wild": "wildcard"}))
        self.assertEqual(result.json["attempts_left"], 9)
        self.assertIn('"word21"', first.get("/games").get_data(as_text=True))
        solve = {"groups": [[f"word{i}{j}" for j in range(1, 4)] for i in range(1, 5)],
                 "wild": "wildcard"}
        self.assertTrue(self.post(second, "/boknections/check", placement=json.dumps(solve)).json["solved"])
        self.post(self.client, "/admin/boknections/archive")
        page = first.get("/boknections-archive/1").get_data(as_text=True)
        self.assertIn("Attempts left: 9 of 10.", page)
        self.assertIn("Category 1", page)
        self.assertIn('"word21"', page)
        self.assertIn("Archive victory earned", second.get("/boknections-archive/1").get_data(as_text=True))
        self.post(first, "/archive/boknections/1/reset")
        form["wild"] = "newwildcard"
        self.post(self.client, "/admin/boknections", **{**form, "action": "publish"})
        state = json.loads(self.execute(
            "SELECT state FROM archive_progress WHERE user_id = ? AND game = 'boknections'", (player,))[0][0])
        self.assertEqual(state, {})
        self.assertEqual(self.post(first, "/boknections/progress", version="1",
                                   state=json.dumps(placement)).status_code, 409)

    def test_archiving_hidden_bok_copies_cells_and_preserves_existing_attempt(self):
        player = self.add_user("Player")
        solver = self.add_user("Solver")
        first = self.blog.app.test_client()
        second = self.blog.app.test_client()
        self.login(first, player)
        self.login(second, solver)
        self.post(self.client, "/admin/bokopsaraki", answer="A👩‍👩‍👧‍👦 Γ!", hint="Hint")
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="1")
        cells = [["", "👩‍👩‍👧‍👦"], ["Γ", ""]]
        self.post(first, "/bokopsaraki/play", version="1", action="save", cells=json.dumps(cells))
        self.post(second, "/bokopsaraki/play", version="1", action="check",
                  cells=json.dumps([["A", "👩‍👩‍👧‍👦"], ["Γ", "!"]]))
        self.post(self.client, "/admin/hidden-bok/archive")
        page = first.get("/hidden-bok-archive/1").get_data(as_text=True)
        self.assertEqual(re.findall(r'<input type="text" value="([^"]*)"[^>]*data-hidden-square', page),
                         ["", "👩‍👩‍👧‍👦", "Γ", ""])
        self.assertIn("Archive victory earned", second.get("/hidden-bok-archive/1").get_data(as_text=True))
        self.post(first, "/archive/hidden-bok/1/reset")
        self.post(self.client, "/admin/bokopsaraki", answer="Next", hint="Next hint")
        state = json.loads(self.execute(
            "SELECT state FROM archive_progress WHERE user_id = ? AND game = 'hidden-bok'", (player,))[0][0])
        self.assertEqual(state, {})

    def test_live_boknections_progress_validation_and_migration(self):
        self.execute("ALTER TABLE boknections_progress DROP COLUMN placement")
        self.blog.migrate_db()
        form = {
            f"cat{i}_{field}": value
            for i in range(1, 5)
            for field, value in [("title", f"Category {i}"),
                                 *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)]]
        }
        form["wild"] = "wildcard"
        self.post(self.client, "/admin/boknections", **form)
        self.post(self.client, "/admin/boknections/toggle", enabled="1")
        invalid = {"groups": [["word11", "word11", None]], "wild": None}
        self.assertEqual(self.post(self.client, "/boknections/progress", version="1",
                                   state=json.dumps(invalid)).status_code, 400)
        self.assertFalse(self.execute("SELECT * FROM boknections_progress"))

    def test_manual_archive_buttons_and_boknections_entry(self):
        page = self.client.get("/admin").get_data(as_text=True)
        self.assertIn("Add a past Boknections to the archive", page)
        self.assertIn("Add a past Hidden Bok to the archive", page)
        page = self.client.get("/admin/archive?add=boknections").get_data(as_text=True)
        self.assertRegex(page, r'id="add-boknections"\s+open')
        form = {
            f"cat{i}_{field}": value
            for i in range(1, 5)
            for field, value in [
                ("title", f"Category {i}"),
                *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)],
            ]
        }
        form.update(wild="wildcard", cleared_date="2024-02-29", victors="Winner\nOther")
        response = self.post(self.client, "/admin/archive/boknections/add", **form)
        self.assertEqual(response.status_code, 302)
        self.assertIn("add=boknections", response.location)
        puzzle, victors, cleared_at = self.execute(
            "SELECT puzzle, victors, cleared_at FROM boknections_archive")[0]
        self.assertEqual(json.loads(puzzle)["wild"], "wildcard")
        self.assertEqual(json.loads(victors), ["Winner", "Other"])
        self.assertEqual(cleared_at, "2024-02-29 12:00:00")
        self.assertFalse(self.execute("SELECT * FROM boknections_state"))
        self.assertIn("Boknections cleared", self.client.get("/boknections-archive").get_data(as_text=True))

    def test_quick_archive_current_games_and_update_victors_on_replacement(self):
        winner = self.add_user("Winner", connections=3)
        later = self.add_user("Later")
        player = self.blog.app.test_client()
        self.login(player, later)
        for path in ("/admin/boknections/archive", "/admin/hidden-bok/archive"):
            self.assertEqual(self.post(player, path).status_code, 403)
            response = self.post(self.client, path)
            self.assertIn("no published", self.client.get(response.location).get_data(as_text=True))
        form = {
            f"cat{i}_{field}": value
            for i in range(1, 5)
            for field, value in [
                ("title", f"Category {i}"),
                *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)],
            ]
        }
        form["wild"] = "wildcard"
        self.post(self.client, "/admin/boknections", **form)
        self.post(self.client, "/admin/bokopsaraki", answer="Γάτα 🐟", hint="A clue")
        page = self.client.get("/admin").get_data(as_text=True)
        self.assertIn("Add current Boknections to archive", page)
        self.assertIn("Add current Hidden Bok to archive", page)
        self.execute("INSERT INTO boknections_progress (user_id, puzzle_version, solved) VALUES (?, 1, 1)",
                     (winner,))
        self.execute("INSERT INTO hidden_bok_progress (user_id, puzzle_version, answer, solved) VALUES (?, 1, ?, 1)",
                     (winner, "Γάτα 🐟"))
        for path in ("/admin/boknections/archive", "/admin/hidden-bok/archive"):
            self.assertEqual(self.post(self.client, path).status_code, 302)
            self.assertEqual(self.post(self.client, path).status_code, 302)
        self.assertEqual(self.execute("SELECT COUNT(*) FROM boknections_archive"), [(1,)])
        self.assertEqual(self.execute("SELECT COUNT(*) FROM hidden_bok_archive"), [(1,)])
        self.assertEqual(json.loads(self.execute("SELECT victors FROM boknections_archive")[0][0]), ["Winner"])
        self.assertEqual(json.loads(self.execute("SELECT victors FROM hidden_bok_archive")[0][0]), ["Winner"])
        self.execute("INSERT INTO boknections_progress (user_id, puzzle_version, solved) VALUES (?, 1, 1)",
                     (later,))
        self.execute("INSERT INTO hidden_bok_progress (user_id, puzzle_version, answer, solved) VALUES (?, 1, ?, 1)",
                     (later, "Γάτα 🐟"))
        self.execute("INSERT INTO archive_progress (user_id, game, entry_id, state, won) VALUES (?, 'hidden-bok', 1, '{}', 1)",
                     (later,))
        form["wild"] = "newwildcard"
        self.post(self.client, "/admin/boknections", **{**form, "action": "publish"})
        self.post(self.client, "/admin/bokopsaraki", answer="Next", hint="Next clue")
        for table in ("boknections_archive", "hidden_bok_archive"):
            rows = self.execute(f"SELECT victors FROM {table}")
            self.assertEqual(len(rows), 1)
            self.assertEqual(set(json.loads(rows[0][0])), {"Winner", "Later"})
        self.assertEqual(self.execute(
            "SELECT won FROM archive_progress WHERE user_id = ? AND game = 'hidden-bok'", (later,)), [(1,)])
        self.assertEqual(self.execute("SELECT boknections_victories FROM users WHERE id = ?", (winner,)), [(3,)])
        self.assertIsNone(self.execute("SELECT archive_id FROM boknections_state")[0][0])
        self.assertIsNone(self.execute("SELECT archive_id FROM hidden_bok_state")[0][0])

    def test_quick_archive_boknections_after_archive_edit_or_deletion(self):
        form = {
            f"cat{i}_{field}": value
            for i in range(1, 5)
            for field, value in [
                ("title", f"Category {i}"),
                *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)],
            ]
        }
        form["wild"] = "wildcard"
        self.post(self.client, "/admin/boknections", **form)
        self.post(self.client, "/admin/boknections/archive")
        edited = {**form, "wild": "other", "cleared_date": "2024-01-01"}
        self.post(self.client, "/admin/archive/boknections/1/update", **edited)
        self.assertIsNone(self.execute("SELECT archive_id FROM boknections_state")[0][0])
        self.post(self.client, "/admin/boknections/archive")
        self.assertEqual(self.execute("SELECT COUNT(*) FROM boknections_archive"), [(2,)])
        linked_id = self.execute("SELECT archive_id FROM boknections_state")[0][0]
        self.post(self.client, f"/admin/archive/boknections/{linked_id}/delete")
        self.assertIsNone(self.execute("SELECT archive_id FROM boknections_state")[0][0])
        self.post(self.client, "/admin/boknections/archive")
        self.assertEqual(self.execute("SELECT COUNT(*) FROM boknections_archive"), [(2,)])

    def test_quick_archive_migration_preserves_existing_current_puzzles(self):
        self.post(self.client, "/admin/bokopsaraki", answer="Existing", hint="A clue")
        form = {
            f"cat{i}_{field}": value
            for i in range(1, 5)
            for field, value in [
                ("title", f"Category {i}"),
                *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)],
            ]
        }
        form["wild"] = "wildcard"
        self.post(self.client, "/admin/boknections", **form)
        self.execute("ALTER TABLE boknections_state DROP COLUMN archive_id")
        self.execute("ALTER TABLE hidden_bok_state DROP COLUMN archive_id")
        self.blog.migrate_db()
        self.post(self.client, "/admin/boknections/archive")
        self.post(self.client, "/admin/hidden-bok/archive")
        self.assertEqual(self.execute("SELECT answer FROM hidden_bok_archive"), [("Existing",)])
        self.assertEqual(json.loads(self.execute("SELECT puzzle FROM boknections_archive")[0][0])["wild"],
                         "wildcard")

    def test_hidden_bok_archive_empty_and_populated_list(self):
        page = self.client.get("/hidden-bok-archive").get_data(as_text=True)
        self.assertIn('<p class="empty">No archived Hidden Bok puzzles yet.</p>', page)
        self.assertNotIn('<ol class="post-list">', page)

        self.add_user("Player")
        self.execute(
            "INSERT INTO hidden_bok_archive (answer, hint, victors, cleared_at) VALUES (?, ?, ?, ?)",
            ("First", "A hint", json.dumps(["Player", "Former"]), "2024-01-01 12:00:00"))
        self.execute(
            "INSERT INTO hidden_bok_archive (answer, hint, victors, cleared_at) VALUES (?, ?, ?, ?)",
            ("Second", "Another hint", json.dumps(["Player"]), "2024-02-01 12:00:00"))
        page = self.client.get("/hidden-bok-archive").get_data(as_text=True)
        self.assertNotIn("No archived Hidden Bok puzzles yet.", page)
        self.assertLess(page.index('href="/hidden-bok-archive/2"'), page.index('href="/hidden-bok-archive/1"'))
        self.assertIn('<time datetime="2024-02-01">', page)
        self.assertIn("1 victor</li>", page)
        self.assertIn("2 victors</li>", page)
        entry = self.client.get("/hidden-bok-archive/1").get_data(as_text=True)
        self.assertIn('<a href="/u/Player">Player</a>, Former', entry)
        self.assertNotIn('href="/u/Former"', entry)

    def test_admin_can_delete_hidden_bok_archive_without_affecting_live_game(self):
        player = self.add_user("Player")
        client = self.blog.app.test_client()
        self.login(client, player)
        self.post(self.client, "/admin/bokopsaraki", answer="Current", hint="A clue")
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="1")
        self.post(client, "/bokopsaraki/play", version="1", action="save", answer="Cur")
        self.post(self.client, "/admin/hidden-bok/archive")
        self.execute("INSERT INTO hidden_bok_archive (answer, hint) VALUES (?, ?)", ("Past", "Old clue"))
        self.execute("INSERT INTO archive_progress (user_id, game, entry_id, state, won) "
                     "VALUES (?, 'bokword', 1, '{}', 0)", (player,))
        page = self.client.get("/admin/archive").get_data(as_text=True)
        self.assertTrue('action="/admin/archive/hidden-bok/1/delete"' in page)
        self.assertTrue('action="/admin/archive/hidden-bok/2/delete"' in page)
        self.assertEqual(self.post(client, "/admin/archive/hidden-bok/1/delete").status_code, 403)
        self.assertEqual(self.client.post("/admin/archive/hidden-bok/1/delete").status_code, 400)
        self.assertEqual(self.post(self.client, "/admin/archive/hidden-bok/999/delete").status_code, 404)
        self.assertEqual(self.post(self.client, "/admin/archive/hidden-bok/1/delete").status_code, 302)
        self.assertEqual(self.client.get("/hidden-bok-archive/1").status_code, 404)
        self.assertEqual(self.execute("SELECT id FROM hidden_bok_archive"), [(2,)])
        self.assertEqual(self.execute("SELECT game FROM archive_progress WHERE user_id = ?", (player,)),
                         [("bokword",)])
        self.assertEqual(self.execute("SELECT answer, archive_id FROM hidden_bok_state"), [("Current", None)])
        self.assertEqual(self.execute("SELECT answer FROM hidden_bok_progress WHERE user_id = ?", (player,)),
                         [("Cur",)])
        self.post(self.client, "/admin/hidden-bok/archive")
        self.assertEqual(self.execute("SELECT COUNT(*) FROM hidden_bok_archive"), [(2,)])

    def test_archive_pages_use_wide_layout(self):
        self.execute("INSERT INTO bokword_archive (solution, clues) VALUES (?, ?)",
                     ("#" * 225, json.dumps({})))
        puzzle = {"categories": [{"title": f"Category {i}", "words": [f"w{i}{j}" for j in range(3)]}
                                 for i in range(4)], "wild": "wild"}
        self.execute("INSERT INTO boknections_archive (puzzle) VALUES (?)", (json.dumps(puzzle),))
        self.execute("INSERT INTO hidden_bok_archive (answer, hint) VALUES (?, ?)", ("Answer", "Hint"))
        for path in ("/bokword-archive", "/boknections-archive", "/hidden-bok-archive",
                     "/bokword-archive/1", "/boknections-archive/1", "/hidden-bok-archive/1",
                     "/admin/archive"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn('<div class="wrap page">', response.get_data(as_text=True))

    def test_archive_sorting_and_date_filters_for_all_games(self):
        puzzle = {"categories": [{"title": f"Category {i}", "words": [f"w{i}{j}" for j in range(3)]}
                                 for i in range(4)], "wild": "wild"}
        for date in ("2024-01-01", "2024-02-01", "2024-02-01", "2024-03-01"):
            date += " 12:00:00"
            self.execute("INSERT INTO bokword_archive (solution, clues, cleared_at) VALUES (?, ?, ?)",
                         ("#" * 225, "{}", date))
            self.execute("INSERT INTO boknections_archive (puzzle, cleared_at) VALUES (?, ?)",
                         (json.dumps(puzzle), date))
            self.execute("INSERT INTO hidden_bok_archive (answer, hint, cleared_at) VALUES (?, ?, ?)",
                         ("Answer", "Hint", date))

        for path in ("/bokword-archive", "/boknections-archive", "/hidden-bok-archive"):
            with self.subTest(path=path):
                def ids(query):
                    page = self.client.get(path + query).get_data(as_text=True)
                    return re.findall(r'href="' + path + r'/(\d+)"', page), page

                self.assertEqual(ids("")[0], ["4", "3", "2", "1"])
                oldest, page = ids("?sort=old")
                self.assertEqual(oldest, ["1", "2", "3", "4"])
                self.assertIn('<option value="old" selected>', page)
                self.assertIn('name="sort" data-archive-sort', page)
                self.assertNotIn(">Apply</button>", page)
                filtered, page = ids("?sort=custom&from=2024-02-01&to=2024-02-01")
                self.assertEqual(filtered, ["3", "2"])
                self.assertIn('value="2024-02-01"', page)
                self.assertIn('sort=custom&amp;from=2024-02-01&amp;to=2024-02-01', page)
                self.assertEqual(ids("?sort=custom&from=2024-03-01")[0], ["4"])
                self.assertEqual(ids("?sort=invalid&from=2024-03-01")[0], ["4", "3", "2", "1"])
                self.assertEqual(ids("?sort=custom&from=invalid&to=2024-01-01")[0], ["1"])

    def test_manual_hidden_bok_archive_validation_and_permissions(self):
        self.post(self.client, "/admin/bokopsaraki", answer="Current", hint="Current hint")
        page = self.client.get("/admin/archive?add=hidden-bok").get_data(as_text=True)
        self.assertRegex(page, r'id="add-hidden-bok"\s+open')
        player = self.add_user("Player")
        client = self.blog.app.test_client()
        self.login(client, player)
        payload = {"answer": "Γάτα 👩‍👩‍👧‍👦 42!", "hint": "First paragraph.\n\nSecond paragraph.",
                   "cleared_date": "2023-02-29", "victors": "Player\nFormer"}
        self.assertEqual(self.post(client, "/admin/archive/hidden-bok/add", **payload).status_code, 403)
        response = self.post(self.client, "/admin/archive/hidden-bok/add", **payload)
        self.assertIn("Enter a valid cleared date.", self.client.get(response.location).get_data(as_text=True))
        self.assertFalse(self.execute("SELECT * FROM hidden_bok_archive"))
        payload["cleared_date"] = "2024-02-29"
        self.assertEqual(self.post(self.client, "/admin/archive/hidden-bok/add", **payload).status_code, 302)
        answer, hint, victors, cleared = self.execute(
            "SELECT answer, hint, victors, cleared_at FROM hidden_bok_archive")[0]
        self.assertEqual((answer, hint, json.loads(victors), cleared),
                         (payload["answer"], payload["hint"], ["Player", "Former"], "2024-02-29 12:00:00"))
        self.assertEqual(self.execute("SELECT answer FROM hidden_bok_state"), [("Current",)])
        page = client.get("/hidden-bok-archive/1").get_data(as_text=True)
        self.assertIn("<p>First paragraph.</p><p>Second paragraph.</p>", page)
        self.assertNotIn(payload["answer"], page)
        self.assertEqual(page.count("data-hidden-square"), 8)

    def test_explore_pages_users_independently_and_preserves_filters(self):
        for i in range(25):
            user_id = self.add_user(f"Player{i:02}")
            self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, ?, ?)",
                         (user_id, f"Player post {i}", "body"))
        first = self.client.get("/explore?type=users").get_data(as_text=True)
        self.assertIn("Player00", first)
        self.assertNotIn("Player24", first)
        self.assertIn('aria-label="User pagination"', first)
        self.assertIn('<ul class="user-list" aria-label="User results">', first)
        self.assertIn('aria-labelledby="users-title" data-user-pagination', first)
        first_again = self.client.get("/explore?type=users&user_page=-4").get_data(as_text=True)
        self.assertIn("Player00", first_again)
        last = self.client.get("/explore?type=users&user_page=999").get_data(as_text=True)
        self.assertIn("Player24", last)
        self.assertIn("Page 3 of 3", last)
        searched = self.client.get(
            "/explore?q=Player&type=all&sort=liked&page=2&user_page=3").get_data(as_text=True)
        self.assertIn("Player24", searched)
        self.assertNotIn("/u/Player00", searched)
        self.assertIn('aria-labelledby="users-title" data-user-pagination', searched)
        self.assertIn("user_page=3", searched)
        self.assertIn("page=2", searched)
        self.assertIn("sort=liked", searched)
        self.assertIn("q=Player", searched)
        escaped = self.client.get("/explore?q=Player_&type=users").get_data(as_text=True)
        self.assertIn("No users match", escaped)
        profile = self.client.get("/u/Player00").get_data(as_text=True)
        self.assertIn("Player00", profile)

    def test_explore_custom_user_page_size_keeps_pagination_independent(self):
        for i in range(25):
            user_id = self.add_user(f"Player{i:02}")
            self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, ?, ?)",
                         (user_id, f"Player post {i}", "body"))
        page = self.client.get(
            "/explore?q=Player&type=all&sort=liked&page=2&user_page=2&user_per_page=12"
        ).get_data(as_text=True)
        users_section = page.split('data-user-pagination', 1)[1]
        self.assertIn("/u/Player12", users_section)
        self.assertNotIn("/u/Player11", users_section)
        self.assertIn("user_per_page=12", page)
        self.assertIn("user_page=2", page)
        self.assertIn("page=2", page)
        first = self.client.get("/explore?type=all&user_per_page=12").get_data(as_text=True)
        posts_section = first.split("data-explore-posts", 1)[1].split("</section>", 1)[0]
        next_post_page = re.search(r'<a href="([^"]+)" rel="next">Older</a>', posts_section)
        self.assertIsNotNone(next_post_page)
        self.assertNotIn("user_per_page", next_post_page.group(1))
        limited = self.client.get("/explore?type=users&user_per_page=0").get_data(as_text=True)
        self.assertIn("Page 1 of 26", limited)
        limited = self.client.get("/explore?type=users&user_per_page=999").get_data(as_text=True)
        self.assertIn("/u/Player24", limited)
        self.assertNotIn('aria-label="User pagination"', limited)

    def test_admin_deletion_transfers_content_and_invalidates_reused_id(self):
        target_id = self.add_user("Target", avatar="avatar.png")
        other_id = self.add_user("Other")
        # Make the target the highest id so SQLite can reuse it after deletion.
        self.execute("DELETE FROM users WHERE id = ?", (target_id,))
        target_id = self.add_user("Target", avatar="avatar.png")
        target_client = self.blog.app.test_client()
        self.login(target_client, target_id)
        for filename in ("avatar.png", "post.png", "comment.png", "other-comment.png"):
            (Path(self.blog.UPLOAD_DIR) / filename).write_bytes(b"image")
        self.execute("INSERT INTO posts (user_id, title, body, image) VALUES (?, 'title', 'body', 'post.png')",
                     (target_id,))
        post_id = self.execute("SELECT id FROM posts WHERE user_id = ?", (target_id,))[0][0]
        self.execute("INSERT INTO comments (user_id, post_id, body, image) VALUES (?, ?, 'body', 'comment.png')",
                     (target_id, post_id))
        target_comment = self.execute("SELECT id FROM comments WHERE user_id = ?", (target_id,))[0][0]
        self.execute("INSERT INTO comments (user_id, post_id, body, image) VALUES (?, ?, 'body', 'other-comment.png')",
                     (other_id, post_id))
        reply_id = self.execute("SELECT id FROM comments WHERE user_id = ?", (other_id,))[0][0]
        self.execute("UPDATE comments SET parent_id = ? WHERE id = ?", (target_comment, reply_id))
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Other post', 'text')", (other_id,))
        other_post = self.execute("SELECT id FROM posts WHERE user_id = ?", (other_id,))[0][0]
        self.execute("INSERT INTO comments (user_id, post_id, body) VALUES (?, ?, 'on another post')",
                     (target_id, other_post))
        self.execute("INSERT INTO likes (user_id, post_id) VALUES (?, ?)", (other_id, post_id))
        self.execute("INSERT INTO likes (user_id, post_id) VALUES (?, ?)", (target_id, post_id))
        self.execute("INSERT INTO settings (key, value) VALUES ('featured_post_id', ?)", (str(post_id),))
        self.execute("INSERT INTO settings (key, value) VALUES ('guest_author_bokword', ?)", (str(target_id),))
        self.execute("INSERT INTO settings (key, value) VALUES ('guest_author_boknections', ?)", (str(target_id),))
        response = self.post(self.client, "/admin/users/delete", user_id=str(target_id),
                             confirm_username="Target", current_password="test-password")
        self.assertEqual(response.status_code, 302)
        coward_id = self.execute("SELECT id FROM users WHERE username = 'Coward'")[0][0]
        self.assertEqual(self.execute("SELECT user_id, body, image FROM posts WHERE id = ?", (post_id,)),
                         [(coward_id, "body\n\nOriginally by Target", "post.png")])
        self.assertEqual(self.execute("SELECT user_id, body, image FROM comments WHERE id = ?", (target_comment,)),
                         [(coward_id, "body\n\nOriginally by Target", "comment.png")])
        self.assertEqual(self.execute("SELECT is_deleted FROM comments WHERE id = ?", (target_comment,)), [(0,)])
        self.assertEqual(self.execute("SELECT user_id FROM comments WHERE post_id = ?", (other_post,)),
                         [(coward_id,)])
        self.assertEqual(self.execute("SELECT body FROM comments WHERE post_id = ?", (other_post,)),
                         [("on another post\n\nOriginally by Target",)])
        self.assertEqual(self.execute("SELECT parent_id FROM comments WHERE id = ?", (reply_id,)),
                         [(target_comment,)])
        self.assertEqual(self.execute("SELECT user_id FROM likes WHERE post_id = ?", (post_id,)),
                         [(other_id,)])
        self.assertFalse(self.execute("SELECT id FROM users WHERE id = ?", (target_id,)))
        self.assertEqual(self.execute("SELECT value FROM settings WHERE key = 'featured_post_id'"), [(str(post_id),)])
        self.assertFalse(self.execute("SELECT key FROM settings WHERE key LIKE 'guest_author_%'"))
        self.assertEqual({p.name for p in Path(self.blog.UPLOAD_DIR).iterdir()},
                         {"post.png", "comment.png", "other-comment.png"})
        page = self.client.get(f"/post/{post_id}").get_data(as_text=True)
        self.assertIn("Originally by Target", page)
        self.assertIn("body", page)
        self.assertIn("post.png", page)
        self.assertIn("comment.png", page)
        self.assertIn("title", self.client.get("/explore?type=posts").get_data(as_text=True))
        self.assertIn("title", self.client.get("/explore?type=posts&q=title").get_data(as_text=True))
        self.assertIn("title", self.client.get("/u/Coward").get_data(as_text=True))
        self.assertEqual(self.post(self.client, f"/comment/{reply_id}/delete").status_code, 302)
        self.assertTrue(self.execute("SELECT id FROM comments WHERE id = ?", (target_comment,)))
        self.assertEqual(self.post(self.client, f"/comment/{target_comment}/edit", body="edited").status_code, 302)
        self.assertEqual(self.execute("SELECT body FROM comments WHERE id = ?", (target_comment,)), [("edited",)])
        replacement_id = self.add_user("Replacement")
        self.assertEqual(replacement_id, target_id)
        response = target_client.get("/explore")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.location)

    def test_deletion_rejects_unauthorized_and_unconfirmed_requests(self):
        target_id = self.add_user("Target")
        target_client = self.blog.app.test_client()
        self.login(target_client, target_id)
        form = {"user_id": str(target_id), "confirm_username": "Target",
                "current_password": "test-password"}
        self.assertEqual(self.post(target_client, "/admin/users/delete", **form).status_code, 403)
        self.assertEqual(self.client.post("/admin/users/delete", data=form).status_code, 400)
        for changes in ({"current_password": "wrong"}, {"confirm_username": "wrong"},
                        {"user_id": "invalid"}, {"user_id": str(self.admin_id)}):
            response = self.post(self.client, "/admin/users/delete", **{**form, **changes})
            self.assertEqual(response.status_code, 302)
            self.assertIn(b"error", self.client.get(response.location).data)
        coward_id = self.execute("SELECT id FROM users WHERE username = 'Coward'")[0][0]
        self.post(self.client, "/admin/users/delete", user_id=str(coward_id),
                  confirm_username="Coward", current_password="test-password")
        self.assertTrue(self.execute("SELECT id FROM users WHERE id = ?", (coward_id,)))
        self.assertTrue(self.execute("SELECT id FROM users WHERE id = ?", (target_id,)))

    def test_removing_post_and_comment_authors_separately(self):
        post_author = self.add_user("PostAuthor")
        comment_author = self.add_user("CommentAuthor")
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Post', 'post body')",
                     (post_author,))
        post_id = self.execute("SELECT id FROM posts WHERE user_id = ?", (post_author,))[0][0]
        self.execute(
            "INSERT INTO comments (user_id, post_id, body, image, edited_at) "
            "VALUES (?, ?, 'comment body', 'comment.png', datetime('now'))",
            (comment_author, post_id))
        comment_id = self.execute("SELECT id FROM comments WHERE user_id = ?", (comment_author,))[0][0]
        self.execute("INSERT INTO comments (user_id, post_id, body, parent_id) VALUES (?, ?, 'reply', ?)",
                     (self.admin_id, post_id, comment_id))
        original = self.execute("SELECT * FROM comments WHERE id = ?", (comment_id,))[0]
        self.post(self.client, "/admin/users/delete", user_id=str(post_author),
                  confirm_username="PostAuthor", current_password="test-password")
        self.assertEqual(self.execute("SELECT * FROM comments WHERE id = ?", (comment_id,))[0], original)
        page = self.client.get(f"/post/{post_id}").get_data(as_text=True)
        self.assertIn("CommentAuthor", page)
        self.assertIn("comment.png", page)
        self.post(self.client, "/admin/users/delete", user_id=str(comment_author),
                  confirm_username="CommentAuthor", current_password="test-password")
        coward = self.execute("SELECT id FROM users WHERE username = 'Coward'")[0][0]
        row = self.execute("SELECT user_id, body, image, edited_at FROM comments WHERE id = ?",
                           (comment_id,))[0]
        self.assertEqual(row[:3], (coward, "comment body\n\nOriginally by CommentAuthor", "comment.png"))
        self.assertIsNotNone(row[3])
        self.assertEqual(self.execute("SELECT parent_id FROM comments WHERE parent_id = ?", (comment_id,)),
                         [(comment_id,)])
        page = self.client.get(f"/post/{post_id}").get_data(as_text=True)
        self.assertIn("Originally by CommentAuthor", page)
        self.assertIn("comment.png", page)

    def test_password_change_keeps_current_session_and_revokes_other_sessions(self):
        other = self.blog.app.test_client()
        self.login(other, self.admin_id)
        response = self.post(self.client, "/settings/password", current_password="test-password",
                             new_password="new-password", confirm_password="new-password")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/explore").status_code, 200)
        self.assertEqual(other.get("/explore").status_code, 302)

    def test_snake_chains_reject_cycles_and_expose_both_neighbors(self):
        solution = "ΑΒ" + "#" * 13 + "ΓΔ" + "#" * 13 + "#" * (15 * 13)
        entries = self.blog.crossword_entries(solution)
        clues = {"A-0-0": "First ~!connD1", "D-0-0": "~!connA2", "A-1-0": "", "D-0-1": "Other"}
        connections, error = self.blog.crossword_connections(entries, clues)
        self.assertIsNone(error)
        self.assertEqual(connections, {"A-0-0": "D-0-0", "D-0-0": "A-1-0"})
        validated, _, error = self.blog.validate_crossword(
            "\n".join(solution[i:i + 15] for i in range(0, 225, 15)),
            json.dumps(clues, ensure_ascii=False))
        self.assertIsNone(error)
        view, _ = self.blog.crossword_view({"solution": validated, "clues": clues})
        by_key = {entry["key"]: entry for entry in view}
        self.assertEqual(by_key["A-0-0"]["lengths"], "4")
        self.assertEqual(by_key["D-0-0"]["lengths"], "3")
        self.assertEqual(by_key["D-0-1"]["lengths"], "2")
        self.assertEqual(by_key["D-0-0"]["previous"], "A-0-0")
        self.assertEqual(by_key["D-0-0"]["next"], "A-1-0")
        self.assertTrue(by_key["D-0-0"]["hidden"])
        clues["D-0-0"] = "~!connA1"
        self.assertIn("cycle", self.blog.crossword_connections(entries, clues)[1])
        clues["D-0-0"] = "~!connA2"
        clues["D-0-1"] = "~!connA2"
        self.assertIn("target", self.blog.crossword_connections(entries, clues)[1])

    def test_snake_lengths_count_nonadjacent_overlaps_and_disjoint_words(self):
        solution = "ΑΒ" + "#" * 13 + "ΓΔ" + "#" * 13 + "#" * (15 * 13)
        clues = {"A-0-0": "~!connD1", "D-0-0": "~!connA2", "A-1-0": "~!connD2"}
        view, cells = self.blog.crossword_view({"solution": solution, "clues": clues})
        by_key = {entry["key"]: entry for entry in view}
        self.assertEqual(by_key["A-0-0"]["lengths"], "4")
        self.assertEqual(cells, {0, 1, 15, 16})

        solution = "ΑΒ" + "#" * 13 + "#" * 15 + "##Γ" + "#" * 12 + "##Δ" + "#" * 12 + "#" * (15 * 11)
        clues = {"A-0-0": "~!connD1"}
        view, _ = self.blog.crossword_view({"solution": solution, "clues": clues})
        by_key = {entry["key"]: entry for entry in view}
        self.assertEqual(by_key["A-0-0"]["lengths"], "4")

    def test_snakes_can_connect_answers_with_the_same_direction(self):
        solution = "AB" + "#" * 13 + "CD" + "#" * 13 + "#" * (15 * 13)
        grid = "\n".join(solution[i:i + 15] for i in range(0, 225, 15))
        clues = {"A-0-0": "Across ~!connA2", "A-1-0": "",
                 "D-0-0": "Down ~!connD2", "D-0-1": ""}
        validated, _, error = self.blog.validate_crossword(grid, json.dumps(clues))
        self.assertIsNone(error)
        entries, _ = self.blog.crossword_view({"solution": validated, "clues": clues})
        by_key = {entry["key"]: entry for entry in entries}
        self.assertEqual(by_key["A-0-0"]["next"], "A-1-0")
        self.assertEqual(by_key["D-0-0"]["next"], "D-0-1")
        self.assertEqual(by_key["A-0-0"]["lengths"], "4")
        self.assertEqual(by_key["D-0-0"]["lengths"], "4")
        clues["A-1-0"] = "~!connA1"
        self.assertIn("cycle", self.blog.validate_crossword(grid, json.dumps(clues))[2])

    def test_scatter_clues_validate_and_render_in_live_and_archived_bokword(self):
        solution = "AB" + "#" * 13 + "CD" + "#" * 13 + "#" * (15 * 13)
        grid = "\n".join(solution[i:i + 15] for i in range(0, 225, 15))
        clues = {"A-0-0": "Across ~!connA2", "A-1-0": "",
                 "D-0-0": "Down one", "D-0-1": "Down two",
                 "S-1": "Scattered ~!scat(2,2)(1,1)(2,1)"}
        _, _, error = self.blog.validate_crossword(grid, json.dumps(clues))
        self.assertIsNone(error)
        for invalid in ("~!scat(1,1)", "~!scat(1,1)(1,1)",
                        "~!scat(1,1)(1,3)", "~!scat(1,1)(16,1)",
                        "~!scat(1,1)(x,2)", "~!scat(1,1)(2,2) extra"):
            bad = {**clues, "S-1": "Scattered " + invalid}
            self.assertIsNotNone(self.blog.validate_crossword(grid, json.dumps(bad))[2], invalid)
        full = "A" * 225
        full_grid = "\n".join(full[i:i + 15] for i in range(0, 225, 15))
        all_clues = {entry["key"]: "Clue" for entry in self.blog.crossword_entries(full)}
        all_clues["S-1"] = "Long ~!scat" + "".join(
            f"({row},{col})" for row in range(1, 16) for col in range(1, 16))
        self.assertIsNone(self.blog.validate_crossword(full_grid, json.dumps(all_clues))[2])
        self.post(self.client, "/admin/crossword", grid=grid, clues=json.dumps(clues))
        for page in [self.client.get("/games").get_data(as_text=True)]:
            self.assertIn("<h3>Scatter</h3>", page)
            self.assertIn('data-cells="16,0,15"', page)
            self.assertIn("Scattered", page)
            self.assertNotIn("~!scat", page)
            self.assertIn("is-connected is-scatter", page)
        admin = self.client.get("/admin").get_data(as_text=True)
        self.assertIn("Scattered ~!scat(2,2)(1,1)(2,1)", admin)
        self.post(self.client, "/admin/crossword/archive")
        archived = self.client.get("/bokword-archive/1").get_data(as_text=True)
        self.assertIn('data-cells="16,0,15"', archived)
        self.assertIn("is-connected is-scatter", archived)

    def test_scatter_can_include_isolated_cells_without_allowing_unclued_cells(self):
        rows = ["AB" + "#" * 13, "#" * 15, "##C" + "#" * 12] + ["#" * 15] * 12
        grid = "\n".join(rows)
        clues = {"A-0-0": "Across", "S-1": "Scatter ~!scat(3,3)(1,1)"}
        solution, _, error = self.blog.validate_crossword(grid, json.dumps(clues))
        self.assertIsNone(error)
        entries, _ = self.blog.crossword_view({"solution": solution, "clues": clues})
        self.assertEqual(next(entry["cells"] for entry in entries if entry["direction"] == "scatter"), [32, 0])
        self.assertIsNotNone(self.blog.validate_crossword(grid, json.dumps({"A-0-0": "Across"}))[2])
        self.post(self.client, "/admin/crossword", grid=grid, clues=json.dumps(clues))
        page = self.client.get("/games").get_data(as_text=True)
        self.assertIn('data-cells="32,0"', page)
        self.assertRegex(page, r'is-scatter"[^>]*data-crossword-square="32"')
        self.post(self.client, "/admin/crossword/archive")
        self.assertIn('data-cells="32,0"', self.client.get("/bokword-archive/1").get_data(as_text=True))

    def test_crossword_can_consist_entirely_of_scatter_cells(self):
        rows = ["A" + "#" * 14, "#" * 15, "##B" + "#" * 12] + ["#" * 15] * 12
        grid = "\n".join(rows)
        clues = {"S-1": "Only scatter ~!scat(3,3)(1,1)"}
        solution, _, error = self.blog.validate_crossword(grid, json.dumps(clues))
        self.assertIsNone(error)
        entries, _ = self.blog.crossword_view({"solution": solution, "clues": clues})
        self.assertEqual(entries[0]["cells"], [32, 0])
        self.post(self.client, "/admin/crossword", grid=grid, clues=json.dumps(clues))
        page = self.client.get("/games").get_data(as_text=True)
        self.assertIn('data-cells="32,0"', page)
        self.assertEqual(self.execute("SELECT solution FROM crossword_state"), [(solution,)])
        self.assertEqual(
            self.blog.validate_crossword("\n".join(["#" * 15] * 15), "{}")[2],
            "Add letters to the grid before saving.")

    def test_post_formatting_escapes_html_and_keeps_plain_comments(self):
        body = '[b]Bold [u]under[/u][/b] [i]italic[/i] [s]strike[/s]\n\n<script>alert(1)</script>'
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, ?, ?)",
                     (self.admin_id, "Formatted", body))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Formatted'")[0][0]
        self.execute("INSERT INTO comments (user_id, post_id, body) VALUES (?, ?, ?)",
                     (self.admin_id, post_id, "[b]plain comment[/b]"))
        page = self.client.get(f"/post/{post_id}").get_data(as_text=True)
        self.assertIn("<strong>Bold <u>under</u></strong>", page)
        self.assertIn("<em>italic</em> <s>strike</s>", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertIn("[b]plain comment[/b]", page)
        self.assertIn('data-format-tag="b"', self.client.get("/new").get_data(as_text=True))
        self.assertIn('data-format-tag="i"', self.client.get("/new").get_data(as_text=True))
        self.assertIn('data-format-tag="s"', self.client.get("/new").get_data(as_text=True))
        self.assertEqual(self.blog.excerpt_filter("[b]Bold[/b] text"), "Bold text")
        self.assertIn("[b]unclosed", str(self.blog.formatted_paragraphs("[b]unclosed")))

    def test_missing_optional_font_directory_does_not_break_pages(self):
        missing = str(Path(self.temp.name) / "missing-fonts")
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Example', 'Text')", (self.admin_id,))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Example'")[0][0]
        with patch.object(self.blog, "FONT_DIR", missing), self.assertLogs(self.blog.app.logger, level="WARNING") as logs:
            self.assertEqual(self.blog.app.test_client().get("/").status_code, 200)
            for path in ("/", "/new", "/explore", "/u/Admin", f"/post/{post_id}", f"/post/{post_id}/edit"):
                self.assertEqual(self.client.get(path).status_code, 200)
            self.assertIn("Post font directory is missing", logs.output[0])
            self.assertIn("Comic Sans MS", self.client.get("/new").get_data(as_text=True))
        with patch.object(self.blog.os, "scandir", side_effect=PermissionError("access denied")):
            with self.assertRaises(PermissionError):
                self.blog.available_post_fonts()

    def test_post_fonts_discover_files_and_render_safely(self):
        font_dir = Path(self.temp.name) / "static" / "fonts"
        font_dir.mkdir(parents=True)
        (font_dir / "Wingdings 2.woff2").write_bytes(b"font data")
        (font_dir / "My font & #1.otf").write_bytes(b"custom font")
        for name in ("comic.ttf", "comicbd.ttf", "comici.ttf", "comicz.ttf",
                     "My font & #1-Bold.otf", "My font & #1-BoldItalic.otf"):
            (font_dir / name).write_bytes(b"variant")
        (font_dir / "ignored.txt").write_text("not a font")
        with patch.object(self.blog, "FONT_DIR", str(font_dir)), \
                patch.object(self.blog.app, "_static_folder", str(font_dir.parent)):
            fonts = self.blog.available_post_fonts()
            custom = next(font for font in fonts if font["label"] == "My font & #1.otf")
            comic = next(font for font in fonts if font["id"] == "comicsans")
            self.assertEqual({(v["weight"], v["style"]) for v in comic["variants"]},
                             {(400, "normal"), (700, "normal"), (700, "italic"), (400, "italic")})
            self.assertEqual({(v["weight"], v["style"]) for v in custom["variants"]},
                             {(400, "normal"), (700, "normal"), (700, "italic")})
            form = self.client.get("/new").get_data(as_text=True)
            for name in ("Wingdings", "Wingdings 2", "Wingdings 3", "Webdings",
                         "Impact", "Jokerman", "Comic Sans MS", "My font &amp; #1.otf"):
                self.assertIn(name, form)
            self.assertNotIn("ignored.txt", form)
            self.assertNotIn(">comicbd.ttf</option>", form)
            self.assertNotIn(">My font &amp; #1-Bold.otf</option>", form)
            self.assertIn("font-style: italic", form)
            self.assertIn("font-weight: 700", form)
            self.assertIn("data-post-editor", form)
            body = (f'[font=wingdings2][b]Hello[/b][/font] '
                    f'[font={custom["id"]}]<script>bad</script>[/font] '
                    '[font=invalid" onclick="evil]text[/font]')
            self.post(self.client, "/new", title="Fonts", body=body, text_color="#123456",
                      title_color="#123456", background_color="#123456", accent_color="#123456",
                      surface_color="#123456", button_text_color="#123456")
            post_id = self.execute("SELECT id FROM posts WHERE title = 'Fonts'")[0][0]
            post_response = self.client.get(f"/post/{post_id}")
            self.assertIn("font-src 'self'", post_response.headers["Content-Security-Policy"])
            page = post_response.get_data(as_text=True)
            self.assertIn('<span class="post-font-wingdings2"><strong>Hello</strong></span>', page)
            self.assertIn(f'<span class="post-font-{custom["id"]}">&lt;script&gt;bad&lt;/script&gt;</span>', page)
            self.assertIn('/static/fonts/Wingdings%202.woff2', page)
            self.assertIn('/static/fonts/My%20font%20%26%20%231.otf', page)
            self.assertIn('font-family: "Wingdings"', page)
            self.assertIn('[font=invalid&#34; onclick=&#34;evil]', page)
            response = self.client.get("/static/fonts/My%20font%20%26%20%231.otf")
            self.assertEqual(response.data, b"custom font")
            response.close()
            self.assertIn(body, self.client.get(f"/post/{post_id}/edit").get_data(as_text=True).replace(
                "&lt;", "<").replace("&gt;", ">").replace("&#34;", '"'))
            self.post(self.client, f"/post/{post_id}/edit", title="Fonts", body=body + " edited",
                      text_color="#123456", title_color="#123456", background_color="#123456",
                      accent_color="#123456", surface_color="#123456", button_text_color="#123456")
            self.assertIn(" edited", self.client.get(f"/post/{post_id}").get_data(as_text=True))
            self.assertEqual(self.blog.excerpt_filter("[font=impact]Two words[/font]"), "Two words")
            self.assertEqual(self.blog.wordcount_filter("[font=impact]Two words[/font]"), 2)
            self.assertIn("[font=impact]unclosed", str(self.blog.formatted_inline("[font=impact]unclosed")))

    def test_post_text_sizes_render_safely_and_keep_formatting(self):
        body = '[font=default][size=24][b]Hello[/b][/size][/font] [size=8]small[/size]'
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, ?, ?)",
                     (self.admin_id, "Sizes", body))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Sizes'")[0][0]
        for path in (f"/post/{post_id}", f"/post/{post_id}/edit"):
            page = self.client.get(path).get_data(as_text=True)
            self.assertIn('<span class="post-font-default"><span style="font-size: 24px"><strong>Hello</strong></span></span>', page)
            self.assertIn('<span style="font-size: 8px">small</span>', page)
        self.assertIn('font-size: 72px', str(self.blog.formatted_inline('[size=72]large[/size]')))
        self.assertIn('[size=7]bad[/size]', str(self.blog.formatted_inline('[size=7]bad[/size]')))
        self.assertIn('[size=73]bad[/size]', str(self.blog.formatted_inline('[size=73]bad[/size]')))
        self.assertIn('[size=24]unclosed', str(self.blog.formatted_inline('[size=24]unclosed')))
        self.assertEqual(self.blog.wordcount_filter(body), 2)

    def test_home_previews_keep_post_formatting_and_escape_html(self):
        body = '[font=impact][size=24][b]Hello[/b] [i]world[/i][/size][/font] <script>alert(1)</script>'
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, ?, ?)",
                     (self.admin_id, "Formatted home", body))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Formatted home'")[0][0]
        self.post(self.client, "/admin/featured", post_id=str(post_id))
        page = self.client.get("/").get_data(as_text=True)
        expected = '<span class="post-font-impact"><span style="font-size: 24px"><strong>Hello</strong> <em>world</em></span></span> &lt;script&gt;alert(1)&lt;/script&gt;'
        for marker in ('class="lede"', 'id="longest-title"', 'id="admin-post-title"'):
            section = page.split(marker, 1)[1].split("</section>", 1)[0]
            self.assertIn(expected, section)
        self.assertIn('.post-font-impact', page)

    def test_home_excerpt_truncates_visible_text_and_balances_formatting(self):
        excerpt = self.blog.home_excerpt_filter(
            '  [font=impact][b]A & B\n\nC D E[/b][/font] tail', 9)
        self.assertEqual(str(excerpt),
                         '<span class="post-font-impact"><strong>A &amp; B C</strong></span>...')
        self.assertEqual(excerpt.striptags(), "A & B C...")
        self.assertEqual(str(self.blog.home_excerpt_filter('[u]ab[/u]\n\n[i]cd[/i]', 20)),
                         '<u>ab</u> <em>cd</em>')
        self.assertEqual(str(self.blog.home_excerpt_filter('[b]unclosed <x>', 50)),
                         '[b]unclosed &lt;x&gt;')
        for limit in (260, 320):
            excerpt = self.blog.home_excerpt_filter('[size=24][u]' + 'one & two ' * 60 + '[/u][/size]', limit)
            self.assertTrue(str(excerpt).endswith('</u></span>...'))
            self.assertLessEqual(len(excerpt.striptags()) - 3, limit)
            self.assertNotIn('&amp', str(excerpt).replace('&amp;', ''))

    def test_home_post_sections_and_games_are_separate(self):
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Short', 'one')", (self.admin_id,))
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Longest', '[i]one two three[/i]')", (self.admin_id,))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Short'")[0][0]
        self.post(self.client, "/admin/featured", post_id=str(post_id))
        page = self.client.get("/").get_data(as_text=True)
        self.assertLess(page.index("Featured this week"), page.index("Most to say this week:"))
        self.assertLess(page.index("Most to say this week:"), page.index("Most liked this week"))
        self.assertNotIn("The post with the most words published in the last 7 days.", page)
        self.assertLess(page.index("Most liked this week"), page.index("Latest post from Boki"))
        self.assertIn("Longest", page)
        self.assertNotIn('id="bokword"', page)
        games = self.client.get("/games").get_data(as_text=True)
        self.assertIn('id="bokword"', games)
        self.assertIn('href="/scores"', games)

    def test_post_of_week_uses_recent_published_posts_and_word_count(self):
        self.execute(
            "INSERT INTO posts (user_id, title, body, created_at) VALUES "
            "(?, 'Old longest', 'one two three four five six', datetime('now', '-7 days', '-1 second')), "
            "(?, 'Recent winner', '[i]one two three[/i]', datetime('now', '-6 days')), "
            "(?, 'Recent shorter', 'one two', datetime('now', '-1 day')), "
            "(?, 'Future post', 'one two three four five six seven', datetime('now', '+1 day'))",
            (self.admin_id,) * 4)
        page = self.client.get("/").get_data(as_text=True)
        section = page.split('id="longest-title"', 1)[1].split("</section>", 1)[0]
        self.assertIn("Recent winner", section)
        self.assertNotIn("Old longest", section)
        self.assertNotIn("Future post", section)
        self.execute("UPDATE posts SET created_at = datetime('now', '-8 days')")
        page = self.client.get("/").get_data(as_text=True)
        section = page.split('id="longest-title"', 1)[1].split("</section>", 1)[0]
        self.assertIn("No posts have been published in the last 7 days.", section)

    def test_explore_post_list_shows_metadata_without_body_preview(self):
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, ?, ?)",
                     (self.admin_id, "Distinctive title", "Unique preview text"))
        for path in ("/explore", "/explore?q=Distinctive"):
            page = self.client.get(path).get_data(as_text=True)
            self.assertIn("Distinctive title", page)
            self.assertNotIn("Unique preview text", page)
            title = page.index("Distinctive title")
            self.assertLess(title, page.index('href="/u/Admin"', title))
            self.assertLess(title, page.index("<time", title))
            self.assertIn("3 words", page)
            self.assertIn("0 comments", page)
        profile = self.client.get("/u/Admin").get_data(as_text=True)
        self.assertIn("Unique preview text", profile)

    def test_notification_bell_shows_unread_count_next_to_title(self):
        self.execute("INSERT INTO notifications (user_id, message, link) VALUES (?, ?, ?)",
                     (self.admin_id, "New notification", "/"))
        page = self.client.get("/").get_data(as_text=True)
        self.assertRegex(page, r'site-title.*?</a>\s*<a class="notification-bell"')
        self.assertIn('aria-label="Notifications, 1 unread"', page)
        self.assertIn('class="notification-count" aria-hidden="true">1</span>', page)
        page = self.client.get("/notifications").get_data(as_text=True)
        self.assertIn('aria-label="Notifications"', page)
        self.assertIn('aria-current="page"', page)
        self.assertNotIn('class="notification-count"', page)
        guest_page = self.blog.app.test_client().get("/").get_data(as_text=True)
        self.assertNotIn('class="notification-bell"', guest_page)

    def test_admin_icon_next_to_bell_is_only_visible_to_admins(self):
        page = self.client.get("/").get_data(as_text=True)
        self.assertRegex(page, r'(?s)class="notification-bell".*?</a>\s*<a class="admin-icon" href="/admin" aria-label="Admin"')
        header = page.split("</header>", 1)[0]
        self.assertEqual(header.count('href="/admin"'), 1)
        admin_page = self.client.get("/admin").get_data(as_text=True)
        self.assertRegex(admin_page, r'<a class="admin-icon"[^>]*aria-current="page"')
        other = self.blog.app.test_client()
        self.login(other, self.add_user("Regular"))
        self.assertNotIn('class="admin-icon"', other.get("/").get_data(as_text=True))
        self.assertEqual(other.get("/admin").status_code, 403)
        self.assertNotIn('class="admin-icon"', self.blog.app.test_client().get("/").get_data(as_text=True))

    def test_profile_follower_count_tracks_follows_and_unfollows(self):
        author = self.add_user("Author")
        follower = self.add_user("Follower")
        second = self.add_user("Second")
        writer = self.blog.app.test_client()
        reader = self.blog.app.test_client()
        other = self.blog.app.test_client()
        self.login(writer, author)
        self.login(reader, follower)
        self.login(other, second)
        self.assertIn("0 followers", writer.get("/u/Author").get_data(as_text=True))
        self.post(reader, "/u/Author/follow")
        self.assertIn("1 follower.", writer.get("/u/Author").get_data(as_text=True))
        self.assertIn("1 follower.", reader.get("/u/Author").get_data(as_text=True))
        self.post(other, "/u/Author/follow")
        self.assertIn("2 followers", writer.get("/u/Author").get_data(as_text=True))
        self.post(reader, "/u/Author/follow")
        self.assertIn("1 follower.", writer.get("/u/Author").get_data(as_text=True))
        self.assertIn("0 followers", other.get("/u/Follower").get_data(as_text=True))

    def test_follow_comment_likes_and_notifications(self):
        author = self.add_user("Author")
        follower = self.add_user("Follower")
        writer = self.blog.app.test_client()
        reader = self.blog.app.test_client()
        self.login(writer, author)
        self.login(reader, follower)
        self.post(reader, "/u/Author/follow")
        self.assertIn("Unfollow", reader.get("/u/Author").get_data(as_text=True))
        form = dict(title="New post", body="body", text_color="#123456", title_color="#123456",
                    background_color="#123456", accent_color="#123456", surface_color="#123456",
                    button_text_color="#123456")
        response = self.post(writer, "/new", **form)
        post_id = self.execute("SELECT id FROM posts WHERE title = 'New post'")[0][0]
        self.assertEqual(response.status_code, 302)
        self.assertIn("published a new post", reader.get("/notifications").get_data(as_text=True))
        self.assertEqual(self.execute("SELECT is_read FROM notifications WHERE user_id = ?", (follower,)), [(1,)])
        self.post(reader, f"/post/{post_id}/like")
        self.post(reader, f"/post/{post_id}/comments", body="hello")
        comment_id = self.execute("SELECT id FROM comments WHERE post_id = ?", (post_id,))[0][0]
        self.post(writer, f"/comment/{comment_id}/like")
        self.post(writer, f"/post/{post_id}/comments", body="reply", parent_id=str(comment_id))
        self.assertIn("liked your post", writer.get("/notifications").get_data(as_text=True))
        notifications = reader.get("/notifications").get_data(as_text=True)
        self.assertIn("commented on your post", writer.get("/notifications").get_data(as_text=True))
        self.assertIn("liked your comment", notifications)
        self.assertIn("replied to your comment", notifications)
        page = writer.get(f"/post/{post_id}").get_data(as_text=True)
        self.assertIn("Unlike (1)", page)
        self.post(writer, f"/comment/{comment_id}/like")
        self.assertEqual(self.execute("SELECT COUNT(*) FROM comment_likes"), [(0,)])
        self.post(reader, "/u/Author/follow")
        self.post(writer, "/new", **{**form, "title": "Another"})
        self.assertEqual(self.execute("SELECT COUNT(*) FROM notifications WHERE user_id = ? AND message LIKE '%published%'", (follower,)), [(1,)])
        self.assertEqual(self.post(writer, "/u/Author/follow").status_code, 400)

    def test_feature_and_new_game_notifications_only_on_changes(self):
        user = self.add_user("Player")
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Feature', 'body')", (self.admin_id,))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Feature'")[0][0]
        self.post(self.client, "/admin/featured", post_id=str(post_id))
        self.post(self.client, "/admin/featured", post_id=str(post_id))
        self.post(self.client, "/admin/bokopsaraki", answer="cat", hint="hint")
        self.post(self.client, "/admin/bokopsaraki", answer="cat", hint="different hint")
        self.post(self.client, "/admin/bokopsaraki", answer="dog", hint="hint")
        messages = self.execute("SELECT message FROM notifications WHERE user_id = ?", (user,))
        self.assertEqual(sum("featured" in m[0] for m in messages), 1)
        self.assertEqual(sum("Hidden Bok" in m[0] for m in messages), 2)

    def test_new_followers_and_own_interactions_notify_the_owner(self):
        author = self.add_user("Author")
        follower = self.add_user("Follower")
        writer = self.blog.app.test_client()
        reader = self.blog.app.test_client()
        self.login(writer, author)
        self.login(reader, follower)
        self.post(reader, "/u/Author/follow")
        self.post(reader, "/u/Author/follow")
        messages = self.execute("SELECT message, link FROM notifications WHERE user_id = ?", (author,))
        self.assertEqual(messages, [("Follower started following you.", "/u/Follower")])
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Own post', 'body')", (author,))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Own post'")[0][0]
        self.post(writer, f"/post/{post_id}/like")
        self.post(writer, f"/post/{post_id}/comments", body="Own comment")
        comment_id = self.execute("SELECT id FROM comments WHERE post_id = ?", (post_id,))[0][0]
        self.post(writer, f"/comment/{comment_id}/like")
        self.post(writer, f"/post/{post_id}/comments", body="Own reply", parent_id=str(comment_id))
        messages = [row[0] for row in self.execute(
            "SELECT message FROM notifications WHERE user_id = ?", (author,))]
        self.assertTrue(any("liked your post" in message for message in messages))
        self.assertTrue(any("commented on your post" in message for message in messages))
        self.assertTrue(any("liked your comment" in message for message in messages))
        self.assertTrue(any("replied to your comment" in message for message in messages))

    def test_new_games_and_featured_posts_notify_all_accounts(self):
        player = self.add_user("Player")
        grid = "\n".join(["ABC" + "#" * 12] + ["#" * 15] * 14)
        crossword = {"grid": grid, "clues": '{"A-0-0":"Clue"}'}
        self.post(self.client, "/admin/crossword", **crossword)
        self.post(self.client, "/admin/crossword", **crossword)
        self.post(self.client, "/admin/crossword", grid=grid, clues='{"A-0-0":"Changed clue"}')
        self.post(self.client, "/admin/crossword", grid=grid.replace("ABC", "DEF"), clues=crossword["clues"])
        self.post(self.client, "/admin/bokopsaraki", answer="cat", hint="hint")
        form = {
            f"cat{i}_{field}": value
            for i in range(1, 5)
            for field, value in [("title", f"Category {i}"),
                                 *[(f"word{j}", f"word{i}{j}") for j in range(1, 4)]]
        }
        form["wild"] = "wildcard"
        self.post(self.client, "/admin/boknections", **form)
        self.post(self.client, "/admin/boknections", **form)
        self.post(self.client, "/admin/boknections", **{**form, "wild": "newwild", "action": "publish"})
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Feature', 'body')", (self.admin_id,))
        post_id = self.execute("SELECT id FROM posts WHERE title = 'Feature'")[0][0]
        self.post(self.client, "/admin/featured", post_id=str(post_id))
        self.post(self.client, "/admin/featured", post_id=str(post_id))
        for user_id in (self.admin_id, player):
            messages = [row[0] for row in self.execute(
                "SELECT message FROM notifications WHERE user_id = ?", (user_id,))]
            self.assertEqual(sum("Bokword" in message for message in messages), 2)
            self.assertEqual(sum("Boknections" in message for message in messages), 2)
            self.assertEqual(sum("Hidden Bok" in message for message in messages), 1)
            self.assertEqual(sum("featured post" in message for message in messages), 1)

    def test_unread_notification_count_is_private_and_does_not_mark_read(self):
        user = self.add_user("Player")
        other = self.blog.app.test_client()
        self.login(other, user)
        self.execute("INSERT INTO notifications (user_id, message, link) VALUES (?, 'one', '/'), (?, 'two', '/')",
                     (self.admin_id, user))
        response = self.client.get("/notifications/unread")
        self.assertEqual(response.json, {"unread": 1})
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(other.get("/notifications/unread").json, {"unread": 1})
        self.assertNotEqual(self.blog.app.test_client().get("/notifications/unread").status_code, 200)
        self.client.get("/notifications")
        self.assertEqual(self.client.get("/notifications/unread").json, {"unread": 0})
        self.assertEqual(other.get("/notifications/unread").json, {"unread": 1})

    def test_video_links_are_validated_and_rendered(self):
        form = dict(title="Video", body="body", text_color="#123456", title_color="#123456",
                    background_color="#123456", accent_color="#123456", surface_color="#123456",
                    button_text_color="#123456")
        for value, expected in [
            ("https://youtu.be/abcdefghijk", "https://www.youtube-nocookie.com/embed/abcdefghijk"),
            ("https://vimeo.com/123", "https://player.vimeo.com/video/123"),
            ("https://example.com/movie.webm", "https://example.com/movie.webm"),
        ]:
            response = self.post(self.client, "/new", **form, video_url=value)
            self.assertEqual(response.status_code, 302)
            self.assertIn(expected, self.client.get(response.location).get_data(as_text=True))
        response = self.post(self.client, "/new", **form, video_url="https://youtube.com.evil.test/watch?v=abcdefghijk")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Use a YouTube, Vimeo", response.get_data(as_text=True))
        self.assertEqual(self.execute("SELECT COUNT(*) FROM posts WHERE title = 'Video'"), [(3,)])

    def test_drafts_are_private_and_can_be_published_with_saved_image(self):
        self.client.get("/new")
        draft_id = self.execute("SELECT id FROM post_drafts WHERE user_id = ?", (self.admin_id,))[0][0]
        fields = dict(title="Unfinished", body=" ".join(["word"] * 20), video_url="https://youtu.be/abcdefghijk",
                      text_color="#123456", title_color="#123456", background_color="#123456",
                      accent_color="#123456", surface_color="#123456", button_text_color="#123456")
        response = self.client.post(
            f"/draft/{draft_id}/save", data={"csrf_token": "test-csrf", **fields,
                                             "image": (io.BytesIO(b"GIF89atest"), "draft.gif")},
            headers={"Accept": "application/json"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json["has_image"])
        image = self.execute("SELECT image FROM post_drafts WHERE id = ?", (draft_id,))[0][0]
        self.assertEqual(self.client.get(f"/uploads/{image}").status_code, 404)
        response = self.client.get(f"/draft/{draft_id}/image")
        self.assertEqual(response.status_code, 200)
        response.close()
        self.assertIn("Unfinished", self.client.get("/drafts").get_data(as_text=True))
        self.assertEqual(self.execute("SELECT COUNT(*) FROM posts WHERE title = 'Unfinished'"), [(0,)])

        other = self.blog.app.test_client()
        self.login(other, self.add_user("Other"))
        for path in (f"/draft/{draft_id}", f"/draft/{draft_id}/image"):
            self.assertEqual(other.get(path).status_code, 404)
        self.assertEqual(self.post(other, f"/draft/{draft_id}/save", **fields).status_code, 404)
        self.assertEqual(self.post(other, f"/draft/{draft_id}/delete").status_code, 404)
        self.assertNotIn("Unfinished", other.get("/drafts").get_data(as_text=True))

        failed_save = self.post(self.client, f"/draft/{draft_id}/save", **fields,
                                image=(io.BytesIO(b"not an image"), "invalid.gif"))
        self.assertEqual(failed_save.status_code, 400)
        self.assertIn("Upload a PNG, JPEG, GIF or WebP image.", failed_save.get_data(as_text=True))
        self.assertIn('value="Unfinished"', failed_save.get_data(as_text=True))
        self.assertEqual(self.execute("SELECT image FROM post_drafts WHERE id = ?", (draft_id,)), [(image,)])

        invalid = self.post(self.client, "/new", draft_id=str(draft_id), **{**fields, "body": ""})
        self.assertEqual(invalid.status_code, 200)
        self.assertIn("The post body cannot be empty.", invalid.get_data(as_text=True))
        self.assertEqual(self.execute("SELECT COUNT(*) FROM post_drafts WHERE id = ?", (draft_id,)), [(1,)])
        fields["body"] = "Finished post"
        published = self.post(self.client, "/new", draft_id=str(draft_id), **fields)
        self.assertEqual(published.status_code, 302)
        self.assertEqual(self.execute("SELECT COUNT(*) FROM post_drafts WHERE id = ?", (draft_id,)), [(0,)])
        self.assertEqual(self.execute("SELECT image FROM posts WHERE title = 'Unfinished'"), [(image,)])
        response = self.client.get(f"/uploads/{image}")
        self.assertEqual(response.status_code, 200)
        response.close()
        self.assertIn("Finished post", self.client.get(published.location).get_data(as_text=True))

    def test_draft_replacement_deletion_and_account_removal_clean_up_images(self):
        self.client.get("/new")
        draft_id = self.execute("SELECT id FROM post_drafts WHERE user_id = ?", (self.admin_id,))[0][0]
        fields = dict(title="", body=" ".join(["word"] * 20), video_url="", text_color="#2E2836", title_color="#2E2836",
                      background_color="#D9DD92", accent_color="#6A2E35", surface_color="#D3BE7A",
                      button_text_color="#D9DD92")
        self.post(self.client, f"/draft/{draft_id}/save", **fields,
                  image=(io.BytesIO(b"GIF89afirst"), "first.gif"))
        first = self.execute("SELECT image FROM post_drafts WHERE id = ?", (draft_id,))[0][0]
        self.post(self.client, f"/draft/{draft_id}/save", **fields,
                  image=(io.BytesIO(b"GIF89asecond"), "second.gif"))
        second = self.execute("SELECT image FROM post_drafts WHERE id = ?", (draft_id,))[0][0]
        self.assertFalse((Path(self.blog.UPLOAD_DIR) / first).exists())
        self.assertTrue((Path(self.blog.UPLOAD_DIR) / second).exists())
        self.post(self.client, f"/draft/{draft_id}/delete")
        self.assertFalse((Path(self.blog.UPLOAD_DIR) / second).exists())

        self.client.get("/new")
        next_id = self.execute("SELECT id FROM post_drafts WHERE user_id = ?", (self.admin_id,))[0][0]
        self.assertGreater(next_id, draft_id)
        self.post(self.client, f"/draft/{next_id}/save", **fields,
                  image=(io.BytesIO(b"GIF89athird"), "third.gif"))
        third = self.execute("SELECT image FROM post_drafts WHERE id = ?", (next_id,))[0][0]
        with self.blog.app.test_request_context():
            self.blog.remove_user_account(self.admin_id, None)
        self.assertFalse((Path(self.blog.UPLOAD_DIR) / third).exists())
        self.assertEqual(self.execute("SELECT COUNT(*) FROM post_drafts"), [(0,)])

    def test_draft_word_minimum_tabs_and_short_post_publication(self):
        page = self.client.get("/new").get_data(as_text=True)
        self.assertIn('aria-label="Write"', page)
        self.assertRegex(page, r'href="/new"\s+aria-current="page"')
        draft_id = self.execute("SELECT id FROM post_drafts WHERE user_id = ?", (self.admin_id,))[0][0]
        drafts_page = self.client.get("/drafts").get_data(as_text=True)
        self.assertRegex(drafts_page, r'href="/drafts"\s+aria-current="page"')
        self.assertRegex(drafts_page, rf'<li hidden data-local-draft="{draft_id}"')
        fields = dict(title="Threshold", body=" ".join(["word"] * 19) + " [b][/b]", video_url="",
                      text_color="#2E2836", title_color="#2E2836", background_color="#D9DD92",
                      accent_color="#6A2E35", surface_color="#D3BE7A", button_text_color="#D9DD92")
        response = self.post(self.client, f"/draft/{draft_id}/save", **fields)
        self.assertEqual(response.status_code, 400)
        self.assertIn("at least 20 words", response.get_data(as_text=True))
        self.assertEqual(self.execute("SELECT body, saved FROM post_drafts WHERE id = ?", (draft_id,)), [("", 0)])
        fields["body"] = "[b]" + " ".join(["word"] * 20) + "[/b]"
        self.assertEqual(self.post(self.client, f"/draft/{draft_id}/save", **fields).status_code, 302)
        self.assertNotRegex(self.client.get("/drafts").get_data(as_text=True),
                            rf'<li hidden data-local-draft="{draft_id}"')
        saved_body = fields["body"]
        fields["body"] = "short"
        self.assertEqual(self.post(self.client, f"/draft/{draft_id}/save", **fields).status_code, 400)
        self.assertEqual(self.execute("SELECT body, saved FROM post_drafts WHERE id = ?", (draft_id,)), [(saved_body, 1)])
        published = self.post(self.client, "/new", draft_id=str(draft_id), **fields)
        self.assertEqual(published.status_code, 302)
        self.assertIn("short", self.client.get(published.location).get_data(as_text=True))

    def test_gif_attachments_work_for_posts_and_comments(self):
        form = dict(title="GIF post", body="body", text_color="#123456", title_color="#123456",
                    background_color="#123456", accent_color="#123456", surface_color="#123456",
                    button_text_color="#123456")
        response = self.post(self.client, "/new", **form, image=(io.BytesIO(b"GIF89atest"), "animation.gif"))
        self.assertEqual(response.status_code, 302)
        post_id = self.execute("SELECT id FROM posts WHERE title = 'GIF post'")[0][0]
        self.post(self.client, f"/post/{post_id}/comments", body="",
                  image=(io.BytesIO(b"GIF89atest"), "comment.gif"))
        page = self.client.get(f"/post/{post_id}").get_data(as_text=True)
        self.assertIn("Image for GIF post", page)
        self.assertIn("Image attached to comment", page)
        self.assertTrue(self.execute("SELECT image FROM comments WHERE post_id = ?", (post_id,))[0][0].endswith(".gif"))

    def test_crossword_edits_keep_per_user_inputs_until_reset(self):
        player = self.add_user("Player")
        solver = self.add_user("Solver")
        first = self.blog.app.test_client()
        second = self.blog.app.test_client()
        self.login(first, player)
        self.login(second, solver)
        def publish(row, clue):
            grid = "\n".join([row + "#" * (15 - len(row))] + ["#" * 15] * 14)
            return self.post(self.client, "/admin/crossword", grid=grid,
                             clues=json.dumps({"A-0-0": clue}))

        publish("ABC", "Clue")
        self.post(first, "/crossword/progress", version="1", answers=json.dumps({"0": "A", "1": "B", "2": "C"}))
        guess = "ABC" + "#" * 222
        response = second.post("/crossword/solve", data={"csrf_token": "test-csrf",
                               "version": "1", "guess": guess}, headers={"Accept": "application/json"})
        self.assertTrue(response.json["solved"])
        publish("AB#", "Revised")
        self.assertEqual(self.execute("SELECT version FROM crossword_state"), [(1,)])
        self.assertIn('"2": "C"', first.get("/games").get_data(as_text=True))
        revised = "AB" + "#" * 223
        self.assertEqual(self.execute(
            "SELECT guess FROM crossword_completions WHERE user_id = ?", (solver,)), [(revised,)])
        page = second.get("/games").get_data(as_text=True)
        self.assertIn("Puzzle solved!!", page)
        self.assertNotIn("Check answers", page)
        self.assertNotIn("data-crossword-cell=", page)
        response = second.post("/crossword/solve", data={"csrf_token": "test-csrf",
                               "version": "1", "guess": revised}, headers={"Accept": "application/json"})
        self.assertEqual(response.status_code, 409)
        self.assertIn("already solved", response.json["error"])
        self.assertEqual(self.post(second, "/crossword/progress", version="1", answers='{"0":"Z"}').status_code, 409)
        self.assertEqual(self.execute("SELECT bokword_victories FROM users WHERE id = ?", (solver,)), [(1,)])
        self.post(self.client, "/admin/crossword/archive")
        archived = second.get("/bokword-archive/1").get_data(as_text=True)
        self.assertIn("Archive victory earned", archived)
        self.assertIn("Solved!", archived)
        self.assertNotIn("Check answers", archived)
        self.post(first, "/crossword/progress", version="1", answers=json.dumps({"0": "A"}))
        stored = json.loads(self.execute("SELECT answers FROM crossword_progress WHERE user_id = ?", (player,))[0][0])
        self.assertEqual(stored, {"0": "A", "2": "C"})
        publish("ABC", "Restored")
        self.assertIn('"2": "C"', first.get("/games").get_data(as_text=True))
        self.post(first, "/crossword/progress", version="1", answers='{"0":"A"}', displayed="[0, 1]")
        self.assertEqual(json.loads(self.execute(
            "SELECT answers FROM crossword_progress WHERE user_id = ?", (player,))[0][0]),
            {"0": "A", "2": "C"})
        self.assertEqual(self.execute("SELECT bokword_victories FROM users WHERE id = ?", (solver,)), [(1,)])
        self.post(self.client, "/admin/crossword/reset")
        self.assertFalse(self.execute("SELECT * FROM crossword_progress"))
        publish("ABC", "New")
        self.assertEqual(self.post(first, "/crossword/progress", version="1", answers='{"0":"A"}').status_code, 409)
        self.assertEqual(self.post(second, "/crossword/solve", version="1", guess=guess).status_code, 409)
        self.assertEqual(self.post(second, "/crossword/solve", version="2", guess=guess).status_code, 302)
        self.assertEqual(self.execute("SELECT bokword_victories FROM users WHERE id = ?", (solver,)), [(2,)])

    def test_crossword_edit_preserves_legacy_completion_and_reveals_changed_solution(self):
        solver = self.add_user("LegacySolver", word=1)
        grid = "\n".join(["ABC" + "#" * 12] + ["#" * 15] * 14)
        self.post(self.client, "/admin/crossword", grid=grid, clues='{"A-0-0":"Clue"}')
        self.execute("INSERT INTO crossword_completions (user_id, puzzle_version) VALUES (?, 1)", (solver,))
        changed = "\n".join(["ABD" + "#" * 12] + ["#" * 15] * 14)
        self.post(self.client, "/admin/crossword", grid=changed, clues='{"A-0-0":"Clue"}')
        client = self.blog.app.test_client()
        self.login(client, solver)
        page = client.get("/games").get_data(as_text=True)
        self.assertIn("Puzzle solved!!", page)
        self.assertNotIn("Check answers", page)
        self.assertRegex(page, r'data-crossword-square="2"[\s\S]*?<span aria-hidden="true">D</span>')
        self.assertEqual(self.execute(
            "SELECT guess FROM crossword_completions WHERE user_id = ?", (solver,)), [("ABD" + "#" * 222,)])

    def test_crossword_existing_mismatched_completion_stays_solved_and_archives(self):
        solver = self.add_user("PreviouslySolved", word=1)
        grid = "\n".join(["ABD" + "#" * 12] + ["#" * 15] * 14)
        self.post(self.client, "/admin/crossword", grid=grid, clues='{"A-0-0":"Clue"}')
        self.execute("INSERT INTO crossword_completions (user_id, puzzle_version, guess) VALUES (?, 1, ?)",
                     (solver, "ABC" + "#" * 222))
        client = self.blog.app.test_client()
        self.login(client, solver)
        page = client.get("/games").get_data(as_text=True)
        self.assertIn("Puzzle solved!!", page)
        self.assertNotIn("Check answers", page)
        self.assertRegex(page, r'data-crossword-square="2"[\s\S]*?<span aria-hidden="true">D</span>')
        self.post(self.client, "/admin/crossword/archive")
        page = client.get("/bokword-archive/1").get_data(as_text=True)
        self.assertIn("Solved!", page)
        self.assertIn("Archive victory earned", page)
        self.assertRegex(page, r'data-crossword-square="2"[\s\S]*?<span aria-hidden="true">D</span>')

    def test_hidden_bok_players_choose_available_hint_independently(self):
        player = self.add_user("Player")
        other_player = self.add_user("OtherPlayer")
        client = self.blog.app.test_client()
        other = self.blog.app.test_client()
        self.login(client, player)
        self.login(other, other_player)
        primary = "[b]First[/b] [u]hint[/u]"
        alternate = "[i]Second[/i] [s]hint[/s] <script>bad</script>"
        self.post(self.client, "/admin/bokopsaraki", answer="Answer", hint=primary, alternate_hint=alternate)
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="1")
        self.post(client, "/bokopsaraki/play", version="1", action="save", answer="An")
        page = client.get("/games").get_data(as_text=True)
        self.assertIn("<strong>First</strong> <u>hint</u>", page)
        self.assertNotIn("<em>Second</em>", page)
        self.assertNotIn("data-hidden-hint-form", page)
        self.assertEqual(self.post(client, "/hidden-bok/hint", version="1", enabled="1").status_code, 409)
        self.assertEqual(self.post(client, "/admin/hidden-bok/hint").status_code, 403)
        self.post(self.client, "/admin/hidden-bok/hint")
        page = client.get("/games").get_data(as_text=True)
        self.assertIn("<em>Second</em> <s>hint</s> &lt;script&gt;bad&lt;/script&gt;", page)
        self.assertRegex(page, r'data-alternate-hint\s+hidden')
        self.assertEqual(self.post(client, "/hidden-bok/hint", version="1", enabled="1").status_code, 302)
        page = client.get("/games").get_data(as_text=True)
        self.assertRegex(page, r'data-primary-hint\s+hidden')
        self.assertRegex(other.get("/games").get_data(as_text=True), r'data-alternate-hint\s+hidden')
        self.assertIn('value="A"', page)
        self.assertEqual(self.execute("SELECT version FROM hidden_bok_state"), [(1,)])
        self.post(self.client, "/admin/hidden-bok/hint")
        page = client.get("/games").get_data(as_text=True)
        self.assertIn("<strong>First</strong>", page)
        self.assertNotIn("<em>Second</em>", page)
        self.assertEqual(self.post(client, "/hidden-bok/hint", version="1", enabled="1").status_code, 409)
        self.post(self.client, "/admin/hidden-bok/hint")
        self.assertRegex(client.get("/games").get_data(as_text=True), r'data-primary-hint\s+hidden')
        response = client.post("/hidden-bok/hint", data={"csrf_token": "test-csrf",
                               "version": "1", "enabled": "0"}, headers={"Accept": "application/json"})
        self.assertEqual(response.json, {"enabled": False})
        self.assertRegex(client.get("/games").get_data(as_text=True), r'data-alternate-hint\s+hidden')
        self.assertEqual(self.post(client, "/hidden-bok/hint", version="1", enabled="invalid").status_code, 400)
        self.assertEqual(self.post(client, "/hidden-bok/hint", version="2", enabled="1").status_code, 409)
        self.post(self.client, "/admin/bokopsaraki", answer="Answer", hint="Changed", alternate_hint=alternate)
        self.assertEqual(self.execute("SELECT version FROM hidden_bok_state"), [(1,)])
        self.assertTrue(self.execute("SELECT * FROM hidden_bok_progress WHERE user_id = ?", (player,)))
        self.post(self.client, "/admin/bokopsaraki", answer="Next", hint="Next clue")
        self.assertEqual(self.execute("SELECT hint FROM hidden_bok_archive"), [("Changed",)])
        self.assertIn("<p>Changed</p>", client.get("/hidden-bok-archive/1").get_data(as_text=True))

    def test_hidden_bok_migrates_existing_hint_availability(self):
        self.execute("ALTER TABLE hidden_bok_state ADD COLUMN show_alternate_hint INTEGER NOT NULL DEFAULT 0")
        self.execute("ALTER TABLE hidden_bok_state DROP COLUMN alternate_hint_available")
        self.execute("INSERT INTO hidden_bok_state (id, answer, hint, alternate_hint, show_alternate_hint) "
                     "VALUES (1, 'Answer', 'Primary', 'Alternate', 1)")
        self.blog._schema_checked.clear()
        with patch.dict(os.environ, {"SIGNUP_PASSWORD": "test-signup-password"}):
            self.blog.migrate_db()
        self.assertEqual(self.execute("SELECT alternate_hint_available FROM hidden_bok_state"), [(1,)])

    def test_hidden_bok_unicode_and_archive_lifecycle(self):
        player = self.add_user("Player")
        client = self.blog.app.test_client()
        self.login(client, player)
        answer = "Γάτα A1! 👩‍👩‍👧‍👦"
        hint = "First paragraph.\n\n" + "Long hint. " * 100
        self.assertEqual(self.post(client, "/admin/bokopsaraki", answer=answer, hint=hint).status_code, 403)
        self.post(self.client, "/admin/bokopsaraki", answer=answer, hint=hint)
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="1")
        page = client.get("/games").get_data(as_text=True)
        self.assertNotIn(answer, page)
        self.assertIn("<p>First paragraph.</p><p>" + ("Long hint. " * 100).strip() + "</p>", page)
        self.assertEqual(page.count("data-hidden-square"), 8)
        self.post(client, "/bokopsaraki/play", version="1", action="save", answer="Γά")
        page = client.get("/games").get_data(as_text=True)
        self.assertIn('value="Γ"', page)
        self.assertIn('value="ά"', page)
        result = self.post(client, "/bokopsaraki/play", version="1", action="check",
                           answer="γάτα  a1! 👩‍👩‍👧‍👦")
        self.assertTrue(result.json["solved"])
        self.post(client, "/bokopsaraki/play", version="1", action="check", answer=answer)
        self.assertEqual(self.execute("SELECT bokopsaraki_victories FROM users WHERE id = ?", (player,)), [(1,)])
        self.assertIn("Solved the current Hidden Bok", client.get("/u/Player").get_data(as_text=True))
        self.post(self.client, "/admin/bokopsaraki", answer="Next", hint="Next hint")
        self.assertEqual(self.post(client, "/bokopsaraki/play", version="1", action="save", answer="old").status_code, 409)
        self.assertEqual(json.loads(self.execute("SELECT victors FROM hidden_bok_archive")[0][0]), ["Player"])
        page = client.get("/hidden-bok-archive/1").get_data(as_text=True)
        self.assertNotIn(answer, page)
        self.post(client, "/archive/hidden-bok/1/progress", state=json.dumps("Γά"))
        self.assertIn('value="Γ"', client.get("/hidden-bok-archive/1").get_data(as_text=True))
        self.assertTrue(self.post(client, "/hidden-bok-archive/1/check", answer=answer).json["solved"])
        self.post(client, "/archive/hidden-bok/1/reset")
        page = client.get("/hidden-bok-archive/1").get_data(as_text=True)
        self.assertIn("Archive victory earned", page)
        self.assertIn('value=""', page)
        self.assertEqual(self.execute("SELECT bokopsaraki_victories FROM users WHERE id = ?", (player,)), [(1,)])

    def test_hidden_bok_cells_preserve_gaps_and_unicode_in_current_and_archive(self):
        player = self.add_user("Player")
        client = self.blog.app.test_client()
        self.login(client, player)
        answer = "A👩‍👩‍👧‍👦 Γ!"
        self.post(self.client, "/admin/bokopsaraki", answer=answer, hint="A clue")
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="1")
        cells = [["", "👩‍👩‍👧‍👦"], ["Γ", ""]]
        self.assertEqual(self.post(client, "/bokopsaraki/play", version="1", action="save",
                                   cells=json.dumps(cells)).status_code, 200)
        page = client.get("/games").get_data(as_text=True)
        fields = re.findall(r'<input type="text" value="([^"]*)"[^>]*data-hidden-square', page)
        self.assertEqual(fields, ["", "👩‍👩‍👧‍👦", "Γ", ""])
        self.assertNotIn('name="answer"', page)
        self.assertFalse(self.post(client, "/bokopsaraki/play", version="1", action="check",
                                   cells=json.dumps(cells)).json["solved"])
        self.assertEqual(self.post(client, "/bokopsaraki/play", version="1", action="save",
                                   cells=json.dumps([["AB", ""], ["", ""]])).status_code, 400)
        self.post(self.client, "/admin/bokopsaraki", answer="Next", hint="Next clue")
        self.assertEqual(self.post(client, "/archive/hidden-bok/1/progress",
                                   state=json.dumps(cells)).status_code, 200)
        page = client.get("/hidden-bok-archive/1").get_data(as_text=True)
        self.assertEqual(re.findall(r'<input type="text" value="([^"]*)"[^>]*data-hidden-square', page),
                         ["", "👩‍👩‍👧‍👦", "Γ", ""])
        solved = [["A", "👩‍👩‍👧‍👦"], ["Γ", "!"]]
        self.assertTrue(self.post(client, "/hidden-bok-archive/1/check", cells=json.dumps(solved)).json["solved"])
        self.post(client, "/archive/hidden-bok/1/reset")
        page = client.get("/hidden-bok-archive/1").get_data(as_text=True)
        self.assertIn("Archive victory earned", page)
        self.assertEqual(re.findall(r'<input type="text" value="([^"]*)"[^>]*data-hidden-square', page),
                         ["", "", "", ""])

    def test_hidden_bok_incorrect_checks_keep_correct_characters_in_live_and_archive(self):
        answer = "ΓάA 👩‍👩‍👧‍👦!"
        attempt = [["γ", "α\u0301", "X"], ["👩‍👩‍👧‍👦", "?"]]
        kept = [["γ", "α\u0301", ""], ["👩‍👩‍👧‍👦", ""]]
        player = self.add_user("Player")
        client = self.blog.app.test_client()
        self.login(client, player)
        self.post(self.client, "/admin/bokopsaraki", answer=answer, hint="A clue")
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="1")
        self.post(client, "/bokopsaraki/play", version="1", action="save", cells=json.dumps(attempt))
        self.assertEqual(json.loads(self.execute(
            "SELECT cells FROM hidden_bok_progress WHERE user_id = ?", (player,))[0][0]), attempt)
        result = self.post(client, "/bokopsaraki/play", version="1", action="check",
                           cells=json.dumps(attempt))
        self.assertFalse(result.json["solved"])
        self.assertEqual(result.json["cells"], kept)
        self.assertEqual(json.loads(self.execute(
            "SELECT cells FROM hidden_bok_progress WHERE user_id = ?", (player,))[0][0]), kept)
        page = client.get("/games").get_data(as_text=True)
        self.assertEqual(re.findall(r'<input type="text" value="([^"]*)"[^>]*data-hidden-square', page),
                         ["γ", "α\u0301", "", "👩‍👩‍👧‍👦", ""])
        self.assertEqual(self.execute("SELECT bokopsaraki_victories FROM users WHERE id = ?", (player,)), [(0,)])
        wrong_accent = [["γ", "α", "a"], ["👩‍👩‍👧‍👦", "!"]]
        result = self.post(client, "/bokopsaraki/play", version="1", action="check",
                           cells=json.dumps(wrong_accent))
        self.assertEqual(result.json["cells"], [["γ", "", "a"], ["👩‍👩‍👧‍👦", "!"]])

        self.post(self.client, "/admin/bokopsaraki", answer="Next", hint="Next clue")
        result = self.post(client, "/hidden-bok-archive/1/check", cells=json.dumps(attempt))
        self.assertFalse(result.json["solved"])
        self.assertEqual(result.json["cells"], kept)
        page = client.get("/hidden-bok-archive/1").get_data(as_text=True)
        self.assertEqual(re.findall(r'<input type="text" value="([^"]*)"[^>]*data-hidden-square', page),
                         ["γ", "α\u0301", "", "👩‍👩‍👧‍👦", ""])
        solved = [["γ", "α\u0301", "a"], ["👩‍👩‍👧‍👦", "!"]]
        self.assertTrue(self.post(client, "/hidden-bok-archive/1/check",
                                  cells=json.dumps(solved)).json["solved"])

    def test_hidden_bok_cell_migration_preserves_existing_progress(self):
        self.post(self.client, "/admin/bokopsaraki", answer="AB", hint="A clue")
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="1")
        self.execute("ALTER TABLE hidden_bok_progress DROP COLUMN cells")
        self.execute("INSERT INTO hidden_bok_progress (user_id, puzzle_version, answer) VALUES (?, 1, 'A')",
                     (self.admin_id,))
        self.blog.migrate_db()
        page = self.client.get("/games").get_data(as_text=True)
        self.assertEqual(re.findall(r'<input type="text" value="([^"]*)"[^>]*data-hidden-square', page),
                         ["A", ""])

    def test_archive_progress_and_wins_survive_reset_without_affecting_scores(self):
        player = self.add_user("Player")
        client = self.blog.app.test_client()
        self.login(client, player)
        solution = "AB" + "#" * 223
        self.execute("INSERT INTO bokword_archive (solution, clues) VALUES (?, ?)",
                     (solution, json.dumps({"A-0-0": "A clue"})))
        self.post(client, "/archive/bokword/1/progress", answers=json.dumps({"0": "A"}))
        page = client.get("/bokword-archive/1").get_data(as_text=True)
        self.assertIn('data-saved-answers=', page)
        self.assertIn('"0": "A"', page)
        self.assertTrue(self.post(client, "/bokword-archive/1/check", guess=solution).json["solved"])
        self.assertIn("Archive victory earned", client.get("/bokword-archive/1").get_data(as_text=True))
        self.post(client, "/archive/bokword/1/reset")
        page = client.get("/bokword-archive/1").get_data(as_text=True)
        self.assertIn("Archive victory earned", page)
        self.assertIn('data-crossword-cell="0"', page)

        puzzle = {"categories": [{"title": f"Secret {i}", "words": [f"w{i}{j}" for j in range(3)]}
                                 for i in range(4)], "wild": "wild"}
        self.execute("INSERT INTO boknections_archive (puzzle) VALUES (?)", (json.dumps(puzzle),))
        page = client.get("/boknections-archive/1").get_data(as_text=True)
        self.assertNotIn("Secret 0", page)
        placement = {"groups": [["w00", None, "w02"]], "wild": None}
        self.post(client, "/archive/boknections/1/progress", state=json.dumps(placement))
        self.assertIn("w02", client.get("/boknections-archive/1").get_data(as_text=True))
        check = {"groups": [c["words"] for c in puzzle["categories"]], "wild": "wild"}
        self.assertTrue(self.post(client, "/boknections-archive/1/check", placement=json.dumps(check)).json["solved"])
        self.post(client, "/archive/boknections/1/reset")
        page = client.get("/boknections-archive/1").get_data(as_text=True)
        self.assertIn("Archive victory earned", page)
        self.assertNotIn("Secret 0", page)
        self.assertEqual(self.execute("SELECT bokword_victories, boknections_victories FROM users WHERE id = ?",
                                      (player,)), [(0, 0)])
        self.assertEqual(self.execute("SELECT COUNT(*) FROM archive_progress WHERE user_id = ? AND won = 1",
                                      (player,)), [(2,)])

    def test_boknections_archive_keeps_unfinished_slots_after_a_check(self):
        player = self.add_user("Player")
        client = self.blog.app.test_client()
        self.login(client, player)
        puzzle = {"categories": [{"title": f"Group {i}", "words": [f"w{i}{j}" for j in range(3)]}
                                 for i in range(4)], "wild": "wild"}
        self.execute("INSERT INTO boknections_archive (puzzle) VALUES (?)", (json.dumps(puzzle),))
        placement = {"groups": [puzzle["categories"][0]["words"], [None, None, None],
                                [None, "w11", None], [None, None, None]], "wild": None}
        self.post(client, "/archive/boknections/1/progress", state=json.dumps(placement))
        result = self.post(client, "/boknections-archive/1/check",
                           placement=json.dumps({"groups": [puzzle["categories"][0]["words"]], "wild": None}))
        self.assertEqual(result.json["correct"], 1)
        state = json.loads(self.execute("SELECT state FROM archive_progress WHERE user_id = ?", (player,))[0][0])
        self.assertEqual(state["placement"]["groups"], placement["groups"][1:])
        self.assertEqual(state["attempts_used"], 1)

    def test_games_page_order_with_both_games_enabled(self):
        self.post(self.client, "/admin/bokopsaraki", answer="γάτα", hint="A cat")
        self.post(self.client, "/admin/bokopsaraki/toggle", enabled="1")
        self.post(self.client, "/admin/boknections/toggle", enabled="1")
        page = self.client.get("/games").get_data(as_text=True)
        self.assertIn('>Wild Card Boknections</h2>', page)
        self.assertIn('>Hidden Bok</h2>', page)
        self.assertIn('<section class="bokword" id="bokword" aria-labelledby="bokword-title">', page)
        self.assertIn('<section class="boknections" id="boknections"', page)
        self.assertIn('<section class="boknections" id="bokopsaraki"', page)
        self.assertLess(page.index('aria-labelledby="bokword-title"'), page.index('id="boknections"'))
        self.assertLess(page.index('id="boknections"'), page.index('id="bokopsaraki"'))

    def test_self_deletion_reuses_cleanup_and_real_login_works(self):
        target_id = self.add_user("Target", avatar="avatar.png")
        (Path(self.blog.UPLOAD_DIR) / "avatar.png").write_bytes(b"image")
        self.execute("INSERT INTO settings (key, value) VALUES ('guest_author_bokword', ?)",
                     (str(target_id),))
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'Self post', 'self body')", (target_id,))
        post_id = self.execute("SELECT id FROM posts WHERE user_id = ?", (target_id,))[0][0]
        self.execute("INSERT INTO comments (user_id, post_id, body) VALUES (?, ?, 'self comment')",
                     (target_id, post_id))
        target_client = self.blog.app.test_client()
        target_client.get("/login")
        with target_client.session_transaction() as session:
            csrf = session["csrf"]
        response = target_client.post("/login", data={
            "csrf_token": csrf, "username": "Target", "password": "test-password"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(target_client.get("/explore").status_code, 200)
        with target_client.session_transaction() as session:
            csrf = session["csrf"]
        response = target_client.post("/settings/delete", data={
            "csrf_token": csrf, "current_password": "test-password"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.execute("SELECT id FROM users WHERE id = ?", (target_id,)))
        self.assertEqual(self.execute("SELECT body FROM posts WHERE id = ?", (post_id,)),
                         [("self body\n\nOriginally by Target",)])
        self.assertEqual(self.execute(
            "SELECT u.username FROM comments c JOIN users u ON u.id = c.user_id WHERE c.post_id = ?",
            (post_id,)), [("Coward",)])
        self.assertEqual(self.execute("SELECT body FROM comments WHERE post_id = ?", (post_id,)),
                         [("self comment\n\nOriginally by Target",)])
        self.assertFalse(self.execute("SELECT key FROM settings WHERE key = 'guest_author_bokword'"))
        self.assertFalse((Path(self.blog.UPLOAD_DIR) / "avatar.png").exists())
        self.assertEqual(target_client.get("/explore").status_code, 302)

    def test_coward_cannot_log_in_or_use_existing_session(self):
        coward_id = self.execute("SELECT id FROM users WHERE username = 'Coward'")[0][0]
        client = self.blog.app.test_client()
        client.get("/login")
        with client.session_transaction() as session:
            csrf = session["csrf"]
        response = client.post("/login", data={
            "csrf_token": csrf, "username": "Coward", "password": "IDELETECOMMENT"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(client.get("/explore").status_code, 302)
        self.login(client, coward_id)
        self.assertEqual(client.get("/explore").status_code, 302)

    def test_existing_deleted_comment_placeholders_remain_deleted_after_migration(self):
        coward_id = self.execute("SELECT id FROM users WHERE username = 'Coward'")[0][0]
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'post', 'body')", (self.admin_id,))
        post_id = self.execute("SELECT id FROM posts")[0][0]
        self.execute("ALTER TABLE comments DROP COLUMN is_deleted")
        self.execute("INSERT INTO comments (user_id, post_id, body) VALUES (?, ?, 'I deleted my comment')",
                     (coward_id, post_id))
        comment_id = self.execute("SELECT id FROM comments")[0][0]
        self.execute("INSERT INTO comments (user_id, post_id, body, parent_id) VALUES (?, ?, 'reply', ?)",
                     (self.admin_id, post_id, comment_id))
        reply_id = self.execute("SELECT id FROM comments WHERE parent_id = ?", (comment_id,))[0][0]
        self.blog.migrate_db()
        self.assertEqual(self.execute("SELECT is_deleted FROM comments WHERE id = ?", (comment_id,)), [(1,)])
        self.assertEqual(self.post(self.client, f"/comment/{comment_id}/edit", body="changed").status_code, 403)
        self.assertEqual(self.post(self.client, f"/comment/{reply_id}/delete").status_code, 302)
        self.assertFalse(self.execute("SELECT id FROM comments WHERE id = ?", (comment_id,)))

    def test_transfer_rolls_back_if_account_deletion_fails(self):
        target_id = self.add_user("Target", avatar="avatar.png")
        (Path(self.blog.UPLOAD_DIR) / "avatar.png").write_bytes(b"image")
        self.execute("INSERT INTO posts (user_id, title, body) VALUES (?, 'title', 'body')", (target_id,))
        self.execute("INSERT INTO comments (user_id, post_id, body) SELECT ?, id, 'comment' FROM posts",
                     (target_id,))
        self.execute(
            "CREATE TRIGGER reject_user_deletion BEFORE DELETE ON users "
            "BEGIN SELECT RAISE(ABORT, 'delete failed'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.post(self.client, "/admin/users/delete", user_id=str(target_id),
                      confirm_username="Target", current_password="test-password")
        self.assertEqual(self.execute("SELECT user_id, body FROM posts"), [(target_id, "body")])
        self.assertEqual(self.execute("SELECT user_id, body FROM comments"), [(target_id, "comment")])
        self.assertTrue(self.execute("SELECT id FROM users WHERE id = ?", (target_id,)))
        self.assertTrue((Path(self.blog.UPLOAD_DIR) / "avatar.png").exists())


if __name__ == "__main__":
    unittest.main()
