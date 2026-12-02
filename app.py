"""Sliding block puzzle (3 x 3, 9 blocks) built with Streamlit.

The board takes the shape of the photo: wide for landscape, tall for portrait.

Click a tile next to the empty slot (or use the arrow keys) to slide it.
Each player gets a randomly chosen photo from the photo/ folder to rebuild.
"""

import base64
import csv
import io
import ipaddress
import random
import threading
from datetime import datetime
from pathlib import Path

import requests
import streamlit as st
from PIL import Image, ImageDraw

ROWS, COLS = 3, 3
BOARD_LONG_SIDE = 600  # pixels of the long side of the puzzle image
MIN_ASPECT, MAX_ASPECT = 0.5, 2.0  # extreme photos are padded to stay playable
N = ROWS * COLS
EMPTY = N - 1  # piece id used for the empty slot (bottom-right when solved)
SOLVED = list(range(N))
BOARD_KEY = "puzzle_board"
PHOTO_DIR = Path(__file__).parent / "photo"
PHOTOS = sorted(
    p.name for p in PHOTO_DIR.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
)
CSV_PATH = Path(__file__).parent / "leaderboard.csv"
CSV_FIELDS = ["date_time", "name", "moves", "photo", "ip_address", "city", "region", "country"]
LEADERBOARD_SIZE = 10
GIF_DIR = Path(__file__).parent / "loading"
GIFS = ["loading1.gif", "loading2.gif"]
SWEET_NOTES = [
    "Patience and a sharp mind put every piece in place. Keep that sparkle shining all season! ✨",
    "Just like this puzzle, every good thing comes together one piece at a time. Merry Christmas! 🎄",
    "You make tricky things look easy. Wishing you a season full of joy, warmth and happy surprises! ❄️",
    "Every piece found its home, and so may every wish of yours this festive season. 🌟",
    "Smart moves, big smiles! May your days be merry and your heart be light. 🎁",
]

st.set_page_config(page_title="FSL Puzzel Matching", page_icon="🐬", layout="wide")

# ---------------------------------------------------------------------------
# Frontend component: the physical-looking sliding board
# ---------------------------------------------------------------------------
HTML = """
<div class="wrap">
  <div class="tray" tabindex="0" aria-label="Sliding puzzle board">
    <div class="field"></div>
  </div>
</div>
"""

CSS = """
.wrap { display: flex; justify-content: center; padding: 8px 0 16px; }
.tray {
  width: min(100%, 440px);
  box-sizing: border-box;
  padding: 18px;
  border-radius: 22px;
  background: linear-gradient(160deg, #ffffff, #eef0f3);
  box-shadow: 0 14px 30px rgba(0,0,0,.18), inset 0 0 0 1px rgba(0,0,0,.05);
  outline: none;
  transition: box-shadow .3s;
}
.tray:focus-visible { box-shadow: 0 14px 30px rgba(0,0,0,.18), 0 0 0 3px var(--st-primary-color); }
.tray.solved { box-shadow: 0 14px 30px rgba(0,0,0,.18), 0 0 0 4px #7ccf9a; }
.field {
  position: relative;
  aspect-ratio: 1 / 1;
  border-radius: 12px;
  background: #e4e7ec;
  box-shadow: inset 0 3px 8px rgba(0,0,0,.15);
}
.tile {
  position: absolute;
  padding: 4px;
  box-sizing: border-box;
  transition: left .18s ease, top .18s ease;
  cursor: default;
  user-select: none;
}
.tile.movable { cursor: pointer; }
.face {
  width: 100%; height: 100%;
  border-radius: 12px;
  box-shadow: 0 4px 0 rgba(0,0,0,.12), 0 6px 10px rgba(0,0,0,.12), inset 0 2px 0 rgba(255,255,255,.7);
  transition: transform .12s, filter .12s;
}
.tile.movable:hover .face { transform: translateY(-2px); filter: brightness(1.04); }
.tile.movable:active .face { transform: translateY(1px); }
.tile.hidden { opacity: 0; pointer-events: none; }
.tile.final { opacity: 0; transition: opacity .6s; }
.tray.solved .tile.final { opacity: 1; }
"""

