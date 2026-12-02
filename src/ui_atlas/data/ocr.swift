// Vision OCR for original UI captures. Input JSON maps frame keys to PNG paths.
import Foundation
import Vision

struct Entry: Codable {
    let lines: [String]
    let error: String?
}

let requestPath = CommandLine.arguments[1]
let confidence = CommandLine.arguments.dropFirst(2).first.flatMap(Float.init) ?? 0.35
let input = try JSONDecoder().decode([String: String].self,
    from: Data(contentsOf: URL(fileURLWithPath: requestPath)))
let output: [String: Entry] = Dictionary(uniqueKeysWithValues: input.sorted(by: { $0.key < $1.key }).map {
    (key, path) in
    do {
        let lines: [String] = try autoreleasepool {
            let request = VNRecognizeTextRequest()
            request.recognitionLanguages = ["zh-Hans", "en-US"]
            request.recognitionLevel = .accurate
            request.usesLanguageCorrection = false
            try VNImageRequestHandler(url: URL(fileURLWithPath: path)).perform([request])
            return (request.results ?? []).compactMap { observation in
                guard let candidate = observation.topCandidates(1).first,
                      candidate.confidence >= confidence else { return nil }
                let line = candidate.string.precomposedStringWithCompatibilityMapping
                guard (2...125).contains(line.count),
                      line.range(of: #"https?://|[A-Fa-f0-9]{12,}|(?:[A-Fa-f0-9]{4}[ -]){3,}|@[\w.-]+\."#,
                                 options: .regularExpression) == nil else { return nil }
                return line
            }
        }
        return (key, Entry(lines: lines, error: nil))
    } catch {
        return (key, Entry(lines: [], error: error.localizedDescription))
    }
})
let encoded = try JSONEncoder().encode(output)
FileHandle.standardOutput.write(encoded)
