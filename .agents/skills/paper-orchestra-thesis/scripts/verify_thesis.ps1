param(
    [switch]$Build
)
$ErrorActionPreference = 'Stop'

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..')
$thesisDir = (Get-ChildItem -Path (Join-Path $repoRoot 'docs') -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'backmatter\references.tex') } | Select-Object -First 1).FullName
$refFile = Join-Path $thesisDir 'backmatter\references.tex'

$targetFiles = @(
    'frontmatter\abstract.tex',
    'chapters\01_introduction.tex',
    'chapters\02_research_background.tex',
    'chapters\03_preliminaries.tex',
    'chapters\04_related_work.tex',
    'chapters\05_system.tex',
    'chapters\06_evaluation.tex',
    'chapters\07_conclusion.tex'
) | ForEach-Object { Join-Path $thesisDir $_ }

# 1. Verify bibliography completeness and appearance order
$bibKeys = @(Select-String -Path $refFile -Pattern '\\bibitem\{([^}]+)\}' | ForEach-Object { $_.Matches.Groups[1].Value })
$citeOrder = New-Object System.Collections.Generic.List[string]
foreach ($f in $targetFiles) {
    Select-String -Path $f -Pattern '\\cite\{([^}]+)\}' -AllMatches | ForEach-Object {
        foreach ($m in $_.Matches) {
            foreach ($k in ($m.Groups[1].Value -split ',')) {
                $kt = $k.Trim()
                if ($kt -and -not $citeOrder.Contains($kt)) {
                    $citeOrder.Add($kt)
                }
            }
        }
    }
}

Write-Output "=== Citation Audit ==="
Write-Output "Bib items: $($bibKeys.Count) | Unique cited: $($citeOrder.Count)"
$mismatches = 0
$maxLen = [Math]::Max($bibKeys.Count, $citeOrder.Count)
for ($i = 0; $i -lt $maxLen; $i++) {
    $b = if ($i -lt $bibKeys.Count) { $bibKeys[$i] } else { '<NONE>' }
    $c = if ($i -lt $citeOrder.Count) { $citeOrder[$i] } else { '<NONE>' }
    if ($b -ne $c) {
        Write-Output "MISMATCH [$($i+1)]: bib=$b vs cite=$c"
        $mismatches++
    }
}
if ($mismatches -eq 0) {
    Write-Output "OK: All $($bibKeys.Count) citations match appearance order."
}

# 2. Report remaining \writehere placeholders
Write-Output "`n=== Remaining \writehere Placeholders ==="
$placeholders = Select-String -Path $targetFiles -Pattern '\\writehere\{'
if ($placeholders) {
    $placeholders | ForEach-Object { Write-Output "$($_.Filename):$($_.LineNumber)" }
} else {
    Write-Output "None"
}

# 3. Optional pLaTeX build + log check
if ($Build) {
    Write-Output "`n=== Running pLaTeX Build ==="
    & (Join-Path $thesisDir 'build.ps1')
    $logPath = Join-Path $thesisDir 'out\bthesis\compile-pass-3.txt'
    Write-Output "`n=== Build Log Check ==="
    $issues = Select-String -Path $logPath -Pattern 'Warning|Undefined|Overfull'
    if ($issues) {
        $issues | ForEach-Object { Write-Output $_.Line }
    } else {
        Write-Output "OK: 0 Warnings, 0 Undefined, 0 Overfull."
    }
    Select-String -Path $logPath -Pattern 'Output written' | ForEach-Object { Write-Output $_.Line }
}
