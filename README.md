# ESP32 TinyML Signal Recognition

ESP32-WROOM-32 firmware, CSV tools and a local web dashboard for training and classifying eight waveforms: `sine`, `square`, `triangle`, `sawtooth`, `halfwave` (half-wave rectified sine), `fullwave` (full-wave rectified sine), `pulse`, and `noise`. Training, feature extraction, model storage, inference and OLED rendering run on the ESP32. The laptop only reads CSV files and transfers serial commands.

> **Upgrading from the 3-class version:** the model format changed (8 classes, 11 features, NVS namespace `sigmodel2`), so an old saved model is intentionally not loaded. Re-upload the firmware, then train again from the regenerated `data/train.csv` (or press **Reset trained model** first to clear any stale state).

## Project structure

```text
ESP32_Signal_Recognition/
├── firmware/
│   └── SignalRecognitionESP32/
│       └── SignalRecognitionESP32.ino
├── desktop/
│   ├── create_demo_data.py
│   ├── dashboard.py
│   └── signal_tool.py
├── data/
│   ├── train.csv
│   └── test.csv
├── requirements.txt
└── README.md
```

`data/train.csv` contains 640 generated training examples, 80 per class across the eight classes. `data/test.csv` contains 80 generated test waveforms (10 per class, in the class order listed above). Regenerate both with `create_demo_data.py`.

## Hardware

### Required

- Classic ESP32 DevKit / ESP32-WROOM-32
- 128×64 I²C OLED, normally SSD1306
- USB cable
- Windows laptop with the ESP32 on `COM5`

### OLED wiring

| OLED | ESP32 |
|---|---|
| VCC | 3V3, unless the module explicitly requires another supply |
| GND | GND |
| SDA | GPIO21 |
| SCL / SCK | GPIO22 |

Do not apply 5 V logic or an unverified 5 V supply to an ESP32 GPIO. Check your old display's controller, resolution, supply voltage, pull-up voltage, pin order and I²C address before connecting it.

### Checking an old display

1. Confirm that it is a 128×64 I²C module, not a 128×32, 64×48, SPI, parallel or character display.
2. Check the printed controller. The supplied firmware uses `Adafruit_SSD1306` for an SSD1306 controller.
3. Try I²C address `0x3C`; many modules use `0x3D`. Change `OLED_ADDR` if an I²C scan finds `0x3D`.
4. Check VCC and GND first, then SDA + SCL/SCK. Do not swap SDA and clock.
5. If the controller is SH1106, install `Adafruit_SH110X` or `Adafruit_SH1106`, replace `Adafruit_SSD1306`, and adjust `OLED_RESET`, `OLED_ADDR` and constructor calls for that library. SH1106 panels can have a two-pixel offset.
6. If another controller is used, replace only the display driver. The serial protocol, classifier and waveform data remain unchanged.

### Signal input safety

No external waveform is needed for the CSV-upload prototype. GPIO34 is defined for a later acquisition stage but is not sampled automatically in this firmware.

Before connecting any signal:

- ESP32 pins are not 5 V tolerant.
- Never connect negative voltage, mains voltage or an unknown high-voltage source.
- Never connect an unconditioned bipolar waveform; ADC input must remain inside the verified safe range.
- A bipolar source needs attenuation and DC biasing to place the waveform safely inside 0 V–3.3 V for conservative classic-ESP32 operation.
- Connect signal ground only for a safe, low-voltage, isolated source.
- Confirm amplitude, offset, grounding and output protection on the source.
- Use the generated synthetic CSVs first.

## Firmware setup

1. Install Arduino IDE 2.x.
2. Add the ESP32 boards package URL in **File → Preferences → Additional boards manager URLs**:

   ```text
   https://espressif.github.io/arduino-esp32/package_esp32_index.json
   ```

3. Open **Tools → Board → Boards Manager**, search `esp32`, and install **esp32 by Espressif Systems**.
4. Select **Tools → Board → ESP32 Arduino → ESP32 Dev Module**, or your exact board.
5. Select **Tools → Port → COM5**.
6. Open **Sketch → Include Library → Manage Libraries** and install:
   - `Adafruit GFX Library`
   - `Adafruit SSD1306`
