param(
    [Parameter(Mandatory=$true)][string]$InstallRoot,
    [Parameter(Mandatory=$true)][string]$DownloadRoot
)
$ErrorActionPreference='Stop'
# Private alpha: Windows PowerShell 5.1's progress bar slows large downloads by orders of magnitude,
# and older Windows 10 builds may not offer TLS 1.2 by default (GitHub and nodejs.org require it).
$ProgressPreference='SilentlyContinue'
try{[Net.ServicePointManager]::SecurityProtocol=[Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12}catch{}
$sourceRoot=$PSScriptRoot
$InstallRoot=[IO.Path]::GetFullPath($InstallRoot).TrimEnd('\')
$DownloadRoot=[IO.Path]::GetFullPath($DownloadRoot).TrimEnd('\')
if($InstallRoot.Length -le 3 -or $DownloadRoot.Length -le 3){throw 'Choose dedicated program and download folders, not a drive root.'}
if(-not [Environment]::Is64BitOperatingSystem){throw 'LUK.GG Studio needs 64-bit Windows 10 or 11.'}
$packageRoot=[IO.Path]::GetFullPath((Split-Path -Parent $sourceRoot)).TrimEnd('\')
if(($InstallRoot+'\').StartsWith($packageRoot+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Install Studio outside the folder you extracted it from (for example in %LOCALAPPDATA%\Programs\LUK.GG Studio).'}
$installDrive=[IO.Path]::GetPathRoot($InstallRoot)
try{$free=(New-Object IO.DriveInfo($installDrive)).AvailableFreeSpace}catch{$free=$null}
if($null -ne $free -and $free -lt 6GB -and -not(Test-Path -LiteralPath (Join-Path $InstallRoot 'Components\Editor\python\python.exe'))){
    throw ('Not enough free space on '+$installDrive+': about 6 GB is needed for the editor runtime and first builds ('+[Math]::Round($free/1GB,1)+' GB free).')
}
New-Item -ItemType Directory -Path $InstallRoot,$DownloadRoot -Force|Out-Null
New-Item -ItemType Directory -Path (Join-Path $InstallRoot 'data') -Force|Out-Null
$backupRoot=Join-Path $InstallRoot ('data\update-backups\'+[DateTime]::Now.ToString('yyyyMMdd-HHmmss'))
function Copy-Preserved([string]$From,[string]$To){
    if(Test-Path -LiteralPath $To){
        if((Get-FileHash -LiteralPath $From).Hash -eq (Get-FileHash -LiteralPath $To).Hash){return}
        $absolute=[IO.Path]::GetFullPath($To)
        if(-not $absolute.StartsWith($InstallRoot+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Backup target is outside the program folder.'}
        $backup=Join-Path $backupRoot $absolute.Substring($InstallRoot.Length+1)
        New-Item -ItemType Directory -Path (Split-Path -Parent $backup) -Force|Out-Null
        Copy-Item -LiteralPath $To -Destination $backup
    }
    New-Item -ItemType Directory -Path (Split-Path -Parent $To) -Force|Out-Null
    Copy-Item -LiteralPath $From -Destination $To -Force
}
function Get-Verified([string]$Url,[string]$Sha,[string]$File){
    if(-not (Test-Path -LiteralPath $File) -or (Get-FileHash -LiteralPath $File).Hash.ToLower() -ne $Sha){
        Write-Host ('Downloading '+$Url+' ...')
        try{Invoke-WebRequest -Uri $Url -OutFile $File -UseBasicParsing}
        catch{throw ('Download failed: '+$Url+' ('+$_.Exception.Message+'). Check your internet connection and run setup again; nothing was switched yet.')}
    }
    if((Get-FileHash -LiteralPath $File).Hash.ToLower() -ne $Sha){throw ('Checksum mismatch: '+$File+'. Delete that file and run setup again; if it repeats, report it (do not use the file).')}
}
function Remove-Owned([string]$Path){
    $absolute=[IO.Path]::GetFullPath($Path)
    if(-not $absolute.StartsWith($DownloadRoot+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Cleanup target is outside the owned download directory.'}
    if(Test-Path -LiteralPath $absolute){Remove-Item -LiteralPath $absolute -Recurse -Force}
}

$editor=Join-Path $InstallRoot 'Components\Editor'
$apVersion='0.9.16'
$apArchive=Join-Path $DownloadRoot ('AP-Mod-Launcher-'+$apVersion+'.zip')
$apSha='9d589183214c24437cbb6e03f2049b9af4c636cda87cc1f3860a8ddab747e687'
$extraction=$null
if(-not(Test-Path -LiteralPath (Join-Path $editor 'python\python.exe'))){
    Get-Verified ('https://github.com/ph1-st/ap-mod-launcher/releases/download/v'+$apVersion+'/AP-Mod-Launcher-'+$apVersion+'.zip') $apSha $apArchive
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $extraction=Join-Path $DownloadRoot ('editor-runtime-'+[Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $extraction -Force|Out-Null
    $zip=[IO.Compression.ZipFile]::OpenRead($apArchive)
    try{
        foreach($entry in $zip.Entries){
            $relative=$entry.FullName.Replace('\','/')
            if($relative -match '(^/|^[A-Za-z]:|(^|/)\.\.(/|$))'){throw 'Unsafe runtime ZIP entry.'}
            $prefix='AP-Mod-Launcher-'+$apVersion+'/'
            if(-not $relative.StartsWith($prefix)){continue}
            $rel=$relative.Substring($prefix.Length)
            # Only editing/runtime components. The AP launcher frontend and executable are excluded.
            if($rel -notmatch '^(python/|blender/|src/|workspace/characters/names\.json$|LICENSE$|THIRD-PARTY\.txt$)'){continue}
            if($relative.EndsWith('/')){continue}
            $target=Join-Path $extraction $rel
            $resolved=[IO.Path]::GetFullPath($target)
            if(-not $resolved.StartsWith($extraction+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Runtime entry escaped extraction folder.'}
            New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force|Out-Null
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,$target,$true)
        }
    }finally{$zip.Dispose()}
    New-Item -ItemType Directory -Path $editor -Force|Out-Null
    Copy-Item -Path (Join-Path $extraction '*') -Destination $editor -Recurse -Force
}
$overlay=Join-Path $sourceRoot 'editor-overlay'
$editingFiles=@(Get-ChildItem -LiteralPath $overlay -Recurse -File | Where-Object {$_.Extension -in @('.py','.json','.npz','.txt')} | Sort-Object FullName)
$identity=($editingFiles|ForEach-Object {$_.FullName.Substring($overlay.Length+1)+':'+(Get-FileHash -LiteralPath $_.FullName).Hash}) -join "`n"
$hasher=[Security.Cryptography.SHA256]::Create()
try{$componentDigest=([BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($identity)))).Replace('-','').ToLower()}finally{$hasher.Dispose()}
$componentName='ap-0.9.16-'+$componentDigest.Substring(0,12)
$component=Join-Path $InstallRoot ('Components\EditorVersions\'+$componentName)
if(-not(Test-Path -LiteralPath (Join-Path $component 'component.json'))){
    if(Test-Path -LiteralPath $component){throw 'An incomplete editor component exists; preserve it for diagnosis and choose a clean component folder.'}
    New-Item -ItemType Directory -Path (Join-Path $component 'src'),(Join-Path $component 'blender'),(Join-Path $editor 'workspace') -Force|Out-Null
    foreach($file in $editingFiles){
        $rel=$file.FullName.Substring($overlay.Length+1)
        $to=if($rel.StartsWith('blender\')){Join-Path $component $rel}elseif($rel -eq 'AP-EDITOR-LICENSE.txt'){Join-Path $component $rel}else{Join-Path (Join-Path $component 'src') $rel}
        New-Item -ItemType Directory -Path (Split-Path -Parent $to) -Force|Out-Null
        Copy-Item -LiteralPath $file.FullName -Destination $to
    }
    New-Item -ItemType Junction -Path (Join-Path $component 'python') -Target (Join-Path $editor 'python')|Out-Null
    New-Item -ItemType Junction -Path (Join-Path $component 'blender\app') -Target (Join-Path $editor 'blender\app')|Out-Null
    New-Item -ItemType Junction -Path (Join-Path $component 'workspace') -Target (Join-Path $editor 'workspace')|Out-Null
    Copy-Item -LiteralPath (Join-Path $sourceRoot 'editor-upstream.json') -Destination (Join-Path $component 'component.json')
}
$componentChoice=Join-Path $DownloadRoot ('component-choice-'+[Guid]::NewGuid().ToString('N')+'.json')
@{editorVersion=$componentName;sourceSHA256=$componentDigest}|ConvertTo-Json|Set-Content -LiteralPath $componentChoice -Encoding utf8

# Batch D: no native mod loader is downloaded or installed (XXMI coexistence is future research).

$node=Get-Content -Raw -LiteralPath (Join-Path $sourceRoot 'node-runtime.json')|ConvertFrom-Json
$nodeZip=Join-Path $DownloadRoot ('node-'+$node.version+'-win-x64.zip')
$nodeTarget=Join-Path $InstallRoot 'Components\Node'
New-Item -ItemType Directory -Path $nodeTarget -Force|Out-Null
if(-not(Test-Path -LiteralPath (Join-Path $nodeTarget 'node.exe')) -or (Get-FileHash -LiteralPath (Join-Path $nodeTarget 'node.exe')).Hash.ToLower() -ne $node.exeSHA256){
    Get-Verified $node.url $node.archiveSHA256 $nodeZip
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip=[IO.Compression.ZipFile]::OpenRead($nodeZip)
    try{foreach($name in @('node.exe','LICENSE')){
        $entry=$zip.GetEntry(('node-'+$node.version+'-win-x64/'+$name))
        if($null -eq $entry){throw 'Node runtime is incomplete.'}
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,(Join-Path $nodeTarget $name),$true)
    }}finally{$zip.Dispose()}
    $signature=Get-AuthenticodeSignature -FilePath (Join-Path $nodeTarget 'node.exe')
    if($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'OpenJS'){throw 'The Node runtime signature is not valid for OpenJS.'}
}
# alpha.4: Studio uses the official LUK.GG core (one shared installation). It is never installed or
# repaired here; a new user installs it with the official windows-install-azuprojp-mods.bat.
# An existing private core (Components\LukCore, older Studio versions) is kept untouched for its
# recovery records, but no new private core is created.
# Same folder as core/system/mod-folder.js and the official installer (BEL character fixed).
$officialCore=if($env:LUKMODS_HOME){$env:LUKMODS_HOME}else{Join-Path $env:LOCALAPPDATA 'luk-mods\azur-promilia-jp'}
if(-not(Test-Path -LiteralPath (Join-Path $officialCore 'core\config.json'))){
    Write-Warning ('The official LUK.GG mods were not found in '+$officialCore+'. Install them first with windows-install-azuprojp-mods.bat from https://github.com/luk-gg/azur-promilia-jp-mods, start the official launcher once, then open Studio (About > Setup check).')
}
$desktopStage=Join-Path $DownloadRoot ('desktop-build-'+[Guid]::NewGuid().ToString('N'))
& (Join-Path $sourceRoot 'build.ps1') -InstallRoot $desktopStage
$stageCheck=Join-Path $desktopStage 'ui-verified.txt'
Start-Process -FilePath (Join-Path $desktopStage 'LUK.GG.exe') -ArgumentList @('--validate-ui',('"'+$stageCheck+'"')) -Wait -WindowStyle Hidden
if(-not(Test-Path -LiteralPath $stageCheck)){throw 'The staged desktop UI did not load.'}
if(Get-Process -Name 'LUK.GG','blender' -ErrorAction SilentlyContinue){throw 'Close LUK.GG and its character editor before switching the tested program files.'}
foreach($file in Get-ChildItem -LiteralPath $desktopStage -Recurse -File){
    if($file.FullName -eq $stageCheck){continue}
    Copy-Preserved $file.FullName (Join-Path $InstallRoot $file.FullName.Substring($desktopStage.Length+1))
}
Copy-Preserved $componentChoice (Join-Path $InstallRoot 'data\components.json')
Copy-Preserved (Join-Path $sourceRoot 'Guide.html') (Join-Path $InstallRoot 'Guide.html')
$correspondingSource=Join-Path $InstallRoot ('SourceVersions\setup-'+[DateTime]::Now.ToString('yyyyMMdd-HHmmss')+'-'+[Guid]::NewGuid().ToString('N').Substring(0,8))
if([IO.Path]::GetFullPath($sourceRoot).TrimEnd('\') -ne [IO.Path]::GetFullPath($correspondingSource).TrimEnd('\')){
    New-Item -ItemType Directory -Path $correspondingSource -Force|Out-Null
    foreach($name in @('app','assets','editor-overlay','tests')){Copy-Item -LiteralPath (Join-Path $sourceRoot $name) -Destination $correspondingSource -Recurse -Force}
    foreach($file in Get-ChildItem -LiteralPath $sourceRoot -File){Copy-Item -LiteralPath $file.FullName -Destination $correspondingSource -Force}
    $sourceLink=Join-Path $InstallRoot 'source'
    if(Test-Path -LiteralPath $sourceLink){
        $oldSource=Join-Path $InstallRoot ('source-before-'+[DateTime]::Now.ToString('yyyyMMdd-HHmmss')+'-'+[Guid]::NewGuid().ToString('N').Substring(0,8))
        $sourceAbsolute=[IO.Path]::GetFullPath($sourceLink)
        $oldAbsolute=[IO.Path]::GetFullPath($oldSource)
        if(-not $sourceAbsolute.StartsWith($InstallRoot+'\',[StringComparison]::OrdinalIgnoreCase) -or -not $oldAbsolute.StartsWith($InstallRoot+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Source switch paths are outside the program folder.'}
        Move-Item -LiteralPath $sourceLink -Destination $oldSource
    }
    New-Item -ItemType Junction -Path $sourceLink -Target $correspondingSource|Out-Null
}
# Single quotes inside: Windows PowerShell 5.1 strips embedded double quotes from native arguments.
& (Join-Path $editor 'python\python.exe') -X utf8 -c "import numpy, UnityPy; print('Editing runtime verified.')"
if($LASTEXITCODE -ne 0){throw 'Editing runtime verification failed.'}
$check=Join-Path $InstallRoot 'data\ui-verified.txt'
Start-Process -FilePath (Join-Path $InstallRoot 'LUK.GG.exe') -ArgumentList @('--validate-ui',('"'+$check+'"')) -Wait -WindowStyle Hidden
if(-not(Test-Path -LiteralPath $check)){throw 'The desktop UI did not load.'}
if($extraction){Remove-Owned $extraction;Remove-Owned $apArchive}
if(Test-Path -LiteralPath $nodeZip){Remove-Owned $nodeZip}
Remove-Owned $componentChoice
Remove-Owned $desktopStage
Write-Host ('LUK.GG is ready at '+$InstallRoot+'. No game was launched.')
