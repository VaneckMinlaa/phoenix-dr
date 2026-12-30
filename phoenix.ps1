# Lanceur Windows PowerShell : exécute phoenix-dr dans sa boîte à outils.
$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot -replace '\\', '/'
$homeDir = if ($env:PHOENIX_HOME) { $env:PHOENIX_HOME } else { Join-Path $HOME '.phoenix-dr' }
New-Item -ItemType Directory -Force -Path $homeDir | Out-Null
$homeDir = $homeDir -replace '\\', '/'
$version = (Get-Content (Join-Path $PSScriptRoot 'tools/VERSION') -TotalCount 1).Trim()
$image = "phoenix-dr/toolbox:$version"

$found = docker image ls -q $image
if (($args.Count -gt 0 -and $args[0] -eq 'build') -or -not $found) {
    docker build -t $image "$repo/tools"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($args.Count -gt 0 -and $args[0] -eq 'build') { exit 0 }
}
if (-not (docker network ls -q --filter 'name=^phoenix-net$')) { docker network create phoenix-net | Out-Null }

$tty = @()
if (-not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected) { $tty = @('-it') }

docker run --rm @tty --network phoenix-net `
    -v /var/run/docker.sock:/var/run/docker.sock `
    -v "${repo}:/work" -v "${homeDir}:/root/.phoenix-dr" `
    -v phoenix-tf-cache:/var/cache/terraform `
    -e "PHOENIX_HOST_REPO=$repo" -e "PHOENIX_HOST_HOME=$homeDir" -e "PHOENIX_IMAGE=$image" `
    -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN `
    $image @args
exit $LASTEXITCODE
