"""Update for Metropolaris, shared by both HDAs (embedded as the HDA section `update.py`, run by the Update button) and by
the Metropolaris main menu of an installed copy (MainMenuCommon.xml execs this file).

Two kinds of Metropolaris folder (the folder that holds otls/):
- an installed copy (it has VERSION.json, put in place by installer/install.ps1): Update reads the release manifest
  `version.json` from the update source, downloads the release zip, checks it against the manifest's SHA-256 and runs
  its installer. The new version goes into its own folder; Houdini loads it after a restart.
- a git checkout: Update fetches, lists the new commits, pulls them (fast-forward only, so local work is never merged
  or overwritten), reloads the HDAs this session has installed and installs the HDA files the pull added.
Either way it then offers to move the Metropolaris nodes of the open scene to the newest installed version, keeping
their parameter values, inputs and flags.

The update source is the METROPOLARIS_UPDATE_SOURCE variable, else update_source.txt of the installed copy: a folder,
an https:// address, or a GitHub releases address. The GitHub repository is private, so a GitHub address that answers
404 is fetched again with the GitHub CLI (`gh`, signed in) when it is installed.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import hou

MANIFEST_NAME = "version.json"
MAX_MANIFEST_BYTES = 256 * 1024
MAX_ZIP_BYTES = 500 * 1024 * 1024
TITLE = "Metropolaris Update"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class UpdateError(Exception):
    """A problem the artist can act on; the message is written for them."""


# ------------------------------------------------------------------ release side (no hou)
def parse_version(text):
    match = re.match(r"^\s*v?(\d+)\.(\d+)(?:\.(\d+))?", str(text))
    if not match:
        raise ValueError("Not a version number: %r" % (text,))
    return int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)


def _is_url(source):
    return str(source).lower().startswith(("http://", "https://"))


def _github(location):
    """(owner/repo, tag or None, file name) for a GitHub release download address, else None."""
    m = re.match(r"https://github\.com/([^/]+/[^/]+)/releases/(?:latest/download|download/([^/]+))/([^/?#]+)$", location)
    return (m.group(1), m.group(2), m.group(3)) if m else None


def _gh_read(location, limit):
    repo, tag, name = _github(location)
    folder = tempfile.mkdtemp(prefix="metropolaris_gh_")
    try:
        cmd = ["gh", "release", "download"] + ([tag] if tag else []) + ["-R", repo, "-p", name, "-D", folder, "--clobber"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, creationflags=_NO_WINDOW)
        except FileNotFoundError:
            raise UpdateError("The release at %s is not public, and the GitHub CLI (gh) that could fetch it is not "
                              "installed. Install gh and run `gh auth login`, or set METROPOLARIS_UPDATE_SOURCE to a "
                              "folder that holds the release." % location)
        if r.returncode:
            raise UpdateError("gh could not fetch %s:\n%s" % (location, (r.stderr or r.stdout).strip()))
        path = Path(folder) / name
        if path.stat().st_size > limit:
            raise UpdateError("The file at %s is larger than expected." % location)
        return path.read_bytes()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _read(location, limit):
    if _is_url(location):
        if not location.lower().startswith("https://"):
            raise UpdateError("Updates must come from an https:// address or a folder, not plain http.")
        try:
            with urllib.request.urlopen(location, timeout=60) as response:
                data = response.read(limit + 1)
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and _github(location):
                return _gh_read(location, limit)  # private repository: anonymous downloads answer 404
            raise UpdateError("Could not reach the update location %s (%s)." % (location, exc))
        except OSError as exc:
            raise UpdateError("Could not reach the update location %s (%s)." % (location, exc))
    else:
        try:
            data = Path(location).read_bytes()
        except OSError as exc:
            raise UpdateError("Could not read %s (%s)." % (location, exc))
    if len(data) > limit:
        raise UpdateError("The file at %s is larger than expected." % location)
    return data


def manifest_location(source):
    """The version.json address for a folder, an https folder address or a direct path."""
    text = str(source).strip().strip('"')
    if not text:
        raise UpdateError("No update source is set (METROPOLARIS_UPDATE_SOURCE or update_source.txt).")
    if _is_url(text):
        return text if text.lower().endswith(".json") else text.rstrip("/") + "/" + MANIFEST_NAME
    path = Path(text)
    return str(path if path.suffix.lower() == ".json" else path / MANIFEST_NAME)


def _sibling(location, name):
    return urllib.parse.urljoin(location, name) if _is_url(location) else str(Path(location).parent / name)


def read_manifest(source):
    location = manifest_location(source)
    try:
        manifest = json.loads(_read(location, MAX_MANIFEST_BYTES).decode("utf-8"))
        parse_version(manifest["version"])
        zip_name, digest = manifest["zip"], manifest["sha256"]
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise UpdateError("The update information at %s is not valid." % location)
    if not isinstance(zip_name, str) or "/" in zip_name or "\\" in zip_name or not zip_name.lower().endswith(".zip"):
        raise UpdateError("The update information names an unsafe file.")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", str(digest)):
        raise UpdateError("The update information has no valid checksum.")
    return manifest


def check(source, current, houdini=None):
    """The manifest of a newer release, or None when `current` is up to date."""
    manifest = read_manifest(source)
    if parse_version(manifest["version"]) <= parse_version(current):
        return None
    limits = manifest.get("houdini") or {}
    builds = limits.get("builds")  # versions with a build of their own; others in the range are not supported
    if houdini is not None and (not (parse_version(limits.get("min", "0.0"))[:2] <= tuple(houdini[:2])
                                     < parse_version(limits.get("max_exclusive", "999.0"))[:2]) or
                                (builds and "%d.%d" % tuple(houdini[:2]) not in builds and str(houdini[0]) not in builds)):
        raise UpdateError("Metropolaris %s does not support this Houdini version." % manifest["version"])
    return manifest


def download(source, manifest, folder):
    """Fetch the release zip into `folder` and verify it against the manifest."""
    data = _read(_sibling(manifest_location(source), manifest["zip"]), MAX_ZIP_BYTES)
    if hashlib.sha256(data).hexdigest().lower() != manifest["sha256"].lower():
        raise UpdateError("The downloaded update does not match its checksum, so it was not installed. Try again.")
    target = Path(folder) / manifest["zip"]
    target.write_bytes(data)
    return target


def install(zip_path, timeout=600):
    """Unpack a verified release zip and run its installer (quietly). Returns (ok, output)."""
    folder = tempfile.mkdtemp(prefix="metropolaris_update_")
    try:
        root = Path(folder).resolve()
        with zipfile.ZipFile(zip_path) as archive:
            if any(not (root / n).resolve().is_relative_to(root) for n in archive.namelist()):
                raise UpdateError("The update contains an unsafe path, so it was not installed.")
            archive.extractall(folder)
        scripts = list(root.glob("*/install.ps1")) or list(root.glob("install.ps1"))
        if not scripts:
            raise UpdateError("The update has no installer, so it was not installed.")
        done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(scripts[0]),
                               "-Quiet"], capture_output=True, text=True, timeout=timeout, creationflags=_NO_WINDOW)
        return done.returncode == 0, (done.stdout + done.stderr).strip()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def update_source(home):
    value = os.environ.get("METROPOLARIS_UPDATE_SOURCE", "").strip()
    if value:
        return value
    try:
        return (Path(home) / "update_source.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


# ------------------------------------------------------------------ Houdini side
def _say(text, error=False, buttons=("OK",)):
    if hou.isUIAvailable():
        return hou.ui.displayMessage(text, buttons=buttons, title=TITLE,
                                     severity=hou.severityType.Error if error else hou.severityType.Message)
    print(text)
    return 0


def _git(root, *args):
    try:
        r = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True, timeout=180,
                           creationflags=_NO_WINDOW)
    except FileNotFoundError:
        raise UpdateError("git was not found on PATH. Install Git, or install Metropolaris from a release instead.")
    except subprocess.TimeoutExpired:
        raise UpdateError("git %s took longer than 3 minutes (network or sign-in prompt?)." % args[0])
    if r.returncode:
        raise UpdateError("git %s failed:\n%s" % (" ".join(args), (r.stderr or r.stdout).strip()))
    return r.stdout.strip()


def _newest_types():
    """{(namespace, name): (version tuple, type name)} over the installed Metropolaris node types."""
    newest = {}
    for cat in (hou.lopNodeTypeCategory(), hou.sopNodeTypeCategory()):
        for t in cat.nodeTypes().values():
            scope, ns, name, ver = t.nameComponents()
            if ns != "metropolaris" or not ver:
                continue
            try:
                v = parse_version(ver)
            except ValueError:
                continue
            if v > newest.get((ns, name), ((-1,), ""))[0]:
                newest[(ns, name)] = (v, t.name())
    return newest


def upgrade_scene(confirm=True):
    """Move every Metropolaris node of the scene to the newest installed version of its type (parameters, inputs and
    flags kept, one undo step). Returns the moved node paths."""
    newest = _newest_types()
    todo = []
    for n in hou.node("/").allSubChildren(recurse_in_locked_nodes=False):
        scope, ns, name, ver = n.type().nameComponents()
        if ns == "metropolaris" and ver and (ns, name) in newest and parse_version(ver) < newest[(ns, name)][0]:
            todo.append((n, newest[(ns, name)][1]))
    if not todo:
        return []
    listed = "\n".join("%s: %s -> %s" % (n.path(), n.type().name(), t) for n, t in todo[:15])
    if confirm and _say("Move %d node(s) of this scene to the newest Metropolaris?\n\n%s\n\nParameter values, inputs and "
                        "flags are kept; new parameters start at their defaults." % (len(todo), listed),
                        buttons=("Move", "Keep")) != 0:
        return []
    with hou.undos.group("Metropolaris: move nodes to the newest version"):
        return [n.changeNodeType(t, keep_parms=True, keep_network_contents=False).path() for n, t in todo]


def _home(node, root):
    if root:
        return os.path.abspath(root)
    if node is not None:
        home = os.path.dirname(os.path.dirname(os.path.abspath(node.type().definition().libraryFilePath())))
        up = os.path.dirname(home)  # another Houdini's build (h20.5/otls) inside the installed copy or the clone
        mark = lambda d: os.path.isfile(os.path.join(d, "VERSION.json")) or os.path.isdir(os.path.join(d, ".git"))
        return up if not mark(home) and mark(up) else home
    return os.environ.get("METROPOLARIS", "")


def _update_release(home, confirm):
    try:
        current = json.loads((Path(home) / "VERSION.json").read_text(encoding="utf-8"))["version"]
        source = update_source(home)
        manifest = check(source, current, hou.applicationVersion())
        if manifest is None:
            return None, "Metropolaris %s is up to date." % current
        notes = "\n".join("  - " + s for s in manifest.get("notes", [])[:10])
        if confirm and _say("Metropolaris %s is available (you have %s).\n\n%s\n\nInstall it now? Houdini needs a restart "
                            "afterwards; the current version is kept for a rollback."
                            % (manifest["version"], current, notes or "(no notes)"),
                            buttons=("Install", "Later")) != 0:
            return None, None
        with tempfile.TemporaryDirectory(prefix="metropolaris_download_") as folder:
            ok, output = install(download(source, manifest, folder))
    except (UpdateError, OSError, ValueError, KeyError) as e:
        _say(str(e), error=True)
        return None, None
    if not ok:
        _say("The update could not be installed.\n\n" + output[-1500:], error=True)
        return None, None
    _say("Metropolaris %s is installed.\n\nRestart Houdini, then press Update again (or Metropolaris > Move Scene Nodes "
         "to the Newest Version) to move this scene's nodes to it." % manifest["version"])
    return manifest["version"], None


def _update_git(root, confirm):
    try:
        _git(root, "fetch", "--quiet")
        before = _git(root, "rev-parse", "--short", "HEAD")
        try:
            new = _git(root, "log", "--oneline", "--no-decorate", "HEAD..@{u}")
        except UpdateError:
            _say("The checkout at %s has no upstream branch to update from." % root, error=True)
            return None, None
        if not new:
            return None, "Metropolaris is up to date (%s)." % before
        lines = new.splitlines()
        shown = "\n".join(lines[:15]) + ("\n... and %d more" % (len(lines) - 15) if len(lines) > 15 else "")
        if confirm and _say("%d new commit(s):\n\n%s\n\nUpdate now? Save your scene first." % (len(lines), shown),
                            buttons=("Update", "Cancel")) != 0:
            return None, None
        _git(root, "pull", "--ff-only", "--quiet")
        after = _git(root, "rev-parse", "--short", "HEAD")
    except UpdateError as e:
        _say(str(e), error=True)
        return None, None
    otls = os.path.join(root, "otls")
    loaded = {os.path.normcase(os.path.abspath(f)) for f in hou.hda.loadedFiles()}
    reloaded, added = [], []
    for f in sorted(os.listdir(otls)):
        path = os.path.join(otls, f)
        if not f.lower().endswith((".hda", ".otl")):
            continue
        if os.path.normcase(os.path.abspath(path)) in loaded:
            hou.hda.reloadFile(path)
            reloaded.append(f)
        else:  # a new version the pull added
            hou.hda.installFile(path, change_oplibraries_file=False)
            added.append(f)
    _say("Updated %s -> %s.\nReloaded: %s.\nInstalled: %s." % (before, after, ", ".join(reloaded) or "none",
                                                              ", ".join(added) or "none"))
    return after, None


def run(node=None, confirm=True, root=None):
    """Update the Metropolaris folder of `node`'s HDA (or `root`, or $METROPOLARIS), then offer to move the scene's
    nodes to the newest version. Returns the new commit or version, or None when nothing was updated."""
    home = _home(node, root)
    if home and os.path.isfile(os.path.join(home, "VERSION.json")):
        got, quiet = _update_release(home, confirm)
    else:
        try:
            home = _git(home or ".", "rev-parse", "--show-toplevel")
        except UpdateError:
            _say("%s is neither an installed Metropolaris nor a git checkout of it.\nInstall Metropolaris from a release "
                 "(Install Metropolaris.cmd) to use Update." % (home or "This Metropolaris"), error=True)
            return None
        got, quiet = _update_git(home, confirm)
    moved = upgrade_scene(confirm)
    if quiet:
        _say(quiet + ("\nMoved %d node(s) to the newest version." % len(moved) if moved else ""))
    return got


if "kwargs" in globals():  # the HDA button: exec'd from the update.py section with the callback's kwargs
    run(kwargs["node"])  # noqa: F821
