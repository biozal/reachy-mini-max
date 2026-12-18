import SwiftUI

@main
struct MaxMonitorApp: App {
    @State private var store = MaxStore()

    var body: some Scene {
        WindowGroup("Max Monitor") {
            ContentView()
                .environment(store)
                .frame(minWidth: 980, minHeight: 640)
                .onAppear { store.start() }
        }
        .windowToolbarStyle(.unified)
    }
}

struct ContentView: View {
    @Environment(MaxStore.self) private var store
    @State private var tab = "live"

    var body: some View {
        VStack(spacing: 0) {
            if !store.connected {
                HStack {
                    Image(systemName: "bolt.horizontal.circle")
                    Text(store.lastError ?? "Connecting to Max…")
                    Spacer()
                }
                .padding(8)
                .background(.orange.opacity(0.2))
            }
            // Our own switcher instead of TabView: macOS draws TabView's tabs straddling the
            // content box's border, so the control and the content always ran together.
            Picker("", selection: $tab) {
                Label("Live", systemImage: "eye").tag("live")
                Label("Log", systemImage: "text.alignleft").tag("log")
                Label("Memory", systemImage: "brain").tag("memory")
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .frame(maxWidth: 360)
            .padding(.top, 12)
            .padding(.bottom, 12)
            Divider()
            Group {
                switch tab {
                case "log": LogView()
                case "memory": MemoryView()
                default: LiveView()
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .onChange(of: tab) { _, new in store.liveVisible = (new == "live") }
    }
}
