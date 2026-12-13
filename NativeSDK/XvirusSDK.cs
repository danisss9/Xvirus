using System;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.Json;
using BaseLibrary.Serializers;

namespace Xvirus
{
    public class XvirusSDK
    {
        private static Scanner? Scanner;

        [UnmanagedCallersOnly(EntryPoint = "load")]
        public static ActionResult Load(bool force = false)
        {
            try
            {
                LoadAux(force);
                return new ActionResult() { Sucess = true, Result = Marshal.StringToHGlobalUni("Loaded Successfully") };
            }
            catch (Exception e)
            {
                return new ActionResult() { Sucess = false, Error = Marshal.StringToHGlobalUni(e.Message), ErrorId = ErrorIds.FromException(e) };
            }
        }

        [UnmanagedCallersOnly(EntryPoint = "unload")]
        public static ActionResult Unload()
        {
            try
            {
                UnloadAux();
                return new ActionResult() { Sucess = true, Result = Marshal.StringToHGlobalUni("Unloaded Successfully") };
            }
            catch (Exception e)
            {
                return new ActionResult() { Sucess = false, Error = Marshal.StringToHGlobalUni(e.Message), ErrorId = ErrorIds.FromException(e) };
            }
        }

        [UnmanagedCallersOnly(EntryPoint = "scan")]
        public static ScanResult Scan(IntPtr filePath, IntPtr scanId)
        {
            try
            {
                var filePathAux = Marshal.PtrToStringUni(filePath)!;
                var result = ScanAux(filePathAux, Marshal.PtrToStringUni(scanId) ?? filePathAux);
                if (result.MalwareScore == -1)
                    return new ScanResult() { Sucess = false, Error = Marshal.StringToHGlobalUni(result.Name), ErrorId = ErrorIds.FromScanMessage(result.Name), Path = filePath };

                return new ScanResult()
                {
                    Sucess = true,
                    IsMalware = result.IsMalware,
                    MalwareScore = result.MalwareScore,
                    Name = Marshal.StringToHGlobalUni(result.Name),
                    Path = Marshal.StringToHGlobalUni(result.Path)
                };
            }
            catch (Exception e)
            {
                return new ScanResult() { Sucess = false, Error = Marshal.StringToHGlobalUni(e.Message), ErrorId = ErrorIds.FromException(e), Path = filePath };
            }
        }

        [UnmanagedCallersOnly(EntryPoint = "scanAsString")]
        public static ActionResult ScanAsString(IntPtr filePath, IntPtr scanId)
        {
            try
            {
                var filePathAux = Marshal.PtrToStringUni(filePath)!;
                var scanResult = ScanAux(filePathAux, Marshal.PtrToStringUni(scanId) ?? filePathAux);
                if (scanResult.MalwareScore == -1)
                    return new ActionResult() { Sucess = false, Error = Marshal.StringToHGlobalUni(scanResult.Name), ErrorId = ErrorIds.FromScanMessage(scanResult.Name) };

                var result = JsonSerializer.Serialize(scanResult, SourceGenerationContext.Default.ScanResult);
                return new ActionResult() { Sucess = true, Result = Marshal.StringToHGlobalUni(result) };
            }
            catch (Exception e)
            {
                return new ActionResult() { Sucess = false, Error = Marshal.StringToHGlobalUni(e.Message), ErrorId = ErrorIds.FromException(e) };
            }
        }

        [UnmanagedCallersOnly(EntryPoint = "scanFolder")]
        public static IntPtr ScanFolder(IntPtr folderPath, IntPtr scanId)
        {
            try
            {
                var folderPathAux = Marshal.PtrToStringUni(folderPath)!;
                var results = ScanFolderAux(folderPathAux, Marshal.PtrToStringUni(scanId) ?? folderPathAux);

                // One extra, all-zero element terminates the array (Path == NULL) so C
                // callers know where it ends.
                var structSize = Marshal.SizeOf<ScanResult>();
                var unmanagedArray = Marshal.AllocHGlobal((results.Length + 1) * structSize);
                Marshal.StructureToPtr(new ScanResult(), new IntPtr(unmanagedArray.ToInt64() + results.Length * structSize), false);

                for (int i = 0; i < results.Length; i++)
                {
                    var result = results[i];
                    var item = result.MalwareScore == -1
                        ? new ScanResult()
                        {
                            Sucess = false,
                            Error = Marshal.StringToHGlobalUni(result.Name),
                            ErrorId = ErrorIds.FromScanMessage(result.Name),
                            Path = Marshal.StringToHGlobalUni(result.Path)
                        }
                        : new ScanResult()
                        {
                            Sucess = true,
                            IsMalware = result.IsMalware,
                            MalwareScore = result.MalwareScore,
                            Name = Marshal.StringToHGlobalUni(result.Name),
                            Path = Marshal.StringToHGlobalUni(result.Path)
                        };

                    var structPtr = new IntPtr(unmanagedArray.ToInt64() + i * structSize);
                    Marshal.StructureToPtr(item, structPtr, false);
                }

                return unmanagedArray;
            }
            catch (Exception)
            {
                return IntPtr.Zero;
            }
        }

