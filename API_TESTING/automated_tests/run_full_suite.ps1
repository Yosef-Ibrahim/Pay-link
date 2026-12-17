$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$container = "pay-link-main-api-1"

docker cp (Join-Path $root "tests") "${container}:/tmp/tests"
docker cp (Join-Path $root "config") "${container}:/tmp/config"
docker cp (Join-Path $root "migrations") "${container}:/tmp/migrations"
docker cp (Join-Path $root "alembic.ini") "${container}:/tmp/alembic.ini"
docker exec $container sh -c "if [ -d /tmp/config/config ]; then mv /tmp/config/config/*.yaml /tmp/config/ && rmdir /tmp/config/config; fi"
docker exec -w /tmp -e PYTHONPATH=/app/src -e PAYLINK_CONFIG_DIR=/tmp/config $container python -m pytest tests --ignore=tests/integration -q
