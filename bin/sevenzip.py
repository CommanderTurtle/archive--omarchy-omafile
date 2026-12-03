"""7-Zip owns the formats; Omafile owns path selection and conflict decisions."""
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
from pathlib import Path


class ArchiveError(ValueError):
    pass


def member(name):
    if os.sep == "\\":
        name = name.replace("\\", "/")
    if (not name or "\\" in name or re.match(r"^[A-Za-z]:", name)
            or any(ord(c) < 32 or ord(c) == 127 for c in name)
            or any(p in ("", ".", "..") for p in name.split("/"))):
        raise ArchiveError("Cannot safely address archive member: %r" % name)
    return name


def stamp(path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode):
        raise ArchiveError("Choose a regular archive file")
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def checked(event):
    if event.is_set():
        raise ArchiveError("Cancelled")


def run(exe, args, event, cwd=None, output=None, limit=32 << 20):
    checked(event)
    with subprocess.Popen([exe, *args], cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=output if output is not None else subprocess.PIPE,
                          stderr=subprocess.PIPE, env={**os.environ, "LC_ALL": "C.UTF-8"}) as proc:
        out, err, overflow = bytearray(), bytearray(), threading.Event()

        def drain(pipe, buf, cap):
            with pipe:
                while chunk := pipe.read(65536):
                    if len(buf) + len(chunk) > cap:
                        overflow.set()
                        proc.kill()
                        return
                    buf.extend(chunk)

        threads = [threading.Thread(target=drain, args=(proc.stderr, err, 65536))]
        if proc.stdout is not None:
            threads.append(threading.Thread(target=drain, args=(proc.stdout, out, limit)))
        for thread in threads:
            thread.start()
        try:
            while proc.poll() is None:
                try:
                    proc.wait(.15)
                except subprocess.TimeoutExpired:
                    checked(event)
        finally:
            if proc.poll() is None:
                proc.kill()
            for thread in threads:
                thread.join()
        if overflow.is_set():
            raise ArchiveError("7-Zip output exceeds the listing limit")
        if proc.returncode:
            raise ArchiveError(err.decode("utf-8", "replace").strip() or "7-Zip exited with code %d" % proc.returncode)
        return out.decode("utf-8") if out else ""


def formats(exe, event):
    readable, writable = set(), {}
    for line in run(exe, ["i", "-sccUTF-8"], event).splitlines():
        match = re.match(r"^\s*(?:\d+\s+)?([\w.+-]{12,})(?:\s+[.a-z0-9]{5})?\s{2,}(\S+)\s{2,}(.+)", line)
        if not match:
            continue
        flags, kind, tail = match.groups()
        extensions = []
        for token in re.split(r"\s{2,}", tail, maxsplit=1)[0].split():
            if token == "(.tar)":
                continue
            if not re.fullmatch(r"[a-z0-9]+", token) or (len(token) == 1 and token != "a"):
                break
            extensions.append(token)
        readable.update(extensions)
        if flags.startswith("C") and extensions and kind.lower() != "hash":
            writable[kind.lower()] = extensions[0]
    return dict(extensions=sorted(readable), formats=writable)


def listing(exe, path, event):
    before = stamp(path)
    text = run(exe, ["l", "-slt", "-sccUTF-8", "--", str(path)], event).replace("\r\n", "\n")
    header, sep, body = text.partition("\n----------\n")
    kind = re.search(r"^Type = (.+)$", header, re.M)
    if not sep or not kind:
        raise ArchiveError("7-Zip did not return an archive directory")
    body = re.sub(r"\n\n\nWarnings: \d+\s*$", "", body)
    rows = {}
    for block in body.strip("\n").split("\n\n"):
        if not block:
            continue
        rec = {}
        for line in block.split("\n"):
            key, eq, val = line.partition(" = ")
            if not eq or key in rec:
                raise ArchiveError("Ambiguous multiline archive metadata")
            rec[key] = val
        if "Path" not in rec or len(rows) >= 100000:
            raise ArchiveError("Invalid or oversized archive directory")
        name = member(rec["Path"])
        if name in rows:
            raise ArchiveError("Archive contains duplicate member names")
        attrs = rec.get("Attributes", "")
        directory = rec.get("Folder") == "+" or attrs.startswith("D") or bool(re.search(r"(?:^| )d[rwx-]{9}", attrs))
        special = any(rec.get(k, "") not in ("", "-") for k in ("Symbolic Link", "Hard Link", "Alternate Stream", "Anti")) or bool(re.search(r"(?:^| )[lbcp s][rwx-]{9}", attrs))
        rows[name] = dict(path=name, folder=directory, special=special, size=int(rec.get("Size") or 0),
                          packed=rec.get("Packed Size", ""), modified=rec.get("Modified", ""),
                          method=rec.get("Method", ""), crc=rec.get("CRC", ""), encrypted=rec.get("Encrypted") == "+")
    for name in tuple(rows):
        parts = name.split("/")
        for i in range(1, len(parts)):
            parent = "/".join(parts[:i])
            row = rows.setdefault(parent, dict(path=parent, folder=True, implicit=True))
            if not row["folder"] or row.get("special"):
                raise ArchiveError("Conflicting directory entries in archive")
    if stamp(path) != before:
        raise ArchiveError("Archive changed while reading; reopen it")
    return kind[1].lower(), rows, before, bool(re.search(r"^(?:Volumes = (?!1$)\d+|Multi-Volume = \+)$", header, re.M))


