"""Palabras del archivo → segundos de la línea de tiempo (subtítulos en DaVinci)."""
import unittest

from service.caption_timing import build_units, group_lines, split_lines, to_timeline


def word(text, start, end):
    return {"text": text, "startSeconds": start, "endSeconds": end}


class ToTimelineTests(unittest.TestCase):
    def test_words_follow_their_piece_and_cut_words_are_dropped(self):
        segments = [{"startSeconds": 10, "endSeconds": 14, "text": "a b c d", "words": [
            word("a", 10.1, 10.5), word("b", 11.0, 11.8), word("c", 12.0, 12.6), word("d", 13.0, 13.8)]}]
        pieces = [{"startSeconds": 10, "endSeconds": 11.9, "timelineSeconds": 0},
                  {"startSeconds": 12.9, "endSeconds": 14, "timelineSeconds": 1.9}]
        out = to_timeline(segments, pieces)
        self.assertEqual([s["text"] for s in out], ["a b", "d"])
        self.assertAlmostEqual(out[0]["startSeconds"], 0.1)
        self.assertAlmostEqual(out[1]["startSeconds"], 2.0)
        self.assertAlmostEqual(out[1]["endSeconds"], 2.8)

    def test_pieces_out_of_order_on_timeline(self):
        segments = [{"startSeconds": 0, "endSeconds": 4, "text": "uno dos", "words": [
            word("uno", 0.2, 0.8), word("dos", 3.0, 3.5)]}]
        pieces = [{"startSeconds": 2.5, "endSeconds": 4, "timelineSeconds": 0},
                  {"startSeconds": 0, "endSeconds": 1, "timelineSeconds": 5}]
        out = to_timeline(segments, pieces)
        self.assertEqual([(s["text"], round(s["startSeconds"], 2)) for s in out], [("dos", 0.5), ("uno", 5.2)])

    def test_lines_group_by_line_start(self):
        segments = [{"startSeconds": 0, "endSeconds": 2, "text": "hola a todos aquí",
                     "words": [word("hola", 0, .4), word("a", .5, .6), word("todos", .7, 1.2), word("aquí", 1.3, 1.9)]}]
        units = build_units(split_lines(segments, 2), True)
        groups = group_lines(units)
        self.assertEqual(len(groups), 2)
        self.assertTrue(all(group[0]["lineStart"] for group in groups))
        self.assertEqual(groups[0][0]["text"], "hola a")


if __name__ == "__main__":
    unittest.main()
