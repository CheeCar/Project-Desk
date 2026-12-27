"""On-demand verification of a project library. Return counts, never file identifiers."""
import os
import shutil
import sqlite3
import stat
import threading

from desk_catalog import native as message
import ledger
import library_backup
import library_objects as objects
import lifecycle

_scan = threading.Lock()


def _catalog(db, result):
    """Count references separately. Old inline versions have no recorded digest."""
    def has(name):
        return library_backup._has(db, name)
    entries = {}
    digests = set()
    versions = has("desk_file_versions")
    for table, held in (("desk_objects", False), ("desk_retained_objects", True)):
        if not has(table):
            continue
        for name, digest, size in db.execute("SELECT name,digest,size FROM " + table):
            try:
                objects._valid(name, digest, size)
            except ValueError:
                result["indexMismatch"] = True
                continue
            if name in entries or digest in digests:
                result["indexMismatch"] = True
                continue
            entries[name] = (digest, size, held)
            digests.add(digest)
    if versions:
        result["references"] = db.execute("SELECT count(*) FROM desk_file_versions").fetchone()[0]
        if db.execute("""SELECT 1 FROM desk_file_versions v JOIN attachments a ON a.id=v.item
                       WHERE v.kind='attachment' AND a.preview IS NOT NULL LIMIT 1""").fetchone():
            result["indexMismatch"] = True
    try:
        library_backup.manifest(db)
    except ValueError:
        result["indexMismatch"] = True

    def count(sql):
        return db.execute(sql).fetchone()[0]

    result["inline"] = count("SELECT count(*) FROM attachments WHERE preview IS NOT NULL")
    external = "SELECT item,version FROM desk_file_versions WHERE kind="
    missing = "SELECT count(*) FROM attachments a WHERE a.preview IS NULL"
    if versions:
        missing += " AND NOT EXISTS (SELECT 1 FROM desk_file_versions v WHERE v.kind='attachment' AND v.item=a.id)"
    result["unavailable"] = count(missing)
    for table, owner, key, kind in (("desk_library_versions", "desk_library", "item", "stored"),
                                    ("desk_attachment_versions", "attachments", "attachment", "attachment")):
        parts = []
        if has(table):
            result["inline"] += count("SELECT count(*) FROM " + table)
            parts.append(f"SELECT {key} AS item,version FROM {table}")
            if count(f"SELECT count(*) FROM {table} v LEFT JOIN {owner} t ON t.id=v.{key} "
                     "WHERE t.id IS NULL OR v.content IS NULL"):
                result["indexMismatch"] = True
        if versions:
            parts.append(external + "'" + kind + "'")
        if parts:
            rows = " UNION ALL ".join(parts)
            if db.execute(f"""SELECT 1 FROM ({rows}) GROUP BY item
                    HAVING min(version)!=1 OR max(version)!=count(*) OR
                    count(DISTINCT version)!=count(*) LIMIT 1""").fetchone():
                result["indexMismatch"] = True
    if has("desk_library"):
        parts = []
        if has("desk_library_versions"):
            parts.append("SELECT item,version,length(content) AS size FROM desk_library_versions")
        if versions:
            parts.append("""SELECT v.item,v.version,o.size FROM desk_file_versions v
                JOIN desk_objects o ON o.digest=v.digest WHERE v.kind='stored'""")
        rows = " UNION ALL ".join(parts) or "SELECT NULL AS item,NULL AS version,NULL AS size WHERE 0"
        if db.execute(f"""SELECT 1 FROM desk_library l LEFT JOIN ({rows}) v ON l.id=v.item
                GROUP BY l.id HAVING count(v.version)!=l.versions OR
                (l.folder=0 AND (l.versions<1 OR max(CASE WHEN v.version=l.versions THEN v.size END) IS NOT l.size))
                OR (l.folder!=0 AND l.versions!=0) LIMIT 1""").fetchone():
            result["indexMismatch"] = True
    return entries


def _files(entries, result):
    # Only indexed names may be opened. Unknown regular files are counted by
    # metadata alone. Do not trust a cached verification, even on a size match.
    folder = None
    try:
        with objects.directory() as folder:
            before = os.fstat(folder)
            verified = []
            with os.scandir(folder) as directory:
                for entry in directory:
                    if entry.name in entries:
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_dev == before.st_dev:
                            result["unindexed"] += 1
                        else:
                            result["unverified"] += 1
                    except OSError:
                        result["unverified"] += 1
            for name, (digest, size, held) in entries.items():
                try:
                    info = objects._stat(folder, name)
                    if info[0] != before.st_dev:
                        raise ValueError(objects.INVALID)
                    checked = objects.inspect(name, digest, size)
                    if info != objects._stat(folder, name) or checked and checked.stamp != info:
                        result["changed"] = True
                    elif checked is None:
                        result["retainedDamaged" if held else "damaged"] += 1
                        if info[2] != size:
                            result["sizeMismatch"] += 1
                    else:
                        verified.append(checked)
                        result["retained" if held else "verified"] += 1
                except FileNotFoundError:
                    result["retainedMissing" if held else "missing"] += 1
                except (OSError, ValueError):
                    result["unverified"] += 1
            for obj in verified:
                if obj.stamp != objects._stat(folder, obj.name):
                    result["changed"] = True
            after = os.fstat(folder)
            if (before.st_mtime_ns, before.st_ctime_ns) != (after.st_mtime_ns, after.st_ctime_ns):
                result["changed"] = True
    except FileNotFoundError:
        if folder is not None:
            result["changed"] = True
        else:
            for _, _, held in entries.values():
                result["retainedMissing" if held else "missing"] += 1
    except (OSError, ValueError):
        result["folderUnavailable"] = True


def check(db):
    """Use a short read transaction for metadata only, then revalidate the board."""
    ledger.require_lead(db)
    identity = lifecycle._board(db)
    if not _scan.acquire(blocking=False):
        raise ValueError(message("storage.check_busy"))
    try:
        result = dict(references=0, verified=0, inline=0, unavailable=0, missing=0, damaged=0,
                      sizeMismatch=0, indexMismatch=False, retained=0, retainedMissing=0,
                      retainedDamaged=0, unindexed=0, unverified=0, changed=False,
                      folderUnavailable=False, indexUnavailable=False, lowSpace=None, free=None)
        version = db.execute("PRAGMA data_version").fetchone()[0]
        try:
            entries = _catalog(db, result)
        except sqlite3.DatabaseError:
            result.update(indexMismatch=True, indexUnavailable=True)
        db.rollback()
        if not result["indexUnavailable"]:
            _files(entries, result)
        try:
            disk = shutil.disk_usage(ledger.FOLDER)
            result.update(free=disk.free, lowSpace=disk.free <= objects.reserve(disk))
        except OSError:
            pass
        db.execute("BEGIN")
        ledger.check_root(db)
        ledger.require_lead(db)
        if lifecycle._board(db) != identity:
            raise ValueError(objects.INVALID)
        if db.execute("PRAGMA data_version").fetchone()[0] != version:
            result["changed"] = True
        incomplete = (result["changed"] or result["unverified"] or result["folderUnavailable"] or result["indexUnavailable"]
                      or result["lowSpace"] is None or result["unavailable"])
        issues = any(result[k] for k in ("missing", "damaged", "indexMismatch", "unindexed",
                                        "retainedMissing", "retainedDamaged", "lowSpace"))
        result["status"] = "incomplete" if incomplete else "attention" if issues else "ok"
        return result
    finally:
        _scan.release()