JS = """
const instances = new WeakMap();

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const tray = parentElement.querySelector(".tray");
  const field = parentElement.querySelector(".field");
  if (!tray || !field) return;

  const { rows, cols, empty, image, aspect } = data;
  let inst = instances.get(parentElement);
  const signature = [rows, cols, aspect, image.length, image.slice(-64)].join("|");

  // Board shape follows the photo: wide for landscape, tall for portrait
  field.style.aspectRatio = String(aspect);
  const maxFieldHeight = 460, maxFieldWidth = 620;
  const fieldWidth = Math.min(maxFieldWidth, maxFieldHeight * aspect);
  tray.style.width = `min(100%, ${Math.round(fieldWidth + 36)}px)`;

  // Build the tiles once (or again when the look changes)
  if (!inst || inst.signature !== signature) {
    field.replaceChildren();
    const tiles = {};
    for (let id = 0; id < rows * cols; id++) {
      const tile = document.createElement("div");
      tile.className = "tile" + (id === empty ? " final" : "");
      tile.style.width = `calc(100% / ${cols})`;
      tile.style.height = `calc(100% / ${rows})`;
      const face = document.createElement("div");
      face.className = "face";
      const r = Math.floor(id / cols), c = id % cols;
      face.style.backgroundImage = `url(${image})`;
      face.style.backgroundSize = `${cols * 100}% ${rows * 100}%`;
      face.style.backgroundPosition = `${(c / (cols - 1)) * 100}% ${(r / (rows - 1)) * 100}%`;
      tile.appendChild(face);
      tile.onclick = () => tryMove(id);
      field.appendChild(tile);
      tiles[id] = tile;
    }
    inst = { tiles, signature, board: null, solved: false };
    instances.set(parentElement, inst);
  }

  inst.board = data.board.slice();
  inst.solved = data.solved;

  function neighbours(pos) {
    const r = Math.floor(pos / cols), c = pos % cols, out = [];
    if (r > 0) out.push(pos - cols);
    if (r < rows - 1) out.push(pos + cols);
    if (c > 0) out.push(pos - 1);
    if (c < cols - 1) out.push(pos + 1);
    return out;
  }

  function layout() {
    const emptyPos = inst.board.indexOf(empty);
    const movable = new Set(inst.solved ? [] : neighbours(emptyPos));
    inst.board.forEach((id, pos) => {
      const t = inst.tiles[id];
      t.style.left = `calc(${pos % cols} * 100% / ${cols})`;
      t.style.top = `calc(${Math.floor(pos / cols)} * 100% / ${rows})`;
      t.classList.toggle("movable", movable.has(pos));
      t.classList.toggle("hidden", id === empty && !inst.solved);
    });
    tray.classList.toggle("solved", inst.solved);
  }

  function tryMove(id) {
    if (inst.solved) return;
    const pos = inst.board.indexOf(id);
    const emptyPos = inst.board.indexOf(empty);
    if (!neighbours(emptyPos).includes(pos)) return;
    // Slide immediately in the browser, then tell Python
    inst.board[emptyPos] = id;
    inst.board[pos] = empty;
    layout();
    setTriggerValue("move", id);
  }

  tray.onkeydown = (e) => {
    const emptyPos = inst.board.indexOf(empty);
    const r = Math.floor(emptyPos / cols), c = emptyPos % cols;
    // Arrow key = direction the tile travels into the gap
    const from = {
      ArrowUp: r < rows - 1 ? emptyPos + cols : -1,
      ArrowDown: r > 0 ? emptyPos - cols : -1,
      ArrowLeft: c < cols - 1 ? emptyPos + 1 : -1,
      ArrowRight: c > 0 ? emptyPos - 1 : -1,
    }[e.key];
    if (from === undefined) return;
    e.preventDefault();
    if (from >= 0) tryMove(inst.board[from]);
  };

  layout();
}
"""

_sliding_board = st.components.v2.component("sliding_board", html=HTML, css=CSS, js=JS)


# ---------------------------------------------------------------------------
# Puzzle logic
# ---------------------------------------------------------------------------
def neighbours(pos: int) -> list[int]:
    r, c = divmod(pos, COLS)
    out = []
    if r > 0:
        out.append(pos - COLS)
    if r < ROWS - 1:
        out.append(pos + COLS)
    if c > 0:
        out.append(pos - 1)
    if c < COLS - 1:
        out.append(pos + 1)
    return out


