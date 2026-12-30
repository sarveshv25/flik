import AVFoundation
import CoreMedia
import Foundation
import UIKit

/// Low-latency hardware H.264 decoder using Apple's VideoToolbox via AVSampleBufferDisplayLayer.
///
/// Converts Annex-B Access Units from the Flik stream into AVCC CMSampleBuffers,
/// renders frames immediately, and skips to the next keyframe if behind.
final class H264Decoder {
    let displayLayer = AVSampleBufferDisplayLayer()

    var onStatsUpdate: ((_ fps: Int, _ droppedFrames: Int) -> Void)?

    private let decodeQueue = DispatchQueue(label: "com.flik.h264.decoder", qos: .userInteractive)
    private let queueLock = NSLock()
    private var pendingFrames: [FlikProtocol.VideoFrame] = []
    private let maxQueueSize = 4
    private var waitingForKeyframe = true
    private var droppedFrames = 0
    private var isDraining = false

    private var cachedSps: Data?
    private var cachedPps: Data?
    private var formatDescription: CMVideoFormatDescription?

    private var fpsCount = 0
    private var fpsWindowStart = DispatchTime.now().uptimeNanoseconds

    init() {
        displayLayer.videoGravity = .resizeAspect
        displayLayer.backgroundColor = UIColor.black.cgColor
    }

    func reset() {
        queueLock.lock()
        pendingFrames.removeAll()
        waitingForKeyframe = true
        droppedFrames = 0
        queueLock.unlock()

        decodeQueue.async { [weak self] in
            guard let self else { return }
            self.cachedSps = nil
            self.cachedPps = nil
            self.formatDescription = nil
            self.fpsCount = 0
            self.fpsWindowStart = DispatchTime.now().uptimeNanoseconds
            DispatchQueue.main.async {
                self.displayLayer.flushAndRemoveImage()
            }
        }
    }

    func enqueue(_ frame: FlikProtocol.VideoFrame) {
        var shouldSchedule = false

        queueLock.lock()
        if waitingForKeyframe {
            if !frame.isKeyframe {
                droppedFrames += 1
                queueLock.unlock()
                return
            }
            waitingForKeyframe = false
        }

        if pendingFrames.count >= maxQueueSize {
            droppedFrames += pendingFrames.count
            pendingFrames.removeAll(keepingCapacity: true)
            if !frame.isKeyframe {
                waitingForKeyframe = true
                droppedFrames += 1
                queueLock.unlock()
                return
            }
        }

        pendingFrames.append(frame)
        if !isDraining {
            isDraining = true
            shouldSchedule = true
        }
        queueLock.unlock()

        if shouldSchedule {
            decodeQueue.async { [weak self] in
                self?.drainQueue()
            }
        }
    }

    private func drainQueue() {
        while true {
            queueLock.lock()
            if pendingFrames.isEmpty {
                isDraining = false
                queueLock.unlock()
                return
            }
            let frame = pendingFrames.removeFirst()
            queueLock.unlock()

            decodeAndRender(frame)
        }
    }

