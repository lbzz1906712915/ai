package com.lbzz.servicemanager

import android.content.Context
import android.content.res.Configuration
import androidx.activity.ComponentActivity

/** 全局字号档位：1.0 = 系统默认；每 +0.1 视为调大一号（2026-11-11 用户要求整体调大一号）。 */
const val APP_FONT_SCALE = 1.1f

/**
 * 全部界面的基类：把活动资源的 fontScale 钉在 [APP_FONT_SCALE]。
 * sp 字号（布局 XML 与代码 setTextSize 的默认单位）统一按该档位缩放；
 * 自绘 Paint 用 px 的（LineChartView 坐标轴、指尖叠层）不在此列。
 */
abstract class FontScaleActivity : ComponentActivity() {
    override fun attachBaseContext(newBase: Context) {
        val conf = Configuration(newBase.resources.configuration)
        conf.fontScale = APP_FONT_SCALE
        super.attachBaseContext(newBase.createConfigurationContext(conf))
    }
}
