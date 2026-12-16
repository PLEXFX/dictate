using System.Numerics;
using Microsoft.UI;
using Microsoft.UI.Composition;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Animation;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.UI.Xaml.Navigation;
using Windows.Graphics;
using WinRT.Interop;

namespace DictateUI;

public sealed partial class SettingsWindow : Window
{
    private static readonly Dictionary<string, Type> Pages = new()
    {
        ["dictation"] = typeof(DictationPage),
        ["activity"] = typeof(ActivityPage),
        ["appearance"] = typeof(AppearancePage),
        ["updates"] = typeof(UpdatesPage),
        ["privacy"] = typeof(PrivacyPage),
    };

    private string _chipTarget = "updates";
    private string _chipAction = "";

    private readonly bool _exitOnClose;
    private readonly Windows.UI.ViewManagement.AccessibilitySettings _accessibility = new();
    private int _entryToken;
    private long _lastPageSwitch;
    private readonly List<(UIElement Item, ICompositionAnimationBase Fade, ICompositionAnimationBase Slide)> _pageEntry = new();
    private readonly UISettingsWatcher _motionSettings = new();

    // exitOnClose is true only in the demo, where this is the one window. Under the engine, closing Settings just closes
    // the window; the tray icon and the bar stay.
    public SettingsWindow(bool exitOnClose = false)
    {
        _exitOnClose = exitOnClose;
        InitializeComponent();
        Title = "Dictate settings";
        SystemBackdrop = new MicaBackdrop();
        ExtendsContentIntoTitleBar = true;
        SetTitleBar(TitleBar);

        TitleIcon.Source = new BitmapImage(new Uri(Path.Combine(AppContext.BaseDirectory, "Assets", "dictate-32.png")));
        try { AppWindow.SetIcon(Path.Combine(AppContext.BaseDirectory, "Assets", "dictate.ico")); } catch { }

        PlaceWindow();
        VersionText.Text = $"Version {App.Link.Version}";
        ApplyTheme();
        App.ThemeModeChanged += ApplyTheme;
        App.Link.StatusChanged += RefreshChip;
        App.Link.FocusRequested += BringToFront;
        App.Link.SettingsChanged += OnSettingsChanged;
        RefreshChip();

        if (App.Demo) BuildDemoMenu();

        ContentFrame.Navigated += OnPageNavigated;
        ContentFrame.NavigationFailed += (_, e) => { App.Log("Navigation", e.Exception); e.Handled = true; };
        Nav.SelectedItem = Nav.MenuItems[0];
        Closed += OnClosed;
    }

    private void OnSettingsChanged() { ApplyTheme(); RefreshChip(); }

    private void OnClosed(object sender, WindowEventArgs args)
    {
        // This window can come and go while the program keeps running, so it must not leave handlers behind.
        StopPageEntry();
        App.ThemeModeChanged -= ApplyTheme;
        App.Link.StatusChanged -= RefreshChip;
        App.Link.FocusRequested -= BringToFront;
        App.Link.SettingsChanged -= OnSettingsChanged;
        if (_exitOnClose) Environment.Exit(0);
    }

    // 860 x 740 logical pixels, kept on the screen, never smaller than 760 x 540.
    private void PlaceWindow()
    {
        double scale = Native.GetDpiForWindow(WindowNative.GetWindowHandle(this)) / 96.0;
        var area = DisplayArea.GetFromWindowId(AppWindow.Id, DisplayAreaFallback.Primary).WorkArea;
        int w = Math.Min((int)(860 * scale), area.Width - 40);
        int h = Math.Min((int)(740 * scale), area.Height - 40);
        AppWindow.MoveAndResize(new RectInt32(area.X + (area.Width - w) / 2, area.Y + (area.Height - h) / 2, w, h));
        if (AppWindow.Presenter is OverlappedPresenter p)
        {
            p.PreferredMinimumWidth = (int)(760 * scale);
            p.PreferredMinimumHeight = (int)(540 * scale);
        }
    }

