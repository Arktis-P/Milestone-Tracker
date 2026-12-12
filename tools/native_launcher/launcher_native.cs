using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

[assembly: AssemblyTitle("OOTP 27 Milestone Tracker")]
[assembly: AssemblyDescription("OOTP 27 Milestone Tracker Console-less Launcher")]
[assembly: AssemblyProduct("OOTP 27 Milestone Tracker")]
[assembly: AssemblyCompany("Arktis-P")]
[assembly: AssemblyVersion("0.1.0.6")]
[assembly: AssemblyFileVersion("0.1.0.6")]

internal static class LauncherProgram
{
    private const string AppTitle = "OOTP 27 Milestone Tracker";

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int MessageBoxW(IntPtr hWnd, string text, string caption, uint type);

    private static void ShowError(string message)
    {
        MessageBoxW(IntPtr.Zero, message, AppTitle, 0x00000010u);
    }

    private static string FindOnPath(string fileName)
    {
        string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
        foreach (string rawDir in pathEnv.Split(';'))
        {
            string dir = rawDir.Trim().Trim('"');
            if (string.IsNullOrEmpty(dir)) continue;
            try
            {
                string candidate = Path.Combine(dir, fileName);
                if (File.Exists(candidate)) return candidate;
            }
            catch
            {
            }
        }
        return null;
    }

    private static string FindWindowedPython(string repoDir)
    {
        string venvPythonW = Path.Combine(repoDir, ".venv", "Scripts", "pythonw.exe");
        if (File.Exists(venvPythonW)) return venvPythonW;

        string onPath = FindOnPath("pythonw.exe");
        if (!string.IsNullOrEmpty(onPath)) return onPath;

        onPath = FindOnPath("pyw.exe");
        if (!string.IsNullOrEmpty(onPath)) return onPath;

        string winPyw = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "pyw.exe");
        if (File.Exists(winPyw)) return winPyw;

        return null;
    }

    [STAThread]
    private static int Main(string[] args)
    {
        foreach (string arg in args)
        {
            if (string.Equals(arg, "--self-test", StringComparison.OrdinalIgnoreCase))
            {
                return 0;
            }
        }

        string selfExe = Assembly.GetExecutingAssembly().Location;
        string repoDir = Path.GetDirectoryName(selfExe);
        if (string.IsNullOrEmpty(repoDir))
        {
            ShowError("Could not locate the Milestone Tracker folder.");
            return 1;
        }

        string scriptPath = Path.Combine(repoDir, "launcher.pyw");
        if (!File.Exists(scriptPath))
        {
            ShowError("launcher.pyw was not found next to Milestone Tracker.exe.\n\nUse start_tracker.bat for diagnostics.");
            return 2;
        }

        string pythonW = FindWindowedPython(repoDir);
        if (string.IsNullOrEmpty(pythonW))
        {
            ShowError("Python windowed launcher (pythonw.exe / pyw.exe) was not found.\n\nPlease install Python 3.10+ or run start_tracker.bat for diagnostics.");
            return 3;
        }

        try
        {
            var psi = new ProcessStartInfo
            {
                FileName = pythonW,
                Arguments = "\"" + scriptPath + "\"",
                WorkingDirectory = repoDir,
                UseShellExecute = false,
                CreateNoWindow = true,
            };
            psi.EnvironmentVariables["OOTP_TRACKER_LAUNCHER_EXE"] = selfExe;
            Process.Start(psi);
            return 0;
        }
        catch (Exception ex)
        {
            ShowError("Milestone Tracker launcher could not be started.\n\n" + ex.Message + "\n\nRun start_tracker.bat for diagnostics.");
            return 5;
        }
    }
}
