
import argparse
import asyncio
import getpass
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import uuid

from pathlib import Path, PurePosixPath
from datetime import datetime, timezone

import aiohttp
from platformdirs import user_config_dir, user_data_dir


# =========================================================
# CONFIGURATION
# =========================================================

API = "https://discord.com/api/v10"

CHUNK_THRESHOLD = 15 * 1024 * 1024
CHUNK_SIZE = 14 * 1024 * 1024

META_MARKER = "PDIS_MANIFEST"
DELETE_MARKER = "PDIS_DELETE"

CONFIG_DIR = Path(user_config_dir("pdis", appauthor=False))
DATA_DIR = Path(user_data_dir("pdis", appauthor=False))

CONFIG_FILE = CONFIG_DIR / "config.json"
DB_FILE = DATA_DIR / "index.sqlite3"


# =========================================================
# UTILITIES
# =========================================================

def now():
    return datetime.now(timezone.utc).isoformat()


def sha256(path):
    h = hashlib.sha256()

    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)

    return h.hexdigest()


def normalize_path(path):
    p = PurePosixPath(str(path).replace("\\", "/"))

    if p.is_absolute() or ".." in p.parts:
        raise ValueError("Invalid remote path.")

    result = str(p)

    if result in ("", "."):
        raise ValueError("Empty remote path.")

    return result


def safe_destination(base, remote):
    base = Path(base).resolve()
    target = (base / remote).resolve()

    if target != base and base not in target.parents:
        raise ValueError("Unsafe download path.")

    return target


def get_files(source):
    source = Path(source).expanduser().resolve()

    if not source.exists():
        raise FileNotFoundError(source)

    if source.is_file():
        return [(source, source.name)]

    if not source.is_dir():
        raise ValueError("Invalid source.")

    ignore_file = source / ".pdisignore"

    patterns = []

    if ignore_file.exists():
        patterns = [
            line.strip()
            for line in ignore_file.read_text().splitlines()
            if line.strip() and not line.startswith("#")
        ]

    files = []

    for file in sorted(source.rglob("*")):
        if not file.is_file() or file.is_symlink():
            continue

        relative = file.relative_to(source).as_posix()

        if any(
            file.match(pattern) or Path(relative).match(pattern)
            for pattern in patterns
        ):
            continue

        files.append((file, f"{source.name}/{relative}"))

    return files


# =========================================================
# LOCAL DATABASE
# =========================================================

def database():
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    db = sqlite3.connect(DB_FILE)
    db.row_factory = sqlite3.Row

    db.execute("""
        CREATE TABLE IF NOT EXISTS versions (
            record_id TEXT PRIMARY KEY,
            path TEXT NOT NULL,
            version INTEGER NOT NULL,
            transaction_id TEXT NOT NULL,
            comment TEXT NOT NULL,
            description TEXT NOT NULL,
            uploaded_at TEXT NOT NULL,
            size INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            chunks TEXT NOT NULL,
            deleted INTEGER DEFAULT 0
        )
    """)

    db.execute("""
        CREATE INDEX IF NOT EXISTS path_version
        ON versions(path, version)
    """)

    db.commit()

    return db


def records(path=None):
    db = database()

    if path:
        result = db.execute(
            "SELECT * FROM versions WHERE path=? ORDER BY version DESC",
            (path,)
        ).fetchall()
    else:
        result = db.execute(
            "SELECT * FROM versions ORDER BY uploaded_at DESC"
        ).fetchall()

    db.close()

    return [dict(row) for row in result]



def records(path=None):
    db = database()

    if path:
        result = db.execute(
            "SELECT * FROM versions WHERE path=? ORDER BY version DESC",
            (path,)
        ).fetchall()
    else:
        result = db.execute(
            "SELECT * FROM versions ORDER BY uploaded_at DESC"
        ).fetchall()

    db.close()

    items = [dict(row) for row in result]

    for item in items:
        item["chunks"] = json.loads(item["chunks"])

    return items


def replace_records(items):
    db = database()

    db.execute("DELETE FROM versions")

    for r in items:
        db.execute("""
            INSERT OR REPLACE INTO versions
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            r["record_id"],
            r["path"],
            r["version"],
            r["transaction_id"],
            r["comment"],
            r["description"],
            r["uploaded_at"],
            r["size"],
            r["sha256"],
            json.dumps(r["chunks"]),
            int(r.get("deleted", False))
        ))

    db.commit()
    db.close()



def save_record(record):
    db = database()

    db.execute("""
        INSERT OR REPLACE INTO versions (
            record_id,
            path,
            version,
            transaction_id,
            comment,
            description,
            uploaded_at,
            size,
            sha256,
            chunks,
            deleted
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        record["record_id"],
        record["path"],
        record["version"],
        record["transaction_id"],
        record["comment"],
        record["description"],
        record["uploaded_at"],
        record["size"],
        record["sha256"],
        json.dumps(record["chunks"]),
        int(record.get("deleted", False))
    ))

    db.commit()
    db.close()



