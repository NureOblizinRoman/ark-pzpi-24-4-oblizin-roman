#include <Arduino.h>
#include <ArduinoJson.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <WiFi.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <ctime>

const int SCALE_DATA_PIN = 18;
const int SCALE_CLOCK_PIN = 19;
const int SERVO_PIN = 23;
const int HOPPER_PIN = 26;
const int STOP_PIN = 27;

const int SERVO_CLOSED_DUTY = 3277;
const int SERVO_OPEN_DUTY = 6554;
const int MAX_CYCLES = 30;
const float MAX_PORTION_GRAMS = 100.0f;
const float STABLE_RANGE_GRAMS = 2.0f;

const char *BLE_SERVICE_UUID = "e570c898-32f1-4f48-a3bc-e414acfd8d18";
const char *BLE_CONFIG_UUID = "e570c898-32f1-4f48-a3bc-e414acfd8d19";

Preferences preferences;
BLECharacteristic *configCharacteristic = nullptr;
portMUX_TYPE bleLock = portMUX_INITIALIZER_UNLOCKED;
char bleMessage[512] = {};
bool blePending = false;

String wifiName;
String wifiPassword;
String serverUrl;
String deviceKey;
int feederId = 0;
float tareOffset = 0.0f;
float countsPerGram = 0.0f;
unsigned long pollIntervalMs = 5000;
unsigned long lastPollMs = 0;
unsigned long lastPlanSyncMs = 0;
unsigned long lastWifiTryMs = 0;

struct Plan {
    int id;
    int version;
    float grams;
    time_t nextRun;
};

Plan plans[8];
int planCount = 0;

class ConfigCallbacks : public BLECharacteristicCallbacks {
    void onWrite(BLECharacteristic *characteristic) override {
        String value = characteristic->getValue().c_str();
        if (value.length() >= sizeof(bleMessage)) {
            return;
        }
        portENTER_CRITICAL(&bleLock);
        value.toCharArray(bleMessage, sizeof(bleMessage));
        blePending = true;
        portEXIT_CRITICAL(&bleLock);
    }
};

void loadSettings() {
    wifiName = preferences.getString("wifi", "");
    wifiPassword = preferences.getString("password", "");
    serverUrl = preferences.getString("server", "");
    deviceKey = preferences.getString("device_key", "");
    feederId = preferences.getInt("feeder_id", 0);
    tareOffset = preferences.getFloat("tare", 0.0f);
    countsPerGram = preferences.getFloat("scale", 0.0f);
    pollIntervalMs = preferences.getUInt("poll_ms", 5000);
}

void saveSettings() {
    preferences.putString("wifi", wifiName);
    preferences.putString("password", wifiPassword);
    preferences.putString("server", serverUrl);
    preferences.putString("device_key", deviceKey);
    preferences.putInt("feeder_id", feederId);
    preferences.putFloat("tare", tareOffset);
    preferences.putFloat("scale", countsPerGram);
    preferences.putUInt("poll_ms", pollIntervalMs);
}

void startBle() {
    BLEDevice::init("PetFeeder-Setup");
    BLEServer *server = BLEDevice::createServer();
    BLEService *service = server->createService(BLE_SERVICE_UUID);
    configCharacteristic = service->createCharacteristic(
        BLE_CONFIG_UUID,
        BLECharacteristic::PROPERTY_READ | BLECharacteristic::PROPERTY_WRITE
    );
    configCharacteristic->setCallbacks(new ConfigCallbacks());
    configCharacteristic->setValue("ready");
    service->start();
    server->getAdvertising()->start();
}

bool rawScale(float &value) {
    unsigned long started = millis();
    while (digitalRead(SCALE_DATA_PIN) == HIGH) {
        if (millis() - started > 200) {
            return false;
        }
        delay(1);
    }
    uint32_t bits = 0;
    for (int i = 0; i < 24; i++) {
        digitalWrite(SCALE_CLOCK_PIN, HIGH);
        delayMicroseconds(1);
        bits = (bits << 1) | digitalRead(SCALE_DATA_PIN);
        digitalWrite(SCALE_CLOCK_PIN, LOW);
        delayMicroseconds(1);
    }
    digitalWrite(SCALE_CLOCK_PIN, HIGH);
    delayMicroseconds(1);
    digitalWrite(SCALE_CLOCK_PIN, LOW);
    int32_t signedValue = bits & 0x800000 ? bits | 0xFF000000 : bits;
    value = static_cast<float>(signedValue);
    return true;
}

