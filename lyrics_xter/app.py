from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import shutil
import subprocess
import textwrap
import time
from dataclasses import dataclass
from typing import Any, Iterable

import requests
from rich.align import Align
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.text import Text

PLAYER = os.environ.get("LYRICS_XTER_PLAYER", "spotify")
LRCLIB_URL = "https://lrclib.net/api/get"
REFRESH_SECONDS = 0.10
RESYNC_SECONDS = 1.25
LYRICS_RETRY_SECONDS = 5.0
SYNC_OFFSET_SECONDS = float(os.environ.get("LYRICS_XTER_OFFSET", "0.0"))
WINDOWS_STATUS_NAMES = {
    0: "Closed",
    1: "Opened",
    2: "Changing",
    3: "Stopped",
    4: "Playing",
    5: "Paused",
}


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


class PlayerctlBackend:
    def __init__(self, player: str) -> None:
        self.player = player
        self.playerctl = shutil.which("playerctl")
        self.label = player

    def check(self) -> str | None:
        if self.playerctl:
            return None
        return "playerctl no esta instalado. En Arch: sudo pacman -S playerctl"

    def get_current_track(self) -> Track | None:
        if not self.playerctl:
            return None

        metadata_command = [
            self.playerctl,
            "-p",
            self.player,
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

        status = self.get_player_status()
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

    def get_player_status(self) -> str:
        if not self.playerctl:
            return "Unknown"

        command = [self.playerctl, "-p", self.player, "status"]
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        if completed.returncode != 0:
            return "Unknown"
        status = completed.stdout.strip()
        return status or "Unknown"

    def get_position_seconds(self) -> float:
        if not self.playerctl:
            return 0.0

        command = [self.playerctl, "-p", self.player, "position"]
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        if completed.returncode != 0:
            return 0.0
        try:
            return float(completed.stdout.strip())
        except ValueError:
            return 0.0


class WindowsMediaBackend:
    def __init__(self, player: str) -> None:
        self.player = player.lower()
        self.label = f"Windows Media ({player})"
        self.import_error: Exception | None = None
        self.session_manager: Any = None

        try:
            from winrt.windows.media.control import (  # type: ignore[import-not-found]
                GlobalSystemMediaTransportControlsSessionManager,
            )
        except ModuleNotFoundError as exc:
            self.import_error = exc
            self.manager_class: Any = None
        else:
            self.manager_class = GlobalSystemMediaTransportControlsSessionManager

    def check(self) -> str | None:
        if self.import_error is None:
            return None
        return "Soporte de Windows no instalado. Ejecuta: python -m pip install -e ."

    def get_current_track(self) -> Track | None:
        if self.import_error is not None:
            return None
        return self._run(self._get_current_track(), None)

    def get_position_seconds(self) -> float:
        if self.import_error is not None:
            return 0.0
        return self._run(self._get_position_seconds(), 0.0)

    def _run(self, awaitable: Any, fallback: Any) -> Any:
        try:
            return asyncio.run(awaitable)
        except Exception:
            return fallback

    async def _get_current_track(self) -> Track | None:
        session = await self._get_session()
        if session is None:
            return None

        properties = await session.try_get_media_properties_async()
        title = (getattr(properties, "title", "") or "").strip()
        if not title:
            return None

        artist = (getattr(properties, "artist", "") or "").strip() or "Unknown Artist"
        album = (getattr(properties, "album_title", "") or "").strip()
        status = windows_status_name(session.get_playback_info().playback_status)
        length_us = int(self._get_session_length_seconds(session) * 1_000_000)

        return Track(
            status=status,
            artist=artist,
            title=title,
            album=album,
            length_us=length_us,
        )

    async def _get_position_seconds(self) -> float:
        session = await self._get_session()
        if session is None:
            return 0.0
        timeline = session.get_timeline_properties()
        return seconds_from_timespan(getattr(timeline, "position", 0.0))

    async def _get_session(self) -> Any | None:
        if self.manager_class is None:
            return None

        manager = await self.manager_class.request_async()
        self.session_manager = manager
        sessions = list(manager.get_sessions())
        for session in sessions:
            source = str(getattr(session, "source_app_user_model_id", "") or "").lower()
            if self.player and self.player in source:
                return session

        return manager.get_current_session()

    def _get_session_length_seconds(self, session: Any) -> float:
        timeline = session.get_timeline_properties()
        start = seconds_from_timespan(getattr(timeline, "start_time", 0.0))
        end = seconds_from_timespan(getattr(timeline, "end_time", 0.0))
        if end > start:
            return end - start
        return end


def create_player_backend() -> PlayerctlBackend | WindowsMediaBackend:
    if platform.system().lower() == "windows":
        return WindowsMediaBackend(PLAYER)
    return PlayerctlBackend(PLAYER)


def main() -> None:
    console = Console()
    backend = create_player_backend()
    backend_error = backend.check()
    if backend_error is not None:
        console.print(f"[bold red]{backend_error}[/bold red]")
        raise SystemExit(1)

    cache: dict[tuple[str, str], Lyrics] = {}
    current_track: Track | None = None
    current_lyrics: Lyrics | None = None
    clock = PlaybackClock()
    last_resync_at = 0.0
    last_lyrics_fetch_at = 0.0

    with Live(render_waiting(backend.label), console=console, refresh_per_second=20, screen=True) as live:
        while True:
            track = backend.get_current_track()
            if track != current_track:
                current_track = track
                last_resync_at = 0.0
                last_lyrics_fetch_at = 0.0
                if track is None:
                    current_lyrics = None
                    clock.reset(0.0, False)
                    live.update(render_waiting(backend.label))
                else:
                    initial_position = backend.get_position_seconds()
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
                    observed_position = backend.get_position_seconds()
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


def seconds_from_timespan(value: Any) -> float:
    if hasattr(value, "total_seconds"):
        return max(0.0, float(value.total_seconds()))

    try:
        numeric_value = float(value)
    except (TypeError, ValueError):
        return 0.0

    if abs(numeric_value) > 1_000_000:
        return max(0.0, numeric_value / 10_000_000)
    return max(0.0, numeric_value)


def windows_status_name(status: Any) -> str:
    try:
        return WINDOWS_STATUS_NAMES.get(int(status), "Unknown")
    except (TypeError, ValueError):
        return str(status).split(".")[-1].title() or "Unknown"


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
            border_style="bright_cyan",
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

    content_width = scene_content_width(terminal_width)
    available_rows = max(terminal_height - 11, 8)
    scene_lines = build_synced_scene(
        sequence,
        current_index,
        position_seconds,
        content_width,
        available_rows,
    )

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
    available_rows: int,
) -> list[Text]:
    if not sequence:
        return [Text("", justify="center")]

    line = sequence[current_index]
    next_time = sequence[current_index + 1].time_seconds if current_index + 1 < len(sequence) else line.time_seconds + 4
    span = max(next_time - line.time_seconds, 0.8)
    progress = min(max((position_seconds - line.time_seconds) / span, 0.0), 1.0)
    wrapped = wrap_scene_line(line.text, content_width, available_rows)
    return build_progress_lines(wrapped, progress)


