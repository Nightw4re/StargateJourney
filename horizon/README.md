# Stargate Journey → Horizon

This directory contains the Rust address library and a local development mod
for Horizon. The NeoForge mod uses the shared Java rules through its Gradle build.

## Explore the code with Graphify

Run these commands from the repository root with Node.js and uv on PATH. The
first refresh provisions Python 3.13 and Graphify 0.9.120. Graphify parses code
locally without an API key.

```powershell
node horizon/tools/graphify.mjs list
node horizon/tools/graphify.mjs refresh all
node horizon/tools/graphify.mjs query sgjourney-address "Address from_symbols validation"
node horizon/tools/graphify.mjs explain sgjourney-address address.rs
```

Refresh a single scope with `node horizon/tools/graphify.mjs refresh <scope>`.
Without a scope, refresh builds the horizon graph, which includes the Rust
projects and conversion scripts. Use native-dev for the native mod,
sgjourney-address for the address crate, and stargatejourney to include the
Java inputs. When a symbol is ambiguous, use the full node ID Graphify prints.

Graphs, HTML views and Markdown reports are written to
`horizon/.local-artifacts/graphify/<scope>/graphify-out/`. Generated packages,
SDK copies and runtime worlds are excluded from indexing. Check source
and Cargo manifests for behavior that depends on generated Rust,
conditional compilation or SDK integration.

## Conversion contract

The Java sources and upstream resources are the source of truth. After a rebase,
`run-dev.ps1 -ConvertOnly` regenerates the Horizon package from the current
checkout. If gameplay logic needs platform services, extract the portable
decisions into a Java class that NeoForge still calls. Add that class to
`crates/sgjourney-address/build.rs` so the same rules generate the Rust module.
Use source-reading converters for registries, models, textures, sounds and
other upstream data. Keep hand-maintained Rust focused on Horizon API calls,
state I/O, synchronization and rendering integration.

A gameplay gap is closed when the conversion can reproduce the behavior from
the current Java checkout. Keep the original Java call site wired to any
extracted rule, and make the native adapter consume that rule's generated Rust
output. A second, hand-written implementation of the rule does not close the
gap. For source-reading converters, test that a supported change to the Java
or resource input changes the generated output without editing Rust.

When upstream changes a format or the Horizon SDK lacks an equivalent hook,
record the exact unresolved source and cause in the conversion report.
The coverage report compares the generated output and gaps with its pre-rebase
snapshot. Review the original inputs, generated output and SDK adapter
separately. Run the converter tests and the native Rust unit tests before
building the development instance.

## Shared Rust address library

- A standalone Rust workspace with no external dependencies.
- Validation of Stargate address symbol lists (0–47, maximum length 9,
  no duplicates, and symbol 0 only at the end).
- Parsing and formatting Stargate addresses, chevron types, dialability,
  point-of-origin completion, and the unusual equality/hash behaviour
  observed in upstream `Address.java`.
- 20 address unit tests plus 8 integration tests covering ring routing and wormhole geometry.

## Generate and build the Rust library

The Java and Horizon mods share address, connection, DHD, crystal-effect,
wormhole, and transporter rules. The source-to-module list lives in
[build.rs](crates/sgjourney-address/build.rs). Cargo runs `new-java2rust` when a
listed Java source or the converter changes and writes the list of generated
files that the Horizon launcher stages. Gradle compiles the same classes as
part of the NeoForge mod.

