from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import tempfile
import uuid
import textwrap
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
MEDIA_DIR = DATA_DIR / "media"
MODELS_DIR = DATA_DIR / "models"
CACHE_DIR = DATA_DIR / "cache"
TEMP_DIR = DATA_DIR / "temp"
PREVIEW_DIR = DATA_DIR / "previews"
DATA_DIR.mkdir(parents=True, exist_ok=True)
for directory in (MEDIA_DIR, MODELS_DIR, CACHE_DIR, TEMP_DIR, PREVIEW_DIR):
    directory.mkdir(parents=True, exist_ok=True)

MODEL_SPECS = {
    "sd-turbo": {
        "repo": "stabilityai/sd-turbo",
        "folder": "sd-turbo",
        "estimated_bytes": 2_600_000_000,
        "files": [
            "LICENSE.md", "README.md", "model_index.json",
            "scheduler/scheduler_config.json",
            "text_encoder/config.json", "text_encoder/model.fp16.safetensors",
            "tokenizer/merges.txt", "tokenizer/special_tokens_map.json",
            "tokenizer/tokenizer_config.json", "tokenizer/vocab.json",
            "unet/config.json", "unet/diffusion_pytorch_model.fp16.safetensors",
            "vae/config.json", "vae/diffusion_pytorch_model.fp16.safetensors",
        ],
        "license": "Stability AI Community License; commercial use requires registration; free up to USD $1M annual revenue under the agreement.",
    },
    "whisper-base": {
        "repo": "openai/whisper-base",
        "folder": "whisper-base",
        "estimated_bytes": 300_000_000,
        "files": [
            "README.md", "config.json", "generation_config.json", "merges.txt",
            "normalizer.json", "preprocessor_config.json", "special_tokens_map.json",
            "tokenizer.json", "tokenizer_config.json", "vocab.json", "model.safetensors",
        ],
        "license": "Apache-2.0",
    },
    "realesrgan-x4v3": {
        "repo": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-x4v3.pth",
        "folder": "realesrgan-x4v3",
        "file": "realesr-general-x4v3.pth",
        "estimated_bytes": 4_885_111,
        "files": ["realesr-general-x4v3.pth"],
        "license": "BSD-3-Clause; official compact general-image Real-ESRGAN model.",
    },
}
MODEL_JOBS: dict[str, dict] = {}
MODEL_JOBS_LOCK = threading.Lock()
MODEL_PROCESS_LOCK = threading.Lock()
AI_INFERENCE_LOCK = threading.Lock()
IMAGE_PIPELINE = None
IMAGE_PIPELINE_DEVICE = None
ASR_PIPELINE = None
ASR_PIPELINE_DEVICE = None
REALESRGAN_MODEL = None
REALESRGAN_DEVICE = None
ACTIVE_AI_MODEL = None

engine = create_engine(f"sqlite:///{DATA_DIR / 'studio.db'}", future=True)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    channel: Mapped[str]


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str]


class Media(Base):
    __tablename__ = "media"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    kind: Mapped[str]
    path: Mapped[str]
    size: Mapped[int]


class Character(Base):
    __tablename__ = "characters"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    description: Mapped[str]
    image_path: Mapped[str] = mapped_column(default="", server_default="")


Base.metadata.create_all(engine)

with engine.begin() as connection:
    character_columns = {
        row[1] for row in connection.exec_driver_sql("PRAGMA table_info(characters)").fetchall()
    }
    if "image_path" not in character_columns:
        connection.exec_driver_sql(
            "ALTER TABLE characters ADD COLUMN image_path VARCHAR NOT NULL DEFAULT ''"
        )

with Session(engine) as session:
    for key, default in (("models_path", MODELS_DIR), ("cache_path", CACHE_DIR)):
        setting = session.get(Setting, key)
        if setting:
            configured = Path(setting.value).expanduser().resolve()
            configured.mkdir(parents=True, exist_ok=True)
            if key == "models_path":
                MODELS_DIR = configured
            else:
                CACHE_DIR = configured


class ProjectCreate(BaseModel):
    name: str
    channel: Literal["Kids", "Gaming"] = "Kids"


class StorageModeUpdate(BaseModel):
    mode: Literal["space", "balanced", "quality"]


class StorageLocationsUpdate(BaseModel):
    models: str
    cache: str


class CharacterCreate(BaseModel):
    name: str
    description: str = ""
    media_id: int | None = None


class ExportRequest(BaseModel):
    media_id: int
    resolution: Literal["480p", "720p", "1080p", "1440p", "2160p"] = "1080p"
    aspect: Literal["16:9", "9:16", "1:1", "4:5"] = "16:9"
    format: Literal["mp4", "mov", "webm"] = "mp4"


class ImageExportRequest(BaseModel):
    media_id: int
    format: Literal["png", "jpg", "webp"] = "png"
    max_size: Literal[512, 1024, 2048, 3840] = 2048


class AudioExportRequest(BaseModel):
    media_id: int
    format: Literal["mp3", "wav", "flac"] = "mp3"


class VoiceRequest(BaseModel):
    text: str
    language: Literal["English", "Telugu", "Hindi", "Tamil", "Other"] = "English"
    voice: Literal["female", "male", "cartoon", "deep", "high", "robot", "monster"] = "female"
    pitch: int = 0
    speed: float = 1.0
    echo: bool = False
    consent: bool = True


class StoryVideoRequest(BaseModel):
    story: str
    language: Literal["English", "Telugu", "Hindi", "Tamil", "Other"] = "English"
    narration: bool = True
    resolution: Literal["720p", "1080p", "2160p"] = "1080p"
    aspect: Literal["16:9", "9:16", "1:1"] = "16:9"
    format: Literal["mp4", "mov", "webm"] = "mp4"
    music: bool = True
    subtitles: bool = True


class VideoTrimRequest(BaseModel):
    media_id: int
    start: str = "00:00:00"
    end: str = ""
    aspect: Literal["16:9", "9:16", "1:1"] = "16:9"
    resolution: Literal["480p", "720p", "1080p", "2160p"] = "1080p"
    format: Literal["mp4", "mov", "webm"] = "mp4"
    speed: float = 1.0
    preset: Literal["standard", "gta5-highlights", "wwe2k25-match"] = "standard"
    overlay_text: str = ""


class VideoSplitRequest(BaseModel):
    media_id: int
    split_time: str = "00:00:00"
    format: Literal["mp4", "mov", "webm"] = "mp4"


class VideoMergeRequest(BaseModel):
    media_ids: list[int]
    resolution: Literal["720p", "1080p", "2160p"] = "1080p"
    aspect: Literal["16:9", "9:16", "1:1"] = "16:9"
    format: Literal["mp4", "mov", "webm"] = "mp4"
    transition: Literal["cut", "fade"] = "cut"


class VideoAudioMixRequest(BaseModel):
    video_id: int
    audio_id: int
    start_offset: float = 0
    video_volume: float = 1
    audio_volume: float = 0.4
    loop_audio: bool = True
    format: Literal["mp4", "mov", "webm"] = "mp4"


class AudioTimelineTrack(BaseModel):
    media_id: int
    start_offset: float = Field(default=0, ge=0, le=600)
    volume: float = Field(default=0.35, ge=0, le=2)
    loop: bool = True


class VideoTimelineRequest(BaseModel):
    video_id: int
    tracks: list[AudioTimelineTrack] = Field(min_length=1, max_length=8)
    video_volume: float = Field(default=1, ge=0, le=2)
    format: Literal["mp4", "mov", "webm"] = "mp4"


class ImageProcessRequest(BaseModel):
    media_id: int
    operation: Literal["enhance", "upscale", "ai-upscale", "thumbnail", "background-remove"] = "enhance"
    max_size: Literal[512, 1024, 2048, 3840] = 2048
    format: Literal["png", "jpg", "webp"] = "png"


class ImageResolutionExportRequest(BaseModel):
    media_id: int
    resolution: Literal["1080p", "2160p"] = "1080p"
    aspect: Literal["16:9", "9:16", "1:1"] = "16:9"
    format: Literal["png", "jpg", "webp"] = "jpg"


class MusicRequest(BaseModel):
    style: Literal["Gaming", "Cinematic", "Kids", "Emotional", "Suspense", "Happy", "Adventure"] = "Cinematic"
    duration: float = 10
    volume: float = 0.35


class SoundEffectRequest(BaseModel):
    effect: Literal[
        "Whoosh", "Click", "Pop", "Win", "Alert", "Magic",
        "Footsteps", "Explosion", "Rain", "Thunder", "Wind", "Fire", "Cartoon", "Gaming",
    ] = "Whoosh"
    duration: float = 2


class ImageGenerationRequest(BaseModel):
    prompt: str
    operation: Literal["text-to-image", "image-to-image"] = "text-to-image"
    media_id: int | None = None
    width: Literal[512, 768] = 512
    height: Literal[512, 768] = 512
    strength: float = 0.65
    seed: int | None = None


class ThumbnailGenerationRequest(BaseModel):
    media_id: int
    count: int = Field(default=3, ge=1, le=6)


class TextToVideoRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    duration_seconds: int = Field(default=4, ge=2, le=8)
    resolution: Literal["1080p", "2160p"] = "1080p"
    aspect: Literal["16:9", "9:16", "1:1"] = "16:9"
    format: Literal["mp4", "webm"] = "mp4"


class SubtitleRequest(BaseModel):
    media_id: int
    language: str | None = None
    translate_to_english: bool = False


class ModelDownloadRequest(BaseModel):
    license_acknowledged: bool = False


class YouTubeSuggestionRequest(BaseModel):
    topic: str
    channel: Literal["Kids", "Gaming", "General"] = "General"


