# Android APK Build Status

- Android source, Manifest, resource XML এবং Gradle configuration ZIP-এ আছে।
- GitHub Actions workflow এখন JDK 17 + Android SDK 34 + Gradle 8.4 দিয়ে `clean assembleDebug` চালায়।
- Build সফল হলে `charvi-debug-apk` নামে artifact-এ `app-debug.apk` এবং SHA-256 checksum আপলোড হয়।
- এই কাজের execution environment-এ Android SDK/Gradle distribution নেই; তাই এখানে APK assemble চালানো যায়নি।
- সুতরাং APK compile status: **PENDING — GitHub Actions build run প্রয়োজন**। APK compile PASS দাবি করা হয়নি।

বিস্তারিত: `LIVE_TEST_GUIDE_BN.md`।