bool stableMass(float &grams) {
    if (std::fabs(countsPerGram) < 1.0f) {
        return false;
    }
    float minimum = INFINITY;
    float maximum = -INFINITY;
    float total = 0.0f;
    for (int i = 0; i < 3; i++) {
        float raw;
        if (!rawScale(raw)) {
            return false;
        }
        float mass = (raw - tareOffset) / countsPerGram;
        minimum = std::min(minimum, mass);
        maximum = std::max(maximum, mass);
        total += mass;
    }
    grams = std::max(0.0f, total / 3.0f);
    return maximum - minimum <= STABLE_RANGE_GRAMS;
}

bool stopPressed() {
    return digitalRead(STOP_PIN) == LOW;
}

bool hopperEmpty() {
    return digitalRead(HOPPER_PIN) == LOW;
}

bool dispensePulse() {
    ledcWrite(SERVO_PIN, SERVO_OPEN_DUTY);
    unsigned long started = millis();
    while (millis() - started < 180) {
        if (stopPressed()) {
            ledcWrite(SERVO_PIN, SERVO_CLOSED_DUTY);
            return false;
        }
        delay(10);
    }
    ledcWrite(SERVO_PIN, SERVO_CLOSED_DUTY);
    delay(250);
    return true;
}

int request(const String &method, const String &path,
            const String &body, String &response) {
    if (WiFi.status() != WL_CONNECTED || serverUrl.isEmpty()) {
        return -1;
    }
    WiFiClient network;
    HTTPClient http;
    if (!http.begin(network, serverUrl + path)) {
        return -1;
    }
    http.setTimeout(3000);
    http.addHeader("X-Device-Key", deviceKey);
    int status;
    if (method == "GET") {
        status = http.GET();
    } else {
        http.addHeader("Content-Type", "application/json");
        status = http.POST(body);
    }
    response = status > 0 ? http.getString() : "";
    http.end();
    return status;
}

int postJson(const String &path, JsonDocument &data, String &response) {
    String body;
    serializeJson(data, body);
    return request("POST", path, body, response);
}

void queueEvent(const String &type, const String &details) {
    JsonDocument event;
    event["feeder_id"] = feederId;
    event["event_type"] = type;
    event["details"] = details.substring(0, 500);
    String body;
    serializeJson(event, body);
    preferences.putString("event", body);
}

void flushEvent() {
    String pending = preferences.getString("event", "");
    if (pending.isEmpty()) {
        return;
    }
    String response;
    if (request("POST", "/events", pending, response) == 201) {
        preferences.remove("event");
    }
}

void saveReceipt(JsonDocument &receipt) {
    String body;
    serializeJson(receipt, body);
    preferences.putString("receipt", body);
}

void flushReceipt() {
    String pending = preferences.getString("receipt", "");
    if (pending.isEmpty()) {
        return;
    }
    JsonDocument receipt;
    if (deserializeJson(receipt, pending)) {
        return;
    }
    if (!receipt["complete"].as<bool>() &&
        !receipt["interruption_reported"].as<bool>()) {
        queueEvent("restart_interrupted", receipt["operation_id"].as<String>());
        receipt["interruption_reported"] = true;
        saveReceipt(receipt);
    }
    int commandId = receipt["command_id"] | 0;
    String operationId = receipt["operation_id"].as<String>();
    String response;
    if (commandId == 0) {
        JsonDocument command;
        command["operation_id"] = operationId;
        command["feeder_id"] = feederId;
        command["plan_id"] = receipt["plan_id"].as<int>();
        command["plan_version"] = receipt["plan_version"].as<int>();
        command["requested_grams"] = receipt["requested_grams"].as<float>();
        command["source"] = "schedule";
        int status = postJson("/device/commands", command, response);
        if (status == 409) {
            status = request(
                "GET", "/device/commands/by-operation/" + operationId,
                "", response
            );
        }
        if (status != 201 && status != 200) {
            if (status == 409 || status == 422) {
                queueEvent("offline_result_unlinked", operationId);
                preferences.remove("receipt");
            }
            return;
        }
        JsonDocument saved;
        if (deserializeJson(saved, response)) {
            return;
        }
        commandId = saved["id"] | 0;
        if (commandId <= 0) {
            return;
        }
        receipt["command_id"] = commandId;
        saveReceipt(receipt);
    }
    JsonDocument measurement;
    measurement["command_id"] = commandId;
    measurement["phase"] = "before";
    measurement["mass_grams"] = receipt["before"].as<float>();
    measurement["reliable"] = receipt["before_reliable"].as<bool>();
    int status = postJson("/measurements", measurement, response);
    if (status != 201 && status != 409) {
        return;
    }
    measurement["phase"] = "after";
    measurement["mass_grams"] = receipt["after"].as<float>();
    measurement["reliable"] = receipt["after_reliable"].as<bool>();
    status = postJson("/measurements", measurement, response);
    if (status == 201 || status == 409) {
        preferences.remove("receipt");
    }
}

