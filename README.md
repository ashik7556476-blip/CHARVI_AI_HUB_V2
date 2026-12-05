# CHARVI AI — VIP ULTRA MAX (Source Package)

এই ZIP হলো Android + FastAPI backend-এর সোর্স প্যাকেজ। `CHARVI_AI_VIP_ULTRA_MAX_FINAL_BLUEPRINT_BN.pdf` পুরোনো ফিচার-ব্লুপ্রিন্ট; বর্তমান কোডের সঙ্গে বিরোধ হলে এই README ও `FINAL_RELEASE_STATUS_BN.md`-এর বর্তমান নির্দেশনা অনুসরণ করুন। এটি APK নয় এবং Android SDK/Gradle build না হওয়া পর্যন্ত release APK হিসেবে ব্যবহারযোগ্য নয়।

## এই প্যাকেজে সংশোধন
- Android app-এ hardcoded activation password এবং offline/local bypass সরানো হয়েছে। Activation কেবল HTTPS backend-এর generated single-use code দিয়ে হবে।
- Backend startup-এ preset `ASHIKVAILEADER` activation code আর তৈরি হয় না। Master Admin dashboard থেকে code generate করতে হবে।
- বাস্তবায়িত বিশেষজ্ঞ ডোমেইনের সংখ্যা ৩০; ১০,০০০টি স্বতন্ত্র agent থাকার দাবি সরানো হয়েছে।
- Android app আর নিজেকে লুকিয়ে বন্ধ করে না। Accessibility, microphone ও camera ব্যবহারের জন্য ব্যবহারকারীকে Android permission দিতে হবে; foreground notification দেখানো হবে।
- Boot completed থেকে microphone service auto-start বন্ধ করা হয়েছে। ব্যবহারকারী অ্যাপের START/STOP বোতাম নিয়ন্ত্রণ করবেন।
- Self-update endpoint-এ path traversal ও অনুমোদিত root-এর বাইরের path block করা হয়েছে।
- `app/proguard-rules.pro` যোগ করা হয়েছে।

## দ্বিতীয় দফা সংশোধন (2026-12-04)
- **Self-update (গুরুতর):** আগে যেকোনো activated ডিভাইস `/api/dev/self-update` দিয়ে আপনার GitHub কোড বদলাতে পারত। এখন শুধু Master Owner (Admin login) পারে; ঘটনা audit log-এ লেখা হয়। AI/ভয়েস থেকে `SELF_UPDATE` অ্যাকশন পুরোপুরি সরানো হয়েছে।
- **Prompt injection রোধ:** স্ক্রিনের লেখা এখন "untrusted data" হিসেবে Gemini-কে পাঠানো হয়; তার ভেতরের `[ACTION:...]` ট্যাগ নিষ্ক্রিয় করা হয়।
- Gemini API key URL-এ না গিয়ে `x-goog-api-key` header-এ যায় (লগে ফাঁস হবে না)। Gemini উত্তর খালি/blocked হলে ক্র্যাশ না করে সুন্দর বার্তা দেয়।
- Admin login-এ brute-force সীমা: ১৫ মিনিটে ৫ বার ভুল হলে সাময়িক বন্ধ।
- ছবি/অডিও আপলোডের আকারসীমা যোগ।
- **MainActivity বাগ:** পারমিশন deny করলে অসীম লুপ হতো — ঠিক করা হয়েছে। এখন শুধু মাইক্রোফোন বাধ্যতামূলক; ক্যামেরা ও Accessibility ঐচ্ছিক।
- Manifest: অপ্রয়োজনীয় permission (`QUERY_ALL_PACKAGES`, `READ_MEDIA_IMAGES`, `READ_EXTERNAL_STORAGE`, battery-optimization) সরানো; `<queries>` যোগ। প্রধান Activity আর Recents থেকে লুকানো নেই।
- Accessibility service: শুধু প্রয়োজনীয় event শোনে; Settings-এ দেখানোর জন্য বর্ণনা (description) যোগ।
- **Message safety:** Contact খুঁজে মেসেজের খসড়া প্রস্তুত করা যায়, কিন্তু অ্যাপ স্বয়ংক্রিয়ভাবে Send চাপবে না; ব্যবহারকারীকে প্রাপক ও লেখা যাচাই করে নিজে পাঠাতে হবে।
- Service `START_NOT_STICKY` (ব্যবহারকারী Start/Stop নিয়ন্ত্রণ করে; Android 12+ ব্যাকগ্রাউন্ডে মাইক চালু করতে দেয় না)। chat history thread-safe।
- `render.yaml`-এ `healthCheckPath: /health` ও Python 3.11.9।

