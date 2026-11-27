"""Gota Creator Kit ☔ para DaVinci Resolve.

Se abre desde Workspace › Scripts › Gota Creator Kit. Usa el mismo motor
local que el panel de Premiere (http://127.0.0.1:8765): quitar silencios,
marcar silencios y Mejores momentos (IA). Nunca modifica la línea de tiempo
original: lo que se arma va en líneas de tiempo NUEVAS.

El motor copia este archivo a la carpeta de Scripts de Resolve cada vez que
arranca, así que se actualiza junto con el resto de Gota Creator Kit.
"""
from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

CURRENT_VERSION = "3.3.15"
SERVICE_URL = "http://127.0.0.1:8765"
UPDATE_MANIFEST_URL = (
    "https://api.github.com/repos/xG0ta/gota-creator-kit/contents/latest.json?ref=main"
)
WINDOW_ID = "com.xg0ta.gotacreatorkit.resolve"
SILENCE_MARKER = "gota-silence"
MOMENT_MARKER = "gota-moment"

# Mismas opciones recomendadas que el panel de Premiere. None = «Valor personalizado».
SILENCE_PRESETS = {
    "Threshold": [(-30, "-30 dB (agresivo)"), (-36, "-36 dB"),
                  (-42, "Automático inteligente (recomendado)"), (-48, "-48 dB"),
                  (-54, "-54 dB (conservador)"), (-60, "-60 dB (solo silencio claro)"),
                  (None, "Valor personalizado")],
    "MinSilence": [(0.25, "0.25 s (cortes rápidos)"), (0.4, "0.40 s (recomendado)"), (0.6, "0.60 s"),
                   (1.0, "1.00 s"), (1.5, "1.50 s (solo pausas largas)"), (None, "Valor personalizado")],
    "Padding": [(0.05, "Corta (0.05 s)"), (0.12, "Natural (0.12 s, recomendado)"), (0.2, "Segura (0.20 s)"),
                (0.3, "Muy segura (0.30 s)"), (None, "Valor personalizado")],
}
SILENCE_DEFAULTS = {"Threshold": -42, "MinSilence": 0.4, "Padding": 0.12}
# Probado en Resolve Studio 21.2: «endFrame» de AppendToTimeline NO se incluye
# (60..539 deja 479 cuadros), así que se pasa el cuadro siguiente al último.
END_FRAME_INCLUSIVE = False


class GotaError(Exception):
    """Error con un mensaje listo para mostrar al usuario."""


# ---------------------------------------------------------------- motor local
def _request(method: str, path: str, body: dict | None = None, timeout: float = 10.0):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        SERVICE_URL + path, data=data, method=method,
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return json.loads(raw.decode("utf-8")) if raw else None
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read().decode("utf-8")).get("detail")
        except Exception:  # noqa: BLE001 - se usa el código HTTP
            detail = None
        if isinstance(detail, list):
            detail = "; ".join(str(item.get("msg", item)) for item in detail)
        raise GotaError(str(detail or f"El motor respondió con el error {error.code}."))
    except (urllib.error.URLError, OSError):
        raise GotaError(
            "El motor local de Gota Creator Kit no responde. Si acabas de abrir "
            "Resolve espera unos segundos; si no, reinstala Gota Creator Kit."
        )


def device_id() -> str:
    """Mismo identificador que usa el panel de Premiere, para compartir la licencia."""
    raw = f"{sys.platform}-{socket.gethostname()}".lower()
    return "gck-" + re.sub(r"[^a-z0-9]+", "-", raw)[:120]


def require_license() -> dict:
    license_data = _request("POST", "/v4/license/status", {"deviceId": device_id()}) or {}
    if license_data.get("active"):
        return license_data
    if license_data.get("status") == "different_device":
        raise GotaError(
            "La licencia guardada es de otro equipo. Ábrela desde el panel de "
            "Premiere en esta computadora o pide una nueva."
        )
    raise GotaError(
        "No hay una licencia vigente. Actívala en el panel de Gota Creator Kit "
        "dentro de Premiere (Licencia por código)."
    )


def start_job(path: str, body: dict) -> str:
    job = _request("POST", path, body) or {}
    if not job.get("jobId"):
        raise GotaError("El motor no aceptó el trabajo.")
    return job["jobId"]


def read_job(job_id: str) -> dict:
    return _request("GET", f"/v1/jobs/{job_id}") or {}


def cancel_job(job_id: str) -> None:
    try:
        _request("DELETE", f"/v1/jobs/{job_id}", timeout=3)
    except GotaError:
        pass


