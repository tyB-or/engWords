// 画应用图标：一个词根分出三个词义。用法：swift icon.swift 输出.iconset
import Cocoa

let out = CommandLine.arguments[1]
try FileManager.default.createDirectory(atPath: out, withIntermediateDirectories: true)

func draw(_ px: Int) -> Data {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8, samplesPerPixel: 4,
                               hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let t = NSAffineTransform()
    t.scale(by: CGFloat(px) / 1024)
    t.concat()
    let card = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 186, yRadius: 186)
    NSGradient(colors: [NSColor(red: 1, green: 0.80, blue: 0.68, alpha: 1), NSColor(red: 0.98, green: 0.88, blue: 0.91, alpha: 1),
                        NSColor(red: 0.70, green: 0.86, blue: 0.98, alpha: 1)])!.draw(in: card, angle: -50)
    func line(_ color: NSColor, _ make: (NSBezierPath) -> Void) {
        let p = NSBezierPath()
        p.lineWidth = 62; p.lineCapStyle = .round; p.lineJoinStyle = .round
        make(p); color.setStroke(); p.stroke()
    }
    let from = NSPoint(x: 440, y: 512)
    for (y, c) in [(CGFloat(724), NSColor(red: 0.12, green: 0.37, blue: 0.82, alpha: 1)), (300, NSColor(red: 0.02, green: 0.49, blue: 0.35, alpha: 1)),
                   (512, NSColor(red: 0.77, green: 0.26, blue: 0.06, alpha: 1))] {
        line(c) { $0.move(to: from); $0.curve(to: NSPoint(x: 770, y: y), controlPoint1: NSPoint(x: 580, y: 512), controlPoint2: NSPoint(x: 540, y: y)) }
    }
    line(NSColor(red: 0.145, green: 0.13, blue: 0.17, alpha: 1)) { $0.move(to: NSPoint(x: 254, y: 512)); $0.line(to: from) }
    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])!
}

for size in [16, 32, 128, 256, 512] {
    try draw(size).write(to: URL(fileURLWithPath: "\(out)/icon_\(size)x\(size).png"))
    try draw(size * 2).write(to: URL(fileURLWithPath: "\(out)/icon_\(size)x\(size)@2x.png"))
}
