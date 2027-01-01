"""Private offline worker lifecycle; no arbitrary command or process control."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser

ROOT=Path(__file__).resolve().parents[1]
START_SECONDS=90
STOP_SECONDS=15
MAX_STATE=1024
MAX_LOG=12_000
NAME=".mochi-background"

def _folder(root, *, create=False):
    folder=Path(root)/NAME
    if create:
        try:folder.mkdir(mode=0o700)
        except FileExistsError:pass
    info=folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
        raise ValueError("Unsafe background control directory.")
    return folder

def _check_file(path):
    try:info=path.lstat()
    except FileNotFoundError:return False
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1
            or getattr(info,"st_file_attributes",0)&0x400):
        raise ValueError("Unsafe background control file.")
    return True

def _read(root,name):
    try:
        path=_folder(root)/name
        if not _check_file(path):return None
        if path.stat().st_size>MAX_STATE:return None
        with path.open("rb") as stream:
            raw=stream.read(MAX_STATE+1)
        if len(raw)>MAX_STATE:return None
        value=json.loads(raw)
        return value if isinstance(value,dict) else None
    except (FileNotFoundError,ValueError,UnicodeError,OSError):
        return None

def _write(root,name,data):
    folder=_folder(root,create=True)
    path=folder/name
    _check_file(path)
    fd,tmp=tempfile.mkstemp(prefix=".control-",dir=folder)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(data)
        _check_file(path)
        os.replace(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)

def status(root):
    state=_read(root,"state.json")
    if (not state or set(state)!={"run","port","phase"} or
            not isinstance(state["run"],str) or not re.fullmatch(r"[a-f0-9]{48}",state["run"])
            or type(state["port"]) is not int or not 1<=state["port"]<=65535
            or state["phase"] not in {"starting","ready","stopped","failed"}):
        return None
    return state

@contextlib.contextmanager
def _control_lock(root):
    from .runtime_guard import installation_lease,RuntimeBusyError
    deadline=time.monotonic()+2
    while True:
        cm=installation_lease(root,purpose="control")
        try:cm.__enter__()
        except RuntimeBusyError:
            if time.monotonic()>=deadline:raise
            time.sleep(.05)
            continue
        try:yield
        finally:cm.__exit__(None,None,None)
        return

def _set_state(root,run,port,phase, *, owned=False):
    with _control_lock(root):
        if owned:
            current=status(root)
            if not current or current["run"]!=run:return False
        _write(root,"state.json",json.dumps({"run":run,"port":port,"phase":phase}).encode("ascii"))
        return True

def _request_stop(root,run):
    # A stale marker cannot stop any subsequent worker.
    with _control_lock(root):
        current=status(root)
        if current and current["run"]==run:
            _write(root,"stop.json",json.dumps({"run":run}).encode("ascii"))

def _stopped(root,run):
    return _read(root,"stop.json")=={"run":run}

def _health(port):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/health",timeout=.6) as response:
            raw=response.read(4097)
            if len(raw)>4096:return None
            data=json.loads(raw)
        return data if (isinstance(data,dict) and data.get("protocol")=="MOCHI/1.0"
            and data.get("status")=="ready" and data.get("agent")=="mochi-local"
            and data.get("provider")=="local" and data.get("offline_locked") is True
            and not data.get("local_ollama_allowed") and data.get("background_shutdown_available")) else None
    except (OSError,ValueError,TimeoutError):
        return None

class _StartupLog(io.TextIOBase):
    """Retain at most a small startup-only diagnostic; never record chat."""
    def __init__(self):
        super().__init__()
        self.data=""
        self.active=True
    def write(self,value):
        if self.active:self.data=(self.data+str(value)[-MAX_LOG:])[-MAX_LOG:]
        return len(value)
    def flush(self):pass
    def finish(self,root):
        if not self.active:return
        self.active=False
        _write(root,"startup.log",self.data.encode("utf-8",errors="replace")[-MAX_LOG:])

def launch_background(root,port, *, no_browser=False):
    """Launch one worker, wait for exact run state and native health."""
    root=Path(root)
    run=secrets.token_hex(24)
    _set_state(root,run,port,"starting")
    env=dict(os.environ)
    env.update(MOCHI_OFFLINE_LOCK="1",MOCHI_BRAIN="off",MOCHI_MODEL_PROVIDER="local",
               MOCHI_NO_BROWSER="1",MOCHI_LOCAL_PORT=str(port))
    for key in ("MOCHI_ALLOW_LOCAL_OLLAMA","MOCHI_OLLAMA_MODEL","OLLAMA_API_KEY"):
        env.pop(key,None)
    opts={"creationflags":subprocess.CREATE_NO_WINDOW} if os.name=="nt" else {"start_new_session":True}
    try:
        process=subprocess.Popen([sys.executable,"-m","mochi_model.background_launcher","--worker",run,str(port)],
            cwd=root,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**opts)
    except OSError:
        _set_state(root,run,port,"failed",owned=True)
        raise
    deadline=time.monotonic()+START_SECONDS
    while time.monotonic()<deadline:
        state=status(root)
        if process.poll() is not None or (state and state["run"]==run and state["phase"]=="failed"):
            _set_state(root,run,port,"failed",owned=True)
            print(f"MOCHI could not start. Review {root/NAME/'startup.log'}.")
            return 2
        if state=={"run":run,"port":port,"phase":"ready"} and _health(port):
            print(f"MOCHI ready offline at http://127.0.0.1:{port}.")
            print("Use Quit in the interface or MOCHI.bat --stop-background before updating.")
            if not no_browser:
                try:opened=webbrowser.open(f"http://127.0.0.1:{port}")
                except (OSError,webbrowser.Error):opened=False
                if not opened:print("Open the displayed local URL in your browser.")
            return 0
        time.sleep(.15)
    # No arbitrary process kill; ask only this pending worker to exit safely.
    _request_stop(root,run)
    print(f"MOCHI startup timed out. A stop was requested; check {root/NAME/'startup.log'} before retrying.")
    return 2

def stop_background(root):
    state=status(root)
    if not state or state["phase"] not in {"ready","starting"}:
        print("No owned background MOCHI is marked active.")
        return 0
    _request_stop(root,state["run"])
    deadline=time.monotonic()+STOP_SECONDS
    while time.monotonic()<deadline:
        current=status(root)
        if current!=state and (not current or current["run"]!=state["run"]
                or current["phase"] in {"stopped","failed"}):
            print("MOCHI background worker has stopped.")
            return 0
        # A previously ready worker may have crashed before publishing a
        # final state. The authoritative runtime lease is then released.
        if state["phase"]=="ready":
            from .runtime_guard import installation_lease,RuntimeBusyError
            try:
                with installation_lease(root):
                    _set_state(root,state["run"],state["port"],"stopped",owned=True)
                print("No running background worker remains.")
                return 0
            except RuntimeBusyError:pass
        time.sleep(.2)
    print("Stop requested, but MOCHI did not confirm exit yet. It may be completing a local request; retry later.")
    return 2

def worker(root,run,port):
    if status(root)!={"run":run,"port":port,"phase":"starting"}:
        return 2
    # The worker cannot opt into another provider via environment.
    os.environ.update(MOCHI_OFFLINE_LOCK="1",MOCHI_BRAIN="off",MOCHI_MODEL_PROVIDER="local",
                      MOCHI_NO_BROWSER="1",MOCHI_LOCAL_PORT=str(port))
    for key in ("MOCHI_ALLOW_LOCAL_OLLAMA","MOCHI_OLLAMA_MODEL","OLLAMA_API_KEY"):
        os.environ.pop(key,None)
    log=_StartupLog()
    code=2
    try:
        with contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
            from . import launch,interface,server
            def ready():
                log.finish(root)
                _set_state(root,run,port,"ready",owned=True)
            def serve():
                server.MochiHandler=interface.InterfaceHandler
                return server.main(stop_requested=lambda: _stopped(root,run) or (status(root) or {}).get("run")!=run,on_ready=ready)
            code=launch.main([],serve=serve)
    except Exception as exc:
        # Do not record arbitrary exception text (may include private data).
        log.write(f"Startup or runtime failed: {type(exc).__name__}\n")
    finally:
        try:log.finish(root)
        finally:_set_state(root,run,port,"stopped" if code==0 else "failed",owned=True)
    return code

# Desktop convenience links stay on the existing native/offline paths.
# The updater link deliberately has no --yes or signature override.
_SHORTCUT_PS = r"""
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$desktop = $shell.SpecialFolders.Item('Desktop')
if ([String]::IsNullOrEmpty($desktop) -or -not [IO.Directory]::Exists($desktop)) { exit 2 }
$plan = ConvertFrom-Json -InputObject $env:MOCHI_SHORTCUT_PLAN
foreach ($item in $plan) {
    $target = [IO.Path]::Combine($desktop, $item.name)
    if ([IO.File]::Exists($target) -or [IO.Directory]::Exists($target)) { continue }
    $tmp = [IO.Path]::Combine($desktop, 'MOCHI-' + [Guid]::NewGuid().ToString('N') + '.lnk')
    try {
        $link = $shell.CreateShortcut($tmp)
        $link.TargetPath = $item.target
        $link.Arguments = $item.arguments
        $link.WorkingDirectory = $item.cwd
        $link.Description = $item.description
        if ($item.icon) { $link.IconLocation = $item.icon + ',0' }
        $link.Save()
        # .NET Move does not overwrite a user-owned or concurrent shortcut.
        try { [IO.File]::Move($tmp, $target) }
        catch {
            if (-not [IO.File]::Exists($target) -and -not [IO.Directory]::Exists($target)) { throw }
        }
    } finally {
        if ([IO.File]::Exists($tmp)) { [IO.File]::Delete($tmp) }
    }
}
"""


def _shortcut_file(root, relative, *, icon=False):
    """Use only a regular installation asset, never a linked external path."""
    path=root.joinpath(*relative.split("/"))
    try:
        # Windows junctions and other reparse points are also excluded.
        for item in (path, *path.parents):
            if item==root:
                break
            info=item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
                return None
        if not path.is_file() or root not in path.resolve().parents:
            return None
        if icon:
            if not 22 <= path.stat().st_size <= 1024*1024:
                return None
            with path.open("rb") as handle:
                if handle.read(4)!=b"\0\0\1\0":
                    return None
        return str(path)
    except OSError:
        return None


def _shortcut_plan(root):
    """Fixed local target/argument pairs; no commands from owner data or UI."""
    root=Path(root).resolve()
    interpreter=_shortcut_file(root,".venv/Scripts/pythonw.exe")
    if not interpreter:
        return []
    # Setup records the owner's chosen profile only after its readiness
    # checks. Unknown/corrupt/missing records keep the explicit Run shortcut
    # native-only. Launch still rechecks the provider on every use.
    receipt=_read(root,"first-run.json")
    local=bool(receipt and set(receipt)=={"version","profile"}
               and type(receipt.get("version")) is int and receipt["version"]==1
               and receipt.get("profile") in ("ollama","complete"))
    run_args="--local-ollama" if local else "--offline"
    run_description=("Run MOCHI with the prepared local Ollama model (native fallback)" if local
                     else "Run MOCHI offline in a visible diagnostic console")
    plan=[]
    for name,target,arguments,icon_name,description in (
        ("MOCHI.lnk",interpreter,"-m mochi_model.background_launcher --desktop","mochi.ico",
         "Launch MOCHI offline (quiet background chat)"),
        ("MOCHI Run.lnk",_shortcut_file(root,"MOCHI.bat"),run_args,"run.ico",run_description),
        ("MOCHI Updater.lnk",_shortcut_file(root,"UPDATE.bat"),"","updater.ico",
         "Check signed MOCHI updates (confirmation required to install)"),
    ):
        icon=_shortcut_file(root,"icons/"+icon_name,icon=True)
        # Older source trees can still create the original convenience link.
        # New auxiliary links require their own actual target and curated icon.
        if target and (icon or name=="MOCHI.lnk"):
            plan.append({"name":name,"target":target,"arguments":arguments,
                         "cwd":str(root),"icon":icon,"description":description})
    return plan


def create_desktop_shortcut(root):
    """Best effort on prepared Windows only; no elevation or overwrite."""
    if os.name != "nt" or os.environ.get("MOCHI_NO_BROWSER") or os.environ.get("MOCHI_DESKTOP_LAUNCH"):
        return False
    try:
        root=Path(root).resolve()
        plan=_shortcut_plan(root)
        if not plan:
            return False
        env=dict(os.environ, MOCHI_SHORTCUT_PLAN=json.dumps(plan))
        system=Path(os.environ.get("SystemRoot",r"C:\Windows"))
        powershell=system/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
        if not powershell.is_file():
            return False
        result=subprocess.run([str(powershell),"-NoProfile","-NonInteractive","-Command",_SHORTCUT_PS],
            env=env,cwd=root,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW,timeout=15,check=False)
        return result.returncode==0
    except (OSError,subprocess.TimeoutExpired):
        return False

def _desktop_command(root):
    """The exact existing offline bootstrap command; no shell or user text."""
    root=Path(root).resolve()
    command=[str(root/".venv"/"Scripts"/"python.exe"),str(root/"mochi_model"/"bootstrap.py"),"--background","--offline"]
    kit=root/"offline-kit"
    if (kit/"requirements.lock").is_file():
        command.extend(["--offline-kit",str(kit)])
    return command

def desktop_launch(root):
    if os.name!="nt":
        return 2
    root=Path(root).resolve()
    env=dict(os.environ,MOCHI_DESKTOP_LAUNCH="1",MOCHI_OFFLINE_LOCK="1",MOCHI_BRAIN="off",MOCHI_MODEL_PROVIDER="local")
    env.pop("MOCHI_ALLOW_LOCAL_OLLAMA",None)
    env.pop("MOCHI_OLLAMA_MODEL",None)
    try:
        result=subprocess.run(_desktop_command(root),cwd=root,env=env,stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW,check=False)
        code=result.returncode
    except OSError:
        code=2
    if code:
        # No duplicate dashboard or diagnostic disclosure. This is shown only
        # for a failed launch; the existing batch remains the repair path.
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,"MOCHI could not start. Open MOCHI.bat to see the setup or repair message.","MOCHI",0x10)
    return code

def main(argv):
    if argv == ["--desktop"]:
        return desktop_launch(ROOT)
    if (len(argv)!=3 or argv[0]!="--worker" or not re.fullmatch(r"[a-f0-9]{48}",argv[1])
            or not argv[2].isdigit() or not 1<=int(argv[2])<=65535):
        return 2
    return worker(ROOT,argv[1],int(argv[2]))

if __name__=="__main__":
    raise SystemExit(main(sys.argv[1:]))
