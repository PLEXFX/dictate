using System.Text.RegularExpressions;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media.Animation;
using Microsoft.UI.Xaml.Media.Imaging;

namespace DictateUI;

// Everything inside the welcome popup. The engine decides Processing and model for this PC and starts the download;
// this only shows it, lets it be changed, and runs the microphone's level bar while the popup is open.
public sealed partial class WelcomePanel : UserControl
{
    private readonly PipeLink _link;
    private bool _loading = true, _expanded, _open, _micsReady, _entered;

    internal WelcomePanel(PipeLink link)
    {
        _link = link;
        InitializeComponent();
        KeyText.Text = HotkeyText.Format(S.PttKey);
        AppIcon.Source = new BitmapImage(new Uri(Path.Combine(AppContext.BaseDirectory, "Assets", "dictate-32.png")));
        Meter.FeedbackChanged += feedback => MicRow.Description = feedback switch
        {
            MicFeedback.TooLoud => "Too loud. Turn the mic down.",
            MicFeedback.Heard => "Sounds good.",
            _ => "Speak to check the level.",
        };
        Loaded += (_, _) => PlayEntrance();
        DeviceBox.Items.Add(new ComboBoxItem { Content = "CPU", Tag = "cpu" });
        DeviceBox.Items.Add(new ComboBoxItem { Content = "GPU (NVIDIA)", Tag = "cuda" });
        foreach (var (id, name, _) in Settings.Models)
            ModelBox.Items.Add(new ComboBoxItem { Content = name, Tag = id });
        MicBox.ItemsSource = new[] { new InputDevice(S.InputDevice ?? "", "Windows default") };
        MicBox.SelectedIndex = 0;
    }

    private Settings S => _link.Settings;

    internal string Microphone => (MicBox.SelectedItem as InputDevice)?.Key ?? "";

    private void PlayEntrance()
    {
        if (_entered) return;
        _entered = true;
        var items = new List<UIElement> { Header };
        items.AddRange(Rows.Children.Where(row => row.Visibility == Visibility.Visible));
        Motion.Enter(items);
    }

    internal async Task StartAsync()
    {
        _open = true;
        _link.StatusChanged += Apply;
        _link.SettingsChanged += Load;
        Load();
        var devices = new List<InputDevice> { new("", "Windows default") };
        try { devices.AddRange(await _link.GetInputDevicesAsync()); }
        catch (Exception ex) { App.Log("Enumerate welcome microphones", ex); }
        if (!_open) return;
        var chosen = S.InputDevice ?? "";
        _loading = true;
        MicBox.ItemsSource = devices;
        MicBox.SelectedValue = chosen;
        if (MicBox.SelectedIndex < 0) MicBox.SelectedIndex = 0;
        _loading = false;
        _micsReady = true;
        StartMeter();
    }

    // Safe to call twice: the popup closing and the window closing can both get here.
    internal void Stop()
    {
        if (!_open) return;
        _open = false;
        _link.StatusChanged -= Apply;
        _link.SettingsChanged -= Load;
        _link.StopLiveMeter();
        Meter.Reset();
    }

    private void StartMeter()
    {
        MicError.Visibility = Visibility.Collapsed;
        Meter.Reset();
        _link.StartLiveMeter(Microphone,
            Meter.SetPeak,
            problem => { MicError.Text = problem; MicError.Visibility = Visibility.Visible; });
    }

    private void Load()
    {
        _loading = true;
        DeviceBox.SelectedIndex = S.Device == "cuda" ? 1 : 0;
        ModelBox.SelectedIndex = Math.Max(0, Array.FindIndex(Settings.Models, m => m.Id == S.ModelSize));
        _loading = false;
        Apply();
    }

