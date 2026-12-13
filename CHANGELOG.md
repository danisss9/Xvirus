# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## [5.3.0]

### Added

- The scan functions of the Node.js and Native SDKs (`scan`, `scanAsString`, `scanFolder`,
  `scanFolderAsString`) take an optional `scanId`. `cancelScan` cancels every in-progress scan
  registered under that id, or under the file/folder path when no id was given. Several scans
  can share an id. Ids are case-sensitive.
- NativeSDK `ActionResult` and `ScanResult` have a new `ErrorId` field that gives the error
  category (`FileNotFound`, `AccessDenied`, `Cancelled`, `Network`, …) so callers can branch
  on it instead of on the message. It is `0` on success. The values are listed in
  `NativeSDK/README.md` and the C enum in `NativeSDK/example/xvneng.h`.
- CycloneDX software and cryptography bills of materials (`sbom.cdx.json`, `cbom.cdx.json`)
  and the script that generates them (`scripts/generate-bom.py`).
- `YaraTranslator`, a .NET 8 tool that converts YARA 4.x rules into Xvirus heuristic
  database entries (`heurlist.db` / `heurlist2.db`). It includes a parser, string and
  condition lowering, DNF-based line planning, database merge/prune support, validation,
  JSON reports and a per-rule manifest. See `YaraTranslator/README.md`.

### Changed

- **Breaking (NativeSDK):** `scan`, `scanAsString`, `scanFolder` and `scanFolderAsString` now
  take a second `scanId` argument; pass `NULL` to keep registering the scan under its path.
  `ActionResult` gains a trailing `ErrorId` field, and `ScanResult` gains `ErrorId` between
  `Error` and `IsMalware`, so C/C++ callers must update their function pointer types and
  struct definitions.
- Heuristic dependencies are now hard requirements in `Scanner`: an anchor with missing
  dependencies no longer falls through to score-based detection, and unnamed support
  patterns no longer contribute score. `DB.LoadAhoCorasick` also strips the `!` prefix
  from negative dependencies so they can be detected as present. Existing databases have
  no dependency entries, so their behaviour is unchanged.

### Fixed

- Starting a scan of a path that is already being scanned no longer cancels the earlier scan.
  Concurrent scans now run independently.
- A file that fails with an unexpected error during a folder scan (for example, one deleted or
  locked mid-scan) is now returned as an error result instead of ending the folder scan.

## [5.2.2]

### Added

- Performance and resource usage report for the C#, Native and Node.js SDKs and the CLI
  (`Benchmarks/BENCHMARK_REPORT.md`), with the harness used to produce it.
- NativeSDK README now documents how to read and free `scanFolder` results.

### Changed

- SDK and CLI builds now use Node.js 26 LTS. The GitHub release workflows, Cloud Docker image,
  and CapRover deployments were updated accordingly.
- XvirusUI and XvirusInstaller now use Neutralino.js 6.10.0.
- NodeSDK updated to Microsoft.JavaScript.NodeApi 0.9 and ONNX Runtime 1.24.4.
- `checkUpdates()` now returns `"There is a new SDK version available!"` when a newer SDK exists,
  matching the documentation (it previously returned `"There is a new version available!"`).

### Fixed

- NodeSDK `unload()` no longer crashes the process on exit. The scanner now disposes its ONNX
  Runtime session and LLamaSharp model while the host process is still alive instead of relying on
  finalizers during teardown.
- `checkUpdates()` and `checkUpdates(true)` no longer crash after a database download or engine
  reload. Reloading the engine (`load(true)`) is also fixed.
- NodeSDK now preloads the bundled ONNX Runtime from the SDK folder, preventing Windows from
  loading the older `System32\onnxruntime.dll` and silently disabling AI scanning.
- `load()` and `checkUpdates()` can be called without arguments; optional boolean parameters are
  now handled correctly.