# ------------------------------------------------------------- actualización
def _version_tuple(value: str) -> tuple:
    return tuple(int(part) for part in re.findall(r"\d+", str(value))[:3])


def check_update(timeout: float = 4.0) -> dict | None:
    """Devuelve {"version", "url"} si GitHub tiene una versión más nueva."""
    request = urllib.request.Request(
        UPDATE_MANIFEST_URL,
        headers={"Accept": "application/vnd.github.raw+json", "User-Agent": "GotaCreatorKit"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            manifest = json.loads(response.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - sin internet no se avisa nada
        return None
    latest = str(manifest.get("version") or "")
    if not latest or _version_tuple(latest) <= _version_tuple(CURRENT_VERSION):
        return None
    key = "windowsDownloadUrl" if sys.platform.startswith("win") else "macDownloadUrl"
    url = manifest.get(key) or manifest.get("downloadUrl") or manifest.get("releaseUrl") or ""
    return {"version": latest, "url": url, "notes": manifest.get("notes") or ""}


def open_url(url: str) -> None:
    if sys.platform.startswith("win"):
        subprocess.Popen(["cmd", "/c", "start", "", url], shell=False)
    else:
        subprocess.Popen(["open", url])


# ------------------------------------------------------------------- Resolve
def parse_fps(value, fallback: float = 0.0) -> float:
    match = re.search(r"\d+(?:\.\d+)?", str(value or ""))
    fps = float(match.group(0)) if match else 0.0
    return fps if fps > 0 else fallback


def _safe_call(obj, name: str, *args):
    try:
        return getattr(obj, name)(*args)
    except Exception:  # noqa: BLE001 - función ausente en esta versión de Resolve
        return None


def _safe_int(obj, name: str):
    value = _safe_call(obj, name)
    return None if value is None else int(value)


def plan_cuts(source, kept: list[tuple[float, float]]) -> list[tuple[int, int, bool]]:
    """Tramos del clip en cuadros de la línea de tiempo: (inicio, fin, ¿se queda?).

    Cubren el clip completo, sin huecos. Lo que no está en «kept» es silencio.
    """
    first, last = source.record_start, source.record_end

    def frame(seconds: float) -> int:
        value = first + int(round((seconds - source.source_start) * source.timeline_fps))
        return min(last, max(first, value))

    segments, position = [], first
    for start, end in sorted(kept):
        a, b = max(frame(start), position), frame(end)
        if b <= a:
            continue
        if a > position:
            segments.append((position, a, False))
        segments.append((a, b, True))
        position = b
    if position < last:
        segments.append((position, last, False))
    return segments


class Source:
    """El clip del que se leen los tiempos: dónde está en el archivo y en la línea de tiempo."""

    def __init__(self, item, media_item, path: str, source_start: float, source_end: float,
                 record_start: int, clip_fps: float, timeline_fps: float, timeline_start: int,
                 record_end: int | None = None, timeline_id: str = ""):
        self.item = item
        self.media_item = media_item
        self.path = path
        self.source_start = source_start
        self.source_end = source_end
        self.record_start = record_start
        self.clip_fps = clip_fps
        self.timeline_fps = timeline_fps
        self.timeline_start = timeline_start
        if record_end is None:
            record_end = record_start + int(round((source_end - source_start) * timeline_fps))
        self.record_end = record_end
        self.timeline_id = timeline_id

    @property
    def name(self) -> str:
        try:
            return self.item.GetName() or "clip"
        except Exception:  # noqa: BLE001
            return "clip"


class ResolveBridge:
    def __init__(self, resolve):
        if resolve is None:
            raise GotaError("No se pudo conectar con DaVinci Resolve.")
        self.resolve = resolve

    def project(self):
        project = self.resolve.GetProjectManager().GetCurrentProject()
        if not project:
            raise GotaError("Abre un proyecto en DaVinci Resolve.")
        return project

    def timeline(self):
        timeline = self.project().GetCurrentTimeline()
        if not timeline:
            raise GotaError("Abre una línea de tiempo con tu video.")
        return timeline

    def media_pool(self):
        return self.project().GetMediaPool()

    def _candidates(self, timeline):
        try:
            selected = list(timeline.GetSelectedClips() or [])
        except Exception:  # noqa: BLE001 - versiones de Resolve sin esta función
            selected = []
        for item in selected:
            yield item
        try:
            current = timeline.GetCurrentVideoItem()
        except Exception:  # noqa: BLE001
            current = None
        if current:
            yield current
        for track_type in ("video", "audio"):
            for index in range(1, int(timeline.GetTrackCount(track_type) or 0) + 1):
                for item in timeline.GetItemListInTrack(track_type, index) or []:
                    yield item

    def find_source(self) -> Source:
        timeline = self.timeline()
        timeline_fps = parse_fps(timeline.GetSetting("timelineFrameRate"), 30.0)
        timeline_start = int(timeline.GetStartFrame() or 0)
        for item in self._candidates(timeline):
            media_item = item.GetMediaPoolItem() if item else None
            if not media_item:
                continue
            path = str(media_item.GetClipProperty("File Path") or "").strip()
            if not path:
                continue
            clip_fps = parse_fps(media_item.GetClipProperty("FPS"), timeline_fps)
            start, end = self._source_range(item, clip_fps, timeline_fps)
            if end - start <= 0.05:
                continue
            return Source(item, media_item, path, start, end, int(item.GetStart()),
                          clip_fps, timeline_fps, timeline_start,
                          record_end=_safe_int(item, "GetEnd"),
                          timeline_id=str(_safe_call(timeline, "GetUniqueId") or ""))
        raise GotaError(
            "No encontré un clip con archivo en la línea de tiempo. Selecciona tu "
            "video (no un clip compuesto ni un título) y vuelve a intentarlo."
        )

    @staticmethod
    def _source_range(item, clip_fps: float, timeline_fps: float) -> tuple[float, float]:
        """Segundos DENTRO del archivo (0 = inicio del archivo).

        Ojo: GetSourceStartTime() incluye el código de tiempo de la cámara
        (DJI: 16:25:03 → 59 103 s). Por eso se usan los cuadros del archivo.
        Probado en Resolve Studio 21.2: (GetSourceEndFrame - GetSourceStartFrame) / FPS
        del clip coincide con la duración en la línea de tiempo.
        """
        try:
            first = float(item.GetSourceStartFrame())
            last = float(item.GetSourceEndFrame())
            if last > first and clip_fps > 0:
                return max(0.0, first / clip_fps), last / clip_fps
        except Exception:  # noqa: BLE001 - Resolve anterior a 19
            pass
        # GetLeftOffset va en cuadros de la línea de tiempo.
        start = float(item.GetLeftOffset() or 0) / timeline_fps
        return start, start + float(item.GetDuration() or 0) / timeline_fps

    # --- líneas de tiempo nuevas
    def _unique_name(self, wanted: str) -> str:
        project = self.project()
        names = set()
        for index in range(1, int(project.GetTimelineCount() or 0) + 1):
            timeline = project.GetTimelineByIndex(index)
            if timeline:
                names.add(timeline.GetName())
        if wanted not in names:
            return wanted
        number = 2
        while f"{wanted} {number}" in names:
            number += 1
        return f"{wanted} {number}"

    def build_timeline(self, name: str, source: Source, ranges: list[tuple[float, float]]):
        """Crea una línea de tiempo nueva con los tramos del archivo, uno tras otro."""
        if not ranges:
            raise GotaError("No hay partes que colocar.")
        project = self.project()
        media_pool = self.media_pool()
        timeline = media_pool.CreateEmptyTimeline(self._unique_name(name))
        if not timeline:
            raise GotaError("Resolve no dejó crear la línea de tiempo nueva.")
        project.SetCurrentTimeline(timeline)
        infos = []
        for start, end in ranges:
            first = int(round(start * source.clip_fps))
            last = int(round(end * source.clip_fps)) - (1 if END_FRAME_INCLUSIVE else 0)
            if last < first:
                continue
            infos.append({"mediaPoolItem": source.media_item, "startFrame": first, "endFrame": last})
        placed = media_pool.AppendToTimeline(infos) or []
        if not placed:
            raise GotaError("Resolve no colocó las partes en la línea de tiempo nueva.")
        return timeline, len(infos)

    # --- quitar silencios en la misma línea de tiempo
    def _backup(self, timeline) -> str:
        name = self._unique_name(f"{timeline.GetName()} (antes de Gota)")
        copy = _safe_call(timeline, "DuplicateTimeline", name)
        self.project().SetCurrentTimeline(timeline)
        if not copy:
            raise GotaError("Resolve no dejó hacer la copia de seguridad de la línea de tiempo; "
                            "no se cambió nada. Usa «Crear línea de tiempo sin silencios».")
        return copy.GetName() or name

    def remove_in_place(self, source: Source, kept: list[tuple[float, float]]) -> dict:
        """Corta el clip en partes y borra las de silencio con «ripple»: todo lo que está
        después (otras pistas incluidas) se recorre a la izquierda.

        Probado en Resolve Studio 21.2: AppendToTimeline con recordFrame coloca cada parte
        en su lugar; con cuadros fraccionarios del archivo Resolve deja huecos de 1 cuadro,
        por eso se cierran estirando la parte anterior; DeleteClips(…, True) recorre las
        demás pistas exactamente lo que se quitó.
        """
        timeline = self.timeline()
        item = source.item
        if source.timeline_id and str(_safe_call(timeline, "GetUniqueId") or "") != source.timeline_id:
            raise GotaError("Esa no es la línea de tiempo que analizaste. Vuelve a ella o "
                            "analiza de nuevo.")
        if (_safe_int(item, "GetStart"), _safe_int(item, "GetEnd")) != (source.record_start, source.record_end):
            raise GotaError("El clip cambió desde el análisis. Vuelve a «Analizar silencios».")
        if not hasattr(timeline, "DeleteClips") or not hasattr(item, "SetRightOffset"):
            raise GotaError("Esto necesita DaVinci Resolve 21.1 o posterior. Usa «Crear línea "
                            "de tiempo sin silencios».")
        segments = plan_cuts(source, kept)
        cuts = [segment for segment in segments if not segment[2]]
        if not cuts or not any(segment[2] for segment in segments):
            raise GotaError("No hay silencios que quitar en este clip.")
        file_seconds = source.source_end - source.source_start
        timeline_seconds = (source.record_end - source.record_start) / source.timeline_fps
        if abs(file_seconds - timeline_seconds) > 2.0 / source.timeline_fps:
            raise GotaError("El clip tiene cambio de velocidad; así no puedo cortarlo en su lugar. "
                            "Usa «Crear línea de tiempo sin silencios».")

        members = [item] + [linked for linked in (_safe_call(item, "GetLinkedItems") or [])
                            if linked and _safe_call(linked, "GetMediaPoolItem")]
        backup = self._backup(timeline)
        media_pool = self.media_pool()
        first, last = source.record_start, source.record_end
        ratio = source.clip_fps / source.timeline_fps
        pieces = [[] for _ in segments]   # partes de cada tramo (video y audio)
        for member in members:
            kind, track = (list(member.GetTrackTypeAndIndex() or ["video", 1]) + [1])[:2]
            media_type = 1 if kind == "video" else 2
            media = member.GetMediaPoolItem()
            source_first = float(member.GetSourceStartFrame())
            # El clip original se queda como el primer tramo.
            member.SetRightOffset(float(member.GetRightOffset()) + (last - segments[0][1]), False, False)
            own = [member]
            pieces[0].append(member)
            for index, (start, end, _) in enumerate(segments[1:], 1):
                placed = media_pool.AppendToTimeline([{
                    "mediaPoolItem": media,
                    "startFrame": source_first + (start - first) * ratio,
                    "endFrame": source_first + (end - first) * ratio,
                    "mediaType": media_type, "trackIndex": int(track), "recordFrame": start,
                }]) or []
                if not placed:
                    raise GotaError(f"Resolve no colocó la parte {index + 1}. Tu copia "
                                    f"«{backup}» quedó intacta.")
                piece = placed[0]
                pieces[index].append(piece)
                own.append(piece)
            for before, after in zip(own, own[1:]):
                gap = int(after.GetStart()) - int(before.GetEnd())
                if gap > 0:
                    before.SetRightOffset(float(before.GetRightOffset()) - gap, False, False)
            copies = own[1:]
            if kind == "video":
                _safe_call(member, "CopyAttributes", copies,
                           {"allVideoAttributes": True, "clipColor": True})
                _safe_call(member, "CopyGrades", copies)
            else:
                _safe_call(member, "CopyAttributes", copies, {"allAudioAttributes": True})
        if len(members) > 1:
            for group in pieces[1:]:
                _safe_call(timeline, "SetClipsLinked", group, True)
        removed = 0
        for index in reversed(range(len(segments))):
            start, end, keep = segments[index]
            if keep:
                continue
            if not timeline.DeleteClips(pieces[index], True):
                raise GotaError(f"Resolve no dejó borrar el silencio en el cuadro {start}. "
                                f"Tu copia «{backup}» quedó intacta.")
            removed += end - start
        return {"cuts": len(cuts), "removedFrames": removed, "backup": backup}

    # --- marcadores en la línea de tiempo actual
    def record_frame(self, source: Source, seconds: float) -> int:
        """Cuadro (desde el inicio de la línea de tiempo) que corresponde a un segundo del archivo."""
        absolute = source.record_start + (seconds - source.source_start) * source.timeline_fps
        return int(round(absolute)) - source.timeline_start

    def clear_markers(self, timeline, prefix: str) -> None:
        markers = timeline.GetMarkers() or {}
        for frame, info in list(markers.items()):
            if str((info or {}).get("customData") or "").startswith(prefix):
                timeline.DeleteMarkerAtFrame(frame)

    def add_markers(self, source: Source, entries: list[dict], prefix: str, color: str) -> int:
        """entries: {"start", "end", "name", "note", "id"}; devuelve cuántos se pusieron."""
        timeline = self.timeline()
        self.clear_markers(timeline, prefix)
        added = 0
        for entry in entries:
            start = max(entry["start"], source.source_start)
            end = min(entry["end"], source.source_end)
            if end <= start:
                continue
            frame = self.record_frame(source, start)
            duration = max(1, int(round((end - start) * source.timeline_fps)))
            if timeline.AddMarker(frame, color, entry["name"][:120], entry.get("note", "")[:500],
                                  duration, f"{prefix}:{entry['id']}"):
                added += 1
        return added


# --------------------------------------------------------- resultados → Resolve
def kept_ranges(result: dict) -> list[tuple[float, float]]:
    return [(float(part["startSeconds"]), float(part["endSeconds"]))
            for part in result.get("keptSegments") or []
            if float(part["endSeconds"]) - float(part["startSeconds"]) >= 0.05]


def silence_markers(result: dict) -> list[dict]:
    return [{"start": float(s["startSeconds"]), "end": float(s["endSeconds"]),
             "name": "Silencio (Gota)", "note": f"{float(s['durationSeconds']):.1f} s", "id": index}
            for index, s in enumerate(result.get("silences") or [], 1)]


def moment_title(clip: dict) -> str:
    title = " ".join(part for part in (clip.get("line1"), clip.get("line2")) if part).strip()
    return title or str(clip.get("reason") or "").strip() or "Momento"


def moment_markers(result: dict) -> list[dict]:
    entries = []
    for clip in result.get("clips") or []:
        rank = int(clip.get("rank") or len(entries) + 1)
        entries.append({
            "start": float(clip["startSeconds"]), "end": float(clip["endSeconds"]),
            "name": f"Momento {rank} (Gota): {moment_title(clip)}",
            "note": " · ".join(x for x in (str(clip.get("reason") or ""),
                                          f"Puntaje {clip.get('score', '')}") if x.strip()),
            "id": rank,
        })
    return entries


def clock(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    return f"{seconds // 60}:{seconds % 60:02d}"


def safe_name(text: str, limit: int = 60) -> str:
    text = re.sub(r"[\\/:*?\"<>|]+", " ", text)
    return " ".join(text.split())[:limit].strip() or "Momento"


# ------------------------------------------------------------------ ventana
class Panel:
    POLL_MS = 600

    def __init__(self, resolve, fusion, bmd):
        self.bridge = ResolveBridge(resolve)
        self.ui = fusion.UIManager
        self.dispatcher = bmd.UIDispatcher(self.ui)
        self.job = None          # {"id", "kind", "source"}
        self.silences = None     # (Source, result)
        self.moments = None      # (Source, result)
        self.update = None
        self.timer = None
        self.win = self._build()

    # --- interfaz
    def _build(self):
        ui = self.ui
        label = lambda text, **extra: ui.Label(dict({"Text": text, "WordWrap": True}, **extra))
        win = self.dispatcher.AddWindow(
            {"ID": WINDOW_ID, "WindowTitle": f"Gota Creator Kit ☔ {CURRENT_VERSION}",
             "Geometry": [120, 120, 460, 900]},
            ui.VGroup({"Spacing": 6}, [
                label(f"<b>Gota Creator Kit ☔</b> para DaVinci Resolve · {CURRENT_VERSION}", Weight=0),
                label("", ID="Update", Weight=0, Hidden=True),
                ui.Button({"ID": "Download", "Text": "Descargar la actualización", "Weight": 0, "Hidden": True}),
                label("<b>Quitar silencios</b>", Weight=0),
                label("Usa el clip seleccionado (o el que está bajo el cursor).",
                      Weight=0, MinimumSize=[300, 20]),
                label("Nivel considerado silencio", Weight=0),
                ui.HGroup({"Weight": 0}, [
                    ui.ComboBox({"ID": "ThresholdPreset", "Weight": 3}),
                    ui.DoubleSpinBox({"ID": "Threshold", "Weight": 1, "Minimum": -96, "Maximum": 0,
                                      "SingleStep": 1, "Decimals": 1, "Value": -42, "Suffix": " dB"}),
                ]),
                label("Si no estás seguro, deja «Automático inteligente»: el motor se adapta "
                      "al ruido y al volumen de la voz.", Weight=0, MinimumSize=[300, 30],
                      StyleSheet="color: #888888; font-size: 10px;"),
                label("Duración mínima del silencio", Weight=0),
                ui.HGroup({"Weight": 0}, [
                    ui.ComboBox({"ID": "MinSilencePreset", "Weight": 3}),
                    ui.DoubleSpinBox({"ID": "MinSilence", "Weight": 1, "Minimum": 0.1, "Maximum": 5,
                                      "SingleStep": 0.05, "Decimals": 2, "Value": 0.4, "Suffix": " s"}),
                ]),
                label("Protección de palabras", Weight=0),
                ui.HGroup({"Weight": 0}, [
                    ui.ComboBox({"ID": "PaddingPreset", "Weight": 3}),
                    ui.DoubleSpinBox({"ID": "Padding", "Weight": 1, "Minimum": 0, "Maximum": 1,
                                      "SingleStep": 0.02, "Decimals": 2, "Value": 0.12, "Suffix": " s"}),
                ]),
                ui.Button({"ID": "AnalyzeSilences", "Text": "Analizar silencios", "Weight": 0}),
                ui.HGroup({"Weight": 0}, [
                    ui.Button({"ID": "BuildSilences", "Text": "Crear línea de tiempo sin silencios",
                               "Enabled": False}),
                    ui.Button({"ID": "MarkSilences", "Text": "Marcar silencios", "Enabled": False}),
                ]),
                ui.Button({"ID": "RemoveHere", "Text": "Quitar silencios en esta línea de tiempo",
                           "Weight": 0, "Enabled": False}),
                label("«En esta línea de tiempo» corta tu clip y recorre todo lo demás (títulos, "
                      "música) a la izquierda; lo que esté encima de un silencio también se recorta. "
                      "Antes guarda una copia «… (antes de Gota)».",
                      Weight=0, MinimumSize=[300, 44], StyleSheet="color: #888888; font-size: 10px;"),
                label("<b>Mejores momentos (IA)</b>", Weight=0),
                ui.HGroup({"Weight": 0}, [
                    label("Cuántos"),
                    ui.SpinBox({"ID": "MomentCount", "Minimum": 1, "Maximum": 30, "Value": 5}),
                    label("Duración (s)"),
                    ui.SpinBox({"ID": "MomentSeconds", "Minimum": 5, "Maximum": 600, "Value": 60}),
                ]),
                ui.Button({"ID": "FindMoments", "Text": "Buscar mejores momentos", "Weight": 0}),
                ui.HGroup({"Weight": 0}, [
                    ui.Button({"ID": "MarkMoments", "Text": "Marcar momentos", "Enabled": False}),
                    ui.Button({"ID": "BuildMoments", "Text": "Una línea de tiempo por momento",
                               "Enabled": False}),
                ]),
                ui.Button({"ID": "Cancel", "Text": "Cancelar", "Weight": 0, "Enabled": False}),
                label("Listo. Selecciona tu video en la línea de tiempo.", ID="Status", Weight=1,
                      Alignment={"AlignTop": True}),
            ]),
        )
        handlers = {
            "AnalyzeSilences": self.on_analyze_silences, "BuildSilences": self.on_build_silences,
            "MarkSilences": self.on_mark_silences, "RemoveHere": self.on_remove_here,
            "FindMoments": self.on_find_moments,
            "MarkMoments": self.on_mark_moments, "BuildMoments": self.on_build_moments,
            "Cancel": self.on_cancel, "Download": self.on_download,
        }
        for element, handler in handlers.items():
            win.On[element].Clicked = self._guard(handler)
        win.On[WINDOW_ID].Close = self.on_close
        items = win.GetItems()
        for field, options in SILENCE_PRESETS.items():
            combo = items[f"{field}Preset"]
            combo.AddItems([text for _, text in options])
            values = [value for value, _ in options]
            combo.CurrentIndex = values.index(SILENCE_DEFAULTS[field])
            win.On[f"{field}Preset"].CurrentIndexChanged = self._preset_handler(field)
        return win

    def _preset_handler(self, field: str):
        def changed(event=None) -> None:
            options = SILENCE_PRESETS[field]
            index = int(self.find(f"{field}Preset").CurrentIndex)
            if 0 <= index < len(options) and options[index][0] is not None:
                self.find(field).Value = options[index][0]
        return changed

    def find(self, element):
        return self.win.Find(element)

    def status(self, text: str) -> None:
        self.find("Status").Text = text

    def busy(self, value: bool) -> None:
        for element in ("AnalyzeSilences", "FindMoments"):
            self.find(element).Enabled = not value
        for element, ready in (("BuildSilences", self.silences), ("MarkSilences", self.silences),
                               ("RemoveHere", self.silences),
                               ("MarkMoments", self.moments), ("BuildMoments", self.moments)):
            self.find(element).Enabled = bool(ready) and not value
        self.find("Cancel").Enabled = value

    def _guard(self, handler):
        def run(event=None):
            try:
                handler()
            except GotaError as error:
                self.status(f"⚠️ {error}")
                self.busy(bool(self.job))
            except Exception as error:  # noqa: BLE001 - nunca cerrar la ventana por un error
                self.status(f"⚠️ Algo falló: {error}")
                self.busy(bool(self.job))
        return run

    # --- trabajos del motor
    def _start(self, kind: str, path: str, body: dict, source: Source) -> None:
        require_license()
        job_id = start_job(path, body)
        self.job = {"id": job_id, "kind": kind, "source": source}
        self.busy(True)
        if self.timer is None:
            self._wait_blocking()

    def _poll(self, event=None) -> None:
        if not self.job:
            return
        try:
            job = read_job(self.job["id"])
        except GotaError as error:
            self._finish(f"⚠️ {error}")
            return
        state = job.get("status")
        if state == "completed":
            self._completed(self.job, job.get("result") or {})
        elif state in ("failed", "canceled"):
            self._finish("Cancelado." if state == "canceled"
                         else f"⚠️ {job.get('error') or 'El análisis falló.'}")
        else:
            stage = job.get("stage") or ("Analizando el audio…" if self.job["kind"] == "silences"
                                         else "Trabajando…")
            self.status(f"{stage} {int(job.get('progress') or 0)} %")

    def _on_timeout(self, event=None) -> None:
        try:
            who = event["who"] if event is not None else "GotaPoll"
        except Exception:  # noqa: BLE001
            who = "GotaPoll"
        if who in (None, "GotaPoll"):
            self._guard(self._poll)()

    def _wait_blocking(self) -> None:
        """Respaldo si esta versión de Resolve no tiene temporizadores en la ventana."""
        while self.job:
            self._poll()
            time.sleep(self.POLL_MS / 1000)

    def _finish(self, text: str) -> None:
        self.job = None
        self.busy(False)
        self.status(text)

    def _completed(self, job: dict, result: dict) -> None:
        source = job["source"]
        if job["kind"] == "silences":
            self.silences = (source, result)
            count = int(result.get("silenceCount", 0) or 0)
            if count:
                text = (f"Encontré {count} silencios en «{source.name}»: se quitan "
                        f"{clock(result.get('removedDurationSeconds', 0))} de "
                        f"{clock(result.get('durationSeconds', 0))}. Ahora márcalos, quítalos en esta "
                        f"línea de tiempo o crea una nueva sin ellos.")
            else:
                text = (f"No encontré silencios en «{source.name}» "
                        f"({clock(result.get('durationSeconds', 0))} analizados). Prueba "
                        "«-36 dB» o «-30 dB (agresivo)» en «Nivel considerado silencio», "
                        "o una duración mínima más corta.")
        else:
            self.moments = (source, result)
            clips = result.get("clips") or []
            lines = [f"{c.get('rank')}. {clock(c['startSeconds'])}–{clock(c['endSeconds'])} "
                     f"{moment_title(c)}" for c in clips]
            notes = [n for n in result.get("notes") or [] if n]
            text = "\n".join([f"Encontré {len(clips)} momentos:"] + lines + notes)
        self._finish(text)

    def on_analyze_silences(self) -> None:
        source = self.bridge.find_source()
        self.silences = None
        self.status(f"Analizando el audio de «{source.name}»…")
        self._start("silences", "/v3/silence-jobs", {
            "mediaPath": source.path,
            "thresholdDb": float(self.find("Threshold").Value),
            "minimumSilenceSeconds": float(self.find("MinSilence").Value),
            "paddingSeconds": float(self.find("Padding").Value),
            "startSeconds": source.source_start,
            "endSeconds": source.source_end,
        }, source)

    def on_find_moments(self) -> None:
        source = self.bridge.find_source()
        self.moments = None
        self.status(f"Buscando los mejores momentos de «{source.name}»… "
                    "La primera vez transcribe todo el audio y puede tardar.")
        self._start("moments", "/v3/highlight-jobs", {
            "mediaPath": source.path,
            "startSeconds": source.source_start,
            "endSeconds": source.source_end,
            "clipSeconds": float(self.find("MomentSeconds").Value),
            "count": int(self.find("MomentCount").Value),
        }, source)

    def on_build_silences(self) -> None:
        source, result = self.silences
        ranges = kept_ranges(result)
        timeline, count = self.bridge.build_timeline(f"{source.name} sin silencios (Gota)", source, ranges)
        self.status(f"Listo: «{timeline.GetName()}» con {count} partes con voz. "
                    "La línea de tiempo original quedó igual.")

    def on_remove_here(self) -> None:
        source, result = self.silences
        self.status("Quitando silencios en esta línea de tiempo…")
        done = self.bridge.remove_in_place(source, kept_ranges(result))
        self.silences = None   # el clip ya cambió: hay que analizar de nuevo
        self.busy(False)
        self.status(f"Listo: quité {done['cuts']} silencios "
                    f"({clock(done['removedFrames'] / source.timeline_fps)}) y recorrí lo demás. "
                    f"Tu versión anterior quedó en «{done['backup']}».")

    def on_mark_silences(self) -> None:
        source, result = self.silences
        added = self.bridge.add_markers(source, silence_markers(result), SILENCE_MARKER, "Red")
        self.status(f"Puse {added} marcadores rojos «Silencio (Gota)» en la línea de tiempo.")

    def on_mark_moments(self) -> None:
        source, result = self.moments
        added = self.bridge.add_markers(source, moment_markers(result), MOMENT_MARKER, "Green")
        self.status(f"Puse {added} marcadores verdes «Momento (Gota)» en la línea de tiempo.")

    def on_build_moments(self) -> None:
        source, result = self.moments
        made = []
        for clip in result.get("clips") or []:
            name = f"Momento {clip.get('rank')} - {safe_name(moment_title(clip))} (Gota)"
            timeline, _ = self.bridge.build_timeline(
                name, source, [(float(clip["startSeconds"]), float(clip["endSeconds"]))])
            made.append(timeline.GetName())
        self.status("Listo, líneas de tiempo nuevas:\n" + "\n".join(made))

    def on_cancel(self) -> None:
        if self.job:
            cancel_job(self.job["id"])
            self.status("Cancelando…")

    def on_download(self) -> None:
        if self.update and self.update.get("url"):
            open_url(self.update["url"])

    def on_close(self, event=None) -> None:
        if self.job:
            cancel_job(self.job["id"])
            self.job = None
        if self.timer is not None:
            try:
                self.timer.Stop()
            except Exception:  # noqa: BLE001
                pass
        self.dispatcher.ExitLoop()

    def show_update(self) -> None:
        self.update = check_update()
        if not self.update:
            return
        self.find("Update").Text = (
            f"🆕 Hay una versión nueva: <b>{self.update['version']}</b>. Descárgala e instálala: "
            "se actualizan Premiere y DaVinci juntos.")
        self.find("Update").Hidden = False
        self.find("Download").Hidden = not self.update.get("url")

    def run(self) -> None:
        try:
            self.timer = self.ui.Timer({"ID": "GotaPoll", "Interval": self.POLL_MS})
            # Probado en Resolve 21.2: el aviso del temporizador solo llega por
            # «On.Timeout» del despachador (no por «On[ID].Timeout»).
            self.dispatcher.On.Timeout = self._on_timeout
            self.timer.Start()
        except Exception:  # noqa: BLE001 - se espera bloqueando
            self.timer = None
        # El aviso se arma antes de mostrar la ventana: mostrar/ocultar controles
        # con la ventana ya abierta descuadra el acomodo en Resolve 21.2.
        try:
            self.show_update()
        except Exception:  # noqa: BLE001 - sin internet se sigue sin aviso
            pass
        self.win.Show()
        self.dispatcher.RunLoop()
        self.win.Hide()


def _resolve_globals():
    scope = globals()
    resolve = scope.get("resolve")
    fusion = scope.get("fusion")
    bmd = scope.get("bmd")
    if resolve is None:
        try:
            import DaVinciResolveScript as dvr  # type: ignore
            resolve = dvr.scriptapp("Resolve")
        except ImportError:
            resolve = None
    if fusion is None and resolve is not None:
        fusion = resolve.Fusion()
    return resolve, fusion, bmd


def main() -> None:
    resolve, fusion, bmd = _resolve_globals()
    if resolve is None or fusion is None or bmd is None:
        print("Abre este script desde DaVinci Resolve: Workspace › Scripts › Gota Creator Kit.")
        return
    existing = fusion.UIManager.FindWindow(WINDOW_ID)
    if existing:
        existing.Show()
        existing.Raise()
        return
    Panel(resolve, fusion, bmd).run()


if __name__ == "__main__":
    main()
