"""Generate the CycloneDX 1.6 SBOM (sbom.cdx.json) and CBOM (cbom.cdx.json) for the Xvirus SDK/CLI.

Scope: BaseLibrary, CSharpSDK, NativeSDK, NodeSDK and XvirusCLI.

Inputs:
  * <project>/obj/project.assets.json of each project in scope (run a restore first), giving the
    resolved NuGet graph and package SHA-512 hashes;
  * the nuspec files in the NuGet global packages folder, giving licenses, authors and source commits.
The SDK version is read from BaseLibrary/BaseLibrary.csproj. The CBOM crypto inventory is maintained by
hand below: review it whenever BaseLibrary changes how it hashes, verifies signatures or uses the network.

Usage (from anywhere):
    dotnet restore NativeSDK/NativeSDK.csproj   # also restores BaseLibrary
    dotnet restore NodeSDK/NodeSDK.csproj
    dotnet restore XvirusCLI/XvirusCLI.csproj   # also restores CSharpSDK
    python scripts/generate-bom.py [repo-root]

Both files are written to the repository root, replacing the previous ones.
"""
import base64, json, os, re, sys, uuid, datetime
import xml.etree.ElementTree as ET

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
NUGET = os.environ.get("NUGET_PACKAGES") or os.path.join(os.path.expanduser("~"), ".nuget", "packages")
_ver = re.search(r"<Version>([^<]+)</Version>", open(os.path.join(ROOT, "BaseLibrary", "BaseLibrary.csproj"), encoding="utf-8-sig").read())
VERSION = re.sub(r"\.0$", "", _ver.group(1).strip()) if _ver.group(1).count(".") == 3 else _ver.group(1).strip()
NOW = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
REPO = "https://github.com/danisss9/XesckSDK"

PROJECTS = {  # project dir -> first-party bom-ref
    "BaseLibrary": "xvirus:BaseLibrary",
    "CSharpSDK": "xvirus:CSharpSDK",
    "NativeSDK": "xvirus:NativeSDK",
    "NodeSDK": "xvirus:NodeSDK",
    "XvirusCLI": "xvirus:XvirusCLI",
}
PROJECT_NAME_TO_REF = {"BaseLibrary": "xvirus:BaseLibrary", "XvirusSDK": "xvirus:CSharpSDK"}

# ---------------------------------------------------------------- restore graph
packages = {}      # "Id/Ver" -> {sha512, deps:set}
project_direct = {}  # project ref -> set of "Id/Ver" or project refs
for proj, ref in PROJECTS.items():
    assets_path = os.path.join(ROOT, proj, "obj", "project.assets.json")
    if not os.path.exists(assets_path):
        sys.exit(f"Missing {assets_path}: run 'dotnet restore' for {proj} first.")
    a = json.load(open(assets_path, encoding="utf-8-sig"))
    target = a["targets"]["net8.0"]
    name_to_key = {}
    for key, lib in a["libraries"].items():
        if lib["type"] == "package":
            packages.setdefault(key, {"sha512": lib["sha512"], "deps": set()})
        name_to_key[key.split("/")[0]] = key
    for key, t in target.items():
        if t.get("type") == "package":
            for dn, dv in (t.get("dependencies") or {}).items():
                packages[key]["deps"].add(name_to_key[dn])
    direct = set()
    for dn in (a["project"]["frameworks"]["net8.0"].get("dependencies") or {}):
        direct.add(name_to_key[dn])
    for pr in (a["project"]["frameworks"]["net8.0"].get("projectReferences") or {}):
        pass
    # project references
    for key, t in target.items():
        if t.get("type") == "project":
            direct.add(PROJECT_NAME_TO_REF[key.split("/")[0]])
    project_direct[ref] = direct

BUILD_ONLY_ROOTS = {"Microsoft.DotNet.ILCompiler", "Microsoft.NET.ILLink.Tasks", "Microsoft.JavaScript.NodeApi.Generator"}

def reachable(roots):
    seen, stack = set(), list(roots)
    while stack:
        k = stack.pop()
        if k in seen or k not in packages:
            continue
        seen.add(k)
        stack.extend(packages[k]["deps"])
    return seen

runtime_roots = [k for refset in project_direct.values() for k in refset
                 if k in packages and k.split("/")[0] not in BUILD_ONLY_ROOTS]
runtime_pkgs = reachable(runtime_roots)

def find_pkg(pid):
    key = next((k for k in packages if k.split("/")[0].lower() == pid.lower()), None)
    if key is None:
        sys.exit(f"Package {pid} not found in the restore graph.")
    return key

# The .NET runtime pack follows the same patch as the ILLink/ILCompiler packs the SDK auto-references.
DOTNET_RT = find_pkg("Microsoft.NET.ILLink.Tasks").split("/")[1]

# ---------------------------------------------------------------- nuspec metadata
def text(el):
    return el.text.strip() if el is not None and el.text else None

def nuspec_meta(pid, ver):
    d = os.path.join(NUGET, pid.lower(), ver.lower())
    spec = next((os.path.join(d, f) for f in os.listdir(d) if f.endswith(".nuspec")), None)
    root = ET.parse(spec).getroot()
    ns = {"n": root.tag.split("}")[0].strip("{")}
    md = root.find("n:metadata", ns)
    get = lambda tag: md.find(f"n:{tag}", ns)
    lic_el = get("license")
    lic = None
    if lic_el is not None and lic_el.get("type") == "expression":
        lic = {"expression": text(lic_el)}
    elif lic_el is not None and lic_el.get("type") == "file":
        first = next(l.strip() for l in open(os.path.join(d, text(lic_el)), encoding="utf-8-sig") if l.strip())
        lic = {"id": "MIT"} if first.upper().startswith("MIT") else {"name": first, "url": (m := text(get("projectUrl")) or "").rstrip("/") + "/blob/main/LICENSE" if "github.com" in (text(get("projectUrl")) or "") else None}
        if lic.get("url") is None: lic.pop("url", None)
    else:
        url = text(get("licenseUrl")) or ""
        if re.search(r"dotnet/(corefx|runtime)|LICENSE\.TXT|licenses\.nuget\.org/MIT", url, re.I):
            lic = {"id": "MIT"}
        elif url:
            lic = {"name": "See license URL", "url": url}
    repo = get("repository")
    desc = (text(get("description")) or "").replace("\r", "").split("\n")[0].strip()
    if len(desc) > 240:
        desc = desc[:237].rsplit(" ", 1)[0] + "..."
    return {
        "authors": text(get("authors")),
        "license": lic,
        "projectUrl": text(get("projectUrl")),
        "repoUrl": repo.get("url") if repo is not None else None,
        "repoCommit": repo.get("commit") if repo is not None else None,
        "description": desc,
    }

