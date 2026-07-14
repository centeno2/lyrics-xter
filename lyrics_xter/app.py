from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import textwrap
import time
from dataclasses import dataclass
from typing import Iterable

import requests
from rich.align import Align
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.text import Text

try:
    from pyfiglet import Figlet
except ModuleNotFoundError:
    Figlet = None

PLAYER = os.environ.get("LYRICS_XTER_PLAYER", "spotify")
PLAYERCTL = shutil.which("playerctl")
LRCLIB_URL = "https://lrclib.net/api/get"
REFRESH_SECONDS = 0.10
RESYNC_SECONDS = 1.25
LYRICS_RETRY_SECONDS = 5.0
SYNC_OFFSET_SECONDS = float(os.environ.get("LYRICS_XTER_OFFSET", "0.0"))
FIGLET = Figlet(font="small") if Figlet is not None else None


@dataclass(frozen=True)
class Track:
    status: str
    artist: str
    title: str
    album: str
    length_us: int

    @property
    def cache_key(self) -> tuple[str, str]:
        return (normalize_query(self.artist), normalize_query(self.title))

    @property
    def identity(self) -> tuple[str, str, str]:
        return (normalize_query(self.artist), normalize_query(self.title), normalize_query(self.album))


@dataclass(frozen=True)
class LyricLine:
    time_seconds: float
    text: str


@dataclass(frozen=True)
class Lyrics:
    plain: str
    synced: tuple[LyricLine, ...]
    source: str


@dataclass
class PlaybackClock:
    position_seconds: float = 0.0
    observed_at: float = 0.0
    playing: bool = False

    def reset(self, position_seconds: float, playing: bool) -> None:
        self.position_seconds = max(0.0, position_seconds)
        self.observed_at = time.monotonic()
        self.playing = playing

    def position(self) -> float:
        if not self.playing:
            return max(0.0, self.position_seconds + SYNC_OFFSET_SECONDS)
        elapsed = time.monotonic() - self.observed_at
        return max(0.0, self.position_seconds + elapsed + SYNC_OFFSET_SECONDS)

    def maybe_resync(self, observed_position: float, playing: bool) -> None:
        predicted = self.position()
        drift = abs(predicted - (observed_position + SYNC_OFFSET_SECONDS))
        if playing != self.playing or drift >= 0.18:
            self.reset(observed_position, playing)
            return

        # Keep the clock smooth while still correcting cumulative drift.
        predicted_without_offset = max(0.0, predicted - SYNC_OFFSET_SECONDS)
        self.position_seconds = predicted_without_offset + ((observed_position - predicted_without_offset) * 0.35)
        self.observed_at = time.monotonic()
        self.playing = playing


def main() -> None:
    console = Console()
    if not PLAYERCTL:
        console.print("[bold red]playerctl no esta instalado.[/bold red]")
        console.print("Instalalo con: `sudo pacman -S playerctl`")
        raise SystemExit(1)

    cache: dict[tuple[str, str], Lyrics] = {}
    current_track: Track | None = None
    current_lyrics: Lyrics | None = None
    clock = PlaybackClock()
    last_resync_at = 0.0
    last_lyrics_fetch_at = 0.0

    with Live(render_waiting(PLAYER), console=console, refresh_per_second=20, screen=True) as live:
        while True:
            track = get_current_track()
            if track != current_track:
                current_track = track
                last_resync_at = 0.0
                last_lyrics_fetch_at = 0.0
                if track is None:
                    current_lyrics = None
                    clock.reset(0.0, False)
                    live.update(render_waiting(PLAYER))
                else:
                    initial_position = get_position_seconds()
                    clock.reset(initial_position, track.status.lower() == "playing")
                    current_lyrics = cache.get(track.cache_key)
                    if current_lyrics is None:
                        current_lyrics = fetch_lyrics(track)
                        last_lyrics_fetch_at = time.monotonic()
                        if current_lyrics is not None:
                            cache[track.cache_key] = current_lyrics
                    live.update(render_track(track, current_lyrics, clock.position(), console.size.width, console.size.height))

            if current_track is not None:
                is_playing = current_track.status.lower() == "playing"
                now = time.monotonic()
                if (now - last_resync_at) >= RESYNC_SECONDS or not is_playing:
                    observed_position = get_position_seconds()
                    clock.maybe_resync(observed_position, is_playing)
                    last_resync_at = now

                if current_lyrics is None and (now - last_lyrics_fetch_at) >= LYRICS_RETRY_SECONDS:
                    current_lyrics = fetch_lyrics(current_track)
                    last_lyrics_fetch_at = now
                    if current_lyrics is not None:
                        cache[current_track.cache_key] = current_lyrics

                live.update(
                    render_track(
                        current_track,
                        current_lyrics,
                        clock.position(),
                        console.size.width,
                        console.size.height,
                    )
                )

            time.sleep(REFRESH_SECONDS)


