package com.charvi.ai

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.Calendar
import java.util.Locale
import java.util.TimeZone
import java.util.concurrent.Executors

class CharviForegroundService : Service(), TextToSpeech.OnInitListener {
    private val CHANNEL_ID = "charvi_v10_dark_vip"
    private val mainHandler = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private var speechRecognizer: SpeechRecognizer? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    @Volatile private var isSpeaking = false
    private var speakingTimeoutRunnable: Runnable? = null
    private var recognizerWatchdog: Runnable? = null
    @Volatile private var isAwakeAndActive = true
    @Volatile private var manualLifeOverride: String? = null
    private var wakeLock: PowerManager.WakeLock? = null
    private val prefs by lazy { getSharedPreferences("charvi_vip100", MODE_PRIVATE) }
    private val chatHistory = java.util.Collections.synchronizedList(mutableListOf<Pair<String, String>>())

    override fun onCreate() {
        super.onCreate()
        isRunning = true
        acquirePartialWakeLock()
        createNotificationChannel()
        startForeground(1001, buildMinimalNotification())
        tts = TextToSpeech(this, this)
        syncLongTermMemoryFromCloud()
        startContinuousListening()
        startRecognizerWatchdog()
    }

    private fun isStopCommand(text: String): Boolean {
        val cleaned = text.lowercase(Locale.ROOT).trim()
        val exactOrWordStop = listOf("থাম", "থামো", "থামুন", "stop")
        val tokens = cleaned.split(Regex("[\\s,।.!?]+")).filter { it.isNotEmpty() }
        return tokens.any { tok -> exactOrWordStop.contains(tok) }
    }

    private fun isUrgentCommand(text: String): Boolean {
        val lower = text.lowercase(Locale.ROOT)
        val urgentMarkers = listOf(
            "আর্জেন্ট", "জরুরি", "জরুরী", "urgent", "এখনই", "তাড়াতাড়ি", "তাড়াতাড়ি", "অবশ্যই করতে হবে"
        )
        return urgentMarkers.any { lower.contains(it) }
    }

    private fun extractDirectRename(spoken: String): String? {
        val patterns = listOf(
            Regex("(?:এখন থেকে\\s+)?তোমার নাম\\s+(.+?)\\s*(?:রাখলাম|হলো|দাও|করো|করে দাও|বলে ডাকব)?$"),
            Regex("(?:change your name to|rename yourself to)\\s+(.+)$", RegexOption.IGNORE_CASE)
        )
        for (pat in patterns) {
            val m = pat.find(spoken.trim())
            if (m != null) {
                val candidate = m.groupValues[1].trim().trim('"', '\'', '।', '!')
                if (candidate.isNotEmpty() && candidate.length <= 32) {
                    return candidate
                }
            }
        }
        return null
    }

    private data class RoutineState(
        val busy: Boolean,
        val activityLabel: String,
        val busyMessage: String
    )

