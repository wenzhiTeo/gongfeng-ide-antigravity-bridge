# Gongfeng IDE Antigravity Bridge

> **Summary:** Lightweight VSIX patcher and Remote-SSH bridge for Tencent Gongfeng IDE (`TGit.tgit-desktop`) that keeps OAuth login and `vscode://` protocol handling in VS Code while automatically opening cloud workspaces in Antigravity IDE, Cursor, or Windsurf — including local-cache server pre-installation for air-gapped containers.

一个轻量级补丁工具，用于改造工蜂 IDE 官方 VS Code 插件（`TGit.tgit-desktop` v2.1.12）：**保留 VS Code 侧的工蜂 OAuth 登录态与 `vscode://` 唤起入口**，在插件解析完云端容器的 SSH 地址和远程目录后，自动转交给 **Antigravity IDE**、**Antigravity 2.0**、**Cursor** 或 **Windsurf** 打开，从而在自己喜欢的 AI IDE 中开发工蜂云端工作空间。

> [!NOTE]
> 本仓库只包含开源补丁脚本与测试，**不包含**任何工蜂官方二进制安装包或专有代码。请自行从官方渠道下载 `tgit-desktop.vsix` 后在本地执行补丁。

---

## 为什么做这个工具？

直接使用官方插件或把官方 `.vsix` 硬装进其他 IDE 会遇到三个卡点：

1. **打开目标写死在 VS Code**：网页端走 `vscode://tgit.tgit-desktop?...` 协议唤起 VS Code，插件在拿到 SSH 信息后直接调用当前 VS Code 的 `vscode.openFolder`。
2. **OAuth 回调与依赖强绑定**：工蜂 OAuth 回调地址强绑定宿主 `uriScheme`，且官方插件强检查 `ms-vscode-remote.remote-ssh`（非 VS Code 宿主会直接报错）。
3. **容器内网下载 Antigravity Server 卡死**：Antigravity IDE 通过 Remote-SSH 连入云端容器时，会在容器内执行 `wget` 从 Google CDN 下载 `antigravity-ide-server`，内网容器无法直连外网导致无限卡住。

---

## 工作原理

```text
工蜂网页端点击「在本地打开」 / VS Code 工蜂面板点击工作空间
   │
   ▼  vscode://tgit.tgit-desktop?...
VS Code 内的补丁插件 (RemoteConnector)
   ├─ 1. 校验工蜂 OAuth 登录态、维护 ~/.ssh/config 与公钥认证
   ├─ 2. 解析 SSH 目标 (<workspaceId>@gz-GongfengIDE) 与远程项目目录
   ├─ 3. 自动复制 `ssh <workspaceId>@gz-GongfengIDE` 到剪贴板
   ├─ 4. [仅 Antigravity IDE] SSH 秒检远端是否已安装 server
   │      └─ 未安装时：本机下载/读取 ~/.cache/gongfeng-antigravity 缓存，通过 SSH 管道直接解压进容器
   ├─ 5. 清理 VS Code 环境变量后，拉起目标 IDE 打开远程 SSH 工作区
   └─ 6. VS Code 后台每 5 分钟发送一次 heartBeat 保活（防容器空闲休眠）
```

---

## 快速开始

### 环境要求

