"""Panel de DaVinci Resolve probado con una imitación de la API de Resolve."""
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from service import resolve_scripts

SCRIPT = Path(resolve_scripts.__file__).resolve().parent / "resolve" / "Gota Creator Kit.py"
spec = importlib.util.spec_from_file_location("gota_resolve_panel", SCRIPT)
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)


class TiltTests(unittest.TestCase):
    def test_tilt_depends_on_the_fitted_height(self):
        crop = {"centerX": 0.5, "centerY": 0.2, "width": 0.3, "height": 0.3}
        wide = panel.reel_transform(crop, 1920, 1080)
        square = panel.reel_transform(crop, 3840, 3840)
        # Medido en Resolve 21.2: Tilt +1 sube 0.3164 px (16:9) y 0.5625 px (cuadrado).
        self.assertAlmostEqual(-wide["tilt"] * 0.31640625, wide["panY"], places=6)
        self.assertAlmostEqual(-square["tilt"] * 0.5625, square["panY"], places=6)


class LicenseTests(unittest.TestCase):
    def test_texts(self):
        text = panel.license_text
        self.assertIn("sin vencimiento", text({"active": True, "perpetual": True}))
        self.assertIn("quedan 12 días", text({"active": True, "daysRemaining": 12}))
        self.assertIn("queda 1 día", text({"active": True, "grace": True, "daysRemaining": 1}))
        self.assertIn("terminó", text({"active": False, "status": "grace_expired", "daysRemaining": 0}))

    def test_activation_uses_the_premiere_device_id(self):
        calls = []
        def request(method, path, body=None, timeout=0):
            calls.append((path, body))
            return {"active": True, "perpetual": True}
        with patch.object(panel, "_request", request):
            panel.activate_license("  CLAVE1 ")
            with self.assertRaises(panel.GotaError):
                panel.activate_license(" ")
        self.assertEqual(calls, [("/v4/license/activate", {"code": "CLAVE1", "deviceId": panel.device_id()})])


class FakeMediaItem:
    def __init__(self, path="/videos/charla.mp4", fps="29.97"):
        self.props = {"File Path": path, "FPS": fps}

    def GetClipProperty(self, name=None):
        return self.props.get(name, "")


class FakeItem:
    # Como una cámara DJI: el archivo empieza en 0, pero su código de tiempo dice 16:25:03,
    # así que Resolve suma 59 103 s en GetSourceStartTime/GetSourceEndTime.
    CAMERA_TC_SECONDS = 59103.0

    def __init__(self, media, start=108000, source=(10.0, 70.0), name="charla.mp4", fps=29.97):
        self.media, self.start, self.source, self.name = media, start, source, name
        self.frames = (round(source[0] * fps), round(source[1] * fps))

    def GetMediaPoolItem(self):
        return self.media

    def GetName(self):
        return self.name

    def GetStart(self, subframe=False):
        return self.start

    def GetSourceStartTime(self):
        return self.CAMERA_TC_SECONDS + self.source[0]

    def GetSourceEndTime(self):
        return self.CAMERA_TC_SECONDS + self.source[1]

    def GetSourceStartFrame(self):
        return self.frames[0]

    def GetSourceEndFrame(self):
        return self.frames[1]


class FakeTimeline:
    def __init__(self, name, items=(), selected=()):
        self.name, self.items, self.selected = name, list(items), list(selected)
        self.markers = {}
        self.appended = []

    def GetName(self):
        return self.name

    def GetSetting(self, key):
        return {"timelineFrameRate": "30"}.get(key, "")

    def GetStartFrame(self):
        return 108000

    def GetSelectedClips(self):
        return self.selected

    def GetCurrentVideoItem(self):
        return None

    def GetTrackCount(self, kind):
        return 1 if kind == "video" else 0

    def GetItemListInTrack(self, kind, index):
        return self.items

    def GetMarkers(self):
        return dict(self.markers)

    def DeleteMarkerAtFrame(self, frame):
        return self.markers.pop(frame, None) is not None

    def AddMarker(self, frame, color, name, note, duration, custom=None):
        if frame in self.markers:
            return False
        self.markers[frame] = {"color": color, "name": name, "note": note,
                               "duration": duration, "customData": custom}
        return True


class FakeMediaPool:
    def __init__(self, project):
        self.project = project

    def CreateEmptyTimeline(self, name):
        timeline = FakeTimeline(name)
        self.project.timelines.append(timeline)
        return timeline

    def AppendToTimeline(self, infos):
        self.project.current.appended.extend(infos)
        return [object() for _ in infos]


class FakeProject:
    def __init__(self, timeline):
        self.timelines = [timeline]
        self.current = timeline
        self.pool = FakeMediaPool(self)

    def GetCurrentTimeline(self):
        return self.current

    def SetCurrentTimeline(self, timeline):
        self.current = timeline
        return True

    def GetMediaPool(self):
        return self.pool

    def GetTimelineCount(self):
        return len(self.timelines)

    def GetTimelineByIndex(self, index):
        return self.timelines[index - 1]


