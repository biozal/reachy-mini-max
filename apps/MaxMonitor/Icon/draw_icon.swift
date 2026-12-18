// Draws Max Monitor's app icon (1024×1024 PNG): a little robot head with antennas, one big
// camera-lens eye and a heartbeat line, on a dark rounded square. Run via make_icon.sh.
import AppKit

let size: CGFloat = 1024
let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "icon_1024.png"

let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size), pixelsHigh: Int(size),
                           bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                           colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
let ctx = NSGraphicsContext.current!.cgContext

func color(_ hex: UInt32, _ a: CGFloat = 1) -> NSColor {
    NSColor(srgbRed: CGFloat((hex >> 16) & 0xff) / 255, green: CGFloat((hex >> 8) & 0xff) / 255,
            blue: CGFloat(hex & 0xff) / 255, alpha: a)
}

// Background: macOS icon grid (824 pt rounded square centred in 1024), dark blue gradient.
let inset: CGFloat = 100
let bg = NSRect(x: inset, y: inset, width: size - 2 * inset, height: size - 2 * inset)
let bgPath = NSBezierPath(roundedRect: bg, xRadius: 185, yRadius: 185)
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -12), blur: 28, color: color(0x000000, 0.35).cgColor)
color(0x0f1b2d).setFill(); bgPath.fill()
ctx.restoreGState()
NSGradient(starting: color(0x1d3557), ending: color(0x0b1320))!.draw(in: bgPath, angle: -90)

// Antennas
let antenna = color(0xdfe7f1)
for (x, tilt) in [(392.0, -14.0), (632.0, 14.0)] {
    let stem = NSBezierPath()
    stem.lineWidth = 22; stem.lineCapStyle = .round
    let top = CGPoint(x: x + tilt * 3, y: 812)
    stem.move(to: CGPoint(x: x, y: 690)); stem.line(to: top)
    antenna.setStroke(); stem.stroke()
    color(0x4cc9f0).setFill()
    NSBezierPath(ovalIn: NSRect(x: top.x - 30, y: top.y - 30, width: 60, height: 60)).fill()
}

// Head
let head = NSRect(x: 252, y: 330, width: 520, height: 390)
let headPath = NSBezierPath(roundedRect: head, xRadius: 150, yRadius: 150)
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -10), blur: 24, color: color(0x000000, 0.4).cgColor)
color(0xf4f7fb).setFill(); headPath.fill()
ctx.restoreGState()
NSGradient(starting: color(0xffffff), ending: color(0xd5dee9))!.draw(in: headPath, angle: -90)

// Camera-lens eye: dark ring, lens, iris, highlight
let c = CGPoint(x: 512, y: 528)
func circle(_ r: CGFloat, _ fill: NSColor) {
    fill.setFill(); NSBezierPath(ovalIn: NSRect(x: c.x - r, y: c.y - r, width: 2 * r, height: 2 * r)).fill()
}
circle(150, color(0x14213d))
circle(118, color(0x0b1320))
let lens = NSBezierPath(ovalIn: NSRect(x: c.x - 92, y: c.y - 92, width: 184, height: 184))
NSGradient(starting: color(0x4cc9f0), ending: color(0x1d4ed8))!.draw(in: lens, relativeCenterPosition: NSPoint(x: -0.2, y: 0.2))
circle(42, color(0x0b1320))
color(0xffffff, 0.85).setFill()
NSBezierPath(ovalIn: NSRect(x: c.x - 62, y: c.y + 22, width: 40, height: 40)).fill()

// Heartbeat line under the head (diagnostics)
let pulse = NSBezierPath()
pulse.lineWidth = 26; pulse.lineCapStyle = .round; pulse.lineJoinStyle = .round
let pts: [(CGFloat, CGFloat)] = [(240, 232), (420, 232), (462, 300), (512, 168), (560, 262), (590, 232), (784, 232)]
pulse.move(to: CGPoint(x: pts[0].0, y: pts[0].1))
for p in pts.dropFirst() { pulse.line(to: CGPoint(x: p.0, y: p.1)) }
color(0x52e3a4).setStroke(); pulse.stroke()

NSGraphicsContext.restoreGraphicsState()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
print("wrote \(out)")
