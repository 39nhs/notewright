"""Where things live: the plugin folder (engine sources, data) and the per-user data folder (catalog, samples, builds)."""
import os
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent          # plugin root: notewright.py, engine/, data/, examples/
ENGINE_DIR = PLUGIN_DIR / "engine"                            # the music engine (C#) and the headless renderer
DATA_DIR = PLUGIN_DIR / "data"
PLUGIN_HOST = ENGINE_DIR / "Native" / "PluginHost" / "graze-plugin-host.exe"   # VST3 worker (Windows x64 only)


def vst3_supported() -> bool:
    """VST3 plugins work only on 64-bit Windows: the worker is a Windows x64 program."""
    import platform
    return os.name == "nt" and platform.machine().lower() in ("amd64", "x86_64")


VST3_UNAVAILABLE = ("VST3 plugins work only on Windows x64 (the plugin host is a Windows program). This machine is not, so use the "
                    "built-in synth, samples and the built-in effects instead (macOS, Linux and the claude.ai/Cowork sandbox cannot "
                    "load VST3 plugins).")


LONG_PATH = 200       # Windows refuses paths past 260 characters (folders past 248) unless they start with \\?\


def extended(path) -> Path:
    r"""An absolute path that still works past Windows' 260-character limit: \\?\C:\... (or \\?\UNC\server\share\...) once it is
    long enough that a file inside it could pass the limit. Elsewhere, and for short paths, the path as it is. Python and the
    renderer (Program.Main turns .NET Framework's legacy path handling off) both accept the prefixed form."""
    if os.name == "nt" and str(path).startswith("\\\\?\\"):
        return Path(path)                  # already extended (Path.resolve takes the prefix off again on Python 3.9)
    path = Path(path).resolve()
    text = str(path)
    if os.name != "nt" or len(text) < LONG_PATH:
        return path
    return Path("\\\\?\\UNC\\" + text[2:] if text.startswith("\\\\") else "\\\\?\\" + text)


def home() -> Path:
    """User data: NOTEWRIGHT_HOME, else ~/.notewright. Kept across plugin updates."""
    path = Path(os.environ.get("NOTEWRIGHT_HOME") or Path.home() / ".notewright")
    path.mkdir(parents=True, exist_ok=True)
    return path


def engine_sources():
    runtime = sorted((ENGINE_DIR / "Runtime").rglob("*.cs"))
    if not runtime:
        raise FileNotFoundError(f"engine sources not found under {ENGINE_DIR / 'Runtime'}")
    return runtime + [ENGINE_DIR / "Stubs" / "UnityStubs.cs"] + sorted((ENGINE_DIR / "Renderer").glob("*.cs"))