class FakeResolve:
    def __init__(self, project):
        self.project = project

    def GetProjectManager(self):
        return self

    def GetCurrentProject(self):
        return self.project


def make(selected=True):
    media = FakeMediaItem()
    item = FakeItem(media)
    timeline = FakeTimeline("Edición", [item], [item] if selected else [])
    project = FakeProject(timeline)
    return panel.ResolveBridge(FakeResolve(project)), project, timeline, media


class ResolvePanelTests(unittest.TestCase):
    def test_finds_selected_clip_with_file_and_source_range(self):
        bridge, _, _, _ = make()
        source = bridge.find_source()
        self.assertEqual(source.path, "/videos/charla.mp4")
        # Segundos dentro del archivo, no la hora de la cámara.
        self.assertAlmostEqual(source.source_start, 10.0, delta=0.02)
        self.assertAlmostEqual(source.source_end, 70.0, delta=0.02)
        self.assertAlmostEqual(source.clip_fps, 29.97)
        self.assertEqual(source.timeline_fps, 30.0)

    def test_falls_back_to_first_clip_on_track(self):
        bridge, _, _, _ = make(selected=False)
        self.assertEqual(bridge.find_source().path, "/videos/charla.mp4")

    def test_build_timeline_keeps_original_and_uses_source_frames(self):
        bridge, project, original, media = make()
        source = bridge.find_source()
        result = {"keptSegments": [
            {"startSeconds": 10.0, "endSeconds": 12.5},
            {"startSeconds": 12.52, "endSeconds": 12.55},  # muy corta: se descarta
            {"startSeconds": 14.0, "endSeconds": 20.0},
        ]}
        timeline, count = bridge.build_timeline("charla sin silencios (Gota)", source, panel.kept_ranges(result))
        self.assertEqual(count, 2)
        self.assertIsNot(timeline, original)
        self.assertEqual(original.appended, [])
        self.assertIs(project.current, timeline)
        self.assertEqual(timeline.appended[0], {"mediaPoolItem": media, "startFrame": 300, "endFrame": 375})
        self.assertEqual(timeline.appended[1]["startFrame"], round(14 * 29.97))

    def test_timeline_names_do_not_collide(self):
        bridge, _, _, _ = make()
        source = bridge.find_source()
        first, _ = bridge.build_timeline("Prueba", source, [(10, 11)])
        second, _ = bridge.build_timeline("Prueba", source, [(10, 11)])
        self.assertEqual((first.GetName(), second.GetName()), ("Prueba", "Prueba 2"))

    def test_silence_markers_land_on_timeline_and_replace_old_ones(self):
        bridge, _, timeline, _ = make()
        source = bridge.find_source()
        timeline.markers[5] = {"customData": "gota-silence:9", "name": "viejo"}
        timeline.markers[7] = {"customData": "", "name": "del usuario"}
        result = {"silences": [
            {"startSeconds": 12.0, "endSeconds": 13.0, "durationSeconds": 1.0},
            {"startSeconds": 80.0, "endSeconds": 81.0, "durationSeconds": 1.0},  # fuera del clip
        ]}
        added = bridge.add_markers(source, panel.silence_markers(result), panel.SILENCE_MARKER, "Red")
        self.assertEqual(added, 1)
        self.assertNotIn(5, timeline.markers)
        self.assertIn(7, timeline.markers)
        # 2 s después del inicio del clip (que empieza en el cuadro 0 de la línea de tiempo) a 30 fps.
        self.assertEqual(timeline.markers[60]["duration"], 30)
        self.assertEqual(timeline.markers[60]["color"], "Red")

    def test_old_resolve_without_source_frames_uses_left_offset_in_timeline_frames(self):
        class OldItem:
            def GetLeftOffset(self):
                return 300  # cuadros de la línea de tiempo (30 fps) = 10 s

            def GetDuration(self):
                return 1800

        start, end = panel.ResolveBridge._source_range(OldItem(), 29.97, 30.0)
        self.assertEqual((start, end), (10.0, 70.0))

    def test_silence_presets_match_premiere_defaults(self):
        for field, default in panel.SILENCE_DEFAULTS.items():
            values = [value for value, _ in panel.SILENCE_PRESETS[field]]
            self.assertIn(default, values)
            self.assertIsNone(values[-1])

    def test_moment_markers_and_titles(self):
        result = {"clips": [{"rank": 1, "startSeconds": 20, "endSeconds": 50, "line1": "EL GANCHO",
                             "line2": "DEL VIDEO", "reason": "Arranca fuerte", "score": 8.5}]}
        entry = panel.moment_markers(result)[0]
        self.assertEqual(entry["name"], "Momento 1 (Gota): EL GANCHO DEL VIDEO")
        self.assertIn("Arranca fuerte", entry["note"])
        self.assertEqual(panel.safe_name('a/b:c "d"'), "a b c d")

    def test_device_id_matches_premiere_fallback_format(self):
        self.assertRegex(panel.device_id(), r"^gck-[a-z0-9-]+$")

    def test_versions_compare_numerically(self):
        self.assertGreater(panel._version_tuple("3.3.10"), panel._version_tuple("3.3.9"))