    private void Apply()
    {
        var st = _link.Status;
        _loading = true;
        MarkRecommended(ModelBox, S.Device == "cuda" ? st.RecommendedCuda : st.RecommendedCpu);
        _loading = false;
        ((ComboBoxItem)DeviceBox.Items[1]).IsEnabled = st.HasCuda && st.GpuReady;

        var part = st.HasCuda && st.GpuName.Length > 0 ? ShortName(st.GpuName) : ShortName(st.CpuName);
        var model = Settings.Models.FirstOrDefault(m => m.Id == S.ModelSize).Name;
        FoundRow.Description = $"{(part.Length > 0 ? part + ": " : "")}{(S.Device == "cuda" ? "GPU" : "CPU")}, {model}";

        // A card under 3 GB would not be used, so there is nothing to offer it.
        bool usable = st.VramMb == 0 || Math.Round(st.VramMb / 1024.0) >= 3;
        bool missing = st.HasCuda && !st.GpuReady && usable;
        Show(GpuRow, missing || st.GpuDownloading);
        GpuButton.IsEnabled = !st.GpuDownloading;
        GpuButton.Content = st.GpuDownloading ? "Downloading" : st.GpuError.Length > 0 ? "Try again" : "Download";
        GpuRow.Description = st.GpuDownloading
            ? $"Downloading {(int)((st.GpuProgress ?? 0) * 100)}%."
            : st.GpuError.Length > 0 ? st.GpuError : "Needed to use your graphics card. About 550 MB.";
        GpuBar.Visibility = st.GpuDownloading ? Visibility.Visible : Visibility.Collapsed;
        GpuBar.Value = (st.GpuProgress ?? 0) * 100;

        bool downloading = st.ModelBusy && st.ModelProgress != null;
        Show(DownloadRow, downloading);
        if (downloading)
        {
            DownloadBar.Value = st.ModelProgress.Value * 100;
            DownloadRow.Description = S.ModelSize is "medium.en" or "large-v3-turbo"
                ? $"{st.ModelDetail}. You can finish now and dictate with Small until it arrives."
                : st.ModelDetail;
        }
    }

    // Rows that come and go slide open; before the popup is on screen they are simply set.
    private void Show(FrameworkElement row, bool visible) => Motion.Reveal(row, visible, _entered);

    // "NVIDIA GeForce RTX 4070 SUPER" becomes "RTX 4070 SUPER"; "AMD Ryzen 7 9700X 8-Core Processor" becomes "Ryzen 7 9700X".
    private static string ShortName(string name) =>
        Regex.Replace(Regex.Replace(name, @"\(R\)|\(TM\)|@.*$|\b\d+-Core Processor\b|\b(NVIDIA|GeForce|AMD|Intel|CPU)\b", ""), @"\s+", " ").Trim();

    internal static void MarkRecommended(ComboBox box, string recommended)
    {
        bool changed = false;
        foreach (ComboBoxItem item in box.Items)
        {
            var id = (string)item.Tag;
            var name = Settings.Models.First(m => m.Id == id).Name;
            var label = id == recommended ? $"{name} (Recommended)" : name;
            if ((string)item.Content == label) continue;
            item.Content = label;
            changed = true;
        }
        // A closed ComboBox keeps a copy of the old text until the selection is set again.
        var selected = box.SelectedIndex;
        if (!changed || selected < 0) return;
        box.SelectedIndex = -1;
        box.SelectedIndex = selected;
    }

    private void OnChange(object sender, RoutedEventArgs e)
    {
        _expanded = !_expanded;
        Show(DeviceRow, _expanded);
        Show(ModelRow, _expanded);
        ChangeText.Text = _expanded ? "Hide" : "Change";
        double angle = _expanded ? 180 : 0;
        if (!Motion.Enabled) { ChevronTurn.Angle = angle; return; }
        var turn = new DoubleAnimation
        {
            To = angle, Duration = new Duration(TimeSpan.FromMilliseconds(200)),
            EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut },
        };
        Storyboard.SetTarget(turn, ChevronTurn);
        Storyboard.SetTargetProperty(turn, "Angle");
        var board = new Storyboard();
        board.Children.Add(turn);
        board.Begin();
    }

    private void OnMicChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading || !_micsReady || MicBox.SelectedItem is not InputDevice device) return;
        S.InputDevice = device.Key;
        App.QueueSave();
        StartMeter();
    }

    private void OnDeviceChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading || DeviceBox.SelectedItem is not ComboBoxItem item) return;
        S.Device = (string)item.Tag;
        App.QueueSave(); // the engine answers with that device's model, unless one was picked
        Apply();
    }

    private void OnModelChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading || ModelBox.SelectedItem is not ComboBoxItem item) return;
        S.ModelSize = (string)item.Tag;
        App.QueueSave();
        Apply();
    }

    private void OnGpuDownload(object sender, RoutedEventArgs e)
    {
        S.Device = "cuda"; // asking for the files is asking for the GPU
        _link.SaveSettings(S.Clamped());
        _link.StartGpuDownload();
        Load();
    }
}
