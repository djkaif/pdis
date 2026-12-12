# PDIC — Personal Discord Cloud

A lightweight, versioned file-storage CLI that uses Discord as its cloud storage backend.

PDIC allows you to upload files, folders, ZIP archives, and TAR archives to a private Discord server, maintain version history, and download specific versions whenever needed.

## Features

- **File uploads:** Upload individual files or entire folders.
- **Archive support:** Upload ZIP, TAR, TAR.GZ and other files without extracting them.
- **Automatic chunking:** Files larger than 15 MiB are divided into 14 MiB chunks.
- **Version control:** Every changed upload creates a new version.
- **Upload comments:** Attach comments and descriptions to every upload.
- **Version history:** Browse recent uploads and individual file histories.
- **Selective downloads:** Download the latest or a specific historical version.
- **SHA-256 verification:** Verify downloaded chunks and reconstructed files.
- **Duplicate detection:** Skip unchanged files.
- **Metadata restoration:** Rebuild the local index using Discord metadata.
- **Local SQLite database:** Cache file and version information locally.
- **Ignore rules:** Exclude unwanted files using `.pdicignore`.

## Requirements

- Python 3.10 or newer
- Git
- A Discord bot
- A private Discord server
- Two Discord text channels:
  - Storage channel
  - Metadata channel

### Discord bot permissions

The bot needs the following permissions:

| Permission | Storage | Metadata |
|---|---|---|
| View Channel | Yes | Yes |
| Send Messages | Yes | Yes |
| Read Message History | Yes | Yes |
| Attach Files | Yes | Yes |

Create a bot through the [Discord Developer Portal](https://discord.com/developers/applications), invite it to your server, and keep its token private.

## Installation

### Termux

Install the required packages:

```bash
pkg update && pkg upgrade -y
pkg install python git -y
```

Clone the repository:

```bash
git clone https://github.com/djkaif/pdic.git
```

Enter the project directory:

```bash
cd REPOSITORY
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Install PDIC:

```bash
pip install -e .
```

Verify installation:

```bash
pdic --help
```


###  Acode

You can edit and run PDIC using [Acode](https://acode.app/) with its built-in terminal or an external Termux terminal.

1. Install **Acode** and **Termux**.
2. Open Termux and install the required packages:

   ```bash
   pkg update && pkg upgrade -y
   pkg install python git -y
   ```

3. Clone the PDIC repository:

   ```bash
   git clone https://github.com/djkaif/pdic.git
   cd REPOSITORY
   ```

4. Install PDIC:

   ```bash
   pip install -r requirements.txt
   pip install -e .
   ```

5. Open the project folder in Acode:
   - Open Acode.
   - Select **Open Folder**.
   - Navigate to the PDIC repository.
   - Open the folder to edit the source files.

6. Run PDIC from Termux:

   ```bash
   pdic --help
   ```


## Initial Configuration

Run:

```bash
pdic init
```

PDIC will request:

```text
Discord bot token:
Storage channel ID:
Metadata channel ID:
```

After validating the credentials and channel access, PDIC saves the configuration locally.

You only need to initialize it once per device.

## Restoring Existing Storage

To connect another device to an existing PDIC storage:

```bash
pdic restore
```

Enter the same bot token, storage channel ID, and metadata channel ID.

PDIC will scan the metadata channel and rebuild its local version index.

## Commands and Usage

### Upload

Upload a single file:

```bash
pdic upload main.py
```

Upload a folder:

```bash
pdic upload ./my-project
```

Upload an archive:

```bash
pdic upload backup.zip
```

Upload with a comment and description:

```bash
pdic upload ./my-project \
    -m "Initial project backup" \
    -d "First complete version of the project"
```

If you omit the comment or description, PDIC will prompt you for them.

### View Upload History

View recent uploads:

```bash
pdic log
```

View the version history of a specific file:

```bash
pdic log my-project/main.py
```

### Download

Download the latest version:

```bash
pdic pull my-project/main.py
```

Download a specific version:

```bash
pdic pull my-project/main.py --version 2
```

Specify a download destination:

```bash
pdic pull my-project/main.py -o ./restored/main.py
```

Download an entire remote folder:

```bash
pdic pull my-project
```

### List Remote Files

List available remote files:

```bash
pdic ls
```

List files under a particular directory:

```bash
pdic ls my-project
```

### File Information

View file version information:

```bash
pdic info my-project/main.py
```

### Delete

Mark the latest version as deleted:

```bash
pdic delete my-project/main.py
```

Delete a specific version:

```bash
pdic delete my-project/main.py --version 2
```

Deletion creates a metadata tombstone. It does not immediately remove the original Discord attachments.

### Synchronize Metadata

Rebuild the local index from Discord:

```bash
pdic resync
```

### Configuration

View the current configuration status:

```bash
pdic config
```

## Chunking System

PDIC automatically divides files larger than 15 MiB into 14 MiB chunks.

For example:

| Original file | Storage chunks |
|---|---:|
| 5 MiB | 1 |
| 14 MiB | 1 |
| 15 MiB | 1 |
| 20 MiB | 2 |
| 50 MiB | 4 |
| 100 MiB | 8 |

Each chunk has its own Discord message and attachment ID.

The metadata manifest tracks:

- Original filename and remote path
- Original file size
- Original SHA-256 hash
- Chunk count and ordering
- Individual chunk sizes and hashes
- Discord message and attachment IDs
- Version number
- Upload timestamp
- Comment and description

During downloads, PDIC retrieves the chunks in order, reconstructs the original file, and verifies its integrity.

## Ignore Files

Create a `.pdicignore` file inside your project directory to exclude unwanted files.

Example:

```gitignore
.venv/
__pycache__/
.git/
*.pyc
.env
```

Files matching these patterns are skipped during folder uploads.

## Storage Architecture

PDIC uses two Discord channels:

**Storage Channel**

Contains uploaded files and their chunks as Discord attachments.

**Metadata Channel**

Contains JSON manifests describing uploaded files, versions, comments, descriptions, and chunk references.

The local SQLite database is a cache that can be reconstructed using `pdic restore` or `pdic resync`.

## Important Notes

- PDIC is an upload-oriented backup and versioning tool, not a bidirectional synchronization system.
- Every modified upload creates a new version.
- Unchanged files are skipped.
- Historical versions remain available unless explicitly marked deleted.
- ZIP and TAR archives are uploaded as regular files.
- Files are split before uploading when they exceed the configured chunk threshold.
- Actual Discord attachment limits depend on your account and server configuration.
- Keep your bot token private.
- Keep both Discord channels private and restrict access to trusted users.
- Do not use Discord as the only copy of important data.