class InPlaceItem:
    """Parte de un clip en una pista, con lo mínimo de Resolve 21.1+."""

    def __init__(self, timeline, kind, track, media, start, end, source_first, ratio):
        self.timeline, self.kind, self.track, self.media = timeline, kind, track, media
        self.start, self.end, self.source_first, self.ratio = start, end, source_first, ratio
        self.linked, self.attributes = [], None
        self.right = 100  # cuadros que sobran del archivo a la derecha

    def GetMediaPoolItem(self): return self.media
    def GetName(self): return "charla.mp4"
    def GetStart(self, subframe=False): return self.start
    def GetEnd(self, subframe=False): return self.end
    def GetTrackTypeAndIndex(self): return [self.kind, self.track]
    def GetSourceStartFrame(self): return self.source_first
    def GetSourceEndFrame(self): return self.source_first + (self.end - self.start) * self.ratio
    def GetLinkedItems(self): return list(self.linked)
    def GetRightOffset(self): return self.right

    def SetRightOffset(self, offset, subframe=False, linked=True):
        self.end -= int(round(offset - self.right))
        self.right = offset
        return True

    def CopyAttributes(self, targets, options):
        for target in targets:
            target.attributes = options
        return True


class InPlaceTimeline(FakeTimeline):
    def __init__(self):
        super().__init__("Edición")
        self.tracks = {}
        self.copies = []

    def GetUniqueId(self): return "tl-1"
    def GetStartFrame(self): return 86400
    def GetSetting(self, key): return {"timelineFrameRate": "24"}.get(key, "")
    def GetTrackCount(self, kind): return 2 if kind == "video" else 2
    def GetItemListInTrack(self, kind, index):
        return sorted(self.tracks.get((kind, index), []), key=lambda item: item.start)

    def DuplicateTimeline(self, name):
        self.copies.append(name)
        return FakeTimeline(name)

    def SetClipsLinked(self, items, linked):
        for item in items:
            item.linked = [other for other in items if other is not item]
        return True

    def DeleteClips(self, items, ripple=False):
        """Ripple de Resolve: quita ese rango en TODAS las pistas y recorre lo de después."""
        start, end = items[0].start, items[0].end
        for item in items:
            self.tracks[(item.kind, item.track)].remove(item)
        span = end - start
        for track in self.tracks.values():
            for other in list(track):
                if other.end <= start:
                    continue
                if other.start >= end:
                    other.start -= span; other.end -= span
                elif other.start >= start and other.end <= end:
                    track.remove(other)
                else:  # cruza el silencio: pierde lo que estaba encima
                    inside = min(end, other.end) - max(start, other.start)
                    length = other.end - other.start - inside
                    other.start = min(other.start, start)
                    other.end = other.start + length
        return True


class InPlacePool:
    def __init__(self, timeline):
        self.timeline = timeline
        self.infos = []

    def AppendToTimeline(self, infos):
        placed = []
        for info in infos:
            kind = "video" if info["mediaType"] == 1 else "audio"
            ratio = 30 / 24
            # Resolve trunca los cuadros fraccionarios del archivo: la parte sale 1 cuadro corta.
            length = int((int(info["endFrame"]) - int(info["startFrame"])) / ratio)
            item = InPlaceItem(self.timeline, kind, info["trackIndex"], info["mediaPoolItem"],
                               info["recordFrame"], info["recordFrame"] + length, info["startFrame"], ratio)
            self.timeline.tracks.setdefault((kind, info["trackIndex"]), []).append(item)
            placed.append(item)
            self.infos.append(info)
        return placed


def make_in_place():
    media = FakeMediaItem(fps="30")
    timeline = InPlaceTimeline()
    S = 86400
    video = InPlaceItem(timeline, "video", 1, media, S, S + 480, 0, 30 / 24)
    audio = InPlaceItem(timeline, "audio", 1, media, S, S + 480, 0, 30 / 24)
    video.linked, audio.linked = [audio], [video]
    music = InPlaceItem(timeline, "audio", 2, media, S + 700, S + 772, 0, 30 / 24)
    title = InPlaceItem(timeline, "video", 2, None, S + 200, S + 260, 0, 1)
    timeline.tracks = {("video", 1): [video], ("audio", 1): [audio], ("audio", 2): [music],
                       ("video", 2): [title]}
    timeline.selected = [video]
    project = FakeProject(timeline)
    project.pool = InPlacePool(timeline)
    bridge = panel.ResolveBridge(FakeResolve(project))
    return bridge, project, timeline, (video, audio, music, title)