def build_synced_scene(
    sequence: list[LyricLine],
    current_index: int,
    position_seconds: float,
    content_width: int,
    available_rows: int,
) -> list[Text]:
    current_lines = build_active_scene(
        sequence,
        current_index,
        position_seconds,
        content_width,
        available_rows,
    )
    previous_rows = collect_context_rows(sequence, current_index - 1, -1, 1, content_width, past=True)
    next_rows = collect_context_rows(sequence, current_index + 1, 1, 1, content_width, past=False)

    lines: list[Text] = []
    if previous_rows:
        lines.extend(previous_rows)
        lines.append(Text(" "))
        lines.append(Text(" "))
    lines.extend(current_lines)
    if next_rows:
        lines.append(Text(" "))
        lines.append(Text(" "))
        lines.extend(next_rows)

    return center_scene_rows(lines, available_rows)


def build_active_scene(
    sequence: list[LyricLine],
    current_index: int,
    position_seconds: float,
    content_width: int,
    available_rows: int,
) -> list[Text]:
    return build_active_line(sequence, current_index, position_seconds, content_width, available_rows)


def center_scene_rows(rows: list[Text], available_rows: int) -> list[Text]:
    if not rows:
        return [Text(" ") for _ in range(available_rows)]
    if len(rows) >= available_rows:
        return rows[:available_rows]

    top_padding = max(0, (available_rows - len(rows)) // 2)
    bottom_padding = max(0, available_rows - len(rows) - top_padding)
    return [Text(" ") for _ in range(top_padding)] + rows + [Text(" ") for _ in range(bottom_padding)]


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


def scene_content_width(terminal_width: int) -> int:
    return max(20, terminal_width - 2)


def wrap_scene_line(value: str, max_width: int, available_rows: int) -> list[str]:
    cleaned = re.sub(r"\s+", " ", value).strip()
    if not cleaned:
        return [""]

    max_lines = 2
    wrapped = wrap_visual_line(cleaned, max_width)
    if len(wrapped) <= max_lines:
        return wrapped
    return compress_to_two_lines(cleaned, max_width)


def compress_to_two_lines(value: str, max_width: int) -> list[str]:
    words = value.split()
    if len(words) <= 1:
        return wrap_visual_line(value, max_width)[:2]

    best_pair: tuple[str, str] | None = None
    best_score: int | None = None
    for index in range(1, len(words)):
        first = " ".join(words[:index])
        second = " ".join(words[index:])
        if len(first) > max_width or len(second) > max_width:
            continue
        score = abs(len(first) - len(second))
        if best_score is None or score < best_score:
            best_score = score
            best_pair = (first, second)

    if best_pair is not None:
        return [best_pair[0], best_pair[1]]

    wrapped = wrap_visual_line(value, max_width)
    if len(wrapped) <= 2:
        return wrapped
    return [wrapped[0], " ".join(wrapped[1:])[:max_width]]


def build_progress_lines(lines: list[str], progress: float) -> list[Text]:
    full_text = " ".join(line.strip() for line in lines).strip()
    if not full_text:
        return [Text("", justify="center")]

    reveal_total = max(1, min(len(full_text), int(len(full_text) * progress)))
    rendered: list[Text] = []
    consumed = 0

    for index, line in enumerate(lines):
        separator = 1 if index > 0 else 0
        line_length = len(line.strip())
        visible_length = max(0, min(line_length, reveal_total - consumed - separator))
        rendered.append(build_progress_text(line, visible_length))
        consumed += separator + line_length

    return rendered


def build_progress_text(value: str, reveal_count: int) -> Text:
    reveal_count = max(1 if value.strip() else 0, min(len(value), reveal_count))
    revealed = value[:reveal_count]
    pending = value[reveal_count:]

    text = Text(justify="center")
    if value.strip():
        text.append("  ", style="on grey19")
    if revealed:
        text.append(revealed, style="bold black on bright_cyan")
    if pending:
        text.append(pending, style="bold bright_white on grey19")
    if value.strip():
        text.append("  ", style="on grey19")
    return text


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