    private fun getCurrentDailyRoutineState(): RoutineState {
        manualLifeOverride?.let { override ->
            return when (override) {
                "breakfast" -> RoutineState(true, "সকালের নাস্তা", "এখন আমি সকালের নাস্তা করছি, তাই কাজ করতে পারব না। কাজটা আর্জেন্ট হলে বলুন, করে দিচ্ছি।")
                "afternoon_snack" -> RoutineState(true, "বিকালের নাস্তা", "এখন আমি বিকালে নাস্তা করছি, তাই কাজ করতে পারব না। কাজটা আর্জেন্ট হলে বলুন।")
                "night_snack" -> RoutineState(true, "রাতের নাস্তা", "এখন আমি রাতে নাস্তা করছি, তাই কাজ করতে পারব না। কাজটা আর্জেন্ট হলে বলুন।")
                "play" -> RoutineState(true, "প্লে / খেলা", "এখন আমি প্লে করছি বা খেলছি, তাই কাজ করতে পারব না। কাজটা আর্জেন্ট হলে বলুন, এখনই করছি।")
                else -> RoutineState(false, "ওমেগা ফ্রি মোড", "")
            }
        }

        val cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Dhaka"))
        val hour = cal.get(Calendar.HOUR_OF_DAY)
        val minute = cal.get(Calendar.MINUTE)
        val minsOfDay = hour * 60 + minute

        if (minsOfDay in 480..540) {
            return RoutineState(
                true,
                "সকালের নাস্তা",
                "এখন আমি সকালের নাস্তা করছি, তাই কাজ করতে পারব না। কাজটা আর্জেন্ট হলে বলুন।"
            )
        }
        if (minsOfDay in 990..1050) {
            return RoutineState(
                true,
                "বিকালের নাস্তা",
                "এখন আমি বিকালে নাস্তা করছি, তাই কাজ করতে পারব না। কাজটা আর্জেন্ট হলে বলুন।"
            )
        }
        if (minsOfDay in 1290..1350) {
            return RoutineState(
                true,
                "রাতের নাস্তা",
                "এখন আমি রাতে নাস্তা করছি, তাই কাজ করতে পারব না। কাজটা আর্জেন্ট হলে বলুন।"
            )
        }
        if (minsOfDay in 840..870 || minsOfDay in 1170..1200) {
            return RoutineState(
                true,
                "প্লে / খেলা",
                "এখন আমি প্লে করছি বা খেলছি, তাই কাজ করতে পারব না। কাজটা আর্জেন্ট হলে বলুন।"
            )
        }

        return RoutineState(false, "ওমেগা রুটিন", "")
    }

    private fun stopSpeakingImmediatelyAndListen() {
        mainHandler.post {
            try {
                tts?.stop()
            } catch (_: Exception) {}
            isSpeaking = false
            restartRecognizer(force = true)
        }
    }

