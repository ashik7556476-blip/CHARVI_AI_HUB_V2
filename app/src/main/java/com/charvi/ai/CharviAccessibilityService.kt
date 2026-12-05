package com.charvi.ai

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Path
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Base64
import android.view.Display
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import java.io.ByteArrayOutputStream
import java.util.ArrayDeque

class CharviAccessibilityService : AccessibilityService() {
    private val handler = Handler(Looper.getMainLooper())

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit
    override fun onInterrupt() = Unit

    override fun onUnbind(intent: Intent?): Boolean {
        if (instance === this) instance = null
        return super.onUnbind(intent)
    }

    fun getScreenSummary(): String {
        val root = rootInActiveWindow ?: return ""
        val items = mutableListOf<String>()
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(root)
        val rect = Rect()
        while (queue.isNotEmpty() && items.size < 220) {
            val node = queue.removeFirst()
            val t = node.text?.toString()?.trim()
            val d = node.contentDescription?.toString()?.trim()
            val label = when {
                !t.isNullOrEmpty() -> t
                !d.isNullOrEmpty() -> d
                else -> null
            }
            if (label != null && label.length <= 100) {
                node.getBoundsInScreen(rect)
                val coords = if (!rect.isEmpty) "(${rect.centerX()},${rect.centerY()})" else ""
                val tag = when {
                    node.isEditable -> "[Input$coords]"
                    node.isClickable -> "[Btn$coords]"
                    node.isScrollable -> "[Scroll$coords]"
                    else -> "[Txt$coords]"
                }
                items.add("$tag $label".trim())
            }
            for (i in 0 until node.childCount) node.getChild(i)?.let(queue::addLast)
        }
        return items.distinct().joinToString(" | ")
    }

    fun tapAtCoordinates(x: Float, y: Float, durationMs: Long = 65L): Boolean {
        val path = Path().apply { moveTo(x, y) }
        val stroke = GestureDescription.StrokeDescription(path, 0L, durationMs)
        val gesture = GestureDescription.Builder().addStroke(stroke).build()
        return dispatchGesture(gesture, null, null)
    }

    fun doubleTapAtCoordinates(x: Float, y: Float): Boolean {
        val p1 = Path().apply { moveTo(x, y) }
        val s1 = GestureDescription.StrokeDescription(p1, 0L, 55L)
        val p2 = Path().apply { moveTo(x, y) }
        val s2 = GestureDescription.StrokeDescription(p2, 140L, 55L)
        val gesture = GestureDescription.Builder().addStroke(s1).addStroke(s2).build()
        return dispatchGesture(gesture, null, null)
    }

    fun swipeGesture(x1: Float, y1: Float, x2: Float, y2: Float, durationMs: Long = 280L): Boolean {
        val path = Path().apply {
            moveTo(x1, y1)
            lineTo(x2, y2)
        }
        val stroke = GestureDescription.StrokeDescription(path, 0L, durationMs)
        val gesture = GestureDescription.Builder().addStroke(stroke).build()
        return dispatchGesture(gesture, null, null)
    }

    fun clickVisibleLabel(label: String): Boolean {
        val wanted = label.trim()
        if (wanted.isEmpty()) return false
        val root = rootInActiveWindow ?: return false
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(root)
        var partialMatch: AccessibilityNodeInfo? = null

        while (queue.isNotEmpty()) {
            val node = queue.removeFirst()
            val text = node.text?.toString()?.trim()
            val description = node.contentDescription?.toString()?.trim()
            if (text.equals(wanted, ignoreCase = true) || description.equals(wanted, ignoreCase = true)) {
                if (performClickOnNodeOrParent(node)) return true
            } else if (partialMatch == null && ((text != null && text.contains(wanted, ignoreCase = true)) ||
                        (description != null && description.contains(wanted, ignoreCase = true)))
            ) {
                partialMatch = node
            }
            for (i in 0 until node.childCount) node.getChild(i)?.let(queue::addLast)
        }
        if (partialMatch != null) {
            return performClickOnNodeOrParent(partialMatch)
        }
        return false
    }

