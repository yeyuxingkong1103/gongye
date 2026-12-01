#!/usr/bin/env bash
# S3 阶段 B · D5 冷备（必须在 D3 私钥销毁之后执行）
# 幂等：同一时间戳包已存在且校验通过则跳过；带日志；包内不得含私钥。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/deploy/backups/db_data_20261130_191242"
OUTDIR="$ROOT/deploy/backups"
LOG="$ROOT/logs/s3_phase_b_cold_backup.log"
STAMP="$(date +%Y%m%d_%H%M%S)"
PKG="$OUTDIR/s3_phase_b_cold_${STAMP}.tar.gz"

mkdir -p "$ROOT/logs" "$OUTDIR"
log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG"; }

log "COLD_BACKUP start src=$SRC"
[ -d "$SRC" ] || { log "ERROR source missing"; exit 1; }

# 前置硬断言：4 个私钥必须已从源目录移出，否则打包会二次复制私钥。
PRIVATE=(ca-key.pem client-key.pem private_key.pem server-key.pem)
for n in "${PRIVATE[@]}"; do
  if [ -e "$SRC/$n" ]; then
    log "ABORT private key still present: $n (run D3 first)"
    exit 2
  fi
done
log "PRECHECK 4 private keys absent from source: OK"

# 幂等：已有通过校验的冷备包则复用（按 LATEST 指针）。
LATEST="$OUTDIR/S3_PHASE_B_COLD_LATEST"
if [ -f "$LATEST" ]; then
  OLD="$(cat "$LATEST")"
  if [ -f "$OUTDIR/$OLD" ] && tar -tzf "$OUTDIR/$OLD" >/dev/null 2>&1; then
    log "IDEMPOTENT reuse existing package: $OLD"
    printf '%s\n' "$OLD" > "$OUTDIR/S3_PHASE_B_COLD_LATEST.tmp"
    mv "$OUTDIR/S3_PHASE_B_COLD_LATEST.tmp" "$LATEST"
    exit 0
  fi
fi

tar -czf "$PKG" -C "$OUTDIR" "$(basename "$SRC")"
log "PACKAGE created: $(basename "$PKG") ($(stat -c %s "$PKG") bytes)"

# 泄露面复核：包内不得出现 4 个私钥文件名，也不得含 PRIVATE KEY 正文。
LIST="$(tar -tzf "$PKG")"
for n in "${PRIVATE[@]}"; do
  if printf '%s\n' "$LIST" | grep -qE "(^|/)${n}$"; then
    log "ABORT private key leaked into package: $n"
    rm -f "$PKG"
    exit 3
  fi
done
log "PACKAGE private-name scan: 0 hits"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
tar -xzf "$PKG" -C "$TMP"
BODY_HITS=0
while IFS= read -r f; do
  case "$f" in
    *.ibd|*.dblwr|*.MYD|*.MYI|*.csv|*.CSM|*.bin|*.index) continue ;;
  esac
  [ -f "$f" ] || continue
  if [ "$(stat -c %s "$f")" -gt 0 ] && head -c 200 "$f" | grep -qi "PRIVATE KEY"; then
    log "ABORT PRIVATE KEY body in: $f"
    BODY_HITS=$((BODY_HITS + 1))
  fi
done < <(find "$TMP" -type f)
if [ "$BODY_HITS" -ne 0 ]; then
  rm -f "$PKG"
  exit 4
fi
log "PACKAGE body scan: 0 hits"

printf '%s\n' "$(basename "$PKG")" > "$LATEST"
log "COLD_BACKUP done LATEST=$(basename "$PKG") entries=$(printf '%s\n' "$LIST" | wc -l)"
