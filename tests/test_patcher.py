#!/usr/bin/env python3
"""Unit tests for patch_vsix.py using synthetic VSIX fixtures (no proprietary binary needed)."""

import json
import pathlib
import tempfile
import unittest
import zipfile

from patch_vsix import build_vsix, patch_extension_js, patch_package_json


SAMPLE_EXTENSION_JS = (
    '/* prefix */'
    'function b(e,t){const{extension:n}=e;return new d.Updater({'
    'remoteVersionURL:l.VERSION_URL,currentVersion:n.packageJSON.lastBuildTime,'
    'logger:new h.LoggerIntegration("Updater"),downloadURL:l.DOWNLOAD_URL,'
    'extension:n,comparer:(e,t)=>e<t}).requestUpgrade(t)}'
    't.activate=async function(e){'
    'if(!await b(e,!0))return;'
    'if(!await async function(){const e=new h.LoggerIntegration("Dependencies"),'
    't=(0,g.isCodeBuddyIDE)(),n=t?"codebuddy.codebuddy-remote-ssh":"ms-vscode-remote.remote-ssh",'
    'i=t?"CodeBuddy Remote - SSH":"Remote - SSH";'
    'if(e.log(`Checking "${n}" extension...`),r.extensions.getExtension(n))'
    'return e.log(`"${n}" extension installed...`),!0;'
    'const o=m.t("Install"),s=m.t("Cancel");'
    'return await r.window.showErrorMessage(m.t(\'Please install "{0}" extension to connect to a GongfengIDE workspace.\',i),o,s)!==s'
    '&&(e.log(`Installing "${n}" extension`),await d.BuiltinCommand.openExtension(n),await d.BuiltinCommand.installExtension(n),!0)}())return;'
    '}'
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
    '/* suffix */'
)


class PatcherTests(unittest.TestCase):
    def test_build_vsix_roundtrip_and_idempotency_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            src_vsix = tmp_dir / "official.vsix"
            work_dir = tmp_dir / "work"
            out_vsix = tmp_dir / "patched.vsix"

            pkg = {"name": "tgit-desktop", "version": "2.1.12", "contributes": {"configuration": {"properties": {}}}}
            with zipfile.ZipFile(src_vsix, "w") as zf:
                zf.writestr("extension/package.json", json.dumps(pkg))
                zf.writestr("extension/out/extension.js", SAMPLE_EXTENSION_JS)

            built = build_vsix(src_vsix, work_dir, out_vsix)
            self.assertTrue(built.exists())

            with zipfile.ZipFile(built, "r") as zf:
                patched_pkg = json.loads(zf.read("extension/package.json").decode("utf-8"))
                patched_js = zf.read("extension/out/extension.js").decode("utf-8")

            props = patched_pkg["contributes"]["configuration"]["properties"]
            self.assertEqual(props["gongfeng.ide.openTarget"]["default"], "antigravity-ide")
            self.assertIn("cursor", props["gongfeng.ide.openTarget"]["enum"])
            self.assertIn("windsurf", props["gongfeng.ide.openTarget"]["enum"])
            self.assertIn("openInTarget", patched_js)
            self.assertIn("ensureAntigravityServerInstalled", patched_js)
            self.assertIn("disableAutoUpdate", patched_js)

            # Re-patching an already-patched VSIX should raise cleanly
            with self.assertRaises(RuntimeError):
                patch_extension_js(work_dir / "extension" / "out" / "extension.js")

    def test_patch_package_json_preserves_existing_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg_path = pathlib.Path(tmp) / "package.json"
            pkg_path.write_text(
                json.dumps({"version": "2.1.12", "contributes": {"configuration": {"properties": {"existing": {}}}}}),
                encoding="utf-8",
            )
            ver = patch_package_json(pkg_path)
            self.assertEqual(ver, "2.1.12")
            data = json.loads(pkg_path.read_text(encoding="utf-8"))
            self.assertIn("existing", data["contributes"]["configuration"]["properties"])
            self.assertIn("gongfeng.ide.preinstallAntigravityServer", data["contributes"]["configuration"]["properties"])


if __name__ == "__main__":
    unittest.main()