def pkg_ref(key):
    pid, ver = key.split("/")
    return f"pkg:nuget/{pid}@{ver}"

def lic_list(lic):
    if not lic:
        return None
    if "expression" in lic:
        return [{"expression": lic["expression"]}]
    inner = {k: v for k, v in lic.items()}
    return [{"license": inner}]

def b64_to_hex(s):
    return base64.b64decode(s).hex()

# ---------------------------------------------------------------- SBOM
PRODUCT_REF = "xvirus:XvirusSDK-bundle"
XV_SUPPLIER = {"name": "Xvirus", "url": ["https://xvirus.net"]}
MIT = [{"license": {"id": "MIT"}}]

def prop(name, value):
    return {"name": name, "value": value}

first_party = [
    {
        "type": "library", "bom-ref": "xvirus:BaseLibrary", "supplier": XV_SUPPLIER,
        "name": "BaseLibrary", "version": VERSION, "licenses": MIT,
        "description": "Core .NET 8 scan engine shared by all SDK bindings: signature/heuristic DBs, AI (ONNX) and AI script (LLM) engines, updater, settings, firewall rules.",
        "properties": [prop("xvirus:project", "BaseLibrary/BaseLibrary.csproj"), prop("xvirus:targetFramework", "net8.0")],
    },
    {
        "type": "library", "bom-ref": "xvirus:CSharpSDK", "supplier": XV_SUPPLIER,
        "name": "XvirusSDK", "version": VERSION, "purl": f"pkg:nuget/XvirusSDK@{VERSION}", "licenses": MIT,
        "description": "C# SDK (managed, framework-dependent). Distributed as NuGet package and CSharpSDK.zip.",
        "properties": [prop("xvirus:project", "CSharpSDK/CSharpSDK.csproj"), prop("xvirus:artifact", "XvirusSDK.dll"),
                       prop("xvirus:distribution", f"XvirusSDK.{VERSION}.nupkg; CSharpSDK.zip"), prop("xvirus:selfContained", "false")],
    },
    {
        "type": "library", "bom-ref": "xvirus:NativeSDK", "supplier": XV_SUPPLIER,
        "name": "XvirusSDK-Native", "version": VERSION, "licenses": MIT,
        "description": "Native AOT shared library with C-compatible exports (XvirusSDK.dll / XvirusSDK.so).",
        "properties": [prop("xvirus:project", "NativeSDK/NativeSDK.csproj"), prop("xvirus:artifact", "XvirusSDK.dll; XvirusSDK.so"),
                       prop("xvirus:runtimeIdentifiers", "win-x64; linux-x64 (glibc>=2.23); linux-musl-x64 (musl>=1.2.2)"),
                       prop("xvirus:publishAot", "true"),
                       prop("xvirus:distribution", "NativeSDK-Windows.zip; NativeSDK-Linux-glibc.zip; NativeSDK-Linux-musl.zip")],
    },
    {
        "type": "library", "bom-ref": "xvirus:NodeSDK", "supplier": XV_SUPPLIER,
        "name": "XvirusNodeSDK", "version": VERSION, "licenses": MIT,
        "description": "Node.js native addon (Native AOT .node module + ESM/CJS loader and .d.ts) built with node-api-dotnet.",
        "properties": [prop("xvirus:project", "NodeSDK/NodeSDK.csproj"), prop("xvirus:artifact", "XvirusNodeSDK.node; XvirusNodeSDK.mjs; XvirusNodeSDK.cjs; XvirusNodeSDK.d.ts"),
                       prop("xvirus:runtimeIdentifiers", "win-x64; linux-x64 (glibc>=2.23); linux-musl-x64 (musl>=1.2.2)"),
                       prop("xvirus:publishAot", "true"),
                       prop("xvirus:distribution", "NodeSDK-Windows.zip; NodeSDK-Linux-glibc.zip; NodeSDK-Linux-musl.zip")],
    },
    {
        "type": "application", "bom-ref": "xvirus:XvirusCLI", "supplier": XV_SUPPLIER,
        "name": "XvirusCLI", "version": VERSION, "licenses": MIT,
        "description": "Command-line scanner (self-contained .NET 8 application) built on the C# SDK.",
        "properties": [prop("xvirus:project", "XvirusCLI/XvirusCLI.csproj"), prop("xvirus:artifact", "XvirusCLI.exe; XvirusCLI"),
                       prop("xvirus:runtimeIdentifiers", "win-x64; linux-x64 (glibc>=2.23); linux-musl-x64 (musl>=1.2.2)"),
                       prop("xvirus:selfContained", "true"),
                       prop("xvirus:distribution", "XvirusCLI-Windows.zip; XvirusCLI-Linux-glibc.zip; XvirusCLI-Linux-musl.zip")],
    },
]

