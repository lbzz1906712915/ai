package com.lbzz.servicemanager

import android.content.Context
import android.util.AttributeSet
import android.widget.EditText

/**
 * 聊天输入框：光标位置一变就通知外层（外层据此把光标滚进可视区）。
 * 横向滚动由外层的 InputScrollView 负责，本控件不插手。
 */
class ChatInput @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null, defStyleAttr: Int = android.R.attr.editTextStyle
) : EditText(context, attrs, defStyleAttr) {

    /** 光标移动回调（打字、点选都会触发）。 */
    var onCaretMoved: (() -> Unit)? = null

    override fun onSelectionChanged(selStart: Int, selEnd: Int) {
        super.onSelectionChanged(selStart, selEnd)
        onCaretMoved?.invoke()
    }
}
