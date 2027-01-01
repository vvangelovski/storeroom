"""Two inspection teams photograph a synthetic depth gauge at pier 7."""

from hashlib import sha256

from .desk import require, start

KEY = "pier7"
TEAMS = {"east": 91, "west": 143}


def photo(team):
    # Binary grayscale PGM with a bright gauge against dark water.
    height = TEAMS[team]
    return (
        b"P5\n2048 2048\n255\n"
        + (bytes([height]) * 960 + b"\xff" * 128 + bytes([height]) * 960) * 2048
    )


def main():
    action = start("inspection", ["interrupt", "cross", "east", "west", "check"])
    from storeroom import documents as d
    from storeroom import multipart as m
    from storeroom.models import Revision, Upload

    if action == "check":
        for tenant in TEAMS:
            require(d.read_bytes(tenant, KEY, 1) == photo(tenant))
            require(Revision.objects.get(document__tenant=tenant).document.head == 1)
        require(Revision.objects.count() == Upload.objects.count() == 2)
        print("pier7 east 1 west 1 | both verified")
        return
    team = "west" if action in ("west", "cross") else "east"

    def allowed(doc, row):
        return doc.tenant == team and doc.key == KEY and row.author == team

    if action == "cross":
        east = Upload.objects.get(document__tenant="east")
        try:
            m.status("east", east.pk, authorize=allowed)
        except PermissionError:
            print("west denied east status")
            return
        raise RuntimeError("Tenant leak")
    data = photo(team)
    row = d.reserve(
        tenant=team,
        key=KEY,
        expected=0,
        request="morning",
        author=team,
        filename="gauge.pgm",
        content_type="image/x-portable-graymap",
        size=len(data),
        digest=sha256(data).hexdigest(),
        authorize=allowed,
    )
    if row.state in ("reserved", "staging"):
        received = dict(m.status(team, row.pk, authorize=allowed)["received"])
        for i, chunk in enumerate((data[: m.CHUNK], data[m.CHUNK :])):
            digest = sha256(chunk).hexdigest()
            if i in received:
                require(received[i] == digest)
            else:
                require(m.put(team, row.pk, i, chunk, digest=digest, authorize=allowed))
            if i == 0:
                require(
                    not m.put(team, row.pk, i, chunk, digest=digest, authorize=allowed)
                )
                if action == "interrupt":
                    print("east paused after 1 of 2")
                    return
        m.assemble(team, row.pk, authorize=allowed)
    print(team, "revision", d.finalize(team, row.pk, authorize=allowed).number)


if __name__ == "__main__":
    main()
