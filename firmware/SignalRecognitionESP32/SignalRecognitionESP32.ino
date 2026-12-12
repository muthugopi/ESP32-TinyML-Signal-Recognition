#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Preferences.h>
#include <math.h>
#include <string.h>

#define OLED_WIDTH 128
#define OLED_HEIGHT 64
#define OLED_RESET -1
#define OLED_ADDR 0x3C

#define ADC_PIN 34
#define SAMPLE_COUNT 128
#define CLASS_COUNT 8
#define FEATURE_COUNT 11
#define STATUS_LED 2
#define CONNECTION_BLINKS 5
#define CONNECTION_BLINK_MS 120

Adafruit_SSD1306 display(OLED_WIDTH, OLED_HEIGHT, &Wire, OLED_RESET);
Preferences prefs;

const char* classNames[CLASS_COUNT] = {
  "sine", "square", "triangle", "sawtooth",
  "halfwave", "fullwave", "pulse", "noise"
};

// Online class prototypes: running feature means and example counts.
float centroids[CLASS_COUNT][FEATURE_COUNT] = {};
uint32_t classCounts[CLASS_COUNT] = {};

float latestSamples[SAMPLE_COUNT];
float latestFeatures[FEATURE_COUNT];

String inputLine;
bool modelReady = false;
bool waveformShown = false;

void blinkStatusLed(int times) {
  for (int i = 0; i < times; i++) {
    digitalWrite(STATUS_LED, HIGH);
    delay(CONNECTION_BLINK_MS);
    digitalWrite(STATUS_LED, LOW);
    delay(CONNECTION_BLINK_MS);
  }
}

int classIndex(const String& name) {
  if (name == "sine") return 0;
  if (name == "square") return 1;
  if (name == "triangle") return 2;
  if (name == "sawtooth") return 3;
  // Half/full-wave rectified sine; hyphen/underscore spellings are accepted.
  if (name == "halfwave" || name == "half-wave" || name == "half_wave") return 4;
  if (name == "fullwave" || name == "full-wave" || name == "full_wave") return 5;
  if (name == "pulse") return 6;
  if (name == "noise") return 7;
  return -1;
}

void resetModel() {
  memset(centroids, 0, sizeof(centroids));
  memset(classCounts, 0, sizeof(classCounts));
  modelReady = false;
}

void saveModel() {
  // Namespace "sigmodel2" holds the 8-class / 11-feature model. The old
  // 3-class/3-feature model under "sigmodel" is intentionally not loaded;
  // retrain after upgrading (see README).
  prefs.begin("sigmodel2", false);
  prefs.putBytes("centroids", centroids, sizeof(centroids));
  prefs.putBytes("counts", classCounts, sizeof(classCounts));
  prefs.end();
}

bool loadModel() {
  prefs.begin("sigmodel2", true);
  size_t a = prefs.getBytesLength("centroids");
  size_t b = prefs.getBytesLength("counts");

  bool valid = (a == sizeof(centroids) && b == sizeof(classCounts));
  if (valid) {
    prefs.getBytes("centroids", centroids, sizeof(centroids));
    prefs.getBytes("counts", classCounts, sizeof(classCounts));
  }
  prefs.end();

  modelReady = false;
  for (int i = 0; i < CLASS_COUNT; i++) {
    if (classCounts[i] > 0) modelReady = true;
  }
  return valid && modelReady;
}

