# Stargate Journey Horizon fork

## Scope and upstream

- Maintain this fork as a Rust port of Stargate Journey for Horizon. Preserve upstream gameplay, registry IDs, world data formats, and assets where Horizon supports them. Document any necessary behavior differences and known gaps.
- Track [Povstalec/StargateJourney](https://github.com/Povstalec/StargateJourney) as upstream. Bring upstream changes into this fork. Target branches and pull requests at the fork, `Nightw4re/StargateJourney`.
- Start an upstream update from a specific upstream release tag and record its exact commit. Keep fork patches small and focused so they can be reapplied and reviewed release by release.
- Keep Horizon adapters, conversion tools, tests, and documentation under `horizon/`. Keep changes to upstream Java sources limited to the shared rules and other changes needed for the port. Put modpack-specific progression and balance in the modpack repository.

## Source and versioning

- Use upstream Java rules and assets as conversion inputs. Update the rule source, converter, or Horizon adapter as appropriate. Regenerate the staged package through `horizon/run-dev.ps1`; leave generated files under the ignored `horizon/target/` directory.
- Record the upstream release and commit, fork commit, Minecraft version, exact Horizon and Mixins revisions, and converter revision for a candidate build. Keep the SDK pins in the native manifest and development workflow consistent. Build against the exact pins.
- Derive the Horizon mod release number from its verified upstream base, with a Horizon suffix and iteration such as `0.6.55-horizon.1`. Keep `horizon/native-dev/Cargo.toml` and `horizon/native-dev/horizon-mod.toml` in sync for release changes. The `sgjourney-address` crate has its own version.
- Preserve upstream licenses, attribution, and notices in redistributed packages.

## Graphify

- Start architecture, caller and dependency questions with the applicable [Graphify commands](horizon/README.md#explore-the-code-with-graphify). Use the Horizon graph for port-wide work, the native mod or address crate graph for a single component, and the repository graph when tracing Java conversion inputs into Rust.
- Refresh the relevant graph if it is missing or after a branch switch or source changes. Confirm graph findings in the source before editing and follow the verification rules below. If Graphify is unavailable, continue with direct source inspection.

## Verification

- Follow `horizon/README.md` for prerequisites, the pinned Java-to-Rust converter, and build and smoke-test commands.
- Route Horizon Launcher builds through the task coordinator and the shared lock in `horizon/run-dev.ps1`. Agents use isolated conversion directories and headless tests. Coordinate resource-intensive builds before starting them.
- Before changing the upstream base, save a conversion coverage report. After the update, regenerate with `-ConvertOnly -CompareCoverage <baseline> -FailOnNewGaps`. Investigate new coverage gaps and record the effect of any known exceptions. The report measures conversion coverage; verify gameplay separately.
- Run the Rust workspace tests for changes to shared rules. Verify Java behavior for Java changes and compare equivalent inputs on both platforms when a gameplay rule changes.
- Before handing a build to the modpack, build it from a clean checkout and verify on an isolated Horizon instance. Smoke-test dialing, travel between dimensions, and save/reload. For changes that affect dedicated servers, verify the client/server path as well. Record the checks performed, any unresolved gaps, and the SHA-256 of the tested package.

## Working in the fork

- Check the branch, remotes, and working tree before editing. Preserve existing work, and keep commits scoped so upstream updates and fork changes can be reviewed.
- Use a topic branch for committed port changes. Check the target before pushing or opening a pull request. Keep upstream imports and fork-specific edits distinct in the history.
