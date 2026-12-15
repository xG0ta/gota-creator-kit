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

CURRENT_VERSION = "3.3.18"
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
    "MinSilence": [(0.05, "0.05 s (muy agresivo)"), (0.1, "0.10 s"), (0.25, "0.25 s (cortes rápidos)"), (0.4, "0.40 s (recomendado)"), (0.6, "0.60 s"),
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
        if error.code == 404 and detail in (None, "Not Found"):
            raise GotaError("El motor instalado es de una versión anterior y no tiene esta "
                            "función. Instala la versión más reciente de Gota Creator Kit.")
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
            "La licencia guardada es de otro equipo. Escribe tu clave arriba y "
            "presiona «Activar»."
        )
    raise GotaError(
        "No hay una licencia vigente. Escribe tu clave arriba y presiona «Activar»."
    )


def activate_license(code: str) -> dict:
    """Activa la clave en el motor; Premiere y DaVinci usan la misma licencia."""
    code = (code or "").strip()
    if len(code) < 4:
        raise GotaError("Escribe o pega tu clave completa y presiona «Activar».")
    result = _request("POST", "/v4/license/activate",
                      {"code": code, "deviceId": device_id()}, timeout=60.0) or {}
    if not result.get("active"):
        raise GotaError("El servidor no activó esa clave. Revísala e inténtalo de nuevo.")
    return result


