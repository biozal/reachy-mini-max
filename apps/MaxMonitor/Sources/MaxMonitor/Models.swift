import Foundation

// What Max's diagnostics server (max/diag.py) sends. Everything is optional so an older or
// newer Max never breaks the app.

struct MaxStatus: Decodable {
    var time: Double?
    var state: String?
    var stateFor: Double?
    var napping: Bool?
    var napUntil: Double?
    var asleep: Bool?
    var awakeUntil: Double?
    var camera: String?
    var frameAge: Double?
    var faceSeenAgo: Double?
    var headYaw: Double?
    var headPitch: Double?
    var voiceDirection: Double?
    var voiceActive: Bool?
    var sees: Sees?
    var heard: Heard?
    var timing: Timing?
    var health: Health?
    var knownFaces: [String]?
    var knownVoices: [String]?
    var model: String?
    var logSeq: Int?

    struct Sees: Decodable { var names: [String]?; var t: Double? }
    struct Heard: Decodable { var name: String?; var score: Double?; var t: Double? }
    struct Timing: Decodable {
        var whisper: Double?; var firstWords: Double?; var firstSound: Double?; var total: Double?; var t: Double?
    }
    struct Health: Decodable {
        var micRate: Double?; var micPeak: Double?; var speech: Double?; var cpu: Double?
        var peakMemGb: Double?; var memGb: Double?; var t: Double?
    }
}

struct LogLine: Decodable, Identifiable, Hashable {
    var seq: Int
    var t: Double
    var line: String
    var id: Int { seq }
}

struct Fact: Decodable, Identifiable, Hashable {
    var id: Int
    var text: String
    var about: String?
    var source: String?
    var pinned: Bool?
    var updated: Double?
    var sim: Double?
}

struct Exchange: Decodable, Identifiable, Hashable {
    var t: Double
    var speaker: String?
    var said: String
    var reply: String
    var id: Double { t }
}

extension Double {
    /// "3:04:12 PM" for a Unix time.
    var clock: String {
        let f = DateFormatter()
        f.timeStyle = .medium
        return f.string(from: Date(timeIntervalSince1970: self))
    }
    /// "Dec 18, 3:04 PM" for a Unix time.
    var dayAndTime: String {
        let f = DateFormatter()
        f.dateFormat = "MMM d, h:mm a"
        return f.string(from: Date(timeIntervalSince1970: self))
    }
}