def next_version(path):
    history = records(path)

    return max(
        (int(r["version"]) for r in history),
        default=0
    ) + 1


# =========================================================
# CONFIGURATION
# =========================================================

def save_config(token, storage, metadata):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    config = {
        "bot_token": token,
        "storage_channel_id": str(storage),
        "metadata_channel_id": str(metadata)
    }

    temp = CONFIG_FILE.with_suffix(".tmp")

    temp.write_text(json.dumps(config, indent=2))

    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass

    temp.replace(CONFIG_FILE)

    try:
        os.chmod(CONFIG_FILE, 0o600)
    except OSError:
        pass

    return config


def load_config():
    if not CONFIG_FILE.exists():
        raise RuntimeError("Run pdis init or pdis restore first.")

    config = json.loads(CONFIG_FILE.read_text())

    required = (
        "bot_token",
        "storage_channel_id",
        "metadata_channel_id"
    )

    if any(not config.get(k) for k in required):
        raise RuntimeError("Invalid configuration. Run pdis restore.")

    return config


# =========================================================
# DISCORD API
# =========================================================

class Discord:

    def __init__(self, token):
        self.token = token
        self.session = None

    async def __aenter__(self):
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(
                total=600,
                connect=30
            ),
            headers={
                "Authorization": f"Bot {self.token}",
                "User-Agent": "PDIS/1.0"
            }
        )

        return self

    async def __aexit__(self, *args):
        await self.session.close()

    async def request(self, method, endpoint, **kwargs):
        url = endpoint if endpoint.startswith("https://") else API + endpoint

        for attempt in range(6):
            async with self.session.request(
                method, url, **kwargs
            ) as response:

                if response.status == 429:
                    data = await response.json()
                    await asyncio.sleep(
                        min(float(data.get("retry_after", 2)) + 0.25, 60)
                    )
                    continue

                if response.status >= 500:
                    await asyncio.sleep(min(2 ** attempt, 20))
                    continue

                body = await response.read()

                if response.status >= 400:
                    raise RuntimeError(
                        f"Discord HTTP {response.status}: "
                        f"{body.decode(errors='replace')[:1000]}"
                    )

                if not body:
                    return None

                return json.loads(body)

        raise RuntimeError("Discord request failed after retries.")

    async def validate(self, channels):
        user = await self.request("GET", "/users/@me")

        for channel in channels:
            await self.request("GET", f"/channels/{channel}")

        return user

    async def send_file(self, channel, path, filename, content):
        form = aiohttp.FormData()

        form.add_field(
            "payload_json",
            json.dumps({"content": content})
        )

        with open(path, "rb") as file:
            form.add_field(
                "files[0]",
                file,
                filename=filename,
                content_type="application/octet-stream"
            )

            return await self.request(
                "POST",
                f"/channels/{channel}/messages",
                data=form
            )

    async def send_bytes(self, channel, data, filename, content):
        form = aiohttp.FormData()

        form.add_field(
            "payload_json",
            json.dumps({"content": content})
        )

        form.add_field(
            "files[0]",
            data,
            filename=filename,
            content_type="application/json"
        )

        return await self.request(
            "POST",
            f"/channels/{channel}/messages",
            data=form
        )

    async def send_message(self, channel, content):
        return await self.request(
            "POST",
            f"/channels/{channel}/messages",
            json={"content": content}
        )

    async def get_message(self, channel, message):
        return await self.request(
            "GET",
            f"/channels/{channel}/messages/{message}"
        )

    async def history(self, channel):
        before = None

        while True:
            params = {"limit": 100}

            if before:
                params["before"] = before

            batch = await self.request(
                "GET",
                f"/channels/{channel}/messages",
                params=params
            )

            if not batch:
                break

            for message in batch:
                yield message

            if len(batch) < 100:
                break

            before = batch[-1]["id"]

    async def download_attachment(self, url, destination):
        async with self.session.get(url) as response:
            if response.status != 200:
                raise RuntimeError(
                    f"Attachment download failed: HTTP {response.status}"
                )

            with open(destination, "wb") as f:
                async for block in response.content.iter_chunked(1024 * 1024):
                    f.write(block)

    async def attachment_bytes(self, url):
        async with self.session.get(url) as response:
            if response.status != 200:
                raise RuntimeError("Metadata download failed.")

            return await response.read()


