"""Voice API: Indian-accent Neural TTS (edge-tts primary + local kokoro-onnx fallback) & local faster-whisper STT.

- STT: `faster-whisper` (`base` multilingual, int8 CPU, MIT) — 100% local.
- TTS Primary: `edge-tts` authentic Indian neural voices (`en-IN-NeerjaExpressiveNeural`,
  `en-IN-PrabhatNeural`, `hi-IN-SwaraNeural`, `hi-IN-MadhurNeural`) — zero API keys.
- TTS Offline Fallback: local `kokoro-onnx` (`kokoro-v1.0.int8.onnx` + `voices-v1.0.bin`).
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.app.api.deps import get_current_user
from backend.app.config import PROJECT_ROOT
from backend.app.database.models import User

router = APIRouter(prefix="/api/voice", tags=["voice"])

MODELS_DIR = PROJECT_ROOT / ".models"
KOKORO_MODEL_PATH = Path(
    os.getenv("KOKORO_MODEL_PATH", str(MODELS_DIR / "kokoro" / "kokoro-v1.0.int8.onnx"))
)
KOKORO_VOICES_PATH = Path(
    os.getenv("KOKORO_VOICES_PATH", str(MODELS_DIR / "kokoro" / "voices-v1.0.bin"))
)
WHISPER_MODEL_NAME = os.getenv("WHISPER_MODEL", "base")
WHISPER_CACHE_DIR = Path(os.getenv("WHISPER_CACHE_DIR", str(MODELS_DIR / "whisper")))

EDGE_VOICE_EN_IN = os.getenv("EDGE_VOICE_EN_IN", "en-IN-NeerjaExpressiveNeural")
EDGE_VOICE_HI_IN = os.getenv("EDGE_VOICE_HI_IN", "hi-IN-SwaraNeural")
KOKORO_VOICE_EN = os.getenv("KOKORO_VOICE_EN", "af_heart")
KOKORO_VOICE_HI = os.getenv("KOKORO_VOICE_HI", "hf_alpha")

INDIAN_VOICES = [
    "en-IN-NeerjaExpressiveNeural",
    "en-IN-NeerjaNeural",
    "en-IN-PrabhatNeural",
    "hi-IN-SwaraNeural",
    "hi-IN-MadhurNeural",
]

_stt_lock = threading.Lock()
_tts_lock = threading.Lock()
_whisper_model = None
_kokoro_engine = None
_kokoro_voices: list[str] = []


def _tts_assets_present() -> bool:
    return KOKORO_MODEL_PATH.is_file() and KOKORO_VOICES_PATH.is_file()


def _edge_tts_available() -> bool:
    try:
        import edge_tts  # noqa: F401

        return True
    except ImportError:
        return False


def _get_whisper():
    global _whisper_model
    with _stt_lock:
        if _whisper_model is None:
            from faster_whisper import WhisperModel

            WHISPER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            _whisper_model = WhisperModel(
                WHISPER_MODEL_NAME,
                device="cpu",
                compute_type="int8",
                download_root=str(WHISPER_CACHE_DIR),
            )
        return _whisper_model


def _get_kokoro():
    global _kokoro_engine, _kokoro_voices
    with _tts_lock:
        if _kokoro_engine is None:
            if not _tts_assets_present():
                raise HTTPException(
                    status_code=503,
                    detail="Local Kokoro TTS model files not found in .models/kokoro/.",
                )
            from kokoro_onnx import Kokoro

            _kokoro_engine = Kokoro(str(KOKORO_MODEL_PATH), str(KOKORO_VOICES_PATH))
            try:
                _kokoro_voices = sorted(list(_kokoro_engine.get_voices()))
            except Exception:
                _kokoro_voices = []
        return _kokoro_engine, _kokoro_voices


def _clean_text_for_tts(raw: str) -> str:
    """Convert markdown/UI reply into natural, smooth spoken Indian English/Hinglish."""
    text = re.sub(r"```[\s\S]*?```", " ", raw)
    # Remove noisy raw dish/restaurant IDs from speech while keeping them visible on screen
    text = re.sub(r"\s*[\[\(]?[DR]\d{3,4}[\]\)]?\s*[·•:\-–—]?\s*", " ", text)
    text = re.sub(r"₹\s*(\d+(?:,\d+)?)", r"\1 rupees", text)
    text = text.replace("₹", "rupees ")
    text = re.sub(r"★\s*(\d+(?:\.\d+)?)", r"\1 stars", text)
    text = re.sub(r"\b(\d+)\s*mins?\b", r"\1 minutes", text, flags=re.IGNORECASE)
    text = re.sub(r"\bETA\b", "delivery time", text)
    text = re.sub(r"\bMCP\b", "M C P", text)
    text = re.sub(r"[•·|]+", ", ", text)
    text = re.sub(r"[*_`#>~]+", " ", text)
    # Remove emojis/pictographs that make TTS pause awkwardly
    text = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:1400]


def _convert_to_wav16k(input_path: Path, output_path: Path) -> bool:
    """Convert arbitrary browser audio (webm/ogg/m4a) to 16kHz mono WAV via ffmpeg."""
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(input_path),
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "wav",
                str(output_path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
        return proc.returncode == 0 and output_path.is_file() and output_path.stat().st_size > 44
    except Exception:
        return False


class VoiceStatusOut(BaseModel):
    stt_engine: str = "faster-whisper"
    stt_model: str
    stt_ready: bool
    tts_engine: str
    tts_model: str
    tts_ready: bool
    default_voice_en: str
    default_voice_hi: str
    available_voices: list[str] = Field(default_factory=list)


class SttResponse(BaseModel):
    text: str
    language: str
    duration_ms: int
    engine: str = "faster-whisper"


class TtsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    lang: Literal["en-IN", "hi-IN", "en", "hi"] = "en-IN"
    voice: str | None = None
    speed: float = Field(default=1.0, ge=0.7, le=1.4)


@router.get("/status", response_model=VoiceStatusOut)
def voice_status() -> VoiceStatusOut:
    """Check whether Indian neural TTS & local Whisper STT engines are ready."""
    try:
        import faster_whisper  # noqa: F401

        stt_ok = True
    except ImportError:
        stt_ok = False

    edge_ok = _edge_tts_available()
    kokoro_ok = _tts_assets_present()
    tts_ok = edge_ok or kokoro_ok
    tts_engine = "edge-tts (en-IN/hi-IN)" if edge_ok else "kokoro-onnx"
    tts_model = EDGE_VOICE_EN_IN if edge_ok else KOKORO_MODEL_PATH.name

    voices = list(INDIAN_VOICES) if edge_ok else (_kokoro_voices or [KOKORO_VOICE_EN, KOKORO_VOICE_HI])
    return VoiceStatusOut(
        stt_model=WHISPER_MODEL_NAME,
        stt_ready=stt_ok,
        tts_engine=tts_engine,
        tts_model=tts_model,
        tts_ready=tts_ok,
        default_voice_en=EDGE_VOICE_EN_IN if edge_ok else KOKORO_VOICE_EN,
        default_voice_hi=EDGE_VOICE_HI_IN if edge_ok else KOKORO_VOICE_HI,
        available_voices=voices,
    )


@router.post("/stt", response_model=SttResponse)
async def speech_to_text(
    file: UploadFile = File(...),
    language: str = Form(default="auto"),
    _current_user: User = Depends(get_current_user),
) -> SttResponse:
    """Transcribe uploaded browser audio locally using `faster-whisper` (English/Hindi/Hinglish)."""
    raw = await file.read()
    if not raw or len(raw) < 128:
        raise HTTPException(status_code=400, detail="Audio clip is empty or too short.")
    if len(raw) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio clip exceeds 15 MB limit.")

    t0 = time.perf_counter()
    suffix = Path(file.filename or "clip.webm").suffix or ".webm"

    with tempfile.TemporaryDirectory() as tmp:
        in_path = Path(tmp) / f"input{suffix}"
        wav_path = Path(tmp) / "audio16k.wav"
        in_path.write_bytes(raw)

        audio_target = wav_path if _convert_to_wav16k(in_path, wav_path) else in_path

        lang_hint: str | None = None
        cleaned_lang = language.strip().lower()
        if cleaned_lang.startswith("hi"):
            lang_hint = "hi"
        elif cleaned_lang.startswith("en"):
            lang_hint = "en"

        try:
            import numpy as np
            import soundfile as sf
        except ModuleNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Local Whisper STT dependencies are not installed on this server. "
                    "Use browser speech recognition instead."
                ),
            ) from exc

        try:
            audio_input: object = str(audio_target)
            if audio_target.suffix.lower() == ".wav":
                samples, _sr = sf.read(str(audio_target), dtype="float32", always_2d=False)
                if samples.ndim > 1:
                    samples = np.mean(samples, axis=1, dtype=np.float32)
                audio_input = samples

            model = _get_whisper()
            segments, info = model.transcribe(
                audio_input,
                language=lang_hint,
                beam_size=1,
                vad_filter=True,
                initial_prompt=(
                    "Twiggy Genie Indian food ordering: veg, jain, biryani, masala dosa, paneer, "
                    "chicken, dessert, rasmalai, no peanut, spicy, under 500 rupees, preview order, yes place it."
                ),
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
            detected_lang = getattr(info, "language", lang_hint or "en") or "en"
        except ModuleNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Local Whisper STT dependencies are not installed on this server. "
                    "Use browser speech recognition instead."
                ),
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Whisper STT failed: {exc}") from exc

    elapsed_ms = round((time.perf_counter() - t0) * 1000)
    return SttResponse(text=text, language=detected_lang, duration_ms=elapsed_ms)


async def _synthesize_edge_tts(text: str, voice: str, speed: float) -> bytes:
    import edge_tts

    pct = round((speed - 1.0) * 100)
    rate = f"{pct:+d}%"
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    chunks: list[bytes] = []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            chunks.append(chunk["data"])
    audio = b"".join(chunks)
    if not audio:
        raise RuntimeError("edge-tts returned empty audio stream.")
    return audio


@router.post("/tts")
async def text_to_speech(
    payload: TtsRequest,
    _current_user: User = Depends(get_current_user),
) -> Response:
    """Synthesize smooth Indian-accent neural speech (edge-tts primary, kokoro-onnx offline fallback)."""
    cleaned = _clean_text_for_tts(payload.text)
    if not cleaned:
        raise HTTPException(status_code=400, detail="Nothing speakable after cleaning text.")

    is_hindi = payload.lang.startswith("hi")
    has_devanagari = bool(re.search(r"[\u0900-\u097F]", cleaned))

    # 1. Primary: authentic Indian English / Hindi neural voices via edge-tts
    if _edge_tts_available():
        edge_voice = (
            payload.voice
            if (payload.voice and payload.voice in INDIAN_VOICES)
            else (EDGE_VOICE_HI_IN if (is_hindi or has_devanagari) else EDGE_VOICE_EN_IN)
        )
        try:
            mp3_bytes = await _synthesize_edge_tts(cleaned, edge_voice, payload.speed)
            return Response(
                content=mp3_bytes,
                media_type="audio/mpeg",
                headers={
                    "Cache-Control": "no-store",
                    "X-Voice-Engine": "edge-tts",
                    "X-Voice-Name": edge_voice,
                },
            )
        except Exception:
            # Fall back to offline local Kokoro ONNX cleanly if network/edge-tts fails
            pass

    # 2. Offline Fallback: local kokoro-onnx
    import soundfile as sf

    kokoro, available_voices = _get_kokoro()
    preferred = KOKORO_VOICE_HI if (is_hindi or has_devanagari) else KOKORO_VOICE_EN
    if available_voices and preferred not in available_voices:
        preferred = KOKORO_VOICE_EN if KOKORO_VOICE_EN in available_voices else available_voices[0]
    kokoro_lang = "hi" if (preferred.startswith("h") or has_devanagari) else "en-us"

    try:
        samples, sample_rate = kokoro.create(cleaned, voice=preferred, speed=payload.speed, lang=kokoro_lang)
    except Exception:
        samples, sample_rate = kokoro.create(cleaned, voice=KOKORO_VOICE_EN, speed=payload.speed, lang="en-us")

    buf = io.BytesIO()
    sf.write(buf, samples, sample_rate, format="WAV")
    return Response(
        content=buf.getvalue(),
        media_type="audio/wav",
        headers={
            "Cache-Control": "no-store",
            "X-Voice-Engine": "kokoro-onnx",
            "X-Voice-Name": preferred,
        },
    )
