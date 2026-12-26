"""Project-scoped objects on a private POSIX filesystem.

Open each directory relative to a pinned parent without following links. Writers
stage in the destination directory so readers only ever see complete objects.
"""

import json
import os
import shutil
import stat
import tempfile
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote
from uuid import uuid4

import click

from tracecraft.s3 import PreconditionFailed
from tracecraft.protocol import MEMORY_EDIT_BYTES

_ANY = object()


def _segment(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or not value.isprintable()
        or value in (".", "..")
        or "/" in value
        or "\\" in value
    ):
        raise click.ClickException("Invalid local project or object path.")
    # Preserve case-sensitive keys even on case-folding, normalizing filesystems.
    # A leading dot is reserved for staging files.
    return "".join(
        chr(b) if b in b"abcdefghijklmnopqrstuvwxyz0123456789_-" or (i and b == 46) else f"%{b:02x}"
        for i, b in enumerate(value.encode())
    )


def _parts(key):
    if not isinstance(key, str):
        raise click.ClickException("Expected a local object key.")
    return [_segment(part) for part in key.split("/")]


def _open_dir(parent, name, create=False):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        return os.open(name, flags, dir_fd=parent)
    except FileNotFoundError:
        if not create:
            raise
        with suppress(FileExistsError):
            os.mkdir(name, mode=0o700, dir_fd=parent)
        return os.open(name, flags, dir_fd=parent)


def _regular(parent, name):
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise click.ClickException("Expected a regular local object without symlinks.")
    return info


def _walk(parent, prefix):
    for name in os.listdir(parent):
        if name.startswith("."):
            continue
        part = unquote(name)
        if _segment(part) != name:
            continue
        key = prefix + part
        with suppress(FileNotFoundError):  # Concurrent delete.
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                child = _open_dir(parent, name)
                try:
                    yield from _walk(child, key + "/")
                finally:
                    os.close(child)
            elif stat.S_ISREG(info.st_mode):
                yield key, info