// Features are calculated after removing the DC offset. All features are
// scale-free (amplitude/offset do not change them) so one centroid per class
// covers the varying amplitude, offset, phase and cycle count in training.
//  f[0]  crest factor: peak / RMS
//  f[1]  mean absolute amplitude / RMS
//  f[2]  normalized fourth moment (kurtosis-like)
//  f[3]  skewness: E[v^3] / RMS^3
//        (halfwave ~ +0.66, fullwave ~ -0.49, pulse ~ +1.15, symmetric ~ 0)
//  f[4]  fraction of samples above the mean
//  f[5]  fraction of samples near zero (|v| < 10% of peak)
//  f[6]  fraction of samples with |v| > 1.3 * RMS
//  f[7]  fraction of near-zero steps (|dv| < 10% of largest step):
//        square/sawtooth/pulse ~ 0.9+, smooth waves ~ 0.1
//  f[8]  fraction of rising steps (sawtooth ~ 0.9, others ~ 0.5)
//  f[9]  lag-1 autocorrelation (periodic waves ~ 0.8-1.0, noise ~ 0)
//  f[10] peak asymmetry: max(v) / |min(v)|, capped at 4
//        (halfwave ~ 1.9, fullwave ~ 0.6, pulse ~ 2.6, symmetric ~ 1)
void extractFeatures(const float* x, float* f) {
  float mean = 0.0f;
  for (int i = 0; i < SAMPLE_COUNT; i++) mean += x[i];
  mean /= SAMPLE_COUNT;

  float peak = 0.0f;
  float sumSq = 0.0f;
  float sumAbs = 0.0f;
  float sumThird = 0.0f;
  float sumFourth = 0.0f;
  float vmax = -1e30f;
  float vmin = 1e30f;

  for (int i = 0; i < SAMPLE_COUNT; i++) {
    float v = x[i] - mean;
    float av = fabsf(v);
    if (av > peak) peak = av;
    if (v > vmax) vmax = v;
    if (v < vmin) vmin = v;
    sumSq += v * v;
    sumAbs += av;
    sumThird += v * v * v;
    sumFourth += v * v * v * v;
  }

  float rms = sqrtf(sumSq / SAMPLE_COUNT);
  if (rms < 1.0f || peak <= 0.0f) {
    for (int j = 0; j < FEATURE_COUNT; j++) f[j] = 0.0f;
    return;
  }

  float meanSquare = sumSq / SAMPLE_COUNT;
  f[0] = peak / rms;
  f[1] = (sumAbs / SAMPLE_COUNT) / rms;
  f[2] = (sumFourth / SAMPLE_COUNT) / (meanSquare * meanSquare);
  f[3] = (sumThird / SAMPLE_COUNT) / (rms * rms * rms);

  float nearZero = 0.0f;
  float aboveMean = 0.0f;
  float highAmp = 0.0f;
  float lag1Sum = 0.0f;
  for (int i = 0; i < SAMPLE_COUNT; i++) {
    float v = x[i] - mean;
    float av = fabsf(v);
    if (v > 0.0f) aboveMean += 1.0f;
    if (av < 0.1f * peak) nearZero += 1.0f;
    if (av > 1.3f * rms) highAmp += 1.0f;
    if (i + 1 < SAMPLE_COUNT) lag1Sum += v * (x[i + 1] - mean);
  }
  f[4] = aboveMean / SAMPLE_COUNT;
  f[5] = nearZero / SAMPLE_COUNT;
  f[6] = highAmp / SAMPLE_COUNT;
  f[9] = (lag1Sum / (SAMPLE_COUNT - 1)) / meanSquare;

  float stepPeak = 0.0f;
  for (int i = 0; i + 1 < SAMPLE_COUNT; i++) {
    float step = fabsf(x[i + 1] - x[i]);
    if (step > stepPeak) stepPeak = step;
  }
  float smallSteps = 0.0f;
  float risingSteps = 0.0f;
  for (int i = 0; i + 1 < SAMPLE_COUNT; i++) {
    float step = x[i + 1] - x[i];
    if (fabsf(step) < 0.1f * stepPeak) smallSteps += 1.0f;
    if (step > 0.0f) risingSteps += 1.0f;
  }
  f[7] = smallSteps / (SAMPLE_COUNT - 1);
  f[8] = risingSteps / (SAMPLE_COUNT - 1);

  float negPeak = fabsf(vmin);
  f[10] = (negPeak > 1e-6f) ? (vmax / negPeak) : 4.0f;
  if (f[10] > 4.0f) f[10] = 4.0f;
  if (f[10] < 0.0f) f[10] = 0.0f;
}

void trainExample(int label, const float* features) {
  uint32_t n = classCounts[label];
  for (int j = 0; j < FEATURE_COUNT; j++) {
    centroids[label][j] =
      (centroids[label][j] * n + features[j]) / (n + 1);
  }
  classCounts[label]++;
  modelReady = true;
}

int predictClass(const float* features, float* confidence) {
  float bestDistance = 1e30f;
  float secondDistance = 1e30f;
  int bestClass = -1;

  // Feature scaling keeps the dimensions on comparable numerical ranges;
  // these values were validated offline against the generated demo data.
  const float scale[FEATURE_COUNT] = {
    1.0f, 1.0f, 2.0f, 1.0f, 2.0f, 2.0f, 2.0f, 1.0f, 2.0f, 1.0f, 1.0f
  };

  for (int c = 0; c < CLASS_COUNT; c++) {
    if (classCounts[c] == 0) continue;

    float d = 0.0f;
    for (int j = 0; j < FEATURE_COUNT; j++) {
      float delta = (features[j] - centroids[c][j]) / scale[j];
      d += delta * delta;
    }
    d = sqrtf(d);

    if (d < bestDistance) {
      secondDistance = bestDistance;
      bestDistance = d;
      bestClass = c;
    } else if (d < secondDistance) {
      secondDistance = d;
    }
  }

  if (bestClass < 0) {
    *confidence = 0.0f;
    return -1;
  }

  // This is a distance-based score, not a calibrated probability.
  *confidence = (secondDistance < 1e20f)
    ? 100.0f * secondDistance / (bestDistance + secondDistance + 1e-6f)
    : 0.0f;

  return bestClass;
}

