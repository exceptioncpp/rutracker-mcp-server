# rutracker-mcp-server

A **Model Context Protocol (MCP) server** for [RuTracker](https://rutracker.org) — the popular Russian torrent tracker.

Built with [FastMCP](https://github.com/PrefectHQ/fastmcp) and a forked [py-rutracker-client](https://github.com/carrysauce/py_rutracker/tree/copilot/add-magnet-link-to-search-output) (pinned in `requirements.txt` to the current commit from that branch), this server exposes RuTracker search and download functionality as MCP tools that can be used directly by Claude (Desktop or API) and other MCP-compatible clients.

---

## Features

| Tool | Description |
|------|-------------|
| `search_torrents` | Search RuTracker by keyword on a specific page (50 results/page, with magnet URLs from the client library) |
| `search_all_pages` | Multi-page search with streaming progress updates |
| `get_torrent_info` | Fetch full description, quality/codec details, and metadata from a topic page |
| `download_torrent` | Download a `.torrent` file by topic ID — returns an MCP file attachment plus metadata |
| `get_topic_url` | Get the forum page URL and direct download URL for a topic ID |

All long-running tools use `ctx.report_progress()` and `ctx.info()` for **streaming progress feedback** in compatible clients.

---

## Requirements

- Python 3.13+
- A valid [RuTracker](https://rutracker.org) account
- `pip install -r requirements.txt`

---

## Installation

```bash
# 1. Clone the repository
git clone https://github.com/exceptioncpp/rutracker-mcp-server.git
cd rutracker-mcp-server

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure credentials
cp .env.example .env
# Edit .env and fill in RUTRACKER_LOGIN and RUTRACKER_PASSWORD
```

---

## Configuration

Set the following environment variables (or use a `.env` file with `python-dotenv`):

| Variable | Required | Description |
|---|---|---|
| `RUTRACKER_LOGIN` | ✅ | Your RuTracker username |
| `RUTRACKER_PASSWORD` | ✅ | Your RuTracker password |
| `RUTRACKER_PROXY` | ❌ | HTTP/SOCKS proxy URL (e.g. `socks5://127.0.0.1:1080`) |

---

## Running the Server

### stdio (Claude Desktop)

```bash
RUTRACKER_LOGIN=user RUTRACKER_PASSWORD=pass python server.py --transport stdio
```

### Streamable HTTP (remote / web clients)

```bash
RUTRACKER_LOGIN=user RUTRACKER_PASSWORD=pass python server.py --transport streamable-http --host 0.0.0.0 --port 8000
```

### SSE (legacy HTTP streaming)

```bash
RUTRACKER_LOGIN=user RUTRACKER_PASSWORD=pass python server.py --transport sse --host 0.0.0.0 --port 8000
```

---

## Self-Hosting with Docker

### Build locally

```bash
docker build -t rutracker-mcp .
docker run -e RUTRACKER_LOGIN=user -e RUTRACKER_PASSWORD=pass -p 8000:8000 rutracker-mcp
```

Point your MCP client at `http://localhost:8000/mcp`.

### GitHub Actions — automated builds

The repository ships a GitHub Actions workflow (`.github/workflows/docker-build.yml`) that automatically builds and pushes the Docker image to the **GitHub Container Registry (GHCR)** on every push to `main`.

The image is published at:

```
ghcr.io/<your-github-username>/rutracker-mcp-server:latest
```

To pull and run the pre-built image on your server:

```bash
# Pull the latest image
docker pull ghcr.io/<your-github-username>/rutracker-mcp-server:latest

# Run it
docker run -d \
  -e RUTRACKER_LOGIN=user \
  -e RUTRACKER_PASSWORD=pass \
  -p 8000:8000 \
  ghcr.io/<your-github-username>/rutracker-mcp-server:latest
```

The workflow tags each image with `latest` (on the default branch) and the short commit SHA, so you can pin to a specific build if needed.

---

## Claude Desktop Integration

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "rutracker": {
      "command": "python",
      "args": ["/absolute/path/to/server.py", "--transport", "stdio"],
      "env": {
        "RUTRACKER_LOGIN": "your_username",
        "RUTRACKER_PASSWORD": "your_password"
      }
    }
  }
}
```

---

## Tool Reference

### `search_torrents`

Search for torrents on page N.

**Parameters:**
- `query` (str) — search keywords
- `page` (int, default `1`) — page number (50 results per page)

**Returns:** list of torrent objects with `topic_id`, `title`, `category`, `author`, `size`, `unit`, `download_url`, `title_url`, `magnet_url`, `seedmed`, `leechmed`, `download_counter`, `added`.

---

### `search_all_pages`

Multi-page search with real-time progress streaming (parallel in direct mode, sequential in browser mode).

**Parameters:**
- `query` (str) — search keywords
- `max_pages` (int, default `10`) — number of pages to fetch (max 10)

**Returns:** combined list of all matching torrent objects.

---

### `download_torrent`

Download a `.torrent` file.

**Parameters:**
- `topic_id` (int) — RuTracker topic/torrent ID

**Returns:** an embedded MCP file/resource containing the `.torrent` bytes, plus structured metadata like `topic_id`, `filename`, `size_bytes`, `mime_type`, and `delivery`.

This works better with MCP-native clients than returning raw Base64 inside JSON.

---

### `get_torrent_info`

Fetch full metadata from a torrent's topic page, including quality/codec/resolution details typically found in the uploader's description.

**Parameters:**
- `topic_id` (int) — RuTracker topic/torrent ID

**Returns:**
- `title` — full torrent title
- `category` — forum category
- `poster` / `poster_url` — uploader name and profile link
- `description` — full post text (technical specs, quality notes, plot, etc.)
- `description_html` — raw HTML of the post body
- `magnet_link` — magnet URI if present
- `topic_url` / `download_url` — page and direct download URLs

---

### `get_topic_url`

Get page and download URLs for a topic.

**Parameters:**
- `topic_id` (int) — RuTracker topic/torrent ID

**Returns:** `{"topic_id": 12345, "topic_url": "https://...", "download_url": "https://..."}`

---

## Notes

- RuTracker may require solving a CAPTCHA on first login or after inactivity. If authentication fails, log in via a browser on the same IP first.
- This server downloads **only `.torrent` metadata files**, not the actual torrent content. Use a BitTorrent client (qBittorrent, Transmission, etc.) to download the content.
- The server authenticates lazily on the first network tool call and reuses its session for the lifetime of the process.

## Experimental browser backend (Windows first)

Cloudflare may return a challenge to a direct HTTP client. The direct backend
now reports those responses explicitly and MCP tool discovery no longer
depends on a successful login. The optional browser backend retains the SDK
parsers and MCP tools, but uses a dedicated **visible Chromium profile**. When
verification or sign-in is required, complete it yourself in the browser
window and retry the tool. Requests are ordinary same-origin GET requests in
that user-authorized session. This prototype does not automate interactive
verification, export cookies, or disguise the browser.

From an existing Python 3.13 virtual environment on Windows:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-browser.txt
.\.venv\Scripts\python.exe -m playwright install chromium
$env:RUTRACKER_HTTP_BACKEND = "browser"
Remove-Item Env:RUTRACKER_PROXY -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe check_browser.py --discovery-only
.\.venv\Scripts\python.exe check_browser.py --query Ubuntu
```

The smoke test launches the actual STDIO server and keeps the connection open
while you complete interactive sign-in. To use the server in an MCP client,
launch `python server.py --transport stdio`.

For use with MCP Inspector or another STDIO client, configure the same Python
executable and `server.py --transport stdio` command with this repository as
the working directory. Add `RUTRACKER_HTTP_BACKEND=browser` to the local
`.env` or set it in the client process environment. If `RUTRACKER_PROXY` is
set in `.env`, remove/comment that line for the browser prototype.

1. List tools. All five tools should appear before the browser opens.
2. Call `search_torrents` (for example with `query=Ubuntu`). The first call
   opens Chromium. If prompted, interactively complete the site's verification
   and login in that window.
3. Call the search tool again. Then exercise `get_torrent_info` and
   `download_torrent` with a known, legally accessible topic.
4. On a verification error, open RuTracker in the dedicated browser window,
   complete the site's checks and try again once. Stop if access is denied.

The dedicated profile is stored in `.rutracker-browser/` by default (ignored
by Git). Treat it as confidential and keep it outside shared folders. Do not
use an existing personal browser profile. You can set
`RUTRACKER_BROWSER_PROFILE` to an absolute private path for stable operation.
Only one process should use a profile at a time. The browser backend does
not use the username/password variables and does not support the direct
backend's proxy setting. Keep the browser visible and open while using the
server. Browser mode requires a desktop session, so the existing Linux
Docker image still runs direct mode only.

Direct mode remains the default:

```ini
RUTRACKER_HTTP_BACKEND=direct
```

Run offline regression tests with
`python -m unittest discover -s tests -v`. Passing them does not establish
whether RuTracker will permit automated requests in the user browser.
