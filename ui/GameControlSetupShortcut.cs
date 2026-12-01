// Edited by: OpenAI-Codex_Responsible: Source_Code
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Threading;
using ETS2AP.Ui.Resources;

namespace ETS2AP.Ui;

public partial class MainWindow
{
    private void InitializeGameControlSetup()
    {
        var action = new Button { Content = Strings.GameSetupAction, Padding = new Thickness(12, 6, 12, 6) };
        var panel = new Window
        {
            Content = action, ShowActivated = false, ShowInTaskbar = false, Topmost = true,
            SizeToContent = SizeToContent.WidthAndHeight, ResizeMode = ResizeMode.NoResize,
            WindowStyle = WindowStyle.None, Focusable = false
        };
        panel.SourceInitialized += (_, _) =>
            HwndSource.FromHwnd(new WindowInteropHelper(panel).Handle)?.AddHook(KeepGameFocus);
        long gameInstance = 0;
        long visibleUntil = 0;
        bool checking = false, shortcutHeld = false;
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(150) };

        void StartCheck()
        {
            if (checking || _isClosing || _installingConnector || !TryGetSetupGame(out _, out long instance) ||
                instance != gameInstance) return;
            checking = true;
            visibleUntil = Environment.TickCount64 + 6000;
            action.Content = Strings.GameSetupChecking;
            if (!HasCurrentGameControlConnection())
                RestartPythonService();
        }

        action.Click += (_, _) => StartCheck();
        timer.Tick += (_, _) =>
        {
            if (_isClosing || !TryGetSetupGame(out nint hwnd, out long instance))
            {
                if (panel.IsVisible) panel.Hide();
                shortcutHeld = false;
                return;
            }
            long now = Environment.TickCount64;
            if (instance != gameInstance)
            {
                gameInstance = instance;
                visibleUntil = now + 12000;
                checking = false;
                action.Content = Strings.GameSetupAction;
            }
            bool shortcut = (GetAsyncKeyState(0x11) & GetAsyncKeyState(0x10) &
                             GetAsyncKeyState(0x78) & 0x8000) != 0;
            if (shortcut && !shortcutHeld) StartCheck();
            shortcutHeld = shortcut;
            if (checking && HasCurrentGameControlConnection())
            {
                checking = false;
                visibleUntil = now + 3500;
                action.Content = Strings.GameSetupRegistered;
                AddActivity(Strings.GameSetupRegistered);
            }
            if (checking && now >= visibleUntil)
            {
                checking = false;
                visibleUntil = now + 4500;
                action.Content = Strings.GameSetupMissing;
                AddActivity(Strings.GameSetupMissing);
            }
            if (now >= visibleUntil || !GetWindowRect(hwnd, out SetupRect rect))
            {
                if (panel.IsVisible) panel.Hide();
                return;
            }
            if (!panel.IsVisible) panel.Show();
            SetWindowPos(new WindowInteropHelper(panel).Handle, 0, rect.Left + 20, rect.Top + 48,
                         0, 0, 0x0015); // Preserve size, z-order and foreground activation.
        };
        SourceInitialized += (_, _) => timer.Start();
        Closed += (_, _) => { timer.Stop(); panel.Close(); };
    }

    private bool HasCurrentGameControlConnection() =>
        !_generationClosed && !_tokenFault && !_statusExpired &&
        _latestStatus is { HasAgreedVersion: true, Control.Connection: "connected" } status &&
        IsStatusFresh(status);

    private static nint KeepGameFocus(nint hwnd, int message, nint wParam, nint lParam, ref bool handled)
    {
        if (message != 0x0021) return 0; // WM_MOUSEACTIVATE
        handled = true;
        return 3; // MA_NOACTIVATE: deliver the click without activating the panel.
    }

    private bool TryGetSetupGame(out nint hwnd, out long instance)
    {
        hwnd = GetForegroundWindow();
        instance = 0;
        if (hwnd == 0 || string.IsNullOrWhiteSpace(_preferences.GameFolder) ||
            GetWindowThreadProcessId(hwnd, out uint pid) == 0 || pid == 0 || pid > int.MaxValue)
            return false;
        try
        {
            using var process = Process.GetProcessById((int)pid);
            if (!string.Equals(process.ProcessName, "eurotrucks2", StringComparison.OrdinalIgnoreCase))
                return false;
            string expected = Path.GetFullPath(Path.Combine(_preferences.GameFolder, "bin", "win_x64", "eurotrucks2.exe"));
            if (!string.Equals(process.MainModule?.FileName, expected, StringComparison.OrdinalIgnoreCase))
                return false;
            instance = process.StartTime.ToUniversalTime().Ticks;
            return true;
        }
        catch (Exception error) when (error is ArgumentException or Win32Exception or
            InvalidOperationException or IOException or UnauthorizedAccessException or NotSupportedException)
        {
            return false;
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct SetupRect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] private static extern nint GetForegroundWindow();
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(nint hwnd, out uint pid);
    [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] private static extern bool GetWindowRect(nint hwnd, out SetupRect rect);
    [DllImport("user32.dll")] private static extern bool SetWindowPos(nint hwnd, nint after, int x, int y, int w, int h, uint flags);
}