def shuffle_board() -> None:
    """Shuffle by making random legal moves, so the puzzle is always solvable."""
    board = SOLVED.copy()
    empty, prev = board.index(EMPTY), -1
    for _ in range(300):
        nxt = random.choice([p for p in neighbours(empty) if p != prev])
        board[empty], board[nxt] = board[nxt], board[empty]
        prev, empty = empty, nxt
    if board == SOLVED:
        return shuffle_board()
    st.session_state.board = board
    st.session_state.photo = random.choice(PHOTOS)
    st.session_state.moves = 0
    st.session_state.celebrated = False


def handle_move() -> None:
    """Called when the board reports a clicked tile (piece id)."""
    piece = st.session_state[BOARD_KEY].move
    board = st.session_state.board
    if piece is None or board == SOLVED:
        return
    pos, empty = board.index(piece), board.index(EMPTY)
    if pos in neighbours(empty):
        board[empty], board[pos] = board[pos], board[empty]
        st.session_state.moves += 1


# ---------------------------------------------------------------------------
# Leaderboard storage.
# When Google credentials are in st.secrets (see README), every solve is
# appended to a Google Sheet, so scores survive restarts and redeploys.
# Without them (e.g. running locally) scores go to leaderboard.csv instead.
# The full record (date/time, IP, location) is stored; the website only
# shows each player's name and best move count.
# ---------------------------------------------------------------------------
def _sheets_configured() -> bool:
    try:
        return "gcp_service_account" in st.secrets and "leaderboard" in st.secrets
    except Exception:  # no secrets file at all
        return False


USE_SHEETS = _sheets_configured()


@st.cache_resource(show_spinner=False)
def _worksheet():
    """The leaderboard tab of the Google Sheet, with a header row added if it is empty."""
    import gspread

    client = gspread.service_account_from_dict(dict(st.secrets["gcp_service_account"]))
    sheet = client.open_by_url(st.secrets["leaderboard"]["sheet_url"])
    ws = sheet.sheet1
    if not ws.row_values(1):
        ws.append_row(CSV_FIELDS, value_input_option="RAW")
    return ws


@st.cache_resource
def _csv_lock() -> threading.Lock:
    """One lock shared by all sessions so two solves never write at once."""
    return threading.Lock()


def client_ip() -> str:
    """Visitor's IP. Behind a proxy/host the real one is first in X-Forwarded-For."""
    forwarded = st.context.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return st.context.ip_address or "127.0.0.1"


@st.cache_data(ttl=24 * 3600, max_entries=5000, show_spinner=False)
def ip_location(ip: str) -> dict[str, str]:
    """Approximate location (city level) for an IP address, via ipinfo.io."""
    blank = {"city": "", "region": "", "country": ""}
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return blank
    if addr.is_private or addr.is_loopback or addr.is_link_local:
        return {"city": "Local network", "region": "", "country": ""}
    try:
        resp = requests.get(f"https://ipinfo.io/{ip}/json", timeout=4)
        resp.raise_for_status()
        info = resp.json()
    except (requests.RequestException, ValueError):
        return blank
    return {k: str(info.get(k, "")) for k in blank}


def _csv_safe(text: str) -> str:
    """Stop spreadsheet apps from treating a name like '=SUM(...)' as a formula."""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def _from_csv(text: str) -> str:
    return text[1:] if text[:2] in ("'=", "'+", "'-", "'@") else text


