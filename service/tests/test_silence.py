import unittest

from service.silence import (
    effective_threshold_for_levels,
    intervals_from_levels,
    invert_intervals,
)


class SilenceTests(unittest.TestCase):
    def test_threshold_and_padding_create_safe_cut(self):
        levels = [-20] * 5 + [-60] * 14 + [-20] * 5
        result = intervals_from_levels(
            levels, -42, 10, 0.1, 0.6, 0.2
        )
        self.assertEqual(len(result), 1)
        # El filtro robusto conserva 100 ms extra junto a cada palabra.
        self.assertAlmostEqual(result[0]["startSeconds"], 10.8)
        self.assertAlmostEqual(result[0]["endSeconds"], 11.6)

    def test_short_pause_is_preserved(self):
        result = intervals_from_levels(
            [-20, -60, -60, -20], -42, 0, 0.1, 0.4, 0
        )
        self.assertEqual(result, [])

    def test_padding_cannot_turn_a_short_pause_into_a_cut(self):
        levels = [-20] * 3 + [-60] * 7 + [-20] * 3
        result = intervals_from_levels(levels, -42, 0, 0.1, 0.4, 0.2)
        self.assertEqual(result, [])

    def test_manual_threshold_is_used_as_is(self):
        # Antes todo lo mayor a -30 dB se convertía en -30 y «no detectaba nada».
        for value in (-60, -36, -30, -20, -15, -2):
            self.assertEqual(effective_threshold_for_levels([-23] * 50 + [-13] * 50, value), value)
        levels = [-13] * 20 + [-23] * 40 + [-13] * 20
        self.assertEqual(intervals_from_levels(levels, -30, 0, 0.02, 0.4, 0.1), [])
        self.assertEqual(len(intervals_from_levels(levels, -20, 0, 0.02, 0.4, 0.1)), 1)

    def test_very_short_silences_can_be_requested(self):
        levels = [-13] * 20 + [-50] * 4 + [-13] * 20
        result = intervals_from_levels(levels, -30, 0, 0.02, 0.05, 0)
        self.assertEqual(len(result), 1)
        self.assertAlmostEqual(result[0]["durationSeconds"], 0.08)

    def test_voice_detector_finds_pauses_over_loud_background(self):
        # Fondo a -22 dB: por volumen no es pausa, pero ahí no hay voz.
        levels = [-13] * 60 + [-22] * 40 + [-13] * 60
        voice = [True] * 60 + [False] * 40 + [True] * 60
        self.assertEqual(intervals_from_levels(levels, -42, 0, 0.02, 0.4, 0.1), [])
        self.assertEqual(len(intervals_from_levels(levels, -42, 0, 0.02, 0.4, 0.1, voice)), 1)
        # Lo que suena tan fuerte como la voz (risas, música) no se quita.
        loud = [-13] * 160
        self.assertEqual(intervals_from_levels(loud, -42, 0, 0.02, 0.4, 0.1, voice), [])

    def test_noisy_room_is_detected_adaptively(self):
        # Ruido constante a -35 dB con voz a -17 dB. Un umbral fijo de -42
        # nunca detectaría esta pausa; el adaptativo sí debe separarla.
        levels = [-17] * 12 + [-35] * 20 + [-17] * 12
        result = intervals_from_levels(levels, -42, 0, 0.05, 0.5, 0.1)
        self.assertEqual(len(result), 1)

    def test_quiet_voice_is_not_cut(self):
        levels = [-38, -37, -40, -36, -39] * 10
        result = intervals_from_levels(levels, -42, 0, 0.02, 0.3, 0.05)
        self.assertEqual(result, [])

    def test_brief_noise_inside_pause_does_not_split_it(self):
        levels = [-18] * 8 + [-58] * 15 + [-20] * 2 + [-58] * 15 + [-18] * 8
        result = intervals_from_levels(levels, -42, 0, 0.02, 0.3, 0.05)
        self.assertEqual(len(result), 1)

    def test_kept_segments_are_inverse(self):
        result = invert_intervals(
            [{"startSeconds": 2, "endSeconds": 3}], 1, 5
        )
        self.assertEqual(
            result,
            [
                {"startSeconds": 1, "endSeconds": 2, "durationSeconds": 1},
                {"startSeconds": 3, "endSeconds": 5, "durationSeconds": 2},
            ],
        )


if __name__ == "__main__":
    unittest.main()
