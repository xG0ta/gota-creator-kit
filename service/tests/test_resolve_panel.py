"""Panel de DaVinci Resolve probado con una imitación de la API de Resolve."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

from service import resolve_scripts

SCRIPT = Path(resolve_scripts.__file__).resolve().parent / "resolve" / "Gota Creator Kit.py"
spec = importlib.util.spec_from_file_location("gota_resolve_panel", SCRIPT)
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)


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