def save_score(name: str, moves: int, photo: str) -> None:
    ip = client_ip()
    loc = ip_location(ip)
    row = {
        "date_time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "name": name,
        "moves": moves,
        "photo": photo,
        "ip_address": ip,
        "city": loc["city"],
        "region": loc["region"],
        "country": loc["country"],
    }
    if USE_SHEETS:
        try:
            # RAW: a name like "=SUM(A1)" is stored as plain text, never as a formula
            _worksheet().append_row(
                [row[k] for k in CSV_FIELDS], value_input_option="RAW", insert_data_option="INSERT_ROWS"
            )
        except Exception:
            st.toast("Sorry, your score couldn't be saved to the leaderboard.", icon="⚠️")
            return
    else:
        row["name"] = _csv_safe(name)
        with _csv_lock():
            new_file = not CSV_PATH.exists()
            # utf-8-sig on a new file so Excel shows non-English names correctly
            with CSV_PATH.open("a", newline="", encoding="utf-8-sig" if new_file else "utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
                if new_file:
                    writer.writeheader()
                writer.writerow(row)
    _load_scores.clear()


@st.cache_data(ttl=30, show_spinner=False)
def _load_scores() -> list[tuple[str, int]]:
    """(name, moves) for every saved solve, oldest first.

    Cached briefly so many visitors don't exceed the Google Sheets read limit;
    the cache is cleared whenever a new score is saved.
    """
    if USE_SHEETS:
        values = _worksheet().get_all_values()
        if not values:
            return []
        header, data = values[0], values[1:]
        i_name, i_moves = header.index("name"), header.index("moves")
        rows = [(r[i_name], r[i_moves]) for r in data if len(r) > max(i_name, i_moves)]
    else:
        if not CSV_PATH.exists():
            return []
        with _csv_lock(), CSV_PATH.open(newline="", encoding="utf-8-sig") as f:
            rows = [(_from_csv(r["name"]), r["moves"]) for r in csv.DictReader(f)]
    scores = []
    for name, moves in rows:
        try:
            scores.append((str(name), int(moves)))
        except ValueError:
            continue  # skip a hand-edited or broken row
    return scores


def _best_scores() -> list[dict]:
    """Best (fewest moves) score per player, ranked; ties go to whoever got it first."""
    try:
        scores = _load_scores()
    except Exception:
        st.warning("The leaderboard can't be loaded right now.", icon="⚠️")
        return []
    # Scores are stored in time order, and sorted() keeps that order for equal moves,
    # so the earliest score wins a tie.
    best: dict[str, dict] = {}
    for name, moves in sorted(scores, key=lambda s: s[1]):
        best.setdefault(name.lower(), {"name": name, "moves": moves})
    return list(best.values())


def player_rank(name: str) -> int | None:
    """Current leaderboard position of a player (1 = best), or None if no scores."""
    for i, r in enumerate(_best_scores(), start=1):
        if r["name"].lower() == name.lower():
            return i
    return None


def render_leaderboard(current_player: str | None = None) -> None:
    st.subheader("🏆 Leaderboard")
    top = _best_scores()[:LEADERBOARD_SIZE]
    if not top:
        st.caption("No scores yet. Solve a puzzle to be the first on the board!")
        return
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    table = [
        {
            "rank": medals.get(i, str(i)),
            "name": f"{r['name']} (you)"
            if current_player and r["name"].lower() == current_player.lower()
            else r["name"],
            "moves": r["moves"],
        }
        for i, r in enumerate(top, start=1)
    ]
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={
            "rank": st.column_config.TextColumn("Rank", width="small"),
            "name": st.column_config.TextColumn("Name"),
            "moves": st.column_config.NumberColumn("Moves", format="%d"),
        },
        alt="Leaderboard of players ranked by fewest moves",
    )


# ---------------------------------------------------------------------------
# Picture helpers
# ---------------------------------------------------------------------------
def gradient_background(w: int, h: int) -> Image.Image:
    """Soft diagonal pastel gradient, so plain background tiles still look different."""
    top_left, bottom_right = (214, 236, 250), (255, 236, 214)
    small = Image.new("RGB", (64, 64))
    px = small.load()
    for y in range(64):
        for x in range(64):
            t = (x + y) / 126
            px[x, y] = tuple(int(a + (b - a) * t) for a, b in zip(top_left, bottom_right))
    return small.resize((w, h), Image.Resampling.BILINEAR)


