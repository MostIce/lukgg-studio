"""LUK.GG desktop orchestration: character edits, outfit replacements, Prepare, Start and restoration.

Batch D removed the native mod loader, capture tools, native shape export and user-facing .azmod
import/export. Their stored files (data/native-mods, native-mappings, capture-index.json, profiles)
are kept untouched for rollback and are never loaded."""
from __future__ import annotations
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

# Keep the stable program entry path when app/ is a junction to a tested version.
ROOT=Path(__file__).absolute().parents[1]
DATA=ROOT/"data"


def editor_component(root):
    """Switch validated editing code without overwriting its runtime or user workspace."""
    config=Path(root)/"data/components.json"
    if not config.exists():return Path(root)/"Components/Editor"
    value=json.loads(config.read_text("utf-8-sig"))
    name=value.get("editorVersion")
    if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}",name):
        raise RuntimeError("Invalid editor component selection")
    base=Path(root)/"Components/EditorVersions"
    component=base/name
    if not component.resolve().is_relative_to(base.resolve()) or not (component/"component.json").is_file():
        raise RuntimeError("The selected editor component is missing. Restore data/components.json from its update backup.")
    return component


EDITOR=editor_component(ROOT)
# Batch D correction: absolute. The editor modules default to the relative "workspace/mods", which
# only resolves after install() changes into EDITOR; selection-save, edit-sync and library-remove
# never did, so they saw no library from the program folder (the switch-reset regression).
def mods_dir():return EDITOR/"workspace/mods"  # absolute, follows EDITOR
sys.path.insert(0,str(EDITOR/"src"))
sys.path.insert(0,str(ROOT/"app"))


class PhaseTimer:
    """Elapsed time per Prepare step, logged as one line (diagnostics only)."""
    def __init__(self):self.start=self.last=time.perf_counter();self.steps=[]
    def mark(self,name):
        now=time.perf_counter();self.steps.append((name,now-self.last));self.last=now
    def line(self,label):
        parts=", ".join(f"{name} {seconds:.1f}s" for name,seconds in self.steps if seconds>=0.05)
        return f"{label}: {time.perf_counter()-self.start:.1f}s in this step after {startup_seconds():.1f}s service start-up ({parts})."


def startup_seconds():
    """Seconds from this backend process's creation to now minus its own work: the Python start-up
    and imports before the action ran (measured once at the first call)."""
    global _STARTUP
    if _STARTUP is None:
        try:
            import ctypes
            from ctypes import wintypes
            k=ctypes.WinDLL("kernel32");times=[wintypes.FILETIME() for _ in range(4)]
            k.GetProcessTimes(wintypes.HANDLE(-1),*[ctypes.byref(t) for t in times])
            created=((times[0].dwHighDateTime<<32)|times[0].dwLowDateTime)/1e7-11644473600
            _STARTUP=max(0.0,_ACTION_START-created)
        except Exception:
            _STARTUP=0.0
    return _STARTUP


_STARTUP=None


def diagnostic(text):
    """Timing and monitor lines: never let a diagnostics write change an action's outcome."""
    try:log(text)
    except Exception:pass


_ACTION_START=time.time()


def log(text):
    for line in str(text).splitlines():
        if sys.stdout is not None:print("LOG "+line,flush=True)
    DATA.mkdir(parents=True,exist_ok=True)
    with (DATA/"activity.log").open("a",encoding="utf-8") as f:f.write(time.strftime("%Y-%m-%d %H:%M:%S ")+str(text)+"\n")


def read(path,default=None):
    from ap_modding.workspace_lock import shared_text
    try:return json.loads(shared_text(path, "utf-8-sig"))
    except (OSError,ValueError):return default


def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+"."+uuid.uuid4().hex+".writing")
    try:  # alpha.6: a failed write (e.g. disk full) never leaves the staging file behind
        temp.write_text(json.dumps(value,indent=2,ensure_ascii=False),"utf-8")
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def core_has_patches(path):
    from ap_modding.workspace_lock import shared_text
    state = path/"data/state.json"
    try:
        value = json.loads(shared_text(state))
    except FileNotFoundError:
        return False
    except (OSError, ValueError) as error:
        raise RuntimeError(f"Cannot verify core resource ownership in {state}. Recover the core before continuing.") from error
    if not isinstance(value, dict) or not isinstance(value.get("files"), dict):
        raise RuntimeError(f"Invalid core resource ownership record in {state}. Recover the core before continuing.")
    return bool(value["files"])


def core_home():
    # alpha.4: the official installer's LUKMODS_HOME (custom core folder) wins, as in core/system/mod-folder.js
    local = (Path(os.environ["LUKMODS_HOME"]) if os.environ.get("LUKMODS_HOME") else
             Path(os.environ.get("LOCALAPPDATA", Path.home()/"AppData/Local"))/"luk-mods/azur-promilia-jp")
    private = ROOT/"Components/LukCore"
    required = ("core/config.json", "core/system/mod-folder.js", "core/game-files/build-game-files.js",
                "mods/localization/mod.json")
    for path in (local, private):
        if all((path/name).is_file() for name in required) and any(
            (path/"mods"/camera/"mod.json").is_file() for camera in ("camera", "camera-fade", "no-fade")  # 0.5: camera
        ):
            if path == local and core_has_patches(private):
                raise RuntimeError("The private LUK.GG core still records game patches. Close the official launcher and restore the private core's originals before switching cores. Keep both cores and their backups.")
            return path
        if path == local and core_has_patches(local):
            raise RuntimeError("The official LUK.GG core is incomplete and still owns game patches. Repair the official core to recover its saved originals.")
    raise RuntimeError("The official LUK.GG mods were not found or are incomplete (" + str(local) + "). Install them with the official "
                       "windows-install-azuprojp-mods.bat, start the official launcher once, then reopen Studio.")


