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
            TabView(selection: $tab) {
                LiveView().padding(.top, 12).tabItem { Label("Live", systemImage: "eye") }.tag("live")
                LogView().padding(.top, 12).tabItem { Label("Log", systemImage: "text.alignleft") }.tag("log")
                MemoryView().padding(.top, 12).tabItem { Label("Memory", systemImage: "brain") }.tag("memory")
            }
            .padding(8)
        }
        .onChange(of: tab) { _, new in store.liveVisible = (new == "live") }
    }
}
