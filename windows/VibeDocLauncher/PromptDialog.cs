using System;
using System.Drawing;
using System.Windows.Forms;

namespace VibeDocLauncher
{
    /// <summary>
    /// 通用文本输入弹窗，用于承载前端非文件夹选择类的 window.prompt() 交互。
    /// </summary>
    internal sealed class PromptDialog : Form
    {
        private readonly TextBox _inputBox;

        private PromptDialog(string prompt, string defaultText)
        {
            Text = "VibeDoc";
            FormBorderStyle = FormBorderStyle.FixedDialog;
            StartPosition = FormStartPosition.CenterParent;
            MinimizeBox = false;
            MaximizeBox = false;
            ShowInTaskbar = false;
            AutoScaleMode = AutoScaleMode.Dpi;
            Font = new Font("Microsoft YaHei UI", 9.5f, FontStyle.Regular);
            ClientSize = new Size(420, 148);

            var label = new Label
            {
                Left = 18,
                Top = 16,
                Width = 384,
                Height = 40,
                Text = string.IsNullOrEmpty(prompt) ? "请输入内容：" : prompt,
                AutoEllipsis = true
            };

            _inputBox = new TextBox
            {
                Left = 18,
                Top = 62,
                Width = 384,
                Text = defaultText ?? string.Empty
            };

            var okButton = new Button
            {
                Text = "确定",
                DialogResult = DialogResult.OK,
                Left = 228,
                Top = 102,
                Width = 82,
                Height = 30
            };

            var cancelButton = new Button
            {
                Text = "取消",
                DialogResult = DialogResult.Cancel,
                Left = 320,
                Top = 102,
                Width = 82,
                Height = 30
            };

            Controls.Add(label);
            Controls.Add(_inputBox);
            Controls.Add(okButton);
            Controls.Add(cancelButton);

            AcceptButton = okButton;
            CancelButton = cancelButton;
        }

        public static string ShowPrompt(IWin32Window owner, string prompt, string defaultText)
        {
            using (var dlg = new PromptDialog(prompt, defaultText))
            {
                return dlg.ShowDialog(owner) == DialogResult.OK ? dlg._inputBox.Text : null;
            }
        }
    }
}
