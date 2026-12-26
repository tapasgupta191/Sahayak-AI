"""Local speech models and 16 kHz turn detection."""
import io, wave, re
import time
from time import perf_counter
from collections import deque
from queue import Empty
import numpy as np
RATE=16000
BLOCK=320
SWIFT = "MSpider3/whisper-hindi2hinglish-swift-ct2"
def decode(model, audio, language, check_model=False):
    start = perf_counter()
    segments, _ = model.transcribe(
        audio, task="transcribe", language=language, beam_size=5,
        temperature=0.0, vad_filter=True, condition_on_previous_text=False
    )
    text = " ".join(part.text.strip() for part in segments).strip()
    if check_model and text and len(text.split())<=6:
        from reception import model_from, other, social_turn, action, clean
        s=clean(text)
        if (not model_from(s,True) and not social_turn(s) and
                not re.search(other+"|"+action+r"|\b(?:name|model|yes|no|nope|wrong|not|nahi|haan|change|correct|price|weather|thanks|bye|hello|help|myself|repeat)\b",s)):
            # Retry only an unclear short answer to the model question.
            try:
                second,_=model.transcribe(np.pad(audio,(0,RATE//5)),task="transcribe",language=language,
                    beam_size=1,temperature=0.0,vad_filter=False,condition_on_previous_text=False)
                alternative=" ".join(p.text.strip() for p in second).strip()
                alt=clean(alternative)
                if re.fullmatch(r"(?:honda )?[\w .-]+",alt) and model_from(alt,True) and not re.search(other+"|"+action+r"|\b(?:no|not|wrong|nahi|or|and)\b",alt):
                    print("[Model retry]",text,"→",alternative)
                    text=alternative
            except Exception as exc:
                print("Model retry skipped",type(exc).__name__)
    return text or "[no speech]", perf_counter() - start


def waveform(pcm):
    """LiveKit and the microphone both provide 16 kHz mono signed int16."""
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


VOICES = {"en": "en_US-lessac-medium", "hi": "hi_IN-priyamvada-medium"}
def load(language):
    from huggingface_hub import hf_hub_download
    from piper_tts import PiperVoice
    name = VOICES[language]
    locale, speaker, quality = name.split("-")
    prefix = f"{language}/{locale}/{speaker}/{quality}/{name}.onnx"
    print("Preparing", name, "(first use downloads the voice)")
    model = hf_hub_download("rhasspy/piper-voices", filename=prefix)
    config = hf_hub_download("rhasspy/piper-voices", filename=prefix+".json")
    start = time.perf_counter()
    voice = PiperVoice.load(model, config_path=config, use_cuda=False)
    print(f"Voice load {time.perf_counter()-start:.2f}s")
    return voice


def render(voice, text, config):
    buffer = io.BytesIO()
    start = time.perf_counter()
    with wave.open(buffer, "wb") as audio:
        voice.synthesize_wav(text, audio, syn_config=config)
    elapsed = time.perf_counter() - start
    buffer.seek(0)
    with wave.open(buffer, "rb") as audio:
        duration = audio.getnframes() / audio.getframerate()
    if not duration:
        raise ValueError("Voice returned empty audio.")
    return buffer.getvalue(), duration, elapsed


def convert(wav):
    from scipy.signal import resample_poly
    with wave.open(io.BytesIO(wav), "rb") as f:
        if f.getsampwidth() != 2 or f.getnchannels() != 1:
            raise ValueError("Expected mono 16-bit Piper audio.")
        rate = f.getframerate()
        samples = waveform(f.readframes(f.getnframes()))
    if rate != RATE:
        samples = resample_poly(samples, RATE, rate)
    return np.clip(np.rint(samples * 32768), -32768, 32767).astype(np.int16)


def frames(samples):
    flat = np.asarray(samples, dtype=np.int16).reshape(-1)
    flat = np.pad(flat, (0, (-len(flat)) % BLOCK))
    for frame in flat.reshape(-1, BLOCK):
        yield frame.tobytes()


def social(raw):
    t = " ".join(re.findall(r"[a-z]+", raw.lower()))
    if re.fullmatch(r"(?:(?:thank you|thanks|dhanyavaad) )?(?:bye|bye bye|good ?bye|exit|quit|stop listening|end the call|please end this call|alvida)", t):
        return "bye"
    if re.fullmatch(r"(?:ji |okay |ok |haan )?(?:thanks|thank you|dhanyava+d|dhanyawa+d|shukriya)(?: ji| so much| very much)?", t):
        return "thanks"
    if t in ("namaste", "namaskar", "hello", "hello ji", "hey", "hi"):
        return "hello"
    return None


def unfinished(raw):
    # A heuristic, not a trained turn detector. Use the unmodified transcript.
    t = " ".join(raw.lower().split()).strip(" ,.!?…")
    if social(t):
        return False
    return (not t or t == "[no speech]" or
            bool(re.search(r"\b(?:to|for|at|on|from|and|but|my|is|until|um+|uh+|actually|let me think|one moment|ke liye|mera naam|mujhe|aur|lekin|ek minute|subah|shaam)$", t))
            or bool(re.search(r"\b(?:at|to) (?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)$",t)))


def segment(frames, submit, quick=30, long=160, early=12):
    """Keep reading frames while a worker transcribes a tentative turn."""
    pre, recent = deque(maxlen=15), deque(maxlen=5)
    data = []
    job = None
    result = None
    silence = voiced = version = 0
    for frame, speech, stamp in frames:
        if not data:
            pre.append(frame)
            recent.append(speech)
            if sum(recent) < 3:
                continue
            data = list(pre)
            voiced = sum(recent)
        else:
            data.append(frame)
            voiced += int(speech)
        if speech:
            version += 1
            last_voice = stamp
            silence = 0
            result = None
        else:
            silence += 1
        if len(data) >= 1250:
            raise ValueError("25-second limit. Please repeat a shorter request.")
        if silence >= quick and voiced < 8:
            data.clear()
            recent.clear()
            pre.clear()
            voiced = silence = 0
            continue
        if job is not None and job.done():
            decoded = job.result()
            job = None
            if submitted == version:
                result = decoded
                wait = long if unfinished(decoded[0]) else quick
                print(f"[Pause] {wait*20} ms target | {decoded[0]}")
            else:
                print("[Pause] Speech resumed. Ignored earlier transcript.")
        if voiced >= 8 and silence >= early and result is None and job is None:
            submitted = version
            job = submit(b"".join(data))
        if result is not None and silence >= wait:
            return result[0], last_voice, silence*0.02, result[1]
    return None


def packets(q):
    # LiveKit may deliver 10 ms packets. The VAD expects exactly 20 ms.
    buf = bytearray()
    while True:
        try:
            item = q.get(timeout=3)
        except Empty:
            raise RuntimeError("No audio received for three seconds. Check the LiveKit tracks.")
        if item is None:
            return
        part, stamp = item
        buf.extend(part)
        while len(buf) >= BLOCK*2:
            yield bytes(buf[:BLOCK*2]), stamp
            del buf[:BLOCK*2]


