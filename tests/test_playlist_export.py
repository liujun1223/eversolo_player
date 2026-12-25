"""Unit tests for HA-attribute-style playlist snapshot export."""

import json
from pathlib import Path
import sys

# ruff: noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from custom_components.eversolo_player.playlist_export import (
    build_playlist_document,
    build_track_attributes,
    playlist_identifier,
    render_kv,
    safe_filename,
    track_content_id,
    write_playlist_export,
)


def _track(track_id: int, title: str, index: int) -> dict[str, object]:
    if index == 1:
        artist = "王嘉文"
        album = "芳声再艳"
        duration = 288738
        album_art = "http://art.example/water.jpg"
    else:
        artist = f"Artist {index}"
        album = f"Album {index}"
        duration = 213200 + index
        album_art = f"http://art.example/{index}.jpg"
    return {
        "id": track_id,
        "type": 3,
        "title": title,
        "artist": artist,
        "album": album,
        "duration": duration,
        "albumArt": album_art,
        "sampleRate": 44100,
        "bitrate": 900000,
        "channels": 2,
        "extension": "flac",
        "isLossless": True,
        "isMQA": False,
    }


def _state() -> dict[str, object]:
    return {
        "state": 4,
        "position": 14333,
        "duration": 288738,
        "loopModel": 3,
        "playingMusic": {
            "id": -2065022334,
            "type": 3,
            "title": "水中花",
            "artist": "王嘉文",
            "album": "芳声再艳",
            "albumArt": "http://art.example/water.jpg",
        },
        "volumeData": {
            "maxVolume": 200,
            "currenttVolume": 164,
            "isMute": False,
        },
        "deviceInfo": {
            "deviceName": "DMP-A6",
            "model": "DMP-A6",
            "version": "v1.6.40",
            "net_mac": "80:0a:80:5c:ff:b3",
        },
    }


def _queue(total: int = 3) -> dict[str, object]:
    tracks = [
        _track(-1057454042, "Something's Missing", 0),
        _track(-2065022334, "水中花", 1),
        _track(1790071112, "A/B:C", 2),
    ]
    return {
        "id": 0,
        "total": total,
        "array": tracks[:total],
        "canAddPlaylist": False,
        "totalDuration": 5340767,
    }


def test_track_content_id_matches_media_browser() -> None:
    """Snapshot media_content_id uses the same URI as HA's media browser."""
    track = _queue()["array"][1]  # type: ignore[index]
    assert (
        track_content_id(track, 1)
        == "eversolo://track/-2065022334?type=3&index=1&sort=0"
    )


def test_playlist_identifier_has_no_aiks_prefix() -> None:
    """The aiks prefix was reverted; the identifier is just eversolo-..."""
    with_mac = playlist_identifier(
        _state(), {"id": 0}
    )
    assert with_mac == "eversolo-800a805cffb3-queue-0"
    fallback = playlist_identifier(
        {"deviceInfo": {"deviceName": "My Player"}}, {"id": 3}
    )
    assert fallback == "eversolo-my_player-queue-3"


def test_build_track_attributes_matches_ha_field_names() -> None:
    """Each track exposes screenshot-style media_* attributes."""
    state = _state()
    queue = _queue()
    attrs = build_track_attributes(queue["array"][1], 1, state, "2026-12-19T08:00:00+00:00")  # type: ignore[index]
    assert attrs["active"] is True
    assert attrs["media_content_type"] == "music"
    assert attrs["media_duration"] == 288.738
    assert attrs["media_position"] == 14.333
    assert attrs["media_position_updated_at"] == "2026-12-19T08:00:00+00:00"
    assert attrs["media_title"] == "水中花"
    assert attrs["media_artist"] == "王嘉文"
    assert attrs["media_album_name"] == "芳声再艳"
    assert attrs["entity_picture"] == "http://art.example/water.jpg"
    assert attrs["music_id"] == -2065022334
    assert attrs["music_type"] == 3
    assert attrs["source"] == "Eversolo Queue"
    assert attrs["app_id"] == "eversolo_player"
    assert attrs["integration_id"] == "AIKS"
    assert attrs["active_queue"] == "eversolo-800a805cffb3-queue-0"
    assert attrs["playlist_id"] == "eversolo-800a805cffb3-queue-0"
    assert attrs["playlist_uri"] == "eversolo://queue"

    first = build_track_attributes(queue["array"][0], 0, state, "now")  # type: ignore[index]
    assert first["active"] is False
    assert first["media_position"] == 0


