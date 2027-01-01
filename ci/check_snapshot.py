"""Read-only check for the closed, single-document recovery fixture only."""

import sqlite3
from contextlib import closing
from hashlib import sha256
from uuid import UUID


def verify(root, tenant, notes):
    db = root / "db"
    media = root / "media" / "storeroom"
    if (
        root.is_symlink()
        or db.is_symlink()
        or media.is_symlink()
        or media.parent.is_symlink()
    ):
        raise ValueError("unexpected link")
    if set(root.iterdir()) != {db, media.parent} or set(media.parent.iterdir()) != {
        media
    }:
        raise ValueError("unexpected snapshot entry")
    with closing(
        sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as sql:
        if (
            sql.execute("pragma integrity_check").fetchall() != [("ok",)]
            or sql.execute("pragma foreign_key_check").fetchall()
        ):
            raise ValueError("invalid database")
        docs = sql.execute("select tenant,key,head from storeroom_document").fetchall()
        if docs != [(tenant, "log", len(notes))]:
            raise ValueError("wrong scope or head")
        for table in ("upload", "revision", "event"):
            if sql.execute(f"select count(*) from storeroom_{table}").fetchone() != (
                len(notes),
            ):
                raise ValueError("wrong inventory")
        rows = sql.execute("""
            select r.number,u.id,u.name,u.size,u.digest,u.request,u.expected
            from storeroom_revision r join storeroom_upload u
            on u.id=r.upload_id and u.document_id=r.document_id
            join storeroom_event e on e.revision_id=r.id
            where u.state='published' and u.withdrawn is null
            and u.storage='default' and u.version='' and u.pending_name=''
            order by r.number
        """).fetchall()
    ids = []
    for i, (row, data) in enumerate(zip(rows, notes, strict=True), 1):
        token = UUID(hex=row[1]).hex
        if row != (
            i,
            token,
            "storeroom/" + token,
            len(data),
            sha256(data).hexdigest(),
            str(i),
            i - 1,
        ):
            raise ValueError("wrong publication")
        path = media / token
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise ValueError("wrong content")
        ids.append(token)
    if {p.name for p in media.iterdir()} != set(ids):
        raise ValueError("unexpected media")
    return ids
