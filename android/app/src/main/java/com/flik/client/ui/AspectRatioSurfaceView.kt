package com.flik.client.ui

import android.content.Context
import android.util.AttributeSet
import android.view.SurfaceView
import kotlin.math.roundToInt

/**
 * SurfaceView that maintains the incoming video's exact aspect ratio inside its parent.
 */
class AspectRatioSurfaceView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0,
) : SurfaceView(context, attrs, defStyleAttr) {

    private var videoWidth = 16
    private var videoHeight = 9

    fun setVideoSize(width: Int, height: Int) {
        if (width <= 0 || height <= 0) return
        if (videoWidth == width && videoHeight == height) return
        videoWidth = width
        videoHeight = height
        requestLayout()
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val parentWidth = MeasureSpec.getSize(widthMeasureSpec)
        val parentHeight = MeasureSpec.getSize(heightMeasureSpec)
        if (parentWidth == 0 || parentHeight == 0) {
            super.onMeasure(widthMeasureSpec, heightMeasureSpec)
            return
        }

        val videoAspect = videoWidth.toFloat() / videoHeight.toFloat()
        val viewAspect = parentWidth.toFloat() / parentHeight.toFloat()

        val measuredW: Int
        val measuredH: Int
        if (viewAspect > videoAspect) {
            measuredH = parentHeight
            measuredW = (parentHeight * videoAspect).roundToInt()
        } else {
            measuredW = parentWidth
            measuredH = (parentWidth / videoAspect).roundToInt()
        }
        setMeasuredDimension(measuredW, measuredH)
    }
}
