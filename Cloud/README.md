# Cloud

Xvirus Cloud Scanner backend — Node.js/Express service deployed at `cloud.xvirus.net`.

## Overview

Hosts the Xvirus Cloud Scanner web UI and its API. Integrates the [NodeSDK](../NodeSDK/README.md) to scan uploaded files server-side, caches results in MongoDB, and exposes community voting and update-info endpoints. Also serves the static database files downloaded by the SDK/CLI updater.

## Minimum Requirements

- Node.js 26 or later (current LTS)
- MongoDB instance (URI via environment variable)
- NodeSDK binary built for Linux x64 (see [Build SDK](#build-sdk))

## Get Started

```bash
npm install
npm start
```

The server listens on port 80. Place the NodeSDK files in `./sdk/` and the database files in `./public/database/` before starting.

## Build SDK

Builds the NodeSDK for Linux x64 and copies the output to `./sdk/`. On Windows, build it inside an Ubuntu 16.04 WSL distro (glibc 2.23), the same environment the release workflow uses for `NodeSDK-Linux-glibc.zip`:

```bash
npm run build:sdk:wsl
```

This runs [`build-sdk.sh`](build-sdk.sh) in the `Ubuntu-16.04` distro. The first run installs clang-9 and the .NET 8 SDK there. The distro must be x64, so this does not work on ARM64 Windows. In that case, take `NodeSDK-Linux-glibc.zip` from the GitHub release instead and copy the same files. One-time setup:

```bat
curl -LO https://cloud-images.ubuntu.com/releases/xenial/release/ubuntu-16.04-server-cloudimg-amd64-wsl.rootfs.tar.gz
wsl --import Ubuntu-16.04 %LOCALAPPDATA%\WSL\Ubuntu-16.04 ubuntu-16.04-server-cloudimg-amd64-wsl.rootfs.tar.gz
```

On a Linux x64 machine with the .NET 8 SDK and clang, run `npm run build:sdk` instead.

Both run `dotnet publish` on the `NodeSDK` project and copy `XvirusNodeSDK.node`, `XvirusNodeSDK.mjs`, `import.cjs`, the `.so` files, and `runtimes/linux-x64/` into `./sdk/`. The `runtimes` tree holds LLamaSharp's llama.cpp backend (`libllama.so`, `libggml*.so`, `libmtmd.so` under `native/<avx-variant>/`) — the script AI engine resolves it by relative path from the `./sdk/` base folder, so the directory layout must be preserved.

Create a `settings.json` inside `./sdk/` with `DatabaseFolder` set to `"Database"` (the shipped database and AI model files live in `./sdk/Database/`; `public/database/` only serves the update downloads).

To copy the SDK's required database files from `./public/database/` into `./sdk/Database/`, run:

```bash
npm run copy:db
```

The `model.new.ai` source file is copied as `model.ai`.

## Deploy

```bash
npm run deploy
```

Deploys to CapRover under the app name `cloud`.

## Environment Variables

| Variable              | Description                                                              |
|-----------------------|--------------------------------------------------------------------------|
| `MONGODB_URI`         | MongoDB connection string                                                |
| `MAX_CONCURRENT_SCANS`| Maximum parallel file scans (default: `3`)                              |

## API Endpoints

### `POST /api/scan`

Scans an uploaded file. Accepts `multipart/form-data` with a `file` field (max 20 MB).

- Returns a cached result if the file was scanned within the last 24 hours.
- Pass `?force=true` to bypass the cache and force a fresh scan (only allowed if cached result is older than 24 hours).
- Rate limit: 20 requests per 15 minutes per IP.
- Concurrent limit: `MAX_CONCURRENT_SCANS` parallel scans.

**Response:**
```json
{
  "isMalware": false,
  "name": "Safe",
  "malwareScore": 0.01,
  "fileName": "example.exe",
  "fileSize": 102400,
  "md5": "D41D8CD98F00B204E9800998ECF8427E",
  "votes": { "allow": 5, "block": 0 },
  "cached": false,
  "scannedAt": "2026-01-01T00:00:00.000Z"
}
```

### `GET /api/scan/:hash`

Returns the stored scan result for a file MD5 without re-scanning. Used by the web UI to restore a result from a `?hash=<MD5>` link.

- `hash` must be a 32-character MD5 (case-insensitive).
- Rate limit: 60 requests per 15 minutes per IP.
- Returns `404` when the hash has never been scanned.

**Response:**
```json
{
  "isMalware": false,
  "name": "Safe",
  "malwareScore": 1,
  "fileName": "example.exe",
  "fileSize": 102400,
  "md5": "D41D8CD98F00B204E9800998ECF8427E",
  "votes": { "allow": 5, "block": 0 },
  "cached": true,
  "scannedAt": "2026-01-01T00:00:00.000Z",
  "canRescan": false
}
```

`fileName` and `fileSize` are `null` for results stored before those fields were added; the web UI hides them in that case.

### `GET /api/vote/:hash`

Returns whether the current IP has already voted for a file identified by its MD5 hash.

**Response:** `{ "voted": false }` or `{ "voted": true, "vote": "allow" }`

### `POST /api/vote`

Submits a community vote for a file. One vote per IP per file.

**Body:** `{ "hash": "<MD5>", "vote": "allow" | "block" }`

**Response:** `{ "allow": 5, "block": 1 }`

### `GET /api/updateInfo`

Returns current database and app versions for the SDK/CLI updater. Pass `?app=sdk`, `?app=cli`, `?app=antimalware`, or `?app=firewall` to get the corresponding app version entry.

### Legacy Endpoints

| Endpoint             | Description                                      |
|----------------------|--------------------------------------------------|
| `POST /cloudscan.php`| Hash lookup — returns `allow,block` vote counts  |
| `POST /submitvote.php`| Submit a vote by hash (legacy format)           |