def license_text(data: dict) -> str:
    """Una línea con el estado de la licencia."""
    days = data.get("daysRemaining")
    left = "" if days is None else " · queda 1 día" if int(days) == 1 else f" · quedan {int(days)} días"
    if data.get("active"):
        if data.get("grace"):
            return f"🕒 Prueba gratis{left}"
        return f"✅ Licencia activa{' · sin vencimiento' if data.get('perpetual') else left}"
    if data.get("status") == "grace_expired":
        return "🔒 La prueba gratis terminó: escribe tu clave"
    return "🔒 Sin licencia vigente: escribe tu clave"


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

    # --- reels 9:16
    def _vertical_timeline(self, name: str):
        timeline = self.media_pool().CreateEmptyTimeline(self._unique_name(name))
        if not timeline:
            raise GotaError("Resolve no dejó crear la línea de tiempo nueva.")
        self.project().SetCurrentTimeline(timeline)
        ok = all(timeline.SetSetting(key, value) for key, value in (
            ("useCustomSettings", "1"),
            ("timelineResolutionWidth", str(REEL_W)),
            ("timelineResolutionHeight", str(REEL_H)),
        ))
        _safe_call(timeline, "SetSetting", "timelineInputResMismatchBehavior", "scaleToFit")
        if not ok or str(timeline.GetSetting("timelineResolutionHeight")) != str(REEL_H):
            raise GotaError("Resolve no dejó poner la línea de tiempo en 1080×1920. "
                            f"Se creó «{timeline.GetName()}» pero quedó horizontal.")
        while int(timeline.GetTrackCount("video") or 0) < 2:
            if not timeline.AddTrack("video"):
                break
        return timeline

    def _source_size(self, source: Source, result: dict) -> tuple[float, float]:
        width, height = float(result.get("sourceWidth") or 0), float(result.get("sourceHeight") or 0)
        if width <= 0 or height <= 0:
            text = str(source.media_item.GetClipProperty("Resolution") or "")
            match = re.match(r"\s*(\d+)\s*x\s*(\d+)", text)
            width, height = (float(match.group(1)), float(match.group(2))) if match else (1920.0, 1080.0)
        return width, height

    @staticmethod
    def _apply_transform(item, move: dict) -> bool:
        values = {
            "ZoomX": move["zoom"], "ZoomY": move["zoom"],
            "Pan": RESOLVE_PAN_PER_PIXEL * move["panX"], "Tilt": move["tilt"],
            "CropTop": move["cropTop"], "CropBottom": move["cropBottom"],
        }
        done = True
        for key, value in values.items():
            if key.startswith("Crop") and not value:
                continue
            done = bool(item.SetProperty(key, float(value))) and done
        return done

    @staticmethod
    def _fusion_follow(item, keys: list[tuple[float, dict]], piece_start: float, piece_end: float,
                       src_w: float, src_h: float) -> bool:
        """Seguimiento suave: el acercamiento (fijo) va en el Inspector y el paneo, animado,
        en un nodo Transform de Fusion (el Inspector no deja animar por la API).
        Probado en Resolve Studio 21.2 (render real):
        - Con comp.Lock() los cuadros clave (y hasta un tamaño fijo) NO salen en el render
          aunque GetInput los reporte: no se usa Lock.
        - La salida de Fusion es la imagen del archivo ajustada a la línea de tiempo; el
          Inspector se aplica DESPUÉS, por eso el acercamiento va ahí y llena el 1080×1920.
        - Center de Fusion va en fracciones del archivo, con Y hacia arriba.
        - La composición cuenta en cuadros DEL ARCHIVO desde 0 (se calcula con su rango)."""
        moves = [(seconds, reel_transform(crop, src_w, src_h)) for seconds, crop in keys]
        if not moves:
            return False
        zoom = max(move["zoom"] for _, move in moves)
        comp = _safe_call(item, "AddFusionComp")
        if not comp:
            return False
        media_in = comp.FindTool("MediaIn1")
        media_out = comp.FindTool("MediaOut1")
        if not media_in or not media_out:
            return False
        transform = comp.AddTool("Transform", 1, 0)
        if not transform:
            return False
        transform.ConnectInput("Input", media_in)
        media_out.ConnectInput("Input", transform)
        attrs = comp.GetAttrs() or {}
        first = float(attrs.get("COMPN_RenderStart", 0) or 0)
        last = float(attrs.get("COMPN_RenderEnd", first) or first)
        per_second = (last - first + 1) / max(1e-6, piece_end - piece_start)
        fit = min(REEL_W / src_w, REEL_H / src_h)
        image_w, image_h = src_w * fit * zoom, src_h * fit * zoom
        transform.AddModifier("Center", "XYPath")
        for seconds, move in moves:
            frame = first + round((seconds - piece_start) * per_second)
            transform.SetInput("Center", [0.5 + move["panX"] / image_w,
                                          0.5 - move["panY"] / image_h], frame)
        done = True
        for key in ("ZoomX", "ZoomY"):
            done = bool(item.SetProperty(key, float(zoom))) and done
        return done

    def build_reel(self, name: str, source: Source, start: float, end: float,
                   pieces: list[dict], result: dict) -> dict:
        """Línea de tiempo 1080×1920 nueva con el momento; la original no se toca."""
        timeline = self._vertical_timeline(name)
        media_pool = self.media_pool()
        fps = parse_fps(timeline.GetSetting("timelineFrameRate"), source.timeline_fps)
        base = int(timeline.GetStartFrame() or 0)
        src_w, src_h = self._source_size(source, result)
        ratio = source.clip_fps / fps

        def record(seconds: float) -> int:
            return base + int(round((seconds - start) * fps))

        def place(seconds_a: float, seconds_b: float, track: int, media_type: int):
            a, b = record(seconds_a), record(seconds_b)
            if b <= a:
                return None
            first = start * source.clip_fps
            placed = media_pool.AppendToTimeline([{
                "mediaPoolItem": source.media_item,
                "startFrame": first + (a - base) * ratio, "endFrame": first + (b - base) * ratio,
                "mediaType": media_type, "trackIndex": track, "recordFrame": a,
            }]) or []
            return placed[0] if placed else None

        if not place(start, end, 1, 2):
            raise GotaError(f"Resolve no colocó el audio en «{timeline.GetName()}».")
        tracks: dict[int, list] = {1: [], 2: []}
        problems, smooth_failed = 0, 0
        for piece in pieces:
            if piece["mode"] == "split":
                for track, crop, slot in zip((1, 2), piece["crops"], split_slots()):
                    item = place(piece["start"], piece["end"], track, 1)
                    if not item:
                        problems += 1
                        continue
                    tracks[track].append(item)
                    problems += not self._apply_transform(item, reel_transform(crop, src_w, src_h, slot))
                continue
            item = place(piece["start"], piece["end"], 1, 1)
            if not item:
                problems += 1
                continue
            tracks[1].append(item)
            if piece["mode"] == "smooth":
                if self._fusion_follow(item, piece["keys"], piece["start"], piece["end"], src_w, src_h):
                    continue
                smooth_failed += 1
                crop = median_crop([crop for _, crop in piece["keys"]])
            else:
                crop = piece["crop"]
            problems += not self._apply_transform(item, reel_transform(crop, src_w, src_h))
        # Con cuadros fraccionarios del archivo Resolve deja huecos de 1 cuadro: se cierran.
        for items in tracks.values():
            items.sort(key=lambda it: int(it.GetStart()))
            for before, after in zip(items, items[1:]):
                gap = int(after.GetStart()) - int(before.GetEnd())
                if 0 < gap <= 2:
                    before.SetRightOffset(float(before.GetRightOffset()) - gap, False, False)
        return {"name": timeline.GetName(), "pieces": len(pieces), "problems": problems,
                "smoothFailed": smooth_failed}

    # --- subtítulos
    def caption_pieces(self) -> tuple[list[dict], dict]:
        """Tramos con voz de la línea de tiempo actual: de la primera pista de audio con
        archivos (si no hay, la pista de video 1). Segundos del archivo y de la línea de tiempo."""
        timeline = self.timeline()
        fps = parse_fps(timeline.GetSetting("timelineFrameRate"), 30.0)
        base = int(timeline.GetStartFrame() or 0)
        tracks = [("audio", index) for index in range(1, int(timeline.GetTrackCount("audio") or 0) + 1)]
        tracks.append(("video", 1))
        for kind, index in tracks:
            if _safe_call(timeline, "GetIsTrackEnabled", kind, index) is False:
                continue
            pieces = []
            for item in timeline.GetItemListInTrack(kind, index) or []:
                media_item = item.GetMediaPoolItem() if item else None
                path = str(media_item.GetClipProperty("File Path") or "").strip() if media_item else ""
                if not path:
                    continue
                clip_fps = parse_fps(media_item.GetClipProperty("FPS"), fps)
                start, end = self._source_range(item, clip_fps, fps)
                if end - start <= 0.05:
                    continue
                pieces.append({"mediaPath": path, "startSeconds": round(start, 4),
                               "endSeconds": round(end, 4),
                               "timelineSeconds": round(max(0, int(item.GetStart()) - base) / fps, 4)})
            if pieces:
                width = int(float(timeline.GetSetting("timelineResolutionWidth") or 1920))
                height = int(float(timeline.GetSetting("timelineResolutionHeight") or 1080))
                return pieces, {"fps": fps, "width": width, "height": height,
                                "track": f"{'A' if kind == 'audio' else 'V'}{index}",
                                "timelineId": str(_safe_call(timeline, "GetUniqueId") or ""),
                                "name": timeline.GetName()}
        raise GotaError("Esta línea de tiempo no tiene clips con audio de un archivo. "
                        "Abre la línea de tiempo con tu video.")

    def _caption_folder(self):
        media_pool = self.media_pool()
        root = media_pool.GetRootFolder()
        for folder in root.GetSubFolderList() or []:
            if folder.GetName() == CAPTION_FOLDER:
                return folder
        return media_pool.AddSubFolder(root, CAPTION_FOLDER) or root

    def _import_captions(self, paths: list[str]) -> dict:
        """Importa los MOV en la carpeta «Gota Subtítulos» (sin repetir los que ya están)."""
        media_pool = self.media_pool()
        folder = self._caption_folder()
        found = {}
        for clip in folder.GetClipList() or []:
            found[str(clip.GetClipProperty("File Path") or "")] = clip
        missing = [path for path in dict.fromkeys(paths) if path not in found]
        if missing:
            current = _safe_call(media_pool, "GetCurrentFolder")
            media_pool.SetCurrentFolder(folder)
            try:
                for clip in media_pool.ImportMedia(missing) or []:
                    found[str(clip.GetClipProperty("File Path") or "")] = clip
            finally:
                if current:
                    media_pool.SetCurrentFolder(current)
        for path in paths:
            clip = found.get(path)
            if clip and str(clip.GetClipProperty("Alpha mode") or "") in ("", "None"):
                _safe_call(clip, "SetClipProperty", "Alpha mode", "Straight")
        return found

    def _caption_track(self, timeline) -> int:
        """La pista «Subtítulos (Gota)»; si ya existe se vacía, si no se agrega arriba."""
        for index in range(1, int(timeline.GetTrackCount("video") or 0) + 1):
            if str(_safe_call(timeline, "GetTrackName", "video", index) or "") == CAPTION_TRACK:
                items = list(timeline.GetItemListInTrack("video", index) or [])
                if items and not timeline.DeleteClips(items, False):
                    raise GotaError("Resolve no dejó quitar los subtítulos anteriores.")
                return index
        if not timeline.AddTrack("video"):
            raise GotaError("Resolve no dejó agregar una pista de video para los subtítulos.")
        index = int(timeline.GetTrackCount("video"))
        _safe_call(timeline, "SetTrackName", "video", index, CAPTION_TRACK)
        return index

    def place_captions(self, info: dict, lines: list[dict]) -> dict:
        timeline = self.timeline()
        if info.get("timelineId") and str(_safe_call(timeline, "GetUniqueId") or "") != info["timelineId"]:
            raise GotaError(f"Cambiaste de línea de tiempo. Vuelve a «{info.get('name')}» y "
                            "pon los subtítulos de nuevo (ya no tarda: quedó guardado).")
        fps = parse_fps(timeline.GetSetting("timelineFrameRate"), info["fps"])
        base = int(timeline.GetStartFrame() or 0)
        clips = self._import_captions([line["movPath"] for line in lines])
        track = self._caption_track(timeline)
        media_pool = self.media_pool()
        placed, missing = 0, 0
        for line, start, length in caption_slots(lines, fps):
            clip = clips.get(line["movPath"])
            if not clip:
                missing += 1
                continue
            clip_fps = parse_fps(clip.GetClipProperty("FPS"), fps)
            last = length * clip_fps / fps - (1 if END_FRAME_INCLUSIVE else 0)
            done = media_pool.AppendToTimeline([{
                "mediaPoolItem": clip, "startFrame": 0, "endFrame": last,
                "mediaType": 1, "trackIndex": track, "recordFrame": base + start,
            }]) or []
            if done:
                placed += 1
            else:
                missing += 1
        return {"placed": placed, "missing": missing, "track": track}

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


