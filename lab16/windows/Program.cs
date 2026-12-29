using System;
using System.Drawing;
using System.IO;
using System.Net.Http;
using System.Reflection;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace FlyGram;

sealed class Desktop : Form
{
    private const string Origin = "http://127.0.0.1:18086";
    private const string Title = "FlyGram Desktop";
    private readonly WebView2 view = new() { Dock = DockStyle.Fill, DefaultBackgroundColor = Color.FromArgb(16,25,35) };
    private readonly HttpClient client = new(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
        { Timeout = TimeSpan.FromSeconds(4), MaxResponseContentBufferSize = 65536 };
    private bool connecting, failedLoad, welcome = true;
    private string html = "";

    [STAThread]
    static void Main()
    {
        ApplicationConfiguration.Initialize();
        Application.Run(new Desktop());
    }

    private Desktop()
    {
        Text = Title;
        StartPosition = FormStartPosition.CenterScreen;
        MinimumSize = new Size(520, 540);
        ClientSize = new Size(1080, 720);
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Controls.Add(view);
        FormClosed += (_, _) => client.Dispose();
        Shown += async (_, _) =>
        {
            try { await Initialize(); }
            catch (Exception ex)
            {
                if (IsDisposed) return;
                string reason = ex is WebView2RuntimeNotFoundException
                    ? "Установите Microsoft Edge WebView2 Runtime с сайта Microsoft."
                    : "Не удалось открыть окно FlyGram. Проверьте WebView2 и доступ к папке профиля.";
                MessageBox.Show(reason, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
                Close();
            }
        };
    }

    private static bool Local(string url) =>
        Uri.TryCreate(url, UriKind.Absolute, out var uri) && uri.GetLeftPart(UriPartial.Authority) == Origin;

    private async Task Initialize()
    {
        var assembly = Assembly.GetExecutingAssembly();
        using var page = new StreamReader(assembly.GetManifestResourceStream("welcome")!);
        using var logo = assembly.GetManifestResourceStream("logo")!;
        using var bytes = new MemoryStream();
        logo.CopyTo(bytes);
        html = page.ReadToEnd().Replace("LOGO_DATA", Convert.ToBase64String(bytes.ToArray()));
        var profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "FlyGram", "Lab16", "Profile");
        var env = await CoreWebView2Environment.CreateAsync(null, profile);
        if (IsDisposed) return;
        await view.EnsureCoreWebView2Async(env);
        var core = view.CoreWebView2;
        core.Settings.AreHostObjectsAllowed = false;
        core.Settings.IsStatusBarEnabled = false;
        core.Settings.IsPasswordAutosaveEnabled = false;
        core.Settings.IsGeneralAutofillEnabled = false;
        core.NewWindowRequested += (_, e) => e.Handled = true;
        core.NavigationStarting += (_, e) =>
        {
            if (!(welcome ? e.Uri == "about:blank" || e.Uri.StartsWith("data:text/html", StringComparison.Ordinal) : Local(e.Uri)))
                e.Cancel = true;
        };
        core.WebMessageReceived += async (_, e) =>
        {
            if (welcome && e.WebMessageAsJson == "\"retry\"") await Connect();
        };
        core.NavigationCompleted += async (_, e) =>
        {
            if (IsDisposed || e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled) return;
            if (welcome)
            {
                if (failedLoad) Status("Не удалось открыть FlyGram", false);
                else if (e.IsSuccess) await Connect();
            }
            else if (!e.IsSuccess || e.HttpStatusCode >= 400)
            {
                failedLoad = true;
                welcome = true;
                core.NavigateToString(html);
            }
            else Text = Title + " · FlyGram";
        };
        core.NavigateToString(html);
    }

    private void Status(string text, bool busy)
    {
        if (IsDisposed) return;
        Text = Title + " · " + text;
        view.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new { text, busy }));
    }

    private async Task Connect()
    {
        if (connecting || IsDisposed) return;
        connecting = true;
        Status("Проверяем подключение…", true);
        try
        {
            using var info = JsonDocument.Parse(await client.GetStringAsync(Origin + "/owpengram/server-info"));
            var root = info.RootElement;
            if (root.GetProperty("name").GetString() != "FlyGram" || root.GetProperty("dc_id").GetInt32() != 2 ||
                !(await client.GetStringAsync(Origin + "/")).Contains("<title>FlyGram Web"))
            {
                Status("На этом порту другой сервер", false);
                return;
            }
            if (IsDisposed) return;
            welcome = false;
            view.CoreWebView2.Navigate(Origin + "/");
        }
        catch (Exception ex) when (ex is HttpRequestException or OperationCanceledException)
        {
            Status("Сервер недоступен", false);
        }
        catch (Exception ex) when (ex is JsonException or InvalidOperationException or System.Collections.Generic.KeyNotFoundException or FormatException)
        {
            Status("Неверный ответ сервера", false);
        }
        finally { connecting = false; }
    }
}
