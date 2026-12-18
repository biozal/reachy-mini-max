import SwiftUI

/// Everything Max prints, live, with search and quick filters.
struct LogView: View {
    @Environment(MaxStore.self) private var store
    @State private var search = ""
    @State private var filter = Filter.all
    @State private var follow = true

    enum Filter: String, CaseIterable, Identifiable {
        case all = "All", talk = "Conversation", recognition = "Who", memory = "Memory",
             health = "Health", problems = "Problems"
        var id: String { rawValue }

        func matches(_ line: String) -> Bool {
            switch self {
            case .all: return true
            case .talk: return line.contains("You:") || line.contains("Max:") || line.contains("⏱")
                || line.contains("whisper") || line.contains("heard, not for me")
            case .recognition: return line.contains("👀") || line.contains("🗣") || line.contains("🎯")
                || line.contains("voice ~")
            case .memory: return line.contains("🧠") || line.contains("💬") || line.contains("🙋")
                || line.contains("🎬") || line.contains("📚")
            case .health: return line.contains("[health") || line.contains("💤") || line.contains("☀️")
                || line.contains("📷") || line.contains("🎙")
            case .problems: return line.localizedCaseInsensitiveContains("error")
                || line.contains("Traceback") || line.contains("⚠️") || line.contains("[ears]")
                || line.contains("failed") || line.contains("unavailable")
            }
        }
    }

    private var shown: [LogLine] {
        store.log.filter { filter.matches($0.line) && (search.isEmpty || $0.line.localizedCaseInsensitiveContains(search)) }
    }

    var body: some View {
        VStack(spacing: 12) {
            HStack {
                Picker("", selection: $filter) {
                    ForEach(Filter.allCases) { Text($0.rawValue).tag($0) }
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 560)
                TextField("Search the log", text: $search).textFieldStyle(.roundedBorder)
                Toggle("Follow", isOn: $follow).toggleStyle(.switch)
            }
            ScrollViewReader { proxy in
                List(shown) { l in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text(l.t.clock).foregroundStyle(.secondary).frame(width: 84, alignment: .leading)
                        Text(l.line).foregroundStyle(color(l.line)).textSelection(.enabled)
                    }
                    .font(.system(.callout, design: .monospaced))
                    .id(l.seq)
                }
                .onChange(of: store.log.last?.seq) { _, last in
                    if follow, let last = shown.last?.seq ?? last {
                        proxy.scrollTo(last, anchor: .bottom)
                    }
                }
            }
            HStack {
                Text("\(shown.count) of \(store.log.count) lines").foregroundStyle(.secondary)
                Spacer()
                Button("Copy shown") {
                    let text = shown.map { "\($0.t.clock)  \($0.line)" }.joined(separator: "\n")
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(text, forType: .string)
                }
            }
            .font(.caption)
        }
    }

    private func color(_ line: String) -> Color {
        if Filter.problems.matches(line) { return .red }
        if line.contains("You:") { return .primary }
        if line.contains("Max:") { return .blue }
        if line.contains("[health") { return .secondary }
        return .primary
    }
}
