$ErrorActionPreference = "Stop"
$container = "pay-link-main-api-1"
$scriptHost = Join-Path $PSScriptRoot "live_api_audit.py"
$scriptContainer = "/tmp/live_api_audit.py"

docker cp $scriptHost "${container}:${scriptContainer}"
docker exec -w /tmp $container python $scriptContainer
