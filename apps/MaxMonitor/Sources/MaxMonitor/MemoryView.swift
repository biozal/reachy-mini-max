import SwiftUI

/// What Max knows (facts) and what was said (the conversation log). Read-only.
struct MemoryView: View {
    @Environment(MaxStore.self) private var store
    @State private var mode = "facts"
    @State private var query = ""
    @State private var days = 1

    var body: some View {
        VStack(spacing: 12) {
            HStack {
                Picker("", selection: $mode) {
                    Text("Facts").tag("facts")
                    Text("Conversations").tag("talk")
                }
                .pickerStyle(.segmented)
                .frame(width: 260)
                if mode == "facts" {
                    TextField("Search by meaning, e.g. favorite band (empty = everything)", text: $query)
                        .textFieldStyle(.roundedBorder)
                        .onSubmit { Task { await store.loadFacts(query: query) } }
                    Button("Search") { Task { await store.loadFacts(query: query) } }
                } else {
                    Picker("Last", selection: $days) {
                        Text("day").tag(1); Text("3 days").tag(3); Text("week").tag(7); Text("month").tag(30)
                    }
                    .frame(width: 180)
                    Spacer()
                    Button("Refresh") { Task { await store.loadExchanges(days: days) } }
                }
            }
            if mode == "facts" { factsTable } else { talkList }
        }
        .task { await store.loadFacts(query: "") }
        .onChange(of: mode) { _, m in
            Task { m == "facts" ? await store.loadFacts(query: query) : await store.loadExchanges(days: days) }
        }
        .onChange(of: days) { _, d in Task { await store.loadExchanges(days: d) } }
    }

    private var factsTable: some View {
        Table(store.facts) {
            TableColumn("📌") { f in Text(f.pinned == true ? "📌" : "") }.width(24)
            TableColumn("Fact") { f in Text(f.text).textSelection(.enabled).lineLimit(3) }
            TableColumn("About") { f in Text(f.about ?? "") }.width(min: 60, ideal: 80)
            TableColumn("Source") { f in Text(f.source ?? "") }.width(min: 60, ideal: 80)
            TableColumn("Match") { f in Text(f.sim.map { String(format: "%.2f", $0) } ?? "") }.width(50)
            TableColumn("Updated") { f in Text(f.updated?.dayAndTime ?? "") }.width(min: 100, ideal: 120)
        }
    }

    private var talkList: some View {
        List(store.exchanges) { e in
            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text(e.t.dayAndTime).foregroundStyle(.secondary)
                    Text(e.speaker?.isEmpty == false ? e.speaker! : "someone").bold()
                }
                .font(.caption)
                Text(e.said).textSelection(.enabled)
                Text(e.reply).foregroundStyle(.blue).textSelection(.enabled)
            }
            .padding(.vertical, 4)
        }
    }
}
