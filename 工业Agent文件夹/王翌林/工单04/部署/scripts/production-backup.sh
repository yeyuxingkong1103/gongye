#!/usr/bin/env bash
# 全停写备份：网关/API/知识库/Redis同时停写，保证跨存储时间点一致；需维护窗口。
set -euo pipefail
source "$(dirname "$0")/common.sh"
action=${1:?backup或restore}
dir=$(realpath -m "${2:?备份绝对路径}")
[[ "$action" == backup || "$action" == restore ]] || exit 2
[[ "${WO04_MAINTENANCE_CONFIRMED:-}" == YES ]] || { echo '确认外部写入已阻断并设置WO04_MAINTENANCE_CONFIRMED=YES' >&2; exit 1; }
command -v docker >/dev/null
compose=(docker compose --env-file 部署/.env -f 部署/deploy/compose.yml)
# 固定Compose项目名，备份内容含敏感信息；不备份可重建的监控数据。
services=(gateway api api-candidate qdrant neo4j redis)
"${compose[@]}" stop "${services[@]}"
if [[ "$action" == backup ]]; then
  [[ ! -e "$dir" ]] || { echo '拒绝覆盖已有备份' >&2; exit 1; }
  mkdir -m 700 -p "$dir"
  "${compose[@]}" exec -T postgres sh -ec 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' >"$dir/postgres.dump"
  for volume in app-data qdrant-data neo4j-data redis-data; do
    docker run --rm --network none -v "wo04_$volume:/data:ro" -v "$dir:/backup" --entrypoint tar "${WO04_IMAGE:?}" -cpf "/backup/$volume.tar" -C /data .
  done
  (cd "$dir"; sha256sum postgres.dump *.tar >SHA256SUMS)
  "${compose[@]}" exec -T postgres sh -ec 'pg_restore --list /dev/stdin' <"$dir/postgres.dump" >"$dir/postgres.list"
  echo '一致性备份已完成；服务保持停止，请核验后显式启动。'
else
  (cd "$dir"; sha256sum -c SHA256SUMS)
  [[ "${WO04_RESTORE_CONFIRM:-}" == OVERWRITE ]] || { echo '恢复覆盖需WO04_RESTORE_CONFIRM=OVERWRITE' >&2; exit 1; }
  "${compose[@]}" exec -T postgres sh -ec 'pg_restore --exit-on-error --clean --if-exists -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <"$dir/postgres.dump"
  "${compose[@]}" exec -T postgres sh -ec 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT count(*) FROM information_schema.tables WHERE table_schema = '\''public'\'';"'
  for volume in app-data qdrant-data neo4j-data redis-data; do
    docker run --rm --network none -v "wo04_$volume:/data" -v "$dir:/backup:ro" --entrypoint python "${WO04_IMAGE:?}" -c 'import pathlib,shutil,tarfile,sys; p=pathlib.Path("/data"); [(shutil.rmtree(x) if x.is_dir() else x.unlink()) for x in p.iterdir()]; tarfile.open(sys.argv[1]).extractall(p,filter="data")' "/backup/$volume.tar"
    docker run --rm --network none -v "wo04_$volume:/data:ro" -v "$dir:/backup:ro" --entrypoint tar "${WO04_IMAGE:?}" --compare -f "/backup/$volume.tar" -C /data
  done
  echo '恢复与卷内容比对完成；保持维护模式。启动后执行health和业务验收，不能把SQL连通当作完整业务恢复。'
fi
