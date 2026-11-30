"""Tiempos de subtítulos: líneas, imágenes por palabra y animación de entrada.

La lógica vive en service/caption_timing.py (la comparte el motor del plugin
para DaVinci Resolve) y la animación en service/caption_motion.py. Se
reexportan aquí para el resto de la app.
"""
from __future__ import annotations

from service.caption_motion import ENTRANCES, entrance_keys, entrance_name, interpolate  # noqa: F401
from service.caption_timing import (  # noqa: F401
    HIGHLIGHT_TAIL_SECONDS, PAUSE_SECONDS, build_units, split_lines, to_srt,
)