def silence_hint(result: dict) -> str:
    """Qué tan fuerte suenan el fondo y la voz del clip, para elegir el nivel."""
    info = result.get("diagnostics") or {}
    try:
        noise, voice = float(info["noiseReferenceDb"]), float(info["speechReferenceDb"])
        used = float(result["effectiveThresholdDb"])
    except (KeyError, TypeError, ValueError):
        return ""
    if info.get("automatic"):
        return (f" En este clip las partes bajas suenan a {noise:.0f} dB y la voz a {voice:.0f} dB.")
    text = (f" Nivel usado: {used:g} dB. En este clip las partes bajas suenan a {noise:.0f} dB "
            f"y la voz a {voice:.0f} dB.")
    if used > voice - 10:
        text += f" Ojo: ese nivel ya puede cortar palabras; baja a {voice - 12:.0f} dB o menos."
    return text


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


# ------------------------------------------------------------ reels 9:16
# Mismas cuentas que el reencuadre de Premiere (plugin/main.js: calculateMotion).
REEL_W, REEL_H = 1080, 1920
SPLIT_SEPARATOR_HALF = 8          # px: línea negra entre arriba y abajo
REEL_FOLLOW = [("cuts", "Por cortes (recomendado)"), ("smooth", "Seguimiento suave")]
REEL_PEOPLE = [("keep", "Quedarse con quien ya hablaba"),
               ("split", "Pantalla dividida (arriba y abajo)")]