class InPlaceTests(unittest.TestCase):
    KEPT = [(0, 4.16), (6.86, 12.16), (13.86, 20.0)]

    def test_plan_cuts_covers_clip_without_gaps(self):
        bridge, _, _, _ = make_in_place()
        source = bridge.find_source()
        segments = panel.plan_cuts(source, self.KEPT)
        S = 86400
        self.assertEqual(segments, [(S, S + 100, True), (S + 100, S + 165, False),
                                    (S + 165, S + 292, True), (S + 292, S + 333, False),
                                    (S + 333, S + 480, True)])
        self.assertEqual(panel.plan_cuts(source, [(0, 20)]), [(S, S + 480, True)])
        # Silencio al principio y al final.
        self.assertEqual(panel.plan_cuts(source, [(1, 19)]),
                         [(S, S + 24, False), (S + 24, S + 456, True), (S + 456, S + 480, False)])

    def test_removes_silences_and_ripples_other_tracks(self):
        bridge, project, timeline, (video, audio, music, title) = make_in_place()
        source = bridge.find_source()
        done = bridge.remove_in_place(source, self.KEPT)
        S = 86400
        spans = lambda kind, index: [(i.start - S, i.end - S) for i in timeline.GetItemListInTrack(kind, index)]
        self.assertEqual(done["cuts"], 2)
        self.assertEqual(done["removedFrames"], 106)
        self.assertEqual(done["backup"], "Edición (antes de Gota)")
        self.assertIs(project.current, timeline)
        self.assertEqual(spans("video", 1), [(0, 100), (100, 227), (227, 374)])
        self.assertEqual(spans("audio", 1), [(0, 100), (100, 227), (227, 374)])
        self.assertEqual(spans("audio", 2), [(594, 666)])      # música: −106
        self.assertEqual(spans("video", 2), [(135, 195)])      # título: solo −65 (está antes del 2.º)
        pieces = timeline.GetItemListInTrack("video", 1)
        self.assertEqual(pieces[1].attributes["allVideoAttributes"], True)
        self.assertEqual(len(pieces[1].linked), 1)
        self.assertEqual(pieces[1].linked[0].kind, "audio")
        # Cuadros del archivo fraccionarios, del mismo archivo, en su pista.
        info = project.pool.infos[0]
        self.assertEqual((info["mediaType"], info["trackIndex"], info["recordFrame"]), (1, 1, S + 100))
        self.assertAlmostEqual(info["startFrame"], 125.0)
        self.assertAlmostEqual(info["endFrame"], 206.25)

    def test_refuses_when_clip_changed_after_analysis(self):
        bridge, _, _, (video, _, _, _) = make_in_place()
        source = bridge.find_source()
        video.end -= 10
        with self.assertRaisesRegex(panel.GotaError, "cambió"):
            bridge.remove_in_place(source, self.KEPT)

    def test_refuses_speed_changes_and_nothing_to_cut(self):
        bridge, _, timeline, _ = make_in_place()
        source = bridge.find_source()
        with self.assertRaisesRegex(panel.GotaError, "No hay silencios"):
            bridge.remove_in_place(source, [(0, 20)])
        source.source_end = 10.0  # 10 s del archivo en 20 s de línea de tiempo = cámara lenta
        with self.assertRaisesRegex(panel.GotaError, "velocidad"):
            bridge.remove_in_place(source, self.KEPT)
        self.assertEqual(timeline.copies, [])  # sin copia: no se tocó nada


def kf(t, x, subject, y=0.4, w=0.3, h=0.6):
    return {"timeSeconds": t, "centerX": x, "centerY": y, "width": w, "height": h,
            "subjectId": subject, "confidence": 0.9, "mouthActivity": 0.05}


def two_people_result(split_shot=False):
    keyframes = [kf(10 + i * 0.25, 0.3, "a") for i in range(16)]          # 10–14 s: A (izquierda)
    keyframes += [kf(14 + i * 0.25, 0.7, "b") for i in range(16)]         # 14–18 s: B (derecha)
    left, right = kf(0, 0.3, "a"), kf(0, 0.7, "b")
    layout = [{"timeSeconds": 10 + i * 0.25, "mode": "split", "speakerId": "a",
               "subjects": [left, right]} for i in range(32)]
    shots = [{"startSeconds": 10.0, "endSeconds": 14.0, "mode": "single", "subjectId": "a"},
             {"startSeconds": 14.0, "endSeconds": 18.0,
              "mode": "split" if split_shot else "single", "subjectId": "b"}]
    return {"sourceWidth": 1920, "sourceHeight": 1080, "keyframes": keyframes,
            "layoutFrames": layout, "shots": shots}


