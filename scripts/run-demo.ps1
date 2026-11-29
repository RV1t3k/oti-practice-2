$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
Set-Location (Split-Path $PSScriptRoot -Parent)
New-Item -ItemType Directory -Force -Path evidence | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
Start-Transcript -Path "evidence/docker-run-$stamp.txt" | Out-Null

function Invoke-Docker {
    Write-Output ('> docker ' + ($args -join ' '))
    $previous_preference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & docker @args 2>&1 | ForEach-Object { "$_" } | Out-Host
        $exit_code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous_preference
    }
    if ($exit_code -ne 0) {
        throw "Docker: код $exit_code"
    }
}

try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Docker не найден в PATH'
    }
    Invoke-Docker version
    Invoke-Docker compose version
    Invoke-Docker compose config --quiet
    Invoke-Docker compose --progress plain up -d --build --wait --wait-timeout 300
    Invoke-Docker ps
    Invoke-Docker compose ps
    Invoke-Docker compose exec -T app python -m app inspect --save pdf-inspection.json
    Invoke-Docker compose exec -T app python -m app ingest --save ingestion-first.json
    Invoke-Docker compose exec -T app python -m app ingest --save ingestion-repeat.json

    $repeat = Get-Content 'evidence/ingestion-repeat.json' -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($repeat.indexed.Count -ne 0 -or $repeat.errors.Count -ne 0 -or $repeat.skipped.Count -ne 3) {
        throw 'Повторная индексация: ожидался пропуск 3 PDF'
    }

    Invoke-Docker compose exec -T app python -m app context 'Как найти функцию Excel и проверить её синтаксис?' --save context.json
    Invoke-Docker compose exec -T app python -m app evaluate
    Invoke-Docker compose exec -T db psql -U rag -d rag -c 'SELECT doc_id, count(*) AS chunks FROM chunks GROUP BY doc_id ORDER BY doc_id;'
    Invoke-Docker compose logs --no-color --tail 80
    Write-Output 'Готово: evidence/context.json, evidence/metrics.json'
} finally {
    Stop-Transcript | Out-Null
}
