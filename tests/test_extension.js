#!/usr/bin/env node
"use strict";

/**
 * Integration tests against an unpacked, patched extension directory.
 * Usage:
 *   node tests/test_extension.js [--ext-dir /path/to/work/extension]
 */

const assert = require("assert");
const EventEmitter = require("events");
const fs = require("fs");
const Module = require("module");
const os = require("os");
const path = require("path");
const { Writable } = require("stream");

function parseExtDir() {
  const idx = process.argv.indexOf("--ext-dir");
  if (idx !== -1 && process.argv[idx + 1]) {
    return path.resolve(process.argv[idx + 1]);
  }
  return path.resolve(__dirname, "..", "work", "extension");
}

const EXT_DIR = parseExtDir();
const EXT_JS = path.join(EXT_DIR, "out", "extension.js");

if (!fs.existsSync(EXT_JS)) {
  console.error(`Patched extension not found at ${EXT_JS}. Run patch_vsix.py first.`);
  process.exit(1);
}

// Create temporary dummy executables so resolveExecutable() works cross-machine
const tmpBinDir = fs.mkdtempSync(path.join(os.tmpdir(), "gf-bridge-test-"));
const dummyIdeDir = path.join(tmpBinDir, "antigravity-ide-app");
const dummyIdeBinDir = path.join(dummyIdeDir, "bin");
fs.mkdirSync(dummyIdeBinDir, { recursive: true });
fs.writeFileSync(
  path.join(dummyIdeDir, "product.json"),
  JSON.stringify({
    quality: "stable",
    ideVersion: "2.8.0",
    commit: "deadbeef1234",
    serverApplicationName: "antigravity-ide-server",
    serverDataFolderName: ".antigravity-ide-server",
  })
);
const dummyAntigravityIde = path.join(dummyIdeBinDir, "antigravity-ide");
const dummyAntigravityApp = path.join(tmpBinDir, "Antigravity");
const dummyCursor = path.join(tmpBinDir, "cursor");
const dummyWindsurf = path.join(tmpBinDir, "windsurf");
for (const p of [dummyAntigravityIde, dummyAntigravityApp, dummyCursor, dummyWindsurf]) {
  fs.writeFileSync(p, "#!/bin/sh\nexit 0\n");
}

// Create dummy cached server tarball in a temporary HOME so no real cache/network is touched
const fakeHome = fs.mkdtempSync(path.join(os.tmpdir(), "gf-bridge-home-"));
const fakeCacheDir = path.join(fakeHome, ".cache", "gongfeng-antigravity");
fs.mkdirSync(fakeCacheDir, { recursive: true });
const fakeTarball = path.join(fakeCacheDir, "stable-2.8.0-deadbeef1234-linux-x64.tar.gz");
fs.writeFileSync(fakeTarball, Buffer.alloc(1_200_000, 0x41));

const state = {
  config: {
    env: "pro",
    openTarget: "antigravity-ide",
    antigravityIdePath: dummyAntigravityIde,
    antigravityAppPath: dummyAntigravityApp,
    cursorPath: dummyCursor,
    windsurfPath: dummyWindsurf,
    preinstallAntigravityServer: true,
    copySshCommandOnOpen: true,
    keepAliveOnExternalOpen: true,
    disableAutoUpdate: true,
  },
  remoteServerStatus: "NEED_INSTALL",
  clipboardText: null,
  executedCommands: [],
  spawned: [],
  sshUploadedBytes: 0,
  infoMessages: [],
  warningMessages: [],
  errorMessages: [],
  registeredUriHandler: null,
  installedExtensions: new Set(["ms-vscode-remote.remote-ssh"]),
  uriScheme: "vscode",
  appName: "Visual Studio Code",
  heartbeatCalls: [],
};

