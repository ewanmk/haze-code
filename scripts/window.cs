// Haze Code.exe: starts the app's server, and is its window. The app's files sit next to it in the same folder.
// The page draws its own header bar (ui/index.html), so the normal Windows title bar is removed here.
// It also hosts the browser pane: a second web view, laid over the space the page keeps free for it.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

[assembly: AssemblyTitle("Haze Code")]
[assembly: AssemblyProduct("Haze Code")]
[assembly: AssemblyDescription("Haze Code, an agentic coding harness for local models")]
[assembly: AssemblyCompany("Haze Code")]
[assembly: AssemblyCopyright("Haze Code")]
[assembly: AssemblyVersion("@VERSION@.0")]
[assembly: AssemblyFileVersion("@VERSION@.0")]

static class Program
{
    public static string Home, Dir, Url;
    public static int Port = 7870;

    [STAThread]
    static int Main()
    {
        try
        {
            string port = Environment.GetEnvironmentVariable("HAZE_PORT");
            if (!string.IsNullOrEmpty(port)) Port = int.Parse(port);
            bool first;
            using (var once = new Mutex(true, "HazeCode.Window." + Port, out first))
            {
                if (!first) { Win32.ShowExisting(); return 0; }
                Dir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
                Home = Environment.GetEnvironmentVariable("HAZE_HOME");
                if (string.IsNullOrEmpty(Home))
                    Home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Haze Code");
                Url = "http://127.0.0.1:" + Port + "/";
                foreach (string need in new[] { "runtime\\pythonw.exe", "haze", "ui", "window" })
                    if (!File.Exists(Path.Combine(Dir, need)) && !Directory.Exists(Path.Combine(Dir, need)))
                        throw new FileNotFoundException("The \"" + need + "\" part is missing. Keep Haze Code.exe inside its folder, and unzip the whole folder before you start it.");
                AppDomain.CurrentDomain.AssemblyResolve += (s, e) =>
                    e.Name.StartsWith("Microsoft.Web.WebView2.Core,") ? Assembly.LoadFrom(Path.Combine(Dir, "window", "Microsoft.Web.WebView2.Core.dll")) : null;
                Application.EnableVisualStyles();
                Show();
            }
            return 0;
        }
        catch (Exception e) { Fail(e.Message); return 1; }
    }

    // its own method, so nothing asks for the WebView2 library before the lines above say where it is
    static void Show() { Application.Run(new Shell()); }

    public static void Fail(string why)
    {
        MessageBox.Show("Haze Code couldn't start.\n\n" + why, "Haze Code", MessageBoxButtons.OK, MessageBoxIcon.Error);
    }

    /// Start the server, unless one is still finishing a task from a window that was closed.
    public static void StartServer()
    {
        string who = Ping();
        if (who == null)
        {
            var start = new ProcessStartInfo(Path.Combine(Dir, "runtime", "pythonw.exe"), "-m haze --window");
            start.UseShellExecute = false;
            start.WorkingDirectory = Dir;
            using (var p = Process.Start(start))
                for (int i = 0; (who = Ping()) == null; i++)
                {
                    if (p.HasExited || i > 600) throw new OperationCanceledException();    // it has shown why itself
                    Thread.Sleep(40);
                }
        }
        if (who.IndexOf(Dir.Replace("\\", "\\\\") + "\"", StringComparison.OrdinalIgnoreCase) < 0)
            throw new InvalidOperationException("Another copy of Haze Code is still finishing a task. Try again in a minute.");
    }

    static string Ping()
    {
        try
        {
            var r = (HttpWebRequest)WebRequest.Create(Url + "api/ping");
            r.Timeout = 1000; r.Proxy = null;
            using (var a = r.GetResponse()) using (var s = new StreamReader(a.GetResponseStream())) return s.ReadToEnd();
        }
        catch (WebException) { return null; }
    }
}

