"""Detect sustained near-end speech while a reply is playing."""
from collections import deque
from time import perf_counter
import csv
from pathlib import Path
import statistics
from math import ceil

class SpeechGate:
    def __init__(self, vad):
        self.vad = vad
        self.buffer = bytearray()
        self.history = deque(maxlen=25)
        self.decisions = deque(maxlen=10)

    def feed(self, data, stamp):
        self.buffer.extend(data)
        while len(self.buffer) >= 640:  # 20 ms, mono, 16 kHz, signed 16-bit
            chunk = bytes(self.buffer[:640])
            del self.buffer[:640]
            self.history.append((chunk, stamp))
            self.decisions.append(self.vad.is_speech(chunk, 16000))
            if sum(self.decisions) >= 8:
                result = list(self.history)
                if self.buffer:
                    result.append((bytes(self.buffer),stamp))
                return result
        return []

class Timing:
    def __init__(self,path=None):
        self.path=path or Path(__file__).with_name('turns.csv')
        self.times=[]
        self.interruptions=0

    def record(self,last,decoded,routed,start,ready,now=None):
        if now is None:now=perf_counter()
        durations=[decoded-last,routed-decoded,ready-start,now-last]
        self.times.append(durations[-1])
        try:
            header=not self.path.exists() or not self.path.stat().st_size
            with self.path.open('a',newline='',encoding='utf8') as f:
                w=csv.writer(f)
                if header:w.writerow(['endpoint_and_stt_s','routing_s','tts_conversion_s','to_first_queued_audio_s'])
                w.writerow([round(t,4) for t in durations])
        except OSError as e: print("Skipping metrics export",e)

    def summary(self):
        a=sorted(self.times)
        summary=f"{len(a)} measured replies | {self.interruptions} interruptions"
        if a:summary+=f" | median {statistics.median(a):.2f}s | p95 {a[ceil(.95*len(a))-1]:.2f}s"
        return summary
