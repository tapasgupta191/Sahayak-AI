"""Local Piper listening test and optional English voice for Phase 15."""
import argparse
import io
import time
import wave
from unittest.mock import patch

VOICES = {"en": "en_US-lessac-medium", "hi": "hi_IN-priyamvada-medium"}
SAMPLES = {
    "en": "Your Honda City service appointment is available tomorrow at four P M. Would you like to book it?",
    "hi": "आपकी होंडा सिटी की सर्विस के लिए कल शाम चार बजे का समय खाली है। क्या मैं बुक कर दूँ?"
}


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


def play(voice, text, scale):
    import winsound
    from piper_tts import SynthesisConfig
    config = SynthesisConfig(length_scale=scale, sentence_silence=0.15)
    data, duration, elapsed = render(voice, text, config)
    print(f"Piper scale {scale:.2f} | generation {elapsed:.3f}s | audio {duration:.2f}s | RTF {elapsed/duration:.3f}")
    winsound.PlaySound(data, winsound.SND_MEMORY)


def compare(english_only):
    from phase15 import speak
    print("A - Windows English")
    speak(SAMPLES["en"])
    for lang in (["en"] if english_only else ["en","hi"]):
        voice = load(lang)
        for label, scale in [("normal",1.0),("faster",0.90)]:
            print(lang, label)
            play(voice, SAMPLES[lang], scale)
        del voice


def agent(typed, scale):
    import phase15
    import database
    from phase13 import seed
    voice = load("en")
    def say(text):
        play(voice, phase15.spoken(text), scale)
    with phase15.TemporaryDirectory() as folder:
        with patch.object(database, "DB_PATH", phase15.Path(folder)/"piper_demo.db"):
            seed()
            # Reuse the existing dialogue, microphone and confirmation logic.
            with patch.object(phase15, "speak", say):
                phase15.run(argparse.Namespace(text=typed, seconds=8))


def test():
    class FakeVoice:
        def synthesize_wav(self, text, audio, syn_config):
            audio.setparams((1,2,16000,0,"NONE","NONE"))
            audio.writeframes(bytes(32000))
    data, duration, _ = render(FakeVoice(), "hello", None)
    assert data.startswith(b"RIFF") and duration == 1
    print("PASS - simulated one-second WAV generation and timing")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    flags = parser.add_mutually_exclusive_group()
    for name in ["test","english-only","text","voice"]:
        flags.add_argument("--"+name, action="store_true")
    parser.add_argument("--scale", type=float, default=0.90)
    args = parser.parse_args()
    if not 0.65 <= args.scale <= 1.4:
        parser.error("Use a scale from 0.65 to 1.40.")
    if args.test:
        test()
    elif args.text or args.voice:
        agent(args.text, args.scale)
    else:
        compare(args.english_only)
