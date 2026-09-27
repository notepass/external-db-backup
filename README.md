# external-db-backup

Small container that takes a logical database dump (PostgreSQL or MariaDB) and
writes it to a shared volume. It is intended to run as an ArgoCD **PreSync**
hook so that every application update is gated behind a fresh database dump.

The image is published to `ghcr.io/notepass/external-db-backup` from version
tags (`vX.Y.Z`).

## Environment variables

| Variable          | Required | Default    | Description                                                  |
| ----------------- | -------- | ---------- | ------------------------------------------------------------ |
| `APP_NAME`        | yes      | -          | Application name, used as the backup subdirectory.           |
| `DB_TYPE`         | yes      | -          | `postgres` or `mariadb`.                                     |
| `DB_HOST`         | yes      | -          | Database host.                                               |
| `DB_PORT`         | no       | `5432`/`3306` | Database port.                                            |
| `DB_NAME`         | yes      | -          | Database name.                                               |
| `DB_USER`         | yes      | -          | Database user.                                               |
| `DB_PASS`         | yes      | -          | Database password.                                           |
| `TARGET_REVISION` | no       | `unknown`  | Git revision being deployed (short SHA).                     |
| `RETENTION_DAYS`  | no       | `120`      | Dumps older than this are pruned.                            |
| `BACKUP_ROOT`     | no       | `/backups` | Mount point of the shared backup volume.                     |
| `LOG_LEVEL`       | no       | `INFO`     | Python log level.                                            |

## Naming and skipping

Dumps are written to `${BACKUP_ROOT}/${APP_NAME}/`:

```
<source-revision>__<target-revision>.dump      # postgres (pg_dump -Fc)
<source-revision>__<target-revision>.sql.gz    # mariadb (mariadb-dump | gzip)
```

* `<source-revision>` is read from `${APP_NAME}/.last-revision` (the last
  target revision that was successfully backed up) and is `init` when unset.
* If a dump for `<target-revision>` already exists, the run exits `0` without
  dumping. This makes repeated syncs (self-heal, drift) cheap and idempotent.
* Dumps are written to a `.part` file and atomically renamed only after they
  pass verification (`pg_restore --list` / `gzip -t`).
* Files older than `RETENTION_DAYS` are removed after a successful dump.

Any failure exits non-zero, which fails the ArgoCD PreSync hook and therefore
blocks the application update.

## Building

```bash
docker build -t ghcr.io/notepass/external-db-backup:dev ./docker
```
