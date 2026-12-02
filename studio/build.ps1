param([Parameter(Mandatory=$true)][string]$InstallRoot)
$ErrorActionPreference = 'Stop'
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$compiler = Join-Path $framework 'csc.exe'
if (-not (Test-Path -LiteralPath $compiler)) { throw 'Windows .NET Framework C# compiler is required.' }
New-Item -ItemType Directory -Path (Join-Path $InstallRoot 'app'),(Join-Path $InstallRoot 'assets') -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'app\WpfApp.cs') -Destination (Join-Path $InstallRoot 'app\WpfApp.cs') -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'app\Window.xaml') -Destination (Join-Path $InstallRoot 'app\Window.xaml') -Force
Copy-Item -Path (Join-Path $PSScriptRoot 'app\*.py') -Destination (Join-Path $InstallRoot 'app') -Force
Copy-Item -Path (Join-Path $PSScriptRoot 'app\*.js') -Destination (Join-Path $InstallRoot 'app') -Force
Copy-Item -Path (Join-Path $PSScriptRoot 'app\*.json') -Destination (Join-Path $InstallRoot 'app') -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'CHANGELOG.md') -Destination (Join-Path $InstallRoot 'CHANGELOG.md') -Force
$release=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'app\release.json') -Raw|ConvertFrom-Json
# Batch D: the public version is Semantic Versioning 2.0.0 (version); Windows needs a numeric
# four-part identity (build), which keeps increasing across the internal 1.x line, so switches and
# Windows never see the public 0.x number as a downgrade.
$semver='^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-((0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(\.(0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?(\+[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$'
if($release.version -notmatch $semver){throw 'The release version is not Semantic Versioning 2.0.0.'}
if($release.build -notmatch '^\d{1,5}\.\d{1,5}\.\d{1,5}\.\d{1,5}$'){throw 'The Windows build identity must have four numeric parts.'}
$assemblyVersion=Join-Path $InstallRoot 'app\AssemblyVersion.cs'
@('[assembly: System.Reflection.AssemblyVersion("'+$release.build+'")]','[assembly: System.Reflection.AssemblyFileVersion("'+$release.build+'")]','[assembly: System.Reflection.AssemblyInformationalVersion("'+$release.version+'")]')|Set-Content -LiteralPath $assemblyVersion -Encoding utf8
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'assets\lukgg.svg') -Destination (Join-Path $InstallRoot 'assets\lukgg.svg') -Force
Add-Type -AssemblyName System.Drawing
$iconPath=Join-Path $InstallRoot 'assets\lukgg.ico'
$bitmap=New-Object Drawing.Bitmap(64,64)
$graphics=[Drawing.Graphics]::FromImage($bitmap)
$graphics.SmoothingMode=[Drawing.Drawing2D.SmoothingMode]::AntiAlias
$graphics.Clear([Drawing.Color]::FromArgb(245,247,252))
$brush=New-Object Drawing.SolidBrush([Drawing.Color]::FromArgb(75,184,209))
$points=@([Drawing.PointF]::new(32,5),[Drawing.PointF]::new(40,24),[Drawing.PointF]::new(59,32),[Drawing.PointF]::new(40,40),[Drawing.PointF]::new(32,59),[Drawing.PointF]::new(24,40),[Drawing.PointF]::new(5,32),[Drawing.PointF]::new(24,24))
$graphics.FillPolygon($brush,[Drawing.PointF[]]$points)
$icon=[Drawing.Icon]::FromHandle($bitmap.GetHicon())
$stream=[IO.File]::Create($iconPath)
try{$icon.Save($stream)}finally{$stream.Dispose();$icon.Dispose();$brush.Dispose();$graphics.Dispose();$bitmap.Dispose()}
$compilerArgs = @('/nologo','/target:winexe','/platform:x64','/optimize+','/utf8output',('/out:'+(Join-Path $InstallRoot 'LUK.GG.exe')),('/win32icon:'+$iconPath))
foreach($name in @('System.dll','System.Core.dll','System.Web.Extensions.dll','System.Drawing.dll','System.Windows.Forms.dll','System.Xaml.dll')) { $compilerArgs += '/reference:'+(Join-Path $framework $name) }
foreach($name in @('WindowsBase.dll','PresentationCore.dll','PresentationFramework.dll')) { $compilerArgs += '/reference:'+(Join-Path $framework ('WPF\'+$name)) }
$compilerArgs += Join-Path $PSScriptRoot 'app\WpfApp.cs'
$compilerArgs += $assemblyVersion
& $compiler @compilerArgs
if($LASTEXITCODE -ne 0){ throw 'LUK.GG build failed.' }
Write-Host 'Built LUK.GG.exe from the new desktop source.'
