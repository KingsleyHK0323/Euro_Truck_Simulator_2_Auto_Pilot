// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
using System.Windows;

namespace ETS2AP.Ui;

public partial class App : Application
{
    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        if (ConnectorUninstaller.IsHelperInvocation(e.Args))
        {
            ShutdownMode = ShutdownMode.OnExplicitShutdown;
            Shutdown(ConnectorUninstaller.RunElevatedHelper(e.Args));
            return;
        }
        if (ConnectorInstaller.IsHelperInvocation(e.Args))
        {
            ShutdownMode = ShutdownMode.OnExplicitShutdown;
            Shutdown(ConnectorInstaller.RunElevatedHelper(e.Args));
            return;
        }

        MainWindow = new MainWindow();
        MainWindow.Show();
    }
}