## দ্রুত যাচাই (নতুন)
- **APK বানানো (Android Studio ছাড়াই):** প্রজেক্ট GitHub-এ push করুন → Actions ট্যাব → "Build Android APK" → শেষে Artifacts থেকে `charvi-debug-apk` ডাউনলোড করুন। বিল্ড ফেল করলে লগ আমাকে পাঠান।
- **ডিপ্লয় করা সার্ভার পরীক্ষা:** `python scripts/smoke_test.py https://আপনার-অ্যাপ.onrender.com ADMIN_USER ADMIN_PASSWORD` — health, login, activation, single-use বাইন্ডিং ও self-update বন্ধ আছে কিনা যাচাই করে এবং টেস্ট ডিভাইস মুছে দেয়।

## Render deployment
Root directory: repository root (যেখানে `main.py`, `requirements.txt`, `render.yaml` আছে)

Build command: `pip install -r requirements.txt`
Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`

Required Environment:
- `MONGODB_URI` — MongoDB Atlas connection URI
- `APP_SECRET` — কমপক্ষে ৩২ অক্ষরের random secret
- `ADMIN_USERNAME` — Master Admin username
- `ADMIN_PASSWORD` — কমপক্ষে ১২ অক্ষরের strong password

Optional Environment:
- `MONGODB_DB_NAME` — default `charvi_master_admin`
- `GEMINI_API_KEY` — AI chat-এর জন্য
- `GEMINI_MODEL` — default `gemini-2.5-flash`
- `GITHUB_TOKEN`, `GITHUB_REPO`, `GITHUB_BRANCH` — self-update ব্যবহার করলে
- `RENDER_DEPLOY_HOOK` — deploy hook ব্যবহার করলে
- `CORS_ORIGINS` — প্রয়োজন হলে comma-separated trusted origins

প্রথম deploy-এ MongoDB URI, APP_SECRET, ADMIN_USERNAME এবং ADMIN_PASSWORD অবশ্যই সেট করতে হবে। Preset activation password নেই। Deploy হওয়ার পর Master Admin dashboard-এ লগইন করে activation code তৈরি করতে হবে।

## Android build requirements
- Android Studio / Android SDK
- JDK 17
- Gradle 8.4 (CI workflow-তে Gradle 8.4 ইনস্টল করে Build হয়; Android Studio-তে Gradle 8.4 দিয়ে project open/sync করুন। এই ZIP-এ `gradlew` script ও Wrapper JAR নেই।)
- Android SDK Platform 34

এই execution environment-এ Android SDK/Gradle পাওয়া যায়নি এবং নেটওয়ার্ক থেকে Wrapper distribution আনা যায়নি। তাই Kotlin compile বা APK build এখানে verify করা সম্ভব হয়নি।

## Permissions
Microphone, camera এবং Accessibility access ঐচ্ছিক/ব্যবহারকারী-নিয়ন্ত্রিত feature হিসেবে দিন। Accessibility service-এর মাধ্যমে UI interaction করার আগে সংশ্লিষ্ট কাজটি ব্যবহারকারীকে স্পষ্টভাবে command করতে হবে। Android settings থেকে যেকোনো সময় Accessibility permission বন্ধ করা যাবে।

## বাস্তব সীমাবদ্ধতা
- ৩০টি specialist domain label আছে; ১০,০০০টি পৃথক AI agent process নেই।
- Gemini key ছাড়া AI chat degraded/disabled থাকবে।
- MongoDB ও Gemini live connection এই package check থেকে প্রমাণিত নয়; Render deploy-এর পরে `/health` পরীক্ষা করুন।
- APK build, Android device test, camera/microphone permission flow, accessibility gestures, notification ও battery behaviour বাস্তব ডিভাইসে যাচাই না করা পর্যন্ত Production Final বলা যাবে না।

## Agent Hub (নতুন) — `/hub`
Owner লগইন করে `https://আপনার-অ্যাপ/hub` খুলুন। কাজ ব্যাকগ্রাউন্ড থ্রেডে চলে; শেষ হলে ড্যাশবোর্ড ব্রাউজার নোটিফিকেশন দেয় ও ট্যাব-টাইটেল বদলায়।

