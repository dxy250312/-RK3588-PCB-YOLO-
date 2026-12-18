#include <Arduino.h>
#include <LiquidCrystal_I2C.h>
#include <string.h>

// Vendor conveyor wiring from the original firmware.
static const uint8_t PWM_PIN = 3;
static const uint8_t IN1_PIN = 4;
static const uint8_t IN2_PIN = 5;
static const uint8_t DIR_PIN = 8;
static const uint8_t SPEED_UP_PIN = 9;
static const uint8_t SPEED_DOWN_PIN = 10;
static const uint8_t STOP_PIN = 11;
static const uint8_t SENSOR_PIN = 13;

static const uint8_t SENSOR_ACTIVE_LEVEL = LOW;
static const unsigned long SENSOR_DEBOUNCE_MS = 30;
static const unsigned long HOST_TIMEOUT_MS = 3000;
static const uint8_t MIN_PWM = 100;
static const uint8_t MAX_PWM = 255;

enum ControllerState {
  SAFE_STOP,
  RUNNING,
  BOARD_HELD,
  WAIT_MANUAL,
  FAULT
};

LiquidCrystal_I2C lcd(0x27, 16, 2);
ControllerState controllerState = SAFE_STOP;
uint8_t pwmSpeed = 180;
bool forwardDirection = true;
unsigned long currentBoardId = 0;
unsigned long lastHostMessageMs = 0;

char rxBuffer[96];
uint8_t rxLength = 0;

bool sensorRaw = false;
bool sensorStable = false;
bool sensorOccupied = false;
unsigned long sensorChangedMs = 0;

bool lastStopButton = HIGH;
bool lastSpeedUpButton = HIGH;
bool lastSpeedDownButton = HIGH;

const char *stateName() {
  switch (controllerState) {
    case SAFE_STOP: return "SAFE_STOP";
    case RUNNING: return "RUNNING";
    case BOARD_HELD: return "BOARD_HELD";
    case WAIT_MANUAL: return "WAIT_MANUAL";
    case FAULT: return "FAULT";
  }
  return "UNKNOWN";
}

void updateDisplay() {
  lcd.setCursor(0, 0);
  lcd.print(stateName());
  lcd.print("                ");
  lcd.setCursor(0, 1);
  lcd.print("V:");
  lcd.print(pwmSpeed);
  lcd.print(" ID:");
  lcd.print(currentBoardId);
  lcd.print("      ");
}

void applyDirection() {
  if (forwardDirection) {
    digitalWrite(IN1_PIN, LOW);
    digitalWrite(IN2_PIN, HIGH);
  } else {
    digitalWrite(IN1_PIN, HIGH);
    digitalWrite(IN2_PIN, LOW);
  }
}

void stopMotor() {
  digitalWrite(IN1_PIN, LOW);
  digitalWrite(IN2_PIN, LOW);
}

void runMotor() {
  analogWrite(PWM_PIN, pwmSpeed);
  applyDirection();
}

void setState(ControllerState nextState) {
  controllerState = nextState;
  if (nextState == RUNNING) {
    runMotor();
  } else {
    stopMotor();
  }
  Serial.print("STATE,");
  Serial.println(stateName());
  updateDisplay();
}

void sendAck(const char *seq, const char *result) {
  Serial.print("ACK,");
  Serial.print(seq);
  Serial.print(',');
  Serial.println(result);
}

void sendError(const char *seq, const char *message) {
  Serial.print("ERROR,");
  Serial.print(seq);
  Serial.print(',');
  Serial.println(message);
}

void emitArrival() {
  currentBoardId++;
  sensorOccupied = true;
  setState(BOARD_HELD);
  Serial.print("EVENT,ARRIVED,");
  Serial.println(currentBoardId);
}

bool parseUnsigned(const char *text, unsigned long &value) {
  if (text == NULL || *text == '\0') return false;
  char *endPtr = NULL;
  value = strtoul(text, &endPtr, 10);
  return endPtr != text && *endPtr == '\0';
}

