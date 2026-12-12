using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Threading;
using Xvirus.Model;

namespace Xvirus
{
    public class Scanner : IDisposable
    {
        public SettingsDTO settings { get; private set; }
        private readonly DB database;
        private readonly AI ai;
        private readonly AIScript aiScript;
        private readonly Rules rules;

        // Registry of in-progress scans, keyed by scan id (the file or folder path unless the caller
        // supplies its own id). Every scan owns its own CancellationTokenSource, and several scans
        // may share an id: CancelScan(id) signals all of them. Starting a scan never cancels another.
        // All access goes through _scansLock so a CTS is only disposed after it has left the set.
        // Ids are compared case-sensitively
        private readonly Dictionary<string, HashSet<CancellationTokenSource>> _activeScans = new(StringComparer.Ordinal);
        private readonly object _scansLock = new();

        public Scanner(SettingsDTO settings, DB database, AI ai, AIScript aiScript, Rules rules)
        {
            this.settings = settings;
            this.database = database;
            this.ai = ai;
            this.aiScript = aiScript;
            this.rules = rules;
        }

        /// <summary>Replaces the active settings reference so runtime settings edits take effect immediately.</summary>
        public void UpdateSettings(SettingsDTO newSettings)
        {
            if (newSettings != null)
                settings = newSettings;
        }

        /// <summary>
        /// Cancels any in-progress scans and releases native inference resources (ONNX Runtime and
        /// llama.cpp). Call this before dropping the scanner so native handles are freed while the
        /// host process is still alive.
        /// </summary>
        public void Dispose()
        {
            lock (_scansLock)
            {
                // Cancel only; each scan disposes its own CTS in UnregisterScan once it unwinds.
                foreach (var set in _activeScans.Values)
                    foreach (var cts in set)
                        cts.Cancel();
                _activeScans.Clear();
            }

            ai.Dispose();
            aiScript.Unload();
        }

        private CancellationTokenSource RegisterScan(string scanId, CancellationToken? token = null)
        {
            // A linked CTS cancels when either the caller's token or this registry entry is cancelled.
            // Disposing it in UnregisterScan also detaches it from the caller's token.
            var cts = token.HasValue
                ? CancellationTokenSource.CreateLinkedTokenSource(token.Value)
                : new CancellationTokenSource();
            lock (_scansLock)
            {
                if (!_activeScans.TryGetValue(scanId, out var set))
                    _activeScans[scanId] = set = [];
                set.Add(cts);
            }
            return cts;
        }

        private void UnregisterScan(string scanId, CancellationTokenSource owned)
        {
            lock (_scansLock)
            {
                if (_activeScans.TryGetValue(scanId, out var set) && set.Remove(owned) && set.Count == 0)
                    _activeScans.Remove(scanId);
            }
            // Safe outside the lock: owned is no longer reachable from the registry.
            owned.Dispose();
        }

        /// <summary>
        /// Cancels every in-progress scan registered under <paramref name="scanId"/> (the file or
        /// folder path, unless a custom id was supplied when the scan was started).
        /// Returns <c>true</c> if at least one scan was signalled to cancel, <c>false</c> otherwise.
        /// Safe to call from another thread while a scan is running.
        /// </summary>
        public bool CancelScan(string scanId)
        {
            if (scanId == null)
                return false;

            lock (_scansLock)
            {
                if (!_activeScans.TryGetValue(scanId, out var set) || set.Count == 0)
                    return false;

                foreach (var cts in set)
                    cts.Cancel();
                return true;
            }
        }

        /// <summary>
        /// Cancels every in-progress scan on this scanner. Returns the number of scans signalled
        /// to cancel. Safe to call from another thread.
        /// </summary>
        public int CancelAllScans()
        {
            int count = 0;
            lock (_scansLock)
            {
                foreach (var set in _activeScans.Values)
                {
                    foreach (var cts in set)
                    {
                        cts.Cancel();
                        count++;
                    }
                }
            }
            return count;
        }

        /// <summary>
        /// Scans a single file. The scan is registered under <paramref name="filePath"/> and can be
        /// cancelled while in progress via <see cref="CancelScan(string)"/>. Concurrent scans of the
        /// same path run independently; cancelling the path cancels all of them.
        /// </summary>
        public ScanResult ScanFile(string filePath)
        {
            return ScanFile(filePath, filePath);
        }

        /// <summary>
        /// Scans a single file, registering the scan under <paramref name="scanId"/> so it can be
        /// cancelled via <see cref="CancelScan(string)"/> with that id.
        /// </summary>
        public ScanResult ScanFile(string filePath, string scanId)
        {
            var cts = RegisterScan(scanId);
            try { return ScanFileInternal(filePath, cts.Token); }
            finally { UnregisterScan(scanId, cts); }
        }

