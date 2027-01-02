import json
from io import BytesIO
import unittest
from unittest.mock import Mock, patch
from wave import open as wave_open

import numpy as np

from language_routing import LID_PORT, MULTI_PORT, detect_regions, post_audio, recognize


def verdict(language, confidence=0.9):
    return json.dumps({"language_code": language, "confidence": confidence,
                       "top": [[language, confidence]]})


class LanguageRoutingTests(unittest.TestCase):
    def test_worker_samples_round_trip_without_changing_pcm16(self):
        pcm16 = np.arange(-32768, 32768, dtype="<i2")
        connection = Mock()
        connection.getresponse.return_value.status = 200
        connection.getresponse.return_value.read.return_value = b"text"
        with patch("language_routing.HTTPConnection", return_value=connection):
            post_audio(MULTI_PORT, "/asr", pcm16.astype("float32") / 32768, 16000)
        with wave_open(BytesIO(connection.request.call_args.args[2]), "rb") as wav:
            self.assertEqual(wav.readframes(len(pcm16)), pcm16.tobytes())

    def test_russian_uses_original_audio_in_one_call(self):
        audio = np.zeros(26)
        russian = Mock(return_value=[(1, 2, "текст")])
        with patch("language_routing.post_audio", return_value=verdict("ru")) as post:
            words, markers = recognize(audio, 1, russian)
        self.assertEqual(post.call_count, 3)
        self.assertIs(russian.call_args.args[0], audio)
        self.assertEqual(words, [(1, 2, "текст")])
        self.assertEqual(markers, [(0, 26, "Русский")])

    def test_switches_models_and_keeps_absolute_timing(self):
        russian = Mock(return_value=[(1, 2, "текст")])
        with patch("language_routing.post_audio",
                   side_effect=[verdict("tt")] * 3 + [verdict("ru"), "исәнмесез"]) as post:
            words, markers = recognize(np.zeros(24), 1, russian)
        self.assertEqual([call.args[0] for call in post.call_args_list],
                         [LID_PORT] * 4 + [MULTI_PORT])
        self.assertEqual(words, [(0, 12, "исәнмесез"), (13, 14, "текст")])
        self.assertEqual([mark[:2] for mark in markers], [(0, 12), (12, 24)])

    def test_refines_a_tatar_window_when_its_halves_disagree(self):
        labels = ["tt", "ru", "tt", "tt", "tt", "ru"]
        with patch("language_routing.post_audio", side_effect=[verdict(lang) for lang in labels]):
            self.assertEqual(detect_regions(np.zeros(24), 1),
                             [(0, 6, "ru"), (6, 12, "tt"), (12, 18, "tt"), (18, 24, "ru")])

    def test_tatar_failure_does_not_invent_russian_text(self):
        russian = Mock()
        with patch("language_routing.post_audio", side_effect=[verdict("tt"), OSError()]):
            words, markers = recognize(np.zeros(8), 1, russian)
        russian.assert_not_called()
        self.assertFalse(words)
        self.assertIn("не выдала текст", markers[0][2])

    def test_detector_unavailable_preserves_gigaam_with_a_warning(self):
        russian = Mock(return_value=[(0, 1, "текст")])
        with patch("language_routing.post_audio", side_effect=OSError()) as post:
            words, markers = recognize(np.zeros(90), 1, russian)
        post.assert_called_once()
        russian.assert_called_once()
        self.assertEqual(len(words), 1)
        self.assertEqual(markers[0][:2], (0, 90))
        self.assertIn("Язык не проверен", markers[0][2])
