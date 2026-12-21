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
| `RUTRACKER_LOGIN` | Direct only | Your RuTracker username |
| `RUTRACKER_PASSWORD` | Direct only | Your RuTracker password |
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

Pages are fetched in order in both modes. The search stops at an empty or repeated page. A request error stops the entire call without returning partial results as a successful search.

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

## Request handling

The default backend (`RUTRACKER_HTTP_BACKEND=direct`) uses the configured login and
password. Discovery and `get_topic_url` work without a network session. Login is
attempted once on the first network operation. Read requests can retry transient
server and transport failures. A verification response, expired login, or 4xx
response stops the call. Do not put these errors in an automatic retry loop.

A response with an unrecognized layout is an error, even with HTTP 200. Both
backends check the structure of bencoded .torrent metadata before returning
the original bytes. The attachment limit is 10 MiB. The checks do not verify
piece hashes or download payload files.

## Experimental browser backend

Browser mode uses a dedicated Chromium profile. It defaults to **headless**
and requires an existing authorized session. A fresh profile has no login.
This backend never sends a password, exports cookies or automates verification.
If the profile is signed out or the site requires verification, the tool
returns an error. No automatic fallback to a different backend occurs.

Example from an existing Python 3.13 environment on Windows:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-browser.txt
.\.venv\Scripts\python.exe -m playwright install chromium
$env:RUTRACKER_HTTP_BACKEND = "browser"
$env:RUTRACKER_PROXY = ""
.\.venv\Scripts\python.exe check_browser.py --discovery-only
```

The smoke test lists all five tools over STDIO. Without `--discovery-only`,
it makes a single search call and returns a nonzero exit code on failure.
It does not prompt for input. Set `RUTRACKER_BROWSER_HEADLESS=false` only
when deliberately running a visible browser with an interactive MCP client.

The dedicated profile defaults to `.rutracker-browser/` (ignored by Git).
Set `RUTRACKER_BROWSER_PROFILE` to an absolute private path if needed.
Keep it outside shared folders and use one process per profile. Browser mode
does not support `RUTRACKER_PROXY`. The provided Docker image uses direct mode.

## Offline tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Set `TEST_HEADLESS=1` to include Chromium if Playwright and its browser
are installed. Browser fixtures use a new temporary profile and intercept
requests offline. The HTTP tests use a loopback server and dummy credentials.
These checks do not establish live access to RuTracker.