FULL_CROP = {"centerX": 0.5, "centerY": 0.5, "width": 1.0, "height": 1.0}
MIN_PIECE_SECONDS = 0.3
# Medido en Resolve Studio 21.2 con línea de tiempo 1080×1920 (igual con proyecto 1080p o
# 4K, y con video 1080p o 720p): el video se ajusta a lo ancho; el zoom es alrededor del
# centro; «Pan» +1 mueve la imagen 1 px a la derecha (sin multiplicar por el zoom);
# «Tilt» +1 la SUBE (alto del video ajustado / 1920) px: 0.3164 con video 16:9 y 0.5625
# con video cuadrado (DJI 3840×3840, medido el 15-dic-2026; antes se usaba 0.3164 para
# todo y en la pantalla dividida quedaban franjas negras). CropTop/CropBottom van en
# píxeles de la imagen ajustada, antes del zoom (igual en 16:9 y cuadrado).
RESOLVE_PAN_PER_PIXEL = 1.0


# --------------------------------------------------------------- subtítulos
CAPTION_TRACK = "Subtítulos (Gota)"
CAPTION_FOLDER = "Gota Subtítulos"
# Mismos estilos rápidos que el panel de Premiere.
CAPTION_STYLES = [
    ("pop", "Gota Pop (palabra con brillo)", {
        "style": "gota-pop", "fontSize": 46, "textColor": "#FFFFFF", "strokeColor": "#072944",
        "strokeSize": 2, "shadowColor": "#001828", "shadowBlur": 8, "shadowOffset": 2,
        "glowColor": "#20B7FF"}),
    ("impact", "Impacto (palabra amarilla)", {
        "style": "impact", "fontSize": 52, "textColor": "#FFFFFF", "strokeColor": "#161616",
        "strokeSize": 1, "shadowColor": "#000000", "shadowBlur": 4, "shadowOffset": 2,
        "highlightColor": "#F5CC38"}),
    ("clean", "Limpio (sin animar palabras)", {
        "style": "minimal", "fontSize": 42, "textColor": "#FFFFFF", "strokeColor": "#000000",
        "strokeSize": 2, "shadowColor": "#000000", "shadowBlur": 5, "shadowOffset": 2}),
]
CAPTION_POSITIONS = [(70, "Abajo"), (82, "Muy abajo"), (55, "Al centro")]
CAPTION_LANGUAGES = [("es", "Español"), ("en", "Inglés"), ("auto", "Detectar solo")]


def caption_request(pieces: list[dict], style_key: str, position: int, language: str,
                    max_words: int, upper: bool, width: int, height: int, fps: float) -> dict:
    preset = next((values for key, _, values in CAPTION_STYLES if key == style_key), CAPTION_STYLES[0][2])
    style = dict(preset, font="Arial", case="upper" if upper else "original", alignment="center",
                 verticalPosition=int(position), frameWidth=int(width), frameHeight=int(height))
    return {"pieces": pieces, "language": language, "maxWords": int(max_words),
            "style": style, "fps": float(fps)}


def caption_slots(lines: list[dict], fps: float) -> list[tuple[dict, int, int]]:
    """(línea, cuadro de inicio, cuántos cuadros) sin que una línea pise a la siguiente.
    Los cuadros van desde el inicio de la línea de tiempo."""
    ordered = sorted(lines, key=lambda line: float(line["startSeconds"]))
    slots = []
    for index, line in enumerate(ordered):
        start = int(round(float(line["startSeconds"]) * fps))
        length = int(round(float(line["durationSeconds"]) * fps))
        if slots:
            start = max(start, slots[-1][1] + slots[-1][2])
        if index + 1 < len(ordered):
            following = int(round(float(ordered[index + 1]["startSeconds"]) * fps))
            length = min(length, following - start)
        if length >= 1:
            slots.append((line, start, length))
    return slots


def reel_request(source_path: str, start: float, end: float, people: str) -> dict:
    """Cuerpo de POST /v2/jobs para un momento."""
    return {
        "mediaPath": source_path, "sampleFps": 4.0, "sensitivity": "balanced", "framing": 1.2,
        # reels_fast nunca divide la pantalla; podcast_dynamic divide si hablan a la vez.
        "profile": "podcast_dynamic" if people == "split" else "reels_fast",
        "peopleMode": "auto" if people == "split" else "single",
        "startSeconds": max(0.0, start), "endSeconds": end,
    }


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def median_crop(frames: list[dict]) -> dict:
    return {key: _median([float(f[key]) for f in frames])
            for key in ("centerX", "centerY", "width", "height")}


