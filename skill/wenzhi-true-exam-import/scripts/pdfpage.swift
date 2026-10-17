// 渲染 PDF 指定页为 PNG，并用 Vision OCR 输出带坐标的文本。
// 用法: swift pdfpage.swift <pdf路径> <页号1-based> <输出png> [ocr-json]
import Foundation
import PDFKit
import Vision
import AppKit

func die(_ m: String) -> Never { FileHandle.standardError.write((m + "\n").data(using: .utf8)!); exit(1) }

let args = CommandLine.arguments
guard args.count >= 4 else { die("usage: pdfpage <pdf> <page> <out.png> [ocr.json]") }
guard let doc = PDFDocument(url: URL(fileURLWithPath: args[1])) else { die("cannot open pdf") }
guard let page = doc.page(at: Int(args[2])! - 1) else { die("no page") }

let bounds = page.bounds(for: .mediaBox)
let scale: CGFloat = 2.0
let w = Int(bounds.width * scale), h = Int(bounds.height * scale)
guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                          space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
else { die("ctx fail") }
ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
ctx.scaleBy(x: scale, y: scale)
ctx.translateBy(x: -bounds.origin.x, y: -bounds.origin.y)
page.draw(with: .mediaBox, to: ctx)
guard let img = ctx.makeImage() else { die("img fail") }
let rep = NSBitmapImageRep(cgImage: img)
guard let png = rep.representation(using: .png, properties: [:]) else { die("png fail") }
try png.write(to: URL(fileURLWithPath: args[3]))

if args.count >= 5 {
    let req = VNRecognizeTextRequest { r, e in
        guard e == nil, let obs = r.results as? [VNRecognizedTextObservation] else { return }
        var out: [[String: Any]] = []
        for o in obs {
            guard let c = o.topCandidates(1).first else { continue }
            let b = o.boundingBox
            out.append(["text": c.string, "confidence": Float(c.confidence),
                        "x": b.origin.x, "y": b.origin.y, "w": b.width, "h": b.height])
        }
        let data = try! JSONSerialization.data(withJSONObject: ["ocr": out], options: [])
        try! data.write(to: URL(fileURLWithPath: args[4]))
    }
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = true
    let handler = VNImageRequestHandler(cgImage: img, options: [:])
    try handler.perform([req])
}
print("ok \(w)x\(h)")
