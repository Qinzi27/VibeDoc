using System;
using System.Windows.Forms;

namespace VibeDocLauncher
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
            Application.ThreadException += (sender, args) =>
            {
                MessageBox.Show(
                    "VibeDoc 运行时发生未捕获异常：\r\n\r\n" + args.Exception.Message,
                    "VibeDoc",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
            };
            Application.Run(new MainForm());
        }
    }
}
