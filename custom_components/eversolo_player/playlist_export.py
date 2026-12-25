"""Export the Eversolo playback queue as HA-attribute-style files.

The export directory is a self-contained snapshot for other programs:
playlist.json / playlist.jsonl / playlist.txt / current_state.txt / tracks/*.txt
"""

from datetime import UTC, datetime
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote, urlencode

STATE_NAMES = {
    0: "idle",
    1: "stopped",
    3: "playing",
    4: "paused",
}

PLAYLIST_SOURCE = "Eversolo Queue"
PLAYLIST_APP_ID = "eversolo_player"
PLAYLIST_URI = "eversolo://queue"
INTEGRATION_ID = "AIKS"


def playlist_identifier(state: dict[str, Any], queue: dict[str, Any]) -> str:
    """Return a stable identifier for this device's Eversolo play queue."""
    device = state.get("deviceInfo") or {}
    mac = (
        str(device.get("net_mac") or "")
        .replace(":", "")
        .replace("-", "")
        .lower()
    )
    queue_id = queue.get("id")
    if queue_id is None:
        queue_id = 0
    if mac:
        return f"eversolo-{mac}-queue-{queue_id}"
    name = str(device.get("deviceName") or "player").lower()
    safe_name = re.sub(r"[^a-z0-9]+", "_", name).strip("_") or "player"
    return f"eversolo-{safe_name}-queue-{queue_id}"


def track_content_id(track: dict[str, Any], index: int) -> str:
    """Return the same eversolo:// URL that the media browser hands to HA."""
    music_id = track.get("id")
    music_type = track.get("type")
    if music_type is None:
        music_type = 1
    sort = track.get("sort")
    if sort is None:
        sort = 0
    query = urlencode({"type": int(music_type), "index": index, "sort": int(sort)})
    return f"eversolo://track/{quote(str(music_id), safe='')}?{query}"


def safe_filename(title: str) -> str:
    """Make a title safe to use as a Windows/POSIX file name."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().rstrip(".")
    return cleaned[:80] or "untitled"


def render_kv(attributes: dict[str, Any]) -> str:
    """Render one attribute block in the same key: value form as HA states."""
    lines: list[str] = []
    for key, value in attributes.items():
        if value is None:
            text = ""
        elif isinstance(value, bool):
            text = "true" if value else "false"
        elif isinstance(value, (dict, list)):
            text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        else:
            text = str(value).replace("\r", " ").replace("\n", " ")
        lines.append(f"{key}: {text}")
    return "\n".join(lines) + "\n"


def write_text(path: Path, text: str) -> None:
    """Write UTF-8 text with LF line endings, creating parent directories."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def build_track_attributes(
    track: dict[str, Any],
    index: int,
    state: dict[str, Any],
    exported_at: str,
    playlist_id: str | None = None,
) -> dict[str, Any]:
    """Build the HA-style attributes for one queue entry."""
    if playlist_id is None:
        playlist_id = playlist_identifier(state, {"id": 0})
    playing = state.get("playingMusic") or {}
    active = playing.get("id") == track.get("id")
    duration_ms = track.get("duration")
    duration = (
        round(float(duration_ms) / 1000, 3)
        if isinstance(duration_ms, (int, float))
        else None
    )
    if active:
        raw_position = state.get("position") or 0
        position = round(float(raw_position) / 1000, 3)
    else:
        position = 0
    entity_picture = track.get("albumArt") or track.get("albumArtBig")
    return {
        "queue_index": index,
        "queue_number": index + 1,
        "active": active,
        "media_content_id": track_content_id(track, index),
        "media_content_type": "music",
        "media_class": "music",
        "media_duration": duration,
        "media_position": position,
        "media_position_updated_at": exported_at,
        "media_title": track.get("title") or track.get("fileName") or "未知",
        "media_artist": track.get("artist") or "",
        "media_album_name": track.get("album") or "",
        "entity_picture": entity_picture or "",
        "thumbnail": entity_picture or "",
        "can_play": True,
        "can_expand": False,
        "music_id": track.get("id"),
        "music_type": track.get("type"),
        "extension": track.get("extension"),
        "sample_rate": track.get("sampleRate"),
        "bitrate": track.get("bitrate"),
        "channels": track.get("channels"),
        "is_lossless": track.get("isLossless"),
        "is_mqa": track.get("isMQA"),
        "source": PLAYLIST_SOURCE,
        "app_id": PLAYLIST_APP_ID,
        "integration_id": INTEGRATION_ID,
        "active_queue": playlist_id,
        "playlist_id": playlist_id,
        "playlist_uri": PLAYLIST_URI,
    }


