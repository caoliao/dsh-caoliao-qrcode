#!/usr/bin/env python3
"""Send local bytes using an MCP upload ticket. Python 3.10+, standard library only.

Usual way: --batch <upload.batch_url> --dir <folder> uploads all files of one
assets_request_upload(files=[...]) call and prints one JSON line with every file_key.

Descriptor-only counterpart of scripts/ai_qrcode_upload.py: no API credentials,
requests for tickets, retries, redirects or permanent-resource operations.
"""
from __future__ import annotations

import argparse
import http.client
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit


MAX_UPLOAD_BYTES = 1024 * 1024 * 1024


class UploadError(Exception):
    pass


def read_ticket(stream):
    raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise UploadError("descriptor_too_large")
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig")
    value = json.loads(raw.lstrip("\ufeff"))
    for _ in range(3):
        if not isinstance(value, dict) or value.get("code", 0) != 0:
            break
        if "file_key" in value:
            return value
        value = value.get("data")
    raise UploadError("invalid_ticket")


def upload(path: Path, ticket: dict, timeout=30):
    result = {"ok": False, "state": "not_sent", "needs_status_query": True,
              "next_action": "assets_get_upload"}
    started = False
    connection = None
    try:
        key = ticket.get("file_key")
        if not isinstance(key, str) or not re.fullmatch(r"free/[A-Za-z0-9_./-]+", key) or ".." in key:
            raise UploadError("invalid_file_key")
        result["file_key"] = key
        if ticket.get("state") == "temporary_available":
            result.update(ok=True, state="already_available")
            return result
        if ticket.get("state") != "uploading":
            raise UploadError("ticket_not_uploading")
        expires = ticket.get("upload_expires_at")
        if type(expires) not in (int, float) or expires <= time.time():
            raise UploadError("upload_credential_expired")
        descriptor = ticket["upload"]
        url = descriptor["url"]
        # urlsplit silently strips some control characters; reject before parsing.
        if not isinstance(url, str) or any(ord(c) <= 32 or ord(c) >= 127 for c in url):
            raise UploadError("invalid_upload_url")
        target = urlsplit(url)
        if (target.scheme != "https" or not target.hostname or target.username is not None
                or target.password is not None or target.fragment or descriptor.get("method") != "PUT"):
            raise UploadError("invalid_upload_descriptor")
        headers = descriptor["headers"]
        if not isinstance(headers, dict):
            raise UploadError("invalid_upload_headers")
        normalized = {}
        for name, value in headers.items():
            if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9-]+", name)
                    or not isinstance(value, str) or any(ord(c) < 32 or ord(c) > 126 for c in value)
                    or name.lower() in normalized
                    or name.lower() in {"authorization", "proxy-authorization", "cookie", "host", "transfer-encoding"}):
                raise UploadError("invalid_upload_headers")
            normalized[name.lower()] = value
        if not normalized.get("content-type"):
            raise UploadError("missing_content_type")
        if ticket.get("mime_type", normalized["content-type"]) != normalized["content-type"]:
            raise UploadError("upload_mime_mismatch")
        # Videos may be up to 1 GiB (other files 20 MiB, enforced by the service); stream from disk, never encode the bytes.
        size = path.stat().st_size
        if (not 0 < size <= MAX_UPLOAD_BYTES
                or normalized.get("content-length") != str(size)
                or ("size" in ticket and (type(ticket["size"]) is not int or ticket["size"] != size))):
            raise UploadError("upload_size_mismatch")
        with path.open("rb") as stream:
            connection = http.client.HTTPSConnection(target.hostname, target.port or 443, timeout=timeout)
            started = True
            # Preserve query order, percent escapes and '+' exactly; no shell, URL encoding or redirect handler.
            request_target = (target.path or "/") + ("?" + target.query if "?" in url else "")
            connection.request("PUT", request_target, body=stream, headers=headers)
            response = connection.getresponse()
        if not 200 <= response.status < 300:
            raise UploadError("storage_http_" + str(response.status))
        result.update(ok=True, state="bytes_sent_pending_verification")
    except UploadError as exc:
        result["error_code"] = str(exc)
    except (OSError, http.client.HTTPException):
        result["error_code"] = "storage_transport_failed" if started else "local_file_unavailable"
    except (KeyError, TypeError, ValueError):
        result["error_code"] = "invalid_upload_descriptor"
    finally:
        if connection is not None:
            connection.close()
    if not result["ok"] and started:
        result["state"] = "upload_outcome_unknown"
    return result


