from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from pixelate import generate_pixel_art, load_image


def env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    val = os.getenv(name)
    if val is None or val.strip() == "":
        return default
    try:
        return int(val)
    except ValueError as exc:
        raise RuntimeError(f"Invalid integer for {name}: {val}") from exc


PORT = env_int("PORT", 8080)
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "/data/output"))
TARGET = env_int("TARGET", 64)
OUTPUT_SCALE = env_int("OUTPUT_SCALE", 8)
CROP_SQUARE = env_bool("CROP_SQUARE", True)
HA_BASE_URL = os.getenv("HA_BASE_URL", "").rstrip("/")
REQUEST_TIMEOUT_SECONDS = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "15"))

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
LATEST_IMAGE_PATH = OUTPUT_DIR / "latest.png"
LATEST_META_PATH = OUTPUT_DIR / "latest.json"

app = FastAPI(title="Auto Pixel Cover", version="0.1.0")


class GenerateRequest(BaseModel):
    image_url: str = Field(..., min_length=1)
    artist: Optional[str] = None
    album: Optional[str] = None
    title: Optional[str] = None
    entity_id: Optional[str] = None
    target: Optional[int] = Field(default=None, ge=8, le=512)
    output_scale: Optional[int] = Field(default=None, ge=1, le=32)
    crop_square: Optional[bool] = None


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def resolve_image_url(image_url: str) -> str:
    image_url = image_url.strip()
    if image_url.startswith("http://") or image_url.startswith("https://"):
        return image_url
    if image_url.startswith("/"):
        if not HA_BASE_URL:
            raise HTTPException(
                status_code=400,
                detail="image_url is relative but HA_BASE_URL is not configured",
            )
        return urljoin(HA_BASE_URL + "/", image_url.lstrip("/"))
    raise HTTPException(status_code=400, detail="image_url must be an absolute URL or start with '/'")


def read_json_file(path: Path) -> Optional[dict[str, Any]]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=str(path.parent), delete=False) as tmp:
        tmp.write(data)
        tmp_path = Path(tmp.name)
    tmp_path.replace(path)


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    atomic_write_bytes(path, (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8"))


async def download_image_bytes(url: str) -> bytes:
    headers = {"User-Agent": "auto-pixel-cover/0.1"}
    timeout = httpx.Timeout(REQUEST_TIMEOUT_SECONDS)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=headers) as client:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Failed to download image: {exc}") from exc

    content_type = (resp.headers.get("content-type") or "").lower()
    if content_type and not content_type.startswith("image/"):
        # Some sources omit content-type; only reject obvious non-images.
        raise HTTPException(status_code=400, detail=f"URL did not return an image (content-type: {content_type})")
    if not resp.content:
        raise HTTPException(status_code=502, detail="Downloaded image was empty")
    return resp.content


def generate_latest_png_bytes(
    image_bytes: bytes,
    *,
    target: int,
    output_scale: int,
    crop_square: bool,
) -> bytes:
    try:
        img = load_image(io.BytesIO(image_bytes))
        out = generate_pixel_art(
            img,
            target=target,
            output_scale=output_scale,
            crop_square=crop_square,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to process image: {exc}") from exc

    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "latest_exists": LATEST_IMAGE_PATH.exists(),
        "output_dir": str(OUTPUT_DIR),
    }


@app.get("/latest.json")
async def latest_json() -> JSONResponse:
    meta = read_json_file(LATEST_META_PATH)
    if meta is None:
        raise HTTPException(status_code=404, detail="No latest image metadata yet")
    return JSONResponse(meta, headers={"Cache-Control": "no-store"})


@app.get("/latest.png")
async def latest_png() -> FileResponse:
    if not LATEST_IMAGE_PATH.exists():
        raise HTTPException(status_code=404, detail="No latest image yet")
    return FileResponse(
        LATEST_IMAGE_PATH,
        media_type="image/png",
        filename="latest.png",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/generate")
async def generate(req: GenerateRequest) -> dict[str, Any]:
    resolved_url = resolve_image_url(req.image_url)
    target = req.target if req.target is not None else TARGET
    output_scale = req.output_scale if req.output_scale is not None else OUTPUT_SCALE
    crop_square = req.crop_square if req.crop_square is not None else CROP_SQUARE

    image_bytes = await download_image_bytes(resolved_url)
    source_hash = hashlib.sha256(image_bytes).hexdigest()

    existing = read_json_file(LATEST_META_PATH)
    existing_source = (existing or {}).get("source", {})
    existing_settings = (existing or {}).get("settings", {})
    if (
        existing
        and existing_source.get("source_hash") == source_hash
        and existing_settings.get("target") == target
        and existing_settings.get("output_scale") == output_scale
        and existing_settings.get("crop_square") == crop_square
        and LATEST_IMAGE_PATH.exists()
    ):
        return {
            "status": "skipped",
            "reason": "same_image_and_settings",
            "latest_png": "/latest.png",
            "latest_json": "/latest.json",
            "metadata": existing,
        }

    png_bytes = generate_latest_png_bytes(
        image_bytes,
        target=target,
        output_scale=output_scale,
        crop_square=crop_square,
    )

    metadata = {
        "status": "ok",
        "generated_at": utc_now_iso(),
        "source": {
            "image_url": req.image_url,
            "resolved_image_url": resolved_url,
            "source_hash": source_hash,
        },
        "track": {
            "artist": req.artist,
            "album": req.album,
            "title": req.title,
            "entity_id": req.entity_id,
        },
        "settings": {
            "target": target,
            "output_scale": output_scale,
            "crop_square": crop_square,
        },
        "output": {
            "latest_png": str(LATEST_IMAGE_PATH),
            "latest_json": str(LATEST_META_PATH),
            "size_px": target * output_scale,
        },
    }

    atomic_write_bytes(LATEST_IMAGE_PATH, png_bytes)
    atomic_write_json(LATEST_META_PATH, metadata)

    return {
        "status": "generated",
        "latest_png": "/latest.png",
        "latest_json": "/latest.json",
        "metadata": metadata,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server:app", host="0.0.0.0", port=PORT, reload=False)
