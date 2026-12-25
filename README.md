# Boki.blog

A small multi-user blog built with Flask and SQLite.

## Features

- Accounts with a username and password. Email addresses are not collected.
- Account settings for profile pictures, a short bio, username and password changes,
  account deletion and custom profile colors.
- The sign-up page is locked behind a signup password that only the admin knows.
- Home page: the featured post, "Most to say this week" (the most words published
  in the last 7 days), the 4 most liked posts of the last 7 days, and the latest
  post by an admin, in that order. Post excerpts retain their text formatting.
- Games page: Bokword, Boknections and Hidden Bok, plus a link to Scores.
- Boki's calendar: admins can grant or remove calendar access on a user's profile.
  Admins and granted users can view the calendar and add multiple formatted
  entries per day. Today's date is highlighted, and its entry titles (using the
  server's date) are shown above the calendar; on small screens,
  dots mark days with entries. Users can edit or delete their own entries; admins
  can manage all entries.
  Admin-controlled game visibility still applies.
- Explore page: search posts (title, text, author) and users, or browse posts and
  users with independent pagination. Results appear side by side on larger screens
  and stack on mobile. When both are shown, the users page size is fitted to the
  posts list where possible. Posts can be sorted by newest or most liked.
- Write, edit and delete your own posts. Select text in the visual post editor
  and use the formatting buttons or choose a font. The preview shows the same
  formatting. The default font is Literata and the default body text size is
  16 pixels; selected text can be sized from 8 to 72 pixels. Without JavaScript,
  the editor uses `[b]bold[/b]`, `[i]italic[/i]`, `[u]underline[/u]`,
  `[s]strike-through[/s]` and `[size=20]sized text[/size]` tags.
  Wingdings, Wingdings 2, Wingdings 3, Webdings, Impact, Jokerman and Comic Sans
  MS are available when installed on the reader's device. To serve fonts to all
  readers, place font files licensed for web distribution in `static/fonts/`
  (`.woff2`, `.woff`, `.ttf` or `.otf`); they appear in the font selector.
  If the folder is absent, the site logs a warning and uses locally installed fonts.
  Name files after a listed font (for example `Wingdings 2.woff2` or
  `Comic Sans MS.woff2`) to use them for that option. Name variants with a
  shared family name and a suffix such as `-Regular`, `-Bold`, `-Italic` or
  `-BoldItalic` (for example `My Font-Bold.ttf`). These become one font option
  and are used automatically for bold and italic text. The standard Windows
  Comic Sans and Wingdings filenames are also recognized. Other filenames appear
  as separate options. Keep the files and their names in place when deploying so
  existing posts continue to display them. Font files are not included.
  Posts support an image (including GIFs), a YouTube or Vimeo video or a direct
  HTTPS MP4/WebM video link, custom title,
  text, background, accent and surface colors, and comments. The site header and
  footer keep their fixed site colors. Admins can also delete posts.
- New posts with at least 20 body words can be kept as private account drafts.
  Open the Drafts tab under Write to continue, publish, or delete them. Eligible
  drafts autosave every minute and keep recent text and color changes in the
  same browser for crash recovery. Shorter changes are not saved as drafts; the
  last eligible version remains available. Selected images upload when the
  draft is eligible; wait for confirmation before closing. Editing published
  posts does not create drafts, and short posts can still be published.
- Save named post color templates in the current browser on the current device;
  they are not synced to other devices.
- Comments support an optional image (including GIFs), likes, threaded replies, and a per-post comment
  count. Authors and admins can edit or delete comments. Deleting a comment that
  has replies keeps the replies: the comment becomes "I deleted my comment" by the
  placeholder user "Coward", which cannot be used to log in.
- Follow users from their profiles, which show their follower counts. The in-app Notifications page reports new
  posts by followed users, likes and comments on your posts, replies and likes
  on your comments, new followers, newly featured posts, and new game puzzles.
  The bell refreshes while the site is open; notifications are marked read when
  the page is opened. Your own actions also generate applicable notifications.
- Choose colors with a color wheel or enter a six-digit hex code; color previews
  update as you edit.
- Admin page: search for the featured post, create and reset the 15x15 crossword,
  remove user accounts, and change the signup password. Deleting an account
  transfers its posts and comments to Coward, appends the original username to
  each post and comment, and deletes its likes and profile picture. Comments by
  other users on transferred posts keep their authors and content; they are
  transferred only if their own accounts are later deleted. Crossword Across clues are numbered top to
  bottom and Down clues left to right, with separate numbering for each direction.
  Resetting the crossword saves an all-blocked grid, unpublishes the puzzle, and
  clears solver stars and saved answers. Editing clues or grid cells preserves
  unfinished answers, including answers in temporarily blocked cells. Completed
  players stay solved and see the updated solution until the crossword is cleared.
  Crossword solvers earn a star by their username
  until the puzzle is reset, and each earned star adds to their
  cumulative Bokword victories on their profile. Crossword answers accept Latin
  and Greek letters, including accented Greek vowels. Snake words may form
  chains: enter a `~!conn` tag in a connected answer's optional clue to continue
  it. Each target has at most one incoming connection; cycles are not allowed.
  A snake clue's length counts each shared grid cell only once.
  Snake segments may be across or down in any order. Scatter hints are separate:
  add a hint ending in `~!scat(1,1)(4,3)(2,7)`, using ordered,
  1-based row,column pairs of distinct open cells. Scatter cells may overlap
  other answers or be isolated from them and are shown in a different color.
  Click a scatter hint to follow its cells in order. At a shared cell, click it
  again or press Space to switch between its across, down, and scatter answers.
  Authors can select an existing post as an optional hint. Players can open it
  from the puzzle, and it becomes the related post when the puzzle is archived.