third_party = []
for key in sorted(packages, key=str.lower):
    pid, ver = key.split("/")
    m = nuspec_meta(pid, ver)
    runtime = key in runtime_pkgs
    c = {
        "type": "library", "bom-ref": pkg_ref(key),
        "name": pid, "version": ver, "purl": pkg_ref(key),
        "scope": "required" if runtime else "excluded",
        "hashes": [{"alg": "SHA-512", "content": b64_to_hex(packages[key]["sha512"])}],
    }
    if m["authors"]:
        c["authors"] = [{"name": a.strip()} for a in m["authors"].split(",")]
    if m["description"]:
        c["description"] = m["description"]
    if m["license"]:
        c["licenses"] = lic_list(m["license"])
    ext = [{"type": "distribution", "url": f"https://www.nuget.org/packages/{pid}/{ver}"}]
    if m["projectUrl"]:
        ext.append({"type": "website", "url": m["projectUrl"]})
    if m["repoUrl"]:
        ext.append({"type": "vcs", "url": m["repoUrl"]})
    c["externalReferences"] = ext
    props = [prop("xvirus:hashSubject", "nupkg (SHA-512 from NuGet restore)")]
    if m["repoCommit"]:
        props.append(prop("xvirus:sourceCommit", m["repoCommit"]))
    if not runtime:
        props.append(prop("xvirus:usage", "build-time only (compiler / trimmer / source generator); not redistributed"))
    c["properties"] = props
    third_party.append(c)

# Native payloads shipped inside NuGet packages
ORT_KEY, LLB_KEY = find_pkg("Microsoft.ML.OnnxRuntime"), find_pkg("LLamaSharp.Backend.Cpu")
ORT_VER = ORT_KEY.split("/")[1]
ORT_COMMIT = nuspec_meta(*ORT_KEY.split("/"))["repoCommit"]
_llama_spec = open(os.path.join(NUGET, "llamasharp", find_pkg("LLamaSharp").split("/")[1], "llamasharp.nuspec"), encoding="utf-8").read()
_llama_commit = re.search(r"llama\.cpp version to ([0-9a-f]{40})", _llama_spec)
if _llama_commit is None:
    sys.exit("Could not find the llama.cpp commit in the LLamaSharp nuspec release notes; update the regex.")
LLAMA_COMMIT = _llama_commit.group(1)
native = [
    {
        "type": "library", "bom-ref": f"native:onnxruntime@{ORT_VER}", "name": "onnxruntime", "version": ORT_VER,
        "authors": [{"name": "Microsoft"}], "licenses": MIT, "scope": "required",
        "purl": f"pkg:github/microsoft/onnxruntime@v{ORT_VER}",
        "cpe": f"cpe:2.3:a:microsoft:onnx_runtime:{ORT_VER}:*:*:*:*:*:*:*",
        "description": "ONNX Runtime native inference engine (CPU), redistributed from the Microsoft.ML.OnnxRuntime package. Runs the PE-classifier model.",
        "externalReferences": [{"type": "vcs", "url": "https://github.com/microsoft/onnxruntime"}],
        "properties": [prop("xvirus:files", "onnxruntime.dll, onnxruntime_providers_shared.dll (win-x64); libonnxruntime.so, libonnxruntime_providers_shared.so (linux-x64)"),
                       *([prop("xvirus:sourceCommit", ORT_COMMIT)] if ORT_COMMIT else []),
                       prop("xvirus:redistributedBy", pkg_ref(ORT_KEY))],
    },
    {
        "type": "library", "bom-ref": f"native:llama.cpp@{LLAMA_COMMIT[:12]}", "name": "llama.cpp", "version": LLAMA_COMMIT,
        "authors": [{"name": "The llama.cpp Authors"}], "licenses": MIT, "scope": "required",
        "purl": f"pkg:github/ggml-org/llama.cpp@{LLAMA_COMMIT}",
        "description": "llama.cpp / ggml CPU backend (noavx, avx, avx2, avx512 variants) redistributed in LLamaSharp.Backend.Cpu. Runs the script-classifier LLM.",
        "externalReferences": [{"type": "vcs", "url": "https://github.com/ggml-org/llama.cpp"}],
        "properties": [prop("xvirus:files", "llama, ggml, ggml-base, ggml-cpu, mtmd (.dll / .so) per CPU variant"),
                       prop("xvirus:redistributedBy", pkg_ref(LLB_KEY))],
    },
]

platform = [
    {
        "type": "framework", "bom-ref": f"platform:dotnet-runtime@{DOTNET_RT}", "name": "Microsoft.NETCore.App (.NET Runtime)",
        "version": DOTNET_RT, "authors": [{"name": "Microsoft"}, {"name": ".NET Foundation"}], "licenses": MIT, "scope": "required",
        "cpe": f"cpe:2.3:a:microsoft:.net:{DOTNET_RT}:*:*:*:*:*:*:*",
        "description": ".NET 8 runtime. Compiled into the Native AOT SDKs, bundled with the self-contained CLI, host-provided for the C# SDK.",
        "externalReferences": [{"type": "website", "url": "https://dotnet.microsoft.com/download/dotnet/8.0"},
                               {"type": "vcs", "url": "https://github.com/dotnet/runtime"}],
        "properties": [prop("xvirus:patchVersion", "latest 8.0.x patch known to the .NET SDK at publish time (CI: DOTNET_VERSION=8.0.x)"),
                       prop("xvirus:linkage", "NativeSDK/NodeSDK: statically compiled (Native AOT); XvirusCLI: bundled (self-contained); CSharpSDK: provided by host app")],
    },
    {
        "type": "library", "bom-ref": "platform:openssl", "name": "OpenSSL (libssl / libcrypto)", "scope": "required",
        "licenses": [{"expression": "Apache-2.0 OR OpenSSL"}],
        "description": "System OpenSSL used by .NET on Linux for hashing, X.509/PKCS#7 parsing and TLS. Not bundled; resolved from the host OS at runtime.",
        "externalReferences": [{"type": "website", "url": "https://www.openssl.org"}],
        "properties": [prop("xvirus:provisioning", "host operating system (not redistributed)"), prop("xvirus:platform", "linux-x64, linux-musl-x64"),
                       prop("xvirus:supportedVersions", "1.1.x or 3.x (as supported by .NET 8)")],
    },
    {
        "type": "library", "bom-ref": "platform:windows-wintrust", "name": "Windows WinTrust / CryptoAPI (wintrust.dll, crypt32.dll)", "scope": "required",
        "authors": [{"name": "Microsoft"}],
        "description": "Windows Authenticode and security-catalog verification, P/Invoked directly by BaseLibrary (SignatureVerifier). Not bundled.",
        "properties": [prop("xvirus:provisioning", "host operating system (not redistributed)"), prop("xvirus:platform", "win-x64")],
    },
]