void executeCommand(int commandId, int planId, int planVersion,
                    const String &operationId, float requestedGrams) {
    if (!preferences.getString("receipt", "").isEmpty() ||
        preferences.getString("last_operation", "") == operationId) {
        return;
    }
    if (requestedGrams <= 0 || requestedGrams > MAX_PORTION_GRAMS) {
        queueEvent("command_rejected", operationId);
        return;
    }
    float before = 0.0f;
    bool beforeReliable = stableMass(before);
    JsonDocument receipt;
    receipt["command_id"] = commandId;
    receipt["plan_id"] = planId;
    receipt["plan_version"] = planVersion;
    receipt["operation_id"] = operationId;
    receipt["requested_grams"] = requestedGrams;
    receipt["before"] = before;
    receipt["after"] = before;
    receipt["before_reliable"] = beforeReliable;
    receipt["after_reliable"] = false;
    receipt["complete"] = false;
    saveReceipt(receipt);
    preferences.putString("last_operation", operationId);

    float after = before;
    bool afterReliable = beforeReliable;
    String reason = "";
    if (!beforeReliable) {
        reason = "scale_unstable";
    } else if (stopPressed()) {
        reason = "stop_button";
    } else if (hopperEmpty()) {
        reason = "hopper_empty";
    } else {
        for (int cycle = 0; cycle < MAX_CYCLES; cycle++) {
            if (after - before >= requestedGrams) {
                break;
            }
            if (stopPressed() || hopperEmpty()) {
                reason = stopPressed() ? "stop_button" : "hopper_empty";
                break;
            }
            if (!dispensePulse()) {
                reason = "stop_button";
                break;
            }
            if (!stableMass(after)) {
                afterReliable = false;
                reason = "scale_unstable";
                break;
            }
        }
        if (reason.isEmpty() && after - before < requestedGrams) {
            reason = "cycle_limit";
        }
    }
    ledcWrite(SERVO_PIN, SERVO_CLOSED_DUTY);
    receipt["after"] = after;
    receipt["after_reliable"] = afterReliable;
    receipt["complete"] = true;
    saveReceipt(receipt);
    if (!reason.isEmpty()) {
        queueEvent(reason, operationId);
    }
    flushReceipt();
    flushEvent();
}

void loadPlans(const String &data) {
    JsonDocument document;
    if (deserializeJson(document, data)) {
        return;
    }
    planCount = 0;
    for (JsonObjectConst item : document.as<JsonArrayConst>()) {
        if (planCount >= 8) {
            break;
        }
        Plan &plan = plans[planCount++];
        plan.id = item["id"] | 0;
        plan.version = item["version"] | 0;
        plan.grams = item["portion_grams"] | 0.0f;
        plan.nextRun = item["next_run_epoch"] | 0;
    }
}

void savePlans() {
    JsonDocument document;
    JsonArray array = document.to<JsonArray>();
    for (int i = 0; i < planCount; i++) {
        JsonObject item = array.add<JsonObject>();
        item["id"] = plans[i].id;
        item["version"] = plans[i].version;
        item["portion_grams"] = plans[i].grams;
        item["next_run_epoch"] = plans[i].nextRun;
    }
    String body;
    serializeJson(document, body);
    preferences.putString("plans", body);
}

void syncPlans() {
    String response;
    if (request("GET", "/device/plans", "", response) == 200) {
        loadPlans(response);
        savePlans();
    }
}

void processSchedule() {
    time_t now = time(nullptr);
    if (now < 1700000000) {
        return;
    }
    for (int i = 0; i < planCount; i++) {
        Plan &plan = plans[i];
        if (plan.nextRun <= 0 || now < plan.nextRun) {
            continue;
        }
        time_t due = plan.nextRun;
        if (now - due > 300) {
            plan.nextRun += 86400;
            savePlans();
            continue;
        }
        String operationId = "plan-" + String(plan.id) + "-" + String(due);
        if (preferences.getString("last_operation", "") == operationId) {
            plan.nextRun += 86400;
            savePlans();
            continue;
        }
        int commandId = 0;
        if (WiFi.status() == WL_CONNECTED) {
            JsonDocument command;
            command["operation_id"] = operationId;
            command["feeder_id"] = feederId;
            command["plan_id"] = plan.id;
            command["plan_version"] = plan.version;
            command["requested_grams"] = plan.grams;
            command["source"] = "schedule";
            String response;
            int status = postJson("/device/commands", command, response);
            if (status == 409) {
                status = request(
                    "GET", "/device/commands/by-operation/" + operationId,
                    "", response
                );
            }
            if (status != 201 && status != 200) {
                continue;
            }
            JsonDocument saved;
            if (deserializeJson(saved, response)) {
                continue;
            }
            commandId = saved["id"] | 0;
        }
        plan.nextRun += 86400;
        savePlans();
        executeCommand(
            commandId, plan.id, plan.version, operationId, plan.grams
        );
        return;
    }
}