class ReelFramingTests(unittest.TestCase):
    def test_request_profiles(self):
        keep = panel.reel_request("/v.mp4", 10, 20, "keep")
        split = panel.reel_request("/v.mp4", 10, 20, "split")
        self.assertEqual((keep["profile"], keep["peopleMode"]), ("reels_fast", "single"))
        self.assertEqual((split["profile"], split["peopleMode"]), ("podcast_dynamic", "auto"))
        self.assertEqual((keep["startSeconds"], keep["endSeconds"]), (10, 20))

    def test_transform_matches_premiere_and_covers_the_frame(self):
        # Premiere: escala = max(1080/(w*1080), 1920/(h*607.5)) con video 1920x1080 ajustado.
        move = panel.reel_transform({"centerX": 0.5, "centerY": 0.5, "width": 0.3, "height": 0.6},
                                    1920, 1080)
        self.assertAlmostEqual(move["zoom"], max(1 / 0.3, 1920 / (0.6 * 607.5)))
        self.assertAlmostEqual(move["panX"], 0)
        left = panel.reel_transform({"centerX": 0.2, "centerY": 0.5, "width": 0.3, "height": 0.6},
                                    1920, 1080)
        self.assertGreater(left["panX"], 0)        # la cara de la izquierda se trae al centro
        edge = panel.reel_transform({"centerX": 0.0, "centerY": 0.0, "width": 0.3, "height": 0.6},
                                    1920, 1080)
        image_w, image_h = 1920 * 0.5625 * edge["zoom"], 1080 * 0.5625 * edge["zoom"]
        self.assertLessEqual(abs(edge["panX"]), (image_w - 1080) / 2 + 1e-6)   # sin bordes negros
        self.assertLessEqual(abs(edge["panY"]), (image_h - 1920) / 2 + 1e-6)

    def test_split_slots_crop_to_their_half(self):
        top, bottom = panel.split_slots()
        crop = {"centerX": 0.3, "centerY": 0.4, "width": 0.4, "height": 0.7}
        up = panel.reel_transform(crop, 1920, 1080, top)
        down = panel.reel_transform(crop, 1920, 1080, bottom)
        self.assertEqual(up["cropTop"], 0)
        self.assertGreater(up["cropBottom"], 0)
        self.assertEqual(down["cropBottom"], 0)
        self.assertGreater(down["cropTop"], 0)
        image_h = 1080 * 0.5625 * up["zoom"]
        visible_bottom = 960 + up["panY"] + image_h / 2 - up["cropBottom"] * up["zoom"]
        self.assertAlmostEqual(visible_bottom, top[1])

    def test_cuts_jump_between_speakers(self):
        pieces = panel.reel_pieces(two_people_result(), 10, 18, "cuts", "keep")
        self.assertEqual([p["mode"] for p in pieces], ["single", "single"])
        self.assertEqual([(p["start"], p["end"]) for p in pieces], [(10, 14.0), (14.0, 18)])
        self.assertAlmostEqual(pieces[0]["crop"]["centerX"], 0.3)
        self.assertAlmostEqual(pieces[1]["crop"]["centerX"], 0.7)

    def test_split_only_when_chosen(self):
        result = two_people_result(split_shot=True)
        split = panel.reel_pieces(result, 10, 18, "cuts", "split")
        self.assertEqual([p["mode"] for p in split], ["single", "split"])
        self.assertEqual([c["centerX"] for c in split[1]["crops"]], [0.3, 0.7])
        keep = panel.reel_pieces(result, 10, 18, "cuts", "keep")
        self.assertEqual([p["mode"] for p in keep], ["single", "single"])

    def test_smooth_is_one_gliding_piece_with_fixed_zoom(self):
        pieces = panel.reel_pieces(two_people_result(), 10, 18, "smooth", "keep")
        self.assertEqual(len(pieces), 1)
        keys = pieces[0]["keys"]
        self.assertEqual((keys[0][0], keys[-1][0]), (10, 18))
        xs = [crop["centerX"] for _, crop in keys]
        self.assertAlmostEqual(xs[0], 0.3)
        self.assertAlmostEqual(xs[-1], 0.7)
        self.assertTrue(any(0.3 < x < 0.7 for x in xs))           # pasa por en medio: se desliza
        self.assertEqual(len({round(crop["width"], 6) for _, crop in keys}), 1)

    def test_no_faces_centers_the_video(self):
        pieces = panel.reel_pieces({"keyframes": [], "shots": []}, 5, 9, "cuts", "keep")
        self.assertEqual(len(pieces), 1)
        self.assertEqual(pieces[0]["crop"], panel.FULL_CROP)

    def test_tiny_pieces_are_absorbed(self):
        result = two_people_result()
        result["shots"].insert(1, {"startSeconds": 13.9, "endSeconds": 14.0, "mode": "single",
                                   "subjectId": "b"})
        pieces = panel.reel_pieces(result, 10, 18, "cuts", "keep")
        self.assertTrue(all(p["end"] - p["start"] >= panel.MIN_PIECE_SECONDS for p in pieces))
        self.assertEqual((pieces[0]["start"], pieces[-1]["end"]), (10, 18))


