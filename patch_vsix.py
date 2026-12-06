#!/usr/bin/env python3
"""
Patcher for TGit.tgit-desktop (Gongfeng IDE) VSIX extension.

Turns VS Code's Gongfeng IDE extension into a local SSH bridge so you can open
Gongfeng DevCloud workspaces in Antigravity IDE, Antigravity 2.0, Cursor,
Windsurf, or VS Code, with optional SSH server pre-deployment from local cache
and background heartbeat keep-alive.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import urllib.request
import zipfile

DEFAULT_MIRROR_URL = (
    "https://mirrors.tencent.com/repository/generic/tgit-vscode-desktop/latest/tgit-desktop.vsix"
)

VSCODE_CLI_CANDIDATES = [
    "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code",
    shutil.which("code") or "",
]


def replace_exact_once(content: str, old: str, new: str, label: str) -> str:
    """Replace an exact snippet that must occur once, failing loudly on mismatch."""
    count = content.count(old)
    if count != 1:
        raise RuntimeError(
            f"[{label}] Expected exactly 1 match, got {count}. "
            "The VSIX may already be patched or comes from an incompatible version."
        )
    return content.replace(old, new, 1)


def patch_package_json(pkg_path: pathlib.Path) -> str:
    """Add bridge configuration properties to extension/package.json and return version."""
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    props = pkg.setdefault("contributes", {}).setdefault("configuration", {}).setdefault("properties", {})

    props["gongfeng.ide.openTarget"] = {
        "type": "string",
        "description": "获取到工蜂 IDE 的 SSH 地址后，默认使用哪个客户端打开",
        "default": "antigravity-ide",
        "scope": "application",
        "enum": [
            "antigravity-ide",
            "antigravity",
            "cursor",
            "windsurf",
            "vscode",
        ],
        "enumDescriptions": [
            "使用 Antigravity IDE 打开远程 SSH 工作空间（推荐，直接定位项目目录）",
            "使用 Antigravity 2.0 桌面端打开远程 SSH 窗口",
            "使用 Cursor 打开远程 SSH 工作空间",
            "使用 Windsurf 打开远程 SSH 工作空间",
            "使用当前 VS Code 窗口打开（官方原始行为）",
        ],
    }
    props["gongfeng.ide.antigravityIdePath"] = {
        "type": "string",
        "description": "Antigravity IDE CLI 可执行文件路径",
        "default": "/Applications/Antigravity IDE.app/Contents/Resources/app/bin/antigravity-ide",
        "scope": "application",
    }
    props["gongfeng.ide.antigravityAppPath"] = {
        "type": "string",
        "description": "Antigravity 2.0 桌面端可执行文件路径",
        "default": "/Applications/Antigravity.app/Contents/MacOS/Antigravity",
        "scope": "application",
    }
    props["gongfeng.ide.cursorPath"] = {
        "type": "string",
        "description": "Cursor CLI 可执行文件路径",
        "default": "/Applications/Cursor.app/Contents/Resources/app/bin/cursor",
        "scope": "application",
    }
    props["gongfeng.ide.windsurfPath"] = {
        "type": "string",
        "description": "Windsurf CLI 可执行文件路径",
        "default": "/Applications/Windsurf.app/Contents/Resources/app/bin/windsurf",
        "scope": "application",
    }
    props["gongfeng.ide.preinstallAntigravityServer"] = {
        "type": "boolean",
        "description": "打开 Antigravity IDE 前自动检测远端是否已安装 server，缺失时从 Mac 本机缓存通过 SSH 推送（解决容器内网无法直连外网下载卡死问题）",
        "default": True,
        "scope": "application",
    }
    props["gongfeng.ide.copySshCommandOnOpen"] = {
        "type": "boolean",
        "description": "打开工作空间时自动将 SSH 连接命令复制到剪贴板",
        "default": True,
        "scope": "application",
    }
    props["gongfeng.ide.keepAliveOnExternalOpen"] = {
        "type": "boolean",
        "description": "在外部客户端打开时，由当前 VS Code 在后台每 5 分钟发送工作空间心跳保活",
        "default": True,
        "scope": "application",
    }
    props["gongfeng.ide.disableAutoUpdate"] = {
        "type": "boolean",
        "description": "禁用插件内置自动更新，避免魔改版被官方包覆盖",
        "default": True,
        "scope": "application",
    }

    pkg_path.write_text(json.dumps(pkg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return str(pkg.get("version", "unknown"))


def patch_extension_js(js_path: pathlib.Path) -> None:
    """Patch bundled extension.js (Updater guard, dependency check, and RemoteConnector)."""
    src = js_path.read_text(encoding="utf-8")

    # Patch 1: Guard Updater in mod_7015 so patched extension isn't silently overwritten
    old_updater = (
        'function b(e,t){const{extension:n}=e;return new d.Updater({'
        'remoteVersionURL:l.VERSION_URL,currentVersion:n.packageJSON.lastBuildTime,'
        'logger:new h.LoggerIntegration("Updater"),downloadURL:l.DOWNLOAD_URL,'
        'extension:n,comparer:(e,t)=>e<t}).requestUpgrade(t)}'
    )
    new_updater = (
        'function b(e,t){'
        'if(!1!==r.workspace.getConfiguration("gongfeng.ide").get("disableAutoUpdate",!0))return Promise.resolve(!0);'
        'const{extension:n}=e;return new d.Updater({'
        'remoteVersionURL:l.VERSION_URL,currentVersion:n.packageJSON.lastBuildTime,'
        'logger:new h.LoggerIntegration("Updater"),downloadURL:l.DOWNLOAD_URL,'
        'extension:n,comparer:(e,t)=>e<t}).requestUpgrade(t)}'
    )
    src = replace_exact_once(src, old_updater, new_updater, "mod_7015.updater")

    # Patch 2: Skip ms-vscode-remote.remote-ssh check when delegating to external clients
    old_dep_check = (
        'if(!await async function(){const e=new h.LoggerIntegration("Dependencies"),'
        't=(0,g.isCodeBuddyIDE)(),n=t?"codebuddy.codebuddy-remote-ssh":"ms-vscode-remote.remote-ssh",'
        'i=t?"CodeBuddy Remote - SSH":"Remote - SSH";'
        'if(e.log(`Checking "${n}" extension...`),r.extensions.getExtension(n))'
        'return e.log(`"${n}" extension installed...`),!0;'
        'const o=m.t("Install"),s=m.t("Cancel");'
        'return await r.window.showErrorMessage(m.t(\'Please install "{0}" extension to connect to a GongfengIDE workspace.\',i),o,s)!==s'
        '&&(e.log(`Installing "${n}" extension`),await d.BuiltinCommand.openExtension(n),await d.BuiltinCommand.installExtension(n),!0)}())return;'
    )
    new_dep_check = (
        'if(!await async function(){const e=new h.LoggerIntegration("Dependencies"),'
        'a=r.workspace.getConfiguration("gongfeng.ide").get("openTarget","antigravity-ide");'
        'if("vscode"!==a)return e.log(`openTarget is "${a}", skipping local Remote - SSH check`),!0;'
        'if(r.extensions.getExtension("google.antigravity-remote-openssh"))'
        'return e.log(\'"google.antigravity-remote-openssh" extension installed...\'),!0;'
        'const t=(0,g.isCodeBuddyIDE)(),n=t?"codebuddy.codebuddy-remote-ssh":"ms-vscode-remote.remote-ssh",'
        'i=t?"CodeBuddy Remote - SSH":"Remote - SSH";'
        'if(e.log(`Checking "${n}" extension...`),r.extensions.getExtension(n))'
        'return e.log(`"${n}" extension installed...`),!0;'
        'const o=m.t("Install"),s=m.t("Cancel");'
        'return await r.window.showErrorMessage(m.t(\'Please install "{0}" extension to connect to a GongfengIDE workspace.\',i),o,s)!==s'
        '&&(e.log(`Installing "${n}" extension`),await d.BuiltinCommand.openExtension(n),await d.BuiltinCommand.installExtension(n),!0)}())return;'
    )
    src = replace_exact_once(src, old_dep_check, new_dep_check, "mod_7015.dep_check")

    # Patch 3: Replace RemoteConnector (mod_6535) with bridge launcher + server pre-deploy
    old_remote_connector = (
        ',6535:(e,t,n)=>{"use strict";Object.defineProperty(t,"__esModule",{value:!0}),'
        't.RemoteConnector=void 0;'
        'const r=n(5608),i=r.__importStar(n(6928)),o=r.__importStar(n(1398)),s=n(9096),a=n(6659),'
        'c=n(4951),l=n(4300),u=n(6807),p=n(1513),g=n(339),d=n(8783),{l10n:h}=o;'
        'class f extends u.Disposable{'
        'constructor(e){super(),this.context=e,this.logger=new d.LoggerIntegration("RemoteConnector"),this.createConnector()}'
        'dispose(){super.dispose(),this.connector?.dispose()}'
        'async handleUri(e){'
        'const t=new g.VSCodeProgress({location:o.ProgressLocation.Notification,title:h.t("Connecting to GongfengIDE workspace..."),cancellable:!1});'
        'try{'
        'const n=JSON.parse(e.query),{ideHost:r,workspaceId:i,forceNewWindow:s=!0}=n;'
        'if(!r||!i){const e=h.t("Missing ideHost or workspaceId");throw o.window.showErrorMessage(e),new Error(e)}'
        'const{info:a,env:d}=c.deployEnvInfo.getDeployEnvInfoByHost(r,u.DeployEnv.pro);'
        'if(!await(0,l.getIDESession)(d)){const e=h.t("Please login to GongfengIDE first");throw o.window.showErrorMessage(e),new Error(e)}'
        'const f=p.IDEOpenAPI.create(d),{data:m}=await f.workspace.get(i),'
        'b=await this.connector.connect({envInfo:a,env:d,region:(0,l.getRegionFromWorkspace)(m),...n},t.token);'
        'if(this.logger.log("Remote Dest: ",b),!b)return;'
        'const y=Buffer.from(JSON.stringify(b),"utf8").toString("hex");'
        'let{path:I}=e;I||(I=await this.getWorkspacePath(d,i));'
        'const v=(0,l.getRemoteProtocolPrefix)();'
        'await g.BuiltinCommand.openFolder(o.Uri.parse(`${v}${y}${I||"/"}`),{forceNewWindow:s??"production"===g.NODE_ENV})'
        '}catch(e){this.logger.log("Failed to handleUri ",e),o.window.showErrorMessage(h.t("Failed to connect the Gongfeng IDE."))}'
        'finally{t.resolve()}}'
        'createConnector(){this.connector?.dispose(),this.logger.log("Using gatewayConnector...");'
        'const e=a.ConnectorType.gateway,t=new s.GatewayConnector;'
        'g.BuiltinCommand.setContext("remote.connector",e),this.connector=t}'
        'async getWorkspacePath(e,t){const n=p.IDEOpenAPI.create(e),{data:r}=await n.workspace.get(t),'
        '{projects:o=[]}=r.devfile;if(!o.length)return c.PROJECT_ROOT;'
        'if(o.length>1)return`${c.PROJECT_ROOT}/workspace.code-workspace`;'
        'const[s]=o,{clonePath:a,source:{location:l}}=s,u=i.basename(l).replace(i.extname(l),"");'
        'return a?i.isAbsolute(a)?a:i.posix.join(c.PROJECT_ROOT,a):i.posix.join(c.PROJECT_ROOT,u)}}'
        't.RemoteConnector=f}'
    )

    new_remote_connector = (
        ',6535:(e,t,n)=>{"use strict";Object.defineProperty(t,"__esModule",{value:!0}),'
        't.RemoteConnector=void 0;'
        'const r=n(5608),i=r.__importStar(n(6928)),o=r.__importStar(n(1398)),s=n(9096),a=n(6659),'
        'c=n(4951),l=n(4300),u=n(6807),p=n(1513),g=n(339),d=n(8783),cp=n(5317),fs=n(9896),os=n(857),{l10n:h}=o;'
        'class f extends u.Disposable{'
        'constructor(e){super(),this.context=e,this.logger=new d.LoggerIntegration("RemoteConnector"),this.keepAliveTasks=new Map,this.createConnector()}'
        'dispose(){super.dispose(),this.connector?.dispose(),this.keepAliveTasks.forEach((e=>{try{e.dispose()}catch{}})),this.keepAliveTasks.clear()}'
        'buildCleanEnv(){'
        'const e={...process.env};'
        'delete e.ELECTRON_RUN_AS_NODE,delete e.NODE_OPTIONS,delete e.NODE_REPL_EXTERNAL_MODULE;'
        'for(const t of Object.keys(e))t.startsWith("VSCODE_")&&delete e[t];'
        'return e}'
        'resolveExecutable(e,t){'
        'for(const n of [e,...t].filter(Boolean))if(fs.existsSync(n))return n;'
        'return null}'
        'startKeepAlive(e,t){'
        'if(this.keepAliveTasks.has(t))return;'
        'this.logger.log(`Starting background heartbeat for ${t}...`);'
        'const n=p.IDEOpenAPI.create(e),'
        'r=new u.IntervalTask((async()=>{try{await n.workspace.heartBeat(t),this.logger.log(`Background heartbeat sent for ${t}`)}catch(e){this.logger.log(`Background heartbeat failed for ${t}:`,e)}}),3e5,(()=>{this.logger.log(`Stopped background heartbeat for ${t}`)}));'
        'r.start(),this.keepAliveTasks.set(t,r)}'
        'runCommand(e,t,n={}){'
        'return new Promise(((r,i)=>{'
        'let o="",s="";'
        'const a=cp.spawn(e,t,{env:this.buildCleanEnv(),stdio:[n.stdinFile?"pipe":"ignore","pipe","pipe"]});'
        'let c=null;'
        'if(n.stdinFile){'
        'c=fs.createReadStream(n.stdinFile),'
        'c.on("error",(e=>{try{a.kill()}catch{}i(e)})),'
        'a.stdin.on("error",(()=>{})),'
        'c.pipe(a.stdin)}'
        'a.stdout?.on("data",(e=>{o+=e.toString()}));'
        'a.stderr?.on("data",(e=>{s+=e.toString()}));'
        'let l=null;'
        'n.timeoutMs&&(l=setTimeout((()=>{try{a.kill("SIGTERM")}catch{}i(new Error(`Command timed out after ${n.timeoutMs}ms`))}),n.timeoutMs));'
        'a.once("error",(e=>{l&&clearTimeout(l),c?.destroy(),i(e)}));'
        'a.once("close",(e=>{l&&clearTimeout(l),c?.destroy(),0===e?r({stdout:o,stderr:s}):i(new Error(s.trim()||o.trim()||`Exit code ${e}`))}))'
        '}))}'
        'readAntigravityProductInfo(e){'
        'let t=e;try{t=fs.realpathSync(e)}catch{}'
        'const n=i.resolve(i.dirname(t),"..","product.json");'
        'if(!fs.existsSync(n))return null;'
        'const r=JSON.parse(fs.readFileSync(n,"utf8"));'
        'return r.ideVersion&&r.commit?{'
        'quality:r.quality||"stable",'
        'ideVersion:r.ideVersion,'
        'commit:r.commit,'
        'serverApplicationName:r.serverApplicationName||"antigravity-ide-server",'
        'serverDataFolderName:r.serverDataFolderName||".antigravity-ide-server"'
        '}:null}'
        'mapRemotePlatformArch(e,t){'
        'const n=(e||"").trim().toLowerCase(),r=(t||"").trim().toLowerCase();'
        'let i="linux";if("darwin"===n)i="darwin";else if("linux"!==n)throw new Error(`Unsupported remote OS: ${e}`);'
        'let o="x64";if("x86_64"===r||"amd64"===r)o="x64";else if("arm64"===r||"aarch64"===r)o="arm";else if("armv7l"===r||"armv8l"===r)o="armhf";else throw new Error(`Unsupported remote arch: ${t}`);'
        'return{platform:i,arch:o}}'
        'async ensureLocalServerCache(e,t,n){'
        'const r=i.join(os.homedir(),".cache","gongfeng-antigravity");'
        'fs.mkdirSync(r,{recursive:!0});'
        'const o=i.join(r,`${e.quality}-${e.ideVersion}-${e.commit}-${t}-${n}.tar.gz`);'
        'if(fs.existsSync(o)&&fs.statSync(o).size>1e6)return this.logger.log(`Using cached Antigravity server tarball: ${o}`),o;'
        'const s="insider"===e.quality?"Antigravity%20IDE%20-%20Insiders-reh.tar.gz":"Antigravity%20IDE-reh.tar.gz",'
        'a=`${e.quality}/${e.ideVersion}-${e.commit}/${t}-${n}/${s}`,'
        'c=[`https://edgedl.me.gvt1.com/edgedl/release2/j0qc3/antigravity/${a}`,`https://redirector.gvt1.com/edgedl/release2/j0qc3/antigravity/${a}`,`https://edgedl.me.gvt1.com/edgedl/antigravity/${a}`,`https://redirector.gvt1.com/edgedl/antigravity/${a}`],'
        'l=`${o}.tmp.${process.pid}`;'
        'let u=null;'
        'for(const e of c){'
        'try{this.logger.log(`Downloading Antigravity server on local machine: ${e}`),await this.runCommand("curl",["-fSL","--retry","3","--connect-timeout","15","-o",l,e],{timeoutMs:3e5}),fs.renameSync(l,o),this.logger.log(`Cached Antigravity server at ${o}`);return o}'
        'catch(e){u=e,this.logger.log(`Download failed from mirror:`,e?.message||e);try{fs.existsSync(l)&&fs.unlinkSync(l)}catch{}}'
        '}'
        'throw u||new Error("Failed to download Antigravity server tarball locally")}'
        'async ensureAntigravityServerInstalled(e,t){'
        'const n=this.readAntigravityProductInfo(t);'
        'if(!n)return void this.logger.log("Skipping server preinstall: product.json not found");'
        'const r=`$HOME/${n.serverDataFolderName}`,'
        'i=`${r}/bin/${n.ideVersion}-${n.commit}`,'
        's=`${i}/bin/${n.serverApplicationName}`;'
        'await o.window.withProgress({location:o.ProgressLocation.Notification,title:"正在准备远端 Antigravity Server...",cancellable:!1},(async t=>{'
        't.report({message:"检查远端是否已安装..."});'
        'const a=`mkdir -p "${r}/bin" && if [ -f "${s}" ]; then echo "STATUS=READY"; else echo "STATUS=NEED_INSTALL"; echo "OS=$(uname -s)"; echo "ARCH=$(uname -m)"; fi`,'
        '{stdout:c}=await this.runCommand("ssh",["-o","BatchMode=yes","-o","ConnectTimeout=15","-o","ServerAliveInterval=15","-T",e,a],{timeoutMs:3e4});'
        'if(c.includes("STATUS=READY"))return void this.logger.log(`Remote Antigravity server already installed at ${s}`);'
        'const l=(c.match(/^OS=(.+)$/m)||[])[1]||"Linux",'
        'u=(c.match(/^ARCH=(.+)$/m)||[])[1]||"x86_64",'
        '{platform:p,arch:g}=this.mapRemotePlatformArch(l,u);'
        't.report({message:`获取本机缓存 (${p}-${g})...`});'
        'const d=await this.ensureLocalServerCache(n,p,g);'
        't.report({message:"正在通过 SSH 推送并解压 Antigravity Server 到容器..."});'
        'const h=`set -e; TMP_DIR="${i}.tmp.$$"; rm -rf "$TMP_DIR"; mkdir -p "$TMP_DIR"; tar -xzf - -C "$TMP_DIR"; test -f "$TMP_DIR/bin/${n.serverApplicationName}"; rm -rf "${i}"; mv "$TMP_DIR" "${i}"`;'
        'this.logger.log(`Uploading ${d} to ${e}:${i}...`),'
        'await this.runCommand("ssh",["-o","BatchMode=yes","-o","ConnectTimeout=15","-o","ServerAliveInterval=15","-T",e,h],{stdinFile:d,timeoutMs:18e4}),'
        'this.logger.log(`Successfully pre-installed Antigravity server on ${e}`)'
        '}))}'
        'async spawnDetached(e,t){'
        'return new Promise(((n,r)=>{'
        'let i=!1,o="";'
        'const s=cp.spawn(e,t,{env:this.buildCleanEnv(),detached:!0,stdio:["ignore","ignore","pipe"]});'
        's.stderr?.on("data",(e=>{o+=e.toString()}));'
        'const a=setTimeout((()=>{i||(i=!0,s.stderr?.removeAllListeners("data"),s.stderr?.resume(),s.stderr?.unref?.(),s.unref(),n())}),2500);'
        's.once("error",(e=>{i||(i=!0,clearTimeout(a),r(e))}));'
        's.once("exit",(e=>{if(i)return;i=!0,clearTimeout(a),0===e||null===e?n():r(new Error(o.trim()||`Process exited with code ${e}`))}))'
        '}))}'
        'async openInVSCode(e,t){await g.BuiltinCommand.openFolder(o.Uri.parse(e),{forceNewWindow:t??"production"===g.NODE_ENV})}'
        'async openInFolderUriCli(e){'
        'const{label:t,cliPath:n,remoteUri:r,remotePath:i,sshTarget:s,sshCmd:a,workspaceId:c,env:l,forceNewWindow:u,copySsh:p,keepAlive:g,fallbackUri:d}=e,'
        'h=i.endsWith(".code-workspace")?"--file-uri":"--folder-uri",'
        'f=[!1===u?"--reuse-window":"--new-window",h,r];'
        'this.logger.log(`Launching ${t}: ${n} ${f.join(" ")}`);'
        'try{'
        'await this.spawnDetached(n,f),'
        'g&&this.startKeepAlive(l,c),'
        'o.window.showInformationMessage(`已在 ${t} 中打开 (${s} : ${i})${p?"，SSH 命令已复制":""}`,"复制 SSH 命令","改用 VS Code 打开").then((e=>{"复制 SSH 命令"===e?o.env.clipboard.writeText(a):"改用 VS Code 打开"===e&&this.openInVSCode(d,u)}))'
        '}catch(e){'
        'this.logger.log(`Failed to launch ${t}:`,e),'
        'o.window.showErrorMessage(`唤起 ${t} 失败: ${e?.message||e}`,"改用 VS Code 打开","复制 SSH 命令").then((e=>{"改用 VS Code 打开"===e?this.openInVSCode(d,u):"复制 SSH 命令"===e&&o.env.clipboard.writeText(a)}))}}'
        'async openInTarget(e){'
        'const{remoteUri:t,remotePath:n,remoteDest:r,workspaceId:i,env:s,forceNewWindow:a}=e,'
        'c=o.workspace.getConfiguration("gongfeng.ide"),'
        'l=c.get("openTarget","antigravity-ide"),'
        'u=c.get("copySshCommandOnOpen",!0),'
        'p=c.get("keepAliveOnExternalOpen",!0),'
        'm=c.get("preinstallAntigravityServer",!0),'
        'g=r.user?`${r.user}@${r.hostName}`:r.hostName,'
        'd=`ssh ${g}`,'
        'h="antigravity-ide"===o.env.uriScheme||(o.env.appName||"").toLowerCase().includes("antigravity");'
        'if(u)try{await o.env.clipboard.writeText(d),this.logger.log(`Copied SSH command: ${d}`)}catch(e){this.logger.log("Failed to copy SSH command:",e)}'
        'if("vscode"===l||h&&"antigravity-ide"===l)return this.openInVSCode(t,a);'
        'if("antigravity-ide"===l){'
        'const e=this.resolveExecutable(c.get("antigravityIdePath",""),["/Applications/Antigravity IDE.app/Contents/Resources/app/bin/antigravity-ide","/usr/local/bin/antigravity-ide"]);'
        'if(!e){const e="未找到 Antigravity IDE CLI，请检查 gongfeng.ide.antigravityIdePath 设置。";this.logger.log(e);return void o.window.showErrorMessage(e,"改用 VS Code 打开").then((e=>{"改用 VS Code 打开"===e&&this.openInVSCode(t,a)}))}'
        'if(m)try{await this.ensureAntigravityServerInstalled(g,e)}catch(r){'
        'this.logger.log("Preinstall Antigravity server failed:",r);'
        'const c=await o.window.showWarningMessage(`自动预推远端 Antigravity Server 失败: ${r?.message||r}`,"仍继续在 Antigravity IDE 打开","改用 VS Code 打开","取消");'
        'if("改用 VS Code 打开"===c)return this.openInVSCode(t,a);'
        'if("仍继续在 Antigravity IDE 打开"!==c)return}'
        'return this.openInFolderUriCli({label:"Antigravity IDE",cliPath:e,remoteUri:t,remotePath:n,sshTarget:g,sshCmd:d,workspaceId:i,env:s,forceNewWindow:a,copySsh:u,keepAlive:p,fallbackUri:t})}'
        'if("cursor"===l){'
        'const e=this.resolveExecutable(c.get("cursorPath",""),["/Applications/Cursor.app/Contents/Resources/app/bin/cursor","/usr/local/bin/cursor"]);'
        'if(!e){const e="未找到 Cursor CLI，请检查 gongfeng.ide.cursorPath 设置。";this.logger.log(e);return void o.window.showErrorMessage(e,"改用 VS Code 打开").then((e=>{"改用 VS Code 打开"===e&&this.openInVSCode(t,a)}))}'
        'return this.openInFolderUriCli({label:"Cursor",cliPath:e,remoteUri:t,remotePath:n,sshTarget:g,sshCmd:d,workspaceId:i,env:s,forceNewWindow:a,copySsh:u,keepAlive:p,fallbackUri:t})}'
        'if("windsurf"===l){'
        'const e=this.resolveExecutable(c.get("windsurfPath",""),["/Applications/Windsurf.app/Contents/Resources/app/bin/windsurf","/usr/local/bin/windsurf"]);'
        'if(!e){const e="未找到 Windsurf CLI，请检查 gongfeng.ide.windsurfPath 设置。";this.logger.log(e);return void o.window.showErrorMessage(e,"改用 VS Code 打开").then((e=>{"改用 VS Code 打开"===e&&this.openInVSCode(t,a)}))}'
        'return this.openInFolderUriCli({label:"Windsurf",cliPath:e,remoteUri:t,remotePath:n,sshTarget:g,sshCmd:d,workspaceId:i,env:s,forceNewWindow:a,copySsh:u,keepAlive:p,fallbackUri:t})}'
        'if("antigravity"===l){'
        'const e=this.resolveExecutable(c.get("antigravityAppPath",""),["/Applications/Antigravity.app/Contents/MacOS/Antigravity"]);'
        'if(!e){const e="未找到 Antigravity 2.0 应用，请检查 gongfeng.ide.antigravityAppPath 设置。";this.logger.log(e);return void o.window.showErrorMessage(e,"改用 VS Code 打开").then((e=>{"改用 VS Code 打开"===e&&this.openInVSCode(t,a)}))}'
        'const r=[`--ssh-host=${g}`];'
        'this.logger.log(`Launching Antigravity 2.0: ${e} ${r.join(" ")}`);'
        'try{'
        'await this.spawnDetached(e,r),'
        'p&&this.startKeepAlive(s,i),'
        'o.window.showInformationMessage(`已在 Antigravity 2.0 中打开 (${g})，远程目录: ${n}`,"复制远程路径","复制 SSH 命令","改用 VS Code 打开").then((e=>{"复制远程路径"===e?o.env.clipboard.writeText(n):"复制 SSH 命令"===e?o.env.clipboard.writeText(d):"改用 VS Code 打开"===e&&this.openInVSCode(t,a)}))'
        '}catch(e){'
        'this.logger.log("Failed to launch Antigravity 2.0:",e),'
        'o.window.showErrorMessage(`唤起 Antigravity 2.0 失败: ${e?.message||e}`,"改用 VS Code 打开","复制 SSH 命令").then((e=>{"改用 VS Code 打开"===e?this.openInVSCode(t,a):"复制 SSH 命令"===e&&o.env.clipboard.writeText(d)}))}'
        'return}'
        'return this.openInVSCode(t,a)}'
        'async handleUri(e){'
        'const t=new g.VSCodeProgress({location:o.ProgressLocation.Notification,title:h.t("Connecting to GongfengIDE workspace..."),cancellable:!1});'
        'try{'
        'const n=JSON.parse(e.query),{ideHost:r,workspaceId:i,forceNewWindow:s=!0}=n;'
        'if(!r||!i){const e=h.t("Missing ideHost or workspaceId");throw o.window.showErrorMessage(e),new Error(e)}'
        'const{info:a,env:d}=c.deployEnvInfo.getDeployEnvInfoByHost(r,u.DeployEnv.pro);'
        'if(!await(0,l.getIDESession)(d)){const e=h.t("Please login to GongfengIDE first");throw o.window.showErrorMessage(e),new Error(e)}'
        'const f=p.IDEOpenAPI.create(d),{data:m}=await f.workspace.get(i),'
        'b=await this.connector.connect({envInfo:a,env:d,region:(0,l.getRegionFromWorkspace)(m),...n},t.token);'
        'if(this.logger.log("Remote Dest: ",b),!b)return;'
        'const y=Buffer.from(JSON.stringify(b),"utf8").toString("hex");'
        'let{path:I}=e;I||(I=await this.getWorkspacePath(d,i));'
        'const v=(0,l.getRemoteProtocolPrefix)(),w=I?I.startsWith("/")?I:`/${I}`:"/",x=`${v}${y}${w}`;'
        'await this.openInTarget({remoteUri:x,remotePath:w,remoteDest:b,workspaceId:i,env:d,forceNewWindow:s})'
        '}catch(e){this.logger.log("Failed to handleUri ",e),o.window.showErrorMessage(h.t("Failed to connect the Gongfeng IDE."))}'
        'finally{t.resolve()}}'
        'createConnector(){this.connector?.dispose(),this.logger.log("Using gatewayConnector...");'
        'const e=a.ConnectorType.gateway,t=new s.GatewayConnector;'
        'g.BuiltinCommand.setContext("remote.connector",e),this.connector=t}'
        'async getWorkspacePath(e,t){const n=p.IDEOpenAPI.create(e),{data:r}=await n.workspace.get(t),'
        '{projects:o=[]}=r.devfile;if(!o.length)return c.PROJECT_ROOT;'
        'if(o.length>1)return`${c.PROJECT_ROOT}/workspace.code-workspace`;'
        'const[s]=o,{clonePath:a,source:{location:l}}=s,u=i.basename(l).replace(i.extname(l),"");'
        'return a?i.isAbsolute(a)?a:i.posix.join(c.PROJECT_ROOT,a):i.posix.join(c.PROJECT_ROOT,u)}}'
        't.RemoteConnector=f}'
    )
    src = replace_exact_once(src, old_remote_connector, new_remote_connector, "mod_6535.RemoteConnector")
    js_path.write_text(src, encoding="utf-8")


def build_vsix(
    src_vsix: pathlib.Path,
    work_dir: pathlib.Path,
    out_vsix: pathlib.Path | None,
) -> pathlib.Path:
    """Unpack src_vsix into work_dir, apply patches, and write patched VSIX."""
    if not src_vsix.exists():
        raise FileNotFoundError(f"Input VSIX not found: {src_vsix}")

    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True)

    with zipfile.ZipFile(src_vsix, "r") as zin:
        zin.extractall(work_dir)

    version = patch_package_json(work_dir / "extension" / "package.json")
    patch_extension_js(work_dir / "extension" / "out" / "extension.js")

    if out_vsix is None:
        out_vsix = pathlib.Path("dist") / f"gongfeng-ide-desktop-antigravity-{version}.vsix"

    out_vsix.parent.mkdir(parents=True, exist_ok=True)
    if out_vsix.exists():
        out_vsix.unlink()

    with zipfile.ZipFile(out_vsix, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        for root, _, files in os.walk(work_dir):
            for fname in sorted(files):
                full_path = pathlib.Path(root) / fname
                rel_path = full_path.relative_to(work_dir).as_posix()
                zout.write(full_path, rel_path)

    return out_vsix


def find_vscode_cli() -> str | None:
    """Locate VS Code CLI binary on macOS or PATH."""
    for candidate in VSCODE_CLI_CANDIDATES:
        if candidate and pathlib.Path(candidate).exists():
            return candidate
    return None


def download_vsix(url: str, dest: pathlib.Path) -> pathlib.Path:
    """Download the official VSIX from mirror URL."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading VSIX from {url} -> {dest}")
    urllib.request.urlretrieve(url, dest)
    return dest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Patch Gongfeng IDE desktop VSIX to open workspaces in Antigravity / Cursor / Windsurf."
    )
    parser.add_argument(
        "-i",
        "--input",
        type=pathlib.Path,
        help="Path to the original official tgit-desktop.vsix file.",
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="Download the latest official VSIX from the mirror if --input is omitted.",
    )
    parser.add_argument(
        "--mirror-url",
        default=DEFAULT_MIRROR_URL,
        help=f"Official VSIX mirror URL (default: {DEFAULT_MIRROR_URL}).",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=pathlib.Path,
        default=None,
        help="Output patched VSIX path (default: ./dist/gongfeng-ide-desktop-antigravity-<version>.vsix).",
    )
    parser.add_argument(
        "-w",
        "--work-dir",
        type=pathlib.Path,
        default=pathlib.Path("work"),
        help="Temporary unpack directory (default: ./work).",
    )
    parser.add_argument(
        "--install",
        action="store_true",
        help="Install the patched VSIX into VS Code via `code --install-extension --force`.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    src_vsix = args.input

    if src_vsix is None:
        if args.download:
            src_vsix = download_vsix(args.mirror_url, args.work_dir.parent / "tgit-desktop-official.vsix")
        else:
            print(
                "Error: please provide --input <path/to/tgit-desktop.vsix> (or pass --download inside corp network).",
                file=sys.stderr,
            )
            return 2

    out_vsix = build_vsix(src_vsix, args.work_dir, args.output)
    print(f"Built patched VSIX: {out_vsix} ({out_vsix.stat().st_size} bytes)")

    if args.install:
        code_cli = find_vscode_cli()
        if not code_cli:
            print("Error: VS Code CLI (`code`) not found. Install the VSIX manually.", file=sys.stderr)
            return 1
        print(f"Installing via {code_cli}...")
        subprocess.run([code_cli, "--install-extension", str(out_vsix), "--force"], check=True)
        print("Installation complete. Reload VS Code if it is already running.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