        [UnmanagedCallersOnly(EntryPoint = "scanFolderAsString")]
        public static ActionResult ScanFolderAsString(IntPtr folderPath, IntPtr scanId)
        {
            try
            {
                var folderPathAux = Marshal.PtrToStringUni(folderPath)!;
                var result = JsonSerializer.Serialize(ScanFolderAux(folderPathAux, Marshal.PtrToStringUni(scanId) ?? folderPathAux), SourceGenerationContext.Default.ScanResultArray);
                return new ActionResult() { Sucess = true, Result = Marshal.StringToHGlobalUni(result) };
            }
            catch (Exception e)
            {
                return new ActionResult() { Sucess = false, Error = Marshal.StringToHGlobalUni(e.Message), ErrorId = ErrorIds.FromException(e) };
            }
        }

        [UnmanagedCallersOnly(EntryPoint = "cancelScan")]
        public static ActionResult CancelScan(IntPtr path)
        {
            var pathAux = Marshal.PtrToStringUni(path);
            return Scanner?.CancelScan(pathAux!) == true
                ? new ActionResult() { Sucess = true, Result = Marshal.StringToHGlobalUni("Cancelled") }
                : new ActionResult() { Sucess = false, Error = Marshal.StringToHGlobalUni("No scan in progress"), ErrorId = ErrorId.NoScanInProgress };
        }

        [UnmanagedCallersOnly(EntryPoint = "cancelAllScans")]
        public static ActionResult CancelAllScans()
        {
            return Scanner?.CancelAllScans() > 0
                ? new ActionResult() { Sucess = true, Result = Marshal.StringToHGlobalUni("Cancelled") }
                : new ActionResult() { Sucess = false, Error = Marshal.StringToHGlobalUni("No scan in progress"), ErrorId = ErrorId.NoScanInProgress };
        }

        [UnmanagedCallersOnly(EntryPoint = "checkUpdates")]
        public static ActionResult CheckUpdates(bool loadDBAfterUpdate = false)
        {
            try
            {
                var settings = Settings.Load();
                var result = Updater.CheckUpdates(settings);

                if (loadDBAfterUpdate)
                    LoadAux(true);

                return new ActionResult() { Sucess = true, Result = Marshal.StringToHGlobalUni(result) };
            }
            catch (Exception e)
            {
                return new ActionResult() { Sucess = false, Error = Marshal.StringToHGlobalUni(e.Message), ErrorId = ErrorIds.FromException(e) };
            }
        }

        [UnmanagedCallersOnly(EntryPoint = "getSettings")]
        public static ActionResult GetSettings()
        {
            try
            {
                var result = JsonSerializer.Serialize(GetSettingsAux(), SourceGenerationContext.Default.SettingsDTO);
                return new ActionResult() { Sucess = true, Result = Marshal.StringToHGlobalUni(result) };
            }
            catch (Exception e)
            {
                return new ActionResult() { Sucess = false, Error = Marshal.StringToHGlobalUni(e.Message), ErrorId = ErrorIds.FromException(e) };
            }
        }

        [UnmanagedCallersOnly(EntryPoint = "logging")]
        public static bool Logging(bool? enableLogging = null)
        {
            Logger.EnableLogging = enableLogging ?? Logger.EnableLogging;
            return Logger.EnableLogging;
        }

        [UnmanagedCallersOnly(EntryPoint = "baseFolder")]
        public static IntPtr BaseFolder(IntPtr baseFolder)
        {
            var baseFolderAux = Marshal.PtrToStringUni(baseFolder);
            Utils.CurrentDir = baseFolderAux ?? AppContext.BaseDirectory;
            return Marshal.StringToHGlobalUni(Utils.CurrentDir);
        }

        [UnmanagedCallersOnly(EntryPoint = "version")]
        public static IntPtr Version()
        {
            return Marshal.StringToHGlobalUni(AppInfo.GetVersion());
        }

        private static Model.ScanResult ScanAux(string filePath, string scanId)
        {
            if (Scanner == null)
                LoadAux();

            return Scanner!.ScanFile(filePath, scanId);
        }

        private static Model.ScanResult[] ScanFolderAux(string folderPath, string scanId)
        {
            if (Scanner == null)
                LoadAux();

            return Scanner!.ScanFolder(folderPath, scanId).ToArray();
        }

        private static void LoadAux(bool force = false)
        {
            if (force)
                UnloadAux();

            if (force || Scanner == null)
            {
                var settings = Settings.Load();
                var database = new DB(settings);
                var ai = new AI(settings);
                var aiScript = new AIScript(settings);
                var rules = new Rules("rules.json", seedRunningProcesses: false);
                Scanner = new Scanner(settings, database, ai, aiScript, rules);
            }
        }

        private static void UnloadAux()
        {
            Scanner = null;
            GC.Collect();
        }

        private static Model.SettingsDTO GetSettingsAux()
        {
            return Scanner != null ? Scanner.settings : Settings.Load();
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct ActionResult
    {
        public bool Sucess { get; set; }
        public IntPtr Result { get; set; }
        public IntPtr Error { get; set; }
        public ErrorId ErrorId { get; set; }
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct ScanResult
    {
        public bool Sucess { get; set; }
        public IntPtr Error { get; set; }
        public ErrorId ErrorId { get; set; }
        public bool IsMalware { get; set; }
        public IntPtr Name { get; set; }
        public double MalwareScore { get; set; }
        public IntPtr Path { get; set; }
    }
}
