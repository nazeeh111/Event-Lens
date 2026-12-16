// Rasterize Event Lens's small bracket-and-wave mark at macOS icon sizes.
import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers

let output = URL(fileURLWithPath: CommandLine.arguments[1])
let tags = [16: ["icp4", "ic11"], 32: ["icp5", "ic12"], 128: ["ic07", "ic13"],
            256: ["ic08", "ic14"], 512: ["ic09", "ic10"]]
var entries = Data(), index = Data()
func header(_ tag: String, _ size: Int) -> Data {
    var length = UInt32(size+8).bigEndian
    return Data(tag.utf8) + withUnsafeBytes(of:&length) {Data($0)}
}
let colors = CGColorSpace(name:CGColorSpace.sRGB)!
func color(_ rgb: Int) -> CGColor {
    let c = [16, 8, 0].map{ CGFloat((rgb >> $0) & 255) / 255 }
    return CGColor(colorSpace:colors,components:c+[1])!
}
for points in [16,32,128,256,512] {
    for scale in 1...2 {
        let size = points * scale
        let ctx = CGContext(data:nil,width:size,height:size,bitsPerComponent:8,bytesPerRow:0,space:colors,bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
        // A 40-unit view box with optical margins for the Dock.
        ctx.translateBy(x:CGFloat(size)*0.07,y:CGFloat(size)*0.93)
        ctx.scaleBy(x:CGFloat(size)*0.86/40,y: -CGFloat(size)*0.86/40)
        ctx.setFillColor(color(0x173b34))
        ctx.addPath(CGPath(roundedRect:CGRect(x:1,y:1,width:38,height:38),cornerWidth:10,cornerHeight:10,transform:nil))
        ctx.fillPath()
        ctx.setLineJoin(.round)
        ctx.setLineCap(.round)
        ctx.setLineWidth(size == 16 ? 3 : 2.5)
        func stroke(_ points:[(Double, Double)],_ value:Int){
            ctx.setStrokeColor(color(value))
            ctx.addLines(between:points.map{CGPoint(x:$0.0,y:$0.1)})
            ctx.strokePath()
        }
        stroke([(15,10),(9,10),(9,30),(15,30)],0xd2f8df)
        stroke([(25,10),(31,10),(31,30),(25,30)],0xd2f8df)
        stroke([(14,20),(17,20),(20,13),(20,27),(23,20),(26,20)],0xffb35f)
        let pixels = NSMutableData()
        let dst = CGImageDestinationCreateWithData(pixels as CFMutableData,UTType.png.identifier as CFString,1,nil)!
        CGImageDestinationAddImage(dst,ctx.makeImage()!,nil)
        guard CGImageDestinationFinalize(dst) else {fatalError("Failed to render application mark")}
        let record = header(tags[points]![scale-1],pixels.length)
        entries.append(record)
        entries.append(pixels as Data)
        index.append(record)
    }
}
let body=header("TOC ",index.count)+index+entries
try (header("icns",body.count)+body).write(to:output,options:.atomic)
