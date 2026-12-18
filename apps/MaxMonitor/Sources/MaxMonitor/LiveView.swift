import SwiftUI

/// What Max sees (with his detections drawn on it) next to what he's doing right now.
struct LiveView: View {
    @Environment(MaxStore.self) private var store

    var body: some View {
        HSplitView {
            camera
                .frame(minWidth: 480, maxWidth: .infinity, maxHeight: .infinity)
            ScrollView {
                StatusPanel().padding(12)
            }
            .frame(minWidth: 300, idealWidth: 340, maxWidth: 420)
        }
    }

    private var camera: some View {
        ZStack {
            Color.black
            if let img = store.frame {
                Image(nsImage: img).resizable().aspectRatio(contentMode: .fit)
            } else {
                VStack(spacing: 8) {
                    Image(systemName: store.status?.napping == true ? "moon.zzz.fill" : "video.slash")
                        .font(.system(size: 42))
                    Text(store.cameraNote)
                }
                .foregroundStyle(.secondary)
            }
        }
        .overlay(alignment: .topTrailing) {
            @Bindable var store = store
            Toggle("Max's view (brightened)", isOn: $store.enhanced)
                .toggleStyle(.switch)
                .padding(6)
                .background(.black.opacity(0.55))
                .foregroundStyle(.white)
                .padding(8)
        }
        .overlay(alignment: .bottomLeading) {
            HStack(spacing: 14) {
                legend(.green, "face (following)")
                legend(.blue, "body")
                legend(.yellow, "recognized")
                legend(.orange, "can't tell yet")
                legend(.red, "unknown")
            }
            .font(.caption)
            .padding(6)
            .background(.black.opacity(0.55))
            .foregroundStyle(.white)
            .padding(8)
        }
    }

    private func legend(_ color: Color, _ text: String) -> some View {
        HStack(spacing: 4) {
            RoundedRectangle(cornerRadius: 2).stroke(color, lineWidth: 2).frame(width: 12, height: 10)
            Text(text)
        }
    }
}

struct StatusPanel: View {
    @Environment(MaxStore.self) private var store
    @State private var napMinutes = 10.0

    var body: some View {
        let s = store.status
        VStack(alignment: .leading, spacing: 14) {
            // State
            HStack {
                Circle().fill(stateColor(s)).frame(width: 12, height: 12)
                Text(stateText(s)).font(.title3.bold())
                Spacer()
            }
            if let until = s?.napUntil, s?.napping == true {
                Text("Napping until \(until.clock): mic muted, camera off").foregroundStyle(.secondary)
            }

            // Nap / wake
            GroupBox("Nap") {
                HStack {
                    Stepper(value: $napMinutes, in: 1...240, step: napMinutes < 10 ? 1 : 5) {
                        Text("\(Int(napMinutes)) min")
                    }
                    Spacer()
                    if s?.napping == true {
                        Button("Wake up") { Task { await store.wake() } }
                    } else {
                        Button("Nap") { Task { await store.nap(minutes: napMinutes) } }
                            .disabled(!store.connected)
                    }
                }
            }

            GroupBox("Hearing") {
                VStack(alignment: .leading, spacing: 6) {
                    if s?.napping == true {
                        Text("Mic off").foregroundStyle(.secondary)
                    } else {
                        meter("Mic level", s?.health?.micPeak ?? 0)
                        meter("Speech", s?.health?.speech ?? 0)
                        row("Mic samples", s?.health?.micRate.map { "\(Int($0)) /s" })
                    }
                    row("Voice from", s?.voiceDirection.map { "\(Int($0))°" + (s?.voiceActive == true ? " (talking)" : "") })
                    if let h = s?.heard {
                        row("Last voice", "\(h.name ?? "unknown") \(String(format: "%.2f", h.score ?? 0))"
                            + (h.t.map { " · \($0.clock)" } ?? ""))
                    }
                }
            }

            GroupBox("Seeing") {
                VStack(alignment: .leading, spacing: 6) {
                    row("Camera", s?.camera.map { $0 + (s?.frameAge.map { String(format: " · frame %.1fs old", $0) } ?? "") })
                    row("Face seen", s?.faceSeenAgo.map { String(format: "%.0fs ago", $0) } ?? "not yet")
                    if let seen = s?.sees {
                        row("Last look", (seen.names?.isEmpty ?? true ? "no one" : seen.names!.joined(separator: ", "))
                            + (seen.t.map { " · \($0.clock)" } ?? ""))
                    }
                    row("Head", s.map { String(format: "yaw %+.0f°  pitch %+.0f°", $0.headYaw ?? 0, $0.headPitch ?? 0) })
                }
            }

            GroupBox("Last reply") {
                VStack(alignment: .leading, spacing: 6) {
                    if let t = s?.timing {
                        row("Whisper", t.whisper.map { String(format: "%.1f s", $0) })
                        row("First words", t.firstWords.map { String(format: "%.1f s", $0) })
                        row("First sound", t.firstSound.map { String(format: "%.1f s", $0) })
                        row("Total", t.total.map { String(format: "%.1f s", $0) })
                    } else {
                        Text("No reply yet").foregroundStyle(.secondary)
                    }
                }
            }

            GroupBox("Max himself") {
                VStack(alignment: .leading, spacing: 6) {
                    row("CPU", s?.health?.cpu.map { "\(Int($0))% of a core" })
                    row("Memory", s?.health?.memGb.map { String(format: "%.1f GB", $0) })
                    row("Brain", s?.model)
                    row("Knows faces", (s?.knownFaces ?? []).joined(separator: ", "))
                    row("Knows voices", (s?.knownVoices ?? []).filter { !$0.contains("~") }.joined(separator: ", "))
                }
            }
        }
    }

    private func stateText(_ s: MaxStatus?) -> String {
        guard let s, store.connected else { return "Offline" }
        if s.napping == true { return "Napping" }
        if s.asleep == true { return "Asleep (listening for his name)" }
        return (s.state ?? "?").capitalized + String(format: " · %.0fs", s.stateFor ?? 0)
    }

    private func stateColor(_ s: MaxStatus?) -> Color {
        guard let s, store.connected else { return .gray }
        if s.napping == true || s.asleep == true { return .purple }
        switch s.state {
        case "listening": return .green
        case "answering": return .blue
        case "transcribing", "deciding": return .yellow
        default: return .orange
        }
    }

    private func row(_ label: String, _ value: String?) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(label).foregroundStyle(.secondary).frame(width: 96, alignment: .leading)
            Text(value ?? "–").textSelection(.enabled)
            Spacer(minLength: 0)
        }
        .font(.callout)
    }

    private func meter(_ label: String, _ value: Double) -> some View {
        HStack {
            Text(label).foregroundStyle(.secondary).frame(width: 96, alignment: .leading)
            ProgressView(value: min(1, max(0, value)))
        }
        .font(.callout)
    }
}
