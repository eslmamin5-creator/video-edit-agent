"""probe() reports DISPLAY dimensions: a clip stored landscape with a 90-degree rotation tag is portrait."""
import json
from types import SimpleNamespace

import pytest

from video_edit_agent.core import media


def _probe_with(monkeypatch, tmp_path, stream_extra):
    video = {"codec_type": "video", "codec_name": "hevc", "width": 3840, "height": 2160, "avg_frame_rate": "24/1", **stream_extra}
    out = json.dumps({"format": {"duration": "10.0"}, "streams": [video]})
    monkeypatch.setattr(media, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=out, stderr=""))
    return media.probe(tmp_path / "x.mov")


@pytest.mark.parametrize("extra", [{"side_data_list": [{"rotation": -90}]}, {"side_data_list": [{"rotation": 90}]}, {"tags": {"rotate": "90"}}, {"tags": {"rotate": "-90"}}, {"side_data_list": [{"rotation": 270}]}, {"side_data_list": [{"side_data_type": "Other"}, {"rotation": -90.0}]}])
def test_rotated_clip_is_portrait(monkeypatch, tmp_path, extra):
    info = _probe_with(monkeypatch, tmp_path, extra)
    assert (info.width, info.height) == (2160, 3840)


@pytest.mark.parametrize("extra", [{}, {"side_data_list": [{"rotation": 180}]}, {"tags": {"rotate": "0"}}])
def test_unrotated_or_flipped_clip_keeps_stored_dimensions(monkeypatch, tmp_path, extra):
    info = _probe_with(monkeypatch, tmp_path, extra)
    assert (info.width, info.height) == (3840, 2160)


@pytest.mark.parametrize("extra", [
    {"tags": {"rotate": "abc"}}, {"side_data_list": [{"rotation": "n/a"}]}, {"side_data_list": [{"rotation": "nan"}]},
    {"tags": {"rotate": "inf"}}, {"tags": None, "side_data_list": None}, {"side_data_list": ["junk"]},
])
def test_missing_or_invalid_rotation_falls_back_to_stored_geometry(monkeypatch, tmp_path, extra):
    info = _probe_with(monkeypatch, tmp_path, extra)
    assert (info.width, info.height) == (3840, 2160)


def test_unreadable_tag_still_uses_display_matrix(monkeypatch, tmp_path):
    info = _probe_with(monkeypatch, tmp_path, {"tags": {"rotate": "abc"}, "side_data_list": [{"rotation": -90}]})
    assert (info.width, info.height) == (2160, 3840)


def test_portrait_stored_clip_rotated_a_quarter_turn_becomes_landscape(monkeypatch, tmp_path):
    video = {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920, "avg_frame_rate": "30/1", "tags": {"rotate": "90"}}
    out = json.dumps({"format": {"duration": "1.0"}, "streams": [video]})
    monkeypatch.setattr(media, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=out, stderr=""))
    info = media.probe(tmp_path / "x.mp4")
    assert (info.width, info.height) == (1920, 1080)
