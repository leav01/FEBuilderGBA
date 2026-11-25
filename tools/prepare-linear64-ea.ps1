param(
    [Parameter(Mandatory=$true)][string]$EngineSource,
    [Parameter(Mandatory=$true)][string]$EventAssemblerPackage,
    [string]$Destination = (Join-Path $PSScriptRoot '../FEBuilderGBA/bin/Debug/tools/EventAssembler64')
)
$ErrorActionPreference = 'Stop'
$engine = (Resolve-Path -LiteralPath (Join-Path $EngineSource 'ColorzCore')).Path
$package = (Resolve-Path -LiteralPath $EventAssemblerPackage).Path
$dest = [IO.Path]::GetFullPath($Destination)
if ($dest -eq $package -or $dest.StartsWith($package+'\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Choose a destination outside the original tool package.'
}
$program = [IO.File]::ReadAllText((Join-Path $engine 'Program.cs'))
if (!$program.Contains('case "--maximum-size"')) { throw 'This ColorzCore source lacks --maximum-size.' }
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$csc = & $vswhere -latest -products '*' -find 'MSBuild/Current/Bin/Roslyn/csc.exe' | Select-Object -First 1
if (!$csc) { throw 'Visual Studio Roslyn csc.exe is required.' }
$sources = @(Get-ChildItem -LiteralPath $engine -Filter '*.cs' -File -Recurse |
    Where-Object { $_.FullName -notmatch '[\\/](bin|obj)[\\/]' } | Sort-Object FullName | ForEach-Object FullName)
[IO.Directory]::CreateDirectory($dest) | Out-Null
foreach ($item in @('Language Raws','EAStandardLibrary','Extensions','Tools','EAstdlib.event')) {
    $from = Join-Path $package $item
    if (Test-Path -LiteralPath $from -PathType Container) {
        $to = Join-Path $dest $item
        [IO.Directory]::CreateDirectory($to) | Out-Null
        Get-ChildItem -LiteralPath $from | Copy-Item -Destination $to -Recurse -Force
    } elseif (Test-Path -LiteralPath $from) { Copy-Item -LiteralPath $from -Destination $dest -Force }
}
Copy-Item -LiteralPath (Join-Path $EngineSource 'LICENSE') -Destination (Join-Path $dest 'ColorzCore-LICENSE') -Force
$output = Join-Path $dest 'ColorzCore.exe'
& $csc /nologo /target:exe /optimize+ /deterministic+ /langversion:9 /nullable:annotations "/out:$output" $sources
if ($LASTEXITCODE -ne 0) { throw 'ColorzCore compilation failed.' }
Get-FileHash -LiteralPath $output
