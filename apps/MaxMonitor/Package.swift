// swift-tools-version: 6.0
// MaxMonitor: a diagnostics window for Max. Build the app with ./build_app.sh
import PackageDescription

let package = Package(
    name: "MaxMonitor",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(name: "MaxMonitor", path: "Sources/MaxMonitor")
    ],
    swiftLanguageModes: [.v5]
)