- Cloud scanner updated to the 5.2.2 Linux NodeSDK binaries.
- CLI `sf` no longer crashes, and `ScanFolderString()` (C# SDK) and `scanFolderAsString`
  (NativeSDK) now return every result as a JSON array. Paths containing `[` or `]` are no longer
  corrupted.
- NativeSDK `scanFolder` now returns the actual scan results. The array ends with an all-zero
  `ScanResult` (`Path == NULL`) so callers can tell where it ends.
- The SDKs no longer add every running process to `rules.json` as an allow rule on the first
  `load()`.
- AI Script scanning in the NativeAOT SDKs (Native, Node.js) now loads the llama.cpp backend that
  matches the CPU's AVX support instead of the slowest no-AVX one, making it about 30× faster. It
  also no longer hangs when called from the Node.js main thread.
- Windows system files signed through security catalogs are now recognised as trusted instead of
  being passed to the AI engine, which flagged some of them as malware.

### Security

- Embedded Authenticode signatures are now verified with the Windows trust provider before a file
  is trusted. Previously any embedded certificate was enough to mark a file as Safe and skip
  heuristics and AI, so a tampered or self-signed file could bypass scanning.

## [5.2.1]

### Added

- New setting `EnableAIScriptScan` — enables or disables the LLM-based AI script scanner
  (`AIScript`, `scriptmodel.gguf`). Default: _false_ (opt-in). It works independently of
  `EnableAIScan`, which controls only the ONNX PE engine.

### Changed

- Update checks skip the `scriptmodel.gguf` download while `EnableAIScriptScan` is disabled, and
  `DatabaseVersion.ScriptAIModel` is left untouched so the model is fetched once the setting is
  enabled. `UpdateMethod` gained an optional `IsEnabled` gate for conditional downloads.

## [5.2.0]

### Added

- New AI-based script scanner (`AIScript`). Script files (`.bat`, `.cmd`, `.ps1`, `.py`, `.js` and
  `.vbs`) are classified by a dedicated Qwen Coder GGUF model (`scriptmodel.gguf`) running on CPU via
  LLamaSharp, alongside the existing ONNX PE engine. Inference uses a 4096 token context, greedy
  sampling and a grammar that constrains the model output to exactly one verdict. A malicious or
  suspicious verdict is reported as `AI.Script.Malicious` or `AI.Script.Suspicious`; benign files
  continue through the remaining scan engines. Script content is truncated to 12000 characters to fit
  the context window, and chat template special tokens (`<|im_start|>`, `<|im_end|>`,
  `<|endoftext|>`) are stripped so a malicious script cannot inject a fake verdict into the prompt.
- New setting `MaxAIScriptScanLength` — maximum file size for AI script scanning in bytes. Default:
  _1048576_ (1 MB). The script scanner runs whenever `EnableAIScan` is enabled, no new toggle is
  required.
- The script AI model is now a first-class updatable database component: the update server advertises
  it as `Scriptmodel`, `DatabaseVersion` gains a `ScriptAIModel` entry, and the `update` command
  downloads `scriptmodel.gguf` from the Xvirus cloud like every other database file.

### Changed

- Database and AI model downloads are now streamed to disk instead of being fully buffered in memory,
  which is required for the ~1 GB script model. Partially downloaded files are removed automatically
  so the next update attempt starts clean.
- New dependency: LLamaSharp (script AI inference).

## [5.1.3]

### Added

- Cloud reputation scanner, gated by the new `SettingsDTO.EnableCloudScan` flag (off by default).
  After local engines (signatures, heuristics, AI) fail to reach a verdict, the engine queries the
  Xvirus cloud (`cloud.xvirus.net/api/reputation`) with the file's MD5 hash and returns
  `Cloud.Suspicious` when the cloud flags it as malware or `Safe` when explicitly clean. The
  lookup is fail-open with a 4-second timeout: any network error, offline state, or unknown hash
  returns `null` and local scanning continues uninterrupted — no file content is ever uploaded,
  only the hash. Documented in all SDK and CLI READMEs.
- Archive unpacking in the scan engine, gated by the new `SettingsDTO.EnableArchiveScan` flag
  (off by default). When enabled, the engine extracts zip-based archives (`.zip`, `.jar`, `.war`,
  `.ear`, `.apk`, `.xpi`, `.nupkg`, `.whl`, `.egg`) to a temp directory and recursively scans each
  entry. New configurable guards: `MaxArchiveDepth` (default 3), `MaxArchiveTotalSize`
  (default 100 MB), and `MaxArchiveFileCount` (default 1000). Zip-slip / zip-bomb attempts are
  detected and reported as `Suspicious.ArchiveBomb`. A malware hit on an inner entry is reported
  against the outer archive path so quarantine targets the archive. rar/7z support is pending a
  SharpCompress license check.
- Added `OnlyScanExecutables` to `Settings` and wired it up in
  `Scanner.ScanFile`. When enabled, the engine short-circuits non-executable files
  as Safe before the expensive hash computation and database lookups. Archives are exempt when
  `EnableArchiveScan` is on, since they may contain executables worth scanning. Default: _false_.

### Changed

- Refactored the Aho-Corasick heuristics engine (`Aho.cs`). The automaton-walking loop that was
  copy-pasted across `Contains(string)`, `Contains(FileStream)`, and `Search(FileStream)` is now
  a single shared `Advance` helper, eliminating the duplication flagged by the two `// todo`
  markers. The `FileStream` overloads were also optimized: instead of calling
  `reader.ReadBytes(1)` + `BitConverter.ToString()` for every single byte (allocating a `byte[]`
  and a `string` per byte), they now read in 64 KB chunks and convert bytes to hex characters
  in-place via a zero-allocation `ByteToHexChars` helper. This removes per-byte GC pressure and
  reduces I/O syscalls by ~65000× on large files. Both methods are annotated with
  `[MethodImpl(AggressiveInlining)]` and remain AOT-safe.

## [5.1.2]

### Added

- Scan cancellation support across the engine, all SDKs, and the CLI. A scan is identified by the
  file/folder path being scanned — cancel an in-progress scan by passing that same path:
  - `Scanner.ScanFile` and `Scanner.ScanFolder` register the scan under its path; new `CancelScan(string path)` cancels it. Both also accept an optional `CancellationToken`.
  - CSharpSDK: new `CancelScan(path)` and `CancelAllScans()` plus `Scan`/`ScanFolder` overloads that accept a `CancellationToken`
  - NativeSDK: new `cancelScan(path)` and `cancelAllScans` C exports
  - NodeSDK: new `cancelScan(path)` and `cancelAllScans()` functions
  - XvirusCLI: <kbd>Ctrl</kbd>+<kbd>C</kbd> cancels a running scan and still prints partial results
- Bloom filter pre-scan to speed up signature checks: the engine now consults a compact BloomFilter built from the safe and malware hash sets before performing exact hash lookups, allowing known-clean files to skip costly I/O and full-hash verification. The BloomFilter is used across SDKs to improve common-case scanning performance.

### Changed

- A cancelled folder scan returns the results gathered so far instead of discarding them

## [5.1.1]

### Fixed

- Removed `System.Security.Cryptography.Pkcs` dependency — replaced `SignedCms` with `X509Certificate2Collection.Import()` for AOT-compatible PE digital signature extraction on Linux

## [5.1]

### Added

- XvirusAI now works on C++ bindings (NativeSDK)
- Added XvirusSDK Node.js bindings

### Changed

- XvirusAI now uses ONNX model instead of ML.NET
- Updated `ImageSharp` to version 3.1.12

## [5.0]

### Added

- New settings: `EnableSignatures`, `HeuristicsLevel`, `AILevel`, `MaxHeuristicsPeScanLength`, `MaxHeuristicsOthersScanLength`, `MaxAIScanLength`, `CheckSDKUpdates`

### Changed

- Updated to .NET 8
- XvirusAI is now out of beta
- Improved performance of heuristics engine

## [4.2.3]

### Fixed

- Windows scan performance regression
- `ScanFolder` command not working in CLI
- `ScanFolderString` JSON not formatted correctly
- Update check always returning that there was an update

## [4.2.2]

### Added

- `ScanResult` now returns the file path
- New `ScanFolder()` and `ScanFolderString()` functions

### Changed

- Optimized scanning speed of PDF files

## [4.2.1]

### Changed

- Optimized scanning speed of large files
- Optimized scanning speed on Linux

## [4.2]

### Added

- `Logging()` function to enable/disable logging
- `BaseFolder()` function to set a custom base folder
- New setting `DatabaseFolder` to set the database folder path

### Changed

- Reduced minimum glibc version to 2.17 on Linux

### Fixed

- C++ binding now returns `Success=false` correctly when failing to scan a file

## [4.1]

### Added

- C++ bindings now also support Linux

### Changed

- Upgraded from .NET 5 to .NET 7
- Changed how exceptions are handled in C++ bindings

## [4.0]

### Added

- Linux support (CLI and C# bindings)
- XvirusAI scan engine (BETA)
- `checkUpdate()` function can now check for SDK updates
- New settings: `EnableAIScan`, `MaxScanLength`, `DatabaseVersion`

### Changed

- Completely redone in .NET 5
- Scan speed is up to 2× faster
- Removed file size limit for scanned files by default

### Fixed

- Memory usage spike when scanning large files
