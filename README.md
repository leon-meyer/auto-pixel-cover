# Auto Pixel Cover

Tiny service that turns album cover art into pixel art (pure pixelation, KISS).

Built for this flow:
- Home Assistant detects a track change on a `media_player`
- HA calls this service
- Service downloads the cover image, pixelates it, and saves `latest.png`
- HA dashboard shows `http://<truenas-ip>:8080/latest.png`

Works with **Spotify** or **Music Assistant** as long as the cover is exposed by a Home Assistant `media_player` entity (no provider-specific API integration).

## What it does (current MVP)

- Pure pixelation only (downscale + nearest-neighbor upscale)
- Auto mode for album covers: center-crop to square, pixelate to a target grid (default `64x64`), upscale to `512x512`
- Single output only: `latest.png` + `latest.json` (overwritten each time)
- Simple HTTP API for Home Assistant / automations
- Docker-ready for TrueNAS Scale

## Project files

- `pixelate.py` - pixelation logic + CLI
- `server.py` - small FastAPI service (`/generate`, `/latest.png`, `/health`)
- `Dockerfile` / `docker-compose.yml` - container packaging

## CLI usage (local)

Requires Python + Pillow.

```bash
# manual mode (legacy): block size based on input dimensions
python pixelate.py input.jpg output.png --scale 10

# auto mode (default): square cover -> 64x64 pixels -> 512x512 output
python pixelate.py Nirvana.jpg output.png --target 64 --output-scale 8

# auto mode but keep original aspect ratio (no square crop)
python pixelate.py input.jpg output.png --target 64 --output-scale 8 --no-crop
```

## Run the API locally

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

export OUTPUT_DIR=./data/output
export TARGET=64
export OUTPUT_SCALE=8
export CROP_SQUARE=true
export HA_BASE_URL=http://homeassistant.local:8123   # optional but recommended
export PORT=8080

python -m uvicorn server:app --host 0.0.0.0 --port 8080
```

Health check:

```bash
curl http://localhost:8080/health
```

Manual generate test:

```bash
curl -X POST http://localhost:8080/generate \
  -H "Content-Type: application/json" \
  -d '{
    "image_url": "https://example.com/cover.jpg",
    "artist": "Artist",
    "album": "Album",
    "title": "Track",
    "entity_id": "media_player.living_room"
  }'
```

Then open:
- `http://localhost:8080/latest.png`
- `http://localhost:8080/latest.json`

## API

### `POST /generate`
Triggers pixelation and overwrites the latest output.

Request body:

```json
{
  "image_url": "https://.../cover.jpg",
  "artist": "optional",
  "album": "optional",
  "title": "optional",
  "entity_id": "optional media_player entity id"
}
```

Notes:
- `image_url` can be absolute (`https://...`) or relative (`/api/media_player_proxy/...`)
- If `image_url` is relative, set `HA_BASE_URL` (e.g. `http://homeassistant.local:8123`)
- If the same image + same settings were already generated, the service returns `"status": "skipped"`

### `GET /latest.png`
Returns the latest generated pixel-art PNG (`Cache-Control: no-store`).

### `GET /latest.json`
Returns metadata for the latest generated image.

### `GET /health`
Simple health endpoint.

## Docker

### Build and run with Docker

```bash
docker build -t auto-pixel-cover .
docker run -d \
  --name auto-pixel-cover \
  -p 8080:8080 \
  -e PORT=8080 \
  -e OUTPUT_DIR=/data/output \
  -e TARGET=64 \
  -e OUTPUT_SCALE=8 \
  -e CROP_SQUARE=true \
  -e HA_BASE_URL=http://homeassistant.local:8123 \
  -v $(pwd)/data:/data \
  --restart unless-stopped \
  auto-pixel-cover
```

### Docker Compose

A sample `docker-compose.yml` is included. Edit `HA_BASE_URL`, then:

```bash
docker compose up -d --build
```

## TrueNAS Scale (Custom App / Docker)

Use the image you build/push (or build on a machine and deploy according to your workflow), then configure:

- **Port:** `8080` -> `8080`
- **Volume:** host dataset/path -> `/data` (stores `/data/output/latest.png`)
- **Env vars:**
  - `PORT=8080`
  - `OUTPUT_DIR=/data/output`
  - `TARGET=64` (64x64 pixel grid)
  - `OUTPUT_SCALE=8` (512x512 output)
  - `CROP_SQUARE=true`
  - `HA_BASE_URL=http://<home-assistant-ip>:8123`

The container exposes `/health` for health checks.

## Home Assistant integration (KISS)

This uses a generic `media_player` entity, so it works for Spotify or Music Assistant.

Recommended trigger: when `entity_picture` changes (that means new artwork is available).

### 1) `rest_command` (e.g. in `configuration.yaml`)

```yaml
rest_command:
  generate_pixel_cover:
    url: "http://TRUENAS_IP:8080/generate"
    method: post
    content_type: "application/json"
    timeout: 30
    payload: >
      {{ {
        "image_url": state_attr('media_player.YOUR_PLAYER', 'entity_picture'),
        "artist": state_attr('media_player.YOUR_PLAYER', 'media_artist'),
        "album": state_attr('media_player.YOUR_PLAYER', 'media_album_name'),
        "title": state_attr('media_player.YOUR_PLAYER', 'media_title'),
        "entity_id": "media_player.YOUR_PLAYER"
      } | tojson }}
```

Replace:
- `TRUENAS_IP`
- `media_player.YOUR_PLAYER` (Spotify or Music Assistant player entity)

### 2) Automation (track/art change)

```yaml
automation:
  - alias: Pixel cover - generate on track art change
    mode: restart
    trigger:
      - platform: state
        entity_id: media_player.YOUR_PLAYER
        attribute: entity_picture
    condition:
      - condition: template
        value_template: >
          {{ state_attr('media_player.YOUR_PLAYER', 'entity_picture') not in [none, '', 'unknown', 'unavailable'] }}
    action:
      - action: rest_command.generate_pixel_cover
```

This triggers on artwork changes (practically: track/album art changes) and sends the cover URL to the generator.

### 3) Dashboard (Option A, simplest)

Use a Picture card with the image URL:

```text
http://TRUENAS_IP:8080/latest.png
```

If your dashboard caches the image too aggressively, a reliable fallback is a **Generic Camera** pointing to the same URL, then display the camera entity in the dashboard.

## Environment variables

- `PORT` (default `8080`)
- `OUTPUT_DIR` (default `/data/output`)
- `TARGET` (default `64`) - pixel grid size
- `OUTPUT_SCALE` (default `8`) - output multiplier (`TARGET * OUTPUT_SCALE`)
- `CROP_SQUARE` (default `true`) - center-crop covers to square
- `HA_BASE_URL` (default empty) - needed for relative HA image URLs like `/api/media_player_proxy/...`
- `REQUEST_TIMEOUT_SECONDS` (default `15`)

## Notes / limitations (by design)

- Pure pixelation only (no palette reduction/dithering yet)
- Single latest image only (no history yet)
- No auth on the endpoint (assume trusted LAN)
- For HA display, caching behavior depends on the card/frontend; the service serves `latest.png` with `no-store`
