# Checks that the activity bar draws the capsule and nothing else: no frame, shadow or faint box from its window.
# Runs the demo bar tour (no engine, no microphone) over a plain backdrop, compares each state with the bar hidden,
# and fails if any pixel differs outside the capsule's strip. Needs a UI build that is not the installed app.
# Usage: barbox.ps1 -Exe <folder>\Dictate.exe [-Back 808080] [-Shots <folder>]     Keep the mouse still while it runs.
param([Parameter(Mandatory)][string]$Exe, [string]$Back = "808080", [string]$Shots = "")
Add-Type -AssemblyName System.Drawing, System.Windows.Forms
Add-Type -ReferencedAssemblies System.Drawing @"
using System; using System.Drawing; using System.Runtime.InteropServices;
public static class Bar {
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr FindWindow(string c, string t);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr h);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  // The box around the pixels that differ: left, top, right, bottom (right is -1 when nothing differs).
  public static int[] Changed(Bitmap a, Bitmap b) {
    int x0 = int.MaxValue, y0 = int.MaxValue, x1 = -1, y1 = -1;
    for (int y = 0; y < a.Height; y++) for (int x = 0; x < a.Width; x++) {
      Color p = a.GetPixel(x, y), q = b.GetPixel(x, y);
      if (Math.Abs(p.R - q.R) + Math.Abs(p.G - q.G) + Math.Abs(p.B - q.B) <= 2) continue;
      x0 = Math.Min(x0, x); y0 = Math.Min(y0, y); x1 = Math.Max(x1, x); y1 = Math.Max(y1, y);
    }
    return new[] { x0, y0, x1, y1 };
  }
}
"@
[void][Bar]::SetProcessDPIAware()
$env:DICTATEUI_BARTOUR = "1"
$env:DICTATEUI_HOME = Join-Path $env:TEMP "dictate-barbox"
$area = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$form = New-Object System.Windows.Forms.Form
$form.FormBorderStyle = "None"; $form.StartPosition = "Manual"; $form.ShowInTaskbar = $false
$form.BackColor = [System.Drawing.ColorTranslator]::FromHtml("#$Back")
$form.Bounds = New-Object System.Drawing.Rectangle(([int]($area.Left + $area.Width / 2 - 450)), ($area.Bottom - 300), 900, 300)
$form.Show(); $form.Activate(); [System.Windows.Forms.Application]::DoEvents()

function Wait-Pumping([double]$Seconds) {
    $c = [Diagnostics.Stopwatch]::StartNew()
    while ($c.Elapsed.TotalSeconds -lt $Seconds) { [System.Windows.Forms.Application]::DoEvents(); Start-Sleep -Milliseconds 15 }
}
# Stops at the bottom of the desktop: the taskbar redraws by itself (badges, the clock) and would fail the check.
function Get-Shot($r, $pad) {
    $bottom = [Math]::Min($r.B + $pad, $area.Bottom)
    $b = New-Object System.Drawing.Bitmap(($r.R - $r.L + 2 * $pad), ($bottom - $r.T + $pad))
    $g = [System.Drawing.Graphics]::FromImage($b); $g.CopyFromScreen($r.L - $pad, $r.T - $pad, 0, 0, $b.Size); $g.Dispose(); $b
}

$failed = 0
$app = Start-Process $Exe -PassThru
try {
    $h = [IntPtr]::Zero; $owner = 0
    for ($i = 0; $i -lt 200 -and $owner -ne $app.Id; $i++) {
        Wait-Pumping 0.05; $h = [Bar]::FindWindow([NullString]::Value, "Dictate activity bar")
        if ($h -ne [IntPtr]::Zero) { [void][Bar]::GetWindowThreadProcessId($h, [ref]$owner) }
    }
    if ($owner -ne $app.Id) { Write-Output "FAIL: the bar window never appeared"; exit 1 }
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $states = @(@(2.5, "listening"), @(4.6, "transcribing"), @(5.9, "done"), @(10.8, "downloading"),
                @(15.5, "error"), @(19.5, "notice"), @(26.0, "locked"))
    foreach ($state in $states) {
        while ($clock.Elapsed.TotalSeconds -lt $state[0]) { Wait-Pumping 0.05 }
        $name = $state[1]
        if (-not [Bar]::IsWindowVisible($h)) { Write-Output "FAIL $name`: the bar is not on screen"; $failed++; continue }
        $r = New-Object Bar+RECT; [void][Bar]::GetWindowRect($h, [ref]$r)
        $scale = [Bar]::GetDpiForWindow($h) / 96.0
        $pad = [int](24 * $scale)
        $on = Get-Shot $r $pad
        [void][Bar]::ShowWindow($h, 0); Wait-Pumping 0.2
        $off = Get-Shot $r $pad
        [void][Bar]::ShowWindow($h, 4)
        $box = [Bar]::Changed($on, $off)
        if ($Shots) { $on.Save((Join-Path $Shots "bar-$name.png")) }
        # The capsule is 36 tall, 2 below the window's top, and never touches the window's sides.
        $top = $pad + [int][Math]::Floor(2 * $scale) - 1
        $bottom = $pad + [int][Math]::Ceiling(38 * $scale) + 1
        $clean = $box[2] -ge 0 -and $box[0] -gt $pad -and $box[2] -lt ($on.Width - $pad - 1) -and $box[1] -ge $top -and $box[3] -le $bottom
        if (-not $clean) { $failed++ }
        "{0} {1}: changed x {2}-{3}, y {4}-{5} (window x {6}-{7}, capsule y {8}-{9})" -f $(if ($clean) { "ok  " } else { "FAIL" }),
            $name, $box[0], $box[2], $box[1], $box[3], $pad, ($on.Width - $pad), $top, $bottom
    }
}
finally {
    Stop-Process -Id $app.Id -Force -ErrorAction SilentlyContinue
    $form.Close()
}
if ($failed) { Write-Output "FAILED: $failed"; exit 1 }
Write-Output "PASSED: nothing but the capsule in every state"
