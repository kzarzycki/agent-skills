# Swift (Swift 6+ `swift-testing`, zero third-party dependencies)

Target modern Swift 6+ (`Sendable`, strict concurrency) with Apple's `swift-testing` framework. Avoid XCTest-era `SwiftCheck` and immature third-party Swift 6 PBT packages by using a small, zero-dependency seeded helper in your test target.

## Seeded `Sendable` helper

```swift
import Testing

public enum PbtProfile: String, Sendable {
    case pr, verify, nightly

    public var iterations: Int {
        switch self {
        case .pr: 75
        case .verify: 250
        case .nightly: 1000
        }
    }

    public var fixedSeed: UInt64? {
        self == .pr ? 0x5EED_CAFE_0000_0042 : nil
    }
}

public struct SplitMix64: RandomNumberGenerator, Sendable {
    private var state: UInt64
    public init(seed: UInt64) { self.state = seed }
    public mutating func next() -> UInt64 {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        return z ^ (z >> 31)
    }
}

public func checkProperty<T: Sendable>(
    profile: PbtProfile = .pr,
    seed overrideSeed: UInt64? = nil,
    generate: (inout SplitMix64) -> T,
    shrink: (T) -> [T] = { _ in [] },
    check: (T) throws -> Bool
) throws {
    let seed = overrideSeed ?? profile.fixedSeed ?? UInt64.random(in: 1...UInt64.max)
    var rng = SplitMix64(seed: seed)
    for i in 0..<profile.iterations {
        let candidate = generate(&rng)
        if try !check(candidate) {
            var smallest = candidate
            shrinkLoop: while true {
                for next in shrink(smallest) {
                    if try !check(next) { smallest = next; continue shrinkLoop }
                }
                break
            }
            Issue.record("Property failed on iteration \(i) (seed: \(seed)); shrunk: \(smallest). Replay with seed: \(seed)")
            return
        }
    }
}
```

## Replay and permanent regressions

- Replay any failure by passing `seed: <seed>` to `checkProperty(...)`.
- Commit every shrunk counterexample as a permanent `@Test` (or `@Test(arguments: [...])`) beside the property so it runs on every future PR.
- Gate heavy stateful properties behind a nightly-only test trait/tag so PR runs stay fast and deterministic.
