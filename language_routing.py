"""Language routing through the worker's own loopback speech services."""
from http.client import HTTPConnection, HTTPException
from io import BytesIO
import json
from wave import open as wave_open

import numpy as np

LID_PORT = 9013
MULTI_PORT = 9012
WINDOW_SECONDS = 12


def post_audio(port, path, samples, rate):
    wave_data = BytesIO()
    pcm16 = np.clip(np.rint(samples * 32768), -32768, 32767).astype("<i2")
    with wave_open(wave_data, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(pcm16.tobytes())
    # HTTPConnection does not consult proxy variables or follow redirects.
    conn = HTTPConnection("127.0.0.1", port, timeout=35)
    try:
        conn.request("POST", path, wave_data.getvalue(), {"Content-Type": "audio/wav"})
        response = conn.getresponse()
        if response.status != 200:
            raise OSError(f"Local speech service returned HTTP {response.status}")
        body = response.read(64 * 1024 + 1)
        if len(body) > 64 * 1024:
            raise ValueError("Local speech response too large")
        return body.decode("utf-8")
    finally:
        conn.close()


SERVICE_ERRORS = (OSError, HTTPException, ValueError, TypeError, KeyError)


def detect_label(samples, rate):
    verdict = json.loads(post_audio(LID_PORT, "/detect-language", samples, rate))
    top = dict(verdict["top"])
    if verdict["language_code"] == "tt" and top.get("tt", 0) >= 0.15:
        return "tt"
    if verdict["language_code"] == "ru" and verdict["confidence"] >= 0.60:
        return "ru"
    return "uncertain"


def detect_regions(samples, rate):
    regions = []
    step = WINDOW_SECONDS * rate
    for start in range(0, len(samples), step):
        end = min(start + step, len(samples))
        try:
            label = detect_label(samples[start:end], rate)
        except SERVICE_ERRORS:
            label = "unavailable"
            end = len(samples)
        window = [(start, end, label)]
        if label == "tt" and end - start == step:
            middle = start + step // 2
            try:
                first = detect_label(samples[start:middle], rate)
                second = detect_label(samples[middle:end], rate)
            except SERVICE_ERRORS:
                first = second = "uncertain"
            if {first, second} == {"ru", "tt"}:
                window = [(start, middle, first), (middle, end, second)]
        for left, right, language in window:
            # Keep recognizer requests bounded even for consecutive Tatar windows.
            if regions and regions[-1][2] == language and language != "tt":
                regions[-1] = (regions[-1][0], right, language)
            else:
                regions.append((left, right, language))
        if label == "unavailable":
            break
    return regions


def recognize(samples, rate, russian_words):
    """Return timed words and annotations. omniASR provides only block timing."""
    regions = detect_regions(samples, rate)
    multilingual = any(label == "tt" for _, _, label in regions)
    if not multilingual:
        words = list(russian_words(samples))
    else:
        words = []
    markers = []
    for start, end, label in regions:
        if label == "tt":
            try:
                phrase = post_audio(MULTI_PORT, "/asr", samples[start:end], rate).strip()
            except SERVICE_ERRORS:
                phrase = ""
            if phrase:
                words.append((start / rate, end / rate, " ".join(phrase.split())))
                message = "Татарский, требуется проверка текста и границ"
            else:
                message = "Татарский, локальная модель не выдала текст"
        else:
            if multilingual:
                words.extend((a + start / rate, b + start / rate, word)
                             for a, b, word in russian_words(samples[start:end]))
            message = {
                "ru": "Русский",
                "uncertain": "Язык неясен, текст требует проверки",
                "unavailable": "Язык не проверен, местная служба недоступна",
            }[label]
        markers.append((start / rate, end / rate, message))
    return words, markers
