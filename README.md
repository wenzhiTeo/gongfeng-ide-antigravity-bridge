<div align="center">

# Gongfeng IDE Antigravity Bridge

**Lightweight VSIX patcher & Remote-SSH bridge for Tencent Gongfeng IDE (`TGit.tgit-desktop` v2.1.12)** — keeps OAuth authentication and `vscode://` protocol handling inside VS Code while automatically routing cloud dev containers into **Antigravity IDE**, **Antigravity 2.0**, **Cursor**, or **Windsurf**.

[English](README.md) · [中文文档](README-zh.md)

[![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white)](#prerequisites)
[![Platform](https://img.shields.io/badge/Platform-macOS%20(configurable)-1a1d23?style=flat-square&logo=apple&logoColor=white)](#configuration)
[![Dependencies](https://img.shields.io/badge/dependencies-0-15803d?style=flat-square)](#quick-start)
[![License](https://img.shields.io/github/license/wenzhiTeo/gongfeng-ide-antigravity-bridge?style=flat-square)](LICENSE)

</div>

> [!NOTE]
> This repository contains **only** the open-source patcher script and automated test suite — it does **not** redistribute any proprietary Gongfeng IDE binaries or extension code. Obtain the official `tgit-desktop.vsix` from official channels and patch it locally.

---

## Why This Tool?

Installing the official Gongfeng extension directly into third-party AI IDEs runs into three blockers:

1. **Hardcoded VS Code launch target**: Clicking "Open Locally" on the web triggers `vscode://tgit.tgit-desktop?...`, which resolves the container SSH info and immediately calls `vscode.openFolder` inside VS Code.
2. **Tight OAuth & host dependency coupling**: Gongfeng OAuth callbacks are tied to VS Code's `uriScheme`, and the extension strictly requires `ms-vscode-remote.remote-ssh`.
3. **Air-gapped container server download stalls**: When Antigravity IDE connects via Remote-SSH, it tries to `wget` `antigravity-ide-server` inside the remote container from Google CDN — hanging forever in intranet containers without direct internet access.

---

## How It Works

```mermaid
flowchart TD
    A["Gongfeng Web 'Open Locally' / VS Code Sidebar"] -->|"vscode://tgit.tgit-desktop?..."| B["Patched Extension in VS Code (RemoteConnector)"]
    B --> C["1. Verify Gongfeng OAuth & sync ~/.ssh/config + keys"]
    C --> D["2. Resolve SSH host (<workspaceId>@gz-GongfengIDE) & remote path"]
    D --> E["3. Copy `ssh <workspaceId>@gz-GongfengIDE` to clipboard"]
    E --> F{"4. Target == Antigravity IDE?"}
    F -- Yes --> G["Check remote server via SSH;<br/>if missing, stream from local ~/.cache/gongfeng-antigravity"]
    F -- No --> H["5. Sanitize VS Code env & launch target IDE via Remote-SSH"]
    G --> H
    H --> I["6. VS Code sends background heartBeat every 5 min (anti-sleep)"]
```

---

## Quick Start

### Prerequisites

- **macOS** (built-in `/Applications/...` defaults; Linux/Windows paths can be customized in VS Code Settings)
- **Python 3.9+** (standard library only, zero pip dependencies)
- **Visual Studio Code** (hosts the `vscode://` protocol handler and Gongfeng OAuth session)
- One target IDE: [Antigravity IDE](https://antigravity.google) / Antigravity 2.0 / Cursor / Windsurf

### 1. Obtain the Official VSIX

Download the unmodified `tgit-desktop.vsix` (verified on version **`2.1.12`**) from the official Gongfeng extension portal.

### 2. Patch & Install

```bash
git clone https://github.com/wenzhiTeo/gongfeng-ide-antigravity-bridge.git
cd gongfeng-ide-antigravity-bridge

# Option A: Patch a locally downloaded official .vsix and install into VS Code
python3 patch_vsix.py --input /path/to/tgit-desktop.vsix --install

# Option B: Download from official intranet mirror, patch, and install
python3 patch_vsix.py --download --install

# Option C: Build the patched .vsix only (for manual install or distribution)
python3 patch_vsix.py --input /path/to/tgit-desktop.vsix --output ./dist/gongfeng-patched.vsix
```

If VS Code is already open, run **Reload Window** once after installation.

---

## CLI Reference (`patch_vsix.py`)

| Flag | Default | Description |
| :--- | :--- | :--- |
| `-i`, `--input <path>` | *(none)* | Path to the unmodified official `tgit-desktop.vsix` |
| `--download` | `false` | Fetch the official VSIX from the mirror when `--input` is omitted |
| `--mirror-url <url>` | Built-in official mirror | Override the download URL used with `--download` |
| `-o`, `--output <path>` | `./dist/gongfeng-ide-desktop-antigravity-<version>.vsix` | Output path for the patched `.vsix` |
| `-w`, `--work-dir <dir>` | `./work` | Temporary unpack directory used while patching |
| `--install` | `false` | Install the generated `.vsix` into VS Code via `code --install-extension --force` |

---

## Configuration

Open VS Code Settings (`⌘ + ,`) and search for `gongfeng.ide`:

| Setting | Default | Description |
| :--- | :--- | :--- |
| `gongfeng.ide.openTarget` | `"antigravity-ide"` | Target IDE: `antigravity-ide` / `antigravity` / `cursor` / `windsurf` / `vscode` |
| `gongfeng.ide.antigravityIdePath` | `/Applications/Antigravity IDE.app/Contents/Resources/app/bin/antigravity-ide` | Antigravity IDE CLI path |
| `gongfeng.ide.antigravityAppPath` | `/Applications/Antigravity.app/Contents/MacOS/Antigravity` | Antigravity 2.0 executable path |
| `gongfeng.ide.cursorPath` | `/Applications/Cursor.app/Contents/Resources/app/bin/cursor` | Cursor CLI path |
| `gongfeng.ide.windsurfPath` | `/Applications/Windsurf.app/Contents/Resources/app/bin/windsurf` | Windsurf CLI path |
| `gongfeng.ide.preinstallAntigravityServer` | `true` | Auto-detect and push cached Antigravity Server over SSH before opening |
| `gongfeng.ide.copySshCommandOnOpen` | `true` | Automatically copy `ssh <workspaceId>@gz-GongfengIDE` to clipboard |
| `gongfeng.ide.keepAliveOnExternalOpen` | `true` | Keep sending 5-minute `heartBeat` keep-alives from VS Code in the background |
| `gongfeng.ide.disableAutoUpdate` | `true` | Disable extension auto-update so official updates do not overwrite the patch |

---

## FAQ & Edge Cases

1. **Why did a workspace open in the browser (`externalxxx.gz.cloudide.woa.com`)?**
   - `external...` workspaces use Gongfeng's external host (`ext_server`) mode rather than managed cloud containers (`dev_cloud`). For self-managed dev boxes/CVMs, connect directly via `Remote-SSH` in your target IDE.
2. **Will the cloud container go to sleep while working outside VS Code?**
   - Keep VS Code open in the background with `keepAliveOnExternalOpen` enabled — it reports an active heartbeat every 5 minutes.
3. **What happens after Antigravity IDE upgrades to a new version?**
   - `ensureAntigravityServerInstalled` reads your local Antigravity IDE `product.json` version and commit hash, fetches the matching server tarball on your host machine into `~/.cache/gongfeng-antigravity/`, and pipes it into the container over SSH.
4. **How do I roll back to the official unmodified extension?**
   ```bash
   code --install-extension /path/to/official-tgit-desktop.vsix --force
   ```

---

## Development & Testing

```bash
# 1. Unit tests for the patcher (no official VSIX required)
python3 -m unittest discover -s tests -p "test_*.py"

# 2. Unpack a real/test VSIX and run the 7-scenario Node integration suite
python3 patch_vsix.py --input /path/to/tgit-desktop.vsix
node tests/test_extension.js --ext-dir ./work/extension
```

---

## Disclaimer & License

Provided for personal developer productivity and technical research. Ensure your usage complies with your organization's security and platform policies.

Released under the [MIT License](LICENSE).