def reel_transform(crop: dict, src_w: float, src_h: float,
                   slot: tuple[float, float] = (0, REEL_H)) -> dict:
    """Zoom y desplazamiento para que «crop» (rectángulo normalizado del archivo) llene
    «slot» (franja vertical de la línea de tiempo 1080×1920, en píxeles desde arriba).

    Supone que Resolve primero ajusta el video entero a lo ancho (escala «ajustar»), como
    Premiere. Devuelve zoom (1 = ajustado), panX/panY en píxeles de la línea de tiempo
    (centro de la imagen respecto al centro de la pantalla; Y hacia ABAJO) y cuánto hay
    que recortar arriba/abajo, en píxeles de la imagen ajustada antes del zoom.
    """
    fit = min(REEL_W / src_w, REEL_H / src_h)
    fitted_w, fitted_h = src_w * fit, src_h * fit
    top, bottom = slot
    slot_h = bottom - top
    width = min(1.0, max(0.05, float(crop["width"])))
    height = min(1.0, max(0.05, float(crop["height"])))
    zoom = max(REEL_W / (width * fitted_w), slot_h / (height * fitted_h),
               REEL_W / fitted_w, slot_h / fitted_h)
    image_w, image_h = fitted_w * zoom, fitted_h * zoom
    pan_x = (0.5 - float(crop["centerX"])) * image_w
    pan_x = max(-(image_w - REEL_W) / 2, min((image_w - REEL_W) / 2, pan_x))
    pan_y = (top + bottom) / 2 + (0.5 - float(crop["centerY"])) * image_h - REEL_H / 2
    # La imagen debe tapar toda su franja.
    pan_y = max(bottom - REEL_H / 2 - image_h / 2, min(top - REEL_H / 2 + image_h / 2, pan_y))
    image_top = REEL_H / 2 + pan_y - image_h / 2
    image_bottom = image_top + image_h
    return {
        "zoom": zoom, "panX": pan_x, "panY": pan_y,
        "tilt": -pan_y * REEL_H / fitted_h,
        "cropTop": max(0.0, (top - image_top) / zoom) if top > 0 else 0.0,
        "cropBottom": max(0.0, (image_bottom - bottom) / zoom) if bottom < REEL_H else 0.0,
    }


def split_slots() -> list[tuple[float, float]]:
    half = REEL_H / 2
    return [(0, half - SPLIT_SEPARATOR_HALF), (half + SPLIT_SEPARATOR_HALF, REEL_H)]


def _in_range(frames: list[dict], start: float, end: float) -> list[dict]:
    return [f for f in frames if start <= float(f["timeSeconds"]) < end]


def _subject_frames(keyframes: list[dict], start: float, end: float, subject) -> list[dict]:
    inside = _in_range(keyframes, start, end)
    own = [f for f in inside if subject is not None and f.get("subjectId") == subject]
    if own or inside:
        return own or inside
    if not keyframes:
        return []
    middle = (start + end) / 2
    return [min(keyframes, key=lambda f: abs(float(f["timeSeconds"]) - middle))]


def _split_crops(layout: list[dict], start: float, end: float):
    pairs = [f["subjects"][:2] for f in _in_range(layout, start, end)
             if len(f.get("subjects") or []) >= 2]
    if not pairs:
        return None
    return [median_crop([pair[0] for pair in pairs]), median_crop([pair[1] for pair in pairs])]


def _contiguous_shots(result: dict, start: float, end: float) -> list[dict]:
    shots = sorted((s for s in result.get("shots") or []
                    if float(s["endSeconds"]) > start and float(s["startSeconds"]) < end),
                   key=lambda s: float(s["startSeconds"]))
    if not shots:
        return [{"start": start, "end": end, "mode": "single", "subjectId": None}]
    plan = []
    for index, shot in enumerate(shots):
        plan.append({
            "start": start if index == 0 else float(shot["startSeconds"]),
            "end": end if index == len(shots) - 1 else float(shots[index + 1]["startSeconds"]),
            "mode": shot.get("mode") or "single", "subjectId": shot.get("subjectId"),
        })
    return [shot for shot in plan if shot["end"] > shot["start"]]


def _cut_subpieces(frames: list[dict], start: float, end: float) -> list[tuple[float, float, list]]:
    """Dentro de una toma, corta de nuevo si la cara se movió mucho (como Premiere:
    0.20 a lo ancho o 0.16 a lo alto, con al menos 0.75 s entre cortes)."""
    pieces, current, ref, since = [], [], None, start
    for frame in sorted(frames, key=lambda f: float(f["timeSeconds"])):
        time_ = float(frame["timeSeconds"])
        if ref is not None and time_ - since >= 0.75 and (
                abs(float(frame["centerX"]) - float(ref["centerX"])) > 0.20
                or abs(float(frame["centerY"]) - float(ref["centerY"])) > 0.16):
            pieces.append((since, time_, current))
            current, since = [], time_
        if not current:
            ref = frame
        current.append(frame)
    pieces.append((since, end, current or frames))
    return pieces


def _same_framing(a: dict, b: dict) -> bool:
    return all(abs(float(a[k]) - float(b[k])) < 0.02 for k in ("centerX", "centerY", "width", "height"))