class ReelItem:
    def __init__(self, info, timeline):
        self.info, self.timeline = info, timeline
        self.start = int(info["recordFrame"])
        length = (float(info["endFrame"]) - float(info["startFrame"])) / timeline.pool.ratio
        self.end = self.start + int(length)          # Resolve trunca: puede dejar hueco
        self.right = 0.0
        self.props = {}

    def GetStart(self, subframe=False):
        return self.start

    def GetEnd(self, subframe=False):
        return self.end

    def GetRightOffset(self):
        return self.right

    def SetRightOffset(self, value, *_):
        self.end += int(round(self.right - value))
        self.right = value
        return True

    def SetProperty(self, key, value):
        self.props[key] = value
        return True

    def AddFusionComp(self):
        return None                                   # como si Fusion no respondiera


class ReelTimeline:
    def __init__(self, name, pool):
        self.name, self.pool = name, pool
        self.settings = {"timelineFrameRate": "24", "timelineResolutionWidth": "1920",
                         "timelineResolutionHeight": "1080"}
        self.video_tracks = 1
        self.items = []

    def GetName(self):
        return self.name

    def SetSetting(self, key, value):
        self.settings[key] = value
        return True

    def GetSetting(self, key=None):
        return self.settings.get(key, "")

    def GetStartFrame(self):
        return 86400

    def GetTrackCount(self, kind):
        return self.video_tracks if kind == "video" else 1

    def AddTrack(self, kind, *_):
        self.video_tracks += 1
        return True


class ReelPool:
    ratio = 30 / 24

    def __init__(self):
        self.timelines = []

    def CreateEmptyTimeline(self, name):
        timeline = ReelTimeline(name, self)
        self.timelines.append(timeline)
        return timeline

    def AppendToTimeline(self, infos):
        timeline = self.timelines[-1]
        placed = [ReelItem(info, timeline) for info in infos]
        timeline.items.extend(placed)
        return placed


class ReelProject:
    def __init__(self, pool):
        self.pool = pool

    def GetMediaPool(self):
        return self.pool

    def GetTimelineCount(self):
        return len(self.pool.timelines)

    def GetTimelineByIndex(self, index):
        return self.pool.timelines[index - 1]

    def SetCurrentTimeline(self, timeline):
        return True


class ReelResolve:
    def __init__(self, project):
        self.project = project

    def GetProjectManager(self):
        return self

    def GetCurrentProject(self):
        return self.project


class BuildReelTests(unittest.TestCase):
    def setUp(self):
        self.pool = ReelPool()
        self.bridge = panel.ResolveBridge(ReelResolve(ReelProject(self.pool)))
        media = FakeMediaItem(fps="30")
        self.source = panel.Source(FakeItem(media), media, "/videos/charla.mp4", 0, 60,
                                   108000, 30.0, 24.0, 86400)

    def test_vertical_timeline_with_audio_once_and_split_on_two_tracks(self):
        result = two_people_result(split_shot=True)
        pieces = panel.reel_pieces(result, 10, 18, "cuts", "split")
        done = self.bridge.build_reel("Momento 1 - Hola (Reel 9:16)", self.source, 10, 18, pieces, result)
        timeline = self.pool.timelines[-1]
        self.assertEqual((timeline.settings["timelineResolutionWidth"],
                          timeline.settings["timelineResolutionHeight"]), ("1080", "1920"))
        audio = [i for i in timeline.items if i.info["mediaType"] == 2]
        video = [i for i in timeline.items if i.info["mediaType"] == 1]
        self.assertEqual(len(audio), 1)
        self.assertEqual((audio[0].info["startFrame"], audio[0].info["endFrame"]), (300, 540))
        self.assertEqual([i.info["trackIndex"] for i in video], [1, 1, 2])
        self.assertEqual(done["problems"], 0)
        self.assertGreater(video[1].props["CropBottom"], 0)        # arriba: se recorta abajo
        self.assertGreater(video[2].props["CropTop"], 0)           # abajo: se recorta arriba
        self.assertEqual(video[0].end, video[1].start)             # sin huecos de 1 cuadro
        self.assertEqual(video[1].end, 86400 + 8 * 24)

    def test_smooth_falls_back_to_fixed_framing_when_fusion_fails(self):
        result = two_people_result()
        pieces = panel.reel_pieces(result, 10, 18, "smooth", "keep")
        done = self.bridge.build_reel("Reel", self.source, 10, 18, pieces, result)
        self.assertEqual(done["smoothFailed"], 1)
        video = [i for i in self.pool.timelines[-1].items if i.info["mediaType"] == 1]
        self.assertIn("ZoomX", video[0].props)


    def test_smooth_pans_in_fusion_without_lock_and_zooms_in_inspector(self):
        class Tool:
            def __init__(self):
                self.keys, self.links = [], []

            def ConnectInput(self, name, tool):
                self.links.append(name)

            def AddModifier(self, name, kind):
                return True

            def SetInput(self, name, value, frame=None):
                self.keys.append((name, value, frame))

        class Comp:
            locked = False

            def __init__(self):
                self.tools = {"MediaIn1": Tool(), "MediaOut1": Tool()}

            def Lock(self):
                Comp.locked = True

            def FindTool(self, name):
                return self.tools.get(name)

            def AddTool(self, kind, *_):
                self.tools["Transform"] = Tool()
                return self.tools["Transform"]

            def GetAttrs(self):
                return {"COMPN_RenderStart": 0, "COMPN_RenderEnd": 239}   # 8 s a 30 fps

        comps = []
        original = ReelItem.AddFusionComp
        ReelItem.AddFusionComp = lambda item: comps.append(Comp()) or comps[-1]
        try:
            result = two_people_result()
            pieces = panel.reel_pieces(result, 10, 18, "smooth", "keep")
            done = self.bridge.build_reel("Reel", self.source, 10, 18, pieces, result)
        finally:
            ReelItem.AddFusionComp = original
        self.assertEqual(done["smoothFailed"], 0)
        self.assertFalse(Comp.locked)                   # con Lock el render ignora los cuadros clave
        video = [i for i in self.pool.timelines[-1].items if i.info["mediaType"] == 1]
        self.assertGreater(video[0].props["ZoomX"], 1)
        self.assertNotIn("Pan", video[0].props)
        keys = comps[0].tools["Transform"].keys
        self.assertEqual({k[0] for k in keys}, {"Center"})
        self.assertEqual((keys[0][2], keys[-1][2]), (0, 240))
        self.assertGreater(keys[0][1][0], 0.5)          # A (izquierda): la imagen va a la derecha
        self.assertLess(keys[-1][1][0], 0.5)             # B (derecha): la imagen va a la izquierda

