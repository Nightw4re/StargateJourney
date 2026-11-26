# Codex handoff: Stargate Journey Rust/Horizon port

## Repository and initial scope

- Target fork: `https://github.com/Nightw4re/StargateJourney`
- Upstream: `https://github.com/Povstalec/StargateJourney`
- Working code: `horizon/crates/sgjourney-address/src/address.rs`
- Shared Java rules: `src/main/java/net/povstalec/sgjourney/common/sgjourney/AddressRules.java`
- Original behavioural reference:
  `src/main/java/net/povstalec/sgjourney/common/sgjourney/Address.java`
- Original build: Minecraft 1.21.1 with NeoForge 21.1.248 via Gradle.
- Desired future target: Horizon 26.3, first native Rust, then Horizon Web.
- Initial contract: small independent library with no runtime dependencies.

## Implemented, and deliberately not claimed

The Rust crate implements a subset of the upstream Address model:
validation, parsing/formatting, address type, dialability, origin handling,
comparison and hashing. It is *not* an automatic Java→Rust compiler and is
*not* the Stargate Journey mod itself.

The source has been reviewed against public upstream Java methods. Test vectors
are in Rust. A JVM differential test and an actual Cargo build should be run
before claiming parity in production. No Java source, Java libraries, game
assets or external JARs are included in this patch.

Important differences from the original Java implementation:
- The Java constructors sometimes catch validation exceptions, log them, and
  leave an empty address. The Rust API instead returns `Result::Err`.
- Java's `addressStringToIntArray` returns `[]` for null or disallowed
  characters and can throw on numeric overflow. Rust returns explicit errors
  for disallowed characters and overflow.
- Java supports some Unicode digits; the Rust parser accepts ASCII digits.
- Upstream `equals` zero-pads missing symbols, but `compareTo` lexicographically
  compares the raw arrays. The Rust crate mirrors this by implementing padded
  `PartialEq`/`Hash` but exposing a separate `compare_symbol_arrays` method;
  there is intentionally no `Ord` implementation.
- Rust hashes the same nine padded positions using the caller's hasher.
  Java's numeric `hashCode` is outside the Rust contract.
- Random address generation, dimension-aware address variants, NBT/packet
  codecs, network routing and teleportation are not ported.

## Concrete next tasks for Codex

1. Configure the pinned converter as described in [README.md](README.md),
   then run `cargo test --manifest-path horizon/Cargo.toml` and
   `cargo fmt --manifest-path horizon/Cargo.toml --all --check`. Fix compiler or
   formatting issues, retaining the semantics and tests.
2. Add an upstream Java oracle test suite for the small `Address` subset.
   Compare valid/invalid addresses, canonical formatting, type/dialability,
   equality and edge cases, explicitly documenting known semantic differences.
3. Pin a specific Horizon build and verify its integration points before
   implementing a native mod. See the upstream
   [native mod documentation](https://github.com/horizon-rust/horizon/blob/main/docs/native-mods.md)
   for the `.hnmod` format and `horizon-mixins` workflow.
4. Probe which Horizon host APIs can provide server-side gate registration,
   tick state, saved data, player transfer and dimension management. Produce
   a gap matrix before promising functional teleportation.
5. Check the existing JSON definitions, such as stargate variants and recipes,
   against Horizon's [content mod format](https://github.com/horizon-rust/horizon/blob/main/docs/mods.md)
   and the selected build before importing them.
   Do not duplicate or redistribute third-party assets without permission.
6. Prototype two addresses/two gates and server-side routing with unit tests;
   only then add networking, graphics, and the WASM browser target.

## Intended architecture (subject to SDK verification)

- `sgjourney-address`: pure, reusable rules and value types.
- `sgjourney-data`: validated import of upstream JSON/assets, with a clean
  mapping and clear licensing.
- `sgjourney-horizon`: native integration, game entities and server logic.
- `sgjourney-render`: client rendering and event-horizon effects.

A build generator should move data and declared metadata automatically, but
cannot by itself turn NeoForge API calls and Minecraft runtime state into a
valid Rust/Horizon implementation. Keep each platform-specific adapter small
and test gameplay against the original Java mod when possible.

## Licensing

The upstream Stargate Journey repository declares **CC BY-NC-SA 4.0**.
This porting slice is adapted from its documented program behaviour and
is distributed on the same terms. Preserve attribution, noncommercial and
share-alike restrictions, and review other rights (including media/franchise
assets) before publishing distributions. Consult upstream maintainers for
any broader commercial use or official distribution. The pre-existing
repository's `LICENSE.txt` should remain untouched.