data_components = [
    {
        "type": "machine-learning-model", "bom-ref": "data:xvirus-ai-model", "supplier": XV_SUPPLIER,
        "name": "XvirusAI PE classifier (model.ai)", "scope": "optional",
        "description": "First-party ONNX image-classification model for PE files (trained with AITrainer). Downloaded by the updater into the database folder; used when EnableAIScan is on.",
        "properties": [prop("xvirus:format", "ONNX"), prop("xvirus:file", "Database/model.ai"),
                       prop("xvirus:delivery", "runtime download from cloud.xvirus.net (versioned by updateinfo)")],
    },
    {
        "type": "machine-learning-model", "bom-ref": "data:xvirus-script-model", "name": "Script classifier LLM (scriptmodel.gguf)", "scope": "optional",
        "description": "Qwen Coder 1.5B model in GGUF format, run on CPU with llama.cpp to classify .bat/.cmd/.ps1/.py/.js/.vbs scripts. Downloaded only when EnableAIScriptScan is on (default off).",
        "properties": [prop("xvirus:format", "GGUF"), prop("xvirus:file", "Database/scriptmodel.gguf"), prop("xvirus:upstreamModel", "Qwen Coder 1.5B (Alibaba Cloud Qwen team)"),
                       prop("xvirus:delivery", "runtime download from cloud.xvirus.net (versioned by updateinfo)")],
    },
    {
        "type": "data", "bom-ref": "data:xvirus-databases", "supplier": XV_SUPPLIER, "name": "Xvirus detection databases", "scope": "required",
        "description": "Signature, whitelist, heuristic and malicious-vendor databases. Downloaded and refreshed by the updater.",
        "properties": [prop("xvirus:files", "viruslist.db, dailylist.db, whitelist.db, dailywl.db, heurlist.db, heurlist2.db, malvendor.db"),
                       prop("xvirus:delivery", "runtime download from cloud.xvirus.net (versioned by updateinfo)")],
    },
]

services = [
    {
        "bom-ref": "service:xvirus-cloud-updateinfo", "provider": XV_SUPPLIER, "name": "Xvirus update info",
        "endpoints": ["https://cloud.xvirus.net/api/updateinfo"], "authenticated": False, "x-trust-boundary": True,
        "description": "Returns current database/model versions and their download URLs. Called by checkUpdate / CLI update.",
        "data": [{"flow": "outbound", "classification": "app code"}, {"flow": "inbound", "classification": "version manifest, database and model files"}],
    },
    {
        "bom-ref": "service:xvirus-cloud-reputation", "provider": XV_SUPPLIER, "name": "Xvirus cloud reputation",
        "endpoints": ["https://cloud.xvirus.net/api/reputation"], "authenticated": False, "x-trust-boundary": True,
        "description": "MD5 hash reputation lookup, used only when EnableCloudScan is on. Fail-open with a 4 s timeout.",
        "data": [{"flow": "outbound", "classification": "file MD5 hash"}, {"flow": "inbound", "classification": "malware verdict"}],
    },
]

metadata_component = {
    "type": "application", "bom-ref": PRODUCT_REF, "supplier": XV_SUPPLIER, "name": "Xvirus SDK and CLI", "version": VERSION,
    "licenses": MIT,
    "description": "Xvirus anti-malware SDK (C#, Native, Node.js bindings) and command-line scanner.",
    "externalReferences": [{"type": "vcs", "url": REPO}, {"type": "website", "url": "https://xvirus.net"}],
}

def metadata(kind_note, lifecycle):
    return {
        "timestamp": NOW,
        "lifecycles": [{"phase": p} for p in lifecycle],
        "tools": {"components": [{"type": "application", "name": "scripts/generate-bom.py", "supplier": XV_SUPPLIER,
                                  "description": "Generated from the NuGet restore graph (project.assets.json), nuspec metadata and source review."}]},
        "component": metadata_component,
        "supplier": XV_SUPPLIER,
        "properties": [prop("xvirus:scope", "BaseLibrary, CSharpSDK, NativeSDK, NodeSDK, XvirusCLI (examples, service, UI, installer, cloud and website excluded)"),
                       prop("xvirus:note", kind_note)],
    }

deps = {}
def dep(ref, *on):
    deps.setdefault(ref, set()).update(on)

dep(PRODUCT_REF, *PROJECTS.values())
for ref, direct in project_direct.items():
    dep(ref, *[pkg_ref(k) if k in packages else k for k in direct])
for key, p in packages.items():
    dep(pkg_ref(key), *[pkg_ref(d) for d in p["deps"]])
dep(pkg_ref(ORT_KEY), native[0]["bom-ref"])
dep(pkg_ref(LLB_KEY), native[1]["bom-ref"])
dep("xvirus:BaseLibrary", platform[0]["bom-ref"], "platform:openssl", "platform:windows-wintrust",
    *[d["bom-ref"] for d in data_components], *[s["bom-ref"] for s in services])
for c in native + platform + data_components:
    dep(c["bom-ref"])
for s in services:
    dep(s["bom-ref"])

def deps_list(d):
    return [{"ref": r, "dependsOn": sorted(v)} for r, v in sorted(d.items())]

