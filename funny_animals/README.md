# Funny Animals AI Studio

Standalone AI animal-comedy Shorts workspace for the Awais Labs repository.

## Current MVP
- Ollama creates a structured short concept, hook, scene beats, narration, caption, hashtags and video prompt.
- ComfyUI generates the original clip through a user-supplied API-format workflow.
- FFmpeg converts the output to a vertical 1080x1920 H.264 MP4 and runs a basic file quality check.
- SQLite queue, mobile-friendly dashboard and platform metadata export bundle.
- No third-party stock footage is used.

## Setup
1. Ensure the existing `ollama` service is running.
2. Install/run ComfyUI on a machine reachable from the Docker host. Configure a video workflow in ComfyUI and export it in API format.
3. Copy that workflow to `funny_animals/workflow_api.json`. The configured prompt node must accept a text input named `text`.
4. Set `COMFYUI_URL` to the ComfyUI base URL and `COMFYUI_PROMPT_NODE_ID` to the workflow node ID containing that text input.
5. Start the existing stack, then run `docker compose -f docker-compose.yml -f docker-compose.animals.yml up --build -d funny-animals`.
6. Open `http://localhost:8010`.

If no workflow is mounted/configured, generation fails with a clear setup error rather than creating a fake video. The API worker currently supports ComfyUI workflows whose output history exposes a video or GIF file. Adjust the workflow's output node as needed.

## Platform publishing
The MVP creates an export bundle with video and metadata. Automatic posting is intentionally not enabled: YouTube requires OAuth and API configuration; TikTok direct posting requires a registered/audited app and explicit creator consent; Facebook Reels requires eligible Page permissions and tokens. Add credentials through secrets/environment variables only, never commit them. Until these integrations are configured and tested, review and upload each export manually.

## Production hardening
The current queue runs as FastAPI background tasks in one process. Add a durable queue (Redis/Celery), authentication, upload/network restrictions, retries, retention controls, and a human approval step before unattended public publishing. AI output and music rights must be checked before posting.
