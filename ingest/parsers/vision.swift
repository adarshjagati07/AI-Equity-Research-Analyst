// Apple Vision OCR for one PNG: prints [text, x0, y0, x1, y1] per word, as fractions of the page.
// Usage: swift vision.swift page.png
import Foundation
import Vision

let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false  // it "corrects" numbers too
request.recognitionLanguages = ["en-US"]
try VNImageRequestHandler(url: URL(fileURLWithPath: CommandLine.arguments[1])).perform([request])

var words: [[Any]] = []
for line in request.results ?? [] {
  guard let best = line.topCandidates(1).first else { continue }
  for word in best.string.split(separator: " ") {
    guard let box = try best.boundingBox(for: word.startIndex..<word.endIndex)?.boundingBox else { continue }
    words.append([String(word), box.minX, 1 - box.maxY, box.maxX, 1 - box.minY])
  }
}
print(String(data: try JSONSerialization.data(withJSONObject: words), encoding: .utf8)!)
