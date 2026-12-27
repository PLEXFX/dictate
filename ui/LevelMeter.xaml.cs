using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Automation.Provider;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;

namespace DictateUI;

public enum MicFeedback { Waiting, Heard, TooLoud }

// Shows the loudest sample of each moment on a decibel scale, so quiet speech still moves it and the last few segments
// mean the microphone really is close to clipping. It rises at once and falls gently, and the highest point stays lit
// for a moment so a short shout is not missed. With Windows animations off it simply shows each reading.
public sealed partial class LevelMeter : UserControl
{
    private const int Count = 32;
    private const double FloorDb = -48, HeardDb = -30, LoudDb = -6;
    private const long HoldMs = 900, WarnMs = 2000;

    private readonly Rectangle[] _lit = new Rectangle[Count];
    private double _target, _shown;
    private int _peakSegment;
    private long _peakUntil, _loudUntil, _last;
    private bool _heard, _ticking;
    private MicFeedback _feedback;

    public event Action<MicFeedback> FeedbackChanged;

    public LevelMeter()
    {
        InitializeComponent();
        int firstLoud = (int)Math.Round(Position(LoudDb) * Count);
        for (int i = 0; i < Count; i++)
        {
            Segments.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            bool loud = i >= firstLoud;
            var back = new Rectangle { RadiusX = 2, RadiusY = 2, Style = (Style)Resources[loud ? "UnlitLoud" : "Unlit"] };
            if (loud) back.Opacity = 0.28; // marks where "too loud" starts before it is reached
            _lit[i] = new Rectangle { RadiusX = 2, RadiusY = 2, Opacity = 0, Style = (Style)Resources[loud ? "LitLoud" : "Lit"] };
            Grid.SetColumn(back, i);
            Grid.SetColumn(_lit[i], i);
            Segments.Children.Add(back);
            Segments.Children.Add(_lit[i]);
        }
        Unloaded += (_, _) => Stop();
    }

    // Screen readers get the level as a percentage, as they would from a progress bar.
    protected override AutomationPeer OnCreateAutomationPeer() => new Peer(this);

    private sealed partial class Peer : FrameworkElementAutomationPeer, IRangeValueProvider
    {
        public Peer(LevelMeter owner) : base(owner) { }
        protected override AutomationControlType GetAutomationControlTypeCore() => AutomationControlType.ProgressBar;
        protected override object GetPatternCore(PatternInterface pattern) =>
            pattern == PatternInterface.RangeValue ? this : base.GetPatternCore(pattern);
        public double Value => Math.Round(((LevelMeter)Owner)._target * 100);
        public double Minimum => 0;
        public double Maximum => 100;
        public double SmallChange => 0;
        public double LargeChange => 0;
        public bool IsReadOnly => true;
        public void SetValue(double value) => throw new InvalidOperationException("The level is read only.");
    }

    private static double Position(double db) => (db - FloorDb) / -FloorDb;

    // amplitude: the loudest sample, 0 to 1.
    public void SetPeak(double amplitude)
    {
        _target = amplitude <= 0 ? 0 : Math.Clamp(Position(20 * Math.Log10(amplitude)), 0, 1);
        if (_target >= Position(LoudDb)) _loudUntil = Environment.TickCount64 + WarnMs;
        if (_target >= Position(HeardDb)) _heard = true;
        if (!Motion.Enabled) _shown = _target;
        Start();
        Paint();
    }

    public void Reset()
    {
        Stop();
        _target = _shown = 0;
        _peakSegment = 0;
        _peakUntil = _loudUntil = 0;
        _heard = false;
        Paint();
    }

    private void Start()
    {
        if (_ticking) return;
        _ticking = true;
        _last = Environment.TickCount64;
        CompositionTarget.Rendering += OnFrame;
    }

    private void Stop()
    {
        if (!_ticking) return;
        _ticking = false;
        CompositionTarget.Rendering -= OnFrame;
    }

    private void OnFrame(object sender, object args)
    {
        long now = Environment.TickCount64;
        double seconds = Math.Min(0.1, (now - _last) / 1000.0);
        _last = now;
        if (!Motion.Enabled) _shown = _target;
        else if (_shown < _target) _shown += (_target - _shown) * Math.Min(1, seconds * 25);
        else _shown = Math.Max(_target, _shown - seconds * 1.4);
        Paint();
        // Nothing left to move or expire: stop drawing until the next reading.
        if (_shown == 0 && _target == 0 && now >= _peakUntil && now >= _loudUntil) Stop();
    }

    private void Paint()
    {
        long now = Environment.TickCount64;
        int lit = (int)Math.Round(_shown * Count);
        if (lit >= _peakSegment || now >= _peakUntil)
        {
            _peakSegment = lit;
            _peakUntil = lit > 0 ? now + HoldMs : 0;
        }
        for (int i = 0; i < Count; i++)
        {
            double opacity = i < lit || i == _peakSegment - 1 ? 1 : 0;
            if (_lit[i].Opacity != opacity) _lit[i].Opacity = opacity;
        }
        var feedback = now < _loudUntil ? MicFeedback.TooLoud : _heard ? MicFeedback.Heard : MicFeedback.Waiting;
        if (feedback == _feedback) return;
        _feedback = feedback;
        FeedbackChanged?.Invoke(feedback);
    }
}