        /// <summary>
        /// Scans a single file using a caller-owned token. The scan is registered under a private
        /// random id, so it stops when <paramref name="ct"/> is cancelled or on
        /// <see cref="CancelAllScans"/>, but <see cref="CancelScan(string)"/> cannot target it.
        /// </summary>
        public ScanResult ScanFile(string filePath, CancellationToken ct)
        {
            var scanId = Guid.NewGuid().ToString("N");
            var cts = RegisterScan(scanId, ct);
            try { return ScanFileInternal(filePath, cts.Token); }
            finally { UnregisterScan(scanId, cts); }
        }

        /// <summary>
        /// Single-file scan with optional recursive archive unpacking. <paramref name="archiveDepth"/>
        /// tracks how many archive layers we have descended through so nested archives cannot
        /// recurse unbounded.
        /// </summary>
        private ScanResult ScanFileInternal(string filePath, CancellationToken ct, int archiveDepth = 0)
        {
            ct.ThrowIfCancellationRequested();

            var fileInfo = new FileInfo(filePath);
            if (!fileInfo.Exists)
                return new ScanResult(-1, "File not found!", filePath);

            if (settings.MaxScanLength != null && fileInfo.Length > settings.MaxScanLength)
                return new ScanResult(-1, "File too big!", filePath);

            var rule = rules.GetRuleType(filePath);
            if (rule == RuleType.Block)
                return new ScanResult(1, "Blocked", filePath);
            else if (rule == RuleType.Allow)
                return new ScanResult(0, "Safe", filePath);

            ct.ThrowIfCancellationRequested();

            // Determine once whether the file is a PE executable. This is reused by the
            // OnlyScanExecutables short-circuit below and by the heuristics/AI branches later,
            // avoiding a second header read.
            bool isExecutable = IsExecutable(filePath);

            // When OnlyScanExecutables is on, skip non-executables early — before the expensive
            // hash computation and database lookups. Archives are exempt when archive scanning is
            // enabled, since they may contain executables worth scanning.
            if (settings.OnlyScanExecutables && !isExecutable)
            {
                bool isArchive = settings.EnableArchiveScan && ArchiveExtractor.IsArchive(filePath);
                if (!isArchive)
                    return new ScanResult(0, "Safe", filePath);
            }

            string? hash = null;
            using (var md5 = MD5.Create())
            {
                using var stream = Utils.ReadFile(filePath, fileInfo.Length);
                var checksum = md5.ComputeHash(stream);
                hash = BitConverter.ToString(checksum).Replace("-", string.Empty, StringComparison.Ordinal).ToUpperInvariant();
            }

            if (hash == null)
                return new ScanResult(-1, "Could not get file hash!", filePath);

            if (database.safeBloom?.MightContain(hash) != false && database.safeHashList.Contains(hash))
                return new ScanResult(0, "Safe", filePath);

            if (settings.EnableSignatures && database.malBloom?.MightContain(hash) != false && database.malHashList.Contains(hash))
                return new ScanResult(1, "Malware", filePath);

            ct.ThrowIfCancellationRequested();

            // A certificate from a known-malicious vendor is a detection even when the signature
            // itself is broken. Otherwise a signed file only skips heuristics/AI when its embedded
            // signature actually verifies; a certificate copied onto a tampered file does not count.
            var certName = Utils.GetCertificateSubjectName(filePath);
            if (certName != null && database.malVendorList.TryGetValue(certName, out string? value))
                return new ScanResult(1, value, filePath);

            // Most files shipped with Windows are signed through security catalogs rather than an
            // embedded signature, so executables without one are looked up in the catalogs.
            if (SignatureVerifier.IsTrusted(filePath, certName != null, checkCatalog: isExecutable))
                return new ScanResult(0, "Safe", filePath);

            if (settings.EnableHeuristics || settings.EnableAIScan || settings.EnableAIScriptScan)
            {
                ct.ThrowIfCancellationRequested();

                if (settings.EnableHeuristics)
                {
                    if (isExecutable && database.heurListPatterns != null && (settings.MaxHeuristicsPeScanLength == null || fileInfo.Length <= settings.MaxHeuristicsPeScanLength))
                    {
                        using var stream = Utils.ReadFile(filePath, fileInfo.Length);
                        var matches = database.heurListPatterns.Search(stream, ct).ToList();
                        var matchesKeys = matches.ToHashSet();
                        int score = 0;
                        foreach (var match in matches)
                        {
                            // Dependencies are support patterns and may not have a verdict name
                            // of their own. Never let them contribute to the heuristic score.
                            if (!database.heurList.TryGetValue(match, out var name))
                                continue;

                            if (database.heurListDeps.TryGetValue(match, out var matchDeps))
                            {
                                // Dependencies are hard requirements. An anchor whose dependencies
                                // are absent must not fall through to the score-based path.
                                if (!matchDeps.All(dep => dep.Length > 0 &&
                                                          (dep[0] == '!' ? !matchesKeys.Contains(dep[1..]) : matchesKeys.Contains(dep))))
                                    continue;

                                return new ScanResult(1, name, filePath);
                            }

                            if (score < (5 - settings.HeuristicsLevel))
                            {
                                score += match.StartsWith("Suspicious:") ? 1 : 2;
                                continue;
                            }

                            return new ScanResult(1, name, filePath);
                        }
                    }
                    else if (!isExecutable && database.heurScriptListPatterns != null && (settings.MaxHeuristicsOthersScanLength == null || fileInfo.Length <= settings.MaxHeuristicsOthersScanLength)) // 10MBs
                    {
                        using var stream = Utils.ReadFile(filePath, fileInfo.Length);
                        var matches = database.heurScriptListPatterns.Search(stream, ct).ToList();
                        var matchesKeys = matches.ToHashSet();
                        int score = 0;
                        foreach (var match in matches)
                        {
                            if (!database.heurScriptList.TryGetValue(match, out var name))
                                continue;

                            if (database.heurScriptListDeps.TryGetValue(match, out var matchDeps))
                            {
                                if (!matchDeps.All(dep => dep.Length > 0 &&
                                                          (dep[0] == '!' ? !matchesKeys.Contains(dep[1..]) : matchesKeys.Contains(dep))))
                                    continue;

                                return new ScanResult(1, name, filePath);
                            }

                            if (score < (5 - settings.HeuristicsLevel))
                            {
                                score += match.StartsWith("Suspicious:") ? 1 : 2;
                                continue;
                            }

                            return new ScanResult(1, name, filePath);
                        }
                    }
                }

                if (settings.EnableAIScan && isExecutable && (settings.MaxAIScanLength == null || fileInfo.Length <= settings.MaxAIScanLength))
                {
                    ct.ThrowIfCancellationRequested();

                    var aiScore = ai.ScanFile(filePath);
                    return new ScanResult(aiScore, $"AI.{aiScore * 100:00.00}", filePath, (100 - (double)settings.AILevel) / 100);
                }

                if (settings.EnableAIScriptScan && AIScript.IsScriptFile(filePath) && (settings.MaxAIScriptScanLength == null || fileInfo.Length <= settings.MaxAIScriptScanLength))
                {
                    ct.ThrowIfCancellationRequested();

                    var scriptScore = aiScript.ScanFile(filePath);
                    if (scriptScore > 0)
                    {
                        var scriptName = scriptScore >= 1 ? "AI.Script.Malicious" : "AI.Script.Suspicious";
                        return new ScanResult(scriptScore, scriptName, filePath, (100 - (double)settings.AILevel) / 100);
                    }
                }

                if (settings.EnableCloudScan)
                {
                    ct.ThrowIfCancellationRequested();

                    var cloudVerdict = CloudReputation.CheckHash(hash);
                    if (cloudVerdict == true) return new ScanResult(1, "Cloud.Suspicious", filePath);
                    if (cloudVerdict == false) return new ScanResult(0, "Safe", filePath);
                }
            }

            // The archive itself was not flagged by any engine; if archive scanning is enabled,
            // descend into it (depth-guarded) and scan every extracted entry. A malware hit on an
            // inner entry is reported against the outer archive path so callers quarantine the
            // archive, not the temp-extracted copy.
            if (settings.EnableArchiveScan && ArchiveExtractor.IsArchive(filePath))
            {
                var archiveResult = ScanArchiveContents(filePath, ct, archiveDepth);
                if (archiveResult != null)
                    return archiveResult;
            }

            return new ScanResult(0, "Safe", filePath);
        }