def unique(name, exists):
    path = Path(name)
    i = 2
    while True:
        candidate = str(path.with_name("%s (%d)%s" % (path.stem, i, path.suffix))).replace(os.sep, "/")
        if not exists(candidate):
            return candidate
        i += 1


def opts(kind, req):
    flags = ["-t" + kind]
    for key, switch, upper in (("level", "-mx=", 9), ("threads", "-mmt=", 256)):
        v = str(req.get(key, ""))
        if v:
            if not v.isdecimal() or not (int(key == "threads") <= int(v) <= upper):
                raise ArchiveError("Invalid " + key)
            flags.append(switch + str(int(v)))
    method = req.get("method", "")
    allowed = {"7z": ("LZMA2", "LZMA", "PPMd", "BZip2", "Copy"), "zip": ("Deflate", "Deflate64", "BZip2", "LZMA", "PPMd", "Copy")}
    if method:
        if method not in allowed.get(kind, ()):
            raise ArchiveError("Unsupported compression method")
        flags.append(("-m0=" if kind == "7z" else "-mm=") + method)
    return flags


def selected(rows, names, prefix):
    if prefix:
        member(prefix)
    if names is None:
        return list(rows)
    roots = set(names)
    if not roots or not roots <= rows.keys() or any(prefix and not n.startswith(prefix + "/") for n in roots):
        raise ArchiveError("Select members in the current archive folder")
    return [n for n in rows if n in roots or any(p in roots for p in parents(n))]


def parents(name):
    while "/" in name:
        name = name.rsplit("/", 1)[0]
        yield name


def edit(exe, path, version, kind, event, update):
    # Native updates may rewrite the whole file. Publish only a successful, complete archive.
    with tempfile.TemporaryDirectory(prefix=".omafile-7z-", dir=path.parent) as d:
        working = Path(d) / ("edit." + kind)
        if version is not None:
            shutil.copy2(path, working)
        update(working)
        checked(event)
        if version is None:
            os.link(working, path)  # Exclusive create; never clobber an existing archive.
        elif stamp(path) == version:
            os.replace(working, path)
        else:
            raise ArchiveError("Archive changed; original left untouched")


def remove_members(exe, working, names, event):
    if not names:
        return
    # List files carry one literal name per line; member() rules out line separators.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=working.parent, delete=False) as f:
        f.writelines(member(n) + "\n" for n in names)
    run(exe, ["d", "-spd", "-ssc", "-scsUTF-8", str(working), "@" + f.name], event)


