using System.Runtime.InteropServices;
using System.Text.Json;

namespace DictateUI;

// Host the original application on a dedicated STA, keeping the existing WinUI/engine message contract.
internal static class EmbeddedApp
{
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate void PathCall(nint path);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate void VoidCall();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int IntCall();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int RunCall([MarshalAs(UnmanagedType.LPUTF8Str)] string command, nint flags);

    private static T Api<T>(nint library, string name) where T : Delegate =>
        Marshal.GetDelegateForFunctionPointer<T>(NativeLibrary.GetExport(library, name));

    public static void StartInstalled(string pipe, Action<int> completed)
    {
        var home = Path.Combine(AppContext.BaseDirectory, "_internal", "python");
        var source = Path.Combine(AppContext.BaseDirectory, "_internal", "engine");
        var args = Environment.GetCommandLineArgs();
        args[0] = Environment.ProcessPath ?? Path.Combine(AppContext.BaseDirectory, "Dictate.exe");
        var testDir = File.Exists(Path.Combine(AppContext.BaseDirectory, "Dictate-isolated-test.marker")) ? Directory.GetParent(AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar))!.FullName : "";
        var thread = new Thread(() =>
        {
            try
            {
                var native = NativeLibrary.Load(Path.Combine(home, "python312.dll"));
                foreach (string flag in new[] { "Py_IsolatedFlag", "Py_IgnoreEnvironmentFlag", "Py_NoUserSiteDirectory", "Py_DontWriteBytecodeFlag" })
                    Marshal.WriteInt32(NativeLibrary.GetExport(native, flag), 1);
                Api<PathCall>(native, "Py_SetPythonHome")(Marshal.StringToHGlobalUni(home));
                Api<VoidCall>(native, "Py_Initialize")();
                var command = "import sys\nsys.path.insert(0, " + JsonSerializer.Serialize(source) + ")\n" +
                    "import installed_host\ninstalled_host.run(" + JsonSerializer.Serialize(pipe) + ", " +
                    JsonSerializer.Serialize(args) + ", " + JsonSerializer.Serialize(testDir) + ")";
                int rc = Api<RunCall>(native, "PyRun_SimpleStringFlags")(command, 0);
                App.Note("embedded Python event loop returned");
                // Finalize on the same STA that owns the interpreter. Leaving
                // Python and PySide loaded until Windows DLL detach can hang
                // shutdown and hold the installer mutex indefinitely.
                int finalized = Api<IntCall>(native, "Py_FinalizeEx")();
                App.Note($"embedded Python finalized: {finalized}");
                completed(rc == 0 && finalized == 0 ? 0 : 1);
            }
            catch (Exception ex)
            {
                App.Log("Installed embedded engine", ex);
                completed(1);
            }
        }) { IsBackground = true, Name = "Dictate engine" };
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
    }

    public static void Start(string pipe)
    {
        var source = Environment.GetEnvironmentVariable("DICTATE_FULL_SOURCE");
        var home = Environment.GetEnvironmentVariable("DICTATE_PYHOME");
        var site = Environment.GetEnvironmentVariable("DICTATE_FULL_SITE");
        if (string.IsNullOrEmpty(source) || string.IsNullOrEmpty(home) || string.IsNullOrEmpty(site))
            throw new InvalidOperationException("The Dictate test environment is incomplete.");

        Environment.SetEnvironmentVariable("DICTATE_FULL_PIPE", pipe);
        var thread = new Thread(() =>
        {
            try
            {
                var native = NativeLibrary.Load(Path.Combine(home, "python312.dll"));
                // CPython needs the wide string for the lifetime of the interpreter.
                Api<PathCall>(native, "Py_SetPythonHome")(Marshal.StringToHGlobalUni(home));
                Api<VoidCall>(native, "Py_Initialize")();

                var command = "import os, sys, site\n" +
                    "os.environ['DICTATE_FULL_PIPE'] = " + JsonSerializer.Serialize(pipe) + "\n" +
                    "sys.path.insert(0, " + JsonSerializer.Serialize(source) + ")\n" +
                    "site.addsitedir(" + JsonSerializer.Serialize(site) + ")\n" +
                    "import full_preview\nfull_preview.run()";
                int rc = Api<RunCall>(native, "PyRun_SimpleStringFlags")(command, 0);
                if (rc != 0) throw new InvalidOperationException("The embedded production engine did not stop cleanly.");
                App.Note("embedded engine exited");
            }
            catch (Exception ex) { App.Log("Embedded production engine", ex); }
        }) { IsBackground = true, Name = "Dictate engine" };
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
    }
}