    private void ApplyTheme()
    {
        var mode = App.Link.Settings.ThemeMode;
        Root.RequestedTheme = mode switch { "light" => ElementTheme.Light, "dark" => ElementTheme.Dark, _ => ElementTheme.Default };
        AppWindow.TitleBar.PreferredTheme = mode switch { "light" => TitleBarTheme.Light, "dark" => TitleBarTheme.Dark, _ => TitleBarTheme.UseDefaultAppMode };
    }

    private void OnNavSelectionChanged(NavigationView sender, NavigationViewSelectionChangedEventArgs args)
    {
        if (args.SelectedItem is NavigationViewItem item) Show((string)item.Tag);
    }

    private void StopPageEntry()
    {
        ++_entryToken;
        foreach (var (item, fade, slide) in _pageEntry)
        {
            try { item.StopAnimation(fade); item.StopAnimation(slide); } catch { }
            item.Opacity = 1;
            item.Translation = Vector3.Zero;
        }
        _pageEntry.Clear();
    }

    // The rail and page chrome stay still. A section heading enters in the same slot as the card below it.
    private static void CollectPageEntry(object content, Style headingStyle, List<(UIElement Element, int Slot)> elements, ref int cardSlot)
    {
        if (content is UIElement { Visibility: Visibility.Collapsed }) return;
        switch (content)
        {
            case SettingsGroup group:
                elements.Add((group, cardSlot++));
                break;
            case TextBlock heading when ReferenceEquals(heading.Style, headingStyle):
                elements.Add((heading, cardSlot));
                break;
            case Page page: CollectPageEntry(page.Content, headingStyle, elements, ref cardSlot); break;
            case ScrollViewer scroll: CollectPageEntry(scroll.Content, headingStyle, elements, ref cardSlot); break;
            case Panel panel:
                foreach (var child in panel.Children) CollectPageEntry(child, headingStyle, elements, ref cardSlot);
                break;
            case ContentControl control: CollectPageEntry(control.Content, headingStyle, elements, ref cardSlot); break;
            case Border border: CollectPageEntry(border.Child, headingStyle, elements, ref cardSlot); break;
        }
    }

    private void OnPageNavigated(object sender, NavigationEventArgs e)
    {
        StopPageEntry();
        long now = System.Diagnostics.Stopwatch.GetTimestamp();
        bool rapid = _lastPageSwitch != 0 && System.Diagnostics.Stopwatch.GetElapsedTime(_lastPageSwitch, now).TotalMilliseconds < 220;
        _lastPageSwitch = now;
        if (rapid)
        {
            // Rapid selections should show their final layout immediately rather than restarting the card entrances.
            App.Note($"settings page {e.SourcePageType.Name}: rapid settled theme {Root.RequestedTheme}");
            return;
        }
        var reduce = !_motionSettings.AnimationsEnabled || _accessibility.HighContrast ||
            Environment.GetEnvironmentVariable("DICTATE_DESIGN_NO_MOTION") == "1";
        if (reduce) { App.Note($"settings page {e.SourcePageType.Name}: motion off theme {Root.RequestedTheme}"); return; }

        var items = new List<(UIElement Element, int Slot)>();
        int cardSlots = 0; CollectPageEntry(e.Content, (Style)Application.Current.Resources["SectionStyle"], items, ref cardSlots);
        // Vocabulary is a utility list, not settings cards, so don't make its rows shift.
        if (items.Count == 0) { App.Note($"settings page {e.SourcePageType.Name}: no cards theme {Root.RequestedTheme}"); return; }

        const int durationMs = 320, staggerMs = 28, maxDelayMs = 300;
        const float fromY = 32;
        int token = _entryToken;
        int step = cardSlots > 1 ? Math.Min(staggerMs, maxDelayMs / (cardSlots - 1)) : 0;
        App.Note($"settings page {e.SourcePageType.Name}: cards {cardSlots} / headings {items.Count - cardSlots} / from {fromY} / step {step} / duration {durationMs} theme {Root.RequestedTheme}");
        try
        {
            var compositor = CompositionTarget.GetCompositorForCurrentThread();
            var ease = compositor.CreateCubicBezierEasingFunction(new Vector2(.33f, 1), new Vector2(.68f, 1));
            var batch = compositor.CreateScopedBatch(CompositionBatchTypes.Animation);
            for (int i = 0; i < items.Count; i++)
            {
                var (item, slot) = items[i];
                item.Opacity = 0;
                item.Translation = new Vector3(0, fromY, 0);
                var delay = TimeSpan.FromMilliseconds(slot * step);
                var length = TimeSpan.FromMilliseconds(durationMs);
                var fade = compositor.CreateScalarKeyFrameAnimation();
                fade.Target = "Opacity";
                fade.InsertKeyFrame(0, 0);
                fade.InsertKeyFrame(1, 1, ease);
                fade.Duration = length;
                fade.DelayTime = delay;
                fade.DelayBehavior = AnimationDelayBehavior.SetInitialValueBeforeDelay;
                var slide = compositor.CreateVector3KeyFrameAnimation();
                slide.Target = "Translation";
                slide.InsertKeyFrame(0, new Vector3(0, fromY, 0));
                slide.InsertKeyFrame(1, Vector3.Zero, ease);
                slide.Duration = length;
                slide.DelayTime = delay;
                slide.DelayBehavior = AnimationDelayBehavior.SetInitialValueBeforeDelay;
                _pageEntry.Add((item, fade, slide));
                item.StartAnimation(fade);
                item.StartAnimation(slide);
            }
            batch.End();
            batch.Completed += (_, _) => { if (token == _entryToken) StopPageEntry(); };
        }
        catch (Exception ex) { StopPageEntry(); App.Log("Settings entry animation", ex); }
    }

