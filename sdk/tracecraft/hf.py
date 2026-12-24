"""HuggingFace Buckets backend — same interface as s3.py, uses HfFileSystem."""

import json
from datetime import datetime, timezone

import click

from tracecraft.config import load_config


class HF:
    def __init__(self, bucket, project, token=None, private=True):
        from huggingface_hub import HfFileSystem

        self.fs = HfFileSystem(token=token)
        self.bucket = bucket  # e.g. "username/my-bucket"
        self.project = project
        self.token = token
        self.private = private  # safe default: private (these hold internal traces)
        self.base = f"hf://buckets/{bucket}"

    @classmethod
    def from_config(cls):
        cfg = load_config()
        return cls(
            bucket=cfg["bucket"],
            project=cfg["project"],
            token=cfg.get("hf_token"),
        )

    def _path(self, key):
        return f"{self.base}/{self.project}/{key}"

    def _raise_write_error(self, e):
        """Translate raw HfFileSystem write errors into actionable ones.

        A put against a bucket that doesn't exist surfaces as a cryptic
        'repository and revision' / 404 resolution error from HfFileSystem —
        name the bucket and say what to do instead.
        """
        msg = str(e)
        if isinstance(e, FileNotFoundError) or (
            "Repository Not Found" in msg or "repository and revision" in msg or "404" in msg
        ):
            raise click.ClickException(
                f"HF write failed: bucket '{self.bucket}' was not found.\n"
                f"Run `tracecraft init --backend hf --bucket {self.bucket} ...` to create it, "
                f"and check the bucket handle is 'username/bucket-name'."
            )
        raise click.ClickException(f"HF write failed: {e}")

    def put_json(self, key, data, if_none_match=False):
        try:
            path = self._path(key)
            if if_none_match:
                # HfFileSystem has no native conditional PUT — best-effort check-then-write.
                # This is racy, but documented; S3-compatible backends use IfNoneMatch=* for safety.
                if self.fs.exists(path):
                    from tracecraft.s3 import PreconditionFailed

                    raise PreconditionFailed(key)
            with self.fs.open(path, "w") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            from tracecraft.s3 import PreconditionFailed

            if isinstance(e, PreconditionFailed):
                raise
            self._raise_write_error(e)

    def get_json(self, key, *, max_bytes=None):
        try:
            path = self._path(key)
            if max_bytes is not None:
                # The MCP process outlives a single invocation. Bypass cached directory metadata.
                self.fs.invalidate_cache()
                with self.fs.open(path, "rb", block_size=max_bytes) as f:
                    data = f.read(max_bytes + 1)
                    if len(data) > max_bytes:
                        raise ValueError("JSON record exceeds read budget")
                    return json.loads(data)
            if not self.fs.exists(path):
                return None
            with self.fs.open(path, "r") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except Exception as e:
            raise click.ClickException(f"HF get failed: {e}")

    @staticmethod
    def _entry_detail(info):
        """Normalize an HfFileSystem info dict to (size, last_modified).

        Bucket-backed paths report timestamps as 'mtime'/'uploaded_at';
        repo-backed paths use 'last_commit' (dict or object with .date), and
        it's only populated when the filesystem expands info. Tolerate all of
        them, plus datetime / epoch-number / string values.
        """
        size = info.get("size") or 0
        lc = info.get("last_commit")
        date = getattr(lc, "date", None)
        if date is None and isinstance(lc, dict):
            date = lc.get("date")
        if date is None:
            for field in ("last_modified", "mtime", "uploaded_at"):
                if info.get(field) is not None:
                    date = info[field]
                    break
        if hasattr(date, "isoformat"):
            return size, date.isoformat()
        if isinstance(date, (int, float)):
            return size, datetime.fromtimestamp(date, tz=timezone.utc).isoformat()
        return size, date

    def list_keys(self, prefix="", detail=False, start_after=None):
        """Same contract as S3.list_keys. HfFileSystem has no server-side
        StartAfter, so start_after is filtered client-side (correct, just not
        cheaper than a full list). Results are sorted to match S3's ordering.
        A missing prefix lists as empty via the FileNotFoundError handler —
        no separate exists() round-trip.
        """
        try:
            # Long-lived workspaces and listeners must see other machines’ writes.
            if hasattr(self.fs, "invalidate_cache"):
                self.fs.invalidate_cache()
            path = self._path(prefix)
            base_prefix = f"buckets/{self.bucket}/{self.project}/"

            def strip(entry):
                return entry[len(base_prefix) :] if entry.startswith(base_prefix) else entry

            # find() is recursive and matches S3 list semantics
            infos = self.fs.find(path, detail=True) if detail else self.fs.find(path, detail=False)
            results = []
            for entry_path in sorted(infos):
                key = strip(entry_path)
                if start_after and key <= start_after:
                    continue
                if detail:
                    size, last_modified = self._entry_detail(infos[entry_path])
                    results.append({"key": key, "size": size, "last_modified": last_modified})
                else:
                    results.append(key)
            return results
        except FileNotFoundError:
            return []
        except Exception as e:
            raise click.ClickException(f"HF list failed: {e}")

    def exists(self, key):
        try:
            return self.fs.exists(self._path(key))
        except FileNotFoundError:
            return False
        except Exception as e:
            # "Not found" is a legitimate False; "unauthorized" is not — swallowing
            # it makes a bad token look like an empty bucket (and lets a best-effort
            # claim race past its check-then-write guard).
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status in (401, 403) or "unauthorized" in str(e).lower():
                raise click.ClickException(
                    f"HF auth error while checking '{key}': {e}\n"
                    f"Check that your token (--hf-token / HF_TOKEN) has read access "
                    f"to '{self.bucket}'."
                )
            return False

    def delete(self, key):
        try:
            self.fs.rm(self._path(key))
        except FileNotFoundError:
            pass
        except Exception as e:
            raise click.ClickException(f"HF delete failed: {e}")

    def put_file(self, key, local_path):
        try:
            self.fs.put(local_path, self._path(key))
        except Exception as e:
            self._raise_write_error(e)

    def get_file(self, key, local_path):
        try:
            self.fs.get(self._path(key), local_path)
        except Exception as e:
            raise click.ClickException(f"HF download failed: {e}")

    def ensure_bucket(self):
        """Create the HF bucket if it doesn't exist (private by default).

        Previously a no-op, which made `init` against a brand-new bucket fail with a
        cryptic error on the first write (issue #7). HF buckets default to *public*
        on creation, which is a privacy footgun for a tool that stores internal
        memory/transcripts (issue #8) — so we create them private unless the caller
        opts out via `private=False`.
        """
        try:
            from huggingface_hub import HfApi

            HfApi(token=self.token).create_bucket(self.bucket, private=self.private, exist_ok=True)
        except Exception as e:
            # Fall back to the old behavior: let the first write validate access,
            # but surface a useful hint instead of a cryptic one.
            raise click.ClickException(
                f"Could not ensure HF bucket '{self.bucket}' exists: {e}\n"
                f"Create it first at https://huggingface.co/new-bucket (set it Private), "
                f"or check your --hf-token has write access."
            )

    def bucket_privacy(self):
        """Return the bucket's *actual* visibility: True=private, False=public,
        None if it can't be determined (network error, no permission).

        Read back from bucket_info() rather than assumed from the flag we passed —
        create_bucket(exist_ok=True) silently keeps a pre-existing bucket's
        visibility, so the flag and reality can disagree.
        """
        try:
            from huggingface_hub import HfApi

            return bool(HfApi(token=self.token).bucket_info(self.bucket).private)
        except Exception:
            return None