        /// <summary>
        /// Checks whether <paramref name="filePath"/> starts with the PE "MZ" magic bytes.
        /// Returns <c>false</c> on any read error or if the file is too short.
        /// </summary>
        private static bool IsExecutable(string filePath)
        {
            try
            {
                using var stream = File.OpenRead(filePath);
                using var reader = new BinaryReader(stream);
                var bytes = reader.ReadChars(2);
                return bytes.Length >= 2 && bytes[0] == 'M' && bytes[1] == 'Z';
            }
            catch (ArgumentException) { }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            return false;
        }

        /// <summary>
        /// Extracts <paramref name="archivePath"/> to a temp directory and scans each entry via
        /// <see cref="ScanFileInternal"/> with an incremented depth. Returns <c>null</c> when no
        /// inner entry is malicious (so the caller reports the archive as Safe), or a malware
        /// <see cref="ScanResult"/> when one is. Returns a "Suspicious.ArchiveBomb" verdict when
        /// the archive trips the depth/size/count guards.
        /// </summary>
        private ScanResult? ScanArchiveContents(string archivePath, CancellationToken ct, int archiveDepth)
        {
            int maxDepth = settings.MaxArchiveDepth ?? ArchiveExtractor.DefaultMaxDepth;
            if (archiveDepth >= maxDepth)
                return null;

            var limits = new ArchiveExtractor.ArchiveLimits(
                maxDepth,
                (long)(settings.MaxArchiveTotalSize ?? ArchiveExtractor.DefaultMaxTotalSize),
                settings.MaxArchiveFileCount ?? ArchiveExtractor.DefaultMaxFileCount);

            string tempDir;
            try
            {
                tempDir = Path.Combine(Path.GetTempPath(), "xvirus-archive-" + Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(tempDir);
            }
            catch (Exception ex)
            {
                Logger.LogException(ex);
                return null;
            }

            try
            {
                List<string> extracted;
                try
                {
                    extracted = ArchiveExtractor.Extract(archivePath, tempDir, limits, ct);
                }
                catch (ArchiveExtractor.ArchiveBombException)
                {
                    return new ScanResult(1, "Suspicious.ArchiveBomb", archivePath);
                }
                catch (OperationCanceledException)
                {
                    throw;
                }
                catch (Exception ex)
                {
                    // Corrupt or unsupported archive — log and treat the archive as non-malicious.
                    Logger.LogException(ex);
                    return null;
                }

                foreach (var innerPath in extracted)
                {
                    ct.ThrowIfCancellationRequested();
                    try
                    {
                        var innerResult = ScanFileInternal(innerPath, ct, archiveDepth + 1);
                        if (innerResult.IsMalware)
                        {
                            return new ScanResult(
                                innerResult.MalwareScore,
                                $"{innerResult.Name} (in {Path.GetFileName(archivePath)})",
                                archivePath);
                        }
                    }
                    catch (OperationCanceledException)
                    {
                        throw;
                    }
                    catch (Exception ex)
                    {
                        Logger.LogException(ex);
                    }
                }

                return null;
            }
            finally
            {
                try { Directory.Delete(tempDir, recursive: true); } catch { }
            }
        }

        /// <summary>
        /// Scans a folder. The scan is registered under <paramref name="folderPath"/> and can be
        /// cancelled while in progress via <see cref="CancelScan(string)"/>. A cancelled scan stops
        /// gracefully and yields the results gathered so far. Concurrent scans of the same folder run
        /// independently; cancelling the path cancels all of them.
        /// </summary>
        public IEnumerable<ScanResult> ScanFolder(string folderPath)
        {
            return ScanFolder(folderPath, folderPath);
        }

        /// <summary>
        /// Scans a folder, registering the scan under <paramref name="scanId"/> so it can be
        /// cancelled via <see cref="CancelScan(string)"/> with that id. A cancelled scan stops
        /// gracefully and yields the results gathered so far. The scan is registered when
        /// enumeration starts, not when this method is called.
        /// </summary>
        public IEnumerable<ScanResult> ScanFolder(string folderPath, string scanId)
        {
            return ScanFolderInternal(folderPath, scanId, null);
        }

        /// <summary>
        /// Scans a folder using a caller-owned token. The scan is registered under a private random
        /// id, so it stops when <paramref name="ct"/> is cancelled or on <see cref="CancelAllScans"/>,
        /// but <see cref="CancelScan(string)"/> cannot target it. A cancelled scan stops gracefully
        /// and yields the results gathered so far. The scan is registered when enumeration starts,
        /// not when this method is called.
        /// </summary>
        public IEnumerable<ScanResult> ScanFolder(string folderPath, CancellationToken ct)
        {
            return ScanFolderInternal(folderPath, Guid.NewGuid().ToString("N"), ct);
        }

        private IEnumerable<ScanResult> ScanFolderInternal(string folderPath, string scanId, CancellationToken? ct)
        {
            var cts = RegisterScan(scanId, ct);
            try
            {
                if (!Directory.Exists(folderPath))
                    yield break;

                var filePaths = Directory.GetFiles(folderPath, "*", new EnumerationOptions() { RecurseSubdirectories = true, AttributesToSkip = 0 });

                foreach (var filePath in filePaths)
                {
                    if (cts.IsCancellationRequested)
                        yield break;

                    ScanResult result;
                    try
                    {
                        result = ScanFileInternal(filePath, cts.Token);
                    }
                    catch (OperationCanceledException) when (cts.IsCancellationRequested)
                    {
                        yield break;
                    }
                    catch (Exception ex)
                    {
                        result = new ScanResult(-1, ex.Message, filePath);
                    }

                    yield return result;
                }
            }
            finally { UnregisterScan(scanId, cts); }
        }
    }
}