    // Clicking the rail item you are already on still leaves a sub-page (Words I use) and returns to the main page.
    private void OnNavItemInvoked(NavigationView sender, NavigationViewItemInvokedEventArgs args)
    {
        if (args.InvokedItemContainer?.Tag is string tag) Show(tag);
    }

    private void Show(string section)
    {
        if (Pages.TryGetValue(section, out var page) && ContentFrame.CurrentSourcePageType != page)
            ContentFrame.Navigate(page, null, new SuppressNavigationTransitionInfo());
    }

    // Settings was asked for while this window is already open.
    public void BringToFront()
    {
        if (AppWindow.Presenter is OverlappedPresenter p && p.State == OverlappedPresenterState.Minimized) p.Restore();
        Activate();
    }

    public void GoTo(string section)
    {
        foreach (NavigationViewItem item in Nav.MenuItems)
            if ((string)item.Tag == section) { Nav.SelectedItem = item; return; }
    }

    // --- the rail footer ---

    private void RefreshChip()
    {
        var s = App.Link.Status;
        string title = "", detail = "", glyph = "", tone = "accent", target = "updates", action = "";
        double? progress = null;
        bool active = false, show = true;

        var busy = new List<(int Order, string Title, string Detail, double? Progress, string Target)>();
        if (s.ModelLoading)
            busy.Add((1, "Downloading model", s.ModelProgress is double mp ? $"{ModelName()} · {(int)(mp * 100)}%" : $"Preparing {ModelName()}", s.ModelProgress, "dictation"));
        if (s.GpuDownloading)
            busy.Add((2, "Installing GPU support", s.GpuProgress is double gp ? $"GPU acceleration · {(int)(gp * 100)}%" : "GPU acceleration · Working", s.GpuProgress, "dictation"));
        switch (s.Update)
        {
            case UpdateState.Checking: busy.Add((0, "Checking for updates", "Connecting to GitHub", null, "updates")); break;
            case UpdateState.Downloading: busy.Add((0, "Downloading update", s.UpdateProgress is double up ? $"Dictate · {(int)(up * 100)}%" : "Preparing download", s.UpdateProgress, "updates")); break;
            case UpdateState.Verifying: busy.Add((0, "Finishing update", "Verifying before restart", null, "updates")); break;
            case UpdateState.Installing: busy.Add((0, "Restarting Dictate", "Installing verified update", null, "updates")); break;
        }

        if (busy.Count > 0)
        {
            var first = busy.OrderBy(b => b.Order).First();
            title = first.Title;
            detail = first.Detail + (busy.Count > 1 ? $" · +{busy.Count - 1}" : "");
            progress = first.Progress;
            target = first.Target;
            active = true;
        }
        else if (s.Update == UpdateState.ReadyToRestart)
        {
            title = "Restart Dictate"; detail = "Update verified and ready"; glyph = ""; action = "restart";
        }
        else if (s.Update == UpdateState.Available)
        {
            title = "Update available"; detail = "Click to download"; glyph = ""; action = "download";
        }
        else if (s.Update == UpdateState.Error)
        {
            title = "Needs attention"; detail = string.IsNullOrEmpty(s.UpdateDetail) ? "Open Updates for details" : s.UpdateDetail;
            glyph = ""; tone = "caution";
        }
        else if (s.HasCuda && !s.GpuReady)
        {
            title = "GPU available"; detail = "Set up acceleration"; glyph = ""; target = "dictation";
        }
        else show = false;

        Chip.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        if (!show) return;
        _chipTarget = target;
        _chipAction = action;
        ChipTitle.Text = title;
        ChipDetail.Text = detail;
        ChipDetail.Visibility = string.IsNullOrEmpty(detail) ? Visibility.Collapsed : Visibility.Visible;
        ChipIcon.Glyph = glyph;
        ChipIcon.Foreground = tone == "caution"
            ? (Brush)Application.Current.Resources["SystemFillColorCautionBrush"]
            : (Brush)Application.Current.Resources["AccentTextFillColorPrimaryBrush"];
        ChipBar.Visibility = active ? Visibility.Visible : Visibility.Collapsed;
        ChipBar.IsIndeterminate = active && progress == null;
        if (progress is double v) ChipBar.Value = v * 100;
        AutomationProperties_SetName(Chip, detail.Length > 0 ? $"{title}. {detail}" : title);
    }