class Local:
    def __init__(self, bucket, project):
        if os.name != "posix":
            raise click.ClickException("Local storage requires a POSIX filesystem.")
        root = Path(bucket)
        if not root.is_absolute() or root == root.parent or ".." in root.parts:
            raise click.ClickException("Use an absolute directory for the local --bucket.")
        self.bucket = str(root.parent.resolve() / root.name)
        self.project = project
        self.path = Path(self.bucket) / _segment(project)

    @contextmanager
    def _directory(self, parts=(), *, create=False):
        try:
            fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
            try:
                for index, name in enumerate((*self.path.parts[1:], *parts), start=1):
                    child = _open_dir(fd, name, create)
                    os.close(fd)
                    fd = child
                    if index == len(self.path.parts) - 1:
                        info = os.fstat(fd)
                        if info.st_uid != os.getuid() or info.st_mode & 0o077:
                            raise click.ClickException(
                                "Local project directory must be user-owned and private (0700)."
                            )
                yield fd
            finally:
                os.close(fd)
        except FileNotFoundError:
            raise
        except OSError as exc:
            raise click.ClickException(f"Local storage failed: {exc.strerror}") from exc

    def ensure_bucket(self):
        with self._directory(create=True):
            pass

    @contextmanager
    def _project_lock(self):
        """Serialize publication and deletion across cooperating local processes.

        Lock the directory, which stays in place across atomic file replacements.
        Closing its private descriptor releases the lock, including after a crash.
        """
        import fcntl

        with self._directory() as project:
            fcntl.flock(project, fcntl.LOCK_EX)
            yield

    def _check_expected(self, key, expected):
        try:
            current = self.get_json(key, max_bytes=MEMORY_EDIT_BYTES)
            # A JSON boolean and the number 1 must not compare equal.
            if not isinstance(current, dict) or json.dumps(current, sort_keys=True) != json.dumps(
                expected, sort_keys=True
            ):
                raise PreconditionFailed(key)
        except (TypeError, ValueError, RecursionError) as exc:
            raise PreconditionFailed(key) from exc

    @contextmanager
    def _write(self, key, conditional=False, *, expected=_ANY):
        *parents, name = _parts(key)
        with self._directory(parents, create=expected is _ANY) as fd:
            tmp = "." + uuid4().hex
            handle = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
            try:
                with os.fdopen(handle, "wb") as stream:
                    yield stream
                    stream.flush()
                    os.fsync(stream.fileno())
                # Stage large uploads without blocking unrelated project writes.
                with self._project_lock():
                    with suppress(FileNotFoundError):
                        _regular(fd, name)
                    if expected is not _ANY:
                        self._check_expected(key, expected)
                    if conditional:
                        try:
                            os.link(tmp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                        except FileExistsError as exc:
                            raise PreconditionFailed(key) from exc
                    else:
                        os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
            finally:
                with suppress(FileNotFoundError):
                    os.unlink(tmp, dir_fd=fd)

    @contextmanager
    def _read(self, key):
        *parents, name = _parts(key)
        with self._directory(parents) as fd:
            _regular(fd, name)
            handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(handle, "rb") as stream:
                if not stat.S_ISREG(os.fstat(handle).st_mode):
                    raise click.ClickException("Invalid local object.")
                yield stream

    def put_json(self, key, data, if_none_match=False):
        with self._write(key, if_none_match) as stream:
            stream.write(json.dumps(data, indent=2).encode())

    def replace_json(self, key, data, *, expected):
        """Replace a decision only if its complete JSON object still matches."""
        try:
            with self._write(key, expected=expected) as stream:
                stream.write(json.dumps(data, indent=2).encode())
        except FileNotFoundError as exc:
            raise PreconditionFailed(key) from exc

    def get_json(self, key, *, max_bytes=None):
        if max_bytes is not None and (type(max_bytes) is not int or max_bytes < 0):
            raise ValueError("Expected a non-negative byte budget")
        try:
            with self._read(key) as stream:
                data = stream.read() if max_bytes is None else stream.read(max_bytes + 1)
                if max_bytes is not None and len(data) > max_bytes:
                    raise ValueError("JSON record exceeds read budget")
                return json.loads(data)
        except FileNotFoundError:
            return None

    def put_file(self, key, local_path):
        with open(local_path, "rb") as source, self._write(key) as target:
            shutil.copyfileobj(source, target)

    def get_file(self, key, local_path):
        destination = Path(local_path)
        try:
            with self._read(key) as source:
                target = tempfile.NamedTemporaryFile(dir=destination.parent, delete=False)
                tmp = Path(target.name)
                try:
                    with target:
                        shutil.copyfileobj(source, target)
                    tmp.replace(destination)
                finally:
                    tmp.unlink(missing_ok=True)
        except FileNotFoundError as exc:
            raise click.ClickException("Local object or destination directory missing.") from exc

    def exists(self, key):
        *parents, name = _parts(key)
        with suppress(FileNotFoundError):
            with self._directory(parents) as fd:
                _regular(fd, name)
                return True
        return False

    def delete(self, key):
        *parents, name = _parts(key)
        with suppress(FileNotFoundError):
            with self._directory(parents) as fd, self._project_lock():
                _regular(fd, name)
                os.unlink(name, dir_fd=fd)

    def list_keys(self, prefix="", detail=False, start_after=None):
        if prefix:
            _parts(prefix.removesuffix("/"))
        base, separator, _ = prefix.rpartition("/")
        entries = {}
        with suppress(FileNotFoundError):
            with self._directory(_parts(base) if base else ()) as fd:
                for key, info in _walk(fd, base + separator):
                    if key.startswith(prefix) and (not start_after or key > start_after):
                        entries[key] = info
        if not detail:
            return sorted(entries)
        return [
            {
                "key": key,
                "size": info.st_size,
                "last_modified": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(),
            }
            for key, info in sorted(entries.items())
        ]