# =========================================================
# CHUNKING
# =========================================================

def split_file(path):
    size = path.stat().st_size

    if size <= CHUNK_THRESHOLD:
        return [(0, size)]

    return [
        (offset, min(offset + CHUNK_SIZE, size))
        for offset in range(0, size, CHUNK_SIZE)
    ]


def create_chunk(source, start, end):
    fd, name = tempfile.mkstemp(prefix="pdis-")

    os.close(fd)

    with open(source, "rb") as src, open(name, "wb") as dst:
        src.seek(start)

        remaining = end - start

        while remaining:
            data = src.read(min(1024 * 1024, remaining))

            if not data:
                raise RuntimeError("Unexpected end of file.")

            dst.write(data)
            remaining -= len(data)

    return Path(name)


# =========================================================
# METADATA RESTORE
# =========================================================

async def restore_index(client, config):
    result = {}
    tombstones = []

    async for message in client.history(
        config["metadata_channel_id"]
    ):
        content = message.get("content", "")

        if content.startswith(DELETE_MARKER + ":"):
            try:
                tombstones.append(
                    json.loads(content[len(DELETE_MARKER) + 1:])
                )
            except Exception:
                continue

        elif content.startswith(META_MARKER):
            attachments = message.get("attachments", [])

            if not attachments:
                continue

            try:
                raw = await client.attachment_bytes(
                    attachments[0]["url"]
                )

                record = json.loads(raw)

                if record.get("kind") != "file_version":
                    continue

                record["record_id"] = message["id"]
                record["deleted"] = False

                result[message["id"]] = record

            except Exception as exc:
                print(f"Warning: skipped metadata {message['id']}: {exc}")

    for tombstone in tombstones:
        target = tombstone.get("target_record_id")

        if target in result:
            result[target]["deleted"] = True

    items = list(result.values())

    replace_records(items)

    return items


# =========================================================
# UPLOAD
# =========================================================

async def upload(config, source, comment, description):
    files = get_files(source)

    if not files:
        raise RuntimeError("No files to upload.")

    transaction = uuid.uuid4().hex

    async with Discord(config["bot_token"]) as client:
        await client.validate([
            config["storage_channel_id"],
            config["metadata_channel_id"]
        ])

        # Rebuild the index before assigning version numbers.
        await restore_index(client, config)

        for number, (local, remote_raw) in enumerate(files, 1):
            remote = normalize_path(remote_raw)

            digest = sha256(local)
            size = local.stat().st_size

            history = records(remote)

            if (
                history
                and history[0]["sha256"] == digest
                and not history[0]["deleted"]
            ):
                print(f"[{number}/{len(files)}] Unchanged: {remote}")
                continue

            version = next_version(remote)
            ranges = split_file(local)
            chunks = []

            print(
                f"\n[{number}/{len(files)}] {remote} "
                f"(v{version}, {len(ranges)} chunk(s))"
            )

            for index, (start, end) in enumerate(ranges, 1):
                temp = None

                try:
                    if len(ranges) == 1:
                        chunk_file = local
                    else:
                        temp = create_chunk(local, start, end)
                        chunk_file = temp

                    chunk_hash = sha256(chunk_file)

                    marker = (
                        f"PDIS_DATA:{transaction}:"
                        f"{remote}:v{version}:"
                        f"{index}/{len(ranges)}"
                    )

                    message = await client.send_file(
                        config["storage_channel_id"],
                        chunk_file,
                        (
                            local.name
                            if len(ranges) == 1
                            else f"{local.name}.part{index:04d}"
                        ),
                        marker
                    )

                    attachment = message["attachments"][0]

                    chunks.append({
                        "index": index,
                        "message_id": message["id"],
                        "attachment_id": attachment["id"],
                        "filename": attachment["filename"],
                        "size": attachment["size"],
                        "sha256": chunk_hash
                    })

                    print(f"  Uploaded chunk {index}/{len(ranges)}")

                finally:
                    if temp:
                        temp.unlink(missing_ok=True)

            record = {
                "kind": "file_version",
                "path": remote,
                "version": version,
                "transaction_id": transaction,
                "comment": comment,
                "description": description,
                "uploaded_at": now(),
                "size": size,
                "sha256": digest,
                "chunks": chunks
            }

            # Store the full manifest as a JSON attachment.
            # This avoids Discord's 2000-character message limit.
            manifest = json.dumps(
                record,
                separators=(",", ":"),
                ensure_ascii=False
            ).encode()

            meta_message = await client.send_bytes(
                config["metadata_channel_id"],
                manifest,
                f"manifest-{transaction}-{version}.json",
                META_MARKER
            )

            record["record_id"] = meta_message["id"]
            record["deleted"] = False

            save_record(record)

        print("\nUpload completed.")
        print(f"Transaction: {transaction}")