def test_build_document_marks_active_track_and_playback() -> None:
    """playlist.json structure contains device, queue, playback and items."""
    document = build_playlist_document(
        _state(), _queue(), exported_at="2026-12-19T08:00:00+00:00"
    )
    assert document["exported_at"] == "2026-12-19T08:00:00+00:00"
    assert document["queue"]["total"] == 3
    assert document["queue"]["id"] == 0
    assert document["queue"]["total_duration_ms"] == 5340767
    assert document["queue"]["can_add_playlist"] is False
    assert document["queue"]["active_index"] == 1
    assert document["queue"]["active_music_id"] == -2065022334
    assert document["playback"]["state"] == "paused"
    assert document["playback"]["state_code"] == 4
    assert document["playback"]["media_title"] == "水中花"
    assert document["playback"]["media_position"] == 14.333
    assert document["playback"]["media_content_id"] == (
        "eversolo://track/-2065022334?type=3&index=1&sort=0"
    )
    assert document["playback"]["volume_level"] == 0.82
    assert document["playlist_id"] == "eversolo-800a805cffb3-queue-0"
    assert document["integration_id"] == "AIKS"
    assert document["active_queue"] == document["playlist_id"]
    assert document["playlist_uri"] == "eversolo://queue"
    assert document["playback"]["source"] == "Eversolo Queue"
    assert document["playback"]["app_id"] == "eversolo_player"
    assert document["playback"]["integration_id"] == "AIKS"
    assert document["playback"]["active_queue"] == document["playlist_id"]
    assert [item["active"] for item in document["items"]] == [False, True, False]
    assert all(
        item["playlist_id"] == document["playlist_id"] for item in document["items"]
    )
    assert all(item["integration_id"] == "AIKS" for item in document["items"])
    assert len(document["raw_queue"]["array"]) == 3


def test_render_kv_uses_screenshot_style() -> None:
    """The text form is key: value with lowercase booleans."""
    text = render_kv(
        {
            "media_content_type": "music",
            "media_duration": 288.738,
            "is_volume_muted": False,
            "active": True,
            "empty": None,
        }
    )
    assert text == (
        "media_content_type: music\n"
        "media_duration: 288.738\n"
        "is_volume_muted: false\n"
        "active: true\n"
        "empty: \n"
    )


def test_safe_filename_replaces_windows_forbidden_chars() -> None:
    """Track file names are derived from title but remain valid paths."""
    assert safe_filename('A/B:C*?"<>|') == "A_B_C______"
    assert safe_filename("   ") == "untitled"


def test_write_export_creates_all_files_and_cleans_stale_tracks(
    work_tmp_path: Path,
) -> None:
    """Writing a shorter queue removes old per-track files."""
    directory = work_tmp_path / "eversolo_playlist"
    document = write_playlist_export(
        directory, _state(), _queue(3), exported_at="2026-12-19T08:00:00+00:00"
    )
    assert len(document["items"]) == 3
    assert json.loads((directory / "playlist.json").read_text(encoding="utf-8"))[
        "queue"
    ]["active_index"] == 1
    assert len((directory / "playlist.jsonl").read_text(encoding="utf-8").splitlines()) == 3
    assert (directory / "playlist.txt").read_text(encoding="utf-8").count(
        "--- queue_number:"
    ) == 3
    assert (directory / "current_state.txt").exists()
    assert (directory / "raw_getState.json").exists()
    assert (directory / "raw_getPlayQueue.json").exists()
    track_files = sorted((directory / "tracks").glob("*.txt"))
    assert [p.name for p in track_files] == [
        "001 Something's Missing.txt",
        "002 水中花.txt",
        "003 A_B_C.txt",
    ]
    assert "media_title: 水中花" in (directory / "tracks" / "002 水中花.txt").read_text(
        encoding="utf-8"
    )
    current_state_text = (directory / "current_state.txt").read_text(encoding="utf-8")
    assert "source: Eversolo Queue" in current_state_text
    assert "active_queue: eversolo-800a805cffb3-queue-0" in current_state_text
    assert "integration_id: AIKS" in current_state_text
    assert "playlist_uri: eversolo://queue" in current_state_text
    track_text = (directory / "tracks" / "002 水中花.txt").read_text(encoding="utf-8")
    assert "playlist_id: eversolo-800a805cffb3-queue-0" in track_text
    assert "app_id: eversolo_player" in track_text
    assert "integration_id: AIKS" in track_text

    # The queue shrinks; old per-track files must disappear with it.
    write_playlist_export(directory, _state(), _queue(1))
    remaining = sorted((directory / "tracks").glob("*.txt"))
    assert [p.name for p in remaining] == ["001 Something's Missing.txt"]
    assert len(
        json.loads((directory / "playlist.json").read_text(encoding="utf-8"))["items"]
    ) == 1
    assert json.loads((directory / "playlist.json").read_text(encoding="utf-8"))[
        "queue"
    ]["active_index"] is None
    assert "state: paused" in (directory / "current_state.txt").read_text(
        encoding="utf-8"
    )