class InstallScriptTests(unittest.TestCase):
    def test_copies_only_when_resolve_exists_and_updates_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            self.assertEqual(resolve_scripts.install_resolve_script(home=home, platform="darwin"), "no-resolve")
            root = home / "Library/Application Support/Blackmagic Design/DaVinci Resolve"
            root.mkdir(parents=True)
            self.assertEqual(resolve_scripts.install_resolve_script(home=home, platform="darwin"), "installed")
            target = root / "Fusion/Scripts/Utility/Gota Creator Kit.py"
            self.assertEqual(target.read_bytes(), SCRIPT.read_bytes())
            self.assertEqual(resolve_scripts.install_resolve_script(home=home, platform="darwin"), "current")
            target.write_text("viejo", encoding="utf-8")
            self.assertEqual(resolve_scripts.install_resolve_script(home=home, platform="darwin"), "installed")

    def test_windows_folder(self):
        dirs = resolve_scripts.resolve_support_dirs(appdata=r"C:\Users\x\AppData\Roaming", platform="win32")
        self.assertTrue(str(dirs[1]).endswith("Utility"))
        self.assertIn("Support", dirs[1].parts)


if __name__ == "__main__":
    unittest.main()


class CaptionClip:
    def __init__(self, path):
        self.props = {"File Path": path, "FPS": "30", "Alpha mode": "None"}

    def GetClipProperty(self, name=None):
        return self.props.get(name, "")

    def SetClipProperty(self, name, value):
        self.props[name] = value
        return True


class CaptionFolder:
    def __init__(self, name, clips=()):
        self.name, self.clips, self.subs = name, list(clips), []

    def GetName(self):
        return self.name

    def GetSubFolderList(self):
        return self.subs

    def GetClipList(self):
        return self.clips


class CaptionTimeline:
    def __init__(self, audio_items, tracks=("V1",)):
        self.audio_items = audio_items
        self.tracks = {index + 1: {"name": name, "items": []} for index, name in enumerate(tracks)}
        self.deleted = []

    def GetName(self):
        return "Entrevista"

    def GetUniqueId(self):
        return "tl-1"

    def GetSetting(self, key):
        return {"timelineFrameRate": "30", "timelineResolutionWidth": "1080",
                "timelineResolutionHeight": "1920"}.get(key, "")

    def GetStartFrame(self):
        return 108000

    def GetTrackCount(self, kind):
        return len(self.tracks) if kind == "video" else 2

    def GetItemListInTrack(self, kind, index):
        if kind == "audio":
            return self.audio_items if index == 2 else []
        return list(self.tracks[index]["items"])

    def GetTrackName(self, kind, index):
        return self.tracks[index]["name"]

    def SetTrackName(self, kind, index, name):
        self.tracks[index]["name"] = name
        return True

    def AddTrack(self, kind):
        self.tracks[len(self.tracks) + 1] = {"name": f"V{len(self.tracks) + 1}", "items": []}
        return True

    def DeleteClips(self, items, ripple):
        self.deleted.extend(items)
        for track in self.tracks.values():
            track["items"] = [item for item in track["items"] if item not in items]
        return True