sbom = {
    "$schema": "http://cyclonedx.org/schema/bom-1.6.schema.json",
    "bomFormat": "CycloneDX", "specVersion": "1.6",
    "serialNumber": f"urn:uuid:{uuid.uuid4()}", "version": 1,
    "metadata": metadata("Software bill of materials. NuGet hashes are SHA-512 of the restored .nupkg files.", ["build"]),
    "components": first_party + third_party + native + platform + data_components,
    "services": services,
    "dependencies": deps_list(deps),
}

# ---------------------------------------------------------------- CBOM
def algo(ref, name, oid, primitive, funcs, *, param=None, mode=None, padding=None, curve=None,
         classical=None, quantum=0, desc=None, props=()):
    ap = {"primitive": primitive, "executionEnvironment": "software-plain-ram", "implementationPlatform": "x86_64",
          "certificationLevel": ["none"], "cryptoFunctions": funcs, "nistQuantumSecurityLevel": quantum}
    if param: ap["parameterSetIdentifier"] = param
    if mode: ap["mode"] = mode
    if padding: ap["padding"] = padding
    if curve: ap["curve"] = curve
    if classical is not None: ap["classicalSecurityLevel"] = classical
    cp = {"assetType": "algorithm", "algorithmProperties": ap}
    if oid: cp["oid"] = oid
    c = {"type": "cryptographic-asset", "bom-ref": ref, "name": name, "cryptoProperties": cp}
    if desc: c["description"] = desc
    if props: c["properties"] = [prop(k, v) for k, v in props]
    return c

U, SRC, RISK, PROV = "xvirus:usage", "xvirus:source", "xvirus:securityNote", "xvirus:providedBy"