class Shell : Form
{
    CoreWebView2Environment env;
    CoreWebView2Controller view;                // the app's page
    CoreWebView2Controller pane;                // the browser pane, made the first time it is needed
    readonly Panel layer = new Panel { Visible = false };    // holds the pane: Windows would put a second web view under the first
    bool closing, asked;
    double zoom = 1;                            // the size setting
    string State { get { return Path.Combine(Program.Home, "window.txt"); } }

    public Shell()
    {
        Text = "Haze Code";                                         // the server finds this window by name
        Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location);
        BackColor = Color.FromArgb(0x13, 0x0e, 0x11);
        AutoScaleMode = AutoScaleMode.None;
        float k; using (var g = Graphics.FromHwnd(IntPtr.Zero)) k = g.DpiX / 96f;
        MinimumSize = new Size((int)(560 * k), (int)(480 * k));
        var area = Screen.PrimaryScreen.WorkingArea;
        var size = new Size(Math.Min(area.Width, (int)(1400 * k)), Math.Min(area.Height, (int)(900 * k)));
        var place = new Rectangle(area.X + (area.Width - size.Width) / 2, area.Y + (area.Height - size.Height) / 2, size.Width, size.Height);
        try
        {
            string[] v = File.ReadAllText(State).Split(' ');        // where it was last time, if that is still on a screen
            var last = new Rectangle(int.Parse(v[0]), int.Parse(v[1]), int.Parse(v[2]), int.Parse(v[3]));
            var bar = new Rectangle(last.X + 40, last.Y + 10, last.Width - 80, 20);
            foreach (var s in Screen.AllScreens) if (s.WorkingArea.IntersectsWith(bar)) place = last;
            if (v[4] == "max") WindowState = FormWindowState.Maximized;
            zoom = int.Parse(v[5]) / 100.0; BackColor = ColorTranslator.FromHtml(v[6]);     // the theme, before the page is there
        }
        catch (Exception) { }
        StartPosition = FormStartPosition.Manual;
        Bounds = place;
    }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        Win32.Prepare(Handle);
    }

    protected override async void OnLoad(EventArgs e)
    {
        base.OnLoad(e);
        await Open();
    }

    async Task Open()
    {
        try
        {
            CoreWebView2Environment.SetLoaderDllFolderPath(Path.Combine(Program.Dir, "window"));
            var server = Task.Run((Action)Program.StartServer);     // both at once: it opens sooner
            env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(Program.Home, "window"), null);
            view = await env.CreateCoreWebView2ControllerAsync(Handle);
            if (closing) return;
            view.DefaultBackgroundColor = BackColor;
            view.ZoomFactor = zoom;
            Fit();
            var web = view.CoreWebView2;
            web.Settings.AreBrowserAcceleratorKeysEnabled = false;  // no print, reload or address-bar shortcuts
            web.Settings.IsStatusBarEnabled = web.Settings.IsZoomControlEnabled = false;     // the size setting does the zooming
            web.Settings.IsNonClientRegionSupportEnabled = true;    // lets the header bar drag the window (app-region in app.css)
            web.Settings.IsPasswordAutosaveEnabled = web.Settings.IsGeneralAutofillEnabled = false;
            web.WebMessageReceived += (s, m) => { if (m.Source.StartsWith(Program.Url)) Do(m.TryGetWebMessageAsString()); };
            web.NewWindowRequested += (s, w) => { w.Handled = true; OpenOutside(w.Uri); };
            web.NavigationStarting += (s, n) => { if (!n.Uri.StartsWith(Program.Url)) { n.Cancel = true; OpenOutside(n.Uri); } };
            web.NavigationCompleted += (s, n) => { Tell(); view.MoveFocus(CoreWebView2MoveFocusReason.Programmatic); };
            await server;
            if (closing) return;
            web.Navigate(Program.Url);
        }
        catch (OperationCanceledException) { Close(); }
        catch (WebView2RuntimeNotFoundException)
        {
            Program.Fail("It needs Microsoft Edge WebView2, which normally comes with Windows 11.\nYou can get it from https://developer.microsoft.com/microsoft-edge/webview2");
            Close();
        }
        catch (Exception x) { if (closing) return; Program.Fail(x.Message); Close(); }     // not when closed while starting
    }

    static void OpenOutside(string uri)
    {
        if (uri.StartsWith("https://") || uri.StartsWith("http://")) Process.Start(uri);
    }

    /// Requests from the page: the header bar's buttons, and "pane" commands with their parts separated by tabs.
    void Do(string what)
    {
        if (what == "min") WindowState = FormWindowState.Minimized;
        else if (what == "max") WindowState = WindowState == FormWindowState.Maximized ? FormWindowState.Normal : FormWindowState.Maximized;
        else if (what == "close") Later(Close);
        else if (what == "quit") Later(() => { asked = true; Close(); });
        else if (what == "stay") asked = false;
        else if (what == "top") Win32.Grab(Handle, 12);             // HTTOP: resize from the top edge
        else if (what.StartsWith("look\t"))                        // size in percent and background colour
        {
            var v = what.Split('\t');
            view.ZoomFactor = zoom = int.Parse(v[1]) / 100.0;
            view.DefaultBackgroundColor = BackColor = ColorTranslator.FromHtml(v[2]);
        }
        else if (what.StartsWith("pane\t")) Pane(what.Split(new[] { '\t' }, 5));
    }

    /// After the current event is over: a web view must not be closed from inside one of its own events.
    void Later(Action act) { BeginInvoke(act); }

    // ---- browser pane ----

    async void Pane(string[] a)
    {
        string id = a.Length > 2 ? a[2] : "";
        try
        {
            if (pane == null)
            {
                if (a[1] == "hide") return;
                var o = env.CreateCoreWebView2ControllerOptions();
                o.ProfileName = "browser";                          // its own cookies and storage, apart from the app's page
                if (!Controls.Contains(layer)) Controls.Add(layer);
                var made = await env.CreateCoreWebView2ControllerAsync(layer.Handle, o);
                if (closing || pane != null) { made.Close(); if (closing) return; }
                else { pane = made; Prepare(pane.CoreWebView2); }
            }
            var web = pane.CoreWebView2;
            if (a[1] == "place")
            {
                string[] r = a[2].Split(' ');
                layer.Bounds = new Rectangle(int.Parse(r[0]), int.Parse(r[1]), int.Parse(r[2]), int.Parse(r[3]));
                pane.Bounds = layer.ClientRectangle;
                pane.IsVisible = layer.Visible = true;
                layer.BringToFront();
            }
            else if (a[1] == "hide") pane.IsVisible = layer.Visible = false;
            else if (a[1] == "back") web.GoBack();
            else if (a[1] == "forward") web.GoForward();
            else if (a[1] == "reload") web.Reload();
            else if (a[1] == "devtools") web.OpenDevToolsWindow();
            else if (a[1] == "cdp")                                 // id, method, parameters as JSON
            {
                string result = await web.CallDevToolsProtocolMethodAsync(a[3], a[4]);
                Send("{\"pane\":\"reply\",\"id\":" + Quote(id) + ",\"result\":" + result + "}");
            }
        }
        catch (Exception x)
        {
            if (!closing) Send("{\"pane\":\"reply\",\"id\":" + Quote(id) + ",\"error\":" + Quote(x.Message) + "}");
        }
    }

    void Prepare(CoreWebView2 web)
    {
        web.Settings.IsPasswordAutosaveEnabled = web.Settings.IsGeneralAutofillEnabled = false;
        web.Settings.AreDefaultScriptDialogsEnabled = false;        // an alert() would freeze the page for the model
        web.Settings.AreHostObjectsAllowed = web.Settings.IsWebMessageEnabled = false;      // web pages can't talk to this window
        web.NavigationStarting += (s, n) => { if (Own(n.Uri)) n.Cancel = true; };
        web.FrameNavigationStarting += (s, n) => { if (Own(n.Uri)) n.Cancel = true; };
        web.NewWindowRequested += (s, w) => { w.Handled = true; if (!Own(w.Uri)) web.Navigate(w.Uri); };
        web.DownloadStarting += (s, d) => { d.Cancel = true; };
        web.PermissionRequested += (s, q) => { q.State = CoreWebView2PermissionState.Deny; };   // camera, location and so on
        EventHandler<object> changed = (s, e) => Send("{\"pane\":\"at\",\"url\":" + Quote(web.Source) + ",\"title\":" + Quote(web.DocumentTitle)
            + ",\"back\":" + (web.CanGoBack ? "true" : "false") + ",\"forward\":" + (web.CanGoForward ? "true" : "false") + "}");
        web.HistoryChanged += changed; web.DocumentTitleChanged += changed;
        web.NavigationStarting += (s, n) => Send("{\"pane\":\"loading\",\"on\":true}");
        web.NavigationCompleted += (s, n) => { changed(s, n); Send("{\"pane\":\"loading\",\"on\":false}"); };
        foreach (string ev in new[] { "Runtime.consoleAPICalled", "Runtime.exceptionThrown", "Log.entryAdded" })
        {
            string name = ev;
            web.GetDevToolsProtocolEventReceiver(name).DevToolsProtocolEventReceived += (s, e) =>
                Send("{\"pane\":\"log\",\"event\":" + Quote(name) + ",\"data\":" + e.ParameterObjectAsJson + "}");
        }
        var on = web.CallDevToolsProtocolMethodAsync("Runtime.enable", "{}"); on = web.CallDevToolsProtocolMethodAsync("Log.enable", "{}");
    }

    /// The app's own address: a page in the pane must never get to press Haze Code's buttons.
    static bool Own(string uri)
    {
        Uri u;
        return Uri.TryCreate(uri, UriKind.Absolute, out u) && u.IsLoopback && !u.IsFile && u.Port >= Program.Port && u.Port <= Program.Port + 2;
    }

    void Send(string json) { if (view != null) view.CoreWebView2.PostWebMessageAsJson(json); }

    static string Quote(string s)
    {
        var b = new System.Text.StringBuilder("\"");
        foreach (char c in s ?? "")
            if (c == '"' || c == '\\') b.Append('\\').Append(c);
            else if (c < ' ') b.Append("\\u").Append(((int)c).ToString("x4"));
            else b.Append(c);
        return b.Append('"').ToString();
    }

    /// Windows remembers the size to go back to. Forms would work it out again with a title bar added,
    /// and the window would grow every time it is restored.
    protected override void SetBoundsCore(int x, int y, int width, int height, BoundsSpecified which)
    {
        if (!IsHandleCreated) base.SetBoundsCore(x, y, width, height, which);
    }

    void Fit() { if (view != null) view.Bounds = ClientRectangle; }

    void Tell()
    {
        if (view != null) view.CoreWebView2.ExecuteScriptAsync(
            "document.documentElement.classList.toggle('maxed'," + (WindowState == FormWindowState.Maximized ? "true" : "false") + ")");
    }

    protected override void OnResize(EventArgs e)
    {
        base.OnResize(e);
        if (view == null) return;
        view.IsVisible = WindowState != FormWindowState.Minimized;  // stops all drawing while minimized
        if (view.IsVisible) { Fit(); Tell(); }
    }

    /// The window itself has nothing to type into, so it always hands the keyboard to the page.
    protected override void OnGotFocus(EventArgs e)
    {
        base.OnGotFocus(e);
        if (view != null && WindowState != FormWindowState.Minimized) view.MoveFocus(CoreWebView2MoveFocusReason.Programmatic);
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        // The page answers "quit" at once, or asks first when a task is still running. Closing a second time always works.
        if (view != null && !asked && e.CloseReason == CloseReason.UserClosing && view.CoreWebView2.Source.StartsWith(Program.Url))
        {
            asked = e.Cancel = true;
            Send("{\"closing\":true}");
            return;
        }
        base.OnFormClosing(e);
        if (e.Cancel) return;
        var b = Win32.NormalPlace(Handle);
        try { File.WriteAllText(State, string.Join(" ", b.Left, b.Top, b.Right - b.Left, b.Bottom - b.Top, WindowState == FormWindowState.Maximized ? "max" : "normal",
            (int)Math.Round(zoom * 100), ColorTranslator.ToHtml(Color.FromArgb(BackColor.ToArgb())))); }
        catch (IOException) { }
        // Forget the web views before closing them: closing one hands the keyboard back to this window, and
        // OnGotFocus would then talk to a view that is already half gone.
        closing = true;
        var gone = new[] { pane, view };
        pane = view = null;
        foreach (var v in gone) if (v != null) v.Close();
    }

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == 0x83 && m.WParam != IntPtr.Zero)               // WM_NCCALCSIZE: keep the side borders, drop the title bar
        {
            int top = Marshal.ReadInt32(m.LParam, 4);
            base.WndProc(ref m);
            Marshal.WriteInt32(m.LParam, 4, top + (Win32.IsZoomed(Handle) ? Win32.Frame(Handle) : 0));
            return;
        }
        if (m.Msg == 0x02E0)                                        // WM_DPICHANGED: moved to a screen with other scaling
        {
            var r = (Win32.RECT)Marshal.PtrToStructure(m.LParam, typeof(Win32.RECT));
            Win32.SetWindowPos(Handle, IntPtr.Zero, r.Left, r.Top, r.Right - r.Left, r.Bottom - r.Top, 0x14);
            return;
        }
        base.WndProc(ref m);
        if (m.Msg != 0x03) return;                                  // WM_MOVE
        if (view != null) view.NotifyParentWindowPositionChanged();
        if (pane != null) pane.NotifyParentWindowPositionChanged();
    }
}