def _smooth_keys(frames: list[dict], start: float, end: float) -> list[tuple[float, dict]]:
    """Promedio móvil (~1.25 s) de las caras y un punto cada 0.5 s; el zoom queda fijo
    para que no «respire»."""
    frames = sorted(frames, key=lambda f: float(f["timeSeconds"]))
    if not frames:
        return [(start, dict(FULL_CROP)), (end, dict(FULL_CROP))]
    size = {"width": _median([float(f["width"]) for f in frames]),
            "height": _median([float(f["height"]) for f in frames])}
    keys, next_time = [], start
    for index, frame in enumerate(frames):
        time_ = float(frame["timeSeconds"])
        if time_ < next_time and index != len(frames) - 1:
            continue
        window = frames[max(0, index - 2): index + 3]
        keys.append((max(start, min(end, time_)), dict(
            size, centerX=sum(float(f["centerX"]) for f in window) / len(window),
            centerY=sum(float(f["centerY"]) for f in window) / len(window))))
        next_time = time_ + 0.5
    if keys[0][0] > start:
        keys.insert(0, (start, dict(keys[0][1])))
    if keys[-1][0] < end:
        keys.append((end, dict(keys[-1][1])))
    return keys


def reel_pieces(result: dict, start: float, end: float, follow: str = "cuts",
                people: str = "keep") -> list[dict]:
    """Convierte el análisis de caras de un momento en las partes del reel (segundos del archivo).

    Cada parte: {"start", "end", "mode"} y
      - "single": "crop" fijo (encuadre por cortes);
      - "smooth": "keys" [(segundo, crop)] para seguir suave a quien habla;
      - "split":  "crops" [arriba, abajo] con dos personas a la vez.
    """
    keyframes = list(result.get("keyframes") or [])
    layout = list(result.get("layoutFrames") or [])
    pieces: list[dict] = []
    for shot in _contiguous_shots(result, start, end):
        if shot["mode"] == "split" and people == "split":
            crops = _split_crops(layout, shot["start"], shot["end"])
            if crops:
                pieces.append({"start": shot["start"], "end": shot["end"], "mode": "split",
                               "crops": crops})
                continue
        frames = _subject_frames(keyframes, shot["start"], shot["end"], shot["subjectId"])
        if follow == "smooth":
            if pieces and pieces[-1]["mode"] == "smooth":
                pieces[-1]["end"] = shot["end"]
                pieces[-1]["frames"].extend(frames)
            else:
                pieces.append({"start": shot["start"], "end": shot["end"], "mode": "smooth",
                               "frames": list(frames)})
            continue
        for sub_start, sub_end, sub_frames in _cut_subpieces(frames, shot["start"], shot["end"]):
            crop = median_crop(sub_frames) if sub_frames else dict(FULL_CROP)
            pieces.append({"start": sub_start, "end": sub_end, "mode": "single", "crop": crop})

    merged: list[dict] = []
    for piece in pieces:
        previous = merged[-1] if merged else None
        if previous and previous["mode"] == piece["mode"] == "single" and \
                _same_framing(previous["crop"], piece["crop"]):
            previous["end"] = piece["end"]
        elif previous and piece["end"] - piece["start"] < MIN_PIECE_SECONDS:
            previous["end"] = piece["end"]          # demasiado corta: la absorbe la anterior
            if previous["mode"] == piece["mode"] == "smooth":
                previous["frames"].extend(piece["frames"])
        else:
            merged.append(piece)
    if len(merged) > 1 and merged[0]["end"] - merged[0]["start"] < MIN_PIECE_SECONDS:
        merged[1]["start"] = merged[0]["start"]
        merged.pop(0)
    for piece in merged:
        if piece["mode"] == "smooth":
            frames = piece.pop("frames")
            piece["keys"] = _smooth_keys(_in_range(frames, piece["start"], piece["end"]) or frames,
                                         piece["start"], piece["end"])
    return merged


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
        self.reels = None        # {"queue", "made", "follow", "people", "source"}
        self.update = None
        self.timer = None
        self.win = self._build()

    # --- interfaz
    def _build(self):
        ui = self.ui
        label = lambda text, **extra: ui.Label(dict({"Text": text, "WordWrap": True}, **extra))
        win = self.dispatcher.AddWindow(
            {"ID": WINDOW_ID, "WindowTitle": f"Gota Creator Kit ☔ {CURRENT_VERSION}",
             "Geometry": [80, 60, 900, 820]},
            ui.VGroup({"Spacing": 6}, [
                label(f"<b>Gota Creator Kit ☔</b> para DaVinci Resolve · {CURRENT_VERSION}", Weight=0),
                label("", ID="Update", Weight=0, Hidden=True),
                ui.Button({"ID": "Download", "Text": "Descargar la actualización", "Weight": 0, "Hidden": True}),
                ui.HGroup({"Weight": 0}, [
                    label("Licencia", ID="License", Weight=3),
                    ui.LineEdit({"ID": "LicenseCode", "Weight": 3,
                                 "PlaceholderText": "Pega aquí tu clave"}),
                    ui.Button({"ID": "ActivateLicense", "Text": "Activar", "Weight": 1}),
                ]),
                ui.HGroup({"Weight": 0, "Spacing": 18}, [
                ui.VGroup({"Spacing": 6}, [
                label("<b>Quitar silencios</b>", Weight=0),
                label("Usa el clip seleccionado (o el que está bajo el cursor).",
                      Weight=0, MinimumSize=[300, 20]),
                label("Nivel considerado silencio", Weight=0),
                ui.HGroup({"Weight": 0}, [
                    ui.ComboBox({"ID": "ThresholdPreset", "Weight": 3}),
                    ui.DoubleSpinBox({"ID": "Threshold", "Weight": 1, "Minimum": -96, "Maximum": 0,
                                      "SingleStep": 1, "Decimals": 1, "Value": -42, "Suffix": " dB"}),
                ]),
                label("«Automático inteligente» reconoce la voz aunque haya ruido de fondo. Cualquier "
                      "otro nivel se usa tal cual: más cerca de 0 dB quita más.", Weight=0, MinimumSize=[300, 30],
                      StyleSheet="color: #888888; font-size: 10px;"),
                label("Duración mínima del silencio", Weight=0),
                ui.HGroup({"Weight": 0}, [
                    ui.ComboBox({"ID": "MinSilencePreset", "Weight": 3}),
                    ui.DoubleSpinBox({"ID": "MinSilence", "Weight": 1, "Minimum": 0.02, "Maximum": 5,
                                      "SingleStep": 0.01, "Decimals": 2, "Value": 0.4, "Suffix": " s"}),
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
                ui.VGap(0, 1),
                ]),
                ui.VGroup({"Spacing": 6}, [
                label("<b>Reels 9:16 (siguen a quien habla)</b>", Weight=0),
                label("Encuadre", Weight=0),
                ui.ComboBox({"ID": "ReelFollow", "Weight": 0}),
                label("Si hablan dos a la vez", Weight=0),
                ui.ComboBox({"ID": "ReelPeople", "Weight": 0}),
                ui.Button({"ID": "MakeReels", "Text": "Hacer reels 9:16 de los momentos",
                           "Weight": 0, "Enabled": False}),
                label("Crea una línea de tiempo vertical nueva por momento; la tuya no se toca. "
                      "«Por cortes» salta de una cara a otra como cambio de cámara; «Seguimiento "
                      "suave» se desliza (usa Fusion y tarda más en reproducir). Quién habla se "
                      "decide por el movimiento de la boca.",
                      Weight=0, MinimumSize=[300, 58], StyleSheet="color: #888888; font-size: 10px;"),
                label("<b>Subtítulos animados</b>", Weight=0),
                ui.HGroup({"Weight": 0}, [
                    ui.ComboBox({"ID": "CaptionStyle", "Weight": 3}),
                    ui.ComboBox({"ID": "CaptionPosition", "Weight": 2}),
                ]),
                ui.HGroup({"Weight": 0}, [
                    label("Palabras por línea"),
                    ui.SpinBox({"ID": "CaptionWords", "Minimum": 2, "Maximum": 16, "Value": 6}),
                    ui.ComboBox({"ID": "CaptionLanguage"}),
                ]),
                ui.CheckBox({"ID": "CaptionUpper", "Text": "En MAYÚSCULAS", "Checked": True, "Weight": 0}),
                ui.Button({"ID": "MakeCaptions", "Text": "Poner subtítulos en esta línea de tiempo",
                           "Weight": 0}),
                label("Escucha el audio de la línea de tiempo abierta (también un reel) y pone los "
                      "subtítulos en una pista nueva «Subtítulos (Gota)» arriba de todo. Si la "
                      "vuelves a usar, reemplaza los anteriores.",
                      Weight=0, MinimumSize=[300, 44], StyleSheet="color: #888888; font-size: 10px;"),
                ui.VGap(0, 1),
                ]),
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
            "MakeReels": self.on_make_reels, "MakeCaptions": self.on_make_captions,
            "Cancel": self.on_cancel, "Download": self.on_download,
            "ActivateLicense": self.on_activate_license,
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
        items["ReelFollow"].AddItems([text for _, text in REEL_FOLLOW])
        items["ReelPeople"].AddItems([text for _, text in REEL_PEOPLE])
        items["CaptionStyle"].AddItems([text for _, text, _ in CAPTION_STYLES])
        items["CaptionPosition"].AddItems([text for _, text in CAPTION_POSITIONS])
        items["CaptionLanguage"].AddItems([text for _, text in CAPTION_LANGUAGES])
        return win

    def _choice(self, element: str, options: list[tuple[str, str]]) -> str:
        index = int(self.find(element).CurrentIndex or 0)
        return options[index][0] if 0 <= index < len(options) else options[0][0]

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
        for element in ("AnalyzeSilences", "FindMoments", "MakeCaptions"):
            self.find(element).Enabled = not value
        for element, ready in (("BuildSilences", self.silences), ("MarkSilences", self.silences),
                               ("RemoveHere", self.silences),
                               ("MarkMoments", self.moments), ("BuildMoments", self.moments),
                               ("MakeReels", self.moments)):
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
            if self.job["kind"] == "reel":
                stage = self._reel_stage()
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
        self.reels = None
        self.busy(False)
        self.status(text)

    def _completed(self, job: dict, result: dict) -> None:
        source = job["source"]
        if job["kind"] == "reel":
            self._reel_done(result)
            return
        if job["kind"] == "captions":
            self._captions_done(source, result)
            return
        if job["kind"] == "silences":
            self.silences = (source, result)
            count = int(result.get("silenceCount", 0) or 0)
            if count:
                text = (f"Encontré {count} silencios en «{source.name}»: se quitan "
                        f"{clock(result.get('removedDurationSeconds', 0))} de "
                        f"{clock(result.get('durationSeconds', 0))}. Ahora márcalos, quítalos en esta "
                        f"línea de tiempo o crea una nueva sin ellos." + silence_hint(result))
            else:
                text = (f"No encontré silencios en «{source.name}» "
                        f"({clock(result.get('durationSeconds', 0))} analizados)."
                        + silence_hint(result) + " Prueba una duración mínima más corta "
                        "o un nivel más cercano a 0 dB.")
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

    # --- reels 9:16: un análisis de caras por momento, uno tras otro
    def on_make_reels(self) -> None:
        source, result = self.moments
        clips = list(result.get("clips") or [])
        if not clips:
            raise GotaError("No hay momentos. Primero «Buscar mejores momentos».")
        self.reels = {"queue": clips, "total": len(clips), "made": [], "notes": [],
                      "follow": self._choice("ReelFollow", REEL_FOLLOW),
                      "people": self._choice("ReelPeople", REEL_PEOPLE), "source": source}
        self._next_reel()

    def _reel_stage(self) -> str:
        reels = self.reels or {}
        number = reels.get("total", 0) - len(reels.get("queue", [])) + 1
        return f"Reel {number} de {reels.get('total', 0)}: buscando caras y quién habla…"

    def _next_reel(self) -> None:
        reels = self.reels
        if not reels["queue"]:
            self.reels = None
            lines = ["Listo, reels nuevos (1080×1920):"] + reels["made"] + reels["notes"]
            self._finish("\n".join(lines))
            return
        clip = reels["queue"][0]
        source = reels["source"]
        self.status(self._reel_stage())
        self._start("reel", "/v2/jobs", reel_request(
            source.path, float(clip["startSeconds"]), float(clip["endSeconds"]), reels["people"]),
            source)

    def _reel_done(self, result: dict) -> None:
        reels = self.reels
        if not reels:
            self._finish("Listo.")
            return
        clip = reels["queue"].pop(0)
        source = reels["source"]
        start, end = float(clip["startSeconds"]), float(clip["endSeconds"])
        pieces = reel_pieces(result, start, end, reels["follow"], reels["people"])
        name = f"Momento {clip.get('rank')} - {safe_name(moment_title(clip))} (Reel 9:16)"
        self.job = None
        try:
            done = self.bridge.build_reel(name, source, start, end, pieces, result)
        except GotaError as error:
            reels["notes"].append(f"⚠️ Momento {clip.get('rank')}: {error}")
        else:
            reels["made"].append(f"{done['name']} ({done['pieces']} partes)")
            if done["smoothFailed"]:
                reels["notes"].append(f"⚠️ «{done['name']}»: Fusion no aceptó el seguimiento "
                                      "suave; esas partes quedaron con encuadre fijo.")
            if done["problems"]:
                reels["notes"].append(f"⚠️ «{done['name']}»: {done['problems']} partes no "
                                      "quedaron bien encuadradas; revísalas.")
        if not result.get("keyframes"):
            reels["notes"].append(f"⚠️ Momento {clip.get('rank')}: no encontré caras; quedó centrado.")
        self._guard(self._next_reel)()

    # --- subtítulos
    def on_make_captions(self) -> None:
        pieces, info = self.bridge.caption_pieces()
        style = CAPTION_STYLES[max(0, min(len(CAPTION_STYLES) - 1,
                                          int(self.find("CaptionStyle").CurrentIndex or 0)))][0]
        position = self._choice("CaptionPosition", CAPTION_POSITIONS)
        self.status(f"Escuchando el audio de «{info['name']}» ({info['track']})… La primera vez "
                    "transcribe todo y puede tardar.")
        self._start("captions", "/v3/caption-jobs", caption_request(
            pieces, style, position, self._choice("CaptionLanguage", CAPTION_LANGUAGES),
            int(self.find("CaptionWords").Value), bool(self.find("CaptionUpper").Checked),
            info["width"], info["height"], info["fps"]), info)

    def _captions_done(self, info: dict, result: dict) -> None:
        lines = result.get("lines") or []
        self.job = None
        if not lines:
            self._finish("No escuché palabras en esta línea de tiempo. Revisa que el audio "
                         "tenga voz y el idioma elegido.")
            return
        self.status(f"Colocando {len(lines)} subtítulos…")
        done = self.bridge.place_captions(info, lines)
        text = (f"Listo: puse {done['placed']} subtítulos en la pista V{done['track']} "
                f"«{CAPTION_TRACK}».")
        if done["missing"]:
            text += f"\n⚠️ {done['missing']} no se pudieron colocar."
        self._finish(text)

    def on_cancel(self) -> None:
        self.reels = None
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

    def on_activate_license(self) -> None:
        self.status("Activando la clave…")
        result = activate_license(self.find("LicenseCode").Text)
        self.find("LicenseCode").Text = ""
        self.find("License").Text = license_text(result)
        self.status("Listo: la clave quedó activada en esta computadora. También sirve para "
                    "el panel de Premiere.")

    def show_license(self) -> None:
        try:
            data = _request("POST", "/v4/license/status", {"deviceId": device_id()}, timeout=5.0) or {}
            text = license_text(data)
        except GotaError as error:
            text = f"⚠️ {error}"
        self.find("License").Text = text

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
        try:
            self.show_license()
        except Exception:  # noqa: BLE001 - la licencia se vuelve a revisar al usar cada función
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