    private func decodeAndRender(_ frame: FlikProtocol.VideoFrame) {
        if displayLayer.status == .failed {
            displayLayer.flush()
            queueLock.lock()
            waitingForKeyframe = true
            queueLock.unlock()
            if !frame.isKeyframe {
                return
            }
        }

        let nals = splitAnnexBNals(frame.data)
        var spsUpdated = false
        var vclNals: [Data] = []

        for nal in nals {
            guard let firstByte = nal.first else { continue }
            let nalType = firstByte & 0x1F
            switch nalType {
            case 7: // SPS
                if cachedSps != nal {
                    cachedSps = nal
                    spsUpdated = true
                }
            case 8: // PPS
                if cachedPps != nal {
                    cachedPps = nal
                    spsUpdated = true
                }
            case 9: // AUD (strip for AVCC)
                continue
            default:
                vclNals.append(nal)
            }
        }

        if spsUpdated || formatDescription == nil {
            updateFormatDescription()
        }

        guard let fmt = formatDescription, !vclNals.isEmpty else { return }

        // Build AVCC length-prefixed payload
        var avccSize = 0
        for nal in vclNals {
            avccSize += 4 + nal.count
        }
        var avcc = Data(capacity: avccSize)
        for nal in vclNals {
            var len = UInt32(nal.count).bigEndian
            withUnsafeBytes(of: &len) { avcc.append(contentsOf: $0) }
            avcc.append(nal)
        }

        var blockBuffer: CMBlockBuffer?
        let copyStatus = avcc.withUnsafeBytes { rawBuf -> OSStatus in
            guard let basePtr = rawBuf.baseAddress else { return kCMBlockBufferBadLengthParameterErr }
            var tempBlock: CMBlockBuffer?
            let createErr = CMBlockBufferCreateWithMemoryBlock(
                allocator: kCFAllocatorDefault,
                memoryBlock: nil,
                blockLength: avcc.count,
                blockAllocator: kCFAllocatorDefault,
                customBlockSource: nil,
                offsetToData: 0,
                dataLength: avcc.count,
                flags: 0,
                blockBufferOut: &tempBlock
            )
            guard createErr == kCMBlockBufferNoErr, let blk = tempBlock else {
                return createErr
            }
            let replaceErr = CMBlockBufferReplaceDataBytes(
                with: basePtr,
                blockBuffer: blk,
                offsetIntoDestination: 0,
                dataLength: avcc.count
            )
            if replaceErr == kCMBlockBufferNoErr {
                blockBuffer = blk
            }
            return replaceErr
        }

        guard copyStatus == kCMBlockBufferNoErr, let block = blockBuffer else { return }

        var sampleBuffer: CMSampleBuffer?
        var sampleSize = avcc.count
        let pts = CMTime(value: Int64(frame.ptsUs), timescale: 1_000_000)
        var timing = CMSampleTimingInfo(
            duration: .invalid,
            presentationTimeStamp: pts,
            decodeTimeStamp: .invalid
        )

        let sbStatus = CMSampleBufferCreateReady(
            allocator: kCFAllocatorDefault,
            dataBuffer: block,
            formatDescription: fmt,
            sampleCount: 1,
            sampleTimingEntryCount: 1,
            sampleTimingArray: &timing,
            sampleSizeEntryCount: 1,
            sampleSizeArray: &sampleSize,
            sampleBufferOut: &sampleBuffer
        )

        guard sbStatus == noErr, let sb = sampleBuffer else { return }

        if let attachments = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: true) {
            let dict = unsafeBitCast(
                CFArrayGetValueAtIndex(attachments, 0),
                to: CFMutableDictionary.self
            )
            CFDictionarySetValue(
                dict,
                Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(),
                Unmanaged.passUnretained(kCFBooleanTrue).toOpaque()
            )
        }

        displayLayer.enqueue(sb)

        fpsCount += 1
        let now = DispatchTime.now().uptimeNanoseconds
        let elapsed = now - fpsWindowStart
        if elapsed >= 1_000_000_000 {
            let fps = Int((Double(fpsCount) * 1_000_000_000.0) / Double(elapsed))
            queueLock.lock()
            let dropped = droppedFrames
            queueLock.unlock()
            fpsCount = 0
            fpsWindowStart = now
            DispatchQueue.main.async { [weak self] in
                self?.onStatsUpdate?(fps, dropped)
            }
        }
    }

    private func updateFormatDescription() {
        guard let sps = cachedSps, let pps = cachedPps else { return }
        var newFormat: CMVideoFormatDescription?
        let status: OSStatus = sps.withUnsafeBytes { spsRaw in
            pps.withUnsafeBytes { ppsRaw in
                guard
                    let spsPtr = spsRaw.bindMemory(to: UInt8.self).baseAddress,
                    let ppsPtr = ppsRaw.bindMemory(to: UInt8.self).baseAddress
                else {
                    return OSStatus(-1)
                }
                let pointers: [UnsafePointer<UInt8>] = [spsPtr, ppsPtr]
                let sizes: [Int] = [sps.count, pps.count]
                return pointers.withUnsafeBufferPointer { ptrBuf in
                    sizes.withUnsafeBufferPointer { sizeBuf in
                        CMVideoFormatDescriptionCreateFromH264ParameterSets(
                            allocator: kCFAllocatorDefault,
                            parameterSetCount: 2,
                            parameterSetPointers: ptrBuf.baseAddress!,
                            parameterSetSizes: sizeBuf.baseAddress!,
                            nalUnitHeaderLength: 4,
                            formatDescriptionOut: &newFormat
                        )
                    }
                }
            }
        }
        if status == noErr, let desc = newFormat {
            formatDescription = desc
        }
    }

    private func splitAnnexBNals(_ data: Data) -> [Data] {
        let bytes = [UInt8](data)
        let count = bytes.count
        var nals: [Data] = []
        var i = 0
        var nalStart: Int?

        while i + 2 < count {
            if bytes[i] == 0 && bytes[i + 1] == 0 {
                var scLen = 0
                if bytes[i + 2] == 1 {
                    scLen = 3
                } else if i + 3 < count && bytes[i + 2] == 0 && bytes[i + 3] == 1 {
                    scLen = 4
                }
                if scLen > 0 {
                    if let start = nalStart, i > start {
                        nals.append(Data(bytes[start..<i]))
                    }
                    nalStart = i + scLen
                    i += scLen
                    continue
                }
            }
            i += 1
        }

        if let start = nalStart, start < count {
            nals.append(Data(bytes[start..<count]))
        }
        return nals
    }
}