void drawScaledString(int16_t x, int16_t y, const char* text, uint8_t size) {
  int16_t advance = (int16_t)size * 6 - 1;
  for (const char* p = text; *p != '\0'; p++) {
    if (*p != ' ') {
      display.drawChar(x, y, *p, SSD1306_WHITE, SSD1306_BLACK, size);
    }
    x += advance;
  }
}

void drawIdleScreen() {
  display.clearDisplay();
  display.setTextColor(SSD1306_WHITE);
  display.setTextSize(1);
  display.setCursor(0, 0);
  display.print("Tiny ML Signal AI");
  drawScaledString(0, 48, "Muthugopi J", 2);
  display.display();
  waveformShown = false;
}

void drawWaveform(const float* x, const String& result, float score) {
  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);

  display.setCursor(0, 0);
  display.print("Signal: ");
  display.println(result);

  display.setCursor(0, 10);
  display.print("Score: ");
  display.print(score, 1);
  display.println("%");

  // Plot samples in the lower 43 pixels, with automatic vertical scaling.
  float mean = 0.0f;
  for (int i = 0; i < SAMPLE_COUNT; i++) mean += x[i];
  mean /= SAMPLE_COUNT;

  float maxAbs = 1.0f;
  for (int i = 0; i < SAMPLE_COUNT; i++) {
    float a = fabsf(x[i] - mean);
    if (a > maxAbs) maxAbs = a;
  }

  const int top = 22;
  const int height = 40;
  const int mid = top + height / 2;

  display.drawLine(0, mid, 127, mid, SSD1306_WHITE);

  int prevX = 0;
  int prevY = mid;
  for (int i = 0; i < SAMPLE_COUNT; i++) {
    int px = map(i, 0, SAMPLE_COUNT - 1, 0, 127);
    float normalized = (x[i] - mean) / maxAbs;
    int py = mid - (int)(normalized * (height / 2 - 2));
    py = constrain(py, top, top + height);

    if (i > 0) display.drawLine(prevX, prevY, px, py, SSD1306_WHITE);
    prevX = px;
    prevY = py;
  }

  display.display();
  waveformShown = true;
}

bool parseSamples(String line, float* output) {
  int index = 0;
  int start = 0;

  while (start < line.length() && index < SAMPLE_COUNT) {
    int comma = line.indexOf(',', start);
    String token = (comma == -1)
      ? line.substring(start)
      : line.substring(start, comma);
    token.trim();

    if (token.length() == 0) return false;
    char* endPtr = nullptr;
    float value = strtof(token.c_str(), &endPtr);
    if (endPtr == token.c_str() || *endPtr != '\0' || !isfinite(value)) {
      return false;
    }

    output[index++] = value;
    if (comma == -1) break;
    start = comma + 1;
  }

  return index == SAMPLE_COUNT;
}

void handleTrain(String line) {
  // Format: TRAIN,label,s0,s1,...,s127
  int first = line.indexOf(',');
  int second = line.indexOf(',', first + 1);
  if (first < 0 || second < 0) {
    Serial.println("ERR,BAD_TRAIN_FORMAT");
    return;
  }

  String label = line.substring(first + 1, second);
  label.trim();
  int c = classIndex(label);
  if (c < 0) {
    Serial.println("ERR,UNKNOWN_LABEL");
    return;
  }

  String sampleText = line.substring(second + 1);
  if (!parseSamples(sampleText, latestSamples)) {
    Serial.println("ERR,EXPECTED_128_SAMPLES");
    return;
  }

  uint32_t started = micros();
  uint32_t featureStarted = micros();
  extractFeatures(latestSamples, latestFeatures);
  uint32_t featureDuration = micros() - featureStarted;
  uint32_t modelStarted = micros();
  trainExample(c, latestFeatures);
  uint32_t modelDuration = micros() - modelStarted;
  uint32_t saveStarted = micros();
  saveModel();
  uint32_t saveDuration = micros() - saveStarted;
  uint32_t totalDuration = micros() - started;
  Serial.printf(
    "PERF,TRAIN,total_us=%lu,feature_us=%lu,model_us=%lu,save_us=%lu,free_heap=%lu\n",
    (unsigned long)totalDuration,
    (unsigned long)featureDuration,
    (unsigned long)modelDuration,
    (unsigned long)saveDuration,
    (unsigned long)ESP.getFreeHeap()
  );
  Serial.printf("TRAINED,%s,%lu\n", classNames[c],
                (unsigned long)classCounts[c]);
}

