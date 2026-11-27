# AI Creator Studio

AI Creator Studio is a local-first Windows app for organizing and editing media. The Python API stores project data in SQLite and media on the local disk; the React/Vite frontend runs locally in the browser.

## Requirements

- Windows 10 or later
- Python 3.11+
- Node.js compatible with Vite 8 and npm
- FFmpeg and FFprobe on `PATH` for video processing, thumbnails, and exports
- Optional local AI model files for model-backed image generation or transcription

The app does not require API keys or a cloud service. It does not automatically download models.

## Install

From the project root in PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Set-Location frontend
npm ci
Set-Location ..
```

## Start

Open two PowerShell terminals in the project root.

Backend:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Frontend:

```powershell
Set-Location frontend
npm run dev
```

Open <http://127.0.0.1:5173>. The backend health endpoint is <http://127.0.0.1:8000/api/health>. `start.ps1` starts the backend and Tauri desktop development app.

## Features

- Local project, character, media, and storage management backed by SQLite.
- Upload supported image, audio, and video files up to 20 GiB.
- Video editor tools for trimming, merging, splitting, audio mixing, subtitles, and up to 4K source-video exports.
- Text-to-image uses the existing local SD-Turbo integration when its optional weights are installed; generated images can be cropped/resampled to exact 1080p or 4K dimensions with a clear warning that resizing does not add detail.
- Text-to-video offers a local SD-Turbo-generated still with an FFmpeg pan/zoom animation at 1080p or 4K output. This is explicitly an image-based motion clip, not temporal video-model generation; output detail is upscaled from 512 × 512.
- Thumbnail Generator samples and ranks video frames using sharpness, contrast, color, and exposure, then creates 1920 × 1080 JPEGs. This is local frame analysis, not generative AI.
- Downloads centralizes local media with image/video/audio previews, download links, and deletion.
- Basic image processing, local audio tools, procedural music/effects, and Windows speech synthesis.
- Cache cleanup only targets cache, temporary, and preview directories; originals are not automatically deleted.

## Local AI capabilities and limitations

- Text-to-image uses SD-Turbo only when the model weights and optional AI dependencies are already installed locally. Generation fails explicitly if they are missing; it does not create placeholder images.
- Whisper Base can be used for local subtitles once installed.
- Temporal text-to-video model generation is not included because no compatible local video model is present. The image-to-motion workflow is labelled separately and never claims temporal video-model output.
- No model weights are bundled or downloaded automatically. The optional model manager lists model sizes and license terms; review these before choosing to download.
- Optional AI dependencies are listed in `backend\requirements-ai.txt`. They are not needed for the non-AI features.
- Image export resolution should not be confused with native model resolution; resampling cannot add generated detail.

## Data and privacy

User media, database files, local models, environment files, and build artifacts are excluded by `.gitignore`. Keep a separate backup of important local projects and media. Do not commit credentials or personal media.

## Test

```powershell
.\.venv\Scripts\python.exe -m pytest -q
Set-Location frontend
npm run lint
npm run build
```