Build `new-java2rust 0.1.0` from the pinned
[java2rust revision](https://github.com/henriksson-lab/java2rust/commit/e9389f528e49e3bbb126dfb962f57acc862bc5ba)
with `cargo build --locked` in a separate checkout using a Rust toolchain
(the isolated experiment used Rust 1.100.0) and a C compiler for Tree-sitter.
Then, from the Stargate Journey repository root in PowerShell:

```powershell
$env:SGJ_JAVA2RUST = 'C:\path\to\java2rust\target\debug\new-java2rust.exe'
cargo build --manifest-path horizon/Cargo.toml
cargo test --manifest-path horizon/Cargo.toml
```

The build expects the pinned converter at the configured absolute path.
The generated rules are compiled into the Rust library without a JVM dependency.

## Run the Horizon development instance

The native mod targets the installed Horizon build
`nightly-2026-11-22-2b77287` and launcher instance `stargatejourney-dev`.
From the repository root in PowerShell:

```powershell
.\horizon\run-dev.ps1        # build the mod for the instance
.\horizon\run-dev.ps1 -Play  # build and launch the instance
.\horizon\run-dev.ps1 -DataOnly # convert resources and write the report
.\horizon\run-dev.ps1 -ConvertOnly # stage resources, generated Rust and native adapters
```

The candidate version follows the upstream release recorded in
`upstream-base.json`. Conversion coverage records the fork's base commit, native
target revisions and converter pin, together with hashes of the staged files.
The native package includes the original license.

The script builds the address library, stages the generated rules
with the shared address module in an ignored directory, and asks Horizon
Launcher to build the local mod. The launcher uses its own SDK and toolchain.
The normal and prepared-package entry points share one Windows launcher lock across
worktrees. A second request exits before touching the shared stage or starting a
launcher. The lock remains held through verification and through an optional
play command. An already running launcher also causes the script to skip the
request. Prepare isolated conversions with `-ConvertOnly -ScratchRoot`.
Install an already verified snapshot with `-InstallPrepared <scratch-root>`.
The script checks the staged files and translated Java modules against its
coverage snapshot before it starts the launcher.
Use these entry points for native builds so every caller uses the lock. When
working in parallel, the coordinating agent runs launcher builds and assigns
one slot for heavyweight native SDK compilation. Other agents can run isolated
conversion tests while that slot is occupied.

To carry resolved addresses into a fresh Horizon world, run the following from
the repository root after creating the destination world and closing the game.
Replace the two save paths with the Java and Horizon save directories.

```powershell
python .\horizon\stage_universe_save.py 'C:\JavaSave\data\sgjourney-universe.dat' 'C:\HorizonSave\horizon-mod-data\stargatejourney_dev\universe-address-regions.tsv'
```

The importer copies resolved addresses and dimension assignments for registered
and additional non-generated Java datapack regions, with their addresses in registered
galaxies. It restores additions and removals from the saved galaxy registry before
initializing template addresses. For stock and custom regions it preserves saved overrides and cleared point-of-origin and symbol
set identifiers used by engraved symbols and cartouches. The client must provide
the corresponding artwork. A direct eight-chevron dial uses the saved address. A seven-chevron dial
from an imported region stays unresolved if the same address leads to different
destinations in two galaxies. Java does not save that iteration order. Java also
discards generated debug regions when reopening a world. The importer lists these.
The importer also preserves a custom or renamed Java region's name for `debugInfo`.
It writes a v5 address file only when an original name differs from its template
or the region has no template. Horizon continues to read v1–v4 files.
It creates a new address file only. An existing destination file is preserved.
For Java's saved network preferences, use the original settings file:

```powershell
python .\horizon\stage_universe_save.py --settings 'C:\JavaSave\data\sgjourney-stargate_network_settings.dat' 'C:\HorizonSave\horizon-mod-data\stargatejourney_dev\stargate-network-settings.tsv'
```

Saved world settings override the corresponding Common settings. To import
the original address and gate-selection options, including DHD and gate
generation preference and interstellar eight-chevron dialing, use:

```powershell
python .\horizon\stage_universe_save.py --common-config 'C:\JavaInstance\config\sgjourney-common.toml' 'C:\HorizonInstance\config\stargatejourney_dev\stargate-network-common.tsv'
```

Options absent from both files use the original Java defaults. To preserve
primary gate choices for a world whose gates keep their original addresses,
use a separate invocation before the new world's Horizon gate registry exists:

```powershell
python .\horizon\stage_universe_save.py --primaries 'C:\JavaSave\data\sgjourney-stargate_network_settings.dat' 'C:\HorizonSave\horizon-mod-data\stargatejourney_dev\stargates.tsv'
```

The registry will discover the actual gate blocks in the Horizon world. This
option carries their primary addresses, and the game supplies their locations
as chunks load.

For a world whose physical gates have been transferred at their original
coordinates, import Java's gate registry and its optional primary preferences
together into a new Horizon registry:

```powershell
python .\horizon\stage_gate_registry_save.py 'C:\JavaSave\data\sgjourney-block_entities.dat' 'C:\HorizonSave\horizon-mod-data\stargatejourney_dev\stargates.tsv' --network-settings 'C:\JavaSave\data\sgjourney-stargate_network_settings.dat'
```

The command carries registered addresses, dimensions, coordinates, gate types,
and routing preferences. It reports spawners and other records that require
evidence from the physical Java world. Copying the registry does not place or
activate gates. The command preserves an existing destination file.

To inspect the saved cable networks alongside the reachable native graph in
`/sgjourney debugInfo`, export the original Java snapshot into the world's mod
data directory. The snapshot contains signed network IDs and output positions.
Java's file stores neither dimensions nor the member cable positions. The
snapshot stays read-only and reflects the time of the Java save.

```powershell
python .\horizon\stage_conduit_save.py 'C:\JavaSave\data\sgjourney-conduits.dat' 'C:\HorizonSave\horizon-mod-data\stargatejourney_dev\java-conduits.tsv'
```

To carry over a wormhole that was already open in Java, import the original
connection records into the same world's mod data directory before starting Horizon.

```powershell
python .\horizon\stage_gate_connection_save.py 'C:\JavaSave\data\sgjourney-stargate_network.dat' 'C:\HorizonSave\horizon-mod-data\stargatejourney_dev\java-connections.tsv'
```

A connection can resume when all assembled gates are loaded at their
registered locations, including when the connection spans dimensions. The
original block entities must carry the same connection UUID, the sender and
receiver directions, and their encoded addresses. If Java saved the connection
during opening, the adapter checks each receiver's partial address against the
sender's address and resumes at the saved tick rather than dialing again.
Pass `--server-config 'C:\JavaSave\config\sgjourney-common.toml'` to the
exporter to preserve custom chevron speeds. Otherwise it uses the source
defaults. Imports whose original address cannot be resolved stay pending.

For a cross-dimension connection, each world restores its own gates. Travel
waits for confirmation from all worlds and for the original opening phase
to allow it. Open the affected dimensions and load the gate chunks to start
the import. The native world stores active and in-progress imports in
`active-stargates.tsv`. The imported UUID keeps a disconnected connection
closed on later restarts.
Archive version 3 also preserves each active connection UUID for `debugInfo`.
It retains imported Java UUIDs and reads older native archives, whose entries
may predate UUID storage.

The Stargate dialing policy, fluid vials, Naquadah Power Cells and Zero Point Modules can use settings from the original Java
world's NeoForge installation. With the Horizon world closed, import the original
`sgjourney-common.toml` into that world's mod data directory:

```powershell
python .\horizon\stage_dhd_memory.py --import-config 'C:\JavaInstance\config\sgjourney-common.toml' --settings-output 'C:\HorizonSave\horizon-mod-data\stargatejourney_dev\stargate-system-policy.tsv'
python .\horizon\stage-energy.py --import-config 'C:\JavaInstance\config\sgjourney-common.toml' --settings-output 'C:\HorizonSave\horizon-mod-data\stargatejourney_dev\power-cell-settings.tsv'
python .\horizon\stage_zpm_settings.py --import-config 'C:\JavaInstance\config\sgjourney-common.toml' --settings-output 'C:\HorizonSave\horizon-mod-data\stargatejourney_dev\zpm-common.tsv'
```

The importers require a new destination file. The gate policy importer reads the original
options for system-wide connections, disconnecting from either end, Classic gate upgrades,
redstone dialing, the kawoosh, return travel, aperture obstruction, mining a connected gate,
the wormhole time limit, Universe ring rotation, and address selection when building a Classic gate.
Missing keys use their Java defaults.
Horizon reads these settings once when it opens the save. Universe ring speed and the
wormhole time limit therefore follow the active save's import. Java gets those two
values from the installation's Common configuration when it initializes their classes.
Existing single-setting files remain valid. The upgrade setting also controls the
crystallizer output. The Java creative tab reads its own installation's Common configuration.
To preserve that distinction, import the same original common file on each client that uses
custom creative capacities or gate crystal settings. The folder below belongs to the target Horizon instance.

```powershell
python .\horizon\stage_creative_settings.py --import-config 'C:\JavaInstance\config\sgjourney-common.toml' --settings-output 'C:\HorizonInstance\config\stargatejourney_dev\creative-common.tsv'
```

The import includes both gate crystal toggles and the original DHD, transport ring, ring panel,
personal shield, vial and fuel rod creative capacities. It also reads the local Java option
for disabling energy requirements, which controls the charge bar on energy crystals. Missing entries retain their Java defaults.
A resource reload rebuilds the creative tabs after an import.
The server reads the Energy Crystal, Transfer Crystal and Memory Crystal settings at world startup
and sends their original SyncedConfig values to joining players. Import the common file into
the Horizon server's or single-player host's instance configuration directory.

```powershell
python .\horizon\stage_crystal_settings.py --import-config 'C:\JavaInstance\config\sgjourney-common.toml' --settings-output 'C:\HorizonInstance\config\stargatejourney_dev\crystal-common.tsv'
python .\horizon\stage_transceiver.py --import-config 'C:\JavaInstance\config\sgjourney-common.toml' --settings-output 'C:\HorizonInstance\config\stargatejourney_dev\transmission-common.tsv'
```

The radio import sets the server-side range of the GDO, transceiver and relaying gate, plus the maximum number of relay jumps. Missing settings use their Java defaults. Restart the world to apply the imported file.

The normal and advanced memory capacities control recording, editing, item bars and tooltips.
The other eight Java settings control the two energy capacities, their charge/discharge limits,
the energy targets, and the normal and advanced transfer rates. Charged crafting outputs
and the charged crystal supplied inside creative transport rings use the same capacity.

The server also loads the original cable transfer rates, Zero Point transfer flags,
network traversal limit and lightning charge at world startup. The same lightning
value is used for rods connected to a cable and strikes that charge a gate. Missing
keys use the Java defaults.

```powershell
python .\horizon\stage_conduit_energy.py --import-config 'C:\JavaInstance\config\sgjourney-common.toml' --settings-output 'C:\HorizonInstance\config\stargatejourney_dev\conduit-common.tsv'
```

Server ATA gene inheritance and therapy rates and the four ordered player-name/UUID lists use the original CommonGeneticConfig defaults. To import overrides, run `python horizon/stage_ata_settings.py --import-config <sgjourney-common.toml> --settings-output <instance-config>/stargatejourney_dev/ata-genetics.json`. The importer preserves an explicitly empty list. Players with an existing gene keep it across configuration changes.

Transport ring energy slots and the Goa'uld panel expose the original FE item capability to automation.
The original `protected_inventory_access` setting controls this access on protected blocks.
Protected block interactions and explosion filtering use the original server-side `CommonPermissionConfig` values and the
indirect owner of the explosion. Import the original settings with the following command.

```powershell
python .\horizon\stage_protected_explosions.py --import-config 'C:\JavaInstance\config\sgjourney-common.toml' --settings-output 'C:\HorizonInstance\config\stargatejourney_dev\protected-permissions.tsv'
```

The Power Cell importer preserves absent keys as Java defaults. Horizon reads both files
at world startup and sends the buffer and vial capacities to joining clients. The optional import uses Python 3.11's standard TOML
reader or `tomli` on earlier Python versions.

The reactor and both Naquadah Generators accept the same configuration file.
The converter reads the keys and numeric bounds from
`CommonNaquadahGeneratorConfig.java`, including the reaction time, output per
tick, storage, transfer and maximum fuel per rod:

```powershell
python .\horizon\stage_battery_settings.py --import-config 'C:\JavaInstance\config\sgjourney-common.toml' --settings-output 'C:\HorizonSave\horizon-mod-data\stargatejourney_dev\battery-common.tsv'
python .\horizon\stage_naquadah_generators.py --import-config 'C:\JavaInstance\config\sgjourney-common.toml' --settings-output 'C:\HorizonSave\horizon-mod-data\stargatejourney_dev\naquadah-generator-settings.tsv'
```

The battery importer reads the original Tech and ZPM Common configuration sections. A world file overrides its server-side capacity, transfer limit, and zero-point acceptance. For the local Common values used by the client battery tooltip and screen, write the same importer output to the instance config folder at `stargatejourney_dev/battery-common.tsv`. A server also uses that local file for values omitted by its world override.

To convert the original stock emissive block rules used by the discharged ZPM Hub renderer, set `SGJ_VANILLA_JAVA_SOURCES` to a NeoForm Java source root for the `minecraft_version` in `gradle.properties`. A transformed source directory under Gradle's `caches/ng_execute` can supply it. Use the directory containing `net/minecraft/world/level/block/Blocks.java`, `net/minecraft/client/renderer/LevelRenderer.java` and `META-INF/MANIFEST.MF`. Match the manifest's NeoForm `Specification-Version` to `minecraft_version`. `run-dev.ps1 -ConvertOnly` checks that version and records the source releases, hashes and emitted rules in `zero_point_modules.render_light`. Without this optional source input, the hub uses the SDK's propagated light and static block emission. The pinned SDK has no lookup for third-party emissive predicates or raw dynamic emission.

Ma'Tok uses the same source root to verify the inherited first-tick projectile event, hit geometry and persistence fields. The synthetic bolt waits for an entity-ticking ticket in its current chunk column. Its current chunk saves the original projectile state, including position, velocity and shooter. On reload, explosion power returns to the original constructor default because Java does not save it. Native projectile identity and loading bolts from Java entity saves still require engine support.

Import while the Horizon world is closed. The generator settings are read at world
startup. Transfers to other mods through Horizon's regular energy capability
use NeoForge's signed-int ceiling. Storage, reaction and transfers through
Stargate Journey's own energy capability use Java's long values.

To generate world data with the original world's NeoForge settings, pass its
configuration on the build command. This imports the original surface and
buried gate chunk bounds, obstruction choice, common structures and the tag used to search for gates in unexplored regions. The
generated coordinates and template choices apply to the built package.

A seven- or eight-chevron dial to a region without known gates searches its
installed dimensions, then retries selection using any discovered gates. The
pinned Horizon locator searches up to 100 placement cells. Java searches 150.
A negative result from that shorter search leaves DHD history unchanged. A
second activation on the initiating DHD cancels the search.

```powershell
.\horizon\run-dev.ps1 -WorldgenConfig 'C:\JavaInstance\config\sgjourney-common.toml'
```

The data conversion uses Python 3.9 or newer, Pillow 9.1 or newer for UV baking,
nbtlib for the original structure templates, and the prepared vanilla 26.3
registries from the pinned Horizon installation. It runs from the repository
sources on every build, before Cargo and the launcher.

### Regenerate after an upstream rebase

Use `-ConvertOnly` to produce the same package sources that the native build
consumes. It runs the conversion stages and compiles the shared Rust rules
with Cargo. The staged package is in `horizon/target/horizon-dev/stargatejourney`.
Run the default command for the Horizon native build, or add `-Play` to launch.

To compare with an earlier conversion, keep its coverage report and pass it to
the same script after the rebase:

```powershell
Copy-Item .\horizon\target\horizon-dev\conversion-coverage.json "$env:TEMP\sgjourney-before-rebase.json"
.\horizon\run-dev.ps1 -ConvertOnly -CompareCoverage "$env:TEMP\sgjourney-before-rebase.json"
```

`conversion-coverage.json` lists added, removed and changed files under
`src/main`, conversion scripts, Cargo build scripts, native adapter sources, translated Rust modules, staged assets and
data, and the known gaps reported by the converters. `conversion-report.json`
gives the conversion totals and reasons for unsupported definitions. A source
hash shows that a file changed. Behavior parity requires comparing results
with the Java mod. Use reports from two `-ConvertOnly` runs to compare the
Java2Rust module lists. The comparison also tracks Rust files generated by the Python stages in data-only conversions.
`reported_gap_counts` records shared, added and absent keys relative to the
selected baseline. A key can disappear after an implementation, rename or split.
The command census tracks each original `CommandInit` callback and records
generated bindings, documented blockers and callbacks still missing a binding.
Use `-FailOnNewGaps` with a baseline to write the full comparison and stop
the build when it finds newly skipped or unsupported definitions. It also detects
additional missing features in an already tracked biome and increases in deferred
resource counts.

Use `python horizon/audit-conversion.py --baseline <original-coverage> --coverage <candidate-coverage> --output <review.json> <review-tables...>`
to reconcile the original list with explicit implementation, test, and blocker
evidence. Each input table row has the original gap key in backticks, a status,
and its evidence. The audit keeps the candidate's additional keys beside the
review of the original list and records both coverage file hashes.

The coverage report also indexes every Java source by package, including
client code and integrations. It links literal registrations in the Java
initializers to their source lines and, where applicable, matching Horizon
registry files. The resource index covers all namespaces. Matches are
evidence of packaged data; they require separate gameplay checks. Registrations
computed by Java code still appear via their source file in the package index.

### Porting work toward upstream parity

1. Read upstream registrations, resources and model builders directly. Verify
   that new supported definitions show up after regeneration, and have the
   converter report unsupported input structures with their source locations.
2. Extract portable gameplay rules into Java classes used by the original
   mod and add those classes to the Cargo translation. Compare generated Rust
   against the same Java inputs and expected outcomes. Start with address
   assignment, destination priority, connection lifecycle and dimension travel.
3. Connect those rules to Horizon's storage, rendering and gameplay APIs.
   After the network and travel, extend the same approach to other gate types,
   transporter rings, machines, power, entities and world generation.
4. Verify the full pipeline with a clean conversion and a native build. Compare
   in-world cases with Java, including save/reload, gate discovery across
   dimensions, connection lifecycle, and equipment on players and stands.
The build command authorizes native code for that instance via
`--trust-native-code`. The launcher needs a signed-in Minecraft account for
play. Use `-Launcher` if its executable is installed outside the default path.

On joining a world, look for
`StargateJourney Dev: -1-2-3-4-5-6-0- can be dialed.` in chat.
Check another address or give yourself the test block with these in-game commands:

```text
/sgjourney address -1-2-3-4-5-6-0-
/sgjourney address -1-2-3-4-5-0-
/give @s stargatejourney_dev:stargate_test
```

The first address is dialable and the second is too short. The test block also
appears in the **StargateJourney Dev** creative tab. The Milky Way gate and DHD
have a separate test procedure below.

### Development items and blocks

Each development build reads Stargate Journey's Java item registrations and
block-item helper calls. It stages inventory entries with their original
`sgjourney:` IDs, translations and available icon textures in two creative
tabs, **Stargate Journey Items** and **Stargate Journey Blocks**.
For example:

```text
/give @s sgjourney:naquadah_ingot
/give @s sgjourney:naquadah_block
/give @s sgjourney:milky_way_stargate
```

Plain items preserve their supported literal Java settings, such as stack
size, rarity and fire resistance. Block items retain their IDs and use
compatible vanilla templates, with simple cubes as fallbacks. When an original
inventory model references a converted block model, the importer uses that
model in the inventory too. It keeps the original icon for items defined as
sprites.

### Phase one coverage

| Content | Offline conversion result |
| --- | --- |
| Item registry | 123 standalone items including two filled buckets, 19 equippable |
| Tiered items | 10 material tools and 8 gravers take their durability and repair ingredients from the registered tier. The tools also use the original mining and attack attributes. |
| Food | Four Java food registrations supply nutrition and saturation to the consumable components. |
| Block registry | 237 placeable inventory entries, two fluid blocks and 11 internal ring and shield blocks |
| Block models | 236 original block models, including cable connections and the gate meshes |
| Block item models | 203 original 3D inventory models |
| Recipes | 537 of 563 in the vanilla and retaining recipe passes, plus the 26 original machine recipes |
| Loot tables | All 216 original tables, plus basic drops for staged blocks without a converted table |
| Registry tags | The final staging pass resolves block, item, damage, entity and point-of-interest references after feature registration. The conversion report records remaining unresolved tags. |
| Advancements | 59 of 60 original definitions, including five repaired recipe-book links, dimension visits and wormhole travel criteria |
| Damage | 3 original damage types, 7 damage-type tags and death messages |

The script lists skipped files and fallback models in
`horizon/target/horizon-dev/conversion-report.json`. The bronze and steel iris
recipes use their original common tags. Other mods can add their ingots to those
tags to enable crafting. Four recipe-book entries now resolve to the unique
current recipe with the original output and unlock ingredient. The Ma'Tok entry
follows the current recipe ID and keeps its original inventory criterion. The Goa'uld loot table
preserves its furnace-smelting condition and requires the living entity for natural drops. The report also
lists deferred resources such as gate structure placement, unsupported world-generation
features and Stargate-specific definitions.

The damage resources are packaged. Applying them during wormhole gameplay is
part of the remaining connection and traversal work.

The copper pillar lamps use Horizon's redstone lamp behavior after the
converter checks it against both Java lamp classes. Their models, placement
axis and stage-specific light levels follow the original definitions. Copper
waxing, wax removal and axe scraping use the original material maps. Natural oxidation remains open.

All five DHDs use their original four directional block models. The Classic
DHD is a cube with separate original top, bottom and side textures, including
in the inventory. The Classic and Milky Way DHDs also have the local dialing
controls described below.

The four armor sets get their original slots, material stats, durability and
wearable texture layers. For Falcon and Jackal, the converter follows the Java
client registrations to the original head models and texture overrides. It
generates the geometry for the equipped head and keeps the original inventory
icons. The personal shield emitter can occupy the chest slot. Its fuel and
shield behavior still need runtime code.

Both liquid naquadah variants have filled buckets backed by Horizon's fluid
simulation. The converter reads their colors and flow parameters from Java.
NeoForge fluid-specific effects such as fog, viscosity and boating behavior
still need runtime code.

The four Unity growth stages reuse their original models and six facing
variants. The importer selects the matching amethyst bud or cluster template
from the dimensions of each Java registration. This carries directional
placement and the template's selection and collision shapes.

### Upright Milky Way gate

`stage-milky-way.py` reads the original Java layout, collision boxes, and
idle rendering routines. It bakes the shell, symbol ring, chevrons and a
Milky Way glyph set with the Tau'ri origin into the development package.
The native adapter renders those generated faces at the original scale.

Give yourself the Milky Way gate with `/give @s sgjourney:milky_way_stargate`
and place it as an item facing the desired direction. The original 24 occupied
cells span seven blocks across and seven high. The other cells in the opening
stay free. Placement requires air in the 23 companion cells. Breaking the
base or a segment clears the other matching parts without replacing unrelated
blocks. Break the base to recover the gate item in Survival.

### Dial between two Milky Way gates

The conversion script reads the listing command's path, dimension argument
name, and operator level from the original Java registration. In Horizon use,
for example, `/sgjourney stargateNetwork getAllStargates minecraft:overworld`.
Each entry includes the full address, base coordinates and connection state.
Click the address to copy it. The listing command also suggests dimension IDs
from the saved gate registry when the destination level is not loaded.
The listing reads the save's registry, including gates in unloaded chunks.
Existing development gates register on their first complete block-entity tick
and receive an address from the same seeded sampler used by Java. Read the
address again for gates placed before the registry was introduced.

The original `address` and `extragalacticAddress` subcommands display the
built-in regional templates. For example, run
`/sgjourney stargateNetwork address minecraft:the_nether` from the Overworld
to view its address in the shared galaxy. These templates are the input to
seven- and eight-chevron dialing on the default, non-randomized network. When
several registered gates share a region, selection uses the original gate
preferences and network restrictions. For a specific gate, dial its saved
nine-chevron address. With the original
default settings a destination in the same galaxy, such as the Nether from
the Overworld, uses its seven-chevron galactic address.

The receiving gate displays the sender's address using the scope of the
original dial. This reverse address is saved separately for each receiver,
including forwarded gates. If an imported region belongs to multiple shared
galaxies and its original Java map order is unavailable, a new connection uses
the sender's unique gate address for the receiving display.

1. Place two assembled gates. For a vanilla cross-dimension test, build and
   register the receiving gate before leaving its dimension. The DHD can
   request the endpoint chunks and wait for the receiving gate. On the pinned
   client, opening a closed destination dimension also requires remote chunk-area
   support. For a restart test, save on the sending side, exit and reopen the
   world, then copy the destination address from the listing before dialing.
   To enter the Nether for construction with operator commands, use a known
   safe destination in `/execute in minecraft:the_nether run tp @s X Y Z`.
2. Right-click the destination gate's base with an empty main hand to read
   its saved nine-chevron address in chat.
3. Place any of the five DHD variants within 16 blocks of the sending gate and
   closer to it than to the destination. Right-click the top of the DHD with
   an empty main hand and without sneaking to open its keypad. Clicking another
   face or clicking while sneaking opens its crystal drawer. A placed Milky Way
   DHD needs a fusion core in the power slot. Fit the drawer with energy and
   transfer crystals to charge its linked gate, and let the DHD fill its buffer
   before pressing buttons. Same-world opening costs 50 kFE at the original
   defaults. The values for all three connection types are generated from Java.
4. The circular panel uses the original Java DHD artwork and button layout.
   Hold **Shift** to see symbol numbers. Click the destination symbols in order,
   including the final **0**, then click the center button. **Backspace** clears
   the current address. Escape closes the panel without dialing. Reopening a
   DHD linked to the same gate during that server session shows the pending
   address.
5. The panel closes and the sending gate turns its inner ring to each
   symbol. Both gates light their chevrons in order. The kawoosh plays
   before the stable event horizon appears and the wormhole hum starts.
   Wait for that stable surface before walking through. The listing command
   reports `opening` during dialing and `connected` when travel is available.
   Reopen the DHD and click the center button or the origin glyph to disconnect.
   An established wormhole stops transporting players immediately when it
   disconnects. Gates that are still present then play the closing sound
   and the disconnect animation. A connection also ends when it runs out of
   power, when either ring breaks, or when either end unloads. An extended
   connection uses the higher draw configured in the original mod.
6. Walk through the front of the sending gate. The server places the player
   just in front of the receiving gate and turns their view to match its
   orientation. Leave room for the player and a floor on the exit side.
   The travel is refused while the exit is blocked or unloaded.

The conversion scripts extract the five DHD panel layouts, textures, hit
regions and sounds. The address adapters read glyphs and points of origin
from the original space location definitions. The DHD uses the exact dimension entry when available and selects its glyph set
from the Java dimension-prefix rules for dynamically named worlds.
For example, dimensions supplied by RFTools with the `rftoolsdim:` prefix use
the upstream universal glyphs. The exact address comparison,
rejection of self-dials and busy targets, and the timing boundaries for
opening and timeout use the generated Java rules. The destination aperture scan
reads its footprint, obstruction threshold and block classes from Java. At the
stock threshold eleven solid cells leave a Milky Way gate dialable, while twelve
obstruct it. Custom Universe settings and discovery of previously unknown gates
still require additional runtime support.

### Visit an original Stargate Journey world

The native mod bundles and enables the generated world generation data pack.
It converts the original dimension stems, terrain rules and biomes for
Horizon. An operator can enter a world, inspect its address and list its
registered gates with these commands.

```text
/execute in sgjourney:abydos run tp @s 0.5 150 -2.5
/sgjourney stargateNetwork address sgjourney:abydos
/sgjourney stargateNetwork getAllStargates sgjourney:abydos
```

The Stargate Network commands complete dimension names from the active data
pack and the game registry. For single-piece Milky Way pedestals the converter
reads each upstream root pool, its weights, start height, biome tag, terrain
adjustment and rotation. This includes Terra in the Overworld, the temperate
Milky Way pool, Cavum Tenebrae, Chulak, Tollan, Unitas and Rima. Pools whose
upstream biome tags are empty can be enabled by a data pack. Missing required
biome dependencies appear in the worldgen report. New chunks use the Java
seed rule to find the candidate location. The three buried Milky Way gates use
their separate source seed salt and generation bounds. Their original horizontal
rings sit five blocks below the ocean-floor heightmap. The generated DHD identifies its
paired gate and the network saves the region's primary gate. Generate the
destination chunk before dialing its world address. The Nether temple samples
its original absolute start height and retains both upstream templates. The
Java configuration default selects the obstructed variant with its pistons
and redstone. Set `$env:SGJ_GENERATE_OBSTRUCTED_STARGATES = 'false'` before conversion
for the original unobstructed pool. The same setting applies to Glacio when the
Ad Astra blocks are available in the target catalog. Glacio also uses its two
optional Ad Astra biome tags' entries for natural generation.
The five cartouche monuments use their upstream biome filters,
random-spread structure set and exclusion distance from the temple candidate.
On a monument's first load the lower cartouche samples its weighted address
table and saves the selected address. Subsequent loads reuse it and copy the
address and symbol set to the upper half. Use either half with an empty main
hand to read the address in chat and click it to copy. A point-of-origin symbol
beneath the lower half appends the origin. Randomized address regions outside
the built-in Universe data depend on an available region. Carved symbols retain
their saved glyph; staged templates advance engravings explicitly marked for generation.

The Goa'uld jungle pyramid uses its original 47 × 21 × 47 temple, six
loot chests, ring platform and control panel. The original structure setup
supplies a partially filled power cell for each device. The Badlands ziggurat
and its entrance join through their original horizontal jigsaw sockets. The
six treasure chests use the Badlands loot table. The abandoned desert pyramid
uses six source templates and weighted husk and spider challenge rooms. Its
sandstone switch cycles the original redstone state. The occupied desert
pyramid requires the Jaffa creature and structure-specific spawning.

Abydos City assembles eleven pieces from seven original templates. The entrance
is rigid and the other six templates follow the world-surface heightmap at each
column. The worldgen report distinguishes opt-in structures disabled by Java's
configuration defaults and definitions outside all original natural structure sets.
The three optional common cartouche monuments and ten common Milky Way gate
variants follow the Java default. Set
`$env:SGJ_COMMON_STARGATE_GENERATION = 'true'` before conversion to use their
original biome tags and random spread. Common Milky Way gates keep their
original upgrade and ID flags, root pool weights and Nether height ranges.
The report lists common gate variants
whose runtime behavior still needs conversion.

The Abydos pyramid assembles automatically from six original NBT templates into eleven pieces
with the source connector layout and fixed root rotation. Horizon blends
the terrain at the piece bounds. Java's additional terrain junction
adjustment has no equivalent in the pinned SDK. The pack also includes
original NBT templates for manual placement. The standalone Deep Dark pedestals
stay outside natural structure sets, as in Java. The standalone Great Pyramid
uses the engine's jigsaw processor. Its original center refers to three missing
child pools, which the report identifies by their source registry keys.

On a clean checkout, run `python horizon/prepare_worldgen_sources.py` once from
the project root. It reads `gradle.properties`, downloads the matching Minecraft
client and NeoForge universal JARs from their publishers, checks the SHA-256
values in `horizon/worldgen-source-lock.json` and caches the files in
`horizon/target/source-archives`. Subsequent worldgen conversions work offline.
Explicit `SGJ_MINECRAFT_JAR` and `SGJ_NEOFORGE_JAR` paths take precedence,
followed by the project archive cache and then the Gradle cache. After a source
version change, update the lock from the matching release or provide the exact
archives explicitly. Preparation reads resources without invoking Gradle or Java.

### Run the gate smoke test

After a native build, run `horizon/test-gates.ps1` from the repository root.
It creates a separate creative save, connects two Overworld gates, walks
through them, checks the travel advancement, builds a third gate in the
Nether, and restarts in the Overworld.
It then dials the destination through the DHD and checks the coordinates
and dimension after walking through. Use `-Destination sgjourney:abydos`
to run the same test with that Java dimension, or
`-Destination sgjourney:athos -Extragalactic` for an intergalactic trip.
The game runs offscreen
with the master volume muted in a separate game directory, and the test
prints the path of its reusable world. Use `-ManualLoading` to run the
comparison with a manually force-loaded target.

### Check crystal storage

1. Place any DHD and right-click its side with an empty hand.
   A sneak-right-click opens the same drawer. For a DHD placed with an older
   build, re-place it if the game reports that its drawer is missing.
2. Put `sgjourney:large_control_crystal` into the center slot and
   `sgjourney:memory_crystal` into one of the eight surrounding slots.
   The center should refuse the memory crystal and the surrounding slots
   should refuse the large control crystal.
3. Close and reopen the menu, then save and reload the world. The stacks
   should still be in the same slots and removable via the normal inventory.

The converter copies all five drawer textures and extracts the positions,
hints, accepted Stargate Journey items and stack limits. The drawer stores
items in the Horizon block entity. Unprogrammed communication crystals extend
its link range. The sending DHD's advanced protocols can close the wormhole
after its first traveler, once the Java inactivity interval has elapsed.
Eligible nearby players at either gate reset that timer. The energy target,
transfer limit, and network information are available as crystal calculations.
Actual energy consumption and network enforcement require adapters.

The converter bakes separate shell, symbol ring and chevron geometry. It
extracts the Java rotation speed, chevron order and lock time, and builds
the opening effect from the original texture frames, duration and profile.
Horizon draws the profile with a two-sided quad mesh. During the opening the
server also destroys blocks in the generated Java footprint without drops,
unless the iris is closed or the blocks are in the original immunity tag.
The `server.kawoosh_destroys_blocks` setting follows the Java default and can
be imported with `stage_dhd_memory.py --import-config`. The same converter
imports `server.kawoosh_disintegrates_entities`. The opening uses the original
immunity tag and damage order for players and standard vanilla living entities.
The pinned SDK lacks the post-removal death event source and specialized kill
behavior for the remaining entity types. The connection accepts travelers
after the effect finishes.

The converter also reads the Milky Way variant's sound events and stages their
original Ogg files and subtitle translations. The client plays the ring's
start, loop and stop at the sending gate, with the original loop fade timing.
Both gates play their chevron, opening, idle and closing sounds from the
shared animation clock. The opening sound starts 28 ticks before the visible
kawoosh. The idle loop fades in and out over 20 ticks. Audio uses Horizon's
positional block-sound channel.

The converter composites the disconnect texture sequence and the event horizon
into 46 frames using the original variant's phase durations. The horizon is
visible for the first 26 ticks of the transition.

The travel adapter uses the original crossing direction, radius, exit rotation
and default return policy generated from Java, with the original transit sound
at both ends. As in the Java default, only
Creative and Spectator can also enter the receiving gate to go back on the
same connection. In Survival, dial a new call in the opposite direction to
return. The adapter moves players on foot within and between supported
dimensions. It stops existing motion on arrival. It refuses disallowed
reverse travel; Java's reverse-wormhole damage is a separate open item.

Use `-DataOnly` to regenerate the pack without launching Horizon. The circular
DHD panels and their sounds were checked against the generated pack and the
client/server code was type-checked against the pinned SDK. The panel, sound
and dialing sequence still needs an in-game check.

The development build with the address login hook and the inventory entries
has been observed in Horizon. This expanded data conversion has been checked
offline against the pinned game's prepared registry. Recipe loading, drops
and placement still need an in-game check with the expanded build.

### Transport rings

The Ancient and Goa'uld platforms also render the original 3D ring in the
world. The converter reads Java's renderer registrations, texture paths,
dimensions, rotations and UVs, and packages the original audio. Java and the
generated Rust share the ring motion phases, transporter ID constraints,
route classification, and timing, energy and range calculations.
`/sgjourney transporter-id -1-2-3-4-5-6-7-` exercises Rust ID validation.
Use two powered platforms in the same dimension. Leave three
blocks of clear space above an upward-facing platform. Put the Goa'uld Ring
Panel on a wall near the sending platform and stand on the rings. The panel's
default buttons list reachable destinations in distance order. Select the
destination to start a cycle on both platforms. Each platform pays its own
transport cost and the travelers present at the two ends exchange places.

The blocks creative tab includes the original charged variants. Their cells,
crystals, slots and stored energy are generated from the Java item setup
methods. A plain platform can also receive a filled Power Cell in its own
inventory. The renderer uses the original ring geometry and motion rules,
and both ends play the original pre-transport and post-transport clips.
For a Survival setup, charge both platforms through the Power Cell slot in
each platform's inventory. The wall panel has its own power slot. Installing
both an energy crystal and a transfer crystal lets a charged panel supply
its linked platform. A rejected trip to an underpowered destination leaves
the sending platform's transport energy available for the next attempt.

After building the updated mod, use `/sgjourney transporterNetwork getAllTransporters minecraft:overworld`
to list the IDs and coordinates of registered transporters in that dimension.
The original chat action copies the selected transporter ID.

The world saves a seven-symbol identity for every discovered platform.
Duplicate IDs on copied platforms are reassigned. Selecting a previously
discovered destination after a world restart can load its chunk for the trip.

For frequency routing, place a programmed communication crystal in each
linked panel. Select the crystal's button, then the destination on its
network page. A programmed frequency of zero is valid.

The survival route uses the original crafting recipe for the pocket crystal
computer and the crystallizer recipes for regular and advanced communication
crystals. Hold the computer and a single crystal in opposite hands, use the
computer in the air, select the crystal, enter its frequency and save. An empty
field clears the frequency. A single crystal inserted into the computer with an
inventory secondary click can also be programmed. Repeat for the crystal in the
second panel. The converter reads the frequency rules, screen layout and textures from the
original mod. A native adapter handles input and inventory transactions.

With a memory crystal selected, use the computer on a block to save its
coordinates, or on a ring platform to save its transporter ID. Use the computer
in the air to rename, reorder, copy or delete records. Saving block data needs
a free slot. Pasting a new copy can evict the oldest record as in Java.
The original Create screen currently shows `TBD`. The gate address option is
disabled in the original save screen.

The ring panel can read stored transporter IDs and coordinates from that same
crystal. Coordinate travel resolves a registered platform in the current
dimension. An ID can also resolve a platform in another dimension of the same
address region, subject to the Java materialization, network and energy checks.
The shipped fixed regions place the stock worlds and the mod's worlds in
different regions. An end-to-end cross-dimensional rings scenario therefore
needs an additional registered world in a shared region. The regular and advanced capacities come from the source configuration defaults. A DHD with a memory crystal can record mapped
dial results, including the address, game time and original Java feedback ID.
If a crystal is full, the oldest entry passes to the next installed memory
crystal. The conversion report lists feedback paths that still lack an exact
mapping. Transport platforms use their own crystal inventory for the
corresponding transporter history. An ID dial and a coordinate dial keep
their distinct upstream record types, including when the destination chunk
has to load before the attempt can finish.

Both the Java and Horizon inventory meters use
`MemoryDisplayRules.java`. The Horizon build passes that class through java2rust.

To obtain two matching frequency crystals in a command-enabled development world, use:

```mcfunction
/give @s sgjourney:communication_crystal[sgjourney:frequency=42] 2
```

### Deferred decisions and dependencies

| Area | Needed for gameplay parity |
| --- | --- |
| Stargate network | Saved Universe settings, dynamically generated regions and discovery of previously unknown gates. The remote-chunk and multi-candidate path needs verification in the game. |
| Stargate variants | Assembly, specialized renderers and animations for gate variants beyond Milky Way, including structure-generated gates. |
| Crystals and power | Programming frequencies, applying access restrictions and call forwarding, incoming-controller autoclose, memory and energy behavior, and ownership/protection. Energy and fuel need Horizon capability and storage adapters. |
| Wormholes | Preparation in unsupported custom dimensions, vehicles, other entities, momentum, iris/shielding and reverse-travel damage require lifecycle and gameplay rules in Horizon. |
| Transport rings | Discovery of never-registered structures, remaining crystal-specific panel pages, engine validation of cross-dimensional passengers, advancement triggers and per-tick positioning of playing sounds. Relay selection is also unfinished in the original Java route. |
| Machines and recipes | State carried by dropped machines and remaining device adapters. |
| World generation | Placement rules beyond the ported pedestals and Abydos pyramid, terrain blending at jigsaw junctions and dimension-specific sky effects. |
| Entities and combat | Entity models, AI, spawning, faction rules and projectile hooks beyond the Ma'Tok adapter. |
| Equipment and item interactions | General damage absorption and melee knockback for the personal shield, special item data, crystal and coordinate tools, engraving, activation and persistent per-stack state. |
| Menus and networking | Remaining device inventories, config screens, synchronized settings and tool requests. |
| Progression and integrations | Custom advancement triggers, statistics, trade and profession behavior, JEI, CC:Tweaked and compatibility resources for other mods. |

The data conversion report lists unsupported states, recipes, and loot
definitions by resource ID and gives the reason they could not be imported.
Power Cell and ordinary storage calculations are generated from the same Java
rules used by the Java mod. The conversion also reads the buffer, vial,
transfer and fuel defaults and the original filled creative variants. The
native adapter registers the Vial and Power Cell capabilities. Use the Power
Cell in the offhand with the vial or an empty main hand to swap it. The
inventory also supports secondary-click insertion and extraction. The original
fluid meter and tooltip read the nested vial. Fuel-sensitive models and gate power
still need parity work.

The Ma'Tok conversion follows the registered item, weapon, model and entity
classes. The native adapter uses the generated rules for the weapon and
for the flight and impact of its plasma. The primary camera draws a
camera-facing cutout model generated from the original Java vertex positions,
UVs, texture and packed light. Peers without the optional render payload
use the particle fallback. Active shots last until impact or server shutdown.
NeoForge projectile events, deflection and post-hit enchantment effects remain
outside the adapter.

Both Naquadah Liquidizers and both Crystallizers use the original recipe
resources and the generated Java progress rule. The converter preserves
recipe costs and output components. The menus show the fluid texture, fill
level, and a tooltip with quantity and capacity. The original dump controls
empty either liquidizer tank independently or the crystallizer's input tank.
The converter also reads the sided Java item handlers and fluid container slot
limits. For a Survival player using the correct tool, breaking an operating
machine snapshots its block entity and energy on the original Java loot item.
Placing the item restores the machine. The player-harvest adapter suppresses
the native container spill for that removal. Non-player block replacement
still follows the engine's container behavior.

The Rima pedestal carries the gate, DHD, transport rings and wall panel from
the original template. The converter preserves the panel's stored energy and
fuel cell and derives its four directional shapes from Java. The control menu and
energy transfer are covered by the transport ring checks above.
Fire pits generate their ignition rules and ambient particles from
`FirePitBlock.java` and its registration. Horizon emits the original particles
on its client animation tick while the pit is lit. In Survival, flint and steel
loses durability and a fire charge is consumed. Use an empty hand to extinguish
the pit.

For everyday conversion checks, run the Python regression suite. It discovers
the converter tests automatically and runs them sequentially against Java
sources and temporary fixtures, including the Java-to-Rust regression tests when
`SGJ_JAVA2RUST` points to the pinned translator. It works before the first native build and
does not launch the game. Select one area for a smaller check.

```powershell
.\horizon\test-conversion.ps1
.\horizon\test-conversion.ps1 -Area ring_network
```

To type-check the complete native package on Windows, run
`python -B horizon/check-native-metadata.py` from the project root. The check
uses the normal converters, translates the shared Java rules, and checks Rust
types against the installed SDK in a temporary folder. It leaves the development
instance available while it runs. Pass `--keep-stage` to refresh the generated
package and both reports in `target/horizon-dev` and type-check that exact package. To execute the native adapter unit tests against
an already staged package, run the following command. It links only the test
executable to the installed SDK and runs its cases serially.

```powershell
python -B horizon/check-native-metadata.py --unit-tests --package horizon/target/horizon-dev/stargatejourney
```

The native tests admit the staged Rust parts through the pinned SDK registrar
and check the mod's lifecycle decisions. The server tag notice invalidates
cached data during reload. Space locations are read once the world is ready on
startup or before the next server tick after a reload. The shutdown tests cover
both a failed opening and cleanup while an open server still owns its levels.
These checks run without opening a world.

The personal shield has its original heavy-liquid-naquadah tank and charged
creative variant. For a hit on a living entity wearing the charged shield,
the projectile adapter reverses the velocity and charges fuel using the
upstream impact rule. The general damage hook in the pinned SDK supplies a
restricted level host. Applying the original melee equipment debit and attacker
knockback at that point remains open.

Choose a check according to what changed:

| Change being checked | Lightweight scenario | Verification that needs the engine |
| --- | --- | --- |
| Address and command registrations | Check galaxy address collisions, optional origin, permission and argument conversion | Live dimension suggestions and command dispatch |
| DHD and gate rendering | Compare generated glyph pixels, panel slots, ring geometry, closing frames and original audio assets | Click handling, rendering and playback |
| Crystal computer and memory | Regenerate the computer and ring panel together, exercise list edits, history overflow and rejection of stale saves | Inspect the open screen, inventory synchronization and memory after restarting the world |
| Transport rings | Change Java capacities, cost, identity and network rules in fixtures and inspect the generated output | Persistent IDs after restart, slot synchronization and loading a destination chunk |
| Weapons and world generation | Change fuel and damage constants, plasma mesh, terrain settings and structure inputs | Actual hits and explosions, placement in a generated world |
| Machines and recipes | Check the original recipe catalog, components, slot rules and changed tag ingredients | Energy transactions, hopper access and tank menus |

The standalone Cargo tests under `crates/sgjourney-address/tests` also exercise
the translated Rust rules for transport routing and wormhole geometry. Those
tests require a Rust compilation and are separate from the lightweight Python suite.

After a native build, the gameplay checks use fresh offscreen saves with
master volume zero. The test generates the Java-selected chunk and inspects
the registered gate. The combined test covers Ma'Tok, machines, Chulak,
Unitas, Rima and Abydos with seed 42. The separate Tollan test uses seed 3.
On the pinned Horizon build,
Tollan's lava and magma features can overwrite part of the gate at seed 42.

```powershell
.\horizon\test-gameplay.ps1 -Feature MaTok
.\horizon\test-gameplay.ps1 -Feature HeavyMaTok
.\horizon\test-gameplay.ps1 -Feature PlasmaRender
.\horizon\test-gameplay.ps1 -Feature GeneratedGate -GateWorld sgjourney:chulak -GateChunk 25,57
.\horizon\test-gameplay.ps1 -Feature GeneratedGate -GateWorld sgjourney:tollan -Seed 3 -GateChunk 10,5
.\horizon\test-gameplay.ps1 -Feature GeneratedGate -GateWorld sgjourney:unitas -GateChunk 25,57
.\horizon\test-gameplay.ps1 -Feature Abydos
.\horizon\test-gates.ps1 -GeneratedAbydos
.\horizon\test-gameplay.ps1 -Feature Rima
.\horizon\test-gameplay.ps1 -Feature RingTravel
.\horizon\test-gameplay.ps1 -Feature RingPower
.\horizon\test-gameplay.ps1 -Feature RingPanelPower
.\horizon\test-gameplay.ps1 -Feature RingIdentity
.\horizon\test-gameplay.ps1 -Feature RingNetwork
.\horizon\test-gameplay.ps1 -Feature RingFrequencies
.\horizon\test-gameplay.ps1 -Feature FirePit
.\horizon\test-gameplay.ps1 -Feature Automation
.\horizon\test-gameplay.ps1 -Feature Oasis
.\horizon\test-gameplay.ps1 -Feature Liquidizers
.\horizon\test-gameplay.ps1 -Feature Crystallizers
.\horizon\test-gameplay.ps1 -Feature Tanks
.\horizon\test-gameplay.ps1 -Feature Combined
```

See the matching
[Horizon native mod guide](https://github.com/horizon-rust/horizon/blob/2b77287de099c9316278ba7ac4d83590fdb7ef30/docs/modding/src/start/first-mod.md).

See [CODEX_HANDOFF.md](CODEX_HANDOFF.md) for the source references, compatibility
caveats, and a stepwise implementation plan.

### PDA readings from a Java world

To retain positive Goa’uld bloodstream scans when migrating a world, run this from the project root with the Java save closed.

```powershell
python .\horizon\stage_pda_hosts.py --java-world 'C:\saves\JavaWorld' --world-data 'C:\saves\HorizonWorld\data'
```

Use the Horizon mod world-data root that also holds the `stargatejourney_dev` directory. The importer creates `stargatejourney_dev/pda-hosts.tsv` exclusively and Horizon loads it at server startup. Imported readings require the same entity type and UUID in both worlds. A live original Goa’uld host attachment takes precedence over an imported reading. Standard gzip, zlib and uncompressed entity regions are supported, including external chunks. Unsupported compression stops the conversion before it writes the result.