7. Open `firmware/SignalRecognitionESP32/SignalRecognitionESP32.ino`.
8. Compile and upload.
9. Check Serial Monitor at `115200`. Startup is `READY,NO_MODEL` or `READY,MODEL_LOADED`.
10. Close Serial Monitor before using the dashboard or CLI; only one program can normally own a COM port.

If `ERR,OLED_INIT_FAILED` appears, check wiring, controller, address and supply voltage. Serial commands can still work when display initialization fails, but no waveform can be shown.

## Python setup on Windows

Install Python 3.10 or newer. From this project folder:

```bat
cd ESP32_Signal_Recognition
py -m pip install -r requirements.txt
```

Confirm the device appears as `COM5` in Device Manager → Ports (COM & LPT).

## Dashboard

```bat
cd ESP32_Signal_Recognition\desktop
py dashboard.py
```

Open `http://127.0.0.1:8765`.

Optional environment variables:

```bat
set ESP32_PORT=COM5
set ESP32_BAUD=115200
set DASHBOARD_PORT=8765
py dashboard.py
```

### Pages

- `/` — main ESP32 instrument panel, connection, status, quick train/test, results and performance.
- `/upload` — separate data-studio window for training CSV, test CSV, sample downloads, file details. Also available at `/uploads` or `/train`. Opens in a new window from the main page.
- `/predict` — dedicated test lab for an unlabelled signal CSV, waveform rendering, predicted type, per-row results, OLED output and ESP32 performance. Aliases: `/classify`, `/test`. `/upload` can hand a test file to this page.
- **Check connection** sends `CHECK_CONNECTION`; ESP32 replies `PONG` and blinks GPIO2 five times. Classic ESP32 boards normally use GPIO2 for the built-in LED. An external LED can be connected through a suitable resistor, LED anode to GPIO2 and cathode to GND.

### Using it

1. Enter `COM5`, baud `115200`, and choose **Check connection**; confirm `PONG` and five LED blinks.
2. Choose **Refresh status** to see how many examples are stored for each of the eight classes (`sine`, `square`, `triangle`, `sawtooth`, `halfwave`, `fullwave`, `pulse`, `noise`).
3. Open `/upload`. In **Training data**, choose a training CSV; training labels are one of the eight classes above (the spellings `half-wave`, `half_wave`, `full-wave`, and `full_wave` are also accepted and normalised), followed by 128 samples. Sample `train.csv` is available. An animated **Trained successfully** result appears when every example has been accepted and saved.
4. In `/upload`, **Test data** accepts an unlabelled CSV with 128 samples per waveform. Sample `test.csv` is available. **Open test in prediction** transfers it to `/predict`; or choose `/predict` directly.
5. On `/predict`, choose a prediction CSV and **Classify signal**. Inspect per-row results, waveform plot, predicted type, distance-based score. Choose **Show** on any result to render it on the website and reprint its original waveform, predicted type and score on OLED.
6. Review ESP32 performance: total / per-row latency, min / max, throughput, per-row server milliseconds, ESP32 microseconds, free heap, feature extraction, inference or model update, NVS save (training), and OLED rendering (prediction).
7. The OLED shows the most recently processed waveform, predicted type and score.
8. **Reset trained model** clears the ESP32 model in NVS. Train again before classifying. Reset does not alter CSV files.

ESP32 timing is measured on-device around feature extraction, classifier update or inference, NVS writes, and OLED output. Server latency includes CSV serial transfer and round trip. Free heap is reported in bytes. The dashboard listens on `127.0.0.1` only.

### Training CSV

One waveform per row, 128 equally spaced numeric samples in time order, values `0`–`4095` recommended.

```csv
label,s0,s1,s2,s3,...,s127
sine,2048,2149,2249,2347,...,1947
square,3000,3000,3000,3000,...,1000
triangle,1000,1032,1064,1096,...,1032
halfwave,2048,3000,3000,2048,...,2048
fullwave,2048,3000,2048,1000,...,3000
```

