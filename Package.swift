// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "DaapSimple",
    platforms: [
        .macOS(.v12)
    ],
    products: [
        .executable(name: "DaapSimple", targets: ["DaapSimple"])
    ],
    targets: [
        .executableTarget(
            name: "DaapSimple",
            path: "Sources/DaapSimple",
            swiftSettings: [
                .swiftLanguageMode(.v5)
            ]
        )
    ]
)
