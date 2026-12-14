#!/bin/sh
set -eu
umask 077
directory=$(mktemp -d /backups/backup-XXXXXXXXXXXX)
pg_dump --format=custom --no-owner --no-privileges \
    --exclude-table-data=public.support_serviceheartbeat --file "$directory/database.dump.partial"
mv "$directory/database.dump.partial" "$directory/database.dump"
cd "$directory"
sha256sum database.dump > SHA256SUMS
printf '%s\n' "format=1" "release=$RELEASE_ID" "created_utc=$(date -u +%FT%TZ)" > MANIFEST
# READY is written last. Failed dumps never become restorable bundles.
touch READY
printf '%s\n' "Backup ready: $directory"
