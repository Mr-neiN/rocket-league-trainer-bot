// Rival-Setup.exe: a window around install.ps1, with all of Rival's files inside.
// build.ps1 compiles it with the C# compiler that is part of Windows (C# 5).
using System;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

class Setup : Form
{
    readonly string[] args;
    readonly string folder;
    readonly Label title = new Label(), text = new Label();
    readonly ProgressBar bar = new ProgressBar();
    readonly TextBox log = new TextBox();
    readonly CheckBox old = new CheckBox();
    readonly Button main = new Button(), details = new Button();
    readonly StringBuilder all = new StringBuilder();
    string problem, note;
    bool busy, done, removeOld;

    Setup(string[] args)
    {
        this.args = args;
        folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "adaptive-bot");
        for (int i = 0; i + 1 < args.Length; i++)
            if (args[i].Equals("-Folder", StringComparison.OrdinalIgnoreCase)) folder = Path.GetFullPath(args[i + 1]).TrimEnd('\\');

        Text = "Rival Setup";
        Font = new Font("Segoe UI", 10);
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(620, 370);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        title.SetBounds(24, 18, 572, 38);
        title.Font = new Font("Segoe UI Semibold", 15);
        text.SetBounds(24, 62, 572, 160);
        bar.SetBounds(24, 270, 572, 16);
        bar.Maximum = 5;
        bar.Visible = false;
        details.SetBounds(24, 316, 170, 34);
        details.Text = "Show &details";
        details.Visible = false;
        details.Click += delegate { ShowDetails(!log.Visible); };
        main.SetBounds(426, 316, 170, 34);
        main.Click += delegate { if (done) Open(); else Install(); };
        old.SetBounds(24, 236, 572, 70);
        old.CheckAlign = old.TextAlign = ContentAlignment.TopLeft;
        old.Checked = true;
        old.Visible = false;
        log.SetBounds(24, 370, 572, 210);
        log.Multiline = log.ReadOnly = true;
        log.ScrollBars = ScrollBars.Vertical;
        log.Font = new Font("Consolas", 9);
        log.Visible = false;
        log.AccessibleName = "Details";
        Controls.AddRange(new Control[] { title, text, old, bar, main, details, log });
        AcceptButton = main;