# =========================================================
# DOWNLOAD
# =========================================================

async def download_record(client, config, record, destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    fd, temp_name = tempfile.mkstemp(
        prefix="pdis-download-",
        dir=destination.parent
    )

    os.close(fd)
    temp = Path(temp_name)

    try:
        with open(temp, "wb") as output:
            for chunk in sorted(
                record["chunks"],
                key=lambda item: item["index"]
            ):
                message = await client.get_message(
                    config["storage_channel_id"],
                    chunk["message_id"]
                )

                attachment = next(
                    (
                        item for item in message.get("attachments", [])
                        if str(item["id"]) == str(chunk["attachment_id"])
                    ),
                    None
                )

                if not attachment:
                    raise RuntimeError(
                        f"Missing attachment: chunk {chunk['index']}"
                    )

                fd, chunk_name = tempfile.mkstemp(prefix="pdis-part-")
                os.close(fd)

                chunk_temp = Path(chunk_name)

                try:
                    await client.download_attachment(
                        attachment["url"],
                        chunk_temp
                    )

                    if sha256(chunk_temp) != chunk["sha256"]:
                        raise RuntimeError(
                            f"Chunk {chunk['index']} failed SHA-256 verification."
                        )

                    with open(chunk_temp, "rb") as part:
                        while True:
                            data = part.read(1024 * 1024)

                            if not data:
                                break

                            output.write(data)

                finally:
                    chunk_temp.unlink(missing_ok=True)

        if temp.stat().st_size != record["size"]:
            raise RuntimeError("Final file size verification failed.")

        if sha256(temp) != record["sha256"]:
            raise RuntimeError("Final SHA-256 verification failed.")

        temp.replace(destination)

    finally:
        temp.unlink(missing_ok=True)


async def pull(config, remote, output=None, version=None):
    remote = normalize_path(remote)

    history = records(remote)

    if history:
        if version is not None:
            selected = next(
                (
                    r for r in history
                    if int(r["version"]) == version
                ),
                None
            )
        else:
            selected = next(
                (r for r in history if not r["deleted"]),
                None
            )

        if not selected:
            raise RuntimeError("Requested version not found.")

        destination = Path(
            output or Path.cwd() / Path(remote).name
        )

        async with Discord(config["bot_token"]) as client:
            await download_record(
                client, config, selected, destination
            )

        print(
            f"Downloaded {remote} v{selected['version']} "
            f"to {destination}"
        )

        return

    # If the path is a directory prefix, download its latest files.
    prefix = remote.rstrip("/") + "/"

    latest = {}

    for row in records():
        if row["path"].startswith(prefix):
            current = latest.get(row["path"])

            if current is None or row["version"] > current["version"]:
                latest[row["path"]] = row

    selected_files = [
        r for r in latest.values()
        if not r["deleted"]
    ]

    if not selected_files:
        raise RuntimeError("Remote file or folder not found.")

    base = Path(
        output or Path.cwd() / Path(remote).name
    )

    async with Discord(config["bot_token"]) as client:
        for record in selected_files:
            relative = record["path"][len(prefix):]

            destination = safe_destination(base, relative)

            await download_record(
                client, config, record, destination
            )

            print(f"Downloaded: {relative}")

    print(f"Folder restored to {base}")


# =========================================================
# DELETE
# =========================================================

async def delete_version(config, remote, version=None):
    remote = normalize_path(remote)
    history = records(remote)

    target = next(
        (
            r for r in history
            if version is not None
            and int(r["version"]) == version
        ),
        None
    ) if version is not None else next(
        (r for r in history if not r["deleted"]),
        None
    )

    if not target:
        raise RuntimeError("Version not found.")

    tombstone = {
        "target_record_id": target["record_id"],
        "path": remote,
        "version": target["version"],
        "deleted_at": now()
    }

    async with Discord(config["bot_token"]) as client:
        await client.send_message(
            config["metadata_channel_id"],
            DELETE_MARKER + ":" + json.dumps(tombstone)
        )

    target["deleted"] = True
    save_record(target)

    print(f"Marked {remote} v{target['version']} as deleted.")


# =========================================================
# DISPLAY
# =========================================================

def show_log(path=None):
    history = records(path)

    if not history:
        print("No version history found.")
        return

    for row in history[:100]:
        print(
            f"\n{row['path']} | v{row['version']} "
            f"| {row['uploaded_at'][:19]}"
        )

        print(f"  Size: {row['size']} bytes")
        print(f"  Comment: {row['comment']}")
        print(f"  Description: {row['description']}")

        if row["deleted"]:
            print("  Status: DELETED")


def show_list(prefix=""):
    latest = {}

    for row in records():
        if not row["path"].startswith(prefix):
            continue

        current = latest.get(row["path"])

        if current is None or row["version"] > current["version"]:
            latest[row["path"]] = row

    for path, row in sorted(latest.items()):
        if not row["deleted"]:
            print(
                f"{path} | v{row['version']} "
                f"| {row['size']} bytes"
            )


def show_info(path):
    history = records(path)

    if not history:
        print("File not found.")
        return

    for row in history:
        chunks = row["chunks"]

        print(
            f"\n{path} v{row['version']}"
            f"\n  Size: {row['size']}"
            f"\n  SHA-256: {row['sha256']}"
            f"\n  Chunks: {len(chunks)}"
            f"\n  Comment: {row['comment']}"
            f"\n  Description: {row['description']}"
            f"\n  Uploaded: {row['uploaded_at']}"
        )


# =========================================================
# INIT / RESTORE
# =========================================================

async def setup(mode):
    print(f"\nPDIS {mode.upper()}\n")

    token = getpass.getpass("Discord bot token: ").strip()
    storage = input("Storage channel ID: ").strip()
    metadata = input("Metadata channel ID: ").strip()

    if not token or not storage or not metadata:
        raise RuntimeError("All fields are required.")

    config = {
        "bot_token": token,
        "storage_channel_id": storage,
        "metadata_channel_id": metadata
    }

    async with Discord(token) as client:
        user = await client.validate([storage, metadata])

        print(f"\nConnected as {user['username']}")

        if mode == "restore":
            items = await restore_index(client, config)
            print(f"Restored {len(items)} versions.")

    save_config(token, storage, metadata)

    print(f"\nConfiguration saved to {CONFIG_FILE}")


async def resync(config):
    async with Discord(config["bot_token"]) as client:
        items = await restore_index(client, config)

    print(f"Index rebuilt. {len(items)} versions found.")


# =========================================================
# CLI
# =========================================================

def main():
    parser = argparse.ArgumentParser(
        prog="pdis",
        description="Personal Discord Cloud"
    )

    sub = parser.add_subparsers(
        dest="command",
        required=True
    )

    sub.add_parser("init")
    sub.add_parser("restore")
    sub.add_parser("resync")
    sub.add_parser("config")

    up = sub.add_parser("upload")
    up.add_argument("source")
    up.add_argument("-m", "--comment")
    up.add_argument("-d", "--description")

    log = sub.add_parser("log")
    log.add_argument("path", nargs="?")

    ls = sub.add_parser("ls")
    ls.add_argument("prefix", nargs="?", default="")

    info = sub.add_parser("info")
    info.add_argument("path")

    pull_cmd = sub.add_parser("pull")
    pull_cmd.add_argument("path")
    pull_cmd.add_argument("-o", "--output")
    pull_cmd.add_argument("--version", type=int)

    delete = sub.add_parser("delete")
    delete.add_argument("path")
    delete.add_argument("--version", type=int)

    args = parser.parse_args()

    try:
        if args.command in ("init", "restore"):
            asyncio.run(setup(args.command))
            return

        if args.command == "config":
            cfg = load_config()

            print("PDIS configured")
            print("Token: saved")
            print("Storage:", cfg["storage_channel_id"])
            print("Metadata:", cfg["metadata_channel_id"])
            return

        config = load_config()

        if args.command == "upload":
            comment = args.comment or input("Comment: ").strip()
            description = args.description or input("Description: ").strip()

            if not comment or not description:
                raise RuntimeError(
                    "Both comment and description are required."
                )

            asyncio.run(
                upload(config, args.source, comment, description)
            )

        elif args.command == "resync":
            asyncio.run(resync(config))

        elif args.command == "log":
            show_log(args.path)

        elif args.command == "ls":
            show_list(args.prefix)

        elif args.command == "info":
            show_info(args.path)

        elif args.command == "pull":
            asyncio.run(
                pull(
                    config,
                    args.path,
                    args.output,
                    args.version
                )
            )

        elif args.command == "delete":
            asyncio.run(
                delete_version(
                    config,
                    args.path,
                    args.version
                )
            )

    except KeyboardInterrupt:
        print("\nCancelled.")
        sys.exit(130)

    except Exception as error:
        print(f"\nPDIS error: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
