# CHARVI AI — যাচাইয়ের অবস্থা (2026-12-04)

## এই পরিবেশে যাচাই হয়েছে
1. `main.py` কম্পাইল হয়েছে (Python 3.12 syntax check)।
2. আলাদা করে চালানো যায় এমন লজিক টেস্ট পাস: login throttle (৫ ভুলে ব্লক, সফল হলে রিসেট), Gemini উত্তর পার্সিং (স্বাভাবিক/blocked/খালি), password hash যাচাই।
3. সব XML ফাইল parse হয়েছে; Kotlin ফাইলে ব্রেস/প্যারেন ব্যালেন্স ঠিক।
4. কোডে `SELF_UPDATE` ও `START_STICKY` আর নেই; self-update এন্ডপয়েন্ট owner-only।

## যাচাই হয়নি (এই পরিবেশে সম্ভব ছিল না)
- Kotlin compile / APK build: Android SDK, Gradle ও নেটওয়ার্ক নেই।
- FastAPI সার্ভার চালানো ও MongoDB/Gemini live সংযোগ: প্যাকেজ ইনস্টল ও credentials নেই।
- আসল Android ডিভাইসে মাইক্রোফোন, Accessibility, নোটিফিকেশন, ব্যাটারি আচরণ।

## আপনার করণীয় (ক্রম অনুযায়ী)
1. Render-এ Environment সেট করে deploy দিন, তারপর `/health` খুলে `"mongodb":"connected"` দেখুন।
2. Admin dashboard-এ লগইন করে Activation Password তৈরি করুন।
3. Android Studio-তে প্রজেক্ট খুলে Gradle 8.4 / JDK 17 দিয়ে Sync ও Build করুন; কম্পাইল error এলে আমাকে পাঠান।
4. আসল ফোনে ইনস্টল করে মাইক্রোফোন → Start → ভয়েস কমান্ড পরীক্ষা করুন।

এই ধাপগুলো পাস না হওয়া পর্যন্ত এটাকে "Production Final" বলা যাবে না।


## অতিরিক্ত নিরাপত্তা সংশোধন (2026-12-04)
- Messenger automation এখন প্রাপক নির্বাচন ও মেসেজের খসড়া প্রস্তুত করে; স্বয়ংক্রিয়ভাবে Send/পাঠান বাটন চাপবে না। ব্যবহারকারীকে প্রাপক ও লেখা যাচাই করে নিজে পাঠাতে হবে।
- Gemini system instruction-এও এই সীমা স্পষ্ট করা হয়েছে।
- Android build এখনো এই পরিবেশে চালানো যায়নি; GitHub Actions বা Android Studio-তে Build সফল হওয়া আবশ্যক।

## এই সংশোধিত ZIP-এ পুনরায় যাচাই
- `main.py` ও `scripts/smoke_test.py`: Python syntax check PASS।
- Android XML resource/manifest: XML parse PASS।
- Kotlin source: Kotlin compiler parser-এ syntax/`expecting` error পাওয়া যায়নি; তবে Android SDK অনুপস্থিত থাকায় Android class resolution, Gradle compile ও APK build সম্পন্ন হয়নি।
- ZIP integrity: archive test PASS।