void pollCommand() {
    String response;
    if (request("GET", "/device/commands/next", "", response) != 200 ||
        response == "null") {
        return;
    }
    JsonDocument command;
    if (deserializeJson(command, response)) {
        return;
    }
    executeCommand(
        command["id"] | 0,
        command["plan_id"] | 0,
        command["plan_version"] | 0,
        command["operation_id"].as<String>(),
        command["requested_grams"] | 0.0f
    );
}

void handleBle() {
    char message[sizeof(bleMessage)];
    portENTER_CRITICAL(&bleLock);
    bool ready = blePending;
    if (ready) {
        memcpy(message, bleMessage, sizeof(message));
        blePending = false;
    }
    portEXIT_CRITICAL(&bleLock);
    if (!ready) {
        return;
    }
    JsonDocument data;
    if (deserializeJson(data, message)) {
        configCharacteristic->setValue("invalid_json");
        return;
    }
    String action = data["action"] | "";
    if (!deviceKey.isEmpty() && data["auth"].as<String>() != deviceKey) {
        configCharacteristic->setValue("unauthorized");
        return;
    }
    if (action == "configure") {
        wifiName = data["ssid"] | "";
        wifiPassword = data["password"] | "";
        serverUrl = data["server"] | "";
        deviceKey = data["device_key"] | "";
        feederId = data["feeder_id"] | 0;
        pollIntervalMs = constrain(data["poll_ms"] | 5000, 3000, 60000);
        saveSettings();
        configCharacteristic->setValue("configured");
    } else if (action == "tare") {
        float raw;
        if (rawScale(raw)) {
            tareOffset = raw;
            saveSettings();
            configCharacteristic->setValue("tared");
        } else {
            configCharacteristic->setValue("scale_unavailable");
        }
    } else if (action == "calibrate") {
        float known = data["known_grams"] | 0.0f;
        float raw;
        if (known > 0 && rawScale(raw) && std::fabs(raw - tareOffset) > 1) {
            countsPerGram = (raw - tareOffset) / known;
            saveSettings();
            configCharacteristic->setValue("calibrated");
        } else {
            configCharacteristic->setValue("calibration_failed");
        }
    } else if (action == "reset") {
        preferences.clear();
        configCharacteristic->setValue("resetting");
        delay(100);
        ESP.restart();
    } else if (action == "restart") {
        configCharacteristic->setValue("restarting");
        delay(100);
        ESP.restart();
    } else {
        configCharacteristic->setValue("unknown_action");
    }
}

void connectWifi() {
    if (wifiName.isEmpty() || WiFi.status() == WL_CONNECTED) {
        return;
    }
    WiFi.begin(wifiName.c_str(), wifiPassword.c_str());
    unsigned long started = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - started < 5000) {
        delay(100);
    }
    if (WiFi.status() == WL_CONNECTED) {
        configTime(0, 0, "pool.ntp.org");
        syncPlans();
    }
}

void setup() {
    Serial.begin(115200);
    pinMode(SCALE_DATA_PIN, INPUT);
    pinMode(SCALE_CLOCK_PIN, OUTPUT);
    digitalWrite(SCALE_CLOCK_PIN, LOW);
    pinMode(HOPPER_PIN, INPUT_PULLUP);
    pinMode(STOP_PIN, INPUT_PULLUP);
    ledcAttach(SERVO_PIN, 50, 16);
    ledcWrite(SERVO_PIN, SERVO_CLOSED_DUTY);
    preferences.begin("petfeeder", false);
    loadSettings();
    loadPlans(preferences.getString("plans", "[]"));
    WiFi.setSleep(true);
    if (stopPressed() || deviceKey.isEmpty()) {
        startBle();
    }
    connectWifi();
}

void loop() {
    if (configCharacteristic != nullptr) {
        handleBle();
    }
    if (WiFi.status() != WL_CONNECTED && millis() - lastWifiTryMs > 30000) {
        lastWifiTryMs = millis();
        connectWifi();
    }
    if (WiFi.status() == WL_CONNECTED) {
        flushReceipt();
        flushEvent();
        if (millis() - lastPlanSyncMs > 600000) {
            lastPlanSyncMs = millis();
            syncPlans();
        }
    }
    if (preferences.getString("receipt", "").isEmpty()) {
        processSchedule();
        if (WiFi.status() == WL_CONNECTED &&
            millis() - lastPollMs > pollIntervalMs) {
            lastPollMs = millis();
            pollCommand();
        }
    }
    delay(100);
}