    private static void AutomationProperties_SetName(DependencyObject o, string name) =>
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(o, name);

    private static string ModelName() =>
        Settings.Models.FirstOrDefault(m => m.Id == App.Link.Settings.ModelSize).Name ?? App.Link.Settings.ModelSize;

    private void OnChipClick(object sender, RoutedEventArgs e)
    {
        if (_chipAction == "download") { App.Link.StartUpdate(); return; }
        if (_chipAction == "restart") { App.Link.RestartToInstall(); return; }
        GoTo(_chipTarget);
    }

    internal async Task PresentOnboardingAsync(PipeLink pipe)
    {
        for (int i = 0; i < 100 && Root.XamlRoot == null; ++i)
            await Task.Delay(25);
        if (Root.XamlRoot == null) return;
        var mic = new ComboBox { Header = "Microphone", DisplayMemberPath = "Label", SelectedValuePath = "Key", MinWidth = 280 };
        var devices = new List<InputDevice> { new("", "Windows default") };
        mic.ItemsSource = devices;
        mic.SelectedIndex = 0;
        var body = new StackPanel { Spacing = 12, MaxWidth = 440 };
        body.Children.Add(new TextBlock
        {
            Text = $"Hold {HotkeyText.Format(App.Link.Settings.PttKey)} to talk. Dictate turns your voice into text on this PC.",
            TextWrapping = TextWrapping.Wrap,
        });
        body.Children.Add(mic);
        body.Children.Add(new TextBlock
        {
            Text = "Dictate downloads your speech model on first setup if it isn't already on this PC.",
            TextWrapping = TextWrapping.Wrap,
        });
        var dialog = new ContentDialog
        {
            XamlRoot = Root.XamlRoot, RequestedTheme = Root.ActualTheme,
            Title = "Welcome to Dictate", Content = body,
            PrimaryButtonText = "Start setup", CloseButtonText = "Later",
            DefaultButton = ContentDialogButton.Primary,
        };
        dialog.Opened += (_, _) => App.Note("Native welcome dialog opened");
        var showing = DialogRim.ShowAsync(dialog);
        try
        {
            devices.AddRange(await pipe.GetInputDevicesAsync());
            if (!showing.IsCompleted)
            {
                var selected = (mic.SelectedItem as InputDevice)?.Key ?? "";
                mic.ItemsSource = devices.ToArray();
                mic.SelectedValue = selected;
                if (mic.SelectedIndex < 0) mic.SelectedIndex = 0;
            }
        }
        catch (Exception ex) { App.Log("Enumerate welcome microphones", ex); }
        if (await showing == ContentDialogResult.Primary)
            pipe.CompleteOnboarding((mic.SelectedItem as InputDevice)?.Key ?? "");
    }