@st.cache_data(max_entries=10)
def board_image(photo_name: str) -> tuple[str, Image.Image, float]:
    """Build the puzzle image in the photo's own shape.

    Returns (data URL, preview image, aspect ratio width/height).
    """
    photo = Image.open(PHOTO_DIR / photo_name).convert("RGBA")
    aspect = min(MAX_ASPECT, max(MIN_ASPECT, photo.width / photo.height))
    if aspect >= 1:
        w, h = BOARD_LONG_SIDE, round(BOARD_LONG_SIDE / aspect)
    else:
        w, h = round(BOARD_LONG_SIDE * aspect), BOARD_LONG_SIDE
    # Make a plain white outer background transparent (e.g. the dolphin photo)
    for corner in [(0, 0), (photo.width - 1, 0), (0, photo.height - 1), (photo.width - 1, photo.height - 1)]:
        r, g, b, a = photo.getpixel(corner)  # type: ignore[misc]
        if min(r, g, b) >= 245 and a == 255:
            ImageDraw.floodfill(photo, corner, (255, 255, 255, 0), thresh=25)
    photo = photo.resize(_fit_size(photo.size, (w, h)), Image.Resampling.LANCZOS)
    img = gradient_background(w, h)
    img.paste(photo, ((w - photo.width) // 2, (h - photo.height) // 2), photo)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), img, w / h


def _fit_size(size: tuple[int, int], box: tuple[int, int]) -> tuple[int, int]:
    """Largest size with the same proportions that fits inside box (scales up too)."""
    scale = min(box[0] / size[0], box[1] / size[1])
    return max(1, round(size[0] * scale)), max(1, round(size[1] * scale))


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
if len(st.session_state.get("board", [])) != N:
    shuffle_board()


def start_game() -> None:
    name = st.session_state.get("name_input", "").strip()
    if name:
        st.session_state.player_name = name


def change_player() -> None:
    st.session_state.pop("player_name", None)
    st.session_state.name_input = ""
    shuffle_board()


st.title("🐬 FSL Puzzel Matching 🧩")

# ---------------------------------------------------------------------------
# Name entry: the game is shown only after the player enters a name
# ---------------------------------------------------------------------------
if not st.session_state.get("player_name"):
    _, form_col, _ = st.columns([1, 2, 1])
    with form_col:
        with st.form("name_form", border=True):
            st.subheader("Who's playing?")
            st.text_input(
                "Your name",
                key="name_input",
                max_chars=40,
                placeholder="Enter your name",
            )
            submitted = st.form_submit_button(
                "Start playing",
                icon=":material/play_arrow:",
                type="primary",
                width="stretch",
                on_click=start_game,
            )
        if submitted and not st.session_state.get("player_name"):
            st.warning("Please enter your name to start.")
        st.caption(
            ":material/info: When you finish a puzzle, your name, moves, date and time, "
            "IP address and approximate location are recorded for the leaderboard."
        )
        render_leaderboard()
    st.stop()

player = st.session_state.player_name

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("Settings")
    st.markdown(f":material/person: Playing as **{player}**")
    st.button("Change player", icon=":material/logout:", on_click=change_player, width="stretch", key="change_player")
    st.button("New puzzle", icon=":material/shuffle:", on_click=shuffle_board, width="stretch", key="shuffle")

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
board = st.session_state.board
solved = board == SOLVED

st.subheader(f"Welcome, {player}! :wave:")
st.caption("Click a tile next to the empty slot to slide it, or click the board and use the arrow keys.")

image_url, preview, aspect = board_image(st.session_state.photo)

board_col, info_col = st.columns([3, 2], gap="large")

with board_col:
    _sliding_board(
        key=BOARD_KEY,
        data={
            "board": board,
            "rows": ROWS,
            "cols": COLS,
            "empty": EMPTY,
            "solved": solved,
            "image": image_url,
            "aspect": aspect,
        },
        on_move_change=handle_move,
    )

with info_col:
    correct = sum(1 for i, p in enumerate(board) if i == p and p != EMPTY)
    with st.container(border=True):
        st.metric("Moves", st.session_state.moves)
        st.metric("Tiles in place", f"{correct} / {N - 1}")
        st.progress(correct / (N - 1))
    st.subheader("Target picture")
    # Keep the preview within 240 x 240 px whatever the photo's shape
    st.image(preview, width=240 if aspect >= 1 else round(240 * aspect), alt="Solved puzzle preview")

@st.dialog("🎉 Puzzle solved! 🎉", width="medium")
def celebration(name: str, moves: int, gif: str, note: str, rank: int | None) -> None:
    st.image(str(GIF_DIR / gif), width="stretch", alt="Santa arriving on his sleigh with gifts")
    st.markdown(f"## Congratulations {name} !!!")
    st.markdown(f"You rebuilt the picture in **{moves} moves**.")
    if rank is not None:
        st.markdown(f"🏆 You are **#{rank}** on the leaderboard!")
    st.markdown("🎅 **Santa is on his way to your place with a special gift for you!** 🎁")
    st.info(note, icon="💌")
    if st.button("Play again", icon=":material/replay:", type="primary", width="stretch", key="play_again"):
        shuffle_board()
        st.rerun()


if solved:
    st.success(f"Well done, {player}! You solved it in {st.session_state.moves} moves.", title="Puzzle solved!")
    if not st.session_state.celebrated:
        st.session_state.celebrated = True
        save_score(player, st.session_state.moves, st.session_state.photo)
        rank = player_rank(player)
        st.balloons()
        st.snow()
        celebration(player, st.session_state.moves, random.choice(GIFS), random.choice(SWEET_NOTES), rank)

st.divider()
render_leaderboard(player)