class MockUri {
  constructor(str) {
    this._str = str;
    const m = str.match(/^([^:]+):\/\/([^/?#]*)([^?#]*)(?:\?([^#]*))?/);
    this.scheme = m ? m[1] : "";
    this.authority = m ? m[2] : "";
    this.path = m ? m[3] : "";
    this.query = m ? m[4] || "" : "";
  }
  toString() {
    return this._str;
  }
  static parse(s) {
    return new MockUri(s);
  }
  static from(o) {
    return new MockUri(`${o.scheme}://${o.authority || ""}${o.path || ""}${o.query ? "?" + o.query : ""}`);
  }
  static file(p) {
    return new MockUri(`file://${p}`);
  }
}

class MockEventEmitter {
  constructor() {
    this._listeners = [];
    this.event = (fn) => {
      this._listeners.push(fn);
      return { dispose: () => {} };
    };
  }
  fire(v) {
    for (const l of this._listeners) l(v);
  }
  dispose() {
    this._listeners = [];
  }
}

const mockVscode = {
  Uri: MockUri,
  EventEmitter: MockEventEmitter,
  ExtensionKind: { UI: 1, Workspace: 2 },
  ProgressLocation: { Notification: 15, Window: 10 },
  FileSystemError: class FileSystemError extends Error {},
  TreeItem: class TreeItem {},
  TreeItemCollapsibleState: { None: 0, Collapsed: 1, Expanded: 2 },
  ThemeIcon: class ThemeIcon {
    constructor(id) {
      this.id = id;
    }
  },
  l10n: {
    t: (msg, ...args) => msg.replace(/\{(\d+)\}/g, (_, i) => args[i]),
  },
  env: {
    get uriScheme() {
      return state.uriScheme;
    },
    get appName() {
      return state.appName;
    },
    sessionId: "test-session",
    appRoot: "/Applications/Visual Studio Code.app/Contents/Resources/app",
    clipboard: {
      writeText: async (txt) => {
        state.clipboardText = txt;
      },
    },
    asExternalUri: async (u) => u,
    openExternal: async () => true,
  },
  workspace: {
    workspaceFolders: undefined,
    getConfiguration: () => ({
      get: (k, def) => (k in state.config ? state.config[k] : def),
    }),
    onDidOpenTextDocument: () => ({ dispose: () => {} }),
  },
  extensions: {
    getExtension: (id) => (state.installedExtensions.has(id) ? { id } : undefined),
  },
  authentication: {
    registerAuthenticationProvider: () => ({ dispose: () => {} }),
    getSession: async () => undefined,
    onDidChangeSessions: () => ({ dispose: () => {} }),
  },
  commands: {
    registerCommand: () => ({ dispose: () => {} }),
    executeCommand: async (cmd, ...args) => {
      state.executedCommands.push({ cmd, args });
    },
  },
  window: {
    createOutputChannel: () => ({
      appendLine: () => {},
      show: () => {},
      dispose: () => {},
    }),
    createTreeView: () => ({ dispose: () => {} }),
    registerUriHandler: (handler) => {
      state.registeredUriHandler = handler;
      return { dispose: () => {} };
    },
    withProgress: async (_opts, task) =>
      task({ report: () => {} }, { isCancellationRequested: false, onCancellationRequested: () => {} }),
    showInformationMessage: async (msg, ...btns) => {
      state.infoMessages.push({ msg, btns });
      return undefined;
    },
    showWarningMessage: async (msg, ...btns) => {
      state.warningMessages.push({ msg, btns });
      return undefined;
    },
    showErrorMessage: async (msg, ...btns) => {
      state.errorMessages.push({ msg, btns });
      return undefined;
    },
  },
};

const mockChildProcess = {
  spawn: (bin, args, opts) => {
    state.spawned.push({ bin, args, opts });
    const proc = new EventEmitter();
    proc.stdout = new EventEmitter();
    proc.stderr = new EventEmitter();
    proc.stderr.resume = () => {};
    proc.stderr.unref = () => {};
    proc.unref = () => {};
    proc.kill = () => {};

    if (bin === "ssh") {
      const remoteCmd = args[args.length - 1] || "";
      if (remoteCmd.includes("STATUS=READY")) {
        setImmediate(() => {
          if (state.remoteServerStatus === "READY") {
            proc.stdout.emit("data", Buffer.from("STATUS=READY\n"));
          } else {
            proc.stdout.emit("data", Buffer.from("STATUS=NEED_INSTALL\nOS=Linux\nARCH=x86_64\n"));
          }
          proc.emit("close", 0);
        });
      } else if (remoteCmd.includes("tar -xzf -")) {
        let bytes = 0;
        proc.stdin = new Writable({
          write(chunk, _enc, cb) {
            bytes += chunk.length;
            cb();
          },
          final(cb) {
            state.sshUploadedBytes = bytes;
            cb();
            setImmediate(() => proc.emit("close", 0));
          },
        });
      }
    } else {
      setImmediate(() => {
        proc.emit("exit", 0);
        proc.emit("close", 0);
      });
    }
    return proc;
  },
};

const mockOs = {
  ...os,
  homedir: () => fakeHome,
};

const origLoad = Module._load;
Module._load = function (request) {
  if (request === "vscode") return mockVscode;
  if (request === "child_process") return mockChildProcess;
  if (request === "os") return mockOs;
  return origLoad.apply(this, arguments);
};

process.env.ELECTRON_RUN_AS_NODE = "1";
process.env.VSCODE_IPC_HOOK_CLI = "/tmp/fake-vscode.sock";
process.env.VSCODE_PID = "99999";

async function runTests() {
  try {
    const ext = require(EXT_JS);
    const subscriptions = [];
    const ctx = {
      subscriptions,
      extension: {
        id: "tgit.tgit-desktop",
        extensionKind: 1,
        packageJSON: require(path.join(EXT_DIR, "package.json")),
      },
      secrets: {
        get: async () => null,
        store: async () => {},
        delete: async () => {},
        onDidChange: () => ({ dispose: () => {} }),
      },
    };

    await ext.activate(ctx);
    const remoteConnector = subscriptions.find((s) => s && typeof s.openInTarget === "function");
    assert.ok(remoteConnector, "RemoteConnector found");

    const prod = remoteConnector.readAntigravityProductInfo(dummyAntigravityIde);
    assert.strictEqual(prod.ideVersion, "2.8.0");
    assert.strictEqual(prod.commit, "deadbeef1234");
    assert.deepStrictEqual(remoteConnector.mapRemotePlatformArch("Linux", "x86_64"), {
      platform: "linux",
      arch: "x64",
    });
    assert.deepStrictEqual(remoteConnector.mapRemotePlatformArch("Linux", "aarch64"), {
      platform: "linux",
      arch: "arm",
    });

    const origStartKeepAlive = remoteConnector.startKeepAlive.bind(remoteConnector);
    remoteConnector.startKeepAlive = function (env, wsId) {
      state.heartbeatCalls.push({ env, wsId });
      return origStartKeepAlive(env, wsId);
    };

    const sampleDest = {
      user: "workspace_demo_00000001",
      workspaceId: "workspace_demo_00000001",
      hostName: "gz-GongfengIDE",
      env: "pro",
    };
    const hexDest = Buffer.from(JSON.stringify(sampleDest), "utf8").toString("hex");

    // 1. Antigravity IDE with missing server -> pushes cached tarball via SSH, then opens folder-uri
    state.remoteServerStatus = "NEED_INSTALL";
    state.config.openTarget = "antigravity-ide";
    await remoteConnector.openInTarget({
      remoteUri: `vscode-remote://ssh-remote+${hexDest}/projects/demo-repo`,
      remotePath: "/projects/demo-repo",
      remoteDest: sampleDest,
      workspaceId: sampleDest.workspaceId,
      env: "pro",
      forceNewWindow: true,
    });
    assert.strictEqual(state.spawned.length, 3);
    assert.strictEqual(state.sshUploadedBytes, 1_200_000);
    assert.strictEqual(state.spawned[2].bin, dummyAntigravityIde);
    assert.deepStrictEqual(state.spawned[2].args, [
      "--new-window",
      "--folder-uri",
      `vscode-remote://ssh-remote+${hexDest}/projects/demo-repo`,
    ]);
    assert.strictEqual(state.spawned[2].opts.env.ELECTRON_RUN_AS_NODE, undefined);
    assert.strictEqual(state.spawned[2].opts.env.VSCODE_IPC_HOOK_CLI, undefined);
    assert.strictEqual(state.clipboardText, "ssh workspace_demo_00000001@gz-GongfengIDE");
    assert.strictEqual(state.heartbeatCalls.length, 1);

    // 2. Antigravity IDE when server is READY -> skips SSH upload, uses --file-uri for .code-workspace
    state.spawned.length = 0;
    state.sshUploadedBytes = 0;
    state.remoteServerStatus = "READY";
    await remoteConnector.openInTarget({
      remoteUri: `vscode-remote://ssh-remote+${hexDest}/projects/workspace.code-workspace`,
      remotePath: "/projects/workspace.code-workspace",
      remoteDest: sampleDest,
      workspaceId: sampleDest.workspaceId,
      env: "pro",
      forceNewWindow: false,
    });
    assert.strictEqual(state.spawned.length, 2);
    assert.strictEqual(state.sshUploadedBytes, 0);
    assert.deepStrictEqual(state.spawned[1].args, [
      "--reuse-window",
      "--file-uri",
      `vscode-remote://ssh-remote+${hexDest}/projects/workspace.code-workspace`,
    ]);

    // 3. Cursor target -> skips Antigravity server preinstall, launches Cursor with --folder-uri
    state.spawned.length = 0;
    state.config.openTarget = "cursor";
    await remoteConnector.openInTarget({
      remoteUri: `vscode-remote://ssh-remote+${hexDest}/projects/demo-repo`,
      remotePath: "/projects/demo-repo",
      remoteDest: sampleDest,
      workspaceId: sampleDest.workspaceId,
      env: "pro",
      forceNewWindow: true,
    });
    assert.strictEqual(state.spawned.length, 1);
    assert.strictEqual(state.spawned[0].bin, dummyCursor);
    assert.deepStrictEqual(state.spawned[0].args, [
      "--new-window",
      "--folder-uri",
      `vscode-remote://ssh-remote+${hexDest}/projects/demo-repo`,
    ]);

    // 4. Windsurf target -> launches Windsurf with --folder-uri
    state.spawned.length = 0;
    state.config.openTarget = "windsurf";
    await remoteConnector.openInTarget({
      remoteUri: `vscode-remote://ssh-remote+${hexDest}/projects/demo-repo`,
      remotePath: "/projects/demo-repo",
      remoteDest: sampleDest,
      workspaceId: sampleDest.workspaceId,
      env: "pro",
      forceNewWindow: true,
    });
    assert.strictEqual(state.spawned.length, 1);
    assert.strictEqual(state.spawned[0].bin, dummyWindsurf);

    // 5. Antigravity 2.0 target -> launches with --ssh-host=
    state.spawned.length = 0;
    state.config.openTarget = "antigravity";
    await remoteConnector.openInTarget({
      remoteUri: `vscode-remote://ssh-remote+${hexDest}/projects/demo-repo`,
      remotePath: "/projects/demo-repo",
      remoteDest: sampleDest,
      workspaceId: sampleDest.workspaceId,
      env: "pro",
      forceNewWindow: true,
    });
    assert.strictEqual(state.spawned.length, 1);
    assert.strictEqual(state.spawned[0].bin, dummyAntigravityApp);
    assert.deepStrictEqual(state.spawned[0].args, ["--ssh-host=workspace_demo_00000001@gz-GongfengIDE"]);

    // 6. VS Code fallback
    state.spawned.length = 0;
    state.config.openTarget = "vscode";
    await remoteConnector.openInTarget({
      remoteUri: `vscode-remote://ssh-remote+${hexDest}/projects/demo-repo`,
      remotePath: "/projects/demo-repo",
      remoteDest: sampleDest,
      workspaceId: sampleDest.workspaceId,
      env: "pro",
      forceNewWindow: true,
    });
    assert.strictEqual(state.spawned.length, 0);
    assert.strictEqual(state.executedCommands.filter((c) => c.cmd === "vscode.openFolder").length, 1);

    // 7. OAuth URI callback works even without ms-vscode-remote.remote-ssh
    state.installedExtensions.clear();
    state.config.openTarget = "antigravity-ide";
    let authHandled = false;
    const authProvider = subscriptions.find((s) => s && s.loginManager);
    authProvider.handleUri = () => {
      authHandled = true;
    };
    await state.registeredUriHandler.handleUri(
      MockUri.parse("vscode://tgit.tgit-desktop/pro/complete-auth?code=mock123")
    );
    assert.strictEqual(authHandled, true);

    for (const s of subscriptions) {
      if (s && typeof s.dispose === "function") s.dispose();
    }
    assert.strictEqual(remoteConnector.keepAliveTasks.size, 0);
    assert.strictEqual(state.errorMessages.length, 0);
    assert.strictEqual(state.warningMessages.length, 0);

    console.log("ALL 7 INTEGRATION TESTS PASSED!");
  } finally {
    fs.rmSync(tmpBinDir, { recursive: true, force: true });
    fs.rmSync(fakeHome, { recursive: true, force: true });
  }
}

runTests().catch((err) => {
  console.error("TEST FAILED:", err);
  process.exit(1);
});