- Wild Card Boknections: an admin-togglable monthly game on the Games page. Drag
  13 words into four 3-word categories plus the one wild card that fits all of
  them. Each user has 10 checks and can check categories one at a time; correct categories lock and reveal their titles.
  Solvers earn a flower by their username and a win on their profile. Saving
  edits preserves progress, including placed words corrected by the author.
  Publishing a new puzzle archives the current one and resets attempts and
  flowers but keeps win counts. Authors can select an existing post as an
  optional hint; it becomes the related post in the archive. Guest authors can
  choose hint posts for their assigned games.
- Hidden Bok: an admin-togglable word or phrase puzzle with two multi-paragraph
  hints. Admins decide when the alternate hint is available; each player can
  switch between the hints, with their choice saved to their account.
  Both support `[b]bold[/b]`, `[i]italic[/i]`, `[u]underline[/u]` and
  `[s]strike-through[/s]`. The primary hint is saved when the puzzle is archived.
  Answers can include Greek, English, numbers, symbols and emoji; each
  grapheme has an editable square and spaces separate words. Checking ignores case
  and repeated whitespace but preserves accents. An incorrect check keeps correctly
  positioned characters editable and clears the others. Answers can be up to 500
  characters and hints up to 10,000. Solvers earn a red 🟘 and a cumulative
  victory; replacing the puzzle archives it and clears current badges. Existing
  word-ladder victory totals are retained, but old ladder puzzles are not
  converted to Hidden Bok puzzles.
- Scores page: logged-in users can view the top 100 non-admin players with at least one
  win in Bokword, Boknections or Hidden Bok, side by side on larger screens or by
  selecting a ranking on mobile. Tabs for hidden games are hidden, while
  saved scores remain available. Admins can manually adjust cumulative victory counts
  from the Admin page.
- Game archives: cleared Bokwords and replaced Boknections and Hidden Bok puzzles
  are preserved with their original victors. Each archive can be sorted by date or
  filtered to a date range; the selection carries over between games. Logged-in players' archive inputs and
  victories are saved to their accounts. Resetting an archive puzzle clears its
  current attempt but keeps its archive victory; archive wins do not affect main
  scores or badges. Archiving a current puzzle copies each player's saved attempt,
  including completed games, unless that player already has an archive attempt.
  Boknections placements previously stored in a browser are copied to the account
  when the player next opens the current puzzle. Admins can add current puzzles and manually add past puzzles
  for all three games, edit Bokword and Boknections archive entries, and remove
  entries from any archive. Adding
  a current Boknections or Hidden Bok preserves its progress; later solvers are
  added to the same archive entry when it is added again or replaced.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Optional: override the initial signup password configured in .env
export SIGNUP_PASSWORD="pick-something-long"     # Windows PowerShell: $env:SIGNUP_PASSWORD="..."

# Create your admin account
flask --app app create-admin yourname

# Start the site
flask --app app run
```

Open http://127.0.0.1:5000.

Flask's CLI loads variables from `.env` when `python-dotenv` is installed.
`SECRET_KEY` is required and must be at least 32 bytes; keep it out of Git.
Changing it invalidates existing login sessions. User passwords are stored as
salted, one-way hashes and do not use `SECRET_KEY` for encryption.
Email addresses are no longer collected; upgrading an existing database removes
its email column and the values it contained.
After upgrading, existing users must log in again. Changing a password also signs
out the account's other sessions.

To try it with sample content first, run `flask --app app seed-demo`. It adds users
(admin, mara, jonas, priya, tomas, all with the password `demo-password`) and posts.
Do not use it on a real site.

## Settings (environment variables)

| Variable | What it does |
| --- | --- |
| `SIGNUP_PASSWORD` | Initial signup password. Only read the first time the database is created. Change it later on the Admin page. |
| `SECRET_KEY` | Required, stable cookie-signing key of at least 32 bytes. Set locally in `.env` and in Render's environment settings. |
| `SITE_NAME` | Name shown in the header. Default: Boki.blog. |
| `BLOG_DATA_DIR` | Directory for the database and uploads. Default: `instance/`; set to `/var/data` when deploying with the included Render disk. |
| `BLOG_DB` | Optional explicit path to the SQLite file. Default: `<BLOG_DATA_DIR>/blog.db`. |
| `BLOG_HTTPS` | Set to `1` when serving over HTTPS so cookies are marked secure. |

## Putting it online

The included `render.yaml` configures a paid Render web service, Gunicorn, HTTPS
cookies, and a persistent disk at `/var/data` for the SQLite database and uploaded
images. Connect the repository to Render as a Blueprint. When prompted, enter the
`SECRET_KEY` and `SIGNUP_PASSWORD` values from your local `.env`; Render stores
these as service environment variables. Do not commit `.env`.

After the first deploy, open the service Shell and run
`flask --app app create-admin yourname` to create the admin account. The service
starts with a new database on its persistent disk. If you need to bring over
existing local posts or images, copy the local database and `instance/uploads/`
into the mounted `/var/data` directory before creating the admin account.

The log-in and signup-password throttling is kept in memory and per process, which is
fine for a small site on one process.

## Where things live

- `app.py`: all routes, the database schema and the command-line tools
- `templates/`: the HTML pages
- `static/style.css`: colors and fonts are at the top
- `static/app.js`: synchronizes color pickers, avatar framing, and crossword editing/solving

User-uploaded profile and post images are stored in
`<BLOG_DATA_DIR>/uploads/`. Supported formats are PNG, JPEG, GIF and WebP, with
a 5 MB limit per image. Back up this directory along with the database.
