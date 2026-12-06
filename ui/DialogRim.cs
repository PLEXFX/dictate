using System.Numerics;
using Microsoft.UI.Composition;
using Microsoft.UI.Input;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Hosting;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;

namespace DictateUI;

// A one-pixel pointer highlight for popups. Purely visual: WinUI still owns the dialog, focus and commands.
internal static class DialogRim
{
    internal static async Task<ContentDialogResult> ShowAsync(ContentDialog dialog)
    {
        Border surface = null;
        ShapeVisual visual = null;
        CompositionRoundedRectangleGeometry outline = null;
        CompositionRadialGradientBrush highlight = null;
        Visual prior = null;
        var accessibility = new Windows.UI.ViewManagement.AccessibilitySettings();

        void Resize()
        {
            if (surface is null || visual is null) return;
            var size = new Vector2((float)surface.ActualWidth, (float)surface.ActualHeight);
            visual.Size = size;
            outline.Size = Vector2.Max(Vector2.Zero, size - Vector2.One);
        }

        void Move(object sender, PointerRoutedEventArgs args)
        {
            if (surface is null || visual is null || accessibility.HighContrast ||
                args.Pointer.PointerDeviceType != PointerDeviceType.Mouse) return;
            var point = args.GetCurrentPoint(surface).Position;
            var nearest = Math.Min(Math.Min(point.X, point.Y),
                Math.Min(surface.ActualWidth - point.X, surface.ActualHeight - point.Y));
            if (nearest < 0 || nearest >= 64) { visual.Opacity = 0; return; }
            highlight.EllipseCenter = new Vector2((float)point.X, (float)point.Y);
            visual.Opacity = 1f;
        }

        void Exit(object sender, PointerRoutedEventArgs args)
        {
            if (surface is null || visual is null) return;
            var p = args.GetCurrentPoint(surface).Position;
            if (p.X <= 0 || p.Y <= 0 || p.X >= surface.ActualWidth || p.Y >= surface.ActualHeight)
                visual.Opacity = 0;
        }
        void Resized(object sender, SizeChangedEventArgs args) => Resize();
        var moved = new PointerEventHandler(Move);
        var exited = new PointerEventHandler(Exit);

        void Opened(ContentDialog sender, ContentDialogOpenedEventArgs args)
        {
            if (accessibility.HighContrast) return;
            try
            {
                surface = FindPanel(sender);
                if (surface is null) return;
                prior = ElementCompositionPreview.GetElementChildVisual(surface);
                if (prior is not null) { surface = null; return; }
                var compositor = CompositionTarget.GetCompositorForCurrentThread();
                var dark = surface.ActualTheme == ElementTheme.Dark;
                byte channel = dark ? (byte)255 : (byte)37;
                byte alpha = dark ? (byte)168 : (byte)118;
                highlight = compositor.CreateRadialGradientBrush();
                highlight.MappingMode = CompositionMappingMode.Absolute;
                highlight.EllipseRadius = new Vector2(64);
                highlight.ColorStops.Add(compositor.CreateColorGradientStop(0, Windows.UI.Color.FromArgb(alpha, channel, channel, channel)));
                highlight.ColorStops.Add(compositor.CreateColorGradientStop(1, Windows.UI.Color.FromArgb(0, channel, channel, channel)));
                outline = compositor.CreateRoundedRectangleGeometry();
                outline.Offset = new Vector2(.5f);
                outline.CornerRadius = new Vector2(Math.Max(0f, (float)surface.CornerRadius.TopLeft - .5f));
                var stroke = compositor.CreateSpriteShape(outline);
                stroke.StrokeThickness = 1;
                stroke.StrokeBrush = highlight;
                visual = compositor.CreateShapeVisual();
                visual.Opacity = 0;
                visual.Shapes.Add(stroke);
                ElementCompositionPreview.SetElementChildVisual(surface, visual);
                surface.AddHandler(UIElement.PointerMovedEvent, moved, true);
                surface.AddHandler(UIElement.PointerExitedEvent, exited, true);
                surface.SizeChanged += Resized;
                Resize();
                App.Note("dialog rim attached");
            }
            catch (Exception ex) { App.Log("Dialog edge light", ex); }
        }

        dialog.Opened += Opened;
        try { return await dialog.ShowAsync(); }
        finally
        {
            dialog.Opened -= Opened;
            if (surface is not null && visual is not null)
            {
                surface.RemoveHandler(UIElement.PointerMovedEvent, moved);
                surface.RemoveHandler(UIElement.PointerExitedEvent, exited);
                surface.SizeChanged -= Resized;
                if (ElementCompositionPreview.GetElementChildVisual(surface) == visual)
                    ElementCompositionPreview.SetElementChildVisual(surface, prior);
                visual.Dispose();
                outline?.Dispose();
                highlight?.Dispose();
                App.Note("dialog rim detached");
            }
        }
    }

    private static Border FindPanel(DependencyObject root)
    {
        if (root is Border { Name: "BackgroundElement" } b) return b;
        for (var i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
            if (FindPanel(VisualTreeHelper.GetChild(root, i)) is { } found) return found;
        return null;
    }
}