def get_current_track() -> Track | None:
    metadata_command = [
        PLAYERCTL,
        "-p",
        PLAYER,
        "metadata",
        "--format",
        "{{artist}}\t{{title}}\t{{album}}\t{{mpris:length}}",
    ]
    metadata_completed = subprocess.run(metadata_command, capture_output=True, text=True, check=False)
    if metadata_completed.returncode != 0:
        return None

    line = metadata_completed.stdout.strip()
    if not line:
        return None

    parts = line.split("\t")
    if len(parts) != 4:
        return None

    status = get_player_status()
    artist, title, album, length = parts
    if not title.strip():
        return None

    try:
        length_us = int(length)
    except ValueError:
        length_us = 0

    return Track(
        status=status.strip() or "Unknown",
        artist=artist.strip() or "Unknown Artist",
        title=title.strip(),
        album=album.strip(),
        length_us=length_us,
    )


def get_player_status() -> str:
    command = [PLAYERCTL, "-p", PLAYER, "status"]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        return "Unknown"
    status = completed.stdout.strip()
    return status or "Unknown"


def get_position_seconds() -> float:
    command = [PLAYERCTL, "-p", PLAYER, "position"]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        return 0.0
    try:
        return float(completed.stdout.strip())
    except ValueError:
        return 0.0


def fetch_lyrics(track: Track) -> Lyrics | None:
    params = {
        "artist_name": cleanup_title(track.artist),
        "track_name": cleanup_title(track.title),
    }
    try:
        response = requests.get(LRCLIB_URL, params=params, timeout=8)
    except requests.RequestException:
        return None

    if response.status_code != 200:
        return None

    try:
        payload = response.json()
    except json.JSONDecodeError:
        return None

    plain = (payload.get("plainLyrics") or "").strip()
    synced = parse_synced_lyrics(payload.get("syncedLyrics") or "")
    if not plain and not synced:
        return None

    return Lyrics(
        plain=plain,
        synced=tuple(synced),
        source="LRCLIB",
    )


def parse_synced_lyrics(raw: str) -> list[LyricLine]:
    lines: list[LyricLine] = []
    for raw_line in raw.splitlines():
        match = re.match(r"\[(\d{2}):(\d{2})\.(\d{2})\](.*)", raw_line)
        if not match:
            continue
        minutes, seconds, centiseconds, text = match.groups()
        total = int(minutes) * 60 + int(seconds) + int(centiseconds) / 100
        cleaned = text.strip()
        if cleaned:
            lines.append(LyricLine(time_seconds=total, text=cleaned))
    return lines


def render_waiting(player: str) -> Panel:
    body = Text()
    body.append("Esperando una cancion en el reproductor\n", style="bold cyan")
    body.append(f"Player objetivo: {player}\n\n", style="white")
    body.append("Abre Spotify y reproduce algo para cargar la letra.", style="dim")
    if SYNC_OFFSET_SECONDS:
        body.append(f"\n\nOffset actual: {SYNC_OFFSET_SECONDS:+.2f}s", style="magenta")
    return Panel(Align.center(body, vertical="middle"), title="lyrics-xter", border_style="blue")


def render_track(
    track: Track,
    lyrics: Lyrics | None,
    position_seconds: float,
    terminal_width: int,
    terminal_height: int,
) -> Group:
    header = render_header(track, lyrics, position_seconds)

    if lyrics is None:
        body = Panel(Text("No se encontro letra para esta cancion.", style="yellow"), title="lyrics", border_style="yellow")
    elif lyrics.synced:
        body = Panel(
            render_synced_lyrics(lyrics.synced, position_seconds, terminal_width, terminal_height),
            title="live scene",
            border_style="bright_magenta",
        )
    else:
        body = Panel(render_plain_lyrics(lyrics.plain, terminal_width, terminal_height), title="lyrics", border_style="cyan")

    return Group(header, body)