static class Win32
{
    public struct RECT { public int Left, Top, Right, Bottom; }

    [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr h);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int t, uint flags);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int how);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool ReleaseCapture();
    [DllImport("user32.dll")] static extern IntPtr SendMessage(IntPtr h, int m, IntPtr w, IntPtr l);
    [DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr h);
    [DllImport("user32.dll")] static extern int GetSystemMetricsForDpi(int which, uint dpi);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern bool SetProp(IntPtr h, string name, IntPtr value);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr GetProp(IntPtr h, string name);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string cls, string title);
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr h, int which, ref int value, int size);

    struct PLACE { public int Length, Flags, Show; public Point Min, Max; public RECT Normal; }
    [DllImport("user32.dll")] static extern bool GetWindowPlacement(IntPtr h, ref PLACE p);

    public static RECT NormalPlace(IntPtr h)
    {
        var p = new PLACE(); p.Length = Marshal.SizeOf(p);
        GetWindowPlacement(h, ref p);
        return p.Normal;
    }

    public static int Frame(IntPtr h) { uint d = GetDpiForWindow(h); return GetSystemMetricsForDpi(33, d) + GetSystemMetricsForDpi(92, d); }

    public static void Grab(IntPtr h, int part) { ReleaseCapture(); SendMessage(h, 0xA1, (IntPtr)part, IntPtr.Zero); }

    public static void Prepare(IntPtr h)
    {
        SetProp(h, "HazeCode", (IntPtr)1);
        int dark = 1, edge = 0x003a2c4a;                            // 0x00BBGGRR
        DwmSetWindowAttribute(h, 20, ref dark, 4);
        DwmSetWindowAttribute(h, 34, ref edge, 4);
        SetWindowPos(h, IntPtr.Zero, 0, 0, 0, 0, 0x37);             // apply the frame change
    }

    public static void ShowExisting()
    {
        for (IntPtr h = IntPtr.Zero; (h = FindWindowEx(IntPtr.Zero, h, null, "Haze Code")) != IntPtr.Zero;)
            if (GetProp(h, "HazeCode") != IntPtr.Zero)
            {
                if (IsIconic(h)) ShowWindow(h, 9);
                SetForegroundWindow(h);
                return;
            }
    }
}