crypto_assets = [
    algo("crypto:algorithm:md5", "MD5", "1.2.840.113549.2.5", "hash", ["digest"], param="128", classical=0,
         desc="File fingerprint for signature/whitelist lookups and cloud reputation queries.",
         props=[(U, "Identifier only: every scanned file is hashed and looked up in whitelist.db/dailywl.db (safe) and viruslist.db/dailylist.db (malware); the hash is also sent to the cloud reputation API."),
                (SRC, "BaseLibrary/Modules/Scanner.cs:167 (System.Security.Cryptography.MD5); BaseLibrary/Modules/CloudReputation.cs:26"),
                (PROV, ".NET System.Security.Cryptography -> Windows CNG (bcrypt.dll) / OpenSSL libcrypto (Linux)")]),
    algo("crypto:algorithm:sha-1", "SHA-1", "1.3.14.3.2.26", "hash", ["digest"], param="160", classical=0,
         desc="Deterministic Windows Firewall rule names (Xvirus_Block_<first 64 bits of SHA-1>).",
         props=[(U, "Non-security naming: SHA-1 of the lower-cased block target (UTF-16LE), truncated to 8 bytes."),
                (SRC, "BaseLibrary/Modules/Firewall.cs:30 (SHA1.HashData)"),
                (PROV, ".NET System.Security.Cryptography -> Windows CNG (bcrypt.dll)"),
                (RISK, "No security impact; collision-broken algorithm used only as a stable identifier.")]),
    algo("crypto:algorithm:sha-256", "SHA-256", "2.16.840.1.101.3.4.2.1", "hash", ["digest"], param="256", classical=128, quantum=2,
         desc="Security-catalog member hash and Authenticode digest verification on Windows.",
         props=[(U, "CryptCATAdminAcquireContext2(\"SHA256\") + CryptCATAdminCalcHashFromFileHandle2 to find Windows catalog signatures; Authenticode digests verified by WinVerifyTrust; TLS handshake/PRF."),
                (SRC, "BaseLibrary/Modules/SignatureVerifier.cs:64-83"),
                (PROV, "Windows WinTrust/CryptoAPI (wintrust.dll); TLS: SChannel / OpenSSL")]),
    algo("crypto:algorithm:sha-384", "SHA-384", "2.16.840.1.101.3.4.2.2", "hash", ["digest"], param="384", classical=192, quantum=4,
         desc="Hash used by the TLS_AES_256_GCM_SHA384 cipher suite and some certificate signatures.",
         props=[(U, "Negotiated by the OS TLS stack for HTTPS to cloud.xvirus.net."), (PROV, "Windows SChannel / OpenSSL libssl")]),
    algo("crypto:algorithm:rsa-pkcs1v15-sha256", "sha256WithRSAEncryption", "1.2.840.113549.1.1.11", "signature", ["verify"],
         padding="pkcs1v15", param="2048", classical=112,
         desc="Verification of Authenticode signatures on scanned files and of TLS server certificate chains.",
         props=[(U, "Selected by the signer of the scanned file or by the TLS server, not by the SDK. Key size follows the certificate (typically 2048-4096 bits)."),
                (SRC, "BaseLibrary/Modules/SignatureVerifier.cs:155 (WinVerifyTrust, WINTRUST_ACTION_GENERIC_VERIFY_V2)"),
                (PROV, "Windows WinTrust/CryptoAPI (Authenticode); Windows SChannel / OpenSSL (TLS)"),
                (RISK, "Not quantum-safe.")]),
    algo("crypto:algorithm:rsa-pss", "RSASSA-PSS", "1.2.840.113549.1.1.10", "signature", ["verify"], param="2048", classical=112,
         desc="TLS 1.3 CertificateVerify signatures from an RSA server key.",
         props=[(U, "Negotiated by the OS TLS stack for HTTPS to cloud.xvirus.net."), (PROV, "Windows SChannel / OpenSSL libssl"), (RISK, "Not quantum-safe.")]),
    algo("crypto:algorithm:ecdsa-p256-sha256", "ecdsa-with-SHA256", "1.2.840.10045.4.3.2", "signature", ["verify"], curve="secp256r1", param="256", classical=128,
         desc="ECDSA verification for Authenticode signatures and TLS certificates that use EC keys.",
         props=[(U, "Selected by the signer of the scanned file or by the TLS server, not by the SDK."),
                (PROV, "Windows WinTrust/CryptoAPI; Windows SChannel / OpenSSL"), (RISK, "Not quantum-safe.")]),
    algo("crypto:algorithm:x25519", "X25519", "1.3.101.110", "key-agree", ["keygen", "keyderive"], curve="x25519", param="256", classical=128,
         desc="Ephemeral ECDH key exchange in TLS 1.2 (ECDHE) and TLS 1.3.",
         props=[(U, "Negotiated by the OS TLS stack for HTTPS to cloud.xvirus.net."), (PROV, "Windows SChannel / OpenSSL libssl"), (RISK, "Not quantum-safe (no hybrid ML-KEM group configured).")]),
    algo("crypto:algorithm:ecdh-p256", "ECDH secp256r1", "1.2.840.10045.3.1.7", "key-agree", ["keygen", "keyderive"], curve="secp256r1", param="256", classical=128,
         desc="Ephemeral ECDH key exchange in TLS when X25519 is not negotiated.",
         props=[(U, "Negotiated by the OS TLS stack for HTTPS to cloud.xvirus.net."), (PROV, "Windows SChannel / OpenSSL libssl"), (RISK, "Not quantum-safe.")]),
    algo("crypto:algorithm:aes-128-gcm", "AES-128-GCM", "2.16.840.1.101.3.4.1.6", "ae", ["encrypt", "decrypt"], mode="gcm", param="128", classical=128, quantum=1,
         desc="TLS record protection.", props=[(U, "Negotiated by the OS TLS stack for HTTPS to cloud.xvirus.net."), (PROV, "Windows SChannel / OpenSSL libssl")]),
    algo("crypto:algorithm:aes-256-gcm", "AES-256-GCM", "2.16.840.1.101.3.4.1.46", "ae", ["encrypt", "decrypt"], mode="gcm", param="256", classical=256, quantum=5,
         desc="TLS record protection.", props=[(U, "Negotiated by the OS TLS stack for HTTPS to cloud.xvirus.net."), (PROV, "Windows SChannel / OpenSSL libssl")]),
    algo("crypto:algorithm:chacha20-poly1305", "ChaCha20-Poly1305", None, "ae", ["encrypt", "decrypt"], param="256", classical=256, quantum=5,
         desc="TLS record protection (OpenSSL on Linux; newer Windows builds).",
         props=[(U, "Negotiated by the OS TLS stack for HTTPS to cloud.xvirus.net."), (PROV, "OpenSSL libssl / Windows SChannel")]),
    algo("crypto:algorithm:hkdf-sha256", "HKDF-SHA256", None, "kdf", ["keyderive"], classical=128, quantum=2,
         desc="TLS 1.3 key schedule (TLS 1.2 uses the SHA-256/SHA-384 PRF).",
         props=[(U, "Negotiated by the OS TLS stack for HTTPS to cloud.xvirus.net."), (PROV, "Windows SChannel / OpenSSL libssl")]),
    {
        "type": "cryptographic-asset", "bom-ref": "crypto:related:authenticode-pkcs7", "name": "Authenticode PKCS#7 SignedData (scanned files)",
        "description": "Embedded signatures read from scanned PE files to get the signer name and to decide whether the file is trusted.",
        "cryptoProperties": {"assetType": "related-crypto-material", "oid": "1.2.840.113549.1.7.2",
                             "relatedCryptoMaterialProperties": {"type": "signature", "format": "PKCS#7", "state": "active",
                                                                 "algorithmRef": "crypto:algorithm:rsa-pkcs1v15-sha256"}},
        "properties": [
            prop(U, "Signer subject name compared with malvendor.db; a trusted signature skips heuristics/AI. On Linux the PKCS#7 blob is parsed manually from the PE certificate table."),
            prop(SRC, "BaseLibrary/Modules/Utils.cs:23-104 (X509Certificate2 / X509Certificate2Collection.Import); BaseLibrary/Modules/SignatureVerifier.cs; BaseLibrary/Modules/Scanner.cs:188-195"),
            prop("xvirus:revocationChecking", "disabled (WTD_REVOKE_NONE, WTD_CACHE_ONLY_URL_RETRIEVAL) so scans stay offline"),
        ],
    },
    {
        "type": "cryptographic-asset", "bom-ref": "crypto:protocol:tls-1.3", "name": "TLS 1.3 (HTTPS client)",
        "description": "HTTPS from System.Net.Http.HttpClient to cloud.xvirus.net (update manifest, database/model downloads, cloud reputation).",
        "cryptoProperties": {"assetType": "protocol", "protocolProperties": {
            "type": "tls", "version": "1.3",
            "cipherSuites": [
                {"name": "TLS_AES_256_GCM_SHA384", "identifiers": ["0x13", "0x02"], "algorithms": ["crypto:algorithm:aes-256-gcm", "crypto:algorithm:sha-384"]},
                {"name": "TLS_AES_128_GCM_SHA256", "identifiers": ["0x13", "0x01"], "algorithms": ["crypto:algorithm:aes-128-gcm", "crypto:algorithm:sha-256", "crypto:algorithm:hkdf-sha256"]},
                {"name": "TLS_CHACHA20_POLY1305_SHA256", "identifiers": ["0x13", "0x03"], "algorithms": ["crypto:algorithm:chacha20-poly1305", "crypto:algorithm:sha-256", "crypto:algorithm:hkdf-sha256"]},
            ],
            "cryptoRefArray": ["crypto:algorithm:x25519", "crypto:algorithm:ecdh-p256", "crypto:algorithm:rsa-pss", "crypto:algorithm:ecdsa-p256-sha256"]}},
        "properties": [
            prop(SRC, "BaseLibrary/Modules/Updater.cs:73-104; BaseLibrary/Modules/CloudReputation.cs:15-27"),
            prop("xvirus:configuration", "OS defaults: no SslProtocols, cipher or certificate-validation overrides in code. Cipher suites listed are the OS-default TLS 1.3 suites; the server chooses."),
            prop("xvirus:certificateValidation", "default system trust store chain validation; no certificate pinning; no CRL/OCSP check (HttpClient default)"),
            prop(PROV, "Windows SChannel (win-x64); OpenSSL libssl (linux-x64, linux-musl-x64)"),
        ],
    },
    {
        "type": "cryptographic-asset", "bom-ref": "crypto:protocol:tls-1.2", "name": "TLS 1.2 (HTTPS client)",
        "description": "Fallback HTTPS protocol version when the server does not negotiate TLS 1.3.",
        "cryptoProperties": {"assetType": "protocol", "protocolProperties": {
            "type": "tls", "version": "1.2",
            "cipherSuites": [
                {"name": "TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384", "identifiers": ["0xC0", "0x30"],
                 "algorithms": ["crypto:algorithm:x25519", "crypto:algorithm:ecdh-p256", "crypto:algorithm:rsa-pkcs1v15-sha256", "crypto:algorithm:aes-256-gcm", "crypto:algorithm:sha-384"]},
                {"name": "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256", "identifiers": ["0xC0", "0x2F"],
                 "algorithms": ["crypto:algorithm:x25519", "crypto:algorithm:ecdh-p256", "crypto:algorithm:rsa-pkcs1v15-sha256", "crypto:algorithm:aes-128-gcm", "crypto:algorithm:sha-256"]},
                {"name": "TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256", "identifiers": ["0xC0", "0x2B"],
                 "algorithms": ["crypto:algorithm:x25519", "crypto:algorithm:ecdh-p256", "crypto:algorithm:ecdsa-p256-sha256", "crypto:algorithm:aes-128-gcm", "crypto:algorithm:sha-256"]},
            ]}},
        "properties": [
            prop("xvirus:configuration", "OS defaults; representative ECDHE+AEAD suites shown. TLS 1.0/1.1 are disabled by default on supported Windows and OpenSSL builds."),
            prop(PROV, "Windows SChannel (win-x64); OpenSSL libssl (linux-x64, linux-musl-x64)"),
        ],
    },
]