    private fun acquirePartialWakeLock() {
        try {
            val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Charvi::DarkVipLock").apply {
                acquire()
            }
        } catch (_: Exception) {}
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == "STOP_SERVICE") {
            stopSelf()
            return START_NOT_STICKY
        }
        return START_NOT_STICKY
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID, "CHARVI Foreground Assistant", NotificationManager.IMPORTANCE_MIN
            ).apply {
                setShowBadge(false)
                enableLights(false)
                enableVibration(false)
            }
            getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }

    private fun buildMinimalNotification(): Notification {
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        return builder
            .setContentTitle("CHARVI Assistant is active")
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setOngoing(true)
            .build()
    }

    private fun getSavedName(): String = prefs.getString("assistant_name", "Charvi") ?: "Charvi"

    
    private fun startRecognizerWatchdog() {
        recognizerWatchdog?.let { mainHandler.removeCallbacks(it) }
        recognizerWatchdog = object : Runnable {
            override fun run() {
                if (isRunning && !isSpeaking) {
                    restartRecognizer(force = false)
                }
                mainHandler.postDelayed(this, 8000L)
            }
        }.also { mainHandler.postDelayed(it, 8000L) }
    }

    private fun startContinuousListening() {
        if (checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) return
        mainHandler.post {
            try {
                speechRecognizer?.destroy()
                speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this).apply {
                    setRecognitionListener(object : RecognitionListener {
                        override fun onReadyForSpeech(params: Bundle?) {}
                        override fun onBeginningOfSpeech() {}
                        override fun onRmsChanged(rmsdB: Float) {}
                        override fun onBufferReceived(buffer: ByteArray?) {}
                        override fun onEndOfSpeech() {}
                        override fun onError(error: Int) {
                            mainHandler.postDelayed({ restartRecognizer(force = isSpeaking) }, 220)
                        }
                        override fun onPartialResults(partialResults: Bundle?) {
                            if (!isSpeaking) return
                            val partial = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                                ?.joinToString(" ")?.trim() ?: ""
                            if (partial.isNotEmpty() && isStopCommand(partial)) {
                                stopSpeakingImmediatelyAndListen()
                            }
                        }
                        override fun onResults(results: Bundle?) {
                            val candidates = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                                ?: arrayListOf()
                            val spoken = candidates.firstOrNull()?.trim() ?: ""
                            val combined = candidates.joinToString(" ").trim()

                            if (isSpeaking) {
                                if (isStopCommand(spoken) || isStopCommand(combined)) {
                                    stopSpeakingImmediatelyAndListen()
                                } else {
                                    restartRecognizer(force = true)
                                }
                                return
                            }

                            if (spoken.isNotEmpty()) {
                                handleVoiceInput(spoken)
                            } else {
                                restartRecognizer()
                            }
                        }
                        override fun onEvent(eventType: Int, params: Bundle?) {}
                    })
                }
                restartRecognizer(force = true)
            } catch (_: Exception) {}
        }
    }

    private fun restartRecognizer(force: Boolean = false) {
        if (!isRunning) return
        if (isSpeaking && !force) return
        mainHandler.post {
            try {
                val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE, "bn-BD")
                    putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                    putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 4)
                }
                speechRecognizer?.startListening(intent)
            } catch (_: Exception) {
                mainHandler.postDelayed({ restartRecognizer(force = force) }, 380)
            }
        }
    }

    private fun handleVoiceInput(spoken: String) {
        if (isStopCommand(spoken)) {
            stopSpeakingImmediatelyAndListen()
            return
        }

        val currentName = getSavedName().lowercase(Locale.ROOT)
        val lower = spoken.lowercase(Locale.ROOT).trim()

        val directNewName = extractDirectRename(spoken)
        if (directNewName != null) {
            prefs.edit().putString("assistant_name", directNewName).apply()
            speak("ঠিক আছে, এখন থেকে আমার নাম $directNewName। বলুন কী করতে হবে?")
            return
        }

        if (lower.contains("নাস্তা করো") || lower.contains("নাস্তা খাও") || lower.contains("breakfast mode")) {
            manualLifeOverride = "breakfast"
            speak("ঠিক আছে, আমি এখন নাস্তা করছি। কাজ থাকলে আর্জেন্ট বলবেন।")
            return
        }
        if (lower.contains("প্লে করো") || lower.contains("খেলতে যাও") || lower.contains("play mode")) {
            manualLifeOverride = "play"
            speak("ঠিক আছে, আমি এখন প্লে করছি বা খেলছি। আর্জেন্ট কাজ থাকলে বলবেন।")
            return
        }
        if (lower.contains("ফ্রি হও") || lower.contains("রুটিন স্বাভাবিক") || lower.contains("free mode")) {
            manualLifeOverride = null
            speak("ঠিক আছে, আমি এখন ওমেগা মাস্টারমাইন্ড কাজের জন্য প্রস্তুত।")
            return
        }

        val isWakeOn = (lower.contains("hey $currentName on") ||
                lower.contains("হেই $currentName অন") ||
                lower.contains("হে $currentName অন") ||
                lower == "$currentName on" ||
                lower == "$currentName অন" ||
                lower == "অন হও" ||
                lower == "চালু হও")

        val isSleepOff = (lower.contains("hey $currentName off") ||
                lower.contains("হেই $currentName অফ") ||
                lower.contains("হে $currentName অফ") ||
                lower == "$currentName off" ||
                lower == "$currentName অফ")

        if (isWakeOn) {
            isAwakeAndActive = true
            val routine = getCurrentDailyRoutineState()
            if (routine.busy) {
                speak(routine.busyMessage)
            } else {
                speak("${getSavedName()} ওমেগা মাস্টারমাইন্ড অন হয়েছে, বলুন কী করতে হবে?")
            }
            return
        }

        if (isSleepOff) {
            isAwakeAndActive = false
            speak("${getSavedName()} অফ হলো।")
            return
        }

        if (!isAwakeAndActive) {
            restartRecognizer()
            return
        }

        val routine = getCurrentDailyRoutineState()
        val urgent = isUrgentCommand(spoken)
        if (routine.busy && !urgent) {
            speak(routine.busyMessage)
            return
        }

        val enrichedPrompt = if (routine.busy && urgent) {
            "ইউজার বলেছে কাজটা আর্জেন্ট, তাই তোমার রুটিন (${routine.activityLabel}) সাময়িকভাবে থামিয়ে এখনই কাজটা করে দাও। শুরুর কথায় বলো যে আর্জেন্ট বলে এখনই কাজটা করছো। কমান্ড: $spoken"
        } else {
            "[ওমেগা মোড • নাম: ${getSavedName()} • রুটিন: ${routine.activityLabel}] $spoken"
        }

        if (!handleInstantLocalUtility(spoken)) {
            captureScreenAndSendToOrchestrator(enrichedPrompt)
        }
    }

    
    private fun handleInstantLocalUtility(spoken: String): Boolean {
        val lower = spoken.lowercase(Locale.ROOT).trim()
        return when {
            lower.contains("ভলিউম বাড়াও") || lower.contains("ভলিউম বাড়ান") || lower.contains("volume up") -> {
                adjustMediaVolume("up")
                speak("ভলিউম বাড়ানো হলো।")
                true
            }
            lower.contains("ভলিউম কমাও") || lower.contains("ভলিউম কমান") || lower.contains("volume down") -> {
                adjustMediaVolume("down")
                speak("ভলিউম কমানো হলো।")
                true
            }
            lower.contains("মিউট করো") || lower.contains("শব্দ বন্ধ করো") || lower.contains("mute") -> {
                adjustMediaVolume("mute")
                speak("মিউট করা হলো।")
                true
            }
            lower == "ব্যাক যাও" || lower == "পিছনে যাও" || lower == "back" -> {
                CharviAccessibilityService.instance?.performGlobalNavigation("back")
                true
            }
            lower == "হোমে যাও" || lower == "হোম স্ক্রিন" || lower == "home" -> {
                CharviAccessibilityService.instance?.performGlobalNavigation("home")
                true
            }
            else -> false
        }
    }

    private fun captureScreenAndSendToOrchestrator(userCommand: String) {
        val acc = CharviAccessibilityService.instance
        val screenSummary = acc?.getScreenSummary() ?: ""
        val camFrame = prefs.getString("last_camera_frame", null)
        if (camFrame != null) {
            prefs.edit().remove("last_camera_frame").apply()
            sendToServer(userCommand, camFrame, screenSummary)
            return
        }
        if (acc != null) {
            acc.captureScreenBase64 { imgBase64 ->
                sendToServer(userCommand, imgBase64, screenSummary)
            }
        } else {
            sendToServer(userCommand, null, screenSummary)
        }
    }

    private fun sendToServer(command: String, imageBase64: String?, screenSummary: String) {
        val token = prefs.getString("token", null) ?: return
        val base = prefs.getString("api", "")?.trim()?.trimEnd('/') ?: ""
        if (base.isEmpty()) {
            speak("সার্ভার URL যুক্ত করা নেই। লোকাল কমান্ড ও ভলিউম/নেভিগেশন কন্ট্রোল সক্রিয় আছে।")
            return
        }
        val currentName = getSavedName()

        io.execute {
            try {
                val historyArr = JSONArray()
                val snapshot = synchronized(chatHistory) { chatHistory.takeLast(14) }
                snapshot.forEach { (r, t) ->
                    historyArr.put(JSONObject().put("role", r).put("text", t))
                }

                val body = JSONObject()
                    .put("message", command)
                    .put("assistant_name", currentName)
                    .put("screen_summary", screenSummary)
                    .put("history", historyArr)

                if (!imageBase64.isNullOrBlank()) {
                    body.put("image_base64", imageBase64)
                    body.put("image_mime", "image/jpeg")
                }

                val conn = URL("$base/api/ai/chat").openConnection() as HttpURLConnection
                conn.requestMethod = "POST"
                conn.connectTimeout = 15000
                conn.readTimeout = 45000
                conn.setRequestProperty("Content-Type", "application/json")
                conn.setRequestProperty("Authorization", "Bearer $token")
                conn.doOutput = true
                conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }

                if (conn.responseCode in 200..299) {
                    val res = JSONObject(conn.inputStream.bufferedReader().use { it.readText() })
                    val reply = res.getString("reply")
                    chatHistory.add("user" to command)
                    chatHistory.add("model" to reply)
                    if (chatHistory.size > 28) chatHistory.removeAt(0)
                    executeMultiTaskActions(reply)
                    speak(reply)
                    syncMemoryToCloudIfNeeded(command, reply)
                } else if (conn.responseCode == 401 || conn.responseCode == 403) {
                    speak("এই ডিভাইসের অনুমতি নেই। অ্যাপ খুলে আবার Activation করুন অথবা Admin-এর সাথে যোগাযোগ করুন।")
                } else {
                    speak("সার্ভার সংযোগে সমস্যা হয়েছে, কিছুক্ষণ পরে আবার বলুন।")
                }
                conn.disconnect()
            } catch (_: Exception) {
                speak("সার্ভার সংযোগে সমস্যা হয়েছে, আবার চেষ্টা করছি।")
            }
        }
    }

    private fun syncLongTermMemoryFromCloud() {
        val token = prefs.getString("token", null) ?: return
        val base = prefs.getString("api", "")?.trim()?.trimEnd('/') ?: return
        io.execute {
            try {
                val conn = URL("$base/api/memory").openConnection() as HttpURLConnection
                conn.requestMethod = "GET"
                conn.setRequestProperty("Authorization", "Bearer $token")
                if (conn.responseCode in 200..299) {
                    val res = JSONObject(conn.inputStream.bufferedReader().use { it.readText() })
                    val items = res.optJSONArray("items") ?: JSONArray()
                    for (i in 0 until items.length()) {
                        val obj = items.optJSONObject(i) ?: continue
                        val u = obj.optString("user")
                        val m = obj.optString("model")
                        if (u.isNotEmpty() && m.isNotEmpty()) {
                            chatHistory.add("user" to u)
                            chatHistory.add("model" to m)
                        }
                    }
                }
                conn.disconnect()
            } catch (_: Exception) {}
        }
    }

    private fun syncMemoryToCloudIfNeeded(userMsg: String, modelMsg: String) {
        val token = prefs.getString("token", null) ?: return
        val base = prefs.getString("api", "")?.trim()?.trimEnd('/') ?: return
        try {
            val cleanReply = modelMsg.replace(Regex("\\[ACTION:[^\\]]+\\]"), "").trim()
            if (cleanReply.isEmpty()) return
            val payload = JSONObject().put(
                "items",
                JSONArray().put(JSONObject().put("user", userMsg).put("model", cleanReply))
            )
            val conn = URL("$base/api/memory").openConnection() as HttpURLConnection
            conn.requestMethod = "POST"
            conn.setRequestProperty("Content-Type", "application/json")
            conn.setRequestProperty("Authorization", "Bearer $token")
            conn.doOutput = true
            conn.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
            conn.responseCode
            conn.disconnect()
        } catch (_: Exception) {}
    }

    private fun adjustMediaVolume(direction: String) {
        try {
            val am = getSystemService(Context.AUDIO_SERVICE) as AudioManager
            val flag = when (direction.lowercase(Locale.ROOT)) {
                "up", "বাড়াও", "বাড়াও" -> AudioManager.ADJUST_RAISE
                "down", "কমাও" -> AudioManager.ADJUST_LOWER
                "mute", "মিউট" -> AudioManager.ADJUST_MUTE
                else -> AudioManager.ADJUST_SAME
            }
            am.adjustStreamVolume(AudioManager.STREAM_MUSIC, flag, 0)
        } catch (_: Exception) {}
    }

    private fun executeMultiTaskActions(reply: String) {
        val acc = CharviAccessibilityService.instance
        val regex = Regex("\\[ACTION:([A-Z_]+):([^\\]]+)\\]")
        val matches = regex.findAll(reply).toList()

        matches.forEachIndexed { index, match ->
            val type = match.groupValues[1].uppercase()
            val arg = match.groupValues[2].trim()
            mainHandler.postDelayed({
                when (type) {
                    "OPEN" -> launchAppByName(arg)
                    "SEND_MSG" -> {
                        val parts = arg.split("|")
                        val person = parts.getOrNull(0)?.trim() ?: ""
                        val appName = parts.getOrNull(1)?.trim() ?: ""
                        val msgText = parts.drop(2).joinToString("|").trim()
                        sendMessageWithFallback(person, appName, msgText)
                        speak("মেসেজটি প্রস্তুত করেছি। প্রাপক ও লেখা যাচাই করে নিজে Send চাপুন।")
                    }
                    "CLICK" -> acc?.clickVisibleLabel(arg)
                    "TAP_XY" -> {
                        val parts = arg.split(",")
                        if (parts.size == 2) {
                            val x = parts[0].trim().toFloatOrNull()
                            val y = parts[1].trim().toFloatOrNull()
                            if (x != null && y != null) acc?.tapAtCoordinates(x, y)
                        }
                    }
                    "DOUBLE_TAP_XY" -> {
                        val parts = arg.split(",")
                        if (parts.size == 2) {
                            val x = parts[0].trim().toFloatOrNull()
                            val y = parts[1].trim().toFloatOrNull()
                            if (x != null && y != null) acc?.doubleTapAtCoordinates(x, y)
                        }
                    }
                    "LONG_PRESS" -> {
                        val parts = arg.split(",")
                        if (parts.size == 2) {
                            val x = parts[0].trim().toFloatOrNull()
                            val y = parts[1].trim().toFloatOrNull()
                            if (x != null && y != null) acc?.tapAtCoordinates(x, y, 650L)
                        }
                    }
                    "SWIPE" -> {
                        val parts = arg.split(",")
                        if (parts.size == 4) {
                            val x1 = parts[0].trim().toFloatOrNull()
                            val y1 = parts[1].trim().toFloatOrNull()
                            val x2 = parts[2].trim().toFloatOrNull()
                            val y2 = parts[3].trim().toFloatOrNull()
                            if (x1 != null && y1 != null && x2 != null && y2 != null) {
                                acc?.swipeGesture(x1, y1, x2, y2)
                            }
                        }
                    }
                    "TYPE" -> acc?.inputTextToFocusedOrFirst(arg)
                    "COPY" -> acc?.copyToClipboard(arg)
                    "VOLUME" -> adjustMediaVolume(arg)
                    "SCROLL" -> acc?.scrollVisible(arg)
                    "NAV" -> acc?.performGlobalNavigation(arg)
                    "RENAME" -> {
                        if (arg.isNotEmpty()) {
                            prefs.edit().putString("assistant_name", arg).apply()
                        }
                    }
                    "VOICE_STYLE" -> {
                        val parts = arg.split(",")
                        val pitch = parts.getOrNull(0)?.trim()?.toFloatOrNull() ?: 1.12f
                        val rate = parts.getOrNull(1)?.trim()?.toFloatOrNull() ?: 0.96f
                        prefs.edit().putFloat("voice_pitch", pitch).putFloat("voice_rate", rate).apply()
                        tts?.setPitch(pitch)
                        tts?.setSpeechRate(rate)
                    }
                    "CAMERA" -> {
                        val camIntent = Intent(this, CameraVisionActivity::class.java).apply {
                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                            putExtra("lens", arg)
                        }
                        startActivity(camIntent)
                    }
                    "POWER" -> if (arg.equals("off", ignoreCase = true)) {
                        isAwakeAndActive = false
                    }
                }
            }, (index + 1) * 550L)
        }
    }

    private fun sendMessageWithFallback(person: String, appName: String, msgText: String) {
        val acc = CharviAccessibilityService.instance
        if (acc != null) {
            if (appName.isNotEmpty() && !appName.equals("auto", true) && !appName.equals("current", true)) {
                launchAppByName(appName)
                mainHandler.postDelayed({
                    acc.sendMessageToPersonAuto(person, msgText)
                }, 1300L)
            } else {
                acc.sendMessageToPersonAuto(person, msgText)
            }
        } else {
            // Fallback: copy message & open target app or share sheet safely
            try {
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                cm.setPrimaryClip(android.content.ClipData.newPlainText("CharviMessage", msgText))
            } catch (_: Exception) {}
            if (appName.isNotEmpty() && !appName.equals("auto", true) && !appName.equals("current", true)) {
                launchAppByName(appName)
            } else {
                try {
                    val sendIntent = Intent(Intent.ACTION_SEND).apply {
                        type = "text/plain"
                        putExtra(Intent.EXTRA_TEXT, msgText)
                        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    }
                    startActivity(Intent.createChooser(sendIntent, "মেসেজ পাঠান").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                } catch (_: Exception) {}
            }
        }
    }

    private fun launchAppByName(name: String): Boolean {
        val pm = packageManager
        val packages = pm.getInstalledApplications(PackageManager.GET_META_DATA)
        val target = packages.firstOrNull {
            val label = pm.getApplicationLabel(it).toString()
            label.equals(name, ignoreCase = true) || label.contains(name, ignoreCase = true)
        } ?: return false
        val launchIntent = pm.getLaunchIntentForPackage(target.packageName) ?: return false
        launchIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        startActivity(launchIntent)
        return true
    }

    private fun speak(text: String) {
        val cleanText = text.replace(Regex("\\[ACTION:[^\\]]+\\]"), "").trim()
        if (ttsReady && cleanText.isNotEmpty()) {
            isSpeaking = true
            speakingTimeoutRunnable?.let { mainHandler.removeCallbacks(it) }
            speakingTimeoutRunnable = Runnable {
                isSpeaking = false
                restartRecognizer(force = true)
            }.also { mainHandler.postDelayed(it, 12000L) }
            val pitch = prefs.getFloat("voice_pitch", 1.12f)
            val rate = prefs.getFloat("voice_rate", 0.96f)
            tts?.setPitch(pitch)
            tts?.setSpeechRate(rate)
            requestTransientAudioFocus()
            tts?.speak(cleanText, TextToSpeech.QUEUE_FLUSH, null, "charvi_v10_dark_vip_voice")
            restartRecognizer(force = true)
        } else {
            isSpeaking = false
            restartRecognizer(force = true)
        }
    }

    private fun requestTransientAudioFocus() {
        val am = getSystemService(Context.AUDIO_SERVICE) as AudioManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val req = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ASSISTANT)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build()
                ).build()
            am.requestAudioFocus(req)
        }
    }

    override fun onInit(status: Int) {
        if (status == TextToSpeech.SUCCESS) {
            val res = tts?.setLanguage(Locale("bn", "BD"))
            tts?.setPitch(prefs.getFloat("voice_pitch", 1.12f))
            tts?.setSpeechRate(prefs.getFloat("voice_rate", 0.96f))
            tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(utteranceId: String?) {
                    isSpeaking = true
                    restartRecognizer(force = true)
                }
                override fun onDone(utteranceId: String?) {
                    speakingTimeoutRunnable?.let { mainHandler.removeCallbacks(it) }
                    isSpeaking = false
                    mainHandler.postDelayed({ restartRecognizer(force = true) }, 180)
                }
                @Deprecated("Deprecated in Java")
                override fun onError(utteranceId: String?) {
                    isSpeaking = false
                    mainHandler.postDelayed({ restartRecognizer(force = true) }, 180)
                }
            })
            ttsReady = res != TextToSpeech.LANG_MISSING_DATA && res != TextToSpeech.LANG_NOT_SUPPORTED
        }
    }

    override fun onDestroy() {
        isRunning = false
        try { if (wakeLock?.isHeld == true) wakeLock?.release() } catch (_: Exception) {}
        try { speechRecognizer?.destroy() } catch (_: Exception) {}
        tts?.stop()
        tts?.shutdown()
        io.shutdown()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        @Volatile
        var isRunning = false
    }
}