app = FastAPI(title="AI Creator Studio", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "tauri://localhost"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def directory_size(directory: Path) -> int:
    if not directory.exists():
        return 0
    return sum(path.stat().st_size for path in directory.rglob("*") if path.is_file())


def disk_free() -> int:
    usage = shutil.disk_usage(BASE_DIR)
    return usage.free


def safe_category(name: str, directory: Path, detail: str) -> dict:
    return {"name": name, "size": directory_size(directory), "detail": detail}


def get_storage_mode() -> str:
    with Session(engine) as session:
        setting = session.get(Setting, "storage_mode")
        return setting.value if setting else "space"


def ffmpeg_path(name: str = "ffmpeg") -> str:
    found = shutil.which(name)
    if found:
        return found
    candidates = [
        Path(r"C:\Users\shalem\AppData\Local\Microsoft\WinGet\Packages"),
        Path(r"C:\ffmpeg\bin"),
    ]
    for base in candidates:
        if not base.exists():
            continue
        matches = list(base.rglob(f"{name}.exe"))
        if matches:
            return str(matches[0])
    raise HTTPException(status_code=503, detail=f"{name} is not installed or not on PATH")


def resolution_value(resolution: str) -> tuple[int, int]:
    return {
        "480p": (854, 480),
        "720p": (1280, 720),
        "1080p": (1920, 1080),
        "1440p": (2560, 1440),
        "2160p": (3840, 2160),
    }[resolution]


def video_stream_info(path: str) -> dict:
    result = subprocess.run(
        [ffmpeg_path("ffprobe"), "-v", "error", "-show_entries",
         "format=duration:stream=codec_type,width,height", "-of", "json", path],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        raise HTTPException(status_code=422, detail=result.stderr.strip()[-1000:] or "Unable to inspect video")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise HTTPException(status_code=422, detail="Unable to read video metadata") from error


@lru_cache(maxsize=1)
def nvenc_available() -> bool:
    result = subprocess.run(
        [ffmpeg_path("ffmpeg"), "-hide_banner", "-encoders"],
        capture_output=True, text=True, timeout=30,
    )
    return result.returncode == 0 and "h264_nvenc" in result.stdout


def video_encoding_options(output_format: str) -> list[str]:
    if output_format == "webm":
        return ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "4", "-crf", "32"]
    if nvenc_available():
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23", "-b:v", "0"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]


def run_video_command(command: list[str], timeout: int) -> subprocess.CompletedProcess:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if result.returncode == 0 or "h264_nvenc" not in command:
        return result
    fallback = command.copy()
    fallback[fallback.index("h264_nvenc")] = "libx264"
    fallback[fallback.index("p4")] = "veryfast"
    quality_index = fallback.index("-cq")
    fallback[quality_index:quality_index + 4] = ["-crf", "23"]
    return subprocess.run(fallback, capture_output=True, text=True, timeout=timeout)


MODEL_DOWNLOAD_SCRIPT = r"""
import json, sys, time
from huggingface_hub import HfApi, hf_hub_download
from tqdm.auto import tqdm

mode, source, target, settings = sys.argv[1], sys.argv[2], sys.argv[3], json.loads(sys.argv[4])
class Progress(tqdm):
    current_name = ""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.last_emit = 0.0
    def update(self, n=1):
        self.n += n
        now = time.monotonic()
        if now - self.last_emit >= 0.25 or self.n >= (self.total or 0):
            print(json.dumps({"event": "progress", "name": self.current_name,
                              "current": self.n, "total": self.total or 0}), flush=True)
            self.last_emit = now
        return True
if mode == "url":
    import os, urllib.request
    import pathlib
    name = settings["filename"]
    expected_size = settings["size"]
    destination = pathlib.Path(target) / name
    partial = destination.with_suffix(destination.suffix + ".part")
    offset = partial.stat().st_size if partial.exists() else 0
    if offset == expected_size:
        os.replace(partial, destination)
        files = [{"name": name, "size": expected_size}]
        print(json.dumps({"event": "manifest", "files": files, "total": expected_size}), flush=True)
        print(json.dumps({"event": "file", "name": name}), flush=True)
        print(json.dumps({"event": "progress", "name": name, "current": expected_size, "total": expected_size}), flush=True)
        print(json.dumps({"event": "done"}), flush=True)
        sys.exit(0)
    if offset > expected_size:
        partial.unlink()
        offset = 0
    request = urllib.request.Request(source, headers={"User-Agent": "AI-Creator-Studio/1.0"})
    if offset:
        request.add_header("Range", "bytes=" + str(offset) + "-")
    with urllib.request.urlopen(request, timeout=30) as response:
        if offset and response.status != 206:
            offset = 0
        total = expected_size
        if response.headers.get("Content-Length"):
            remaining = int(response.headers["Content-Length"])
            if response.status == 206:
                total = offset + remaining
            elif remaining != expected_size:
                raise RuntimeError("Release asset size does not match the verified model manifest.")
    print(json.dumps({"event": "manifest", "files": [{"name": name, "size": total}], "total": total}), flush=True)
    print(json.dumps({"event": "file", "name": name}), flush=True)
    request = urllib.request.Request(source, headers={"User-Agent": "AI-Creator-Studio/1.0"})
    if offset:
        request.add_header("Range", "bytes=" + str(offset) + "-")
    with urllib.request.urlopen(request, timeout=30) as response:
        if offset and response.status != 206:
            offset = 0
        downloaded = offset
        mode = "ab" if offset else "wb"
        with partial.open(mode) as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                downloaded += len(chunk)
                print(json.dumps({"event": "progress", "name": name, "current": downloaded, "total": total}), flush=True)
    if partial.stat().st_size != expected_size:
        raise RuntimeError("Downloaded Real-ESRGAN model size failed verification.")
    os.replace(partial, destination)
    files = [{"name": name, "size": expected_size}]
else:
    repo, requested = source, settings["files"]
    entries = HfApi().model_info(repo_id=repo, files_metadata=True).siblings
    by_name = {entry.rfilename: entry for entry in entries}
    files = [{"name": name, "size": int(getattr(by_name[name], "size", 0) or 0)}
             for name in requested if name in by_name]
    missing = [name for name in requested if name not in by_name]
    if missing:
        raise RuntimeError("Model files not found: " + ", ".join(missing))
    print(json.dumps({"event": "manifest", "files": files,
                      "total": sum(item["size"] for item in files)}), flush=True)
    for item in files:
        Progress.current_name = item["name"]
        print(json.dumps({"event": "file", "name": item["name"]}), flush=True)
        hf_hub_download(repo_id=repo, filename=item["name"], local_dir=target,
                        tqdm_class=Progress)
print(json.dumps({"event": "done"}), flush=True)
"""


def public_model_job(job_id: str) -> dict:
    with MODEL_JOBS_LOCK:
        job = MODEL_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Model download job not found.")
        return {key: value for key, value in job.items() if key != "process"}


def run_model_download(job_id: str, model_id: str, target: Path) -> None:
    spec = MODEL_SPECS[model_id]
    with MODEL_JOBS_LOCK:
        job = MODEL_JOBS[job_id]
        if job.get("cancel_requested"):
            job["status"] = "cancelled"
            return
        job["status"] = "downloading"
        job["message"] = "Connecting to verified model source..."
    download_mode = "url" if "file" in spec else "hf"
    settings = (
        {"filename": spec["file"], "size": spec["estimated_bytes"]}
        if download_mode == "url" else {"files": spec["files"]}
    )
    command = [
        sys.executable, "-u", "-c", MODEL_DOWNLOAD_SCRIPT,
        download_mode, spec["repo"], str(target), json.dumps(settings),
    ]
    try:
        process = subprocess.Popen(
            command, cwd=BASE_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            env={**os.environ, "HF_HUB_DISABLE_PROGRESS_BARS": "1"},
        )
        with MODEL_JOBS_LOCK:
            job = MODEL_JOBS[job_id]
            job["process"] = process
            cancel_requested = job.get("cancel_requested", False)
        if cancel_requested:
            process.terminate()
        if process.stdout:
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    with MODEL_JOBS_LOCK:
                        MODEL_JOBS[job_id]["message"] = line.strip()[-300:]
                    continue
                with MODEL_JOBS_LOCK:
                    job = MODEL_JOBS[job_id]
                    if event["event"] == "manifest":
                        job["total_bytes"] = event["total"]
                        job["files"] = event["files"]
                        job["status"] = "downloading"
                        job["message"] = "Downloading model files (resumable)..."
                    elif event["event"] == "file":
                        job["current_file"] = event["name"]
                    elif event["event"] == "progress":
                        files = job.get("files", [])
                        current_index = next(
                            (index for index, file in enumerate(files) if file["name"] == event["name"]),
                            0,
                        )
                        completed = sum(
                            file["size"] for file in files[:current_index]
                        )
                        job["current_bytes"] = min(
                            job.get("total_bytes", 0),
                            completed + int(event["current"]),
                        )
                    elif event["event"] == "done":
                        job["message"] = "All model files downloaded."
        return_code = process.wait()
        with MODEL_JOBS_LOCK:
            job = MODEL_JOBS[job_id]
            job["process"] = None
            if job.get("cancel_requested"):
                job["status"] = "cancelled"
                job["message"] = "Download cancelled. Completed files are retained for resume."
            elif return_code == 0:
                job["status"] = "complete"
                job["current_bytes"] = job.get("total_bytes", 0)
                job["message"] = "Model downloaded and verified."
            else:
                job["status"] = "failed"
                job["message"] = job.get("message") or f"Download failed (exit code {return_code})."
    except Exception as error:
        with MODEL_JOBS_LOCK:
            job = MODEL_JOBS[job_id]
            job["process"] = None
            job["status"] = "cancelled" if job.get("cancel_requested") else "failed"
            job["message"] = str(error)[:500]


@app.get("/api/models")
def list_local_models():
    models = []
    for model_id, spec in MODEL_SPECS.items():
        path = MODELS_DIR / spec["folder"]
        if model_id == "sd-turbo":
            ready = (
                (path / "unet" / "diffusion_pytorch_model.fp16.safetensors").is_file()
                and (path / "text_encoder" / "model.fp16.safetensors").is_file()
                and (path / "vae" / "diffusion_pytorch_model.fp16.safetensors").is_file()
            )
        elif model_id == "whisper-base":
            ready = (path / "model.safetensors").is_file()
        else:
            ready = (path / spec["file"]).is_file()
        models.append({
            "id": model_id,
            "name": {
                "sd-turbo": "SD-Turbo (image generation)",
                "whisper-base": "Whisper Base (multilingual subtitles)",
                "realesrgan-x4v3": "Real-ESRGAN x4v3 (AI image upscaling)",
            }[model_id],
            "repository": spec["repo"],
            "license": spec["license"],
            "path": str(path),
            "ready": ready,
            "size_bytes": directory_size(path),
            "estimated_bytes": spec["estimated_bytes"],
            "download_available": True,
            "gpu_recommendation": "512 px, FP16, 6 GB VRAM" if model_id == "sd-turbo" else "GPU or CPU",
        })
    with MODEL_JOBS_LOCK:
        jobs = [{key: value for key, value in job.items() if key != "process"}
                for job in MODEL_JOBS.values()]
    try:
        import torch
        torch_installed = True
        cuda = torch.cuda.is_available()
        gpu = torch.cuda.get_device_name(0) if cuda else None
        cuda_runtime = torch.version.cuda
    except ImportError:
        torch_installed = False
        cuda, gpu, cuda_runtime = False, None, None
    return {
        "models": models,
        "jobs": jobs,
        "runtime": {"torch_installed": torch_installed, "cuda_build": cuda_runtime is not None, "cuda_available": cuda,
                    "gpu": gpu, "cuda_runtime": cuda_runtime},
        "models_directory": str(MODELS_DIR),
        "free_disk_bytes": disk_free(),
    }


@app.post("/api/models/{model_id}/download")
def start_model_download(model_id: str, payload: ModelDownloadRequest):
    if model_id not in MODEL_SPECS:
        raise HTTPException(status_code=404, detail="Unknown supported model.")
    spec = MODEL_SPECS[model_id]
    if model_id == "sd-turbo" and not payload.license_acknowledged:
        raise HTTPException(
            status_code=400,
            detail="Review the Stability AI Community License and confirm acceptance before downloading SD-Turbo.",
        )
    target = (MODELS_DIR / spec["folder"]).resolve()
    if MODELS_DIR.resolve() not in target.parents:
        raise HTTPException(status_code=422, detail="Model path is outside the configured model directory.")
    with MODEL_JOBS_LOCK:
        if any(job["model_id"] == model_id and job["status"] in {"starting", "downloading"}
               for job in MODEL_JOBS.values()):
            raise HTTPException(status_code=409, detail="This model is already downloading.")
        job_id = uuid.uuid4().hex
        MODEL_JOBS[job_id] = {
            "id": job_id, "model_id": model_id, "status": "starting",
            "message": "Preparing resumable model download.", "current_bytes": 0,
            "total_bytes": 0, "files": [], "current_file": "",
            "target": str(target), "process": None, "cancel_requested": False,
        }
    target.mkdir(parents=True, exist_ok=True)
    thread = threading.Thread(target=run_model_download, args=(job_id, model_id, target), daemon=True)
    thread.start()
    return public_model_job(job_id)


@app.post("/api/models/jobs/{job_id}/cancel")
def cancel_model_download(job_id: str):
    with MODEL_JOBS_LOCK:
        job = MODEL_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Model download job not found.")
        if job["status"] not in {"starting", "downloading"}:
            return {key: value for key, value in job.items() if key != "process"}
        job["cancel_requested"] = True
        process = job.get("process")
        if process:
            process.terminate()
        else:
            job["status"] = "cancelled"
            job["message"] = "Download cancelled."
    return public_model_job(job_id)


def _release_ai_pipeline(except_model: str | None = None) -> None:
    global IMAGE_PIPELINE, IMAGE_PIPELINE_DEVICE, ASR_PIPELINE, ASR_PIPELINE_DEVICE
    global REALESRGAN_MODEL, REALESRGAN_DEVICE, ACTIVE_AI_MODEL
    import torch
    released = False

    if except_model != "image" and IMAGE_PIPELINE is not None:
        IMAGE_PIPELINE = None
        IMAGE_PIPELINE_DEVICE = None
        released = True
    if except_model != "whisper" and ASR_PIPELINE is not None:
        ASR_PIPELINE = None
        ASR_PIPELINE_DEVICE = None
        released = True
    if except_model != "realesrgan" and REALESRGAN_MODEL is not None:
        REALESRGAN_MODEL = None
        REALESRGAN_DEVICE = None
        released = True
    if released and torch.cuda.is_available():
        torch.cuda.empty_cache()
    ACTIVE_AI_MODEL = except_model


def _load_realesrgan():
    global REALESRGAN_MODEL, REALESRGAN_DEVICE, ACTIVE_AI_MODEL
    import torch
    from torch import nn
    from torch.nn import functional as torch_functional

    weight_path = MODELS_DIR / MODEL_SPECS["realesrgan-x4v3"]["folder"] / MODEL_SPECS["realesrgan-x4v3"]["file"]
    if not weight_path.is_file():
        raise HTTPException(status_code=503, detail="Download Real-ESRGAN x4v3 in Storage before AI upscaling.")
    if REALESRGAN_MODEL is not None:
        return REALESRGAN_MODEL

    class SRVGGNetCompact(nn.Module):
        def __init__(self):
            super().__init__()
            body = [nn.Conv2d(3, 64, 3, 1, 1), nn.PReLU(num_parameters=64)]
            for _ in range(32):
                body.extend([nn.Conv2d(64, 64, 3, 1, 1), nn.PReLU(num_parameters=64)])
            body.append(nn.Conv2d(64, 3 * 4 * 4, 3, 1, 1))
            self.body = nn.ModuleList(body)
            self.upsampler = nn.PixelShuffle(4)

        def forward(self, image):
            result = image
            for layer in self.body:
                result = layer(result)
            result = self.upsampler(result)
            return result + torch_functional.interpolate(image, scale_factor=4, mode="nearest")

    model = SRVGGNetCompact()
    try:
        checkpoint = torch.load(weight_path, map_location="cpu", weights_only=True)
        state = checkpoint.get("params_ema", checkpoint.get("params", checkpoint))
        model.load_state_dict(state, strict=True)
        device = "cuda" if torch.cuda.is_available() else "cpu"
        model.eval().to(device)
    except Exception as error:
        raise HTTPException(status_code=503, detail=f"Could not load Real-ESRGAN weights: {error}") from error
    REALESRGAN_MODEL = model
    REALESRGAN_DEVICE = device
    ACTIVE_AI_MODEL = "realesrgan-x4v3"
    return model


def _upscale_image_with_realesrgan(source_path: str, max_size: int, output_path: Path) -> dict:
    import numpy as np
    import torch
    from PIL import Image

    weight_path = MODELS_DIR / MODEL_SPECS["realesrgan-x4v3"]["folder"] / MODEL_SPECS["realesrgan-x4v3"]["file"]
    if not weight_path.is_file():
        raise HTTPException(status_code=503, detail="Download Real-ESRGAN x4v3 in Storage before AI upscaling.")
    with AI_INFERENCE_LOCK:
        _release_ai_pipeline(except_model="realesrgan")
        model = _load_realesrgan()
        try:
            with Image.open(source_path) as source:
                original_size = source.size
                image = source.convert("RGB")
                input_scale = min(1.0, 960 / max(image.width, image.height))
                if input_scale < 1:
                    image = image.resize(
                        (max(1, round(image.width * input_scale)), max(1, round(image.height * input_scale))),
                        Image.Resampling.LANCZOS,
                    )
                tensor = torch.from_numpy(np.asarray(image, dtype=np.float32).copy())
                tensor = tensor.permute(2, 0, 1).unsqueeze(0).div_(255).to(REALESRGAN_DEVICE)
            with torch.inference_mode():
                output = model(tensor).squeeze(0).clamp_(0, 1).mul_(255).byte()
            result = Image.fromarray(output.permute(1, 2, 0).cpu().numpy(), mode="RGB")
            if max(result.size) > max_size:
                result.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            result.save(output_path, optimize=True)
        except Exception as error:
            if REALESRGAN_DEVICE == "cuda" and "out of memory" in str(error).lower():
                _release_ai_pipeline()
                raise HTTPException(
                    status_code=503,
                    detail="Real-ESRGAN ran out of GPU memory. Close other GPU applications and retry with a smaller source image.",
                ) from error
            raise HTTPException(status_code=422, detail=f"AI image upscaling failed: {error}") from error
        return {
            "device": REALESRGAN_DEVICE,
            "source_width": original_size[0],
            "source_height": original_size[1],
            "width": result.width,
            "height": result.height,
            "model": "Real-ESRGAN x4v3",
        }


def _load_image_pipeline(operation: str):
    global IMAGE_PIPELINE, IMAGE_PIPELINE_DEVICE, ACTIVE_AI_MODEL
    model_path = MODELS_DIR / MODEL_SPECS["sd-turbo"]["folder"]
    if not (model_path / "unet" / "diffusion_pytorch_model.fp16.safetensors").is_file():
        raise HTTPException(status_code=503, detail="Download SD-Turbo from Model Management before generating images.")
    try:
        import torch
        from diffusers import StableDiffusionImg2ImgPipeline, StableDiffusionPipeline
    except ImportError as error:
        raise HTTPException(status_code=503, detail=f"Local image runtime is not installed: {error}") from error
    if IMAGE_PIPELINE is not None:
        expected = "image-to-image" if isinstance(IMAGE_PIPELINE, StableDiffusionImg2ImgPipeline) else "text-to-image"
        if expected == operation:
            return IMAGE_PIPELINE
        _release_ai_pipeline()
    _release_ai_pipeline(except_model="image")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    pipeline_type = StableDiffusionImg2ImgPipeline if operation == "image-to-image" else StableDiffusionPipeline
    try:
        pipeline = pipeline_type.from_pretrained(
            str(model_path), torch_dtype=torch.float16 if device == "cuda" else torch.float32,
            variant="fp16", use_safetensors=True, local_files_only=True,
            safety_checker=None, requires_safety_checker=False, low_cpu_mem_usage=True,
        )
        if device == "cuda":
            pipeline.enable_model_cpu_offload(gpu_id=0)
            pipeline.enable_attention_slicing("max")
            pipeline.enable_vae_slicing()
        else:
            pipeline.to("cpu")
    except Exception as error:
        if device == "cuda" and "out of memory" in str(error).lower():
            torch.cuda.empty_cache()
            pipeline = pipeline_type.from_pretrained(
                str(model_path), torch_dtype=torch.float32, variant="fp16",
                use_safetensors=True, local_files_only=True,
                safety_checker=None, requires_safety_checker=False, low_cpu_mem_usage=True,
            ).to("cpu")
            device = "cpu"
        else:
            raise HTTPException(status_code=503, detail=f"Could not load local SD-Turbo: {error}") from error
    IMAGE_PIPELINE = pipeline
    IMAGE_PIPELINE_DEVICE = device
    ACTIVE_AI_MODEL = "sd-turbo"
    return pipeline


def _load_asr_pipeline():
    global ASR_PIPELINE, ASR_PIPELINE_DEVICE, ACTIVE_AI_MODEL
    model_path = MODELS_DIR / MODEL_SPECS["whisper-base"]["folder"]
    if not (model_path / "model.safetensors").is_file():
        raise HTTPException(status_code=503, detail="Download Whisper Base from Model Management before creating subtitles.")
    try:
        import torch
        from transformers import pipeline
    except ImportError as error:
        raise HTTPException(status_code=503, detail=f"Local transcription runtime is not installed: {error}") from error
    if ASR_PIPELINE is not None:
        return ASR_PIPELINE
    _release_ai_pipeline()
    device = 0 if torch.cuda.is_available() else -1
    try:
        asr = pipeline(
            "automatic-speech-recognition",
            model=str(model_path),
            tokenizer=str(model_path),
            feature_extractor=str(model_path),
            dtype=torch.float16 if device == 0 else torch.float32,
            device=device,
            model_kwargs={"use_safetensors": True, "low_cpu_mem_usage": True},
        )
    except Exception as error:
        raise HTTPException(status_code=503, detail=f"Could not load local Whisper Base: {error}") from error
    ASR_PIPELINE = asr
    ASR_PIPELINE_DEVICE = "cuda" if device == 0 else "cpu"
    ACTIVE_AI_MODEL = "whisper-base"
    return ASR_PIPELINE


@app.post("/api/image/generate")
def generate_ai_image(payload: ImageGenerationRequest):
    if not payload.prompt.strip():
        raise HTTPException(status_code=422, detail="Describe the image you want to generate.")
    if payload.operation == "image-to-image" and not payload.media_id:
        raise HTTPException(status_code=422, detail="Choose a source image for image-to-image generation.")
    source = None
    if payload.media_id:
        with Session(engine) as session:
            media = session.get(Media, payload.media_id)
        if not media or media.kind != "image" or not Path(media.path).is_file():
            raise HTTPException(status_code=404, detail="Source image not found.")
        if payload.operation == "image-to-image":
            from PIL import Image
            with Image.open(media.path) as opened:
                source = opened.convert("RGB").resize((payload.width, payload.height), Image.Resampling.LANCZOS)
    if payload.operation == "image-to-image" and source is None:
        raise HTTPException(status_code=422, detail="Choose a source image for image-to-image generation.")

    with AI_INFERENCE_LOCK:
        pipeline = _load_image_pipeline(payload.operation)
        import torch
        generator = torch.Generator(device="cpu")
        if payload.seed is not None:
            generator.manual_seed(payload.seed)
        try:
            arguments = {
                "prompt": payload.prompt.strip(),
                "width": payload.width, "height": payload.height,
                "num_inference_steps": 4, "guidance_scale": 0.0,
                "generator": generator,
            }
            if source is not None:
                arguments.update({"image": source, "strength": max(0.1, min(0.9, payload.strength))})
            generated = pipeline(**arguments).images[0]
        except Exception as error:
            if IMAGE_PIPELINE_DEVICE == "cuda" and "out of memory" in str(error).lower():
                _release_ai_pipeline()
                raise HTTPException(
                    status_code=503,
                    detail="Image generation ran out of GPU memory. Close other GPU applications and retry at 512 x 512.",
                ) from error
            raise HTTPException(status_code=422, detail=f"Image generation failed: {error}") from error
        output_dir = MEDIA_DIR / "images"
        output_dir.mkdir(parents=True, exist_ok=True)
        output = output_dir / f"ai-image-{uuid.uuid4().hex}.png"
        generated.save(output, optimize=True)
        result = add_media_record(output, "image")
        result["generation"] = "sd-turbo"
        result["device"] = IMAGE_PIPELINE_DEVICE
        result["resolution"] = f"{payload.width}x{payload.height}"
        return result


def _srt_time(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds_part, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{seconds_part:02},{millis:03}"


@app.post("/api/subtitles/generate")
def generate_subtitles(payload: SubtitleRequest):
    with Session(engine) as session:
        media = session.get(Media, payload.media_id)
    if not media or media.kind not in {"audio", "video"} or not Path(media.path).is_file():
        raise HTTPException(status_code=404, detail="Choose an available audio or video file.")
    with AI_INFERENCE_LOCK:
        asr = _load_asr_pipeline()
        options = {"return_timestamps": True}
        task = "translate" if payload.translate_to_english else "transcribe"
        generate_options = {"task": task}
        if payload.language and not payload.translate_to_english:
            generate_options["language"] = payload.language
        try:
            result = asr(media.path, generate_kwargs=generate_options, **options)
        except Exception as error:
            raise HTTPException(status_code=422, detail=f"Speech recognition failed: {error}") from error
        chunks = result.get("chunks", [])
        if not chunks and result.get("text", "").strip():
            chunks = [{"timestamp": (0.0, None), "text": result["text"].strip()}]
        if not chunks:
            raise HTTPException(status_code=422, detail="No speech was detected.")
        output_dir = MEDIA_DIR / "subtitles"
        output_dir.mkdir(parents=True, exist_ok=True)
        output = output_dir / f"captions-{uuid.uuid4().hex}.srt"
        with output.open("w", encoding="utf-8-sig") as subtitle_file:
            for index, chunk in enumerate(chunks, 1):
                start, end = chunk.get("timestamp") or (0.0, None)
                if end is None:
                    end = start + 3.0
                subtitle_file.write(
                    f"{index}\n{_srt_time(start)} --> {_srt_time(end)}\n"
                    f"{chunk.get('text', '').strip()}\n\n"
                )
        record = add_media_record(output, "subtitle")
        record["device"] = ASR_PIPELINE_DEVICE
        record["language"] = payload.language or "auto"
        return record

@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/projects")
def list_projects():
    with Session(engine) as session:
        projects = session.scalars(select(Project).order_by(Project.id.desc())).all()
        return [{"id": project.id, "name": project.name, "channel": project.channel} for project in projects]


@app.post("/api/projects")
def create_project(payload: ProjectCreate):
    with Session(engine) as session:
        project = Project(name=payload.name.strip() or "Untitled Project", channel=payload.channel)
        session.add(project)
        session.commit()
        session.refresh(project)
    return list_projects()


@app.get("/api/storage")
def storage_status():
    categories = [
        safe_category("AI models", MODELS_DIR, "Only downloaded feature models"),
        safe_category("Generated videos", MEDIA_DIR / "videos", "Saved video exports"),
        safe_category("Generated images", MEDIA_DIR / "images", "Saved image exports"),
        safe_category("Audio files", MEDIA_DIR / "audio", "Voice and music assets"),
        safe_category("Temporary files", TEMP_DIR, "Safe to remove"),
        safe_category("Cache", CACHE_DIR, "Previews and processing cache"),
        safe_category("Previews", PREVIEW_DIR, "Removable preview files"),
    ]
    return {
        "mode": get_storage_mode(),
        "categories": categories,
        "total": sum(category["size"] for category in categories),
        "free": disk_free(),
        "locations": {
            "models": str(MODELS_DIR),
            "media": str(MEDIA_DIR),
            "cache": str(CACHE_DIR),
        },
    }


@app.post("/api/settings/storage-mode")
def set_storage_mode(payload: StorageModeUpdate):
    with Session(engine) as session:
        setting = session.get(Setting, "storage_mode")
        if setting:
            setting.value = payload.mode
        else:
            session.add(Setting(key="storage_mode", value=payload.mode))
        session.commit()
    return {"mode": payload.mode}


@app.post("/api/settings/storage-locations")
def set_storage_locations(payload: StorageLocationsUpdate):
    global MODELS_DIR, CACHE_DIR
    models = Path(payload.models).expanduser()
    cache = Path(payload.cache).expanduser()
    if not models.is_absolute() or not cache.is_absolute():
        raise HTTPException(status_code=422, detail="Choose absolute folder paths.")
    models = models.resolve()
    cache = cache.resolve()
    managed_data = DATA_DIR.resolve()
    current_models = MODELS_DIR.resolve()
    current_cache = CACHE_DIR.resolve()
    built_in_models = (DATA_DIR / "models").resolve()
    built_in_cache = (DATA_DIR / "cache").resolve()
    allowed_managed = {current_models, current_cache, built_in_models, built_in_cache}
    if models == cache or models == managed_data or cache == managed_data:
        raise HTTPException(status_code=422, detail="Model and cache folders must be separate from each other and the data folder.")
    if models.parent == models or cache.parent == cache:
        raise HTTPException(status_code=422, detail="Drive roots cannot be used as storage folders.")
    if any(path not in allowed_managed and
           (path == managed_data or managed_data in path.parents or path in managed_data.parents)
           for path in (models, cache)):
        raise HTTPException(status_code=422, detail="Choose folders outside the application data directory.")
    if any(path not in allowed_managed and
           (path == BASE_DIR.resolve() or BASE_DIR.resolve() in path.parents or path in BASE_DIR.resolve().parents)
           for path in (models, cache)):
        raise HTTPException(status_code=422, detail="Do not use the project folder or one of its parent folders.")
    if models in cache.parents or cache in models.parents:
        raise HTTPException(status_code=422, detail="Model and cache folders cannot overlap.")
    if cache.exists() and cache not in {current_cache, built_in_cache} and any(cache.iterdir()):
        raise HTTPException(status_code=422, detail="The new cache folder must be empty to protect existing files.")

    models.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    with Session(engine) as session:
        for key, path in (("models_path", models), ("cache_path", cache)):
            setting = session.get(Setting, key)
            if setting:
                setting.value = str(path)
            else:
                session.add(Setting(key=key, value=str(path)))
        session.commit()
    MODELS_DIR = models
    CACHE_DIR = cache
    return {"models": str(MODELS_DIR), "cache": str(CACHE_DIR)}


@app.post("/api/storage/cleanup")
def cleanup_cache():
    removed = 0
    for directory in (CACHE_DIR, TEMP_DIR, PREVIEW_DIR):
        if not directory.exists():
            continue
        for path in directory.iterdir():
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
                removed += 1
            except OSError:
                continue
    return {"removed_items": removed, **storage_status()}


@app.post("/api/media/upload")
async def upload_media(file: UploadFile = File(...), kind: str = "video"):
    allowed_extensions = {
        "video": {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".mpeg", ".mpg"},
        "image": {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"},
        "audio": {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"},
    }
    if kind not in allowed_extensions:
        raise HTTPException(status_code=422, detail="Choose a supported video, image, or audio file.")
    filename = file.filename or "upload"
    suffix = Path(filename).suffix.lower()
    if suffix not in allowed_extensions[kind]:
        raise HTTPException(status_code=415, detail=f"Unsupported {kind} file extension: {suffix or '(none)'}")

    target_dir = MEDIA_DIR / f"{kind}s"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{uuid.uuid4().hex}{suffix}"
    max_bytes = 20 * 1024 * 1024 * 1024
    size = 0
    try:
        with target.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(status_code=413, detail="Uploads are limited to 20 GiB.")
                destination.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise

    record = Media(name=filename, kind=kind, path=str(target), size=size)
    with Session(engine) as session:
        session.add(record)
        session.commit()
        session.refresh(record)
        media_id = record.id
    return {"id": media_id, "name": record.name, "kind": kind, "size": record.size}


@app.get("/api/media")
def list_media():
    with Session(engine) as session:
        items = session.scalars(select(Media).order_by(Media.id.desc())).all()
        return [{"id": item.id, "name": item.name, "kind": item.kind, "size": item.size} for item in items]


@app.get("/api/media/{media_id}/file")
def get_media_file(media_id: int):
    with Session(engine) as session:
        item = session.get(Media, media_id)
    if not item or not Path(item.path).is_file():
        raise HTTPException(status_code=404, detail="Media file not found")
    return FileResponse(item.path, filename=item.name)


@app.get("/api/media/{media_id}/probe")
def probe_media(media_id: int):
    with Session(engine) as session:
        item = session.get(Media, media_id)
    if not item or not Path(item.path).is_file():
        raise HTTPException(status_code=404, detail="Media file not found")
    if item.kind != "video":
        return {"name": item.name, "size": item.size, "kind": item.kind}
    result = subprocess.run(
        [ffmpeg_path("ffprobe"), "-v", "error", "-show_entries",
         "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
         "-of", "json", item.path],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise HTTPException(status_code=422, detail=result.stderr.strip() or "Unable to inspect media")
    return json.loads(result.stdout)


@app.post("/api/video/thumbnails")
def generate_video_thumbnails(payload: ThumbnailGenerationRequest):
    with Session(engine) as session:
        item = session.get(Media, payload.media_id)
    if not item or not Path(item.path).is_file():
        raise HTTPException(status_code=404, detail="Source video not found.")
    if item.kind != "video":
        raise HTTPException(status_code=422, detail="Thumbnail generation requires a video source.")

    try:
        import cv2
        import numpy as np
        from PIL import Image
    except ImportError as error:
        raise HTTPException(status_code=503, detail=f"Video thumbnail dependencies are unavailable: {error}") from error

    capture = cv2.VideoCapture(item.path)
    if not capture.isOpened():
        capture.release()
        raise HTTPException(status_code=422, detail="Could not open this video. Check that it is a supported video file.")

    fps = capture.get(cv2.CAP_PROP_FPS)
    frame_count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
    duration = frame_count / fps if fps > 0 else 0
    if not np.isfinite(duration) or duration <= 0:
        capture.release()
        raise HTTPException(status_code=422, detail="Could not determine the video duration.")

    sampled_frames = []
    sample_count = min(36, max(1, int(duration * 2)))
    for timestamp in np.linspace(duration * 0.03, duration * 0.97, sample_count):
        capture.set(cv2.CAP_PROP_POS_MSEC, float(timestamp) * 1000)
        success, frame = capture.read()
        if not success or frame is None:
            continue
        small = cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        sharpness = min(float(np.log1p(cv2.Laplacian(gray, cv2.CV_64F).var()) / np.log1p(1000)), 1.0)
        contrast = min(float(gray.std()) / 70.0, 1.0)
        color = min(float(hsv[:, :, 1].mean()) / 100.0, 1.0)
        exposure = max(0.0, 1.0 - abs(float(gray.mean()) - 128.0) / 128.0)
        score = round((sharpness * 0.45 + contrast * 0.25 + color * 0.20 + exposure * 0.10) * 100, 1)
        sampled_frames.append((score, float(timestamp), frame.copy()))
    capture.release()

    if not sampled_frames:
        raise HTTPException(status_code=422, detail="No readable video frames were found.")

    sampled_frames.sort(key=lambda candidate: candidate[0], reverse=True)
    output_dir = MEDIA_DIR / "images"
    output_dir.mkdir(parents=True, exist_ok=True)
    thumbnails = []
    for rank, (score, timestamp, frame) in enumerate(sampled_frames[:payload.count], start=1):
        image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        target_ratio = 16 / 9
        source_ratio = image.width / image.height
        if source_ratio > target_ratio:
            crop_width = round(image.height * target_ratio)
            left = (image.width - crop_width) // 2
            image = image.crop((left, 0, left + crop_width, image.height))
        else:
            crop_height = round(image.width / target_ratio)
            top = (image.height - crop_height) // 2
            image = image.crop((0, top, image.width, top + crop_height))
        image = image.resize((1920, 1080), Image.Resampling.LANCZOS)
        output = output_dir / f"thumbnail-{uuid.uuid4().hex}.jpg"
        image.save(output, format="JPEG", quality=92, optimize=True)
        record = add_media_record(output, "image")
        record.update({
            "source_video_id": payload.media_id,
            "frame_time_seconds": round(timestamp, 2),
            "visual_score": score,
            "resolution": "1920x1080",
            "selection": "visual quality heuristic",
        })
        thumbnails.append(record)

    return {
        "thumbnails": thumbnails,
        "sampled_frames": len(sampled_frames),
        "selection": "Frames ranked by sharpness, contrast, color, and exposure; no generative AI was used.",
    }


@app.post("/api/video/text-to-video")
def generate_text_to_video(payload: TextToVideoRequest):
    prompt = payload.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=422, detail="Describe the clip you want to create.")

    width, height = (1920, 1080) if payload.resolution == "1080p" else (3840, 2160)
    if payload.aspect == "9:16":
        width, height = height, width
    elif payload.aspect == "1:1":
        width = height

    with AI_INFERENCE_LOCK:
        pipeline = _load_image_pipeline("text-to-image")
        import torch

        try:
            generated = pipeline(
                prompt=prompt,
                width=512,
                height=512,
                num_inference_steps=4,
                guidance_scale=0.0,
                generator=torch.Generator(device="cpu"),
            ).images[0]
        except Exception as error:
            if IMAGE_PIPELINE_DEVICE == "cuda" and "out of memory" in str(error).lower():
                _release_ai_pipeline()
                raise HTTPException(
                    status_code=503,
                    detail="Image generation ran out of GPU memory. Close other GPU applications and retry.",
                ) from error
            raise HTTPException(status_code=422, detail=f"Local image generation failed: {error}") from error

        output_dir = MEDIA_DIR / "videos"
        output_dir.mkdir(parents=True, exist_ok=True)
        output = output_dir / f"motion-{uuid.uuid4().hex}.{payload.format}"
        frame_count = payload.duration_seconds * 24
        zoom_filter = (
            f"zoompan=z='min(zoom+0.0005,1.15)':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frame_count}:s={width}x{height}:fps=24,format=yuv420p"
        )
        try:
            with tempfile.NamedTemporaryFile(
                suffix=".png", prefix="t2v-", dir=TEMP_DIR, delete=False
            ) as frame_file:
                frame_path = Path(frame_file.name)
            generated.save(frame_path, format="PNG", optimize=True)
            command = [
                ffmpeg_path("ffmpeg"), "-y", "-loop", "1", "-i", str(frame_path),
                "-vf", zoom_filter, "-frames:v", str(frame_count),
                *video_encoding_options(payload.format),
                "-an", str(output),
            ]
            result = run_video_command(command, timeout=900)
            if result.returncode != 0:
                raise HTTPException(
                    status_code=422,
                    detail=f"Motion clip render failed: {result.stderr[-3000:]}",
                )
        except Exception:
            output.unlink(missing_ok=True)
            raise
        finally:
            if "frame_path" in locals():
                frame_path.unlink(missing_ok=True)

    record = add_media_record(output, "video")
    record.update({
        "resolution": f"{width}x{height}",
        "resolution_type": "upscaled from a 512x512 generated still",
        "generation": "SD-Turbo image with Ken Burns pan/zoom; not a temporal video model",
        "device": IMAGE_PIPELINE_DEVICE,
        "duration_seconds": payload.duration_seconds,
    })
    return record


@app.post("/api/export")
def export_media(payload: ExportRequest):
    with Session(engine) as session:
        item = session.get(Media, payload.media_id)
    if not item or not Path(item.path).is_file():
        raise HTTPException(status_code=404, detail="Source media not found")
    if item.kind != "video":
        raise HTTPException(status_code=422, detail="Video export requires a video source")

    width, height = resolution_value(payload.resolution)
    if payload.aspect == "9:16":
        width, height = height, width
    elif payload.aspect == "1:1":
        height = width
    elif payload.aspect == "4:5":
        height = round(width * 5 / 4)

    export_dir = MEDIA_DIR / "videos"
    export_dir.mkdir(parents=True, exist_ok=True)
    output = export_dir / f"export-{uuid.uuid4().hex}.{payload.format}"
    command = [
        ffmpeg_path("ffmpeg"), "-y", "-i", item.path,
        "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2",
        *video_encoding_options(payload.format),
        "-c:a", "libopus" if payload.format == "webm" else "aac", "-b:a", "128k", str(output),
    ]
    result = run_video_command(command, timeout=1800)
    if result.returncode != 0:
        if output.exists():
            output.unlink()
        raise HTTPException(status_code=422, detail=result.stderr[-4000:])

    export_record = Media(name=output.name, kind="video", path=str(output), size=output.stat().st_size)
    with Session(engine) as session:
        session.add(export_record)
        session.commit()
        session.refresh(export_record)
    info = video_stream_info(item.path)
    source_stream = next(stream for stream in info["streams"] if stream.get("codec_type") == "video")
    is_native = int(source_stream.get("width", 0)) >= width and int(source_stream.get("height", 0)) >= height
    return {
        "id": export_record.id, "name": export_record.name, "size": export_record.size,
        "path": str(output), "resolution_type": "native" if is_native else "upscaled",
    }


@app.get("/api/characters")
def list_characters():
    with Session(engine) as session:
        items = session.scalars(select(Character).order_by(Character.id.desc())).all()
        return [{"id": item.id, "name": item.name, "description": item.description,
                 "image_path": item.image_path} for item in items]


@app.post("/api/characters")
def create_character(payload: CharacterCreate):
    image_path = ""
    if payload.media_id:
        with Session(engine) as session:
            media = session.get(Media, payload.media_id)
        if not media or media.kind != "image" or not Path(media.path).is_file():
            raise HTTPException(status_code=422, detail="Choose an available character image.")
        image_path = media.path
    with Session(engine) as session:
        item = Character(
            name=payload.name.strip() or "Untitled Character",
            description=payload.description,
            image_path=image_path,
        )
        session.add(item)
        session.commit()
        session.refresh(item)
    return list_characters()


@app.delete("/api/characters/{character_id}")
def delete_character(character_id: int):
    with Session(engine) as session:
        item = session.get(Character, character_id)
        if not item:
            raise HTTPException(status_code=404, detail="Character not found")
        session.delete(item)
        session.commit()
    return {"deleted": character_id}


@app.post("/api/image/export")
def export_image(payload: ImageExportRequest):
    with Session(engine) as session:
        item = session.get(Media, payload.media_id)
    if not item or not Path(item.path).is_file():
        raise HTTPException(status_code=404, detail="Source image not found")
    if item.kind != "image":
        raise HTTPException(status_code=422, detail="Image export requires an image source")
    from PIL import Image

    output_dir = MEDIA_DIR / "images"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"export-{uuid.uuid4().hex}.{payload.format}"
    try:
        with Image.open(item.path) as source:
            source.thumbnail((payload.max_size, payload.max_size), Image.Resampling.LANCZOS)
            converted = source.convert("RGB") if payload.format == "jpg" else source
            converted.save(output, quality=90 if payload.format != "png" else None)
    except Exception as error:
        raise HTTPException(status_code=422, detail=f"Unable to export image: {error}") from error
    record = Media(name=output.name, kind="image", path=str(output), size=output.stat().st_size)
    with Session(engine) as session:
        session.add(record)
        session.commit()
        session.refresh(record)
    return {"id": record.id, "name": record.name, "size": record.size}


@app.post("/api/audio/export")
def export_audio(payload: AudioExportRequest):
    with Session(engine) as session:
        item = session.get(Media, payload.media_id)
    if not item or not Path(item.path).is_file():
        raise HTTPException(status_code=404, detail="Source audio not found")
    if item.kind != "audio":
        raise HTTPException(status_code=422, detail="Audio export requires an audio source")
    output_dir = MEDIA_DIR / "audio"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"export-{uuid.uuid4().hex}.{payload.format}"
    audio_codec = {"mp3": "libmp3lame", "flac": "flac", "wav": "pcm_s16le"}[payload.format]
    result = subprocess.run(
        [ffmpeg_path("ffmpeg"), "-y", "-i", item.path, "-af", "loudnorm=I=-16:LRA=11:TP=-1.5",
         "-vn", "-c:a", audio_codec, str(output)],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if result.returncode != 0:
        if output.exists():
            output.unlink()
        raise HTTPException(status_code=422, detail=result.stderr[-4000:])
    record = Media(name=output.name, kind="audio", path=str(output), size=output.stat().st_size)
    with Session(engine) as session:
        session.add(record)
        session.commit()
        session.refresh(record)
    return {"id": record.id, "name": record.name, "size": record.size}


def add_media_record(output: Path, kind: str) -> dict:
    record = Media(name=output.name, kind=kind, path=str(output), size=output.stat().st_size)
    with Session(engine) as session:
        session.add(record)
        session.commit()
        session.refresh(record)
    return {"id": record.id, "name": record.name, "size": record.size, "path": str(output)}


@app.post("/api/voice/synthesize")
def synthesize_voice(payload: VoiceRequest):
    if not payload.text.strip():
        raise HTTPException(status_code=422, detail="Text is required")
    if payload.voice in {"cartoon", "monster", "robot"} and not payload.consent:
        raise HTTPException(status_code=403, detail="Voice synthesis requires consent")

    output_dir = MEDIA_DIR / "audio"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"voice-{uuid.uuid4().hex}.wav"
    text_file = TEMP_DIR / f"voice-{uuid.uuid4().hex}.txt"
    text_file.write_text(payload.text, encoding="utf-8")
    script = r"""
param([string]$TextFile,[string]$Output,[string]$Language,[string]$Gender)
Add-Type -AssemblyName System.Speech
$speech = New-Object System.Speech.Synthesis.SpeechSynthesizer
$text = [System.IO.File]::ReadAllText($TextFile, [System.Text.Encoding]::UTF8)
$culture = @{English='en'; Telugu='te'; Hindi='hi'; Tamil='ta'}[$Language]
$voices = @($speech.GetInstalledVoices() | Where-Object { $_.Enabled })
if ($culture) {
  $voices = @($voices | Where-Object { $_.VoiceInfo.Culture.Name.StartsWith($culture, [System.StringComparison]::OrdinalIgnoreCase) })
}
if ($voices.Count -eq 0) { throw "No installed Windows speech voice supports $Language." }
$voice = $voices | Where-Object { $_.VoiceInfo.Gender.ToString() -eq $Gender } | Select-Object -First 1
if (-not $voice) { throw "No installed $Gender Windows speech voice supports $Language." }
$speech.SelectVoice($voice.VoiceInfo.Name)
$speech.SetOutputToWaveFile($Output)
$speech.Speak($text)
$speech.Dispose()
"""
    script_file = TEMP_DIR / f"voice-{uuid.uuid4().hex}.ps1"
    script_file.write_text(script, encoding="utf-8")
    processed = output_dir / f"voice-{uuid.uuid4().hex}.wav"
    gender = "male" if payload.voice == "male" else "female"
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_file),
             "-TextFile", str(text_file), "-Output", str(output), "-Language", payload.language, "-Gender", gender],
            capture_output=True, text=True, timeout=120,
        )
        if result.returncode != 0 or not output.exists():
            raise HTTPException(status_code=422, detail=result.stderr.strip()[-1000:] or "Windows narration voice is unavailable")

        effects = []
        if payload.voice in {"deep", "monster"}:
            effects.append("asetrate=22050")
        elif payload.voice in {"high", "cartoon"}:
            effects.append("asetrate=44100")
        elif payload.voice == "robot":
            effects.extend(["aecho=0.8:0.88:40:0.25", "highpass=f=120"])
        if payload.echo:
            effects.append("aecho=0.8:0.9:1000:0.3")
        tempo = max(0.5, min(2.0, payload.speed))
        effects.extend([f"atempo={tempo}", "loudnorm=I=-16:LRA=11:TP=-1.5"])
        effect_result = subprocess.run(
            [ffmpeg_path("ffmpeg"), "-y", "-i", str(output), "-af", ",".join(effects),
             "-c:a", "pcm_s16le", str(processed)],
            capture_output=True, text=True, timeout=600,
        )
        if effect_result.returncode != 0:
            raise HTTPException(status_code=422, detail=effect_result.stderr.strip()[-1000:] or "Unable to apply voice effects")
        output.unlink(missing_ok=True)
        processed.rename(output)
    finally:
        text_file.unlink(missing_ok=True)
        script_file.unlink(missing_ok=True)
        processed.unlink(missing_ok=True)
    return add_media_record(output, "audio")


@app.post("/api/music/generate")
def generate_music(payload: MusicRequest):
    duration = max(1.0, min(300.0, payload.duration))
    volume = max(0.05, min(1.0, payload.volume))
    style_bases = {
        "Gaming": (110, 165, 220),
        "Cinematic": (82, 123, 164),
        "Kids": (262, 330, 392),
        "Emotional": (174, 220, 261),
        "Suspense": (55, 65, 73),
        "Happy": (330, 392, 494),
        "Adventure": (130, 196, 261),
    }
    base, second, third = style_bases[payload.style]
    output = MEDIA_DIR / "audio" / f"music-{uuid.uuid4().hex}.mp3"
    output.parent.mkdir(parents=True, exist_ok=True)
    inputs = [
        "-f", "lavfi", "-i", f"sine=frequency={base}:duration={duration}",
        "-f", "lavfi", "-i", f"sine=frequency={second}:duration={duration}",
        "-f", "lavfi", "-i", f"sine=frequency={third}:duration={duration}",
    ]
    filter_complex = (
        f"[0:a]volume={volume * 0.5}[a0];"
        f"[1:a]volume={volume * 0.25}[a1];"
        f"[2:a]volume={volume * 0.25}[a2];"
        "[a0][a1][a2]amix=inputs=3:duration=longest,"
        "lowpass=f=3000,afade=t=in:d=0.5,afade=t=out:st="
        f"{max(0.5, duration - 1.5)}:d=1.5"
    )
    result = subprocess.run(
        [ffmpeg_path("ffmpeg"), "-y", *inputs, "-filter_complex", filter_complex,
         "-t", str(duration), "-c:a", "libmp3lame", "-b:a", "128k", str(output)],
        capture_output=True, text=True, timeout=600,
    )
    if result.returncode != 0:
        if output.exists():
            output.unlink()
        raise HTTPException(status_code=422, detail=result.stderr[-4000:])
    return add_media_record(output, "audio")


@app.post("/api/sound-effect/generate")
def generate_sound_effect(payload: SoundEffectRequest):
    duration = max(0.2, min(10.0, payload.duration))
    frequencies = {
        "Whoosh": 800, "Click": 900, "Pop": 220, "Win": 440, "Alert": 880, "Magic": 650,
        "Footsteps": 95, "Explosion": 45, "Rain": 1200, "Thunder": 38, "Wind": 180,
        "Fire": 340, "Cartoon": 720, "Gaming": 240,
    }
    output = MEDIA_DIR / "audio" / f"effect-{uuid.uuid4().hex}.wav"
    output.parent.mkdir(parents=True, exist_ok=True)
    lavfi = f"sine=frequency={frequencies[payload.effect]}:duration={duration}"
    result = subprocess.run(
        [ffmpeg_path("ffmpeg"), "-y", "-f", "lavfi", "-i", lavfi,
         "-af", f"volume=0.35,afade=t=in:d=0.02,afade=t=out:st={max(0.02, duration - 0.3)}:d=0.3",
         "-t", str(duration),
         "-c:a", "pcm_s16le", str(output)],
        capture_output=True, text=True, timeout=600,
    )
    if result.returncode != 0:
        raise HTTPException(status_code=422, detail=result.stderr[-4000:])
    return add_media_record(output, "audio")


@app.post("/api/youtube/suggestions")
def youtube_suggestions(payload: YouTubeSuggestionRequest):
    words = [word.strip(".,!?;:#") for word in payload.topic.split()]
    keywords = [word for word in words if len(word) > 2]
    if not keywords:
        raise HTTPException(status_code=422, detail="Enter a topic to create suggestions.")
    topic = " ".join(keywords)
    hashtag_words = []
    for word in keywords:
        normalized = "".join(character for character in word if character.isalnum())
        if normalized and normalized.lower() not in {tag.lower() for tag in hashtag_words}:
            hashtag_words.append(normalized)
    prefix = {"Kids": "Fun story:", "Gaming": "Gameplay:", "General": "Watch:"}[payload.channel]
    return {
        "titles": [f"{prefix} {topic}", f"{topic} | A quick creator guide", f"Everything about {topic}"],
        "description": f"In this video, explore {topic}. Subscribe for more {payload.channel.lower()} content.",
        "hashtags": [f"#{tag}" for tag in hashtag_words[:8]],
        "note": "Offline template suggestions; no AI model or external service used.",
    }


@app.post("/api/story/video")
def create_story_video(payload: StoryVideoRequest):
    from PIL import Image, ImageDraw, ImageFont

    if not payload.story.strip():
        raise HTTPException(status_code=422, detail="Story text is required")
    sentences = [part.strip() for part in payload.story.replace("\n", ". ").split(".") if part.strip()]
    sentences = sentences[:20]
    if not sentences:
        raise HTTPException(status_code=422, detail="Add at least one story scene")

    resolution_map = {"720p": (1280, 720), "1080p": (1920, 1080), "2160p": (3840, 2160)}
    width, height = resolution_map[payload.resolution]
    if payload.aspect == "9:16":
        width, height = round(height * 9 / 16), height
    elif payload.aspect == "1:1":
        width = height

    scene_dir = TEMP_DIR / f"story-{uuid.uuid4().hex}"
    scene_dir.mkdir(parents=True)
    cards = []
    for index, sentence in enumerate(sentences, 1):
        card = Image.new("RGB", (width, height), (18, 24, 48))
        draw = ImageDraw.Draw(card)
        try:
            title_font = ImageFont.truetype("segoeui.ttf", max(36, width // 28))
            body_font = ImageFont.truetype("segoeui.ttf", max(28, width // 38))
        except OSError:
            title_font = ImageFont.load_default()
            body_font = title_font
        draw.rectangle((0, 0, width, height), fill=(18 + index * 3, 24 + index * 2, 48 + index * 4))
        draw.ellipse((width * 0.72, -height * 0.12, width * 1.05, height * 0.35), fill=(78, 95, 220))
        draw.text((width // 12, height // 8), f"SCENE {index}", fill=(157, 175, 255), font=title_font)
        lines = textwrap.wrap(sentence, width=max(20, width // 35))
        y = height // 3
        for line in lines[:8]:
            draw.text((width // 12, y), line, fill=(245, 248, 255), font=body_font)
            y += int(body_font.size * 1.35)
        if payload.subtitles:
            caption_lines = textwrap.wrap(sentence, width=max(20, width // 45))[:2]
            caption_height = int(body_font.size * 1.5 * len(caption_lines)) + 36
            draw.rectangle((0, height - caption_height, width, height), fill=(7, 10, 20))
            caption_y = height - caption_height + 12
            for line in caption_lines:
                draw.text((width // 12, caption_y), line, fill=(255, 255, 255), font=body_font)
                caption_y += int(body_font.size * 1.5)
        card_path = scene_dir / f"{index:03d}.png"
        card.save(card_path, optimize=True)
        cards.append(card_path)

    concat_file = scene_dir / "cards.txt"
    with concat_file.open("w", encoding="utf-8") as handle:
        for card in cards:
            handle.write(f"file '{card.as_posix().replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n")
            handle.write("duration 4\n")
        handle.write(f"file '{cards[-1].as_posix().replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n")

    output_dir = MEDIA_DIR / "videos"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"story-{uuid.uuid4().hex}.{payload.format}"
    command = [
        ffmpeg_path("ffmpeg"), "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-vf", "fps=24,format=yuv420p", "-an", *video_encoding_options(payload.format),
        str(output),
    ]
    result = run_video_command(command, timeout=1800)
    if result.returncode != 0:
        shutil.rmtree(scene_dir, ignore_errors=True)
        output.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=result.stderr[-4000:])

    shutil.rmtree(scene_dir, ignore_errors=True)
    narration_record = None
    music_record = None
    if payload.narration:
        narration_record = synthesize_voice(VoiceRequest(text=payload.story, language=payload.language, voice="female"))
    if payload.music:
        music_record = generate_music(MusicRequest(style="Kids", duration=len(sentences) * 4, volume=0.3))
    audio_inputs = []
    audio_filters = []
    if narration_record:
        audio_inputs.extend(["-i", narration_record["path"]])
        audio_filters.append("[1:a]volume=1.0,apad[voice]")
    if music_record:
        audio_inputs.extend(["-stream_loop", "-1", "-i", music_record["path"]])
        music_index = 2 if narration_record else 1
        audio_filters.append(f"[{music_index}:a]volume=0.18,apad[music]")
    if narration_record and music_record:
        audio_filters.append("[voice][music]amix=inputs=2:duration=first:dropout_transition=2[aout]")
    elif narration_record:
        audio_filters.append("[voice]anull[aout]")
    elif music_record:
        audio_filters.append("[music]anull[aout]")
    if audio_inputs:
        muxed = output_dir / f"story-audio-{uuid.uuid4().hex}.{payload.format}"
        audio_codec = "libopus" if payload.format == "webm" else "aac"
        mux_result = subprocess.run(
            [ffmpeg_path("ffmpeg"), "-y", "-i", str(output), *audio_inputs,
             "-filter_complex", ";".join(audio_filters), "-map", "0:v:0", "-map", "[aout]",
             "-c:v", "copy", "-c:a", audio_codec, "-shortest", str(muxed)],
            capture_output=True, text=True, timeout=600,
        )
        if mux_result.returncode != 0:
            muxed.unlink(missing_ok=True)
            output.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail=mux_result.stderr[-4000:])
        output.unlink(missing_ok=True)
        muxed.rename(output)
    record = add_media_record(output, "video")
    record["scenes"] = len(sentences)
    record["resolution"] = payload.resolution
    record["resolution_type"] = "native" if payload.resolution != "2160p" else "native"
    record["subtitles"] = payload.subtitles
    if narration_record:
        record["narration"] = {"id": narration_record["id"], "name": narration_record["name"]}
    if music_record:
        record["music"] = {"id": music_record["id"], "name": music_record["name"]}
    return record


@app.post("/api/video/trim")
def trim_video(payload: VideoTrimRequest):
    with Session(engine) as session:
        item = session.get(Media, payload.media_id)
    if not item or not Path(item.path).is_file():
        raise HTTPException(status_code=404, detail="Source video not found")
    if item.kind != "video":
        raise HTTPException(status_code=422, detail="Source must be a video")

    resolution_map = {"480p": (854, 480), "720p": (1280, 720), "1080p": (1920, 1080), "2160p": (3840, 2160)}
    width, height = resolution_map[payload.resolution]
    if payload.aspect == "9:16":
        width, height = round(height * 9 / 16), height
    elif payload.aspect == "1:1":
        width = height

    speed = max(0.25, min(4.0, payload.speed))
    output = MEDIA_DIR / "videos" / f"edited-{uuid.uuid4().hex}.{payload.format}"
    output.parent.mkdir(parents=True, exist_ok=True)
    filters = [
        f"scale={width}:{height}:force_original_aspect_ratio=decrease",
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2",
        f"setpts=(PTS-STARTPTS)/{speed}",
    ]
    if payload.preset == "gta5-highlights":
        filters.insert(0, "eq=contrast=1.08:saturation=1.18:brightness=0.01")
    elif payload.preset == "wwe2k25-match":
        filters.insert(0, "eq=contrast=1.12:saturation=1.05:gamma=0.98")

    title_path = None
    title_text = payload.overlay_text.strip()[:100]
    command = [ffmpeg_path("ffmpeg"), "-y", "-i", item.path]
    if title_text:
        from PIL import Image, ImageDraw, ImageFont

        title_path = TEMP_DIR / f"title-{uuid.uuid4().hex}.png"
        title = Image.new("RGBA", (width, max(120, height // 7)), (0, 0, 0, 0))
        draw = ImageDraw.Draw(title)
        font_size = max(28, width // 28)
        try:
            font = ImageFont.truetype("segoeui.ttf", font_size)
        except OSError:
            font = ImageFont.load_default()
        bbox = draw.textbbox((0, 0), title_text, font=font, stroke_width=2)
        text_width = bbox[2] - bbox[0]
        while text_width > width * 0.9 and font_size > 18:
            font_size -= 2
            try:
                font = ImageFont.truetype("segoeui.ttf", font_size)
            except OSError:
                font = ImageFont.load_default()
            bbox = draw.textbbox((0, 0), title_text, font=font, stroke_width=2)
            text_width = bbox[2] - bbox[0]
        draw.text(
            ((width - text_width) / 2, max(8, (title.height - (bbox[3] - bbox[1])) / 2 - bbox[1])),
            title_text, font=font, fill=(255, 255, 255, 255),
            stroke_width=2, stroke_fill=(10, 12, 20, 230),
        )
        title.save(title_path)
        command.extend(["-loop", "1", "-framerate", "24", "-i", str(title_path)])
    command.extend(["-ss", payload.start])
    if payload.end:
        command.extend(["-to", payload.end])
    if title_path:
        graph = (
            f"[0:v]{','.join(filters)}[base];"
            "[1:v]format=rgba,fade=t=in:st=0:d=0.6:alpha=1[title];"
            "[base][title]overlay=(W-w)/2:H*0.06:shortest=1[outv]"
        )
        command.extend(["-filter_complex", graph, "-map", "[outv]", "-map", "0:a?"])
    else:
        command.extend(["-vf", ",".join(filters)])
    command.extend([
        "-af", f"atempo={max(0.5, min(2.0, speed))}",
        *video_encoding_options(payload.format),
        "-c:a", "libopus" if payload.format == "webm" else "aac", "-b:a", "128k", str(output),
    ])
    try:
        result = run_video_command(command, timeout=1800)
    finally:
        if title_path:
            title_path.unlink(missing_ok=True)
    if result.returncode != 0:
        if output.exists():
            output.unlink()
        raise HTTPException(status_code=422, detail=result.stderr[-4000:])
    record = add_media_record(output, "video")
    source_info = video_stream_info(item.path)
    source_stream = next(stream for stream in source_info["streams"] if stream.get("codec_type") == "video")
    record["resolution_type"] = (
        "native" if int(source_stream.get("width", 0)) >= width and int(source_stream.get("height", 0)) >= height
        else "upscaled"
    )
    return record


@app.post("/api/video/merge")
def merge_videos(payload: VideoMergeRequest):
    if not 2 <= len(payload.media_ids) <= 10:
        raise HTTPException(status_code=422, detail="Choose between 2 and 10 video clips to merge.")
    with Session(engine) as session:
        items = [session.get(Media, media_id) for media_id in payload.media_ids]
    if any(item is None or item.kind != "video" or not Path(item.path).is_file() for item in items):
        raise HTTPException(status_code=422, detail="Every selected clip must be an available video.")

    video_items = [item for item in items if item is not None]
    metadata = [video_stream_info(item.path) for item in video_items]
    durations = []
    has_audio = []
    source_large_enough = True
    for info in metadata:
        streams = info.get("streams", [])
        video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
        if not video:
            raise HTTPException(status_code=422, detail="A selected file has no video stream.")
        duration = float(info.get("format", {}).get("duration", 0))
        if duration <= 0:
            raise HTTPException(status_code=422, detail="A selected video has no readable duration.")
        durations.append(duration)
        has_audio.append(any(stream.get("codec_type") == "audio" for stream in streams))

    width, height = resolution_value(payload.resolution)
    if payload.aspect == "9:16":
        width, height = height, width
    elif payload.aspect == "1:1":
        width = height
    for info in metadata:
        video = next(stream for stream in info["streams"] if stream.get("codec_type") == "video")
        source_width, source_height = int(video.get("width", 0)), int(video.get("height", 0))
        source_large_enough &= source_width >= width and source_height >= height

    command = [ffmpeg_path("ffmpeg"), "-y"]
    for item in video_items:
        command.extend(["-i", item.path])
    silence_indices = {}
    next_input = len(video_items)
    for index, (duration, includes_audio) in enumerate(zip(durations, has_audio)):
        if not includes_audio:
            silence_indices[index] = next_input
            command.extend(["-f", "lavfi", "-t", str(duration), "-i",
                            "anullsrc=channel_layout=stereo:sample_rate=44100"])
            next_input += 1

    filters = []
    for index, includes_audio in enumerate(has_audio):
        filters.append(
            f"[{index}:v:0]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24,"
            f"format=yuv420p,setpts=PTS-STARTPTS[v{index}]"
        )
        if includes_audio:
            filters.append(
                f"[{index}:a:0]aresample=44100,aformat=sample_fmts=fltp:"
                f"channel_layouts=stereo,asetpts=PTS-STARTPTS[a{index}]"
            )
        else:
            filters.append(
                f"[{silence_indices[index]}:a]atrim=duration={durations[index]},"
                f"asetpts=PTS-STARTPTS[a{index}]"
            )
    if payload.transition == "fade":
        video_label = "[v0]"
        audio_label = "[a0]"
        accumulated_duration = durations[0]
        for index in range(1, len(video_items)):
            fade_duration = min(0.5, durations[index - 1] / 2, durations[index] / 2)
            offset = max(0, accumulated_duration - fade_duration)
            next_video = f"xv{index}"
            next_audio = f"xa{index}"
            filters.append(
                f"{video_label}[v{index}]xfade=transition=fade:duration={fade_duration}:"
                f"offset={offset}[{next_video}]"
            )
            filters.append(
                f"{audio_label}[a{index}]acrossfade=d={fade_duration}:c1=tri:c2=tri[{next_audio}]"
            )
            video_label = f"[{next_video}]"
            audio_label = f"[{next_audio}]"
            accumulated_duration += durations[index] - fade_duration
        filters.extend([f"{video_label}copy[vout]", f"{audio_label}anull[aout]"])
    else:
        clip_labels = "".join(f"[v{index}][a{index}]" for index in range(len(video_items)))
        filters.append(f"{clip_labels}concat=n={len(video_items)}:v=1:a=1[vout][aout]")

    output = MEDIA_DIR / "videos" / f"merged-{uuid.uuid4().hex}.{payload.format}"
    output.parent.mkdir(parents=True, exist_ok=True)
    audio_codec = "libopus" if payload.format == "webm" else "aac"
    command.extend([
        "-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "[aout]",
        *video_encoding_options(payload.format), "-c:a", audio_codec,
        str(output),
    ])
    result = run_video_command(command, timeout=1800)
    if result.returncode != 0:
        output.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=result.stderr.strip()[-3000:] or "Unable to merge clips")
    record = add_media_record(output, "video")
    record["resolution_type"] = "native" if source_large_enough else "upscaled"
    record["clips"] = len(video_items)
    return record


@app.post("/api/video/split")
def split_video(payload: VideoSplitRequest):
    with Session(engine) as session:
        item = session.get(Media, payload.media_id)
    if not item or item.kind != "video" or not Path(item.path).is_file():
        raise HTTPException(status_code=404, detail="Choose an available source video.")
    info = video_stream_info(item.path)
    duration = float(info.get("format", {}).get("duration", 0))
    if duration <= 0:
        raise HTTPException(status_code=422, detail="Unable to read the source video duration.")

    split_seconds = 0.0
    try:
        parts = [float(part) for part in payload.split_time.strip().split(":")]
        split_seconds = parts[-1] + (60 * parts[-2] if len(parts) >= 2 else 0) + (
            3600 * parts[-3] if len(parts) >= 3 else 0
        )
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="Split time must use HH:MM:SS.")
    if not 0 < split_seconds < duration:
        raise HTTPException(status_code=422, detail=f"Split time must be inside the video duration ({duration:.2f} seconds).")

    outputs = []
    segments = ((0.0, split_seconds), (split_seconds, duration - split_seconds))
    for start, length in segments:
        output = MEDIA_DIR / "videos" / f"split-{uuid.uuid4().hex}.{payload.format}"
        codec = "libvpx-vp9" if payload.format == "webm" else "libx264"
        audio_codec = "libopus" if payload.format == "webm" else "aac"
        command = [
            ffmpeg_path("ffmpeg"), "-y", "-i", item.path, "-ss", str(start),
            "-t", str(length), "-map", "0:v:0", "-map", "0:a?",
            "-c:v", codec, "-c:a", audio_codec, str(output),
        ]
        result = subprocess.run(command, capture_output=True, text=True, timeout=600)
        if result.returncode != 0:
            output.unlink(missing_ok=True)
            for existing in outputs:
                existing.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail=result.stderr.strip()[-3000:] or "Unable to split video")
        outputs.append(output)
    records = [add_media_record(output, "video") for output in outputs]
    return {"parts": records}


@app.post("/api/video/mix-audio")
def mix_audio_into_video(payload: VideoAudioMixRequest):
    with Session(engine) as session:
        video = session.get(Media, payload.video_id)
        audio = session.get(Media, payload.audio_id)
    if not video or video.kind != "video" or not Path(video.path).is_file():
        raise HTTPException(status_code=404, detail="Choose an available video.")
    if not audio or audio.kind != "audio" or not Path(audio.path).is_file():
        raise HTTPException(status_code=404, detail="Choose an available audio track.")
    info = video_stream_info(video.path)
    if not any(stream.get("codec_type") == "video" for stream in info.get("streams", [])):
        raise HTTPException(status_code=422, detail="The selected file has no video stream.")
    has_video_audio = any(stream.get("codec_type") == "audio" for stream in info.get("streams", []))
    audio_volume = max(0.0, min(2.0, payload.audio_volume))
    video_volume = max(0.0, min(2.0, payload.video_volume))
    offset_ms = round(max(0.0, min(300.0, payload.start_offset)) * 1000)
    output = MEDIA_DIR / "videos" / f"audio-mix-{uuid.uuid4().hex}.{payload.format}"
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [ffmpeg_path("ffmpeg"), "-y", "-i", video.path]
    if payload.loop_audio:
        command.extend(["-stream_loop", "-1"])
    command.extend(["-i", audio.path])
    filters = [f"[1:a]volume={audio_volume},adelay={offset_ms}|{offset_ms},apad[added]"]
    if has_video_audio:
        filters.extend([
            f"[0:a]volume={video_volume},apad[original]",
            "[original][added]amix=inputs=2:duration=longest:dropout_transition=2,alimiter=limit=0.95[aout]",
        ])
    else:
        filters.append("[added]alimiter=limit=0.95[aout]")
    audio_codec = "libopus" if payload.format == "webm" else "aac"
    command.extend([
        "-filter_complex", ";".join(filters), "-map", "0:v:0", "-map", "[aout]",
        *video_encoding_options(payload.format), "-c:a", audio_codec,
        "-shortest", str(output),
    ])
    result = run_video_command(command, timeout=1800)
    if result.returncode != 0:
        output.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=result.stderr.strip()[-3000:] or "Unable to mix audio into video")
    record = add_media_record(output, "video")
    record["resolution_type"] = "native"
    return record


@app.post("/api/video/timeline")
def build_video_timeline(payload: VideoTimelineRequest):
    with Session(engine) as session:
        video = session.get(Media, payload.video_id)
        tracks = [session.get(Media, track.media_id) for track in payload.tracks]
    if not video or video.kind != "video" or not Path(video.path).is_file():
        raise HTTPException(status_code=404, detail="Choose an available video.")
    if any(not track or track.kind != "audio" or not Path(track.path).is_file() for track in tracks):
        raise HTTPException(status_code=422, detail="Every timeline track must be an available audio file.")
    info = video_stream_info(video.path)
    if not any(stream.get("codec_type") == "video" for stream in info.get("streams", [])):
        raise HTTPException(status_code=422, detail="The selected file has no video stream.")
    has_video_audio = any(stream.get("codec_type") == "audio" for stream in info.get("streams", []))
    command = [ffmpeg_path("ffmpeg"), "-y", "-i", video.path]
    for track_info, track in zip(payload.tracks, tracks):
        if track_info.loop:
            command.extend(["-stream_loop", "-1"])
        command.extend(["-i", track.path])

    filters = []
    labels = []
    for index, track_info in enumerate(payload.tracks, 1):
        delay_ms = round(track_info.start_offset * 1000)
        filters.append(
            f"[{index}:a:0]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume={track_info.volume},adelay={delay_ms}|{delay_ms},apad[track{index}]"
        )
        labels.append(f"[track{index}]")
    if has_video_audio:
        filters.append(
            f"[0:a:0]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume={payload.video_volume},apad[original]"
        )
        labels.append("[original]")
    filters.append(
        f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:dropout_transition=0,"
        "alimiter=limit=0.95[aout]"
    )
    output = MEDIA_DIR / "videos" / f"timeline-{uuid.uuid4().hex}.{payload.format}"
    output.parent.mkdir(parents=True, exist_ok=True)
    audio_codec = "libopus" if payload.format == "webm" else "aac"
    command.extend([
        "-filter_complex", ";".join(filters), "-map", "0:v:0", "-map", "[aout]",
        *video_encoding_options(payload.format), "-c:a", audio_codec, "-shortest", str(output),
    ])
    result = run_video_command(command, timeout=1800)
    if result.returncode != 0:
        output.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=result.stderr.strip()[-3000:] or "Unable to render timeline")
    record = add_media_record(output, "video")
    record["audio_tracks"] = len(payload.tracks)
    record["resolution_type"] = "native"
    return record


@app.post("/api/image/process")
def process_image(payload: ImageProcessRequest):
    with Session(engine) as session:
        item = session.get(Media, payload.media_id)
    if not item or not Path(item.path).is_file():
        raise HTTPException(status_code=404, detail="Source image not found")
    if item.kind != "image":
        raise HTTPException(status_code=422, detail="Source must be an image")

    from PIL import Image, ImageEnhance, ImageFilter

    output_dir = MEDIA_DIR / "images"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"processed-{uuid.uuid4().hex}.{payload.format}"
    if payload.operation == "ai-upscale":
        result = _upscale_image_with_realesrgan(item.path, payload.max_size, output)
        record = add_media_record(output, "image")
        record.update(result)
        return record
    try:
        with Image.open(item.path) as source:
            image = source.convert("RGBA")
            if payload.operation == "enhance":
                image = image.convert("RGB")
                image = ImageEnhance.Brightness(image).enhance(1.05)
                image = ImageEnhance.Contrast(image).enhance(1.12)
                image = ImageEnhance.Color(image).enhance(1.08)
                image = image.filter(ImageFilter.UnsharpMask(radius=1.2, percent=115, threshold=3))
            elif payload.operation == "upscale":
                image = image.resize(
                    (min(payload.max_size, image.width * 2), min(payload.max_size, image.height * 2)),
                    Image.Resampling.LANCZOS,
                )
            elif payload.operation == "thumbnail":
                image.thumbnail((payload.max_size, payload.max_size), Image.Resampling.LANCZOS)
            elif payload.operation == "background-remove":
                rgba = image.convert("RGBA")
                pixels = rgba.load()
                background = pixels[0, 0]
                for y in range(rgba.height):
                    for x in range(rgba.width):
                        red, green, blue, alpha = pixels[x, y]
                        distance = abs(red - background[0]) + abs(green - background[1]) + abs(blue - background[2])
                        if distance < 28:
                            pixels[x, y] = (red, green, blue, 0)
                image = rgba
            saved = image.convert("RGB") if payload.format == "jpg" else image
            saved.save(output, quality=92 if payload.format == "jpg" else None)
    except Exception as error:
        raise HTTPException(status_code=422, detail=f"Unable to process image: {error}") from error
    return add_media_record(output, "image")


@app.post("/api/image/export-resolution")
def export_image_resolution(payload: ImageResolutionExportRequest):
    with Session(engine) as session:
        item = session.get(Media, payload.media_id)
    if not item or not Path(item.path).is_file():
        raise HTTPException(status_code=404, detail="Source image not found.")
    if item.kind != "image":
        raise HTTPException(status_code=422, detail="Image export requires an image source.")

    from PIL import Image, ImageOps

    heights = {"1080p": 1080, "2160p": 2160}
    height = heights[payload.resolution]
    width = height * 16 // 9
    if payload.aspect == "9:16":
        width, height = height, height * 16 // 9
    elif payload.aspect == "1:1":
        width = height

    output_dir = MEDIA_DIR / "images"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"image-export-{uuid.uuid4().hex}.{payload.format}"
    try:
        with Image.open(item.path) as source:
            image = ImageOps.fit(source, (width, height), method=Image.Resampling.LANCZOS)
            if payload.format == "jpg":
                image = image.convert("RGB")
            image.save(output, quality=92 if payload.format in {"jpg", "webp"} else None)
    except Exception as error:
        output.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"Unable to export image: {error}") from error

    record = add_media_record(output, "image")
    record.update({
        "resolution": f"{width}x{height}",
        "aspect": payload.aspect,
        "resizing": "Lanczos resampling; this does not add model-generated detail.",
    })
    return record


class AudioProcessRequest(BaseModel):
    media_id: int
    start: str = "00:00:00"
    end: str = ""
    speed: float = 1.0
    pitch: float = 0
    noise_reduction: bool = False
    echo: bool = False
    fade_in: float = 0.0
    fade_out: float = 0.0
    volume: float = 1.0
    format: Literal["mp3", "wav", "flac"] = "mp3"


class AudioMixRequest(BaseModel):
    media_ids: list[int]
    volume: float = 0.8
    format: Literal["mp3", "wav", "flac"] = "mp3"


@app.post("/api/audio/process")
def process_audio(payload: AudioProcessRequest):
    with Session(engine) as session:
        item = session.get(Media, payload.media_id)
    if not item or not Path(item.path).is_file():
        raise HTTPException(status_code=404, detail="Source audio not found")
    if item.kind != "audio":
        raise HTTPException(status_code=422, detail="Source must be audio")

    output = MEDIA_DIR / "audio" / f"processed-{uuid.uuid4().hex}.{payload.format}"
    output.parent.mkdir(parents=True, exist_ok=True)
    filters = []
    if payload.noise_reduction:
        filters.append("highpass=f=80,lowpass=f=15000")
    filters.append(f"volume={max(0.1, min(3.0, payload.volume))}")
    filters.append(f"atempo={max(0.5, min(2.0, payload.speed))}")
    if payload.pitch:
        ratio = max(0.5, min(2.0, 2 ** (payload.pitch / 12)))
        filters.append(f"asetrate=44100*{ratio}")
    if payload.echo:
        filters.append("aecho=0.8:0.88:900:0.25")
    if payload.fade_in:
        filters.append(f"afade=t=in:d={max(0.0, payload.fade_in)}")
    if payload.fade_out:
        filters.append(f"afade=t=out:st=0:d={max(0.0, payload.fade_out)}")
    filters.append("loudnorm=I=-16:LRA=11:TP=-1.5")
    command = [ffmpeg_path("ffmpeg"), "-y", "-i", item.path, "-ss", payload.start]
    if payload.end:
        command.extend(["-to", payload.end])
    codec = {"mp3": "libmp3lame", "wav": "pcm_s16le", "flac": "flac"}[payload.format]
    command.extend(["-vn", "-af", ",".join(filters), "-c:a", codec, str(output)])
    result = subprocess.run(command, capture_output=True, text=True, timeout=600)
    if result.returncode != 0:
        if output.exists():
            output.unlink()
        raise HTTPException(status_code=422, detail=result.stderr[-4000:])
    return add_media_record(output, "audio")


@app.post("/api/audio/mix")
def mix_audio(payload: AudioMixRequest):
    if not 2 <= len(payload.media_ids) <= 8:
        raise HTTPException(status_code=422, detail="Choose between 2 and 8 audio tracks to mix.")
    with Session(engine) as session:
        items = [session.get(Media, media_id) for media_id in payload.media_ids]
    if any(item is None or item.kind != "audio" or not Path(item.path).is_file() for item in items):
        raise HTTPException(status_code=422, detail="Every selected track must be an available audio file.")
    tracks = [item for item in items if item is not None]
    command = [ffmpeg_path("ffmpeg"), "-y"]
    for item in tracks:
        command.extend(["-i", item.path])
    volume = max(0.05, min(2.0, payload.volume)) / len(tracks)
    filters = [f"[{index}:a]volume={volume}[a{index}]" for index in range(len(tracks))]
    inputs = "".join(f"[a{index}]" for index in range(len(tracks)))
    filters.append(f"{inputs}amix=inputs={len(tracks)}:duration=longest:normalize=0,"
                   "alimiter=limit=0.95,afade=t=in:d=0.1[aout]")
    output = MEDIA_DIR / "audio" / f"mix-{uuid.uuid4().hex}.{payload.format}"
    output.parent.mkdir(parents=True, exist_ok=True)
    codec = {"mp3": "libmp3lame", "wav": "pcm_s16le", "flac": "flac"}[payload.format]
    result = subprocess.run(
        [*command, "-filter_complex", ";".join(filters), "-map", "[aout]", "-c:a", codec, str(output)],
        capture_output=True, text=True, timeout=600,
    )
    if result.returncode != 0:
        output.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=result.stderr.strip()[-2000:] or "Unable to mix audio tracks")
    return add_media_record(output, "audio")


@app.delete("/api/media/{media_id}")
def delete_media(media_id: int):
    with Session(engine) as session:
        item = session.get(Media, media_id)
        if not item:
            raise HTTPException(status_code=404, detail="Media not found")
        path = Path(item.path)
        session.delete(item)
        session.commit()
    if path.is_file():
        path.unlink()
    return {"deleted": media_id}