crypto_libs = [
    {
        "type": "library", "bom-ref": f"cryptolib:dotnet-system-security-cryptography@{DOTNET_RT}", "name": "System.Security.Cryptography / System.Net.Security (.NET)",
        "version": DOTNET_RT, "authors": [{"name": "Microsoft"}], "licenses": MIT,
        "cpe": f"cpe:2.3:a:microsoft:.net:{DOTNET_RT}:*:*:*:*:*:*:*",
        "description": "Managed crypto and TLS APIs from the .NET 8 runtime. They delegate to OS providers (CNG/SChannel on Windows, OpenSSL on Linux); .NET has no crypto implementation of its own.",
        "properties": [prop("xvirus:apis", "MD5, SHA1.HashData, X509Certificate2, X509Certificate2Collection.Import, HttpClient/SslStream"),
],
    },
    {
        "type": "library", "bom-ref": "cryptolib:windows-cng", "name": "Windows CNG (bcrypt.dll / ncrypt.dll)", "authors": [{"name": "Microsoft"}],
        "description": "Windows crypto primitives provider used by .NET on Windows. FIPS 140 validated in Windows (validation applies when the OS runs in FIPS mode).",
        "properties": [prop("xvirus:provisioning", "host operating system"), prop("xvirus:platform", "win-x64")],
    },
    {
        "type": "library", "bom-ref": "cryptolib:windows-wintrust", "name": "Windows WinTrust / CryptoAPI (wintrust.dll, crypt32.dll)", "authors": [{"name": "Microsoft"}],
        "description": "Authenticode and catalog verification (WinVerifyTrust, CryptCATAdmin*), P/Invoked directly by BaseLibrary.",
        "properties": [prop("xvirus:provisioning", "host operating system"), prop("xvirus:platform", "win-x64")],
    },
    {
        "type": "library", "bom-ref": "cryptolib:windows-schannel", "name": "Windows SChannel (schannel.dll)", "authors": [{"name": "Microsoft"}],
        "description": "TLS implementation used by HttpClient/SslStream on Windows.",
        "properties": [prop("xvirus:provisioning", "host operating system"), prop("xvirus:platform", "win-x64")],
    },
    {
        "type": "library", "bom-ref": "cryptolib:openssl", "name": "OpenSSL (libcrypto / libssl)", "licenses": [{"expression": "Apache-2.0 OR OpenSSL"}],
        "description": "Crypto and TLS provider used by .NET on Linux (glibc and musl builds). Not bundled.",
        "properties": [prop("xvirus:provisioning", "host operating system"), prop("xvirus:platform", "linux-x64, linux-musl-x64"),
                       prop("xvirus:supportedVersions", "1.1.x or 3.x (as supported by .NET 8)")],
    },
]

cbom_first_party = [
    {k: v for k, v in c.items() if k in ("type", "bom-ref", "supplier", "name", "version", "purl", "licenses", "description")}
    for c in first_party
]

crypto_notes = [
    "Authenticode revocation checking is disabled by design (offline scanning).",
    "No certificate pinning for cloud.xvirus.net.",
    "Non-cryptographic hashes (FNV-1a in BloomFilter.cs, CRC-32 in ZIP extraction) are intentionally out of scope.",
]

cdeps = {}
def cdep(ref, depends=(), provides=()):
    e = cdeps.setdefault(ref, {"dependsOn": set(), "provides": set()})
    e["dependsOn"].update(depends); e["provides"].update(provides)

