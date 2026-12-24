"""Local microphone and transcription lab. No database writes or saved recordings."""
import argparse
import time

import numpy as np


def record(sd, device, seconds):
    mic = sd.query_devices(device, "input")
    rate = int(mic["default_samplerate"])
    try:
        sd.check_input_settings(device=device, channels=1, samplerate=16000, dtype="int16")
        rate = 16000
    except sd.PortAudioError:
        pass  # prepare_audio will resample from the device's native rate.
    print(f"Mic: {mic['name']} | {rate} Hz | mono")
    audio = sd.rec(rate * seconds, samplerate=rate, channels=1,
                   device=device, dtype="int16")
    print(f"Speak now for {seconds} seconds...", flush=True)
    status = sd.wait()
    if status:
        print("Audio warning:", status)
    return audio[:, 0], rate


def prepare_audio(samples, rate):
    # Convert signed 16-bit microphone samples to Whisper's mono float waveform.
    audio = samples.astype(np.float32) / 32768.0
    if rate != 16000:
        from scipy.signal import resample_poly
        audio = resample_poly(audio, 16000, rate)
    return np.ascontiguousarray(audio, dtype=np.float32)


def transcribe(model, samples, rate, language):
    audio = prepare_audio(samples, rate)
    start = time.perf_counter()
    segments, info = model.transcribe(audio, language=language, beam_size=1,
                                      vad_filter=True, condition_on_previous_text=False)
    # Generating the text happens while we iterate over segments.
    text = "".join(segment.text for segment in segments).strip()
    elapsed = time.perf_counter() - start
    print("Transcript:", text or "[No speech detected]")
    if text:
        print("Language:", info.language, "(specified)" if language else "(detected)")
    print(f"Transcription: {elapsed:.3f} s | Real-time factor: {elapsed * rate / len(samples):.3f}")
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--devices", action="store_true")
    parser.add_argument("--device", type=int)
    parser.add_argument("--mic", action="store_true", help="Record and play back once")
    parser.add_argument("--seconds", type=int, choices=range(2, 31), default=10)
    parser.add_argument("--language", choices=["en", "hi"], help="Default is auto detection")
    parser.add_argument("--model", choices=["tiny", "base", "small"], default="base")
    args = parser.parse_args()
    import sounddevice as sd
    if args.devices:
        print(sd.query_devices())
        return
    if not args.mic:
        from faster_whisper import WhisperModel
        print(f"Loading multilingual {args.model} on CPU. First run downloads the model.")
        start = time.perf_counter()
        model = WhisperModel(args.model, device="cpu", compute_type="int8")
        print(f"Model startup: {time.perf_counter() - start:.2f} s")
    while True:
        if input("Press Enter to record, or type exit: ").strip().lower() == "exit":
            break
        try:
            samples, rate = record(sd, args.device, args.seconds)
            peak = np.abs(samples.astype(np.int32)).max()
            print(f"Samples: {len(samples)} | Peak: {100 * peak / 32768:.2f}% of full scale")
            if peak == 0:
                print("Silent input. Check mute, Windows microphone access and --devices.")
                continue
            if peak >= 32767:
                print("Possible clipping. Try lowering microphone gain.")
            if args.mic:
                print("Playing back...")
                sd.play(samples, rate, blocking=True)
                break
        except (sd.PortAudioError, ValueError) as error:
            print("Audio device error:", error)
            print("Run python phase14_v2.py --devices to see device numbers.")
            break
        transcribe(model, samples, rate, args.language)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("Stopped.")
