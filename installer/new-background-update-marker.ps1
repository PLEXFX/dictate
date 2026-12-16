param([Parameter(Mandatory=$true)][string]$Installer)
$ErrorActionPreference = 'Stop'
$setup = Get-Item -LiteralPath $Installer
if ($setup.Name -notmatch '^Dictate-Setup-([0-9]+[.][0-9]+[.][0-9]+(?:-[a-z]+[.]?[0-9]+)?)[.]exe$') {
    throw 'Expected a versioned Dictate-Setup executable.'
}
$version = $Matches[1]
$sha = (Get-FileHash -LiteralPath $setup.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
$marker = Join-Path $setup.DirectoryName "Dictate-Background-Install-v1-$version-$sha.txt"
Set-Content -LiteralPath $marker -Encoding ascii -Value "Dictate background install protocol v1; $version; SHA256 $sha"
Write-Output $marker
$idleMarker = Join-Path $setup.DirectoryName "Dictate-Idle-Install-v1-$version-$sha.txt"
Set-Content -LiteralPath $idleMarker -Encoding ascii -Value "Dictate idle install protocol v1; $version; SHA256 $sha"
Write-Output $idleMarker
