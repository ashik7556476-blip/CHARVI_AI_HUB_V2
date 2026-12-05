package com.charvi.ai

import android.app.Activity
import android.content.Intent
import android.graphics.Bitmap
import android.os.Bundle
import android.provider.MediaStore
import android.util.Base64
import java.io.ByteArrayOutputStream

class CameraVisionActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val camIntent = Intent(MediaStore.ACTION_IMAGE_CAPTURE)
        if (intent.getStringExtra("lens")?.equals("front", ignoreCase = true) == true) {
            camIntent.putExtra("android.intent.extras.CAMERA_FACING", 1)
        }
        try {
            startActivityForResult(camIntent, 808)
        } catch (_: Exception) {
            finish()
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == 808 && resultCode == RESULT_OK) {
            @Suppress("DEPRECATION")
            val bmp = data?.extras?.get("data") as? Bitmap
            if (bmp != null) {
                val out = ByteArrayOutputStream()
                bmp.compress(Bitmap.CompressFormat.JPEG, 75, out)
                val b64 = Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
                // Captured frame available for vision inspection
                getSharedPreferences("charvi_vip100", MODE_PRIVATE)
                    .edit().putString("last_camera_frame", b64).apply()
            }
        }
        finish()
    }
}
