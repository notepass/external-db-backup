#!/usr/bin/env python3
"""Pre-update logical database backup tool.

Runs as an ArgoCD PreSync hook. Dumps a single database (PostgreSQL or
MariaDB) using credentials supplied through environment variables and writes
the dump to a shared backup volume.

Dumps are named by the source and target Git revision:

    <source-revision>__<target-revision>.<ext>

A dump for the target revision is only created once; re-syncs of the same
revision are skipped. Dumps older than RETENTION_DAYS are pruned.
"""

import glob
import gzip
import logging
import os
import shutil
import subprocess
import sys
import time

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="[%(levelname)s] %(message)s",
    stream=sys.stderr,
)
log = logging.getLogger("db-backup")

DEFAULT_PORTS = {"postgres": "5432", "mariadb": "3306"}
DUMP_EXTENSIONS = {"postgres": "dump", "mariadb": "sql.gz"}
MARKER_FILE = ".last-revision"


def get_env(name, default=None, required=False):
    value = os.environ.get(name, default)
    if required and not value:
        log.error("Required environment variable %s is not set", name)
        sys.exit(2)
    return value


def run(cmd, **kwargs):
    log.debug("Running: %s", " ".join(cmd))
    result = subprocess.run(cmd, **kwargs)
    if result.returncode != 0:
        raise RuntimeError(
            "Command failed ({0}): {1}".format(result.returncode, " ".join(cmd))
        )
    return result


def dump_postgres(path, host, port, user, password, db):
    env = dict(os.environ, PGPASSWORD=password)
    run(
        ["pg_dump", "-h", host, "-p", port, "-U", user, "-Fc", "-f", path, db],
        env=env,
    )
    # Verify the archive is readable before publishing it.
    run(["pg_restore", "--list", path], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def dump_mariadb(path, host, port, user, password, db):
    env = dict(os.environ, MYSQL_PWD=password)
    # Pipe the dump through a real gzip stream: passing a GzipFile as
    # subprocess stdout would use the underlying file descriptor and write
    # the SQL uncompressed, breaking the gzip verification below.
    proc = subprocess.Popen(
        [
            "mariadb-dump",
            "-h", host,
            "-P", port,
            "-u", user,
            "--single-transaction",
            "--quick",
            "--routines",
            "--triggers",
            "--events",
            "--databases",
            db,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        with gzip.open(path, "wb") as out:
            shutil.copyfileobj(proc.stdout, out)
    finally:
        proc.stdout.close()
    # mariadb-dump warnings are small, so draining stderr after the stdout
    # copy cannot realistically deadlock on the pipe buffer.
    stderr = proc.stderr.read()
    proc.stderr.close()
    if proc.wait() != 0:
        raise RuntimeError(
            "mariadb-dump failed: {0}".format(
                stderr.decode(errors="replace").strip()
            )
        )
    run(["gzip", "-t", path])


def prune(directory, retention_days):
    cutoff = time.time() - retention_days * 86400
    removed = 0
    for entry in glob.glob(os.path.join(directory, "*")):
        name = os.path.basename(entry)
        if name.startswith(".") or not os.path.isfile(entry):
            continue
        if os.path.getmtime(entry) < cutoff:
            os.remove(entry)
            removed += 1
            log.info("Pruned old dump %s", entry)
    return removed


def main():
    app = get_env("APP_NAME", required=True)
    db_type = get_env("DB_TYPE", required=True).strip().lower()
    if db_type not in DEFAULT_PORTS:
        log.error("Unsupported DB_TYPE %r (expected postgres or mariadb)", db_type)
        return 2
    host = get_env("DB_HOST", required=True)
    db = get_env("DB_NAME", required=True)
    user = get_env("DB_USER", required=True)
    password = get_env("DB_PASS", required=True)
    port = get_env("DB_PORT", DEFAULT_PORTS[db_type])
    retention = int(get_env("RETENTION_DAYS", "120"))
    root = get_env("BACKUP_ROOT", "/backups")
    target = (get_env("TARGET_REVISION", "") or "").strip() or "unknown"

    if target.startswith("$"):
        log.warning(
            "TARGET_REVISION %r does not look like an expanded revision", target
        )

    app_dir = os.path.join(root, app)
    os.makedirs(app_dir, exist_ok=True)

    ext = DUMP_EXTENSIONS[db_type]

    existing = glob.glob(os.path.join(app_dir, "*__{0}.{1}".format(target, ext)))
    if existing:
        log.info(
            "Dump for target revision %s already exists (%s); skipping",
            target,
            os.path.basename(existing[0]),
        )
        return 0

    marker = os.path.join(app_dir, MARKER_FILE)
    source = "init"
    if os.path.exists(marker):
        with open(marker) as fh:
            source = fh.read().strip() or "init"

    final_path = os.path.join(app_dir, "{0}__{1}.{2}".format(source, target, ext))
    tmp_path = final_path + ".part"
    for leftover in glob.glob(tmp_path + "*"):
        os.remove(leftover)

    log.info(
        "Backing up %s database '%s' on %s:%s -> %s",
        db_type,
        db,
        host,
        port,
        os.path.basename(final_path),
    )

    try:
        if db_type == "postgres":
            dump_postgres(tmp_path, host, port, user, password, db)
        else:
            dump_mariadb(tmp_path, host, port, user, password, db)
        os.replace(tmp_path, final_path)
    except Exception as exc:  # noqa: BLE001
        log.error("Backup failed: %s", exc)
        for leftover in glob.glob(tmp_path + "*"):
            try:
                os.remove(leftover)
            except OSError:
                pass
        return 1

    with open(marker, "w") as fh:
        fh.write(target + "\n")

    log.info("Backup written: %s (%d bytes)", final_path, os.path.getsize(final_path))

    removed = prune(app_dir, retention)
    log.info("Retention: removed %d dump(s) older than %d days", removed, retention)
    return 0


if __name__ == "__main__":
    sys.exit(main())
