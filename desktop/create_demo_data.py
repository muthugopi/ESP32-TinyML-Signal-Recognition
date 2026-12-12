import csv
import math
import random
from pathlib import Path

random.seed(7)

N = 128
OUT = Path("../data")
OUT.mkdir(parents=True, exist_ok=True)


def make_wave(kind, frequency_cycles, amplitude, offset, phase, noise):
    values = []
    phase_cycles = phase / (2 * math.pi)
    for i in range(N):
        t = i / N
        angle = 2 * math.pi * frequency_cycles * t + phase
        # Position inside the current cycle, in [0, 1).
        frac = (frequency_cycles * t + phase_cycles) % 1.0

        if kind == "sine":
            y = math.sin(angle)
        elif kind == "square":
            y = 1.0 if math.sin(angle) >= 0 else -1.0
        elif kind == "triangle":
            # Triangle wave in the range [-1, 1].
            y = (2 / math.pi) * math.asin(math.sin(angle))
        elif kind == "sawtooth":
            # Ramps up linearly, then drops back at the end of each cycle.
            y = 2 * frac - 1.0
        elif kind == "halfwave":
            # Half-wave rectified sine: negative half-cycles are clipped to 0.
            y = max(math.sin(angle), 0.0)
        elif kind == "fullwave":
            # Full-wave rectified sine: negative half-cycles are flipped up.
            y = abs(math.sin(angle))
        elif kind == "pulse":
            # Unipolar pulse train with a fixed 25% duty cycle.
            y = 1.0 if frac < 0.25 else 0.0
        elif kind == "noise":
            # White (Gaussian) noise; the waveform noise below adds on top.
            y = random.gauss(0, 1.0)
        else:
            raise ValueError(kind)

        sample = offset + amplitude * y + random.gauss(0, noise)
        values.append(max(0, min(4095, sample)))
    return values


labels = [
    "sine", "square", "triangle", "sawtooth",
    "halfwave", "fullwave", "pulse", "noise",
]
header = ["label"] + [f"s{i}" for i in range(N)]

with open(OUT / "train.csv", "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(header)
    for label in labels:
        for _ in range(80):
            writer.writerow([
                label,
                *make_wave(
                    label,
                    random.choice([2, 3, 4, 5, 6, 7]),
                    random.uniform(500, 1200),
                    random.uniform(1700, 2300),
                    random.uniform(0, 2 * math.pi),
                    random.uniform(0, 35),
                ),
            ])

with open(OUT / "test.csv", "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow([f"s{i}" for i in range(N)])
    for label in labels:
        for _ in range(10):
            writer.writerow(
                make_wave(
                    label,
                    random.choice([2, 3, 4, 5, 6, 7]),
                    random.uniform(500, 1200),
                    random.uniform(1700, 2300),
                    random.uniform(0, 2 * math.pi),
                    random.uniform(0, 35),
                )
            )

print("Created data/train.csv and data/test.csv")
