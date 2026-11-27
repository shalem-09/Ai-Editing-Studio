import io
import shutil
import subprocess
import sys
from types import SimpleNamespace
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

from backend import main as backend_main
from backend.main import app, ffmpeg_path


client = TestClient(app)


def test_health():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_storage_status_has_safe_categories():
    response = client.get("/api/storage")
    assert response.status_code == 200
    data = response.json()
    assert data["mode"] in {"space", "balanced", "quality"}
    assert "free" in data
    names = {item["name"] for item in data["categories"]}
    assert {"AI models", "Generated videos", "Generated images", "Audio files", "Temporary files", "Cache", "Previews"} <= names


def test_model_management_reports_licenses_and_requires_acceptance():
    response = client.get("/api/models")
    assert response.status_code == 200
    models = {model["id"]: model for model in response.json()["models"]}
    assert {"sd-turbo", "whisper-base"} <= models.keys()
    assert "Stability AI Community License" in models["sd-turbo"]["license"]
    assert "Apache-2.0" in models["whisper-base"]["license"]
    assert models["sd-turbo"]["estimated_bytes"] > 2_000_000_000
    denied = client.post("/api/models/sd-turbo/download", json={})
    assert denied.status_code == 400
    assert "review" in denied.json()["detail"].lower()


def test_ai_image_endpoint_does_not_fake_output_without_model(monkeypatch, tmp_path):
    monkeypatch.setattr(backend_main, "MODELS_DIR", tmp_path)
    response = client.post("/api/image/generate", json={"prompt": "A red fox"})
    assert response.status_code == 503
    assert "Download SD-Turbo" in response.json()["detail"]


def test_ai_upscale_requires_verified_model(monkeypatch, tmp_path):
    monkeypatch.setattr(backend_main, "MODELS_DIR", tmp_path)
    image = Image.new("RGB", (16, 16), (90, 40, 20))
    payload = io.BytesIO()
    image.save(payload, format="PNG")
    uploaded = client.post(
        "/api/media/upload?kind=image",
        files={"file": ("upscale-source.png", payload.getvalue(), "image/png")},
    )
    assert uploaded.status_code == 200
    media_id = uploaded.json()["id"]
    try:
        response = client.post(
            "/api/image/process",
            json={"media_id": media_id, "operation": "ai-upscale"},
        )
        assert response.status_code == 503
        assert "Download Real-ESRGAN" in response.json()["detail"]
    finally:
        client.delete(f"/api/media/{media_id}")


def test_project_creation():
    name = f"API test {uuid4().hex}"
    response = client.post("/api/projects", json={"name": name, "channel": "Kids"})
    assert response.status_code == 200
    project = next(project for project in response.json() if project["name"] == name)
    try:
        assert project["channel"] == "Kids"
    finally:
        with backend_main.engine.begin() as connection:
            connection.exec_driver_sql("DELETE FROM projects WHERE id = ?", (project["id"],))


def test_storage_mode_update():
    original = client.get("/api/storage").json()["mode"]
    try:
        response = client.post("/api/settings/storage-mode", json={"mode": "space"})
        assert response.status_code == 200
        assert response.json() == {"mode": "space"}
    finally:
        client.post("/api/settings/storage-mode", json={"mode": original})


def test_character_crud_shape():
    name = f"API Test {uuid4().hex}"
    response = client.post("/api/characters", json={"name": name, "description": "Friendly cartoon explorer"})
    assert response.status_code == 200
    character = next(item for item in response.json() if item["name"] == name)
    deleted = client.delete(f"/api/characters/{character['id']}")
    assert deleted.status_code == 200


def test_character_image_link_and_delete():
    image = Image.new("RGB", (24, 24), (200, 100, 40))
    payload = io.BytesIO()
    image.save(payload, format="PNG")
    uploaded = client.post(
        "/api/media/upload?kind=image",
        files={"file": ("character.png", payload.getvalue(), "image/png")},
    )
    assert uploaded.status_code == 200
    image_id = uploaded.json()["id"]
    character_id = None
    try:
        created = client.post(
            "/api/characters",
            json={"name": "Test Hero", "description": "Adventure explorer", "media_id": image_id},
        )
        assert created.status_code == 200
        character = next(item for item in created.json() if item["name"] == "Test Hero")
        character_id = character["id"]
        assert character["image_path"]
        deleted = client.delete(f"/api/characters/{character_id}")
        assert deleted.status_code == 200
        character_id = None
    finally:
        if character_id:
            client.delete(f"/api/characters/{character_id}")
        client.delete(f"/api/media/{image_id}")


