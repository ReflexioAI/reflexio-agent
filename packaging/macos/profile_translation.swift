// Display projection only. Use installed languages without prompting or downloading.
import Foundation
import NaturalLanguage
import Translation

if #available(macOS 26, *) {
    let target = Locale.Language(identifier: CommandLine.arguments[1])
    let input = FileHandle.standardInput.readDataToEndOfFile()
    let texts = try JSONDecoder().decode([String].self, from: input)
    let availability = LanguageAvailability()
    var sessions: [NLLanguage: TranslationSession] = [:]
    var output: [String: String] = [:]
    for text in texts {
        guard let language = NLLanguageRecognizer.dominantLanguage(for: text) else { continue }
        let source = Locale.Language(identifier: language.rawValue)
        if source.isEquivalent(to: target) { continue }
        if sessions[language] == nil {
            guard await availability.status(from: source, to: target) == .installed else { continue }
            sessions[language] = TranslationSession(installedSource: source, target: target)
        }
        if let value = try? await sessions[language]?.translate(text).targetText, !value.isEmpty {
            output[text] = value
        }
    }
    FileHandle.standardOutput.write(try JSONEncoder().encode(output))
}
