#pragma once
#ifndef _XVNENG_H
#define _XVNENG_H

#define LoadFnKey "load"
#define UnloadFnKey "unload"
#define ScanFnKey "scan"
#define ScanAsStringFnKey "scanAsString"
#define ScanFolderFnKey "scanFolder"
#define ScanFolderAsStringFnKey "scanFolderAsString"
#define CancelScanFnKey "cancelScan"
#define CancelAllScansFnKey "cancelAllScans"
#define CheckUpdatesFnKey "checkUpdates"
#define GetSettingsFnKey "getSettings"
#define LoggingFnKey "logging"
#define BaseFolderFnKey "baseFolder"
#define VersionFnKey "version"

enum ErrorId
{
	ErrorId_None = 0,
	ErrorId_Unknown = 1,
	ErrorId_FileNotFound = 2,
	ErrorId_DirectoryNotFound = 3,
	ErrorId_AccessDenied = 4,
	ErrorId_IO = 5,
	ErrorId_FileTooBig = 6,
	ErrorId_Cancelled = 7,
	ErrorId_InvalidArgument = 8,
	ErrorId_InvalidData = 9,
	ErrorId_Network = 10,
	ErrorId_Timeout = 11,
	ErrorId_OutOfMemory = 12,
	ErrorId_NotSupported = 13,
	ErrorId_NoScanInProgress = 14
};

struct ActionResult
{
	bool sucess;
	wchar_t *result;
	wchar_t *error;
};

struct ScanResult
{
	bool sucess;
	wchar_t *error;
	bool isMalware;
	wchar_t *name;
	double malwareScore;
	wchar_t *path;
};

typedef ActionResult (*LoadFn)(bool force);
typedef ActionResult (*UnloadFn)();
typedef ScanResult (*ScanFn)(const wchar_t *filepath, const wchar_t *scanId);
typedef ActionResult (*ScanAsStringFn)(const wchar_t *filepath, const wchar_t *scanId);
typedef ScanResult *(*ScanFolderFn)(const wchar_t *folderPath, const wchar_t *scanId);
typedef ActionResult (*ScanFolderAsStringFn)(const wchar_t *folderPath, const wchar_t *scanId);
typedef ActionResult (*CancelScanFn)(const wchar_t *scanIdOrPath);
typedef ActionResult (*CancelAllScansFn)();
typedef ActionResult (*CheckUpdatesFn)(bool loadDBAfterUpdate);
typedef ActionResult (*GetSettingsFn)();
typedef bool (*LoggingFn)(bool enableLogging);
typedef wchar_t *(*BaseFolderFn)(const wchar_t *baseFolder);
typedef wchar_t *(*VersionFn)();

#endif // _XVNENG_H
