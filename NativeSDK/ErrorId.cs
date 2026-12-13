using System;
using System.IO;
using System.Net.Http;
using System.Net.Sockets;
using System.Text.Json;

namespace Xvirus
{
    /// <summary>
    /// Error category returned in <see cref="ActionResult.ErrorId"/> and <see cref="ScanResult.ErrorId"/>,
    /// so native callers can tell errors apart without parsing the message (the C# and Node SDKs
    /// expose the exception type instead). The values are part of the native ABI: never renumber
    /// or reuse them, only append. Keep the table in README.md in sync.
    /// </summary>
    public enum ErrorId : int
    {
        /// <summary>No error.</summary>
        None = 0,
        /// <summary>An error that does not fit any other category.</summary>
        Unknown = 1,
        /// <summary>The file does not exist (<see cref="FileNotFoundException"/>).</summary>
        FileNotFound = 2,
        /// <summary>The folder does not exist (<see cref="DirectoryNotFoundException"/>).</summary>
        DirectoryNotFound = 3,
        /// <summary>Access to the file or folder was denied (<see cref="UnauthorizedAccessException"/>).</summary>
        AccessDenied = 4,
        /// <summary>Any other I/O error, such as a file locked by another process (<see cref="IOException"/>).</summary>
        IO = 5,
        /// <summary>The file is larger than the <c>MaxScanLength</c> setting.</summary>
        FileTooBig = 6,
        /// <summary>The operation was cancelled (<see cref="OperationCanceledException"/>).</summary>
        Cancelled = 7,
        /// <summary>An argument was invalid or missing (<see cref="ArgumentException"/>).</summary>
        InvalidArgument = 8,
        /// <summary>A file or response could not be parsed (<see cref="JsonException"/>, <see cref="FormatException"/>, <see cref="InvalidDataException"/>).</summary>
        InvalidData = 9,
        /// <summary>A network request failed (<see cref="HttpRequestException"/>, <see cref="SocketException"/>).</summary>
        Network = 10,
        /// <summary>The operation timed out (<see cref="TimeoutException"/>).</summary>
        Timeout = 11,
        /// <summary>Not enough memory (<see cref="OutOfMemoryException"/>).</summary>
        OutOfMemory = 12,
        /// <summary>The operation is not supported on this platform (<see cref="NotSupportedException"/>).</summary>
        NotSupported = 13,
        /// <summary><c>cancelScan</c> or <c>cancelAllScans</c> found no scan in progress to cancel.</summary>
        NoScanInProgress = 14,
    }

    internal static class ErrorIds
    {
        /// <summary>Maps an exception to its <see cref="ErrorId"/>, checking the most specific types first.</summary>
        public static ErrorId FromException(Exception exception) => exception switch
        {
            // HttpClient reports its timeout as a TaskCanceledException wrapping a TimeoutException.
            OperationCanceledException { InnerException: TimeoutException } => ErrorId.Timeout,
            TimeoutException => ErrorId.Timeout,
            OperationCanceledException => ErrorId.Cancelled,
            FileNotFoundException => ErrorId.FileNotFound,
            DirectoryNotFoundException => ErrorId.DirectoryNotFound,
            UnauthorizedAccessException => ErrorId.AccessDenied,
            // Checked before IOException: HttpIOException derives from IOException.
            HttpRequestException or HttpIOException or SocketException => ErrorId.Network,
            IOException => ErrorId.IO,
            JsonException or FormatException or InvalidDataException => ErrorId.InvalidData,
            ArgumentException => ErrorId.InvalidArgument,
            OutOfMemoryException => ErrorId.OutOfMemory,
            NotSupportedException => ErrorId.NotSupported,
            _ => ErrorId.Unknown,
        };

        /// <summary>
        /// Maps a failed engine result (MalwareScore == -1) to its <see cref="ErrorId"/>. The engine
        /// reports these as a message in <c>Name</c> rather than an exception, so the messages
        /// returned by <c>Scanner.ScanFileInternal</c> are matched here; any other message,
        /// including exceptions caught per file during a folder scan, maps to Unknown.
        /// </summary>
        public static ErrorId FromScanMessage(string message) => message switch
        {
            "File not found!" => ErrorId.FileNotFound,
            "File too big!" => ErrorId.FileTooBig,
            _ => ErrorId.Unknown,
        };
    }
}
