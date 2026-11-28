"""Copia el panel de DaVinci Resolve al menú Workspace › Scripts.

El motor lo llama al arrancar. Así el panel de Resolve se instala y se
actualiza con el mismo instalador que Premiere, sin pasos extra. Solo se
copia si Resolve está instalado (existe su carpeta de datos del usuario).
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

SCRIPT_NAME = "Gota Creator Kit.py"
SOURCE = Path(__file__).resolve().parent / "resolve" / SCRIPT_NAME


def resolve_support_dirs(home: Path | None = None, appdata: str | None = None, platform: str | None = None) -> list[Path]:
    """Carpeta «DaVinci Resolve» de datos del usuario y la subcarpeta de Scripts que Resolve escanea."""
    platform = platform or sys.platform
    if platform.startswith("win"):
        base = appdata if appdata is not None else os.environ.get("APPDATA", "")
        if not base:
            return []
        root = Path(base) / "Blackmagic Design" / "DaVinci Resolve"
        return [root, root / "Support" / "Fusion" / "Scripts" / "Utility"]
    if platform == "darwin":
        root = (home or Path.home()) / "Library" / "Application Support" / "Blackmagic Design" / "DaVinci Resolve"
        return [root, root / "Fusion" / "Scripts" / "Utility"]
    root = (home or Path.home()) / ".local" / "share" / "DaVinciResolve"
    return [root, root / "Fusion" / "Scripts" / "Utility"]


def install_resolve_script(home: Path | None = None, appdata: str | None = None,
                           platform: str | None = None, source: Path = SOURCE) -> str:
    """Devuelve «installed», «current», «no-resolve» o «missing-source»."""
    if not source.is_file():
        return "missing-source"
    dirs = resolve_support_dirs(home, appdata, platform)
    if not dirs or not dirs[0].is_dir():
        return "no-resolve"
    target = dirs[1] / SCRIPT_NAME
    if target.is_file() and target.read_bytes() == source.read_bytes():
        return "current"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    shutil.copyfile(source, temporary)
    temporary.replace(target)
    return "installed"
