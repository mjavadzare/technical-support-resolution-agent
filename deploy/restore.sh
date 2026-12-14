#!/bin/sh
set -eu
: "${BACKUP_DIRECTORY:?Set BACKUP_DIRECTORY to /backups/backup-ID}"
: "${RESTORE_DATABASE:?Set a new database name beginning restore_}"
case "$RESTORE_DATABASE" in restore_*) ;; *) echo 'Only a new restore_ database is allowed.' >&2; exit 1 ;; esac
case "$RESTORE_DATABASE" in *[!a-z0-9_]*|????????????????????????????????????????????????????????????????*) echo 'Invalid restore database name.' >&2; exit 1 ;; esac
directory=$(realpath "$BACKUP_DIRECTORY")
case "$directory" in /backups/backup-*) ;; *) echo 'Backup must be in /backups/backup-*.' >&2; exit 1 ;; esac
test -f "$directory/READY"
test -f "$directory/MANIFEST"
# Only the fixed dump file is considered; never execute arbitrary paths in a checksum file.
cd "$directory"
test "$(wc -l < SHA256SUMS)" -eq 1
expected=$(cut -d ' ' -f 1 SHA256SUMS)
actual=$(sha256sum database.dump | cut -d ' ' -f 1)
test "$expected" = "$actual"
# createdb refuses an existing target. No drop, --clean or in-place restore path exists.
createdb --owner=support_app "$RESTORE_DATABASE"
pg_restore --dbname "$RESTORE_DATABASE" --single-transaction --exit-on-error \
    --no-owner --no-privileges --role=support_app database.dump
printf '%s\n' "Restored to isolated database: $RESTORE_DATABASE"