void processCommand(char *line) {
  char *savePtr = NULL;
  char *command = strtok_r(line, ",", &savePtr);
  char *seq = strtok_r(NULL, ",", &savePtr);
  if (command == NULL || seq == NULL) return;

  lastHostMessageMs = millis();

  if (strcmp(command, "HELLO") == 0) {
    if (controllerState == FAULT) setState(SAFE_STOP);
    sendAck(seq, "READY");
    Serial.print("STATE,");
    Serial.println(stateName());
    return;
  }

  if (strcmp(command, "HEARTBEAT") == 0) {
    sendAck(seq, stateName());
    return;
  }

  if (strcmp(command, "STATUS") == 0) {
    Serial.print("STATUS,");
    Serial.print(seq);
    Serial.print(',');
    Serial.print(stateName());
    Serial.print(',');
    Serial.print(pwmSpeed);
    Serial.print(',');
    Serial.println(currentBoardId);
    return;
  }

  if (strcmp(command, "STOP") == 0) {
    setState(SAFE_STOP);
    sendAck(seq, "SAFE_STOP");
    return;
  }

  if (strcmp(command, "RESET_FAULT") == 0) {
    setState(SAFE_STOP);
    sendAck(seq, "SAFE_STOP");
    return;
  }

  if (strcmp(command, "RUN") == 0) {
    if (controllerState == BOARD_HELD || controllerState == WAIT_MANUAL) {
      sendError(seq, "BOARD_LOCKED");
      return;
    }
    if (digitalRead(SENSOR_PIN) == SENSOR_ACTIVE_LEVEL) {
      if (sensorOccupied && currentBoardId > 0) {
        // A STOP/FAULT may have interrupted an already-held board. Never
        // start through an occupied sensor; re-announce the same board.
        setState(BOARD_HELD);
        Serial.print("EVENT,ARRIVED,");
        Serial.println(currentBoardId);
      } else {
        emitArrival();
      }
      sendAck(seq, "BOARD_HELD");
      return;
    }
    setState(RUNNING);
    sendAck(seq, "RUNNING");
    return;
  }

  if (strcmp(command, "SET_SPEED") == 0) {
    char *speedText = strtok_r(NULL, ",", &savePtr);
    unsigned long requested = 0;
    if (!parseUnsigned(speedText, requested) || requested < MIN_PWM || requested > MAX_PWM) {
      sendError(seq, "BAD_SPEED");
      return;
    }
    pwmSpeed = (uint8_t) requested;
    analogWrite(PWM_PIN, pwmSpeed);
    updateDisplay();
    sendAck(seq, "SPEED_SET");
    return;
  }

  if (strcmp(command, "RESULT") == 0) {
    char *boardText = strtok_r(NULL, ",", &savePtr);
    char *result = strtok_r(NULL, ",", &savePtr);
    unsigned long boardId = 0;
    if (!parseUnsigned(boardText, boardId) || result == NULL || boardId != currentBoardId) {
      sendError(seq, "BOARD_ID_MISMATCH");
      return;
    }
    if (controllerState != BOARD_HELD) {
      sendError(seq, "BAD_STATE");
      return;
    }
    if (strcmp(result, "OK") == 0) {
      setState(RUNNING);
      sendAck(seq, "RUNNING");
      return;
    }
    if (strcmp(result, "NG") == 0) {
      setState(WAIT_MANUAL);
      sendAck(seq, "WAIT_MANUAL");
      return;
    }
    sendError(seq, "BAD_RESULT");
    return;
  }

  if (strcmp(command, "RELEASE") == 0) {
    char *boardText = strtok_r(NULL, ",", &savePtr);
    unsigned long boardId = 0;
    if (!parseUnsigned(boardText, boardId) || boardId != currentBoardId) {
      sendError(seq, "BOARD_ID_MISMATCH");
      return;
    }
    if (controllerState != WAIT_MANUAL) {
      sendError(seq, "BAD_STATE");
      return;
    }
    setState(RUNNING);
    sendAck(seq, "RUNNING");
    return;
  }

  sendError(seq, "UNKNOWN_COMMAND");
}