- Labels are `sine`, `square`, `triangle`, `sawtooth`, `halfwave`, `fullwave`, `pulse`, or `noise` (`half-wave`/`half_wave` and `full-wave`/`full_wave` are accepted aliases, normalised to `halfwave`/`fullwave` before being sent to the ESP32).
- Header `label,s0,s1,...,s127` is accepted.
- Blank lines are skipped.
- Every waveform row must contain exactly 128 samples.
- Sampling interval and frequency accuracy are not estimated in this first version; similarly sampled windows are assumed.

### Prediction CSV

One waveform per row with exactly 128 numeric samples. No label column.

```csv
s0,s1,s2,s3,...,s127
2048,2149,2249,2347,...,1947
```

Header `s0,s1,...,s127` is accepted. Multiple rows produce one result per row.

### Command-line alternative

From `desktop`, with no other serial application open:

```bat
py signal_tool.py train --file ..\data\train.csv
py signal_tool.py predict --file ..\data\test.csv
py signal_tool.py status
py signal_tool.py reset
```

The CLI uses `COM5` and `115200`. Edit `PORT` and `BAUD` in `desktop/signal_tool.py` if needed.

## What the classifier does

For each 128-sample window, firmware removes DC offset and extracts eleven scale-free shape features (amplitude and offset do not change them):

1. Crest factor: peak / RMS.
2. Mean absolute amplitude / RMS.
3. Normalized fourth moment (kurtosis-like).
4. Skewness `E[v^3] / RMS^3` — separates the rectified waves: `halfwave` ≈ +0.66, `fullwave` ≈ −0.49, `pulse` ≈ +1.15, symmetric waves ≈ 0.
5. Fraction of samples above the mean.
6. Fraction of samples near zero (|v| < 10% of peak).
7. Fraction of samples with |v| > 1.3 × RMS.
8. Fraction of near-zero steps (|Δv| < 10% of the largest step) — ≈ 0.9 for `square`/`sawtooth`/`pulse`, ≈ 0.1 for smooth waves.
9. Fraction of rising steps — ≈ 0.9 for `sawtooth` (it ramps up then drops once per cycle), ≈ 0.5 for other periodic waves.
10. Lag-1 autocorrelation — ≈ 0.8–1.0 for periodic waves, ≈ 0 for `noise`.
11. Peak asymmetry `max(v) / |min(v)|` (capped at 4) — `halfwave` ≈ 1.9, `fullwave` ≈ 0.6, `pulse` ≈ 2.6, symmetric waves ≈ 1.

A nearest-centroid classifier keeps a running mean feature vector for each class in RAM and saves the centroids and counts to ESP32 NVS `Preferences` (namespace `sigmodel2`). Each new labelled example updates only its class prototype. Prediction finds the nearest trained class using scaled Euclidean distance. Training, inference and storage happen on the ESP32. The feature scaling constants were validated offline: a Python port of the firmware features trained on the generated `train.csv` scored 80/80 on the generated `test.csv` and 396/400 (99%) on fresh held-out waves generated with wider amplitude/frequency/noise ranges. That is synthetic-data evidence only, not a hardware accuracy claim.

The `Score` / `score` output is `100 × d_second / (d_best + d_second + 1e-6)`. When only one class is trained, score is `0`. It is a distance-based comparison score, not a calibrated probability or measured accuracy. The OLED shows `Score`, matching the firmware; the dashboard calls it `score`.

### Synthetic demo data

```bat
cd ESP32_Signal_Recognition\desktop
py create_demo_data.py
```

The generator uses seed `7`, full-cycle synthetic windows, integer frequency cycles `2`–`7`, varying amplitude, offset, phase and light noise. Samples are clamped to `0`–`4095`. Waveform definitions: `halfwave` is a sine with negative half-cycles clipped to zero, `fullwave` is `|sin|`, `sawtooth` ramps linearly then drops once per cycle, `pulse` is a unipolar pulse train with a fixed 25% duty cycle, and `noise` is white Gaussian noise. The generated check in this repository includes an 80-row held-out test set, but any accuracy claim requires testing on real, separate measurements and broader conditions.

## Current limitations