def fetch_batch(batch_url: str, timeout=30):
    """Fetch the file list behind upload.batch_url. HTTPS only, no redirects, no credentials."""
    if not isinstance(batch_url, str) or any(ord(c) <= 32 or ord(c) >= 127 for c in batch_url):
        raise UploadError("invalid_batch_url")
    target = urlsplit(batch_url)
    if target.scheme != "https" or not target.hostname or target.username is not None or target.query or target.fragment:
        raise UploadError("invalid_batch_url")
    connection = http.client.HTTPSConnection(target.hostname, target.port or 443, timeout=timeout)
    try:
        connection.request("GET", target.path or "/", headers={"Accept": "application/json"})
        response = connection.getresponse()
        raw = response.read(4 * 1024 * 1024 + 1)
        if response.status == 404:
            raise UploadError("batch_expired")
        if response.status != 200 or len(raw) > 4 * 1024 * 1024:
            raise UploadError("batch_unavailable")
    finally:
        connection.close()
    files = json.loads(raw.decode("utf-8")).get("files")
    if not isinstance(files, list) or not files or len(files) > 100:
        raise UploadError("invalid_batch")
    return files


def upload_batch(files, folder: Path, mapping=None, timeout=30, workers=4):
    """Upload every file of a batch; local files are matched by file_name inside folder (or mapping)."""
    from concurrent.futures import ThreadPoolExecutor
    mapping = mapping or {}

    def one(item):
        name = item.get("file_name") if isinstance(item, dict) else None
        base = {"file_name": name, "file_key": item.get("file_key") if isinstance(item, dict) else None}
        if not isinstance(name, str) or not name or "/" in name or "\\" in name or name in (".", ".."):
            return {**base, "ok": False, "state": "not_sent", "error_code": "invalid_batch"}
        ticket = {"file_key": item.get("file_key"), "state": "uploading",
                  "upload_expires_at": item.get("upload_expires_at") or time.time() + 60,
                  "upload": {"method": "PUT", "url": item.get("url"), "headers": item.get("headers")}}
        if type(item.get("size")) is int:
            ticket["size"] = item["size"]
        result = upload(Path(mapping.get(name) or folder / name), ticket, timeout)
        entry = {**base, "ok": result["ok"], "state": "uploaded" if result["ok"] else result["state"]}
        if "error_code" in result:
            entry["error_code"] = result["error_code"]
        return entry

    started = time.time()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        items = list(pool.map(one, files))
    done = all(item["ok"] for item in items)
    return {"ok": done, "items": items, "elapsed_ms": int((time.time() - started) * 1000),
            "next_action": "use each file_key directly when creating codes" if done
            else "re-run for failed items; query assets_get_upload only when state is upload_outcome_unknown"}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Batch: --batch <upload.batch_url> --dir <folder> [--map NAME=PATH ...] uploads every file of one "
               "assets_request_upload(files=[...]) call, 4 at a time, matching local files by file_name. "
               "Single: --file <path> --descriptor <ticket.json>.")
    parser.add_argument("--batch", help="upload.batch_url returned by assets_request_upload with files")
    parser.add_argument("--dir", type=Path, default=Path("."), help="Folder containing the batch files (default: current)")
    parser.add_argument("--map", action="append", default=[], metavar="NAME=PATH",
                        help="Local path for one file_name when it is not inside --dir; repeatable")
    parser.add_argument("--file", type=Path)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--descriptor", type=Path, help="Temporary UTF-8 JSON file containing the MCP data/ticket")
    source.add_argument("--descriptor-stdin", action="store_true")
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args(argv)
    if args.batch:
        try:
            if not 0 < args.timeout <= 120 or args.file or args.descriptor or args.descriptor_stdin:
                raise UploadError("invalid_arguments")
            mapping = dict(pair.split("=", 1) for pair in args.map)
            result = upload_batch(fetch_batch(args.batch, args.timeout), args.dir, mapping, args.timeout)
        except UploadError as exc:
            result = {"ok": False, "error_code": str(exc), "state": "not_sent"}
        except Exception:
            # Never echo exceptions containing a path, signed URL or storage response.
            result = {"ok": False, "error_code": "invalid_local_input", "state": "not_sent"}
        print(json.dumps(result, ensure_ascii=True))
        return 0 if result["ok"] else 1
    if not args.file or not (args.descriptor or args.descriptor_stdin):
        parser.error("use --batch URL --dir FOLDER, or --file PATH with --descriptor/--descriptor-stdin")
    try:
        if not 0 < args.timeout <= 120:
            raise UploadError("invalid_timeout")
        if args.descriptor:
            with args.descriptor.open("rb") as stream:
                ticket = read_ticket(stream)
        else:
            ticket = read_ticket(getattr(sys.stdin, "buffer", sys.stdin))
        result = upload(args.file, ticket, args.timeout)
    except Exception:
        # Never echo exceptions containing a path, signed URL or storage response.
        result = {"ok": False, "error_code": "invalid_local_input", "state": "not_sent"}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
