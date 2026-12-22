package ua.nure.petfeeder

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Base64
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject


class MainActivity : Activity() {
    private val serviceId = UUID.fromString("e570c898-32f1-4f48-a3bc-e414acfd8d18")
    private val configId = UUID.fromString("e570c898-32f1-4f48-a3bc-e414acfd8d19")
    private val handler = Handler(Looper.getMainLooper())
    private val preferences by lazy { getSharedPreferences("petfeeder", MODE_PRIVATE) }
    private lateinit var serverUrl: EditText
    private lateinit var apiKey: EditText
    private lateinit var feederId: EditText
    private lateinit var portionGrams: EditText
    private lateinit var statusText: TextView
    private var deviceKey = ""
    private var scanCallback: ScanCallback? = null
    private var gatt: BluetoothGatt? = null

    private val poll = object : Runnable {
        override fun run() {
            if (apiKey.text.isNotBlank() && feederId.text.isNotBlank()) refresh()
            handler.postDelayed(this, 30000)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        serverUrl = findViewById(R.id.serverUrl)
        apiKey = findViewById(R.id.apiKey)
        feederId = findViewById(R.id.feederId)
        portionGrams = findViewById(R.id.portionGrams)
        statusText = findViewById(R.id.statusText)
        serverUrl.setText(preferences.getString("server", "http://10.0.2.2:8000"))
        apiKey.setText(preferences.getString("api_key", ""))
        feederId.setText(preferences.getInt("feeder_id", 0).takeIf { it > 0 }?.toString() ?: "")
        deviceKey = preferences.getString("device_key", "") ?: ""
        createNotificationChannel()
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 8)
        }
        findViewById<Button>(R.id.scanQr).setOnClickListener { scanQr() }
        findViewById<Button>(R.id.tare).setOnClickListener { tare() }
        findViewById<Button>(R.id.manualFeed).setOnClickListener { manualFeed() }
        findViewById<Button>(R.id.addPhoto).setOnClickListener { choosePhoto() }
        findViewById<Button>(R.id.refresh).setOnClickListener { refresh() }
    }

    override fun onResume() {
        super.onResume()
        handler.post(poll)
    }

    override fun onPause() {
        handler.removeCallbacks(poll)
        super.onPause()
    }

    override fun onDestroy() {
        gatt?.close()
        super.onDestroy()
    }

    private fun show(message: String) {
        runOnUiThread { statusText.text = message }
    }

    private fun saveSettings() {
        preferences.edit()
            .putString("server", serverUrl.text.toString().trimEnd('/'))
            .putString("api_key", apiKey.text.toString().trim())
            .putInt("feeder_id", feederId.text.toString().toIntOrNull() ?: 0)
            .putString("device_key", deviceKey)
            .apply()
    }

    private fun request(method: String, path: String, body: JSONObject? = null,
                        onSuccess: (String) -> Unit) {
        saveSettings()
        val base = serverUrl.text.toString().trimEnd('/')
        val key = apiKey.text.toString().trim()
        if (key.isEmpty()) {
            show("Введіть ключ власника")
            return
        }
        Thread {
            try {
                val connection = URL(base + path).openConnection() as HttpURLConnection
                connection.requestMethod = method
                connection.connectTimeout = 5000
                connection.readTimeout = 5000
                connection.setRequestProperty("X-API-Key", key)
                if (body != null) {
                    connection.doOutput = true
                    connection.setRequestProperty("Content-Type", "application/json")
                    connection.outputStream.use {
                        it.write(body.toString().toByteArray(Charsets.UTF_8))
                    }
                }
                val status = connection.responseCode
                val stream = if (status in 200..299) connection.inputStream
                             else connection.errorStream
                val result = stream?.bufferedReader()?.use { it.readText() } ?: ""
                connection.disconnect()
                if (status in 200..299) runOnUiThread { onSuccess(result) }
                else show("HTTP $status: $result")
            } catch (error: Exception) {
                show("Помилка з’єднання: ${error.message}")
            }
        }.start()
    }

    private fun scanQr() {
        GmsBarcodeScanning.getClient(this).startScan()
            .addOnSuccessListener { barcode ->
                try {
                    val data = JSONObject(barcode.rawValue ?: "")
                    val id = data.getInt("feeder_id")
                    val scannedKey = data.getString("device_key")
                    feederId.setText(id.toString())
                    request("GET", "/feeders/$id") {
                        deviceKey = scannedKey
                        saveSettings()
                        show("Годівницю #$id прив’язано")
                    }
                } catch (_: Exception) {
                    show("QR-код не містить даних годівниці")
                }
            }
            .addOnFailureListener { show("Сканування: ${it.message}") }
    }

    private fun manualFeed() {
        val id = feederId.text.toString().toIntOrNull()
        val grams = portionGrams.text.toString().toDoubleOrNull()
        if (id == null || grams == null || grams <= 0) {
            show("Вкажіть годівницю та додатну масу")
            return
        }
        val body = JSONObject()
            .put("operation_id", UUID.randomUUID().toString())
            .put("feeder_id", id)
            .put("plan_id", JSONObject.NULL)
            .put("plan_version", JSONObject.NULL)
            .put("requested_grams", grams)
            .put("source", "manual")
        request("POST", "/commands", body) {
            show("Створено команду #${JSONObject(it).getInt("id")}")
        }
    }

    private fun refresh() {
        val id = feederId.text.toString().toIntOrNull() ?: return
        request("GET", "/events?feeder_id=$id") { body ->
            val events = JSONArray(body)
            if (events.length() == 0) {
                show("Для годівниці #$id подій ще немає")
                return@request
            }
            val last = events.getJSONObject(events.length() - 1)
            val lastId = last.getInt("id")
            val seen = preferences.getInt("last_event_$id", lastId)
            if (lastId > seen) notifyEvent(last)
            preferences.edit().putInt("last_event_$id", lastId).apply()
            show("Остання подія: ${last.getString("event_type")}, ${last.getString("created_at")}")
        }
    }

    private fun createNotificationChannel() {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.createNotificationChannel(NotificationChannel(
            "feeder-events", "Події годівниці", NotificationManager.IMPORTANCE_DEFAULT
        ))
    }

    private fun notifyEvent(event: JSONObject) {
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) return
        val notification = Notification.Builder(this, "feeder-events")
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("PetFeeder: ${event.getString("event_type")}")
            .setContentText(event.optString("details"))
            .setAutoCancel(true)
            .build()
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.notify(event.getInt("id"), notification)
    }

    private fun choosePhoto() {
        val intent = Intent(Intent.ACTION_GET_CONTENT).setType("image/*")
        startActivityForResult(intent, 9)
    }

    @Deprecated("Activity result API is kept for this small Android client")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != 9 || resultCode != RESULT_OK) return
        val uri = data?.data ?: return
        val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: return
        if (bytes.size > 1_000_000) {
            show("Фото має бути до 1 МБ")
            return
        }
        val id = feederId.text.toString().toIntOrNull() ?: return
        val body = JSONObject()
            .put("feeder_id", id)
            .put("action", "refill")
            .put("note", "Фото після поповнення")
            .put("photo_base64", Base64.encodeToString(bytes, Base64.NO_WRAP))
        request("POST", "/maintenance", body) { show("Фото поповнення збережено") }
    }

    private fun blePermissions(): Array<String> = if (Build.VERSION.SDK_INT >= 31) {
        arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
    } else {
        arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
    }

    @SuppressLint("MissingPermission")
    private fun tare() {
        if (deviceKey.isEmpty()) {
            show("Спочатку прив’яжіть годівницю через QR-код")
            return
        }
        val missing = blePermissions().filter {
            checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isNotEmpty()) {
            requestPermissions(missing.toTypedArray(), 7)
            return
        }
        val manager = getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager
        val scanner = manager.adapter?.bluetoothLeScanner
        if (scanner == null) {
            show("Bluetooth недоступний")
            return
        }
        val callback = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                if (result.device.name != "PetFeeder-Setup") return
                scanner.stopScan(this)
                scanCallback = null
                gatt = result.device.connectGatt(this@MainActivity, false, gattCallback)
            }
        }
        scanCallback = callback
        scanner.startScan(callback)
        show("Пошук PetFeeder-Setup через BLE")
        handler.postDelayed({
            if (scanCallback === callback) {
                scanner.stopScan(callback)
                scanCallback = null
                show("Пристрій не знайдено. Увімкніть режим налаштування")
            }
        }, 10000)
    }

    private val gattCallback = object : BluetoothGattCallback() {
        @SuppressLint("MissingPermission")
        override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_CONNECTED) gatt.discoverServices()
            else if (newState == BluetoothProfile.STATE_DISCONNECTED) gatt.close()
        }

        @SuppressLint("MissingPermission")
        override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
            val characteristic = gatt.getService(serviceId)?.getCharacteristic(configId)
            if (characteristic == null) {
                show("BLE-характеристику не знайдено")
                gatt.disconnect()
                return
            }
            val data = JSONObject().put("action", "tare").put("auth", deviceKey)
            characteristic.value = data.toString().toByteArray(Charsets.UTF_8)
            gatt.writeCharacteristic(characteristic)
        }

        @SuppressLint("MissingPermission")
        override fun onCharacteristicWrite(
            gatt: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
            status: Int
        ) {
            show(if (status == BluetoothGatt.GATT_SUCCESS)
                "Команду тарування передано" else "Помилка BLE: $status")
            gatt.disconnect()
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == 7 && grantResults.isNotEmpty() &&
            grantResults.all { it == PackageManager.PERMISSION_GRANTED }
        ) tare()
    }
}
