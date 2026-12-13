# NativeSDK

Xvirus Native SDK 5.3.0

## Table of Contents

- [NativeSDK](#nativesdk)
  - [Table of Contents](#table-of-contents)
  - [Minimum Requirements](#minimum-requirements)
  - [Get Started](#get-started)
  - [Available Functions](#available-functions)
  - [Structs](#structs)
  - [Settings](#settings)
    - [Engine Settings](#engine-settings)
    - [Scan Levels](#scan-levels)
    - [File Size Limits](#file-size-limits)
    - [Archive Scanning](#archive-scanning)
    - [Update Settings](#update-settings)
  - [Exceptions](#exceptions)

## Minimum Requirements

To use Xvirus Native SDK you need:

- .NET 8 Runtime (AOT, self-contained) — no external .NET install required in the final binary

The following Operating Systems are supported:

- Windows:
  - Windows 10 1607
  - Windows 11 22H2
  - Windows Server 2012
  - Windows Server Core 2012
- Linux (glibc 2.35):
  - Alpine Linux 3.19
  - Azure Linux 3.0
  - CentOS Stream 9
  - Debian 12
  - Fedora 41
  - openSUSE Leap 15.6
  - Red Hat Enterprise Linux 8
  - SUSE Enterprise Linux 15.6
  - Ubuntu 22.04

## Get Started

The NativeSDK is compiled as an AOT native shared library (`XvirusSDK.dll` on Windows, `XvirusSDK.so` on Linux). It can be loaded from any language that supports C-compatible FFI (C, C++, Python, Rust, etc.).

Place the `Database` folder and `settings.json` next to the library before calling any function.

**C++ example:**

```cpp
#include <windows.h>
#include <iostream>

typedef struct { bool Sucess; const wchar_t* Result; const wchar_t* Error; int ErrorId; } ActionResult;
typedef struct { bool Sucess; const wchar_t* Error; int ErrorId; bool IsMalware; const wchar_t* Name; double MalwareScore; const wchar_t* Path; } ScanResult;

typedef ActionResult (*LoadFn)(bool);
typedef ScanResult   (*ScanFn)(const wchar_t*, const wchar_t*);

int main() {
    HMODULE lib = LoadLibraryW(L"XvirusSDK.dll");
    LoadFn load = (LoadFn)GetProcAddress(lib, "load");
    ScanFn scan = (ScanFn)GetProcAddress(lib, "scan");

    load(false);
    ScanResult r = scan(L"C:\\path\\to\\file.exe", NULL); // NULL scanId: registered under the path
    if (r.Sucess)
        std::wcout << (r.IsMalware ? L"Malware: " : L"Safe: ") << r.Name << std::endl;
    else
        std::wcout << L"Error " << r.ErrorId << L": " << r.Error << std::endl; // ErrorId: see "Errors"

    FreeLibrary(lib);
}
```

## Available Functions

All functions use C-compatible calling conventions. Strings are passed and returned as UTF-16 (`wchar_t*` / `IntPtr` to Unicode).

| Entry point          | Parameters               | Returns        | Description                                                                           |
| -------------------- | ------------------------ | -------------- | ------------------------------------------------------------------------------------- |
| `load`               | `bool force`             | `ActionResult` | Loads the scan engine. If `force`=true reloads even if already loaded.                |
| `unload`             | —                        | `ActionResult` | Unloads the scan engine from memory.                                                  |
| `scan`               | `wchar_t* filePath`, `wchar_t* scanId`   | `ScanResult`   | Scans a single file. Returns a `ScanResult` struct.                                   |
| `scanAsString`       | `wchar_t* filePath`, `wchar_t* scanId`   | `ActionResult` | Scans a single file. Returns result as a JSON string in `ActionResult`.               |
| `scanFolder`         | `wchar_t* folderPath`, `wchar_t* scanId` | `ScanResult*`  | Scans all files in a folder. Returns a terminated array of `ScanResult` (see below).  |
| `scanFolderAsString` | `wchar_t* folderPath`, `wchar_t* scanId` | `ActionResult` | Scans all files in a folder. Returns results as a JSON string.                        |
| `cancelScan`         | `wchar_t* scanIdOrPath`  | `ActionResult` | Cancels every in-progress scan registered under the given scan id (or file/folder path when no id was given). Call from another thread. |
| `cancelAllScans`     | —                        | `ActionResult` | Cancels every scan currently in progress. Call from another thread.                   |
| `checkUpdates`       | `bool loadDBAfterUpdate` | `ActionResult` | Checks and downloads the latest databases and AI model.                               |
| `getSettings`        | —                        | `ActionResult` | Returns the current settings as a JSON string.                                        |
| `logging`            | `bool? enableLogging`    | `bool`         | Gets or sets logging state.                                                           |
| `baseFolder`         | `wchar_t* baseFolder`    | `wchar_t*`     | Gets or sets the base folder used to resolve relative paths.                          |
| `version`            | —                        | `wchar_t*`     | Returns the SDK version string.                                                       |

### Reading `scanFolder` results

`scanFolder` returns one `ScanResult` per file, followed by an all-zero terminator element (`Path == NULL`). It returns `NULL` if the folder scan fails. Every string in the array and the array itself are allocated with `LocalAlloc`, so free them with `LocalFree`:

```c
ScanResult *results = scanFolder(L"C:\\folder", NULL);
if (results) {
    for (ScanResult *r = results; r->Path != NULL; r++) {
        // r->Sucess ? use r->IsMalware / r->Name / r->MalwareScore : use r->Error / r->ErrorId
        LocalFree(r->Sucess ? r->Name : r->Error);
        LocalFree(r->Path);
    }
    LocalFree(results);
}
```

`checkUpdates` result string is one of:

- `"There is a new SDK version available!"`
- `"Database was updated!"`
- `"Database is up-to-date!"`

## Structs

### ActionResult

Used by most functions to return a success/failure result.

```c
typedef struct {
    bool     Sucess; // true on success
    wchar_t* Result;  // result string (on success)
    wchar_t* Error;   // error message (on failure)
    int      ErrorId; // error category (on failure), 0 on success; see Errors
} ActionResult;
```

### ScanResult

Used by `scan` and `scanFolder` to return scan details.

```c
typedef struct {
    bool     Sucess;       // true on success
    wchar_t* Error;        // error message (on failure)
    int      ErrorId;      // error category (on failure), 0 on success; see Errors
    bool     IsMalware;    // true if malware detected
    wchar_t* Name;         // detection name or status string
    double   MalwareScore; // 0–1 probability, -1 if there was an error
    wchar_t* Path;         // scanned file path
} ScanResult;
```

`Name` can be one of:

- `"Safe"` — no malware detected
- `"Malware"` — malware detected but family unknown
- _Malware family name_ — e.g. `"Trojan.Downloader"`
- `"AI.{score}"` — AI-only verdict, score from `0.00` to `100.00` (e.g. `"AI.99.99"`)

## Settings

Settings are located in the `settings.json` file next to the library. Available options:

### Engine Settings

- **EnableSignatures** - Enables signature-based scanning of files. Default: _true_
- **EnableHeuristics** - Enables heuristics scanning of files. Default: _true_
- **EnableAIScan** - Enables the XvirusAI ONNX PE scan engine. Default: _true_
- **EnableAIScriptScan** - Enables the LLM-based AI script scanner (`.bat`, `.cmd`, `.ps1`, `.py`, `.js`, `.vbs`). When disabled, update checks skip the `scriptmodel.gguf` model download. Default: _false_
- **EnableCloudScan** - Enables cloud reputation hash lookups after local engines. Lookups are fail-open: network errors do not block scanning. Default: _false_
- **OnlyScanExecutables** - When enabled, non-executable files are short-circuited as Safe before hash computation and database lookups. Archives are exempt when `EnableArchiveScan` is on. Default: _false_

### Scan Levels

- **HeuristicsLevel** - Heuristics aggressiveness level from 1 to 5, higher is more aggressive. Default: _4_
- **AILevel** - AI scan aggressiveness level from 1 to 100, higher is more aggressive. Default: _10_

### File Size Limits

- **MaxScanLength** - Maximum file size to be scanned in bytes. `null` = no limit. Default: _null_
- **MaxHeuristicsPeScanLength** - Maximum PE file size for heuristics scanning in bytes. `null` = no limit. Default: _20971520_ (20 MB)
- **MaxHeuristicsOthersScanLength** - Maximum non-PE file size for heuristics scanning in bytes. `null` = no limit. Default: _10485760_ (10 MB)
- **MaxAIScanLength** - Maximum file size for AI scanning in bytes. `null` = no limit. Default: _20971520_ (20 MB)
- **MaxAIScriptScanLength** - Maximum file size for AI script scanning (`.bat`, `.cmd`, `.ps1`, `.py`, `.js`, `.vbs`) in bytes. `null` = no limit. Default: _1048576_ (1 MB)

### Archive Scanning

When `EnableArchiveScan` is on, the engine extracts zip-based archives (`.zip`, `.jar`, `.war`, `.ear`, `.apk`, `.xpi`, `.nupkg`, `.whl`, `.egg`) to a temporary directory and recursively scans every entry. A malware hit on an inner entry is reported against the outer archive path so quarantine targets the archive. Archives that trip the depth/size/count guards are reported as `Suspicious.ArchiveBomb`. rar/7z support is pending a SharpCompress license check.

- **EnableArchiveScan** - Enables recursive scanning of archive contents. Default: _false_
- **MaxArchiveDepth** - Maximum number of nested archive layers to descend into. `null` = use default. Default: _3_
- **MaxArchiveTotalSize** - Maximum total extracted bytes across all entries before the archive is treated as a zip bomb. `null` = use default. Default: _104857600_ (100 MB)
- **MaxArchiveFileCount** - Maximum number of entries to extract before the archive is treated as a zip bomb. `null` = use default. Default: _1000_

### Update Settings

- **CheckSDKUpdates** - Enables checking for SDK updates. Default: _true_
- **DatabaseFolder** - Path to the database folder, accepts both relative and absolute paths. Default: _"Database"_
- **LastUpdateCheck** - UTC timestamp of the last update check. Set automatically by `checkUpdates`. `null` = never checked. Default: _null_
- **DatabaseVersion** - Key-value list of database file versions. Updated automatically by `checkUpdates`.

Example `settings.json`:

```json
{
  "EnableSignatures": true,
  "EnableHeuristics": true,
  "EnableAIScan": true,
  "EnableAIScriptScan": false,
  "EnableCloudScan": false,
  "OnlyScanExecutables": false,
  "HeuristicsLevel": 4,
  "AILevel": 10,
  "MaxScanLength": null,
  "MaxHeuristicsPeScanLength": 20971520,
  "MaxHeuristicsOthersScanLength": 10485760,
  "MaxAIScanLength": 20971520,
  "MaxAIScriptScanLength": 1048576,
  "EnableArchiveScan": false,
  "MaxArchiveDepth": 3,
  "MaxArchiveTotalSize": 104857600,
  "MaxArchiveFileCount": 1000,
  "CheckSDKUpdates": true,
  "DatabaseFolder": "Database",
  "LastUpdateCheck": null,
  "DatabaseVersion": {
    "AIModel": 0,
    "ScriptAIModel": 0,
    "MainDB": 0,
    "DailyDB": 0,
    "WhiteDB": 0,
    "DailywlDB": 0,
    "HeurDB": 0,
    "HeurDB2": 0,
    "MalvendorDB": 0
  }
}
```

## Exceptions

If a function fails, `Sucess` is `false`, `Error` holds the error message and `ErrorId` holds the error category. This applies to both `ActionResult` and `ScanResult`, including each element returned by `scanFolder`. Branch on `ErrorId` rather than on the message: messages may change between versions, `ErrorId` values do not. `ErrorId` is `0` (`None`) when `Sucess` is `true`.

`ErrorId` is a 32-bit `int`. Most values correspond to the .NET exception type that the C# and Node.js SDKs would throw:

| Value | Name                | Meaning                                                                                      | .NET exception                                             |
| ----- | ------------------- | -------------------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| `0`   | `None`              | No error.                                                                                    | —                                                          |
| `1`   | `Unknown`           | Any error that does not fit another category.                                                | Any other exception                                        |
| `2`   | `FileNotFound`      | The file does not exist, e.g. `scan` on a missing file or a missing database file on `load`. | `FileNotFoundException`                                    |
| `3`   | `DirectoryNotFound` | The folder does not exist.                                                                   | `DirectoryNotFoundException`                               |
| `4`   | `AccessDenied`      | Permission to read or write the file or folder was denied.                                   | `UnauthorizedAccessException`                              |
| `5`   | `IO`                | Any other I/O error, e.g. the file is locked by another process.                             | `IOException`                                              |
| `6`   | `FileTooBig`        | The file is larger than the `MaxScanLength` setting.                                         | —                                                          |
| `7`   | `Cancelled`         | The scan was cancelled with `cancelScan` or `cancelAllScans`.                                | `OperationCanceledException`                               |
| `8`   | `InvalidArgument`   | An argument was invalid or missing, e.g. a `NULL` file path.                                 | `ArgumentException`                                        |
| `9`   | `InvalidData`       | A file or server response could not be parsed, e.g. a malformed `settings.json`.             | `JsonException`, `FormatException`, `InvalidDataException` |
| `10`  | `Network`           | A network request failed, e.g. in `checkUpdates`.                                            | `HttpRequestException`, `SocketException`                  |
| `11`  | `Timeout`           | The operation timed out, e.g. an update download.                                            | `TimeoutException`                                         |
| `12`  | `OutOfMemory`       | Not enough memory.                                                                           | `OutOfMemoryException`                                     |
| `13`  | `NotSupported`      | The operation is not supported on this platform.                                             | `NotSupportedException`                                    |
| `14`  | `NoScanInProgress`  | `cancelScan` or `cancelAllScans` found no scan in progress to cancel.                        | —                                                          |

New values may be added in later versions, so treat any value you do not recognise as `Unknown`.

```c
typedef enum {
    ErrorId_None              = 0,
    ErrorId_Unknown           = 1,
    ErrorId_FileNotFound      = 2,
    ErrorId_DirectoryNotFound = 3,
    ErrorId_AccessDenied      = 4,
    ErrorId_IO                = 5,
    ErrorId_FileTooBig        = 6,
    ErrorId_Cancelled         = 7,
    ErrorId_InvalidArgument   = 8,
    ErrorId_InvalidData       = 9,
    ErrorId_Network           = 10,
    ErrorId_Timeout           = 11,
    ErrorId_OutOfMemory       = 12,
    ErrorId_NotSupported      = 13,
    ErrorId_NoScanInProgress  = 14
} ErrorId;
```

All exceptions are also logged in the `errorlog.txt` file next to the library.