def render_header(track: Track, lyrics: Lyrics | None, position_seconds: float) -> Panel:
    current_time = format_seconds(position_seconds)
    total_time = format_seconds(track.length_us / 1_000_000 if track.length_us else 0)

    header = Text(justify="center")
    header.append(f"{track.title}\n", style="bold magenta")
    header.append(track.artist, style="bold cyan")
    if track.album:
        header.append(f"  |  {track.album}", style="dim")
    header.append("\n")
    header.append(f"{current_time} / {total_time}", style="white")
    header.append("  |  ")
    header.append(track.status, style=status_style(track.status))
    if lyrics is not None:
        header.append("  |  ")
        header.append(lyrics.source, style="green")

    return Panel(header, title="lyrics-xter", border_style="blue")


def render_synced_lyrics(
    lines: Iterable[LyricLine],
    position_seconds: float,
    terminal_width: int,
    terminal_height: int,
) -> Align:
    sequence = list(lines)
    active_index = get_active_index(sequence, position_seconds)
    current_index = active_index if active_index >= 0 else 0
    if not sequence:
        return Align.center(Text("No hay letra sincronizada.", style="yellow"), vertical="middle")

    content_width = max(terminal_width - 10, 20)
    available_rows = max(terminal_height - 11, 8)
    scene_lines = build_synced_scene(sequence, current_index, position_seconds, content_width, available_rows)

    body = Text(justify="center")
    for line in scene_lines:
        body.append_text(line)
        body.append("\n")

    return Align.center(body, vertical="middle")


def render_plain_lyrics(raw: str, terminal_width: int, terminal_height: int) -> Text:
    content_width = max(terminal_width - 8, 20)
    available_rows = max(terminal_height - 10, 6)
    wrapped_lines: list[str] = []
    for raw_line in raw.splitlines():
        parts = textwrap.wrap(raw_line, width=content_width) or [""]
        wrapped_lines.extend(parts)

    trimmed = wrapped_lines[:available_rows]
    text = Text(justify="left")
    for line in trimmed:
        text.append(line)
        text.append("\n")
    if len(wrapped_lines) > available_rows:
        text.append("...", style="dim")
    return text


def get_active_index(sequence: list[LyricLine], position_seconds: float) -> int:
    active_index = -1
    for index, line in enumerate(sequence):
        if position_seconds >= line.time_seconds:
            active_index = index
        else:
            break
    return active_index


def build_active_line(
    sequence: list[LyricLine],
    current_index: int,
    position_seconds: float,
    content_width: int,
) -> list[Text]:
    if not sequence:
        return [Text("", justify="center")]

    line = sequence[current_index]
    next_time = sequence[current_index + 1].time_seconds if current_index + 1 < len(sequence) else line.time_seconds + 4
    span = max(next_time - line.time_seconds, 0.8)
    progress = min(max((position_seconds - line.time_seconds) / span, 0.0), 1.0)
    wrapped = wrap_visual_line(line.text, content_width)

    current: list[Text] = []
    for chunk in wrapped:
        current.append(build_progress_text(chunk, progress))
    return current


