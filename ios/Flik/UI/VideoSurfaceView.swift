import AVFoundation
import SwiftUI
import UIKit

/// Hosts AVSampleBufferDisplayLayer inside a UIView that resizes cleanly on iPad rotation.
struct VideoSurfaceView: UIViewRepresentable {
    let displayLayer: AVSampleBufferDisplayLayer

    func makeUIView(context: Context) -> VideoContainerView {
        let view = VideoContainerView(displayLayer: displayLayer)
        return view
    }

    func updateUIView(_ uiView: VideoContainerView, context: Context) {
        uiView.setNeedsLayout()
    }
}

final class VideoContainerView: UIView {
    private let displayLayer: AVSampleBufferDisplayLayer

    init(displayLayer: AVSampleBufferDisplayLayer) {
        self.displayLayer = displayLayer
        super.init(frame: .zero)
        backgroundColor = .black
        layer.addSublayer(displayLayer)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        displayLayer.frame = bounds
        CATransaction.commit()
    }
}