class CaptionPool:
    def __init__(self, timeline, existing=()):
        self.timeline = timeline
        self.root = CaptionFolder("Master")
        self.current = self.root
        self.imported = []
        self.appended = []
        if existing:
            self.root.subs.append(CaptionFolder(panel.CAPTION_FOLDER, [CaptionClip(p) for p in existing]))

    def GetRootFolder(self):
        return self.root

    def AddSubFolder(self, parent, name):
        folder = CaptionFolder(name)
        parent.subs.append(folder)
        return folder

    def GetCurrentFolder(self):
        return self.current

    def SetCurrentFolder(self, folder):
        self.current = folder
        return True

    def ImportMedia(self, paths):
        self.imported.extend(paths)
        clips = [CaptionClip(path) for path in paths]
        self.current.clips.extend(clips)
        return list(reversed(clips))   # Resolve no promete el orden

    def AppendToTimeline(self, infos):
        self.appended.extend(infos)
        for info in infos:
            self.timeline.tracks[info["trackIndex"]]["items"].append(info)
        return [object() for _ in infos]


class CaptionTests(unittest.TestCase):
    def bridge(self, timeline, pool):
        project = FakeProject(timeline)
        project.pool = pool
        return panel.ResolveBridge(FakeResolve(project))

    def test_pieces_come_from_first_audio_track_with_files_in_file_and_timeline_seconds(self):
        media = FakeMediaItem("/videos/charla.mp4", "30")
        items = [FakeItem(media, start=108000, source=(10.0, 20.0), fps=30),
                 FakeItem(media, start=108300, source=(25.0, 31.0), fps=30)]
        timeline = CaptionTimeline(items)
        pieces, info = self.bridge(timeline, CaptionPool(timeline)).caption_pieces()
        self.assertEqual(pieces, [
            {"mediaPath": "/videos/charla.mp4", "startSeconds": 10.0, "endSeconds": 20.0, "timelineSeconds": 0.0},
            {"mediaPath": "/videos/charla.mp4", "startSeconds": 25.0, "endSeconds": 31.0, "timelineSeconds": 10.0},
        ])
        self.assertEqual((info["width"], info["height"], info["fps"], info["track"]), (1080, 1920, 30.0, "A2"))

    def test_request_uses_premiere_preset_and_timeline_size(self):
        body = panel.caption_request([{"mediaPath": "a"}], "impact", 82, "es", 5, True, 1080, 1920, 30)
        self.assertEqual(body["style"]["style"], "impact")
        self.assertEqual(body["style"]["highlightColor"], "#F5CC38")
        self.assertEqual((body["style"]["frameWidth"], body["style"]["frameHeight"]), (1080, 1920))
        self.assertEqual((body["style"]["case"], body["style"]["verticalPosition"], body["maxWords"]),
                         ("upper", 82, 5))
        self.assertEqual(panel.caption_request([], "clean", 70, "en", 6, False, 1920, 1080, 25)["style"]["case"],
                         "original")

    def test_slots_never_overlap(self):
        lines = [{"startSeconds": 0.0, "durationSeconds": 2.02}, {"startSeconds": 2.0, "durationSeconds": 1.0},
                 {"startSeconds": 3.0, "durationSeconds": 0.01}]
        slots = panel.caption_slots(lines, 30)
        self.assertEqual([(start, length) for _, start, length in slots], [(0, 60), (60, 30)])

    def test_places_each_line_on_its_own_top_track_and_reuses_it(self):
        timeline = CaptionTimeline([], tracks=("V1", "V2"))
        pool = CaptionPool(timeline, existing=["/cache/a.mov"])
        bridge = self.bridge(timeline, pool)
        lines = [{"movPath": "/cache/a.mov", "startSeconds": 1.0, "durationSeconds": 1.5},
                 {"movPath": "/cache/b.mov", "startSeconds": 3.0, "durationSeconds": 2.0}]
        info = {"fps": 30.0, "timelineId": "tl-1", "name": "Entrevista"}
        done = bridge.place_captions(info, lines)
        self.assertEqual(done, {"placed": 2, "missing": 0, "track": 3})
        self.assertEqual(timeline.tracks[3]["name"], panel.CAPTION_TRACK)
        self.assertEqual(pool.imported, ["/cache/b.mov"])          # a.mov ya estaba
        self.assertIs(pool.current, pool.root)                      # se regresa a la carpeta de antes
        self.assertEqual([(i["recordFrame"], i["startFrame"], i["endFrame"], i["mediaType"])
                          for i in pool.appended], [(108030, 0, 45, 1), (108090, 0, 60, 1)])
        clip = pool.root.subs[0].clips[0]
        self.assertEqual(clip.GetClipProperty("Alpha mode"), "Straight")
        # Otra vez: misma pista, se borran los anteriores, nada nuevo que importar.
        again = bridge.place_captions(info, lines[:1])
        self.assertEqual(again["track"], 3)
        self.assertEqual(len(timeline.deleted), 2)
        self.assertEqual(len(timeline.tracks[3]["items"]), 1)
        self.assertEqual(pool.imported, ["/cache/b.mov"])

    def test_refuses_another_timeline(self):
        timeline = CaptionTimeline([])
        bridge = self.bridge(timeline, CaptionPool(timeline))
        with self.assertRaises(panel.GotaError):
            bridge.place_captions({"fps": 30, "timelineId": "otra", "name": "X"}, [])
