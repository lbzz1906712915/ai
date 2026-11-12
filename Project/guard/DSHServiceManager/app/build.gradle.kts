plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}
android {
    namespace = "com.lbzz.servicemanager"
    compileSdk = 34
    defaultConfig {
        applicationId = "com.lbzz.servicemanager"
        minSdk = 26
        targetSdk = 34
        versionCode = 2
        versionName = "1.0.1"
    }
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.viewpager2:viewpager2:1.1.0")
    implementation("androidx.activity:activity-ktx:1.9.3")
    // CameraX 1.4.2 起预编译 .so 按 16 KB 页对齐（1.3.4 的 libimage_processing_util_jni.so 是 4 KB 对齐，Android 15+ 会弹兼容性警告）
    implementation("androidx.camera:camera-core:1.4.2")
    implementation("androidx.camera:camera-camera2:1.4.2")
    implementation("androidx.camera:camera-lifecycle:1.4.2")
    implementation("io.noties.markwon:core:4.6.2")
    // GFM 表格：core 不含表格解析，缺它时 `|` 行原样显示（2026-11-09 用户报"表格里一堆竖线"）
    implementation("io.noties.markwon:ext-tables:4.6.2")
    implementation("androidx.media3:media3-exoplayer:1.3.1")
    // 图片预览缩放/平移/分块解码用成熟件（2026-11-09 用户点名别自己造轮子）：Maven Central 直取
    implementation("com.davemorrissey.labs:subsampling-scale-image-view-androidx:3.10.0")
}