def test_image_upload_processing_and_download():
    image = Image.new("RGB", (16, 16), (20, 40, 60))
    payload = io.BytesIO()
    image.save(payload, format="PNG")
    uploaded = client.post(
        "/api/media/upload?kind=image",
        files={"file": ("source.png", payload.getvalue(), "image/png")},
    )
    assert uploaded.status_code == 200
    source_id = uploaded.json()["id"]
    output_id = None
    try:
        processed = client.post(
            "/api/image/process",
            json={"media_id": source_id, "operation": "background-remove", "max_size": 512, "format": "png"},
        )
        assert processed.status_code == 200
        output_id = processed.json()["id"]
        response = client.get(f"/api/media/{output_id}/file")
        assert response.status_code == 200
        result_image = Image.open(io.BytesIO(response.content)).convert("RGBA")
        assert result_image.getpixel((0, 0))[3] == 0
    finally:
        client.delete(f"/api/media/{source_id}")
        if output_id:
            client.delete(f"/api/media/{output_id}")


def test_story_video_export_with_burned_subtitles():
    response = client.post(
        "/api/story/video",
        json={
            "story": "A little fox finds a forest.",
            "language": "English",
            "narration": True,
            "music": True,
            "resolution": "720p",
            "aspect": "16:9",
            "format": "mp4",
            "subtitles": True,
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    media_ids = [result["id"]]
    media_ids.extend(item["id"] for item in (result.get("narration"), result.get("music")) if item)
    try:
        probe = client.get(f"/api/media/{result['id']}/probe")
        assert probe.status_code == 200
        assert any(stream.get("codec_name") == "h264" for stream in probe.json()["streams"])
    finally:
        for media_id in media_ids:
            client.delete(f"/api/media/{media_id}")


def test_merge_silent_clips_keeps_audio_stream(tmp_path):
    executable = shutil.which("ffmpeg")
    if not executable:
        return
    ids = []
    outputs = []
    for color in ("blue", "red"):
        path = tmp_path / f"{color}.mp4"
        subprocess.run(
            [ffmpeg_path(), "-y", "-f", "lavfi", "-i", f"color=c={color}:s=64x64:d=0.5",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
            capture_output=True, check=True, timeout=30,
        )
        uploaded = client.post(
            "/api/media/upload?kind=video",
            files={"file": (path.name, path.read_bytes(), "video/mp4")},
        )
        assert uploaded.status_code == 200
        ids.append(uploaded.json()["id"])
    audio_path = tmp_path / "tone.wav"
    subprocess.run(
        [ffmpeg_path(), "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
         "-c:a", "pcm_s16le", str(audio_path)],
        capture_output=True, check=True, timeout=30,
    )
    uploaded_audio = client.post(
        "/api/media/upload?kind=audio",
        files={"file": (audio_path.name, audio_path.read_bytes(), "audio/wav")},
    )
    assert uploaded_audio.status_code == 200
    audio_id = uploaded_audio.json()["id"]
    try:
        merged = client.post(
            "/api/video/merge",
            json={"media_ids": ids, "resolution": "720p", "aspect": "16:9", "format": "mp4"},
        )
        assert merged.status_code == 200, merged.text
        outputs.append(merged.json()["id"])
        probe = client.get(f"/api/media/{outputs[0]}/probe")
        assert probe.status_code == 200
        assert any(stream.get("codec_type") == "audio" for stream in probe.json()["streams"])
        mixed = client.post(
            "/api/video/mix-audio",
            json={"video_id": ids[0], "audio_id": audio_id, "audio_volume": 0.25, "loop_audio": True},
        )
        assert mixed.status_code == 200, mixed.text
        outputs.append(mixed.json()["id"])
        mixed_probe = client.get(f"/api/media/{outputs[1]}/probe")
        assert mixed_probe.status_code == 200
        assert any(stream.get("codec_type") == "audio" for stream in mixed_probe.json()["streams"])
    finally:
        for media_id in ids + outputs + [audio_id]:
            client.delete(f"/api/media/{media_id}")


def _upload_test_media(path: Path, kind: str) -> int:
    content_type = {"video": "video/mp4", "audio": "audio/wav"}[kind]
    response = client.post(
        f"/api/media/upload?kind={kind}",
        files={"file": (path.name, path.read_bytes(), content_type)},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _make_short_av_clip(path: Path, color: str):
    subprocess.run(
        [ffmpeg_path(), "-y", "-f", "lavfi", "-i", f"color=c={color}:s=64x64:d=1",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-shortest",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
        capture_output=True, check=True, timeout=30,
    )


def test_fade_transition_merge_exports_playable_video(tmp_path):
    ids = []
    output_id = None
    for color in ("blue", "red"):
        path = tmp_path / f"{color}.mp4"
        _make_short_av_clip(path, color)
        ids.append(_upload_test_media(path, "video"))
    try:
        response = client.post(
            "/api/video/merge",
            json={"media_ids": ids, "resolution": "720p", "aspect": "16:9", "format": "mp4", "transition": "fade"},
        )
        assert response.status_code == 200, response.text
        output_id = response.json()["id"]
        probe = client.get(f"/api/media/{output_id}/probe")
        assert probe.status_code == 200
        assert any(stream.get("codec_type") == "video" for stream in probe.json()["streams"])
        assert any(stream.get("codec_type") == "audio" for stream in probe.json()["streams"])
    finally:
        for media_id in ids + ([output_id] if output_id else []):
            client.delete(f"/api/media/{media_id}")


def test_video_timeline_mixes_multiple_tracks(tmp_path):
    video_path = tmp_path / "source.mp4"
    audio_a = tmp_path / "voice.wav"
    audio_b = tmp_path / "music.wav"
    _make_short_av_clip(video_path, "blue")
    for path, frequency in ((audio_a, 440), (audio_b, 660)):
        subprocess.run(
            [ffmpeg_path(), "-y", "-f", "lavfi", "-i", f"sine=frequency={frequency}:duration=0.4",
             "-c:a", "pcm_s16le", str(path)],
            capture_output=True, check=True, timeout=30,
        )
    ids = [_upload_test_media(video_path, "video"), _upload_test_media(audio_a, "audio"), _upload_test_media(audio_b, "audio")]
    output_id = None
    try:
        response = client.post(
            "/api/video/timeline",
            json={
                "video_id": ids[0],
                "tracks": [
                    {"media_id": ids[1], "start_offset": 0.1, "volume": 0.4, "loop": True},
                    {"media_id": ids[2], "start_offset": 0.2, "volume": 0.25, "loop": True},
                ],
            },
        )
        assert response.status_code == 200, response.text
        output_id = response.json()["id"]
        assert response.json()["audio_tracks"] == 2
        probe = client.get(f"/api/media/{output_id}/probe")
        assert probe.status_code == 200
        assert any(stream.get("codec_type") == "audio" for stream in probe.json()["streams"])
    finally:
        for media_id in ids + ([output_id] if output_id else []):
            client.delete(f"/api/media/{media_id}")


def test_youtube_suggestions_are_local_and_editable():
    response = client.post(
        "/api/youtube/suggestions",
        json={"topic": "Minecraft building tips", "channel": "Gaming"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["titles"]
    assert "Minecraft" in data["description"]
    assert data["hashtags"]
    assert "Offline" in data["note"]


def test_generated_effects_can_be_mixed_and_downloaded():
    first = client.post("/api/sound-effect/generate", json={"effect": "Click", "duration": 0.5})
    second = client.post("/api/sound-effect/generate", json={"effect": "Pop", "duration": 0.5})
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    ids = [first.json()["id"], second.json()["id"]]
    mixed_id = None
    try:
        mixed = client.post("/api/audio/mix", json={"media_ids": ids, "volume": 0.6})
        assert mixed.status_code == 200, mixed.text
        mixed_id = mixed.json()["id"]
        response = client.get(f"/api/media/{mixed_id}/file")
        assert response.status_code == 200
        assert len(response.content) > 100
    finally:
        for media_id in ids + ([mixed_id] if mixed_id else []):
            client.delete(f"/api/media/{media_id}")


def test_storage_locations_update_and_reject_collision(tmp_path):
    original = client.get("/api/storage").json()["locations"]
    models = tmp_path / "models"
    cache = tmp_path / "cache"
    updated = client.post(
        "/api/settings/storage-locations",
        json={"models": str(models), "cache": str(cache)},
    )
    assert updated.status_code == 200, updated.text
    assert Path(updated.json()["models"]) == models.resolve()
    assert Path(updated.json()["cache"]) == cache.resolve()
    response = client.post(
        "/api/settings/storage-locations",
        json={"models": str(models), "cache": str(models)},
    )
    assert response.status_code == 422
    restored = client.post(
        "/api/settings/storage-locations",
        json={"models": original["models"], "cache": original["cache"]},
    )
    assert restored.status_code == 200, restored.text


def test_upload_rejects_unsupported_extensions_and_kinds():
    unsupported = client.post(
        "/api/media/upload?kind=image",
        files={"file": ("notes.exe", b"not an image", "application/octet-stream")},
    )
    assert unsupported.status_code == 415
    unknown_kind = client.post(
        "/api/media/upload?kind=other",
        files={"file": ("clip.mp4", b"not a video", "video/mp4")},
    )
    assert unknown_kind.status_code == 422


def test_video_thumbnail_candidates_are_real_1080p_frames(tmp_path):
    if not shutil.which("ffmpeg"):
        return
    source_path = tmp_path / "source.mp4"
    _make_short_av_clip(source_path, "blue")
    source_id = _upload_test_media(source_path, "video")
    output_ids = []
    try:
        response = client.post(
            "/api/video/thumbnails",
            json={"media_id": source_id, "count": 2},
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["thumbnails"]
        assert data["sampled_frames"] >= len(data["thumbnails"])
        assert "no generative AI" in data["selection"]
        for thumbnail in data["thumbnails"]:
            output_ids.append(thumbnail["id"])
            assert thumbnail["resolution"] == "1920x1080"
            downloaded = client.get(f"/api/media/{thumbnail['id']}/file")
            assert downloaded.status_code == 200
            with Image.open(io.BytesIO(downloaded.content)) as image:
                assert image.size == (1920, 1080)
    finally:
        for media_id in [source_id, *output_ids]:
            client.delete(f"/api/media/{media_id}")


def test_text_to_video_fails_clearly_without_selected_local_model(monkeypatch, tmp_path):
    monkeypatch.setattr(backend_main, "MODELS_DIR", tmp_path)
    response = client.post(
        "/api/video/text-to-video",
        json={"prompt": "A fox running through a forest", "resolution": "1080p"},
    )
    assert response.status_code == 503
    assert "Download SD-Turbo" in response.json()["detail"]


def test_text_to_video_renders_real_motion_clip_from_local_generated_frame(monkeypatch):
    generated_frame = Image.new("RGB", (512, 512), (80, 120, 180))

    class FakePipeline:
        def __call__(self, **_kwargs):
            return SimpleNamespace(images=[generated_frame])

    monkeypatch.setattr(backend_main, "_load_image_pipeline", lambda _operation: FakePipeline())
    monkeypatch.setattr(backend_main, "IMAGE_PIPELINE_DEVICE", "cpu")
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(Generator=lambda **_kwargs: object()))
    response = client.post(
        "/api/video/text-to-video",
        json={
            "prompt": "A fox running through a forest",
            "duration_seconds": 2,
            "resolution": "1080p",
            "format": "mp4",
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    try:
        assert result["generation"].startswith("SD-Turbo image")
        assert result["resolution_type"] == "upscaled from a 512x512 generated still"
        probe = client.get(f"/api/media/{result['id']}/probe")
        assert probe.status_code == 200
        assert any(stream.get("codec_type") == "video" for stream in probe.json()["streams"])
    finally:
        client.delete(f"/api/media/{result['id']}")


def test_image_resolution_export_has_exact_dimensions_and_reports_resampling():
    image = Image.new("RGB", (32, 24), (90, 40, 20))
    payload = io.BytesIO()
    image.save(payload, format="PNG")
    uploaded = client.post(
        "/api/media/upload?kind=image",
        files={"file": ("source.png", payload.getvalue(), "image/png")},
    )
    assert uploaded.status_code == 200
    source_id = uploaded.json()["id"]
    output_ids = []
    try:
        exports = (
            ("1080p", "16:9", (1920, 1080)),
            ("1080p", "9:16", (1080, 1920)),
            ("1080p", "1:1", (1080, 1080)),
            ("2160p", "16:9", (3840, 2160)),
            ("2160p", "9:16", (2160, 3840)),
        )
        for resolution, aspect, dimensions in exports:
            exported = client.post(
                "/api/image/export-resolution",
                json={"media_id": source_id, "resolution": resolution, "aspect": aspect},
            )
            assert exported.status_code == 200, exported.text
            result = exported.json()
            output_ids.append(result["id"])
            assert result["resolution"] == f"{dimensions[0]}x{dimensions[1]}"
            assert "does not add model-generated detail" in result["resizing"]
            downloaded = client.get(f"/api/media/{result['id']}/file")
            with Image.open(io.BytesIO(downloaded.content)) as exported_image:
                assert exported_image.size == dimensions
    finally:
        for media_id in [source_id, *output_ids]:
            client.delete(f"/api/media/{media_id}")
