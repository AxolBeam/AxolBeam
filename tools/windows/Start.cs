using System;
using System.IO;
using System.Diagnostics;
using System.Drawing;
using System.Windows.Forms;
using System.Globalization;
[assembly: System.Reflection.AssemblyProduct("AxolBeam")]
[assembly: System.Reflection.AssemblyFileVersion("0.1.0.2")]
[assembly: System.Reflection.AssemblyInformationalVersion("0.1.0-beta.2")]
class Start {
    static readonly string root = AppDomain.CurrentDomain.BaseDirectory;
    static readonly bool de = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "de";
    static ProcessStartInfo Command(string mode) {
        return new ProcessStartInfo(Path.Combine(root, @"runtime\pythonw.exe"), "-I -B runtime/bootstrap.py " + mode) {
            WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true
        };
    }
    static int Run(string mode) {
        using (var p = Process.Start(Command(mode))) { p.WaitForExit(); return p.ExitCode; }
    }
    static bool Download() {
        string prompt = de ? "AxolBeam benötigt einmalig etwa 275 MB für die Einrichtung. Jetzt herunterladen?" :
            "AxolBeam needs a one-time download of about 275 MB to finish setup. Download now?";
        if (MessageBox.Show(prompt,"AxolBeam",MessageBoxButtons.OKCancel,MessageBoxIcon.Information)!=DialogResult.OK) return false;
        using (var form = new Form()) {
            form.Text="AxolBeam";
            form.Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            form.StartPosition=FormStartPosition.CenterScreen;
            form.ClientSize=new Size(460,112);
            form.BackColor=Color.FromArgb(11,23,42); form.ForeColor=Color.White;
            form.FormBorderStyle=FormBorderStyle.FixedDialog; form.ControlBox=false;
            var text=new Label { Left=20, Top=18, Width=420, Height=42, Font=SystemFonts.MessageBoxFont };
            var bar=new ProgressBar { Left=20, Top=70, Width=420, Height=12, Style=ProgressBarStyle.Marquee };
            form.Controls.Add(text); form.Controls.Add(bar);
            bool ok=false;
            form.Shown+=async delegate {
                try {
                    var cmd=Command("prepare");
                    cmd.FileName=Path.Combine(root,@"runtime\python.exe");
                    cmd.RedirectStandardOutput=true;
                    cmd.RedirectStandardError=true;
                    using(var p=Process.Start(cmd)) {
                        p.BeginErrorReadLine();
                        string line;
                        while((line=await p.StandardOutput.ReadLineAsync())!=null)
                            text.Text=(de?"AxolBeam wird vorbereitet":"Preparing AxolBeam")+"   "+line.Split(' ')[0];
                        p.WaitForExit(); ok=p.ExitCode==0;
                    }
                } catch { ok=false; }
                form.Close();
            };
            form.ShowDialog();
            if(!ok) throw new IOException();
            return true;
        }
    }
    [STAThread]
    static int Main(string[] args) {
        bool test=args.Length==1 && args[0]=="--smoke-test";
        try {
            if(test) return Run("test");
            Application.EnableVisualStyles();
            if(Run("check")!=0 && !Download()) return 1;
            var app=Command("app");
            string local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if(String.IsNullOrEmpty(local)) return 1;
            string mode=File.Exists(Path.Combine(root,"Uninstall.exe")) ? "Installed" : "Portable";
#if ISOLATED_PROFILE
            mode = "Desktop";
#endif
            app.EnvironmentVariables["AXOLBEAM_CONFIG"]=Path.Combine(local,"AxolBeam",mode);
            if(args.Length==1 && File.Exists(args[0])) app.Arguments+=" \""+Path.GetFullPath(args[0])+"\"";
            Process.Start(app);
            return 0;
        } catch {
            if(!test) MessageBox.Show(de?"Download oder Start fehlgeschlagen. Prüfe Internetverbindung und freien Speicher. Öffne AxolBeam erneut.":"Download or startup failed. Check internet access and free space, then reopen AxolBeam.","AxolBeam");
            return 1;
        }
    }
}