    fun clickSendButton(): Boolean {
        val sendLabels = listOf(
            "Send", "send", "পাঠান", "সেন্ড", "Send message", "Post", "Reply"
        )
        for (lbl in sendLabels) {
            if (clickVisibleLabel(lbl)) return true
        }
        val root = rootInActiveWindow ?: return false
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(root)
        val rect = Rect()
        val dm = resources.displayMetrics
        while (queue.isNotEmpty()) {
            val node = queue.removeFirst()
            val desc = node.contentDescription?.toString()?.lowercase() ?: ""
            if (node.isClickable && node.isEnabled && (desc.contains("send") || desc.contains("পাঠান"))) {
                if (node.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return true
            }
            if (node.isClickable && node.isEnabled) {
                node.getBoundsInScreen(rect)
                if (!rect.isEmpty && rect.centerX() > dm.widthPixels * 0.78f && rect.centerY() > dm.heightPixels * 0.55f) {
                    if (desc.isNotEmpty() || node.className?.toString()?.contains("Image") == true) {
                        return tapAtCoordinates(rect.exactCenterX(), rect.exactCenterY())
                    }
                }
            }
            for (i in 0 until node.childCount) node.getChild(i)?.let(queue::addLast)
        }
        return false
    }

    fun sendMessageToPersonAuto(contactName: String, messageText: String, onDone: ((Boolean) -> Unit)? = null) {
        val cleanName = contactName.trim()
        val cleanMsg = messageText.trim()
        if (cleanName.isEmpty() || cleanMsg.isEmpty()) {
            onDone?.invoke(false)
            return
        }

        val searchClicked = clickVisibleLabel("Search") ||
            clickVisibleLabel("সার্চ") ||
            clickVisibleLabel("খুঁজুন")

        handler.postDelayed({
            if (searchClicked || getScreenSummary().contains("Search", ignoreCase = true)) {
                inputTextToFocusedOrFirst(cleanName)
            }
        }, 420L)

        handler.postDelayed({
            if (!clickVisibleLabel(cleanName)) {
                scrollVisible("down")
                handler.postDelayed({ clickVisibleLabel(cleanName) }, 450L)
            }
        }, 1350L)

        handler.postDelayed({
            inputTextToFocusedOrFirst(cleanMsg)
        }, 2350L)

        // Safety: prepare the message but never press Send automatically.
        // The user must review the selected recipient and message, then tap Send.
        handler.postDelayed({
            onDone?.invoke(true)
        }, 3150L)
    }

    private fun performClickOnNodeOrParent(node: AccessibilityNodeInfo): Boolean {
        var target: AccessibilityNodeInfo? = node
        while (target != null) {
            if (target.isClickable && target.isEnabled) {
                if (target.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return true
            }
            target = target.parent
        }
        val rect = Rect()
        node.getBoundsInScreen(rect)
        if (!rect.isEmpty) {
            return tapAtCoordinates(rect.exactCenterX(), rect.exactCenterY())
        }
        return if (node.isEnabled) node.performAction(AccessibilityNodeInfo.ACTION_CLICK) else false
    }

    fun inputTextToFocusedOrFirst(textToType: String): Boolean {
        val root = rootInActiveWindow ?: return false
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(root)
        var firstEditable: AccessibilityNodeInfo? = null
        while (queue.isNotEmpty()) {
            val node = queue.removeFirst()
            if (node.isEditable && node.isEnabled) {
                if (node.isFocused) {
                    val args = Bundle().apply {
                        putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, textToType)
                    }
                    return node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
                }
                if (firstEditable == null) firstEditable = node
            }
            for (i in 0 until node.childCount) node.getChild(i)?.let(queue::addLast)
        }
        firstEditable?.let {
            it.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
            val args = Bundle().apply {
                putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, textToType)
            }
            return it.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
        }
        return false
    }

    fun copyToClipboard(text: String) {
        try {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            cm.setPrimaryClip(ClipData.newPlainText("CharviDarkVIPUltra", text))
        } catch (_: Exception) {}
    }

    fun scrollVisible(direction: String): Boolean {
        val dm = resources.displayMetrics
        val cx = dm.widthPixels / 2f
        val topY = dm.heightPixels * 0.24f
        val botY = dm.heightPixels * 0.78f

        val action = when (direction.lowercase()) {
            "up", "উপরে" -> AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
            "down", "নিচে" -> AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
            else -> return false
        }
        val root = rootInActiveWindow
        if (root != null) {
            val queue = ArrayDeque<AccessibilityNodeInfo>()
            queue.add(root)
            while (queue.isNotEmpty()) {
                val node = queue.removeFirst()
                if (node.isScrollable && node.performAction(action)) return true
                for (i in 0 until node.childCount) node.getChild(i)?.let(queue::addLast)
            }
        }
        return if (direction.lowercase() in listOf("down", "নিচে")) {
            swipeGesture(cx, botY, cx, topY)
        } else {
            swipeGesture(cx, topY, cx, botY)
        }
    }

    fun performGlobalNavigation(type: String): Boolean {
        return when (type.lowercase()) {
            "back", "ব্যাক", "পিছনে" -> performGlobalAction(GLOBAL_ACTION_BACK)
            "home", "হোম" -> performGlobalAction(GLOBAL_ACTION_HOME)
            "recents", "রিসেন্ট" -> performGlobalAction(GLOBAL_ACTION_RECENTS)
            "notifications", "নোটিফিকেশন" -> performGlobalAction(GLOBAL_ACTION_NOTIFICATIONS)
            "quick_settings", "কুইক_সেটিংস" -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
                performGlobalAction(GLOBAL_ACTION_QUICK_SETTINGS)
            } else false
            "lock_screen", "লক" -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                performGlobalAction(GLOBAL_ACTION_LOCK_SCREEN)
            } else false
            else -> false
        }
    }

    fun captureScreenBase64(callback: (String?) -> Unit) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            takeScreenshot(Display.DEFAULT_DISPLAY, mainExecutor, object : TakeScreenshotCallback {
                override fun onSuccess(screenshot: ScreenshotResult) {
                    try {
                        val hwBuffer = screenshot.hardwareBuffer
                        val bitmap = Bitmap.wrapHardwareBuffer(hwBuffer, screenshot.colorSpace)
                        hwBuffer.close()
                        if (bitmap != null) {
                            val soft = bitmap.copy(Bitmap.Config.ARGB_8888, false)
                            bitmap.recycle()
                            val scaled = Bitmap.createScaledBitmap(
                                soft, 720, (soft.height * (720f / soft.width)).toInt(), true
                            )
                            soft.recycle()
                            val out = ByteArrayOutputStream()
                            scaled.compress(Bitmap.CompressFormat.JPEG, 78, out)
                            scaled.recycle()
                            callback(Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP))
                        } else callback(null)
                    } catch (_: Exception) {
                        callback(null)
                    }
                }
                override fun onFailure(errorCode: Int) = callback(null)
            })
        } else {
            callback(null)
        }
    }

    companion object {
        @Volatile
        var instance: CharviAccessibilityService? = null
    }
}