- macOS（默认内置了 `/Applications/...` 路径，其他平台可通过设置项自定义 CLI 路径）
- Python 3.9+
- Visual Studio Code（用于承载 `vscode://` 协议与工蜂登录态）
- 目标客户端之一：[Antigravity IDE](https://antigravity.google) / Antigravity 2.0 / Cursor / Windsurf

### 1. 准备官方 VSIX

从工蜂插件下载页或团队渠道获取原版 `tgit-desktop.vsix`（当前已验证版本：`2.1.12`）。

### 2. 打补丁并安装

```bash
# 方式 A：传入本地已下载的官方 .vsix 并自动安装到 VS Code
python3 patch_vsix.py --input /path/to/tgit-desktop.vsix --install

# 方式 B：如果你处于可访问官方镜像的内网环境，也可直接拉取并安装
python3 patch_vsix.py --download --install

# 方式 C：仅生成魔改版 .vsix 供手动安装或分发
python3 patch_vsix.py --input /path/to/tgit-desktop.vsix --output ./dist/gongfeng-patched.vsix
```

如果 VS Code 当时已经打开，安装完成后执行一次 `Reload Window` 即可生效。

---

## 配置项说明

安装后，在 VS Code 设置（`⌘ + ,`）中搜索 `gongfeng.ide` 即可按需调整：

| 配置项 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `gongfeng.ide.openTarget` | `"antigravity-ide"` | 打开目标：`antigravity-ide` / `antigravity` / `cursor` / `windsurf` / `vscode` |
| `gongfeng.ide.antigravityIdePath` | `/Applications/Antigravity IDE.app/Contents/Resources/app/bin/antigravity-ide` | Antigravity IDE CLI 路径 |
| `gongfeng.ide.antigravityAppPath` | `/Applications/Antigravity.app/Contents/MacOS/Antigravity` | Antigravity 2.0 可执行文件路径 |
| `gongfeng.ide.cursorPath` | `/Applications/Cursor.app/Contents/Resources/app/bin/cursor` | Cursor CLI 路径 |
| `gongfeng.ide.windsurfPath` | `/Applications/Windsurf.app/Contents/Resources/app/bin/windsurf` | Windsurf CLI 路径 |
| `gongfeng.ide.preinstallAntigravityServer` | `true` | 打开 Antigravity IDE 前自动检测并从本机缓存通过 SSH 预推 server |
| `gongfeng.ide.copySshCommandOnOpen` | `true` | 连接时自动将 `ssh <workspaceId>@gz-GongfengIDE` 复制到剪贴板 |
| `gongfeng.ide.keepAliveOnExternalOpen` | `true` | 外部打开时由 VS Code 在后台每 5 分钟发一次心跳保活 |
| `gongfeng.ide.disableAutoUpdate` | `true` | 禁用插件自动更新，防止魔改版被官方更新覆盖 |

---

## 常见问题与边界

1. **为什么某个工作空间点击后直接开了浏览器（URL 形如 `externalxxx.gz.cloudide.woa.com`）？**
   - `external...` 前缀代表工蜂的**外部托管机器（`ext_server`）**模式，而非云端容器（`dev_cloud`）。官方插件本身只接管 `dev_cloud` 容器；若是自有开发机/CVM，直接在目标 IDE 里用 `Remote-SSH` 直连该机器 IP 即可。
2. **容器长期不用会休眠吗？**
   - 只要保持 VS Code 在后台运行且开启了 `keepAliveOnExternalOpen`，插件会每 5 分钟向工蜂上报一次活跃心跳。
3. **Antigravity IDE 升级版本后无法连接怎么办？**
   - `ensureAntigravityServerInstalled` 会自动读取本机 Antigravity IDE 的 `product.json` 版本和 commit，首次遇到新版本会自动用本机网络 `curl` 拉取对应 server 缓存到 `~/.cache/gongfeng-antigravity/` 后再推入容器。
4. **如何回滚到官方原版？**
   ```bash
   code --install-extension /path/to/official-tgit-desktop.vsix --force
   ```

---

## 开发与测试

```bash
# 1. 无需官方 VSIX 的补丁器单元测试
python3 -m unittest discover -s tests -p "test_*.py"

# 2. 用真实/测试 VSIX 解包并运行 Node 集成测试（覆盖 7 个场景）
python3 patch_vsix.py --input /path/to/tgit-desktop.vsix
node tests/test_extension.js --ext-dir ./work/extension
```

---

## 免责声明

本项目仅供个人提升本地开发环境体验与技术研究使用，使用前请确保遵守所在团队与平台的相关安全及合规规范。