def core(action="status",selection=None,check=False):
    home=core_home()
    request={"action":action,"modDir":str(home),"checkCurrent":check}
    if selection:
        request["gameDir"]=selection["gameDir"]
        mods={"localization":{"language":selection["language"]},"no-fade":{"enabled":selection["noFade"]}}
        # alpha.4: sent only once chosen in Studio; otherwise the launcher's saved values are kept.
        if isinstance(selection.get("enhancedAngles"),bool):mods["camera-angles"]={"enabled":selection["enhancedAngles"]}
        if isinstance(selection.get("renderDistance"),int):mods["mob-distance"]={"increase":selection["renderDistance"]}
        request["settings"]={"mods":mods}
    folder=DATA/"requests";folder.mkdir(parents=True,exist_ok=True)
    path=folder/(uuid.uuid4().hex+".core.json");write(path,request)
    node=ROOT/"Components/Node/node.exe"
    try:
        process=subprocess.Popen([str(node),str(ROOT/"app/core-bridge.js"),str(path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                 text=True,encoding="utf-8",creationflags=subprocess.CREATE_NO_WINDOW)
        # Node errors are short; communicate prevents pipe deadlocks when an error has a stack.
        out,err=process.communicate()
        result=None;failure=None
        for line in out.splitlines():
            if line.startswith("LOG "):log(line[4:])
            elif line.startswith("RESULT "):result=json.loads(line[7:])
            elif line.startswith("FAIL "):failure=line[5:]
        if failure or process.returncode or result is None:
            message = failure or err or "LUK.GG core returned no result"
            raise RuntimeError(message + " If a core component is missing or damaged, repair it using the official installer or Studio setup.")
        return result
    finally:path.unlink(missing_ok=True)


def settings():
    saved=read(DATA/"settings.json")
    if saved is None:
        current=core()
        previous=current["settings"]
        if not current.get("gameDir"):raise RuntimeError("Azur Promilia JP was not found. Start the official launcher once, then open LUK.GG again.")
        saved={"gameDir":current["gameDir"],"asset":[],"native":[],"nativeLoader":False,
               "language":previous.get("mods",{}).get("localization",{}).get("language","ja"),
               "noFade":bool((current.get("camera") or {}).get("enabled",False)),
               "closeOnStart":previous.get("closeLauncherAfterStart",False),"capture":False}
        write(DATA/"settings.json",saved)
    return saved


def process_alive(pid):
    import ctypes
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.OpenProcess.restype=ctypes.c_void_p
    k.OpenProcess.argtypes=(ctypes.c_ulong,ctypes.c_bool,ctypes.c_ulong)
    k.GetExitCodeProcess.argtypes=(ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong))
    k.CloseHandle.argtypes=(ctypes.c_void_p,)
    handle=k.OpenProcess(0x1000,False,int(pid))
    if not handle:return False
    try:
        code=ctypes.c_ulong()
        return bool(k.GetExitCodeProcess(handle,ctypes.byref(code))) and code.value==259
    finally:k.CloseHandle(handle)


def game_is_running():
    from ap_modding import installer
    return installer.game_running()


def session_status():
    """Small read-only update; no catalog scan, build or resource verification."""
    return {"session":session_state(),"gameRunning":game_is_running()}


def session_state():
    value=read(DATA/"session.json",{})
    value["active"]=value.get("phase") in ("starting","running","restoring","restore-pending")
    if value["active"]:
        pid=value.get("watcher_pid")
        lost=(pid and not process_alive(pid)) or (not pid and time.time()-value.get("time",0)>190)
        if lost:
            live=game_is_running()
            value.update(phase="orphaned-running" if live else "recovery-needed",active=live,
                         message="The previous watcher stopped. Close the game, then restore character changes.")
    return value


def install(selection=None):
    from ap_modding.installation import GameInstall
    value=selection or settings()
    os.environ["LUKGG_CORE_HOME"]=str(core_home())
    os.environ["AP_GAME_ROOT"]=value["gameDir"]
    os.chdir(EDITOR)
    return GameInstall.discover(value["gameDir"])


def require_idle():
    from ap_modding import installer
    installer.require_closed()
    active=session_state()
    if active.get("active"):raise RuntimeError("A LUK.GG game session is still active or awaiting restoration.")


SELECTION_KEYS=("asset","assetOff","charactersOff","donorUse","language","noFade","closeOnStart","enhancedAngles","renderDistance")


def request_selection(request):
    """The selection to save or prepare. ``asset`` is the effective selection (what Prepare builds);
    ``assetOff`` keeps the individual choices of characters switched off with their master switch
    (``charactersOff``), so switching a character back on restores them. The stored ``native`` list
    and the native/capture flags of earlier versions are kept as they are, never loaded."""
    current=settings();value={**current,**{k:v for k,v in request.items() if k in SELECTION_KEYS}}
    for key in ("asset","assetOff","charactersOff","native"):
        value.setdefault(key,[])
        if not isinstance(value.get(key),list) or not all(isinstance(n,str) for n in value[key]):raise ValueError("Invalid mod selection")
        value[key]=sorted(set(value[key]))
    if set(value["asset"])&set(value["assetOff"]):raise ValueError("A library entry cannot be both on and parked")
    uses=value.get("donorUse",{})
    if not isinstance(uses,dict) or not all(isinstance(k,str) and v in ("edited","original") for k,v in uses.items()):raise ValueError("Invalid donor appearance choice")
    value["donorUse"]=dict(sorted(uses.items()))
    for key in ("noFade","closeOnStart"):
        if not isinstance(value.get(key),bool):raise ValueError("Invalid launcher option")
    if value.get("enhancedAngles") is not None and not isinstance(value["enhancedAngles"],bool):raise ValueError("Invalid camera option")
    distance=value.get("renderDistance")
    if distance is not None and (isinstance(distance,bool) or not isinstance(distance,int) or not 0<=distance<=250 or distance%10):
        raise ValueError("Invalid render distance")
    if not isinstance(value.get("language"),str) or not re.fullmatch(r"[A-Za-z_-]{1,16}",value["language"]):raise ValueError("Invalid language")
    value["nativeLoader"]=False;value["capture"]=False
    return value


def artwork_files():
    """In-game portraits and outfit icons already in the runtime cache (alpha.3; no client access)."""
    try:
        from ap_modding import studio_artwork
        return studio_artwork.files(EDITOR/"workspace")
    except Exception:
        return {"characters":{},"appearances":{}}


def library_mods():
    from ap_modding import selection
    return {f.name:read(f/"mod.json",{}) for f in selection.list_mods(mods_dir())}


def name_remaps(names):
    """Where library entries that are gone went (Codex review): the 1.1 one-edit migration's
    remap and replacements recorded by completed removals. Only names not in `names` (the
    current library) are mapped; chains are followed to an existing entry."""
    out={}
    state=read(DATA/"edit-migration.json",{})
    if isinstance(state,dict):
        out.update({k:v for k,v in (state.get("remap") or {}).items() if isinstance(k,str) and isinstance(v,str)})
    removed=DATA/"removed"
    for record in sorted(removed.glob("*/record.json")) if removed.is_dir() else []:
        data=read(record,{})
        if isinstance(data,dict) and data.get("state")=="done" and data.get("replacement") and data.get("name"):
            out[data["name"]]=data["replacement"]
    resolved={}
    for old in out:
        if old in names:continue
        new,seen=out[old],{old}
        while new not in names and new in out and new not in seen:seen.add(new);new=out[new]
        if new in names:resolved[old]=new
    return resolved


def apply_remaps(value,names):
    """A selection written before a migration or replacement finished (a delayed autosave)
    follows the entries to their new names instead of losing them. Returns the remaps used."""
    remaps=name_remaps(names)
    used={}
    for key in ("asset","assetOff"):
        out=[]
        for n in value.get(key,[]):
            m=remaps.get(n,n)
            if m!=n:used[n]=m
            if m not in out:out.append(m)
        value[key]=sorted(out)
    if set(value["asset"])&set(value["assetOff"]):value["assetOff"]=[n for n in value["assetOff"] if n not in value["asset"]]
    uses=dict(value.get("donorUse") or {})
    for old,new in remaps.items():
        if old in uses:
            uses.setdefault(new,uses[old]);del uses[old];used.setdefault(old,new)
    value["donorUse"]=dict(sorted(uses.items()))
    return used


def save_selection(request):
    """Batch D: the current choices persist automatically (no profiles). Never prepares or changes
    game files; Start still needs a Prepare of exactly this selection.

    Correction: names are checked against the absolute library folder (the relative default made
    every name look removed). A name that is really gone is reported in ``dropped`` with a reason,
    and the library must exist, so a wrong folder can never empty the saved choices again."""
    value=request_selection(request)
    # Under the publication lock: a Blender save renames an export out of the library for a moment,
    # and a snapshot taken then would drop that edit from the saved choices (Codex review).
    with library_change():
        if not mods_dir().is_dir():raise RuntimeError("The character library folder is missing; your choices were not changed.")
        names=set(library_mods())
        remapped=apply_remaps(value,names)
        dropped=sorted(n for n in value["asset"]+value["assetOff"] if n not in names)
        value["asset"]=[n for n in value["asset"] if n in names];value["assetOff"]=[n for n in value["assetOff"] if n in names]
        write(DATA/"settings.json",value)
    if dropped:log("Removed from your choices because they are no longer in the library: "+", ".join(dropped))
    return {"saved":True,"asset":value["asset"],"assetOff":value["assetOff"],"charactersOff":value["charactersOff"],
            "donorUse":value["donorUse"],"dropped":dropped,"remapped":remapped}


RECOVERY_MESSAGE = "Studio game-resource recovery is outstanding. Close the game and use Restore before indexing or exporting references."


def require_recovered(game):
    from ap_modding import installer
    if installer.recovery_pending(game):
        raise RuntimeError(RECOVERY_MESSAGE)


def updates_for(current):
    """The cached update check, only while it describes this core folder and installed version."""
    cached=read(DATA/"core-updates.json",{}) or {}
    try:home=str(core_home())
    except Exception:return {}
    if cached.get("modDir")!=home or cached.get("installed")!=current.get("version"):return {}
    return cached


def game_settings(current,game):
    """alpha.4 Game settings panel: the shared core's current camera, render distance and Wiki
    values (upstream metadata) plus the official launcher integration Studio can use."""
    import official_core
    camera=current.get("camera") or {}
    out={"enhancedAngles":camera.get("angles"),"distance":current.get("distance"),"wiki":current.get("wiki"),
         "modules":current.get("modules") or [],"general":current.get("general") or {},
         "updates":updates_for(current),
         "coreVersion":current.get("version"),"gameFound":bool(game and game.root.is_dir())}
    try:out["coreKind"]="private (legacy fallback)" if core_home()==ROOT/"Components/LukCore" else "official"
    except Exception as error:out["coreKind"]="unavailable: "+str(error)
    try:out["launcher"]=official_core.integration(game.root if game else None,core_home())
    except Exception as error:out["launcher"]={"integrated":False,"sameCore":False,"problem":str(error)}
    try:out["wikiLog"]=official_core.wiki_log(core_home())
    except Exception:out["wikiLog"]=[]
    try:out["wikiInstalled"]=official_core.wiki_installed(core_home())
    except Exception:out["wikiInstalled"]=False
    return out


def bridge(request):
    """One request to core-bridge.js for the selected core (LOG lines go to the activity log)."""
    folder=DATA/"requests";folder.mkdir(parents=True,exist_ok=True)
    path=folder/(uuid.uuid4().hex+".core.json")
    try:
        write(path,{**request,"modDir":str(core_home())})
        process=subprocess.run([str(ROOT/"Components/Node/node.exe"),str(ROOT/"app/core-bridge.js"),str(path)],capture_output=True,
                               text=True,encoding="utf-8",timeout=180,creationflags=subprocess.CREATE_NO_WINDOW)
    finally:path.unlink(missing_ok=True)
    result=failure=None
    for line in process.stdout.splitlines():
        if line.startswith("LOG "):log(line[4:])
        elif line.startswith("RESULT "):result=json.loads(line[7:])
        elif line.startswith("FAIL "):failure=line[5:]
    if failure or result is None:
        detail=(process.stderr or "").strip().splitlines()[-1:] if process.stderr else []
        raise RuntimeError(failure or "The LUK.GG core returned no result."+(" "+detail[0][:300] if detail else ""))
    return result


def core_settings(request):
    """alpha.5: save shared LUK.GG module settings (validated against each module's mod.json by the
    bridge) and the official auto-update preference. Game files change only at the next Prepare
    (or the official launcher's next build), never here."""
    request=request or {}
    changes=request.get("changes") or []
    if not isinstance(changes,list) or len(changes)>64:raise ValueError("Invalid module settings")
    payload={"action":"save-settings","changes":changes}
    if "autoUpdate" in request:
        if not isinstance(request["autoUpdate"],bool):raise ValueError("Invalid auto-update preference")
        payload["autoUpdate"]=request["autoUpdate"]
    from ap_modding import installer
    # Codex review: under the foreground lease (no Start/Restore meanwhile), never with Studio's
    # changes or an orphaned recovery journal in the game, never while the official launcher runs.
    with foreground_access():
        require_idle()
        game=install(settings())
        if installer.recovery_pending(game):
            raise RuntimeError(RECOVERY_MESSAGE)
        result=bridge(payload)
        # The official launcher's Apply writes its whole settings snapshot back; if it started
        # during this save, say so (Studio cannot hold the launcher's own writes).
        raced=installer.launcher_running()
    note=" The official launcher was opened during the save: check the value there before you use its Apply." if raced else ""
    if changes:return {"message":"Saved to the shared LUK.GG settings. Prepare applies it to the game files."+note,"saved":result.get("saved")}
    return {"message":"Official mod auto-update "+("on" if result.get("autoUpdate") else "off")+" (used by the official launcher)."+note}


def core_prepared_current():
    """Cheap re-check after a shared-settings change: does the prepared build still match the core?"""
    prepared=read(DATA/"prepared.json") or {}
    if not prepared.get("core"):return {"preparedCoreCurrent":None}
    current=core()
    return {"preparedCoreCurrent":prepared.get("core")==current.get("fingerprint")}


def core_check_updates():
    """Read-only check against the signed official release; the result is cached for the panel."""
    result=bridge({"action":"check-updates"})
    write(DATA/"core-updates.json",result)
    if result.get("held"):return {"message":result["held"]}
    n=len(result.get("files") or [])
    if not n:return {"message":f"The LUK.GG mods are up to date (release {result.get('release')})."}
    core_files=any(str(f).startswith("core/") for f in result["files"])
    return {"message":f"{n} official update{'s' if n!=1 else ''} available (release {result.get('release')}). "
                      "Open the official launcher to install "+("them; it restarts to finish core updates." if core_files else "them.")}


def open_official_launcher():
    """The verified official launcher, opened as the normal user. Never while Studio owns game files."""
    import official_core
    from ap_modding import installer
    value=settings();game=install(value)
    with foreground_access():  # Codex review: no Start can publish a session meanwhile
        live=session_state()
        if live.get("active") or installer.recovery_pending(game):
            raise RuntimeError("Studio's changes are still in the game files. Close the game and wait for \"Character changes restored\" (or use Restore game files) before opening the official launcher.")
        if installer.launcher_running():
            return {"message":"The official launcher is already open."}
        official_core.open_launcher(game.root,core_home())
    return {"message":"Opening the official launcher. Close it before Prepare, Start or Restore in Studio."}


def wiki_setting(request):
    """Save the shared Wiki shortcut (it edits no game files) and update a running Wiki window."""
    import official_core
    hotkey=str((request or {}).get("hotkey",""))
    if hotkey not in official_core.WIKI_HOTKEYS:raise ValueError("Invalid Wiki shortcut")
    home=core_home()
    if hotkey!="none" and not official_core.wiki_installed(home):
        raise RuntimeError("The LUK.GG Wiki is not downloaded yet. Turn it on once in the official launcher's Mods window, then choose the shortcut here.")
    from ap_modding import installer
    if installer.launcher_running():
        # as for the other shared settings: the launcher's own Apply would write its snapshot back
        raise RuntimeError("Close the official launcher first: it saves its own copy of the LUK.GG settings. Or change the shortcut in its Mods window.")
    # alpha.6: the shared bridge request (request file removed in a finally block; FAIL or no
    # RESULT raises). alpha.5 failed here with UnboundLocalError: an alpha.4 edit had left the
    # request-folder assignment behind the raise above, so it never ran.
    bridge({"action":"save-wiki","hotkey":hotkey})
    label={"none":"None","CommandOrControl+Shift+F":"Ctrl+Shift+F"}.get(hotkey,hotkey)
    # Saved: updating a running Wiki window is best effort and never turns the save into a failure.
    try:
        if game_is_running():
            game=install(settings())
            official_core.wiki_window(game.root,home,"quit" if hotkey=="none" else "reload")
    except Exception as error:
        return {"message":f"Wiki shortcut saved ({label}). The running Wiki window could not be updated: {error}","hotkey":hotkey}
    return {"message":"In-game Wiki turned off." if hotkey=="none" else f"Wiki shortcut saved: {label}. It works while the game runs (windowed or borderless).","hotkey":hotkey}


def start_wiki(game):
    """After the game process appears: run the upstream Wiki window when a shortcut is chosen.
    Best effort: a missing integration is logged and never affects the session."""
    import official_core
    try:
        home=core_home();hotkey=((read(home/"data/settings.json",{}) or {}).get("mods",{}).get("wiki",{}) or {}).get("hotkey","none")
        if hotkey=="none" or hotkey not in official_core.WIKI_HOTKEYS:return
        official_core.wiki_window(game.root,home,"reload")
        log("Started the in-game Wiki window ("+{"CommandOrControl+Shift+F":"Ctrl+Shift+F"}.get(hotkey,hotkey)+").")
    except Exception as error:
        log("The in-game Wiki was not started: "+str(error))


def report_context():
    """alpha.4 diagnostics: what a developer needs to reproduce a report, read-only and bounded.
    Every part is best effort: a broken component is described, never fatal to the report."""
    ctx={}
    def part(name,fn):
        try:ctx[name]=fn()
        except Exception as error:ctx[name]={"unavailable":f"{type(error).__name__}: {error}"}
    release=read(ROOT/"app/release.json",{})
    ctx["studio"]={"version":release.get("version"),"build":release.get("build"),"source":ROOT.resolve().name if ROOT.exists() else None,
                   "editor":EDITOR.name,"lineage":release.get("lineage")}
    value=read(DATA/"settings.json",{}) or {}  # never initialised here: reports change nothing
    ctx["selection"]=value
    game=None
    try:game=install(value)
    except Exception:pass
    def game_part():
        from ap_modding import studio_recovery
        client,problems=studio_recovery.client_identity(game)
        return {"client":", ".join(f"{k} {v.get('version') if isinstance(v,dict) else v}" for k,v in sorted(client.items())) or None,
                "problems":problems,"running":game_is_running()}
    if game:part("game",game_part)
    def core_part():
        import official_core
        home=core_home();cfg=read(home/"core/config.json",{})
        info=official_core.integration(game.root if game else None,home)
        mods={}
        for m in sorted((home/"mods").glob("*/mod.json")):
            meta=read(m,{})
            if isinstance(meta,dict):mods[m.parent.name]=meta.get("version")
        shared=read(home/"data/settings.json",{}) or {}
        return {"version":cfg.get("version"),"kind":"private" if home==ROOT/"Components/LukCore" else "official","mods":mods,
                "integration":"ok" if info["integrated"] and info["sameCore"] else (info["problem"] or "missing"),
                "launcherVersion":info.get("launcherVersion"),
                # only the settings Studio shows; never the whole shared settings file
                "settings":{k:(shared.get("mods") or {}).get(k) for k in ("localization","camera","mob-distance","wiki")}}
    part("core",core_part)
    def recovery_part():
        from ap_modding import installer,studio_core_guard
        broken=studio_core_guard.problems(game)
        guard=studio_core_guard.read_guard(game)
        return {"journal":installer.recovery_pending(game),"coreOriginals":"damaged: "+", ".join(broken) if broken else "verified",
                "guard":(f"active since {guard.get('created')} ({len(guard.get('files',[]))} files)" if guard else "none")}
    if game:part("recovery",recovery_part)
    def prepared_part():
        value=read(DATA/"prepared.json") or {}
        return {"built":value.get("built"),"core":(value.get("core") or "")[:16],"stage":Path(str(value.get("stage") or "")).name[:16],
                "selection":value.get("selection")}
    part("prepared",prepared_part)
    def edits_part():
        out={}
        for name,mod in library_mods().items():
            if not isinstance(mod,dict):continue
            swap=(mod.get("outfit_swaps") or [{}])[0]
            entry={"kind":mod.get("kind"),"parts":len(mod.get("parts") or [])}
            if swap:entry.update({k:swap.get(k) for k in ("id","source_skin","target_skin","target_id","mode") if swap.get(k) is not None})
            out[name]=entry
        return out
    part("edits",edits_part)
    part("session",lambda:{k:v for k,v in session_state().items() if k in ("phase","active","error","message","time")})
    return ctx


def report_logs():
    home=None
    try:home=core_home()
    except Exception:pass
    logs={"activity.log":DATA/"activity.log","reference-preparation.log":DATA/"reference-preparation.log",
          "edit-preview.log":DATA/"edit-preview.log"}
    if home:logs["lukgg-core.log"]=home/"log.txt"
    return logs


def diagnostics_action(action,request):
    import diagnostics
    if action=="diagnostics-summary":
        ctx=report_context()
        return {"markdown":diagnostics.markdown(diagnostics.report_fields(request or {}),ctx,diagnostics.failures(DATA)),
                "categories":list(diagnostics.CATEGORIES)}
    if action=="diagnostics-redact":
        return {"text":diagnostics.redact_text((request or {}).get("text"))}
    if action=="diagnostics-failures":
        return {"failures":diagnostics.failures(DATA,5)}
    if action=="diagnostics-export":
        result=diagnostics.export(DATA,request or {},report_context(),report_logs())
        return {**result,"message":"Diagnostic report saved. Review it before sharing: "+result["path"]}
    raise ValueError("Unknown diagnostics request")


def core_original_issue(game,pending):
    """alpha.4: a damaged official LUK.GG original blocks catalog reads, Prepare and Start (never the
    saved selection). A guard left by an ended session is released first."""
    if game is None:return None
    from ap_modding import studio_core_guard
    try:
        if not pending:studio_core_guard.settle(game,log)
        broken=studio_core_guard.problems(game)
        open_issues=[] if pending else studio_core_guard.unresolved(game)
    except Exception as error:
        return {"kind":"core-original","files":[],"message":str(error)}
    if open_issues and not broken:
        return {"kind":"core-guard","files":[],"message":"Recovery needed: Studio could not confirm the official LUK.GG backups after the last session ("+
                "; ".join(open_issues)+"). Your characters and choices are kept. "+studio_core_guard.REPAIR}
    if not broken:return None
    return {"kind":"core-original","files":broken,
            "message":"Recovery needed: the official LUK.GG saved original of "+", ".join(broken)+" is missing or damaged. "
                      "Your characters and choices are kept. "+studio_core_guard.REPAIR}


def restore_game(game):
    """Restore (or retire) Studio's session files, then unlock and re-verify the official core's
    backups (alpha.4). A guard problem is logged and kept; it never fails a completed restore.
    Kept outside ap_modding so the guard never joins the builder identity."""
    from ap_modding import studio_recovery,studio_core_guard
    outcome=studio_recovery.restore_or_retire(game,log)
    try:studio_core_guard.release(game,log)
    except Exception as error:log("Official LUK.GG backup check after restore stopped: "+str(error))
    return outcome


def require_core_originals(game):
    issue=core_original_issue(game,False)
    if issue:raise RuntimeError(issue["message"])


def recovery_state(pending,core_issue,live):
    if live.get("active"):return None
    if pending:return {"kind":"studio-journal","message":RECOVERY_MESSAGE,"files":[]}
    return core_issue


def status():
    started=time.perf_counter()
    try:return _status()
    finally:
        elapsed=time.perf_counter()-started
        if elapsed>=2:diagnostic(f"Library refresh: {elapsed:.1f}s after {startup_seconds():.1f}s service start-up.")


def _status():
    from ap_modding import installer,launcher_api,selection
    from ap_modding.studio_outfits import discover,resolve_choice,wardrobe_entries
    value=settings();game=install(value);current=core()
    from ap_modding import studio_previews
    workspace = EDITOR/'workspace'
    catalog = workspace/'catalog.sqlite'
    gallery = studio_previews.manifest(workspace)
    pending = installer.recovery_pending(game)
    core_issue = core_original_issue(game, pending)
    reference_rows = []
    wardrobe = {'options':[],'appearances':[],'unavailable':[]}
    if pending or core_issue:
        # Recovery or a broken official original: show the last verified roster read-only and keep
        # the saved selection; never present this as an empty library (alpha.4).
        from ap_modding.studio_roster import localized
        root = os.path.normcase(str(game.root.resolve()))
        saved = read(workspace/'launcher/roster.json', {})
        identity = saved.get('identity', {})
        game_identity = identity.get('game')
        cached_root = identity.get('root') or (game_identity.get('root') if isinstance(game_identity, dict) else None)
        characters = []
        if cached_root == root:
            registry = localized(saved)
            characters = launcher_api.character_entries(registry['models'])['characters']
            cached_outfits = read(workspace/'launcher/outfits.json', {})
            if cached_outfits.get('baseline') == {'wardrobe_schema':6,'roster':identity}:
                wardrobe = wardrobe_entries(registry, set(cached_outfits['variants']), cached_outfits['invalid'])
        if gallery.get('identity', {}).get('game', {}).get('root') == root:
            reference_rows = studio_previews.image_entries(gallery.get('entries', {}), workspace, verify=True, skip_unsafe=True)
    else:
        characters = launcher_api.characters(game)['characters'] if catalog.exists() else []
        if characters and gallery:
            source = studio_previews.identity(game)
            entries = studio_previews.cached_entries(game, source, characters, workspace)
            reference_rows = studio_previews.image_entries(entries, workspace)
    references={r['variant']:r for r in reference_rows}
    migration=edit_states(game,characters)
    value=settings()  # the migration may have remapped duplicate names in the selection
    import selection_model
    library=library_mods()
    value=selection_model.normalize(library,value)  # donorUse defaults for older selections (saved on the next save)
    for c in characters:
        file=Path(c["file"])
        if not file.is_absolute():file=EDITOR/file
        reference=references.get(c.get('variant'),{})
        c["preview"]=reference.get('front','');c['previewBack']=reference.get('back','')
        art=next(iter((EDITOR/"workspace/launcher/backgrounds").glob(c["id"]+"_*.jpg")),None)
        c["art"]=str(art) if art else ""
    assets=[]
    for folder in selection.list_mods(mods_dir()):
        m=read(folder/"mod.json",{})
        kind="outfit" if m.get("kind")in("outfit-swap","character-swap") else "asset"
        label=folder.name+("  ·  complete outfit replacement" if kind=="outfit" else "  ·  character asset edit")
        swap=(m.get("outfit_swaps") or [{}])[0]
        display=(swap.get("name",folder.name)+" · Outfit "+swap.get("source_skin","")[-3:]+" → "+swap.get("target_skin","")[-3:]) if kind=="outfit" else folder.name.replace("_"," ")
        cloth=[p for p in m.get("parts",[]) if "_cloth_" in p]
        # 1.5: also the normalised outfit skin, so _lod0/_extra/_extramobile paths of one outfit match
        from ap_modding.studio_slots import skin_of
        assets.append({"name":folder.name,"displayName":display,"label":label,"kind":kind,
                       # Codex review: a replacement's owner is in its own manifest (the UI needs it to
                       # keep a parked choice parked even when the roster is not available yet)
                       "owner":str(swap.get("id","")) if kind=="outfit" else "",
                       "targets":cloth+sorted({"outfit-skin:"+s for p in cloth if (s:=skin_of(p))})})
    if catalog.exists() and not pending and not core_issue:
        wardrobe = discover(game)
    # Correction: the Batch D Replace dialog reads each original appearance's compatible donors from
    # the character rows; only the wardrobe rows carried them, so other characters never appeared.
    targets={a['variant']:a.get('replacement_targets',[]) for a in wardrobe['appearances']}
    for c in characters:c['replacement_targets']=targets.get(c.get('variant'),[])
    outfits=wardrobe['options']
    from ap_modding import studio_slots
    mods={}
    for item in assets:
        folder=EDITOR/'workspace/mods'/item['name'];mod=read(folder/'mod.json',{});mods[item['name']]=mod
        if item['kind']=='outfit':
            swap=(mod.get('outfit_swaps')or[{}])[0]
            matched=resolve_choice(wardrobe,swap)
            if matched:
                title=matched['name']+(' → '+matched['target_character']if matched.get('mode')=='character'else'')
                source=next((a for a in wardrobe['appearances'] if a['id']==matched['id'] and a['prefab']==matched['source_prefab']),None)
                role={'gameplay':' (gameplay)','dorm':' (pajamas)','donor':' (model variant)'}.get(studio_slots.role(source['kind']),'')if source and source.get('kind')else''
                item['displayName']=title+' · '+matched['source_name']+role+' → '+matched['target_name']
                item['replacement']=matched
                reference=references.get(matched.get('target_variant'),{})
                item['preview']=reference.get('front','')
            # 1.5: one replacement per outfit slot (not per character); the slot's own outfit part
            # also excludes an edit of the original outfit it replaces.
            item['targets'].append('outfit-slot:'+studio_slots.slot_key(swap.get('id',''),swap.get('source_prefab','')))
        else:
            owner=next((c for c in characters if any(c['skin']in p for p in mod.get('parts',[]))),None)
            if owner:
                item['displayName']=owner['name']+' · '+owner['outfit_name']+' · '+item['name'].replace('_',' ')
                item['preview']=owner.get('preview','');item['previewVariant']=owner.get('variant','')
    languages=next((m["options"] for m in current["mods"] if m["id"]=="localization"),[])
    live=session_state();running=game_is_running()
    prepared=read(DATA/"prepared.json")
    return {"selection":value,"characters":characters,"outfits":outfits,"assetMods":assets,
            'references':{'completed':len(reference_rows),'total':max(len(characters),len(reference_rows)),'entries':reference_rows,'catalogReady':bool(characters)},
            'preparedSelection':prepared.get('selection') if prepared else None,
            # alpha.5: the shared LUK.GG settings still match what Prepare built (False: Prepare again)
            'preparedCoreCurrent':(prepared.get('core')==current.get('fingerprint')) if prepared and current.get('fingerprint') else None,
            'editMigration':migration,'editRemap':migration.get('remap',{}),
            'outfitAppearances':wardrobe['appearances'],
            'artwork':artwork_files(),
            'donorModel':{'dependencies':selection_model.dependencies(library,value),'donorEdits':selection_model.donor_edits(library,value),
                          'conflicts':selection_model.conflicts(library,value),'ambiguous':selection_model.ambiguous(library,value)},
            'outfitSlots':studio_slots.configurations(wardrobe['appearances'],mods,value.get('asset',[])),
            'catalogNote':f"{len({r['id']for r in characters})} characters and {len(characters)} complete appearances. {len(wardrobe['unavailable'])} incomplete model references are excluded. Names use local English translations when available, with original Japanese text or descriptive labels for other outfits. Body-morph support depends on the rig; other complete models have a preview.",
            "languages":languages,"session":live,"gameRunning":running,"recovery":recovery_state(pending,core_issue,live),
            "gameSettings":game_settings(current,game),
            "message":("Session: "+live.get("phase","") if live.get("active") else RECOVERY_MESSAGE if pending else core_issue["message"] if core_issue else "The game is running. Close it before preparing changes." if running else "Choose a character, or open Play.")}


def edit_states(game,characters):
    """Mark each outfit's saved edit (one per outfit) and run the 1.1 migration if needed."""
    from ap_modding import selection,studio_edits
    if not characters:return {}
    skins=studio_edits.skin_map(characters)
    try:state=migration_ready(game,skins=skins)
    except Exception as error:
        log("Saved-edit migration stopped without changing more data: "+str(error))
        state={'error':str(error),'pending':[]}
    edits=EDITOR/'workspace/edits';groups=studio_edits.inventory(edits,mods_dir(),skins)
    pending={p['identity']:p for p in state.get('pending',[])}
    for c in characters:
        identity=studio_edits.key(c['id'],c['skin']);names=groups.get(identity,[])
        c['savedEdit']=names[0] if len(names)==1 else ''
        if identity in pending:c['editState']='choose'
        elif len(names)==1:c['editState']='saved' if studio_edits.blend_for(edits,names[0],read(mods_dir()/names[0]/'mod.json',{})) else 'imported'
        else:c['editState']=''
        if identity in pending:pending[identity]['label']=c['name']+' · '+c.get('outfit_name','Outfit '+c['skin'][-3:])
    return state


def signature(value,donor_edits=()):
    """What a Prepare built. ``donorEdits`` (edits built only for replacements) is present only when
    there are any, so a selection without donor dependencies keeps the 1.5 signature."""
    result={k:value[k] for k in ("gameDir","asset","native","language","noFade","nativeLoader","capture")}
    if donor_edits:result["donorEdits"]=sorted(donor_edits)
    for key in ("enhancedAngles","renderDistance"):  # alpha.4, present only once chosen in Studio
        if value.get(key) is not None:result[key]=value[key]
    return result


def build_plan(value):
    """(names Prepare builds, donor-only edits) for a selection; refuses explained conflicts."""
    import selection_model
    library=library_mods();problems=selection_model.conflicts(library,value)
    if problems:raise ValueError(" ".join(problems))
    return selection_model.build_list(library,value),selection_model.donor_edits(library,value)


def check_slot_conflicts(game,enabled):
    """1.5: refuse an ambiguous outfit selection before anything is built (two replacements of
    one slot, an edit hidden by its slot's replacement, chained or swapped replacements)."""
    from ap_modding import selection,studio_slots
    from ap_modding.studio_outfits import discover
    mods={f.name:read(f/"mod.json",{}) for f in selection.list_mods(mods_dir()) if f.name in set(enabled)}
    if not any(m.get("kind") in studio_slots.SWAP_KINDS for m in mods.values()):return
    report=studio_slots.configurations(discover(game)["appearances"],mods,enabled)
    if report["conflicts"]:raise ValueError(" ".join(report["conflicts"]))


def prepare(request):
    from ap_modding import installer,launcher_api,studio_cache,selection
    require_idle()
    settle_edits()
    timer=PhaseTimer()
    value=request_selection(request or {})
    apply_remaps(value,set(library_mods()))
    build,donors=build_plan(value)  # explained conflicts are refused before anything changes
    game=install(value)
    if installer.read_index(game):
        from ap_modding import studio_recovery
        restore_game(game)
    require_recovered(game)
    require_core_originals(game)
    timer.mark("selection and recovery check")
    log("Checking English and camera settings with the LUK.GG core ...")
    baseline=core("apply",value,check=True)
    timer.mark("English/camera core")
    if donors:log("Also building the saved donor edit"+("s " if len(donors)>1 else " ")+", ".join(donors)+" for the replacements that use it.")
    if build:
        launcher_api.ensure_catalog(game,log)
        timer.mark("catalog")
        check_slot_conflicts(game,build)
        from build_monitor import BuildMonitor
        started=time.perf_counter()
        # Blender saves wait (and report it) while the selected edits are read and built.
        with library_change(),BuildMonitor() as monitor:
            require_no_save()
            locked_build,locked_donors=build_plan(value)  # a save may have published meanwhile (Codex review)
            if (locked_build,locked_donors)!=(build,donors):
                build,donors=locked_build,locked_donors
                check_slot_conflicts(game,build)
            stage,info=studio_cache.ensure_build(game,{"mods":build},log)
        if time.perf_counter()-started>10:diagnostic(monitor.summary())  # field attribution; cached Prepares stay quiet
        timer.mark("edits and stage" if not info.get("cached") else "verify cached build")
    else:stage=None;info={"cached":True,"files":0}
    write(DATA/"settings.json",value)
    write(DATA/"prepared.json",{"selection":signature(value,donors),"core":baseline["fingerprint"],"stage":str(stage) if stage else None,"built":time.time()})
    message="Selection prepared. Start will use these completed files without rebuilding meshes."
    timer.mark("save selection")
    diagnostic(timer.line("Prepare timing"))
    return {"message":message,"build":info}


def verify_prepared(value):
    from ap_modding import installer,studio_cache
    game=install(value);require_recovered(game);prepared=read(DATA/"prepared.json",{})
    build,donors=build_plan(value)
    if prepared.get("selection")!=signature(value,donors):raise RuntimeError("This selection is not prepared. Click Prepare selected mods first. Start does not run builds.")
    baseline=core("status",value,check=True)
    if not baseline["current"] or baseline["fingerprint"]!=prepared.get("core"):raise RuntimeError("English/camera settings or game resources changed. Prepare the selection again before Start.")
    if build:
        stage,_=studio_cache.ensure_build(game,{"mods":build},log,cached_only=True)
        if str(stage)!=prepared.get("stage"):raise RuntimeError("Asset build changed. Prepare selected mods first.")
    return game,prepared


def start(request):
    require_idle();settle_edits();value=request_selection(request)
    with library_change():  # no save can publish while it is checked
        require_no_save()
        apply_remaps(value,set(library_mods()))
        game,prepared=verify_prepared(value)
    require_core_originals(game)
    write(DATA/"settings.json",value)
    job=DATA/"sessions"/uuid.uuid4().hex;job.mkdir(parents=True)
    request_file=job/"session-job.json"
    write(request_file,{"selection":value,"prepared":prepared,"folder":str(job)})
    write(DATA/"session.json",{"phase":"starting","job":str(job),"time":time.time()})
    python=EDITOR/"python/pythonw.exe"
    try:
        child=subprocess.Popen([str(python),"-X","utf8",str(ROOT/"app/service.py"),"session",str(request_file)],cwd=ROOT,
                         creationflags=subprocess.DETACHED_PROCESS|subprocess.CREATE_NEW_PROCESS_GROUP,close_fds=True)
        pending=read(DATA/"session.json",{})
        if pending.get("phase")=="starting" and pending.get("job")==str(job):write(DATA/"session.json",{**pending,"watcher_pid":child.pid})
    except Exception as error:
        write(DATA/"session.json",{"phase":"failed","error":str(error),"time":time.time()})
        raise
    for _ in range(300):
        result=read(DATA/"session.json",{})
        if result.get("phase")=="running":return {"message":"Game process started. A separate session watcher restores asset changes after it exits; closing LUK.GG does not close the game."}
        if result.get("phase") in ("failed","restore-pending"):raise RuntimeError(result.get("error","Launch failed"))
        if child.poll() is not None and read(DATA/"session.json",{}).get("phase")=="starting":
            raise RuntimeError("The session watcher stopped before the game started. See About › Activity for details.")
        time.sleep(1)
    raise RuntimeError("The game launch has not completed. Check the Windows permission prompt and About. No character build was started.")


LAUNCH_CONFIRM=120  # seconds for the game process to appear after Windows accepts the launch
SHARING_RETRIES=24  # restore attempts (5 s apart) while game files are still held after exit


def watch_session(request):
    from ap_modding import installer
    value=request["selection"];job=Path(request["folder"]);applied=False;restoring=False;game=None
    def phase(name,**extra):write(DATA/"session.json",{"phase":name,"job":str(job),"time":time.time(),**extra})
    try:
        phase("starting",watcher_pid=os.getpid())
        import game_launch
        if value.get("nativeLoader") or value.get("capture"):
            raise RuntimeError("This selection was prepared for native loading, which LUK.GG no longer provides. Prepare it again.")
        game=install(value)
        stage=request["prepared"].get("stage")
        if stage:
            log("Applying the already built asset files; no mesh build is performed.")
            from ap_modding import studio_core_guard
            # alpha.4: lock the official core's verified originals while Studio's files are live, so
            # an official launcher started meanwhile cannot save Studio's manifest as an original.
            studio_core_guard.protect(game,log,plan=read(Path(stage)/"plan.json",{}))
            try:installer.install_mod(game,Path(stage),replace=False)
            except Exception:
                if not installer.recovery_pending(game):
                    try:studio_core_guard.release(game,log)
                    except Exception as guard_error:log("Official LUK.GG backup check stopped: "+str(guard_error))
                raise
            applied=True
        # 1.3: a standard Windows launch with the official launcher's parameters; no NativeHost, no injection.
        config=read(game.root/"game-launcher-config.json",{})
        args=game_launch.launch_arguments(config.get("params",[]))
        pid=game_launch.launch(game.root/game_launch.GAME_EXE,args,game.root)  # None: accepted, PID unknown
        write(job/"launch-result.json",{"phase":"accepted","pid":pid,"native":False,"args":args})
        # Windows accepted the launch; report "running" (and let Studio close) only once the game process is seen.
        for _ in range(LAUNCH_CONFIRM):
            if installer.game_running():break
            time.sleep(1)
        else:
            raise RuntimeError("Windows accepted the launch, but the game process did not appear within two minutes.")
        write(job/"launch-result.json",{"phase":"running","pid":pid,"native":False,"args":args})
        phase("running",game_pid=pid,native=False,watcher_pid=os.getpid())
        start_wiki(game)
        gone=0
        while gone<5:
            time.sleep(2)
            gone=0 if installer.game_running() else gone+1
        phase("restoring",watcher_pid=os.getpid())
        finished="Character changes restored; LUK.GG English/camera settings preserved."
        if applied:
            restoring = True
            from ap_modding import studio_recovery
            sharing_attempts=0
            while True:
                try:
                    with foreground_access():
                        outcome=restore_game(game)
                    if outcome["retired"]:
                        finished="The game client updated during the session. Studio changes are no longer present and the superseded recovery journal was archived. Prepare again for the updated client."
                    break
                except (RuntimeError, TimeoutError, PermissionError) as error:
                    phase("restore-pending",error=str(error),watcher_pid=os.getpid())
                    sharing=isinstance(error,PermissionError) or getattr(error,"winerror",None) in (32,33)
                    if sharing:
                        sharing_attempts+=1
                        if sharing_attempts>SHARING_RETRIES:raise  # the journal is kept for Restore
                    elif not isinstance(error, TimeoutError) and not installer.launcher_running():raise
                    time.sleep(5)
        phase("finished",message=finished)
    except Exception as error:
        if game is None:
            phase("failed",error=str(error));log("Launch/session error: "+str(error));record_failure("session",request,error);return
        if applied and not restoring and not installer.game_running():
            # Unblock Start so its foreground lease is released before the watcher restores.
            phase("restore-pending",error=str(error),watcher_pid=os.getpid())
            try:
                with foreground_access():
                    installer.restore_mod(game)
                    from ap_modding import studio_core_guard
                    studio_core_guard.settle(game,log)
            except Exception as restore_error:
                log("Recovery retained: "+str(restore_error))
        phase("failed",error=str(error),recovery_backup=str(installer.backup_dir(game)))
        log("Launch/session error: "+str(error))
        record_failure("session",request,error)


def create_outfit(game,request):
    from ap_modding import selection
    from ap_modding.studio_outfits import discover,resolve_choice,make_mod
    from library_items import Library
    library=Library(ROOT,EDITOR);old=request.get('replace_name')
    if old:
        mod=read(library.item('asset',old)/'mod.json',{})
        swap=(mod.get('outfit_swaps')or[{}])[0]
        matched=resolve_choice(discover(game),swap)
        if not matched or matched['id']!=request['id']or matched['source_variant']!=request.get('source_variant'):
            raise ValueError('The existing replacement belongs to a different character or outfit slot')
    result=make_mod(game,request['id'],request['skin'],mods_dir(),request.get('source_variant',''),request.get('variant',''),request.get('target_id',''))
    if old and old!=result['name']:
        library.remove('asset',old,replacement=result['name'],enable=True)
    look=request.get('donorUse')
    if look in ('edited','original'):  # Codex review: saved with the replacement, not only by the next autosave
        with library_change():
            current=read(DATA/"settings.json",None)
            if isinstance(current,dict):
                uses=dict(current.get("donorUse") or {})
                if old and old!=result['name']:uses.pop(old,None)
                uses[result['name']]=look
                write(DATA/"settings.json",{**current,"donorUse":dict(sorted(uses.items()))})
    return {**result,'enableName':result['name']if old else'',
            'message':'Replacement outfit updated. Prepare your changes before the next launch.'if old else'Complete appearance replacement added. Enable it in Play and prepare your mods.'}


def edit_skins(game):
    from ap_modding import launcher_api,studio_edits
    return studio_edits.skin_map(launcher_api.characters(game)['characters'])


def migration_ready(game,choices=None,skins=None):
    """Run the 1.1 one-edit-per-outfit migration (idempotent). Outfits that still need the
    user's choice stay as they are and cannot be edited until chosen."""
    from edit_migration import Migration
    return Migration(ROOT,EDITOR).run(skins if skins is not None else edit_skins(game),choices,log)


def saved_edit(game,cid,skin):
    from ap_modding import selection,studio_edits
    names=studio_edits.inventory(EDITOR/'workspace/edits',mods_dir(),edit_skins(game)).get(studio_edits.key(cid,skin),[])
    if len(names)>1:raise ValueError("This outfit still has more than one saved edit. Choose which one to keep first.")
    return names[0] if names else None


SAVE_WAIT=300  # seconds Prepare/Start/sync wait for a Blender save that is being written or published


def settle_edits(timeout=None):
    """Wait until no Blender save is in flight, then finish interrupted publications. Prepare and
    Start call this first, so they never read an edit that is about to be replaced. No lock is held
    while waiting; a save in progress keeps its own reservation and takes the publication lock."""
    from ap_modding import studio_edits
    with library_change():pass  # completes publications whose editor died (orphaned journals)
    pending=studio_edits.wait_for_saves(EDITOR/'workspace/edits',SAVE_WAIT if timeout is None else timeout)
    if pending:
        raise RuntimeError("A character edit is still being saved in Blender ("+", ".join(pending)+"). "
                           "Wait until Blender reports the save, then try again.")
    with library_change():pass


def require_no_save():
    """Inside library_change(): a save that registered after settle_edits() makes this snapshot stale.
    (A save that starts later cannot publish until the lock is released, and Blender reports that.)"""
    from ap_modding import studio_edits
    pending=studio_edits.pending_saves(EDITOR/'workspace/edits')
    if pending:
        raise RuntimeError("A character edit started saving in Blender ("+", ".join(pending)+"). "
                           "Wait until Blender reports the save, then try again.")


def edit_sync(request):
    """Called by the UI when a Blender save starts or ends: returns once the latest saved edits are
    published (or the save failed), with any working copies kept after a failed save."""
    from ap_modding import studio_edits
    settle_edits()
    since=float(request.get("since") or 0)
    kept=studio_edits.kept_since(EDITOR/'workspace/edits',since)
    cursor=max([since]+[k["time"] for k in kept])
    if kept:
        return {"kept":kept,"cursor":cursor,"message":"A character edit could not be saved. Your Blender work was kept at "+kept[-1]["file"]+
                " — "+kept[-1]["reason"].strip()}
    return {"kept":[],"cursor":cursor,"message":"Character changes loaded."}


@contextlib.contextmanager
def library_change(timeout=60):
    """Library writes and build-input reads: wait for any Blender save, then finish interrupted
    saves and removals before going on."""
    from ap_modding import selection,studio_edits
    from library_items import Library
    edits=EDITOR/'workspace/edits'
    try:
        with studio_edits.publishing(edits,timeout=timeout):
            studio_edits.finish_pending(edits,mods_dir())
            Library(ROOT,EDITOR).recover()
            yield
    except TimeoutError as error:
        raise RuntimeError("A character edit is being saved in Blender. Try again when the save has finished.") from error


def edit_previews(action,request):
    """0.1.0-alpha.3: previews of saved edits (separate cache; never touches builds or projects).
    edit-previews {names?, first?}: queue what is missing or out of date and start the worker."""
    from ap_modding import studio_edit_previews as previews
    workspace=EDITOR/"workspace"
    if action=="edit-preview-worker":
        game=install()
        def materials(parts,out):
            """The outfit's original reference materials, read like the reference renders are:
            only while the game, launcher and Studio's foreground work are idle and no recovery is
            outstanding (reference_access)."""
            from ap_modding.assets import AssetLoader
            from ap_modding.preview_materials import PreviewExporter
            from ap_modding.selection import DEFAULT_CATALOG
            from ap_modding import installer
            busy=session_state()["active"] or installer.game_running()
            if busy:previews.note_waiting(workspace,"Waits until the game is closed")
            def recovery():previews.note_waiting(workspace,"Waits for Restore game files")
            try:
                with reference_access(game,recovery):
                    previews.note_waiting(workspace,"")
                    loader=AssetLoader(game,DEFAULT_CATALOG)
                    try:PreviewExporter(loader).export(parts,out)
                    finally:loader.catalog.db.close()
            finally:previews.note_waiting(workspace,"")
        return previews.worker(workspace,log,materials)
    if action=="edit-previews":
        names=request.get("names");first=request.get("first")
        if names is not None and (not isinstance(names,list) or not all(isinstance(n,str) for n in names)):raise ValueError("Invalid preview request")
        order=previews.request(workspace,names,first if isinstance(first,str) else None)
        # liveness is the worker lock (Codex review); a worker re-checks the queue after releasing it
        if order and not previews.worker_running(workspace):
            out=DATA/"edit-preview.log";out.parent.mkdir(parents=True,exist_ok=True)
            with out.open("a",encoding="utf-8") as stream:
                subprocess.Popen([str(EDITOR/"python/python.exe"),"-X","utf8",str(ROOT/"app/service.py"),"edit-preview-worker"],
                                 stdout=stream,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,cwd=ROOT,
                                 creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    return previews.snapshot(workspace)


@contextlib.contextmanager
def foreground_access():
    from ap_modding.workspace_lock import locked
    launcher = EDITOR/'workspace/launcher'
    with locked(launcher/'foreground.lock'), locked(launcher/'reference-resource.lock'):
        yield


def reference_checkpoint():
    from ap_modding.workspace_lock import locked
    from ap_modding.studio_previews import ReferenceDeferred
    with locked(EDITOR/'workspace/launcher/foreground.lock', wait=False) as free:
        if not free:
            raise ReferenceDeferred


@contextlib.contextmanager
def reference_access(game, on_recovery=lambda: None):
    from ap_modding import installer
    from ap_modding.workspace_lock import locked
    launcher = EDITOR/'workspace/launcher'
    warned = False
    while True:
        with locked(launcher/'reference-resource.lock', wait=False) as resource:
            if resource:
                with locked(launcher/'foreground.lock', wait=False) as free:
                    idle = (free and not session_state()['active'] and not installer.game_running()
                            and not installer.launcher_running())
                if idle:
                    if not installer.recovery_pending(game):
                        yield
                        return
                    if not warned:
                        on_recovery()
                        warned = True
        time.sleep(1)


def reference_worker():
    import preview_jobs
    from ap_modding import studio_previews
    from ap_modding.workspace_lock import locked as workspace_lock
    workspace = EDITOR/'workspace'
    path = workspace/'launcher/preview-job.json'
    with workspace_lock(workspace/'launcher/preview-start.lock'):
        pass
    with preview_jobs.worker_lock(workspace) as locked:
        if not locked:
            return {'message':'A reference worker is already running'}
        write(path,{'pid':os.getpid(),'phase':'starting','message':'Waiting for game files','updated':time.time()})
        try:
            game = install()
            def recovery():
                current = read(path,{})
                write(path,{**current,'phase':'waiting-recovery','message':RECOVERY_MESSAGE,'updated':time.time()})
            return studio_previews.prepare_all(game,log,workspace,
                                               resource_access=lambda: reference_access(game,recovery),
                                               checkpoint=reference_checkpoint)
        except Exception as error:
            current=read(path,{})
            write(path,{**current,'pid':os.getpid(),'phase':'failed','message':str(error),'updated':time.time()})
            raise


def execute(action,request):
    if action in ('prepare','refresh','edit','outfit-create'):
        # The user waits for these; ask Windows not to treat the windowless backend as background work.
        from ap_modding import process_qos
        process_qos.prefer_full_speed()
    if action in ('prepare','start','restore','refresh','edit','status','outfit-create',
                  'library-remove','edit-reset','edit-migration-choose','edit-sync','selection-save'):
        with foreground_access():
            return execute_action(action, request)
    return execute_action(action, request)


def execute_action(action,request):
    if action=="session-status":return session_status()
    if action.startswith("diagnostics-"):return diagnostics_action(action,request)
    if action=="edit-sync":return edit_sync(request)
    if action in ('edit-previews','edit-preview-status','edit-preview-worker'):
        return edit_previews(action,request)
    if action in ('preview-start','preview-status','preview-worker'):
        import preview_jobs
        if action=='preview-worker':return reference_worker()
        return preview_jobs.start(ROOT,EDITOR,process_alive) if action=='preview-start' else preview_jobs.snapshot(EDITOR,process_alive)
    if action=='library-remove':
        from library_items import Library
        library=Library(ROOT,EDITOR)
        if not request.get('confirmed'):
            with library_change():pass
            if request.get('kind','asset')!='asset':raise ValueError('Only character edits and outfit replacements can be removed')
            item=library.item('asset',request['name'])
            if not item.is_dir():raise FileNotFoundError('Library entry was not found')
            kind=read(item/'mod.json',{}).get('kind')
            what=('this outfit replacement'if kind in('outfit-swap','character-swap')
                  else'this character edit and its saved Blender project, so the outfit starts from the original next time')
            return {'confirm':f"Remove {what}? Studio keeps an internal recovery copy, but it will no longer be listed. "
                              "To keep it and only stop using it, switch it off in Play instead."}
        with library_change():return library.remove('asset',request['name'])
    if action=="selection-save":return save_selection(request)
    from ap_modding import launcher_api,installer
    from ap_modding.studio_reference import prepare as prepare_character
    if action=="status":return status()
    if action=="session":watch_session(request);return {"message":"Session watcher finished"}
    game=install()
    if action in ("edit", "refresh", "outfit-create"):
        require_recovered(game)
    if action=="edit":
        from ap_modding import studio_edits
        from ap_modding.studio_editor import open_outfit
        if not launcher_api.catalog_ready(game):launcher_api.setup(game,log)
        migration_ready(game)
        result=prepare_character(game,request["id"],request["skin"],log,variant=request.get('variant',''))
        try:opened=open_outfit(game,request["id"],request["skin"],log=log,variant=result['variant'],replace_imported=bool(request.get('confirmed')))
        except studio_edits.ConfirmRequired as error:return {"confirm":str(error)+" Continue?"}
        if not result['editable']:return {"message":'Outfit preview opened. This rig has no body controls; use Replace to change its look.'}
        if opened.get('state')=='saved':return {"message":"Blender opened this outfit's saved edit. Save in Blender to update it."}
        return {"message":"Blender opened. Save in Blender to keep this outfit's character edit."}
    if action=="edit-reset":
        from library_items import Library
        with library_change():
            name=saved_edit(game,request["id"],request["skin"])
            if name is None:return {"message":"This outfit has no saved edit."}
            if not request.get('confirmed'):
                return {"confirm":"Reset this outfit to the original? Its saved character edit and Blender project are removed from Studio "
                                  "(an internal recovery copy is kept), and it is switched off in Play."}
            Library(ROOT,EDITOR).remove('asset',name,reason='reset-to-original')
        return {"message":"Outfit reset to the original. Prepare before your next game session."}
    if action=="edit-migration-choose":
        state=migration_ready(game,{request["identity"]:request["keep"]})
        if any(p["identity"]==request["identity"] for p in state["pending"]):raise ValueError("That edit is not one of this outfit's saved edits.")
        return {"message":"Saved edit kept. The other versions were moved to Studio's internal archive."}
    if action=="outfit-create":
        return create_outfit(game,request)
    if action=="prepare":return prepare(request)
    if action=="wiki-setting":return wiki_setting(request)
    if action=="core-settings":
        require_idle();return core_settings(request)
    if action=="core-check-updates":return core_check_updates()
    if action=="core-prepared-current":return core_prepared_current()
    if action=="open-launcher":return open_official_launcher()
    if action=="start":return start(request)
    if action=="restore":
        require_idle()
        retired=None
        if installer.read_index(game):
            from ap_modding import studio_recovery
            retired=restore_game(game)["retired"]
        if installer.recovery_pending(game):
            raise RuntimeError("Recovery markers remain after Restore. Keep the Studio recovery files and verify ownership before continuing.")
        if session_state().get("phase") in ("recovery-needed", "failed"):
            write(DATA/"session.json", {"phase":"finished","time":time.time(),"message":"Recovery completed."})
        if retired:
            return {"message":"The game client updated during the last session. Studio changes are no longer present; the superseded recovery journal was archived to "+retired["archive"]+". Prepare again for the updated client."}
        return {"message":"Character asset changes restored. Existing English and camera settings were preserved."}
    if action=="refresh":
        require_idle();launcher_api.setup(game,log);return {"message":"Game catalog refreshed. Characters are prepared individually when edited."}
    raise ValueError("Unknown LUK.GG action")


def main():
    for stream in (sys.stdout,sys.stderr):
        if stream is not None:stream.reconfigure(encoding="utf-8",errors="replace")
    action=sys.argv[1];request=read(sys.argv[2],{}) if len(sys.argv)>2 else {}
    os.chdir(EDITOR)  # every action resolves editor-relative defaults the same way (Batch D correction)
    # alpha.4: the catalog's original resolution (ap_modding.studio_source), the backup guard and the
    # workers this process starts all use the core Studio selected (LUKMODS_HOME or the private core).
    if not os.environ.get("LUKGG_CORE_HOME"):
        try:os.environ["LUKGG_CORE_HOME"]=str(core_home())
        except Exception:pass
    try:
        value=execute(action,request)
        if sys.stdout is not None:print("RESULT "+json.dumps(value,ensure_ascii=False),flush=True)
        return 0
    except Exception as error:
        import traceback
        log(traceback.format_exc(limit=-8))
        record_failure(action,request,error)
        if sys.stdout is not None:print("FAIL "+str(error).replace("\n"," "),flush=True)
        return 1


def record_failure(action,request,error):
    """alpha.4: freeze a failed user operation for bug reports (never fails the caller)."""
    try:
        import diagnostics
        if action not in diagnostics.OPERATIONS:return
        if action=="session":selection=(request or {}).get("selection") or {}
        elif action in ("prepare","start") and isinstance((request or {}).get("asset"),list):selection=request  # the submitted draft
        else:selection=read(DATA/"settings.json",{}) or {}
        context={"selection":selection or {},"request":{k:v for k,v in (request or {}).items() if k in ("id","skin","name","kind","hotkey","variant","target_id")}}
        try:
            from ap_modding import installer,studio_core_guard
            game=install(selection or read(DATA/"settings.json",{}) or {})
            context["recovery"]={"journal":installer.recovery_pending(game),"coreOriginals":studio_core_guard.problems(game) or "verified"}
        except Exception as problem:
            context["recovery"]={"unavailable":str(problem)}
        release=read(ROOT/"app/release.json",{})
        context["studio"]={"version":release.get("version"),"build":release.get("build")}
        diagnostics.record_failure(DATA,action,error,context)
    except Exception:
        pass


if __name__=="__main__":sys.exit(main())
