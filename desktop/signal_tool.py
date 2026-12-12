import csv
import time
import argparse
import serial

PORT = "COM5"
BAUD = 115200
SAMPLE_COUNT = 128
VALID_LABELS = {
    "sine", "square", "triangle", "sawtooth",
    "halfwave", "fullwave", "pulse", "noise",
}
# Spelling variants accepted in training CSVs, mapped to the canonical label
# understood by the firmware.
LABEL_ALIASES = {
    "half-wave": "halfwave",
    "half_wave": "halfwave",
    "full-wave": "fullwave",
    "full_wave": "fullwave",
}


def normalize_label(label):
    label = label.strip().lower()
    return LABEL_ALIASES.get(label, label)


def open_device():
    ser = serial.Serial(PORT, BAUD, timeout=5)
    time.sleep(2)  # ESP32 may reset when serial opens
    ser.reset_input_buffer()
    ser.write(b"PING\n")
    response = ser.readline().decode(errors="replace").strip()
    if response != "PONG":
        raise RuntimeError(f"ESP32 did not respond to PING. Got: {response!r}")
    print(f"Connected to ESP32 on {PORT}")
    return ser


def read_rows(path, training):
    rows = []
    with open(path, "r", newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if not header:
            raise ValueError("CSV file is empty.")

        for line_number, row in enumerate(reader, start=2):
            if not row:
                continue

            if training:
                label = normalize_label(row[0])
                values = row[1:]
                if label not in VALID_LABELS:
                    raise ValueError(f"Invalid label on line {line_number}: {label}")
            else:
                label = None
                values = row

            if len(values) != SAMPLE_COUNT:
                raise ValueError(
                    f"Line {line_number}: expected {SAMPLE_COUNT} samples, "
                    f"found {len(values)}."
                )

            samples = [float(v) for v in values]
            rows.append((label, samples))

    if not rows:
        raise ValueError("No waveform rows found in CSV.")
    return rows


def read_response(ser):
    deadline = time.time() + 8
    while time.time() < deadline:
        line = ser.readline().decode(errors="replace").strip()
        if line:
            print("ESP32:", line)
            if line.startswith(("TRAINED,", "PREDICTION,", "ERR,")):
                return line
    raise TimeoutError("Timed out waiting for ESP32 response.")


def send_training_file(path):
    rows = read_rows(path, training=True)
    with open_device() as ser:
        for i, (label, samples) in enumerate(rows, start=1):
            payload = "TRAIN," + label + "," + ",".join(
                f"{x:.3f}" for x in samples
            ) + "\n"
            ser.write(payload.encode())
            result = read_response(ser)
            if not result.startswith("TRAINED,"):
                raise RuntimeError(f"Training failed on row {i}: {result}")
            print(f"Trained example {i}/{len(rows)}")


def send_prediction_file(path):
    rows = read_rows(path, training=False)
    with open_device() as ser:
        for i, (_, samples) in enumerate(rows, start=1):
            payload = "PREDICT," + ",".join(
                f"{x:.3f}" for x in samples
            ) + "\n"
            ser.write(payload.encode())
            result = read_response(ser)
            if not result.startswith("PREDICTION,"):
                raise RuntimeError(f"Prediction failed on row {i}: {result}")
            print(f"Processed waveform {i}/{len(rows)}")


def show_status():
    with open_device() as ser:
        ser.write(b"STATUS\n")
        print("ESP32:", ser.readline().decode(errors="replace").strip())


def reset_model():
    with open_device() as ser:
        ser.write(b"RESET\n")
        print("ESP32:", ser.readline().decode(errors="replace").strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="ESP32 TinyML signal recognition tool"
    )
    parser.add_argument("mode", choices=["train", "predict", "status", "reset"])
    parser.add_argument("--file", help="CSV file path for train/predict")
    args = parser.parse_args()

    if args.mode in {"train", "predict"} and not args.file:
        parser.error("--file is required for train and predict")

    if args.mode == "train":
        send_training_file(args.file)
    elif args.mode == "predict":
        send_prediction_file(args.file)
    elif args.mode == "status":
        show_status()
    elif args.mode == "reset":
        reset_model()