    internal async Task PresentUpdateDialogAsync(Action presented)
    {
        for (int i = 0; i < 100 && Root.XamlRoot == null; ++i)
            await Task.Delay(25);
        if (Root.XamlRoot != null)
            await WhatsNewDialog.ShowAsync(Root, presented);
    }

    internal void ShowQuietUpdateNotice(string version)
    {
        QuietUpdateNotice.Title = $"Updated to {version}";
        QuietUpdateNotice.IsOpen = true;
    }

    private async void OnQuietUpdateNotes(object sender, RoutedEventArgs e)
    {
        QuietUpdateNotice.IsOpen = false;
        await WhatsNewDialog.ShowAsync(Root);
    }

    private async void OnWhatsNew(object sender, RoutedEventArgs e) => await WhatsNewDialog.ShowAsync(Root);

    private async void OnGitHub(object sender, RoutedEventArgs e) =>
        await Windows.System.Launcher.LaunchUriAsync(new Uri("https://github.com/PLEXFX/dictate"));

    // --- made-up states, shown only in the demo run, so each look can be checked ---

    private void BuildDemoMenu()
    {
        var demo = (DemoLink)App.Link; // App.Demo is true only for the demo link
        DemoMenu.Visibility = Visibility.Visible;
        var flyout = new MenuFlyout();
        void Add(string text, Action act)
        {
            var item = new MenuFlyoutItem { Text = text };
            item.Click += (_, _) => act();
            flyout.Items.Add(item);
        }
        Add("Update: up to date", () => demo.SetUpdateState(UpdateState.UpToDate));
        Add("Update: available", () => demo.SetUpdateState(UpdateState.Available));
        Add("Update: downloading", () => demo.SetUpdateState(UpdateState.Downloading));
        Add("Update: ready to restart", () => demo.SetUpdateState(UpdateState.ReadyToRestart));
        Add("Update: error", () => demo.SetUpdateState(UpdateState.Error));
        Add("Update: idle", () => demo.SetUpdateState(UpdateState.Idle));
        flyout.Items.Add(new MenuFlyoutSeparator());
        Add("GPU: needs download", () => demo.SetGpu(true, false));
        Add("GPU: downloading", () => demo.SetGpu(true, false, true));
        Add("GPU: ready", () => demo.SetGpu(true, true));
        Add("GPU: none on this PC", () => demo.SetGpu(false, false));
        flyout.Items.Add(new MenuFlyoutSeparator());
        Add("Model download", () => demo.ShowModelDownload());
        flyout.Items.Add(new MenuFlyoutSeparator());
        Add("Bar: listening (made-up voice)", () => demo.BarListening());
        Add("Bar: locked recording (click to finish)", () => demo.BarLocked());
        Add("Bar: transcribing", () => demo.BarState("transcribing"));
        Add("Bar: loading", () => demo.BarState("loading"));
        Add("Bar: downloading 40%", () => demo.BarState("loading", "Downloading Small", 0.4));
        Add("Bar: inserted", () => demo.BarState("done"));
        Add("Bar: ready", () => demo.BarState("loaded", "Ready"));
        Add("Bar: error", () => demo.BarState("error", "No microphone detected."));
        Add("Bar: notice", () => demo.BarNotice("Ready. Hold F9 to talk.", "success", false));
        Add("Bar: update notice (click)", () => demo.BarNotice("Update 1.4.4 available. Click to open.", "info", true));
        Add("Bar: idle", () => demo.BarState("idle"));
        DemoMenu.Flyout = flyout;
    }
}
