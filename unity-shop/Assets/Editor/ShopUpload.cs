using System;
using System.Diagnostics;
using System.IO;
using UnityEditor;
using UnityEngine;
using Debug = UnityEngine.Debug;

// The developer enables delivery by placing the two uploader settings in UserSettings/.env.
// Spawn one short-lived transfer per completed manifest, outside Unity's main thread.
[InitializeOnLoad]
internal static class ShopUpload
{
    static readonly string Project = Path.GetDirectoryName(Application.dataPath);
    static readonly string Manifest = Path.Combine(Project, "Exports", "shop", "manifest.json");
    static readonly string Settings = Path.Combine(Project, "UserSettings", ".env");
    static Process transfer;
    static long sending, delivered;
    static double nextCheck;

    static ShopUpload()
    {
        if (Application.isBatchMode) return;
        EditorApplication.update += Tick;
    }

    static void Tick()
    {
        if (EditorApplication.timeSinceStartup < nextCheck) return;
        nextCheck = EditorApplication.timeSinceStartup + 2;
        if (transfer != null)
        {
            if (!transfer.HasExited) return;
            if (transfer.ExitCode == 0) delivered = sending;
            else
            {
                Debug.LogWarning("Tracky 전송 대기. 연결과 UserSettings/.env를 확인하세요.");
                nextCheck += 30;
            }
            transfer.Dispose();
            transfer = null;
            return;
        }
        if (!File.Exists(Settings) || !File.Exists(Manifest)) return;
        long modified = File.GetLastWriteTimeUtc(Manifest).Ticks;
        if (modified == delivered) return;
        var start = new ProcessStartInfo
        {
            FileName = Environment.GetEnvironmentVariable("TRACKY_PYTHON") ??
                       (Application.platform == RuntimePlatform.WindowsEditor ? "python" : "python3"),
            WorkingDirectory = Path.GetDirectoryName(Project),
            Arguments = "unity_transfer.py \"" + Project + "\" --once",
            UseShellExecute = false,
            CreateNoWindow = true
        };
        start.EnvironmentVariables["TRACKY_ENV_FILE"] = Settings;
        try
        {
            sending = modified;
            transfer = Process.Start(start);
        }
        catch (System.ComponentModel.Win32Exception)
        {
            Debug.LogWarning("Tracky 전송에 필요한 Python 3 실행 파일을 찾을 수 없습니다.");
            nextCheck += 30;
        }
    }
}
