using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace DictateUI;

public sealed partial class UpdatesPage : Page
{
    private bool _loading = true;

    public UpdatesPage()
    {
        InitializeComponent();
        LoadMode();
        InstallPolicy.Description = App.FullReview ? "This test build checks for updates but never installs them." : "Download only: install when you choose. Manual: check yourself. Off: no updates."; NotesRow.Description = $"Read the changes included with Dictate {App.Link.Version}.";
        _loading = false;
        Loaded += (_, _) =>
        {
            App.Link.StatusChanged -= ApplyStatus; App.Link.StatusChanged += ApplyStatus;
            App.Link.SettingsChanged -= OnSettingsChanged; App.Link.SettingsChanged += OnSettingsChanged;
            ApplyStatus();
        };
        Unloaded += (_, _) => { App.Link.StatusChanged -= ApplyStatus; App.Link.SettingsChanged -= OnSettingsChanged; };
        ActualThemeChanged += (_, _) => ApplyStatus();
        ApplyStatus();
    }

    private void OnSettingsChanged()
    {
        _loading = true;
        LoadMode();
        _loading = false;
        ApplyStatus();
    }

    private static Brush Res(string key) => (Brush)Application.Current.Resources[key];

    private void ApplyStatus()
    {
        var st = App.Link.Status;
        bool autoOn = App.Link.Settings.AutoUpdateEnabled;
        bool busy = st.Update is UpdateState.Checking or UpdateState.Downloading or UpdateState.Verifying or UpdateState.Installing;
        bool actionable = st.Update is UpdateState.Available or UpdateState.ReadyToRestart;
        UpdateButton.IsEnabled = autoOn && !busy && !(App.FullReview && actionable);

        StatusRow.Title = st.Update switch
        {
            UpdateState.Checking => "Checking for updates",
            UpdateState.UpToDate => "You're up to date",
            UpdateState.Available => "Update available",
            UpdateState.Downloading => "Downloading update",
            UpdateState.ReadyToRestart => "Restart to finish",
            UpdateState.Verifying => "Verifying update",
            UpdateState.Installing => "Restarting Dictate",
            UpdateState.Error => "Update needs attention",
            _ => !autoOn ? "Updates off" : st.LastChecked.HasValue ? "No update available" : "Not checked yet",
        };

        UpdateButton.Content = st.Update switch
        {
            UpdateState.Available => App.FullReview ? "Preview only" : "Download update",
            UpdateState.ReadyToRestart => "Restart Dictate",
            UpdateState.Verifying => "Verifying…",
            UpdateState.Installing => "Restarting…",
            UpdateState.Checking => "Checking…",
            UpdateState.Downloading => "Downloading…",
            _ => "Check for updates",
        };

        StatusRow.Description = st.Update switch
        {
            UpdateState.Checking => "Looking for a newer official release.",
            UpdateState.UpToDate => "Dictate is running the latest available version.",
            UpdateState.Available => st.UpdateDetail.Length > 0 ? $"{st.UpdateDetail}. Nothing downloads until you choose it." : "A newer version is ready to download when you choose.",
            UpdateState.Downloading => st.UpdateDetail.Length > 0 ? st.UpdateDetail : "Downloading the installer.",
            UpdateState.ReadyToRestart => "The update is downloaded and verified. Restart when you're ready.",
            UpdateState.Verifying => "Checking the installer before restart.",
            UpdateState.Installing => "Dictate is closing to install the update.",
            UpdateState.Error => st.UpdateDetail.Length > 0 ? st.UpdateDetail : "The update could not be completed.",
            _ => !autoOn ? "Dictate won't check GitHub automatically." : st.LastChecked.HasValue ? "The last check did not find a newer release." : "Check for new releases in Settings.",
        };

        UpdateBar.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
        if (busy)
        {
            bool known = st.Update == UpdateState.Downloading && st.UpdateProgress != null;
            UpdateBar.IsIndeterminate = !known;
            if (known) UpdateBar.Value = st.UpdateProgress.Value * 100;
        }

        if (App.FullReview && actionable)
            StatusRow.Description = st.UpdateDetail.Length > 0
                ? $"{st.UpdateDetail}. Installation is disabled in this test build."
                : "Installation is disabled in this test build.";
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(UpdateButton, (string)UpdateButton.Content);
        MetaText.Text =$"Version {App.Link.Version} · {LastChecked(st)}";
        ApplyIcon(st, autoOn);
    }

    private static string LastChecked(EngineStatus st)
    {
        if (st.LastChecked is not DateTime t) return "Not checked yet this session";
        string clock = t.ToString("h:mm tt");
        return t.Date == DateTime.Today ? $"Last checked today at {clock}" : $"Last checked {t:MMM dd} at {clock}";
    }

    // The glyph and its colour say the state; the words beside it say it too, so colour is never the only cue.
    private void ApplyIcon(EngineStatus st, bool autoOn)
    {
        string glyph = "";
        string brush = "AccentTextFillColorPrimaryBrush";
        switch (st.Update)
        {
            case UpdateState.UpToDate: glyph = ""; brush = "SystemFillColorSuccessBrush"; break;
            case UpdateState.Idle:
                if (autoOn) { glyph = ""; brush = "SystemFillColorSuccessBrush"; }
                else brush = "TextFillColorSecondaryBrush";
                break;
            case UpdateState.Available: glyph = ""; break;
            case UpdateState.ReadyToRestart: glyph = ""; break;
            case UpdateState.Error: glyph = ""; brush = "SystemFillColorCautionBrush"; break;
        }
        StatusIcon.Glyph = glyph;
        StatusIcon.Foreground = Res(brush);
    }

    private void OnUpdateClick(object sender, RoutedEventArgs e)
    {
        switch (App.Link.Status.Update)
        {
            case UpdateState.Available: App.Link.StartUpdate(); break;
            case UpdateState.ReadyToRestart: App.Link.RestartToInstall(); break;
            default: App.Link.CheckForUpdates(); break;
        }
    }

    private void LoadMode()
    {
        string mode = App.Link.Settings.AutoUpdateEnabled ? App.Link.Settings.UpdateMode : "off";
        for (int i = 0; i < ModeBox.Items.Count; i++)
            if (ModeBox.Items[i] is ComboBoxItem item && item.Tag is string tag && tag == mode)
            {
                ModeBox.SelectedIndex = i;
                break;
            }
    }

    private void OnModeChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading || ModeBox.SelectedItem is not ComboBoxItem item || item.Tag is not string mode) return;
        App.Link.Settings.UpdateMode = mode;
        App.Link.Settings.AutoUpdateEnabled = mode != "off";
        App.QueueSave();
        ApplyStatus();
    }

    private async void OnNotes(object sender, RoutedEventArgs e) => await WhatsNewDialog.ShowAsync(this);
}
