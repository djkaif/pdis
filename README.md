# PDIS — Personal Discord Cloud

A lightweight, versioned file-storage CLI that uses Discord as its cloud storage backend.

PDIS allows you to upload files, folders, ZIP archives, and TAR archives to a private Discord server, maintain version history, and download specific versions whenever needed.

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
- **Ignore rules:** Exclude unwanted files using `.pdisignore`.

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
git clone https://github.com/djkaif/pdis.git
```

Enter the project directory:

```bash
cd REPOSITORY
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Install PDIS:

```bash
pip install -e .
```

Verify installation:

```bash
pdis --help
```


###  Acode

You can edit and run PDIS using [Acode](https://acode.app/) with its built-in terminal or an external Termux terminal.

1. Install **Acode** and **Termux**.
2. Open Termux and install the required packages:

   ```bash
   pkg update && pkg upgrade -y
   pkg install python git -y
   ```

3. Clone the PDIS repository:

   ```bash
   git clone https://github.com/djkaif/pdis.git
   cd REPOSITORY
   ```

4. Install PDIS:

   ```bash
   pip install -r requirements.txt
   pip install -e .
   ```

5. Open the project folder in Acode:
   - Open Acode.
   - Select **Open Folder**.
   - Navigate to the PDIS repository.
   - Open the folder to edit the source files.

6. Run PDIS from Termux:

   ```bash
   pdis --help
   ```


## Initial Configuration

Run:

```bash
pdis init
```

PDIS will request:

```text
Discord bot token:
Storage channel ID:
Metadata channel ID:
```

After validating the credentials and channel access, PDIS saves the configuration locally.

You only need to initialize it once per device.

## Restoring Existing Storage

To connect another device to an existing PDIS storage:

```bash
pdis restore
```

Enter the same bot token, storage channel ID, and metadata channel ID.

PDIS will scan the metadata channel and rebuild its local version index.

## Commands and Usage

### Upload

Upload a single file:

```bash
pdis upload main.py
```

Upload a folder:

```bash
pdis upload ./my-project
```

Upload an archive:

```bash
pdis upload backup.zip
```

Upload with a comment and description:

```bash
pdis upload ./my-project \
    -m "Initial project backup" \
    -d "First complete version of the project"
```

If you omit the comment or description, PDIS will prompt you for them.

### View Upload History

View recent uploads:

```bash
pdis log
```

View the version history of a specific file:

```bash
pdis log my-project/main.py
```

### Download

Download the latest version:

```bash
pdis pull my-project/main.py
```

Download a specific version:

```bash
pdis pull my-project/main.py --version 2
```

Specify a download destination:

```bash
pdis pull my-project/main.py -o ./restored/main.py
```

Download an entire remote folder:

```bash
pdis pull my-project
```

### List Remote Files

List available remote files:

```bash
pdis ls
```

List files under a particular directory:

```bash
pdis ls my-project
```

### File Information

View file version information:

```bash
pdis info my-project/main.py
```

### Delete

Mark the latest version as deleted:

```bash
pdis delete my-project/main.py
```

Delete a specific version:

```bash
pdis delete my-project/main.py --version 2
```

Deletion creates a metadata tombstone. It does not immediately remove the original Discord attachments.

### Synchronize Metadata

Rebuild the local index from Discord:

```bash
pdis resync
```

### Configuration

View the current configuration status:

```bash
pdis config
```

## Chunking System

PDIS automatically divides files larger than 15 MiB into 14 MiB chunks.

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

During downloads, PDIS retrieves the chunks in order, reconstructs the original file, and verifies its integrity.

## Ignore Files

Create a `.pdisignore` file inside your project directory to exclude unwanted files.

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

PDIS uses two Discord channels:

**Storage Channel**

Contains uploaded files and their chunks as Discord attachments.

**Metadata Channel**

Contains JSON manifests describing uploaded files, versions, comments, descriptions, and chunk references.

The local SQLite database is a cache that can be reconstructed using `pdis restore` or `pdis resync`.

## Important Notes

- PDIS is an upload-oriented backup and versioning tool, not a bidirectional synchronization system.
- Every modified upload creates a new version.
- Unchanged files are skipped.
- Historical versions remain available unless explicitly marked deleted.
- ZIP and TAR archives are uploaded as regular files.
- Files are split before uploading when they exceed the configured chunk threshold.
- Actual Discord attachment limits depend on your account and server configuration.
- Keep your bot token private.
- Keep both Discord channels private and restrict access to trusted users.
- Do not use Discord as the only copy of important data.
