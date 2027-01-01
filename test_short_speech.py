"""A short answer is a result, silence is not a failure, and a real failure names its reason."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import transcribe


class ShortSpeechTests(unittest.TestCase):
    def run_main(self, engine):
        with tempfile.TemporaryDirectory() as folder:
            wav, out = Path(folder) / "a.wav", Path(folder) / "out.txt"
            wav.touch()
            errors = io.StringIO()
            code = 0
            with mock.patch.object(transcribe, "to_wav", return_value=str(wav)), \
                    mock.patch.object(transcribe, "gigaam", engine), \
                    mock.patch.object(sys, "argv", ["transcribe.py", "a.ogg", "--out", str(out)]), \
                    contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
                try:
                    transcribe.main()
                except SystemExit as stop:
                    code = stop.code
            return code, out.read_text("utf-8").strip() if out.exists() else None, errors.getvalue()

    def test_one_word_is_a_result(self):
        self.assertEqual(self.run_main(lambda *_: "да")[:2], (0, "да"))

    def test_no_speech_is_said_plainly(self):
        self.assertEqual(self.run_main(lambda *_: "")[:2], (0, transcribe.NO_SPEECH))

    def test_failure_names_the_reason(self):
        def broken(*_):
            raise RuntimeError("модель не найдена")
        code, text, errors = self.run_main(broken)
        self.assertEqual((code, text), (2, None))
        self.assertIn("движок gigaam не справился: RuntimeError: модель не найдена", errors.splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