| এজেন্ট | কাজ |
|---|---|
| `content_planner` | Gemini দিয়ে টাইটেল/স্ক্রিপ্ট/ট্যাগ |
| `video_maker` | স্ক্রিপ্ট → ১০৮০×১৯২০ ভিডিও (ffmpeg) |
| `youtube_publisher` | অফিসিয়াল YouTube API-তে আপলোড |
| `daily_channel` | প্ল্যান → ভিডিও → আপলোড (শিডিউল করে প্রতিদিন) |
| `git_upload` | GitHub-এ ফাইল, ফোল্ডার নিজে বাছে |
| `report` | রিপোর্ট লিখে `reports/`-এ আপলোড |
| `blender` | `.blend` যাচাই + (Blender থাকলে) প্রিভিউ + আপলোড |
| `research` | ওয়েব-ভিত্তিক গবেষণা সারাংশ (`save_report: true` দিলে রিপোর্টও সেভ) |
| `pipeline` | একাধিক এজেন্ট পরপর; আগের ধাপের ফল পরের ধাপে যায় (সর্বোচ্চ ৬) |

**পাসওয়ার্ড নয়, OAuth:** সোশ্যাল অ্যাকাউন্টের পাসওয়ার্ড নেওয়া হয় না (ভল্ট শুধু `youtube_client_id/secret/refresh_token`, `github_token`, `gemini_api_key` নেয়, Fernet-এনক্রিপ্টেড)।
YouTube সেটআপ: Google Cloud-এ YouTube Data API v3 চালু → OAuth client → একবার নিজের অ্যাকাউন্টে অনুমতি দিয়ে refresh token নিন → `/hub`-এর ভল্টে দিন।
সীমা: অ্যাপ Google-এর audit না পাওয়া পর্যন্ত আপলোড `private` থাকে; ডিফল্ট `privacy` তাই `private`। ভাইরাল হওয়ার নিশ্চয়তা কেউ দিতে পারে না।
Render free প্ল্যান ঘুমিয়ে যায় — দৈনিক শিডিউলের জন্য always-on প্ল্যান লাগবে; ডিস্ক অস্থায়ী, স্থায়ী জায়গা GitHub।
টেস্ট: `python scripts/test_hub.py`

## ডিপ্লয় ও APK (চূড়ান্ত ধাপ)
- `.env` ফাইল প্যাকেজে নেই। সব মান সরাসরি Render → Environment-এ দিন (তালিকা উপরে)। Agent Hub-এর জন্য অতিরিক্ত ঐচ্ছিক: `GITHUB_TOKEN`, `GITHUB_REPO`, `GEMINI_API_KEY`। YouTube টোকেন `/hub`-এর ভল্টে।
- Render ঠিকমতো উঠলে `/health` খুলে দেখুন।
- APK: প্রজেক্ট GitHub-এ push → Actions → "Build Android APK" → Artifacts থেকে `charvi-debug-apk` নামান → ফোনে ইনস্টল (Unknown sources অনুমতি লাগবে)। অ্যাপে Render-এর `https://` URL ও Activation code দিন।

## আপগ্রেড (Hub v2)
- **অটো রিট্রাই:** নেটওয়ার্ক-নির্ভর এজেন্ট ব্যর্থ হলে ৩০ সে → ৬০ সে… বিরতিতে আবার চেষ্টা করে (`HUB_RETRY_BASE_SEC`)। ভুল ইনপুটে রিট্রাই হয় না।
- **কাজ বাতিল:** অপেক্ষমাণ কাজ ড্যাশবোর্ড থেকে বাতিল (`POST /api/hub/jobs/{id}/cancel`)।
- **নতুন এজেন্ট:** `research`, `pipeline`। উদাহরণ: `{"steps":[{"agent":"content_planner","params":{"niche":"tech"}},{"agent":"video_maker"},{"agent":"youtube_publisher"}]}`
- **ভিডিওর ফন্ট:** বাংলা যুক্তাক্ষর ffmpeg-এ ভাঙতে পারে, তাই ডিফল্ট ভাষা English। নিজের ফন্ট দিতে `fonts/video.ttf` রাখুন বা `HUB_FONT_PATH` সেট করুন।
- ক্ষমতার তালিকা: `CHARVI_AI_Capabilities_Guide.pdf`

## Live verification and Android APK
See `LIVE_TEST_GUIDE_BN.md` for Render environment variables, live MongoDB/Gemini verification, and GitHub Actions APK build steps. Run `python scripts/live_verify.py https://YOUR-APP.onrender.com ADMIN_USERNAME ADMIN_PASSWORD` after deployment. APK is not included in this source ZIP; it is generated by a successful GitHub Actions run.