        bool update = File.Exists(Path.Combine(folder, @"src\rival.py"));
        title.Text = update ? "Update Rival" : "Install Rival";
        main.Text = update ? "&Update" : "&Install";
        text.Text = "Rival is an offline Rocket League bot that stays just a bit better than you.\n\n" + (update
            ? "Your progress is kept."
            : "This downloads up to 60 MB and needs 200 MB of disk space. That includes Python and RLBot, which Rival runs on.")
            + "\n\nFolder: " + Short(folder);
        Shown += delegate { var t = new Thread(LookForOld); t.IsBackground = true; t.Start(); };
        FormClosing += delegate(object o, FormClosingEventArgs e)
        {
            // Stopping half way would leave it broken until the next try.
            if (busy && e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = true;
                MessageBox.Show(this, "Rival is still being installed. Please wait until it is done.", Text);
            }
        };
    }

    void ShowDetails(bool on)
    {
        float scale = CurrentAutoScaleDimensions.Height / 96f;
        log.Visible = on;
        details.Text = on ? "Hide &details" : "Show &details";
        ClientSize = new Size(ClientSize.Width, (int)((on ? 600 : 370) * scale));
    }

    void LookForOld()
    {
        string found = "";
        int count = 0;
        try
        {
            Run("-ListOld", delegate(string line)
            {
                if (line == null || !line.StartsWith("OLD: ")) return;
                lock (all) { found += (count == 0 ? "" : ", ") + Short(line.Substring(5)); count++; }
            });
        }
        catch (Exception) { return; }  // installing works without it
        if (count > 0) BeginInvoke((Action)delegate
        {
            if (busy || done) return;
            old.Text = (count == 1 ? "Remove the older copy (its progress is kept):\n" : "Remove " + count + " older copies (their progress is kept):\n") + found;
            old.Visible = true;
        });
    }

    void Install()
    {
        busy = true;
        old.Visible = false;
        removeOld = old.Text != "" && old.Checked;
        problem = null;
        main.Enabled = false;
        bar.Value = 0;
        bar.Visible = details.Visible = true;
        title.Text = "Installing Rival";
        text.Text = "Getting ready ...";
        var t = new Thread(Work);
        t.IsBackground = true;
        t.Start();
    }

    void Work()
    {
        int code = 1;
        try { code = Run(removeOld ? "-RemoveOld" : "", Line); }
        catch (Exception e) { problem = e.Message; Line(e.ToString()); }
        try { File.WriteAllText(LogFile, all.ToString()); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        BeginInvoke((Action)delegate { Finish(code); });
    }

    // Unpacks the files, runs install.ps1 and hands on every line it says.
    int Run(string extra, Action<string> tell)
    {
        string place = Path.Combine(Path.GetTempPath(), "rival-setup-" + Guid.NewGuid().ToString("N").Substring(0, 8));
        try
        {
            using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("rival.zip"))
            using (var zip = new ZipArchive(s))
                zip.ExtractToDirectory(place);
            var command = new StringBuilder("-NoProfile -ExecutionPolicy Bypass -File " + Quote(Path.Combine(place, "install.ps1")));
            foreach (string a in args) command.Append(' ').Append(Quote(a));
            var info = new ProcessStartInfo("powershell.exe", command + " " + extra);
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.WorkingDirectory = Path.GetTempPath();
            info.RedirectStandardInput = info.RedirectStandardOutput = info.RedirectStandardError = true;
            info.StandardOutputEncoding = info.StandardErrorEncoding = Encoding.GetEncoding(CultureInfo.CurrentCulture.TextInfo.OEMCodePage);
            using (Process p = Process.Start(info))
            {
                p.StandardInput.Close();  // nobody can answer questions here
                p.OutputDataReceived += delegate(object o, DataReceivedEventArgs e) { tell(e.Data); };
                p.ErrorDataReceived += delegate(object o, DataReceivedEventArgs e) { tell(e.Data); };
                p.BeginOutputReadLine();
                p.BeginErrorReadLine();
                p.WaitForExit();
                return p.ExitCode;
            }
        }
        finally
        {
            try { if (Directory.Exists(place)) Directory.Delete(place, true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
    }

    static string LogFile { get { return Path.Combine(Path.GetTempPath(), "rival-setup.log"); } }

    void Line(string line)
    {
        if (line == null) return;
        line = Regex.Replace(line, @"\x1b\[[0-9;]*m", "").TrimEnd();
        lock (all) all.AppendLine(line);
        BeginInvoke((Action)delegate
        {
            log.AppendText(line + "\r\n");
            Match step = Regex.Match(line, @"^(\d)/5  (.+)$");
            if (step.Success)
            {
                bar.Value = int.Parse(step.Groups[1].Value) - 1;
                text.Text = Regex.Replace(step.Groups[2].Value, @"^Copying to .*", "Copying the files") + " ...\n\nThis can take a few minutes. You can keep using your PC.";
            }
            if (line.StartsWith("NOTE: ")) note = line.Substring(6);
            if (line.StartsWith("Not installed: ")) problem = line.Substring(15);
        });
    }

    void Finish(int code)
    {
        busy = false;
        main.Enabled = true;
        if (code == 0)
        {
            done = true;
            bar.Value = 5;
            title.Text = "Rival is installed";
            text.Text = "Its page opens in your browser. It shows what is left to set up in Rocket League, and starts the matches.\n\n" + (note ?? "Later you find it as \"Rival\" on your desktop.");
            main.Text = "&Open Rival";
            main.Focus();
        }
        else
        {
            bar.Visible = false;
            title.Text = "Rival was not installed";
            text.Text = (problem ?? "Something went wrong. The details say more.") + "\n\nThe details are below.";
            main.Text = "&Try again";
            ShowDetails(true);
        }
    }

    void Open()
    {
        var info = new ProcessStartInfo(Path.Combine(folder, @"venv\Scripts\pythonw.exe"), Quote(Path.Combine(folder, @"web\helper.py")) + " --open");
        info.UseShellExecute = false;
        info.WorkingDirectory = folder;
        try { Process.Start(info); Close(); }
        catch (Exception e) { MessageBox.Show(this, "Rival did not open: " + e.Message, Text); }
    }

    // A label drops a path that is too long for one line.
    static string Short(string path) { return path.Length <= 48 ? path : path.Substring(0, 3) + "..." + path.Substring(path.Length - 40); }

    static string Quote(string a) { return "\"" + a.Replace("\"", "") + "\""; }

    [DllImport("user32.dll")]
    static extern bool SetProcessDPIAware();

    [STAThread]
    static void Main(string[] args)
    {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new Setup(args));
    }
}