- Serial CSV upload, not continuous ADC acquisition; GPIO34 acquisition is not implemented.
- Exactly 128 samples per waveform; no per-row sample-rate metadata.
- Eight classes; no reject/unknown or out-of-distribution class yet — an untrained waveform is always assigned to the nearest trained class.
- `pulse` is trained at a fixed 25% duty cycle; a 50%-duty pulse is shape-identical to `square` after DC removal and will be classified as such. Train `pulse` from your own data if your duty cycle differs.
- Eleven shape features may not separate every waveform under clipping, unusual duty cycle, strong noise, arbitrary phase, changing frequency or amplitude. A constant/DC signal has near-zero RMS after DC removal and produces an all-zero feature vector, so it is not a supported class.
- Nearest-centroid model, not a neural network; no FFT features, online unknown rejection or quantization.
- Features are not fully normalized across physical scales; controlled, similarly sampled waveforms are assumed.
- OLED shows only the latest row. Score is not calibrated confidence.
- NVS persistence requires successful flash writes; verify model status after a power cycle.
- No physical electrical measurements or hardware tests have been run in this project workspace.

## Troubleshooting

| Problem | Check |
|---|---|
| `Access is denied` on COM5 | Close Arduino Serial Monitor and every other serial application; verify COM5 |
| No `PONG` | Check USB cable, COM port, baud `115200`, firmware upload, close other programs; check startup `ERR` lines |
| No `READY` | Re-open serial at `115200`; check ESP32 power and boot output |
| OLED blank | Check controller/resolution, VCC/GND, SDA + SCL/SCK, address `0x3C`/`0x3D`, controller library, supply voltage |
| `ERR,OLED_INIT_FAILED` | Check display initialization items; serial classification may still work |
| `MODEL_NOT_TRAINED` / `ERR,MODEL_NOT_TRAINED` | Train at least one class first; choose **Refresh status** |
| `EXPECTED_128_SAMPLES` / `ERR,EXPECTED_128_SAMPLES` | Ensure every waveform has exactly 128 numeric samples; inspect extra commas, blanks and header names |
| Invalid label | Use only `sine`, `square`, `triangle`, `sawtooth`, `halfwave`, `fullwave`, `pulse`, `noise` (or `half-wave`/`full-wave` spellings); labels are case-insensitive in Python but are sent lower-case |
| Non-numeric value | Remove units, `NaN`, `Infinity`, blank cells and trailing commas; check decimal formatting |
| `UNKNOWN_COMMAND` | Check command spelling and that no partial serial line remains |
| Prediction accuracy poor | Check class separability, sampling consistency, clipping, noise, train/test leakage and held-out variation |
| Model disappears after power cycle | Check NVS writes, namespace `sigmodel2`, matching firmware reset/upload, serial `STATUS`, and `READY,MODEL_LOADED`. After upgrading from the old 3-class firmware the previous model under `sigmodel` is not loaded by design — retrain |
| Model reset accidentally | Re-run training from `data/train.csv` or your saved labelled CSV; reset cannot recover old centroids |
| Sample CSV download missing | From `desktop`, run `py create_demo_data.py`; this creates `../data/train.csv` and `../data/test.csv` |
| Dashboard port already used | Choose another `DASHBOARD_PORT`, or stop the process currently using port `8765` |

## Acceptance checklist

- [ ] ESP32 detected on `COM5`
- [ ] Correct old OLED controller, resolution, supply, address, pin order and I²C SDA + SCL/SCK connections verified
- [ ] OLED initializes and shows idle screen: **Tiny ML Signal AI** on top and larger **Muthugopi J** on bottom
- [ ] Firmware compiles and uploads
- [ ] Python `pyserial` installed; no Serial Monitor is holding COM5
- [ ] `PING` returns `PONG`
- [ ] Training CSV has valid labels, headers and exactly 128 samples per row
- [ ] Prediction CSV has exactly 128 samples per row and no label column
- [ ] Training counts increase on the ESP32
- [ ] Saved model survives power cycle
- [ ] Reset clears saved model
- [ ] Prediction returns label and distance-based score
- [ ] OLED shows waveform, predicted type and score
- [ ] Results are tested on separate, representative measured signals
- [ ] Physical signal input remains disconnected until safe conditioning is verified
