using System.Numerics;
using System.Runtime.CompilerServices;
using Microsoft.UI.Composition;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Animation;

namespace DictateUI;

// Motion for the welcome popup, matching what the Settings pages do. Everything here is off when Windows animations are
// off or a contrast theme is on, and nothing depends on an animation finishing.
internal static class Motion
{
    private static readonly UISettingsWatcher SystemSettings = new();
    private static readonly Windows.UI.ViewManagement.AccessibilitySettings Accessibility = new();

    internal static bool Enabled => SystemSettings.AnimationsEnabled && !Accessibility.HighContrast &&
        Environment.GetEnvironmentVariable("DICTATE_DESIGN_NO_MOTION") != "1";

    // The Settings page entrance: each row fades and rises into place, one shortly after the other.
    internal static void Enter(IReadOnlyList<UIElement> items)
    {
        if (!Enabled || items.Count == 0) return;
        const float fromY = 16;
        var compositor = CompositionTarget.GetCompositorForCurrentThread();
        var ease = compositor.CreateCubicBezierEasingFunction(new Vector2(.33f, 1), new Vector2(.68f, 1));
        var batch = compositor.CreateScopedBatch(CompositionBatchTypes.Animation);
        var running = new List<(UIElement Item, ICompositionAnimationBase Fade, ICompositionAnimationBase Slide)>();
        for (int i = 0; i < items.Count; i++)
        {
            var item = items[i];
            item.Opacity = 0;
            item.Translation = new Vector3(0, fromY, 0);
            var fade = compositor.CreateScalarKeyFrameAnimation();
            fade.Target = "Opacity";
            fade.InsertKeyFrame(0, 0);
            fade.InsertKeyFrame(1, 1, ease);
            var slide = compositor.CreateVector3KeyFrameAnimation();
            slide.Target = "Translation";
            slide.InsertKeyFrame(0, new Vector3(0, fromY, 0));
            slide.InsertKeyFrame(1, Vector3.Zero, ease);
            fade.Duration = slide.Duration = TimeSpan.FromMilliseconds(320);
            fade.DelayTime = slide.DelayTime = TimeSpan.FromMilliseconds(i * 40);
            fade.DelayBehavior = slide.DelayBehavior = AnimationDelayBehavior.SetInitialValueBeforeDelay;
            running.Add((item, fade, slide));
            item.StartAnimation(fade);
            item.StartAnimation(slide);
        }
        batch.End();
        batch.Completed += (_, _) =>
        {
            foreach (var (item, fade, slide) in running)
            {
                item.StopAnimation(fade);
                item.StopAnimation(slide);
                item.Opacity = 1;
                item.Translation = Vector3.Zero;
            }
        };
    }

    private sealed class Row { public bool Shown; public Storyboard Board; }
    private static readonly ConditionalWeakTable<FrameworkElement, Row> Rows = new();

    // Opens or closes a row by its height, so the popup grows and shrinks smoothly instead of jumping.
    internal static void Reveal(FrameworkElement element, bool show, bool animate)
    {
        var row = Rows.GetValue(element, e => new Row { Shown = e.Visibility == Visibility.Visible });
        if (row.Shown == show) return;
        row.Shown = show;
        row.Board?.Stop();
        row.Board = null;
        element.Height = double.NaN;
        element.Opacity = 1;
        var target = show ? Visibility.Visible : Visibility.Collapsed;
        if (!animate || !Enabled) { element.Visibility = target; return; }
        if (show) { element.Visibility = Visibility.Visible; element.UpdateLayout(); }
        double full = element.ActualHeight;
        if (full <= 0) { element.Visibility = target; return; }

        var length = new Duration(TimeSpan.FromMilliseconds(show ? 220 : 160));
        var height = new DoubleAnimation
        {
            From = show ? 0 : full, To = show ? full : 0, Duration = length, EnableDependentAnimation = true,
            EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut },
        };
        var fade = new DoubleAnimation { From = show ? 0 : 1, To = show ? 1 : 0, Duration = length };
        Storyboard.SetTarget(height, element);
        Storyboard.SetTargetProperty(height, "Height");
        Storyboard.SetTarget(fade, element);
        Storyboard.SetTargetProperty(fade, "Opacity");
        var board = new Storyboard();
        board.Children.Add(height);
        board.Children.Add(fade);
        board.Completed += (_, _) =>
        {
            if (row.Board != board) return;
            row.Board = null;
            board.Stop();
            element.Visibility = target;
        };
        row.Board = board;
        board.Begin();
    }
}