cdep(PRODUCT_REF, depends=PROJECTS.values())
cdep("xvirus:CSharpSDK", depends=["xvirus:BaseLibrary"])
cdep("xvirus:NativeSDK", depends=["xvirus:BaseLibrary"])
cdep("xvirus:NodeSDK", depends=["xvirus:BaseLibrary"])
cdep("xvirus:XvirusCLI", depends=["xvirus:CSharpSDK"])
dotnet_crypto = f"cryptolib:dotnet-system-security-cryptography@{DOTNET_RT}"
cdep("xvirus:BaseLibrary", depends=[dotnet_crypto, "cryptolib:windows-wintrust",
     "crypto:algorithm:md5", "crypto:algorithm:sha-1", "crypto:algorithm:sha-256",
     "crypto:related:authenticode-pkcs7", "crypto:protocol:tls-1.3", "crypto:protocol:tls-1.2"])
cdep(dotnet_crypto, depends=["cryptolib:windows-cng", "cryptolib:windows-schannel", "cryptolib:openssl"],
     provides=["crypto:algorithm:md5", "crypto:algorithm:sha-1", "crypto:protocol:tls-1.3", "crypto:protocol:tls-1.2", "crypto:related:authenticode-pkcs7"])
cdep("cryptolib:windows-cng", provides=["crypto:algorithm:md5", "crypto:algorithm:sha-1", "crypto:algorithm:sha-256", "crypto:algorithm:sha-384"])
cdep("cryptolib:windows-wintrust", depends=["cryptolib:windows-cng"],
     provides=["crypto:algorithm:sha-256", "crypto:algorithm:rsa-pkcs1v15-sha256", "crypto:algorithm:ecdsa-p256-sha256", "crypto:related:authenticode-pkcs7"])
tls_algos = ["crypto:algorithm:sha-256", "crypto:algorithm:sha-384", "crypto:algorithm:rsa-pkcs1v15-sha256", "crypto:algorithm:rsa-pss",
             "crypto:algorithm:ecdsa-p256-sha256", "crypto:algorithm:x25519", "crypto:algorithm:ecdh-p256", "crypto:algorithm:aes-128-gcm",
             "crypto:algorithm:aes-256-gcm", "crypto:algorithm:chacha20-poly1305", "crypto:algorithm:hkdf-sha256"]
cdep("cryptolib:windows-schannel", depends=["cryptolib:windows-cng"], provides=["crypto:protocol:tls-1.3", "crypto:protocol:tls-1.2", *tls_algos])
cdep("cryptolib:openssl", provides=["crypto:protocol:tls-1.3", "crypto:protocol:tls-1.2", "crypto:algorithm:md5", "crypto:algorithm:sha-1", *tls_algos])
cdep("crypto:protocol:tls-1.3", depends=[a for a in tls_algos if a != "crypto:algorithm:rsa-pkcs1v15-sha256"])
cdep("crypto:protocol:tls-1.2", depends=["crypto:algorithm:x25519", "crypto:algorithm:ecdh-p256", "crypto:algorithm:rsa-pkcs1v15-sha256",
     "crypto:algorithm:ecdsa-p256-sha256", "crypto:algorithm:aes-128-gcm", "crypto:algorithm:aes-256-gcm", "crypto:algorithm:sha-256", "crypto:algorithm:sha-384"])
cdep("crypto:related:authenticode-pkcs7", depends=["crypto:algorithm:sha-256", "crypto:algorithm:rsa-pkcs1v15-sha256", "crypto:algorithm:ecdsa-p256-sha256"])
for c in crypto_assets:
    cdep(c["bom-ref"])

def cdeps_list():
    out = []
    for r, e in sorted(cdeps.items()):
        item = {"ref": r, "dependsOn": sorted(e["dependsOn"])}
        if e["provides"]:
            item["provides"] = sorted(e["provides"])
        out.append(item)
    return out

cmeta = metadata("Cryptographic bill of materials. The SDK has no crypto implementation of its own and no embedded keys or certificates. It uses .NET APIs and Windows WinTrust directly; the underlying primitives come from OS providers.", ["build"])
cmeta["properties"] += [prop("xvirus:note", n) for n in crypto_notes]

cbom = {
    "$schema": "http://cyclonedx.org/schema/bom-1.6.schema.json",
    "bomFormat": "CycloneDX", "specVersion": "1.6",
    "serialNumber": f"urn:uuid:{uuid.uuid4()}", "version": 1,
    "metadata": cmeta,
    "components": cbom_first_party + crypto_libs + crypto_assets,
    "services": services,
    "dependencies": cdeps_list(),
}

# sanity: every referenced bom-ref exists
for name, bom in (("sbom", sbom), ("cbom", cbom)):
    refs = {bom["metadata"]["component"]["bom-ref"]} | {c["bom-ref"] for c in bom["components"]} | {s["bom-ref"] for s in bom.get("services", [])}
    for d in bom["dependencies"]:
        for r in [d["ref"], *d["dependsOn"], *d.get("provides", [])]:
            assert r in refs, (name, r)
    if name == "cbom":
        for c in bom["components"]:
            pp = c.get("cryptoProperties", {}).get("protocolProperties", {})
            for cs in pp.get("cipherSuites", []):
                for r in cs["algorithms"]:
                    assert r in refs, r
            for r in pp.get("cryptoRefArray", []):
                assert r in refs, r

for fname, bom in (("sbom.cdx.json", sbom), ("cbom.cdx.json", cbom)):
    with open(os.path.join(ROOT, fname), "w", encoding="utf-8", newline="\n") as f:
        json.dump(bom, f, indent=2, ensure_ascii=False)
        f.write("\n")

for c in third_party:
    print(f'{c["scope"]:9} {c["name"]:55} {c["version"]:10} {json.dumps(c.get("licenses"))}')
print(f"runtime pkgs: {len(runtime_pkgs)}, total pkgs: {len(packages)}, .NET runtime {DOTNET_RT}, SDK {VERSION}")
print("Wrote", os.path.join(ROOT, "sbom.cdx.json"), "and", os.path.join(ROOT, "cbom.cdx.json"))