void readSerial() {
  while (Serial.available() > 0) {
    char c = (char) Serial.read();
    if (c == '\r' || c == '\n') {
      if (rxLength > 0) {
        rxBuffer[rxLength] = '\0';
        processCommand(rxBuffer);
        rxLength = 0;
      }
      continue;
    }
    if (rxLength < sizeof(rxBuffer) - 1) {
      rxBuffer[rxLength++] = c;
    } else {
      rxLength = 0;
      Serial.println("ERROR,0,LINE_TOO_LONG");
    }
  }
}

void monitorSensor() {
  bool rawActive = digitalRead(SENSOR_PIN) == SENSOR_ACTIVE_LEVEL;
  if (rawActive != sensorRaw) {
    sensorRaw = rawActive;
    sensorChangedMs = millis();
  }
  if (millis() - sensorChangedMs < SENSOR_DEBOUNCE_MS) return;
  if (sensorStable == sensorRaw) return;

  sensorStable = sensorRaw;
  if (sensorStable) {
    if (controllerState == RUNNING && !sensorOccupied) emitArrival();
  } else {
    sensorOccupied = false;
    Serial.println("EVENT,SENSOR_CLEAR,0");
  }
}

void monitorButtons() {
  bool stopPressed = digitalRead(STOP_PIN) == LOW;
  bool upPressed = digitalRead(SPEED_UP_PIN) == LOW;
  bool downPressed = digitalRead(SPEED_DOWN_PIN) == LOW;

  if (stopPressed && !lastStopButton) setState(SAFE_STOP);
  if (upPressed && !lastSpeedUpButton && pwmSpeed <= MAX_PWM - 10) {
    pwmSpeed += 10;
    analogWrite(PWM_PIN, pwmSpeed);
    updateDisplay();
  }
  if (downPressed && !lastSpeedDownButton && pwmSpeed >= MIN_PWM + 10) {
    pwmSpeed -= 10;
    analogWrite(PWM_PIN, pwmSpeed);
    updateDisplay();
  }

  lastStopButton = stopPressed;
  lastSpeedUpButton = upPressed;
  lastSpeedDownButton = downPressed;
}

void monitorHostTimeout() {
  if (controllerState == RUNNING && millis() - lastHostMessageMs > HOST_TIMEOUT_MS) {
    controllerState = FAULT;
    stopMotor();
    Serial.println("EVENT,FAULT,HOST_TIMEOUT");
    Serial.println("STATE,FAULT");
    updateDisplay();
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PWM_PIN, OUTPUT);
  pinMode(IN1_PIN, OUTPUT);
  pinMode(IN2_PIN, OUTPUT);
  pinMode(DIR_PIN, INPUT_PULLUP);
  pinMode(SPEED_UP_PIN, INPUT_PULLUP);
  pinMode(SPEED_DOWN_PIN, INPUT_PULLUP);
  pinMode(STOP_PIN, INPUT_PULLUP);
  pinMode(SENSOR_PIN, INPUT);

  forwardDirection = digitalRead(DIR_PIN) == HIGH;
  sensorRaw = digitalRead(SENSOR_PIN) == SENSOR_ACTIVE_LEVEL;
  sensorStable = sensorRaw;
  // A board already covering the sensor at boot must be captured on the first
  // RUN command rather than silently moving through the station.
  sensorOccupied = false;
  analogWrite(PWM_PIN, pwmSpeed);
  stopMotor();

  lcd.init();
  lcd.backlight();
  lcd.begin(16, 2);
  updateDisplay();

  lastHostMessageMs = millis();
  Serial.println("EVENT,READY,VENDOR_IR");
  Serial.println("STATE,SAFE_STOP");
}

void loop() {
  readSerial();
  monitorSensor();
  monitorButtons();
  monitorHostTimeout();
}