def build_current_state(
    state: dict[str, Any], active_attrs: dict[str, Any] | None, exported_at: str
) -> dict[str, Any]:
    """Build the current-player attribute block."""
    music = state.get("playingMusic") or {}
    volume = state.get("volumeData") or {}
    max_volume = volume.get("maxVolume") or 200
    current_volume = volume.get("currenttVolume") or 0
    state_code = state.get("state")
    loop_model = state.get("loopModel")
    attrs: dict[str, Any] = {
        "state": STATE_NAMES.get(state_code, str(state_code)),
        "state_code": state_code,
        "source": "Eversolo Queue",
        "volume_level": round(float(current_volume) / float(max_volume), 4),
        "is_volume_muted": bool(volume.get("isMute")),
        "shuffle": loop_model == 2,
        "repeat": "one" if loop_model == 1 else "all" if loop_model == 0 else "off",
        "app_id": "eversolo_player",
        "integration_id": INTEGRATION_ID,
        "loop_model": loop_model,
    }
    if active_attrs is not None:
        for key in (
            "media_content_id",
            "media_content_type",
            "media_duration",
            "media_position",
            "media_position_updated_at",
            "media_title",
            "media_artist",
            "media_album_name",
            "entity_picture",
            "music_id",
            "music_type",
        ):
            attrs[key] = active_attrs[key]
    else:
        attrs.update(
            {
                "media_content_type": "music",
                "media_title": music.get("title") or "",
                "media_artist": music.get("artist") or "",
                "media_album_name": music.get("album") or "",
                "media_duration": round(float(state.get("duration") or 0) / 1000, 3),
                "media_position": round(float(state.get("position") or 0) / 1000, 3),
                "media_position_updated_at": exported_at,
                "entity_picture": music.get("albumArt") or music.get("albumArtBig") or "",
            }
        )
    device = state.get("deviceInfo") or {}
    attrs.update(
        {
            "device_class": "speaker",
            "friendly_name": device.get("deviceName") or "Eversolo Player",
            "model": device.get("model") or "",
            "sw_version": device.get("version") or "",
            "mac": device.get("net_mac") or "",
            "exported_at": exported_at,
        }
    )
    return attrs


def build_playlist_document(
    state: dict[str, Any],
    queue: dict[str, Any],
    exported_at: str | None = None,
) -> dict[str, Any]:
    """Build the complete playlist.json document from getState/getPlayQueue."""
    raw_array = queue.get("array") or []
    exported_at = exported_at or datetime.now(UTC).isoformat(timespec="milliseconds")
    playlist_id = playlist_identifier(state, queue)
    items = [
        build_track_attributes(track, index, state, exported_at, playlist_id)
        for index, track in enumerate(raw_array)
    ]
    active_index = next((i for i, item in enumerate(items) if item["active"]), None)
    active_attrs = items[active_index] if active_index is not None else None
    device = state.get("deviceInfo") or {}
    playback = build_current_state(state, active_attrs, exported_at)
    playback.update(
        {
            "source": PLAYLIST_SOURCE,
            "app_id": PLAYLIST_APP_ID,
            "integration_id": INTEGRATION_ID,
            "active_queue": playlist_id,
            "playlist_id": playlist_id,
            "playlist_uri": PLAYLIST_URI,
            "playlist_name": PLAYLIST_SOURCE,
        }
    )
    return {
        "source": "eversolo_player",
        "integration_id": INTEGRATION_ID,
        "exported_at": exported_at,
        "playlist_id": playlist_id,
        "active_queue": playlist_id,
        "playlist_uri": PLAYLIST_URI,
        "playlist_name": PLAYLIST_SOURCE,
        "device": {
            "name": device.get("deviceName"),
            "model": device.get("model"),
            "firmware": device.get("version"),
            "mac": device.get("net_mac"),
        },
        "queue": {
            "id": queue.get("id"),
            "total": queue.get("total", len(raw_array)),
            "total_duration_ms": queue.get("totalDuration"),
            "can_add_playlist": queue.get("canAddPlaylist"),
            "active_index": active_index,
            "active_music_id": (state.get("playingMusic") or {}).get("id"),
            "play_queue_changed_time": state.get("playQueueChangedTime"),
            "loop_model": state.get("loopModel"),
        },
        "playback": playback,
        "items": items,
        "raw_state": state,
        "raw_queue": queue,
    }


def write_playlist_export(
    directory: Path,
    state: dict[str, Any],
    queue: dict[str, Any],
    exported_at: str | None = None,
) -> dict[str, Any]:
    """Write all playlist snapshot files into directory and return the document."""
    document = build_playlist_document(state, queue, exported_at)
    exported_at = document["exported_at"]
    items = document["items"]
    playback = document["playback"]

    write_text(
        directory / "playlist.json",
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
    )
    write_text(
        directory / "playlist.jsonl",
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items),
    )
    write_text(
        directory / "raw_getState.json",
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
    )
    write_text(
        directory / "raw_getPlayQueue.json",
        json.dumps(queue, ensure_ascii=False, indent=2) + "\n",
    )
    write_text(directory / "current_state.txt", render_kv(playback))

    blocks = [
        "# Eversolo playlist snapshot",
        f"# exported_at: {exported_at}",
        f"# total: {len(items)}",
        f"# active_index: {document['queue']['active_index']}",
        "",
    ]
    tracks_dir = directory / "tracks"
    tracks_dir.mkdir(parents=True, exist_ok=True)
    for old_file in tracks_dir.iterdir():
        if old_file.is_file():
            old_file.unlink()

    for item in items:
        block = render_kv(item)
        blocks.append(f"--- queue_number: {item['queue_number']} ---")
        blocks.append(block)
        filename = f"{item['queue_number']:03d} {safe_filename(str(item['media_title']))}.txt"
        write_text(tracks_dir / filename, block)
    write_text(directory / "playlist.txt", "\n".join(blocks))
    return document
