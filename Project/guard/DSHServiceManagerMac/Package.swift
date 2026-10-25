// swift-tools-version:5.10
import PackageDescription

let package = Package(
    name: "DSHServiceManagerMac",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(
            name: "DSHServiceManagerMac",
            path: "Sources/DSHServiceManagerMac"
        )
    ]
)