void handlePredict(String line) {
  // Format: PREDICT,s0,s1,...,s127
  int comma = line.indexOf(',');
  if (comma < 0 || !parseSamples(line.substring(comma + 1), latestSamples)) {
    Serial.println("ERR,EXPECTED_128_SAMPLES");
    return;
  }

  if (!modelReady) {
    Serial.println("ERR,MODEL_NOT_TRAINED");
    return;
  }

  uint32_t started = micros();
  uint32_t featureStarted = micros();
  extractFeatures(latestSamples, latestFeatures);
  uint32_t featureDuration = micros() - featureStarted;
  float score = 0.0f;
  uint32_t inferenceStarted = micros();
  int c = predictClass(latestFeatures, &score);
  uint32_t inferenceDuration = micros() - inferenceStarted;

  if (c < 0) {
    Serial.println("ERR,NO_TRAINED_CLASSES");
    return;
  }

  uint32_t oledStarted = micros();
  drawWaveform(latestSamples, String(classNames[c]), score);
  uint32_t oledDuration = micros() - oledStarted;
  uint32_t totalDuration = micros() - started;
  Serial.printf(
    "PERF,PREDICT,total_us=%lu,feature_us=%lu,inference_us=%lu,oled_us=%lu,free_heap=%lu\n",
    (unsigned long)totalDuration,
    (unsigned long)featureDuration,
    (unsigned long)inferenceDuration,
    (unsigned long)oledDuration,
    (unsigned long)ESP.getFreeHeap()
  );
  Serial.print("PREDICTION,");
  Serial.print(classNames[c]);
  Serial.print(",");
  Serial.println(score, 1);
}

void handleShow(String line) {
  int first = line.indexOf(',');
  int second = line.indexOf(',', first + 1);
  int third = line.indexOf(',', second + 1);
  if (first < 0 || second < 0 || third < 0) {
    Serial.println("ERR,BAD_SHOW_FORMAT");
    return;
  }

  String label = line.substring(first + 1, second);
  label.trim();
  if (classIndex(label) < 0) {
    Serial.println("ERR,UNKNOWN_LABEL");
    return;
  }

  String scoreText = line.substring(second + 1, third);
  scoreText.trim();
  char* endPtr = nullptr;
  float score = strtof(scoreText.c_str(), &endPtr);
  if (scoreText.length() == 0 || endPtr == scoreText.c_str() || *endPtr != '\0' || !isfinite(score)) {
    Serial.println("ERR,BAD_SCORE");
    return;
  }

  if (!parseSamples(line.substring(third + 1), latestSamples)) {
    Serial.println("ERR,EXPECTED_128_SAMPLES");
    return;
  }

  drawWaveform(latestSamples, label, score);
  Serial.println("SHOWN");
}

void handleCommand(String line) {
  line.trim();
  if (line.length() == 0) return;

  if (line == "PING") {
    Serial.println("PONG");
  } else if (line == "CHECK_CONNECTION") {
    Serial.println("PONG");
    if (!waveformShown) drawIdleScreen();
    blinkStatusLed(CONNECTION_BLINKS);
  } else if (line == "RESET") {
    resetModel();
    saveModel();
    drawIdleScreen();
    Serial.println("RESET_OK");
  } else if (line == "STATUS") {
    Serial.print("STATUS");
    for (int i = 0; i < CLASS_COUNT; i++) {
      Serial.print(",");
      Serial.print(classNames[i]);
      Serial.print(":");
      Serial.print(classCounts[i]);
    }
    Serial.println();
  } else if (line.startsWith("TRAIN,")) {
    handleTrain(line);
  } else if (line.startsWith("PREDICT,")) {
    handlePredict(line);
  } else if (line.startsWith("SHOW,")) {
    handleShow(line);
  } else {
    Serial.println("ERR,UNKNOWN_COMMAND");
  }
}

void setup() {
  Serial.setRxBufferSize(4096);
  Serial.begin(115200);
  delay(500);

  analogReadResolution(12);
  pinMode(ADC_PIN, INPUT);
  pinMode(STATUS_LED, OUTPUT);
  digitalWrite(STATUS_LED, LOW);

  Wire.begin(21, 22);
  if (!display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR)) {
    Serial.println("ERR,OLED_INIT_FAILED");
  } else {
    drawIdleScreen();
  }

  bool loaded = loadModel();
  Serial.println(loaded ? "READY,MODEL_LOADED" : "READY,NO_MODEL");
}

void loop() {
  while (Serial.available()) {
    char ch = (char)Serial.read();
    if (ch == '\n') {
      handleCommand(inputLine);
      inputLine = "";
    } else if (ch != '\r') {
      if (inputLine.length() < 2500) inputLine += ch;
      else {
        inputLine = "";
        Serial.println("ERR,LINE_TOO_LONG");
      }
    }
  }
}