def build_synced_scene(
    sequence: list[LyricLine],
    current_index: int,
    position_seconds: float,
    content_width: int,
    available_rows: int,
) -> list[Text]:
    current_lines = build_active_scene(sequence, current_index, position_seconds, content_width, available_rows)
    remaining_rows = max(0, available_rows - len(current_lines))
    context_top_rows = min(2, remaining_rows // 3)
    context_bottom_rows = min(2, remaining_rows - context_top_rows)

    previous_rows = collect_context_rows(sequence, current_index - 1, -1, context_top_rows, content_width, past=True)
    next_rows = collect_context_rows(sequence, current_index + 1, 1, context_bottom_rows, content_width, past=False)

    total_used = len(previous_rows) + len(current_lines) + len(next_rows)
    top_padding = max(0, (available_rows - total_used) // 2)
    bottom_padding = max(0, available_rows - total_used - top_padding)

    lines: list[Text] = [Text(" ") for _ in range(top_padding)]
    lines.extend(previous_rows)
    lines.extend(current_lines)
    lines.extend(next_rows)
    lines.extend(Text(" ") for _ in range(bottom_padding))
    return lines[:available_rows]


def build_active_scene(
    sequence: list[LyricLine],
    current_index: int,
    position_seconds: float,
    content_width: int,
    available_rows: int,
) -> list[Text]:
    active_chunks = build_active_line(sequence, current_index, position_seconds, content_width)
    raw_line = sequence[current_index].text.strip()

    figlet_rows = build_figlet_rows(raw_line, position_seconds, sequence, current_index, content_width, available_rows)
    if figlet_rows is not None:
        return figlet_rows

    badge = Text(justify="center")
    badge.append("NOW SINGING", style="bold bright_magenta")

    glow = Text(justify="center")
    glow.append("· " * max(6, content_width // 10), style="magenta")

    scene: list[Text] = [badge, Text(" "), glow, Text(" ")]
    scene.extend(active_chunks)
    scene.extend([Text(" "), glow.copy()])
    return scene[:available_rows]


def collect_context_rows(
    sequence: list[LyricLine],
    start_index: int,
    step: int,
    row_budget: int,
    content_width: int,
    *,
    past: bool,
) -> list[Text]:
    rows: list[Text] = []
    index = start_index

    while 0 <= index < len(sequence) and len(rows) < row_budget:
        wrapped = wrap_visual_line(sequence[index].text, content_width)
        chunk_rows: list[Text] = []
        preview = wrapped[0] if wrapped else ""
        if len(wrapped) > 1:
            preview = f"{preview}..."
        for chunk in [preview]:
            text = Text(justify="center")
            if past:
                text.append(chunk, style="grey54 italic")
            else:
                text.append(chunk, style="bright_black")
            chunk_rows.append(text)

        if past:
            chunk_rows.reverse()
            for row in chunk_rows:
                if len(rows) >= row_budget:
                    break
                rows.insert(0, row)
        else:
            for row in chunk_rows:
                if len(rows) >= row_budget:
                    break
                rows.append(row)

        index += step

    return rows


def wrap_visual_line(value: str, width: int) -> list[str]:
    return textwrap.wrap(value, width=width, break_long_words=False, break_on_hyphens=False) or [""]


def build_progress_text(value: str, progress: float) -> Text:
    reveal_count = max(1 if value.strip() else 0, min(len(value), int(len(value) * progress)))
    revealed = value[:reveal_count]
    pending = value[reveal_count:]

    text = Text(justify="center")
    if revealed:
        text.append(revealed, style="bold white on bright_magenta")
    if pending:
        text.append(pending, style="bold grey35")
    return text


def build_figlet_rows(
    raw_line: str,
    position_seconds: float,
    sequence: list[LyricLine],
    current_index: int,
    content_width: int,
    available_rows: int,
) -> list[Text] | None:
    if not raw_line:
        return None
    if FIGLET is None:
        return None
    if len(raw_line) > 18:
        return None

    ascii_art = FIGLET.renderText(raw_line.upper()).rstrip("\n")
    rows = ascii_art.splitlines()
    if not rows:
        return None
    if max(len(row) for row in rows) > content_width:
        return None
    if len(rows) + 4 > available_rows:
        return None

    line = sequence[current_index]
    next_time = sequence[current_index + 1].time_seconds if current_index + 1 < len(sequence) else line.time_seconds + 4
    span = max(next_time - line.time_seconds, 0.8)
    progress = min(max((position_seconds - line.time_seconds) / span, 0.0), 1.0)
    filled_columns = int(max(len(row) for row in rows) * progress)

    badge = Text(justify="center")
    badge.append("LIVE TAKE", style="bold bright_magenta")
    frame_top = Text(justify="center")
    frame_top.append("═" * min(content_width - 2, max(len(row) for row in rows) + 4), style="magenta")

    scene: list[Text] = [badge, Text(" "), frame_top]
    for row in rows:
        art_row = Text(justify="center")
        revealed_limit = min(len(row), filled_columns)
        revealed = row[:revealed_limit]
        pending = row[revealed_limit:]
        if revealed:
            art_row.append(revealed, style="bold white")
        if pending:
            art_row.append(pending, style="magenta")
        scene.append(art_row)

    frame_bottom = Text(justify="center")
    frame_bottom.append("═" * min(content_width - 2, max(len(row) for row in rows) + 4), style="magenta")
    scene.extend([frame_bottom])
    return scene[:available_rows]


def format_seconds(total_seconds: float) -> str:
    seconds = max(0, int(total_seconds))
    minutes, remaining_seconds = divmod(seconds, 60)
    return f"{minutes:02d}:{remaining_seconds:02d}"


def status_style(status: str) -> str:
    lowered = status.lower()
    if lowered == "playing":
        return "green"
    if lowered == "paused":
        return "yellow"
    return "red"


def cleanup_title(value: str) -> str:
    cleaned = re.sub(r"\s*\([^)]*(live|remaster|version|edit)[^)]*\)", "", value, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*-\s*(live|remaster(ed)?|radio edit|explicit).*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+feat\..*", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def normalize_query(value: str) -> str:
    return re.sub(r"\s+", " ", cleanup_title(value).lower()).strip()