def process(exe, req, event, conflict, deliver):
    action = req["action"]
    if action == "probe":
        return formats(exe, event)
    path = Path(req["path"])
    if not path.is_absolute():
        raise ArchiveError("Choose an absolute archive path")
    create = action == "create"
    if create:
        kind, rows, version, multi = req.get("format", "7z"), {}, None, False
        if os.path.lexists(path):
            raise ArchiveError("An archive with this name already exists")
    else:
        kind, rows, version, multi = listing(exe, path, event)
    if action == "list":
        return dict(kind=kind, rows=list(rows.values()), multipart=multi)
    writing = action in ("create", "add", "move")
    if writing and (multi or kind not in formats(exe, event)["formats"]):
        raise ArchiveError("This archive format is read-only")
    if writing and not create and kind not in ("7z", "zip", "tar", "wim"):
        raise ArchiveError("Single-stream formats cannot be edited in place")
    prefix = member(req["folder"]) if req.get("folder") else ""
    if prefix and not rows.get(prefix, {}).get("folder"):
        raise ArchiveError("Archive folder no longer exists")
    if action in ("extract", "move"):
        dest = Path(req["dest"])
        if not dest.is_absolute() or not dest.is_dir():
            raise ArchiveError("Choose an existing destination folder")
        names = selected(rows, req.get("members"), prefix)
        if action == "move" and not req.get("members"):
            raise ArchiveError("Select members to move")
        # Only explicit extraction materializes data. Streams never follow an archive's link.
        with tempfile.TemporaryDirectory(prefix=".omafile-extract-", dir=dest) as tmp:
            stage = Path(tmp)
            mapped = {}
            for name in names:
                checked(event)
                rec = rows[name]
                if rec.get("special"):
                    raise ArchiveError("Cannot extract a link or special file: " + name)
                rel = name[len(prefix)+1:] if prefix else name
                target = stage / rel
                head = (dest / rel.split("/")[0]).resolve()
                if path.resolve().is_relative_to(head) or stage.resolve().is_relative_to(head):
                    raise ArchiveError("Choose another destination; a member would overwrite the archive")
                mapped[name] = target
                if rec["folder"]:
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as f:
                        run(exe, ["x", "-so", "-spd", "-ssc", "--", str(path), name], event, output=f)
                    if target.stat().st_size != rec["size"]:
                        raise ArchiveError("Incomplete member: " + name)
            if stamp(path) != version:
                raise ArchiveError("Archive changed during extraction")
            result = deliver(list(stage.iterdir()), dest) if mapped else {}
            if action == "move" and not result.get("errors"):
                gone = {n for n in mapped if not os.path.lexists(mapped[n])}
                remove = [n for n in gone if not rows[n].get("implicit") and not any(p in gone and not rows[p].get("implicit") for p in parents(n))]
                if remove:
                    edit(exe, path, version, kind, event, lambda w: remove_members(exe, w, remove, event))
            return result
    if action not in ("create", "add"):
        raise ArchiveError("Unknown archive action")
    sources = [Path(s) for s in req.get("sources", [])]
    if not sources or any(not s.is_absolute() for s in sources):
        raise ArchiveError("Choose files or folders to add")
    if kind in ("gzip", "bzip2", "xz") and (len(sources) != 1 or not sources[0].is_file()):
        raise ArchiveError("This format stores one file; choose 7z, zip or tar for a folder")
    exists = dict((n, r["folder"]) for n, r in rows.items())
    removed, skipped = set(), 0
    with tempfile.TemporaryDirectory(prefix=".omafile-input-") as tmp:
        stage = Path(tmp)
        def place(src, name):
            nonlocal skipped
            checked(event)
            s = src.lstat()
            folder = stat.S_ISDIR(s.st_mode)
            if not folder and not stat.S_ISREG(s.st_mode):
                raise ArchiveError("Cannot add a link or special file: " + str(src))
            member(name)
            if name in exists:
                choice = conflict(str(src), name, folder and exists[name], exists[name] and not folder)
                if choice == "skip":
                    skipped += 1
                    return
                if choice == "rename":
                    name = unique(name, exists.__contains__)
                elif choice == "overwrite":
                    removed.update(p for p in rows if p == name or p.startswith(name + "/"))
                    for p in list(exists):
                        if p == name or p.startswith(name + "/"):
                            del exists[p]
                    old = stage / name
                    if old.is_dir():
                        shutil.rmtree(old)
                    elif old.exists():
                        old.unlink()
                elif choice != "merge" or not (exists[name] and folder):
                    raise ArchiveError("Cancelled")
            exists[name] = folder
            target = stage / name
            if folder:
                target.mkdir(parents=True, exist_ok=True)
                for child in sorted(src.iterdir()):
                    place(child, name + "/" + child.name)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(src, target)
                except OSError:
                    shutil.copy2(src, target)
        for src in sources:
            if src.resolve() == path.resolve() or stage.resolve().is_relative_to(src.resolve()):
                raise ArchiveError("Cannot include the archive or staging directory in itself")
            place(src, (prefix + "/" if prefix else "") + src.name)
        if not any(stage.iterdir()):
            return dict(skipped=skipped)
        def write(w):
            remove_members(exe, w, [n for n in removed if not rows[n].get("implicit") and not any(p in removed and not rows[p].get("implicit") for p in parents(n))], event)
            run(exe, ["a", *opts(kind, req), "-spd", "-ssc", "--", str(w), "."], event, cwd=stage)
        edit(exe, path, version, kind, event, write)
    return dict(skipped=skipped)
