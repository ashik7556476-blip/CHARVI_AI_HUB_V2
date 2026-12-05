# CHARVI AI — Live Test ও APK Build নির্দেশিকা

## ১) Render Environment
Render → CHARVI Web Service → Environment-এ এই key-গুলো রাখুন:
- `MONGODB_URI`
- `MONGODB_DB_NAME` = `charvi_master_admin`
- `APP_SECRET` = কমপক্ষে ৩২ অক্ষরের random secret
- `ADMIN_USERNAME`
- `ADMIN_PASSWORD` = কমপক্ষে ১২ অক্ষর
- `GEMINI_API_KEY`
- `GEMINI_MODEL` = `gemini-2.5-flash` (ঐচ্ছিক; default এই মডেল)

Secret GitHub, ZIP, screenshot বা chat-এ দেবেন না। Render-এ Environment value হিসেবে দিন।

## ২) Live MongoDB + Gemini পরীক্ষা
Deploy শেষ হলে নিজের কম্পিউটার/টার্মিনালে Python 3 দিয়ে চালান:

```bash
python scripts/live_verify.py https://YOUR-APP.onrender.com ADMIN_USERNAME
```

স্ক্রিপ্টটি:
- Render `/health` দিয়ে সার্ভারের MongoDB-তে বাস্তব `ping` করে
- Render-এ Gemini key configured কি না দেখে
- Admin login করে
- অস্থায়ী activation code/device তৈরি করে
- আসল `/api/ai/chat` request পাঠিয়ে Gemini response যাচাই করে
- শেষে অস্থায়ী device মুছে এবং code revoke করে

স্ক্রিপ্ট চালালে Admin Password নিরাপদ prompt-এ চাইবে। Password কমান্ডে লিখবেন না এবং কারও সঙ্গে শেয়ার করবেন না। চাইলে `CHARVI_ADMIN_PASSWORD` environment variable ব্যবহার করতে পারেন। Output-এ secret বা Gemini response text দেখানো হয় না।

ঐচ্ছিকভাবে একই মেশিনে MongoDB/Gemini সরাসরি পরীক্ষা করতে `MONGODB_URI`, `MONGODB_DB_NAME`, `GEMINI_API_KEY`, `GEMINI_MODEL` environment variables সেট করতে পারেন। না দিলে local direct test SKIP হবে; Render-এর remote test তবুও চলবে।

## ৩) APK Compile
এই ZIP-এর `.github/workflows/android.yml` GitHub Actions-এ JDK 17, Android SDK 34 ও Gradle 8.4 দিয়ে Debug APK build করবে।

1. ZIP extract করে `charvi_final_work` ফোল্ডারের **ভেতরের সব ফাইল ও ফোল্ডার** GitHub repository-র root-এ upload করুন। `.github` ফোল্ডারটিও অবশ্যই root-এ থাকতে হবে।
2. GitHub repository → Actions → `Build Android APK` খুলুন।
3. `Run workflow` চাপুন (অথবা push-এর পর workflow নিজে চলবে)।
4. সব ধাপ সবুজ হলে run-এর Artifacts অংশ থেকে `charvi-debug-apk` ডাউনলোড করুন।
5. Artifact-এর মধ্যে `app-debug.apk` এবং SHA-256 checksum থাকবে।

**গুরুত্বপূর্ণ:** ZIP-এর মধ্যে APK আগে থেকে নেই। GitHub Actions সফলভাবে `assembleDebug` শেষ না করা পর্যন্ত APK compile সম্পন্ন/verified বলা যাবে না। Workflow fail করলে Actions-এর প্রথম লাল ধাপের error log দেখে ঠিক করতে হবে।

## ৪) Render Deploy
যেহেতু এই ZIP-এ project files root-এ সাজানো, Render-এর Root Directory ফাঁকা রাখুন।
- Build Command: `pip install -r requirements.txt`
- Start Command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
