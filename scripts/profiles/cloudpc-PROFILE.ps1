# CloudPC $PROFILE. The jumpbox does all transfers; this side only drops files and reads them.
# Paste into: notepad $PROFILE   (create first: New-Item -ItemType File -Force $PROFILE)
$global:W = 'C:\work'
function inbox  { Get-ChildItem "$W\inbox"  -Recurse -File | Sort-Object LastWriteTime -Desc | Select-Object -First 20 LastWriteTime, Length, FullName }
function outbox { Get-ChildItem "$W\outbox" -Recurse -File | Sort-Object LastWriteTime -Desc | Select-Object -First 20 LastWriteTime, Length, FullName }
function drop   { param([Parameter(Mandatory, ValueFromPipeline)][string]$Path) process { Copy-Item $Path "$W\outbox\" -Force -Recurse; "queued: $(Split-Path $Path -Leaf) (run xpull on the jumpbox)" } }
function jb     { mstsc "$W\jumpbox.rdp" }   # open the jumpbox session with the saved settings
