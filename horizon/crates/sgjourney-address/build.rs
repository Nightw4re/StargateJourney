use std::env;
use std::fs;
use std::hash::{DefaultHasher, Hash, Hasher};
use std::path::Path;
use std::path::PathBuf;
use std::process::Command;

fn main() {
    let java = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(
        "../../../src/main/java/net/povstalec/sgjourney/common/sgjourney",
    );
    println!("cargo:rerun-if-env-changed=SGJ_JAVA2RUST");

    let converter = PathBuf::from(env::var_os("SGJ_JAVA2RUST").expect(
        "Set SGJ_JAVA2RUST to the absolute path to the pinned new-java2rust binary (see horizon/README.md)",
    ));
    assert!(converter.is_absolute(), "SGJ_JAVA2RUST must be an absolute path");
    println!("cargo:rerun-if-changed={}", converter.display());
    let converter_digest = digest(&read(&converter));

    let out_dir = PathBuf::from(env::var_os("OUT_DIR").expect("Cargo must set OUT_DIR"));
    let modules = [
        ("GateVariantRules.java", "gate_variant_rules.rs"),
        ("AddressRules.java", "address_rules.rs"),
        ("AddressGenerationRules.java", "address_generation_rules.rs"),
        ("ConnectionRules.java", "connection_rules.rs"),
        ("dhd/DhdRules.java", "dhd_rules.rs"),
        ("dhd/CrystalEffectRules.java", "crystal_effect_rules.rs"),
        ("EnergyRules.java", "energy_rules.rs"),
        ("MachineProgressRules.java", "machine_progress_rules.rs"),
        ("MemoryDisplayRules.java", "memory_display_rules.rs"),
        ("StaffWeaponRules.java", "staff_weapon_rules.rs"),
        ("KaraKeshRules.java", "kara_kesh_rules.rs"),
        ("TriniumArrowRules.java", "trinium_arrow_rules.rs"),
        ("TransporterRules.java", "transporter_rules.rs"),
        ("TransceiverRules.java", "transceiver_rules.rs"),
        ("InterfaceSignalRules.java", "interface_signal_rules.rs"),
        ("GeneDetectorRules.java","gene_detector_rules.rs"),
        ("CopperWeatheringRules.java","copper_weathering_rules.rs"),
        ("TimeDisplayRules.java","time_display_rules.rs"),
        ("IrisRules.java", "iris_rules.rs"),
        ("WormholeRules.java", "wormhole_rules.rs"),
        ("UniqueStructurePlacementRules.java", "unique_structure_placement_rules.rs"),
    ];
    for (source, target) in modules {
        translate(&converter, converter_digest, &java.join(source), &out_dir.join(target));
    }
    let listing = modules.map(|(_, target)| target).join("\n");
    fs::write(out_dir.join("generated-modules.txt"), listing)
        .expect("Could not write the generated module list");
    let sources = modules
        .map(|(source, target)| format!("{source}\t{target}"))
        .join("\n");
    fs::write(out_dir.join("generated-sources.tsv"), sources)
        .expect("Could not write the generated module source mapping");
}

fn read(path: &Path) -> Vec<u8> {
    fs::read(path).unwrap_or_else(|error| panic!("Could not read {}: {error}", path.display()))
}

fn digest(value: &impl Hash) -> u64 {
    let mut hash = DefaultHasher::new();
    value.hash(&mut hash);
    hash.finish()
}

fn translate(converter: &Path, converter_digest: u64, source: &Path, target: &Path) {
    println!("cargo:rerun-if-changed={}", source.display());
    let stamp = target.with_extension("java2rust-stamp");
    // The CLI receives exactly one source path and translates that file by itself.
    let key = digest(&(converter_digest, source, read(source)));
    let signature = |output: &Vec<u8>| format!("{key:016x}\t{:016x}\n", digest(output));
    if let (Ok(previous), Ok(output)) = (fs::read_to_string(&stamp), fs::read(target))
        && previous == signature(&output)
    {
        return;
    }
    let output = Command::new(converter)
        .arg(source)
        .output()
        .unwrap_or_else(|error| panic!("Could not run {}: {error}", converter.display()));
    assert!(
        output.status.success() && !output.stdout.is_empty(),
        "{} translation failed ({}):\n{}",
        source.display(),
        output.status,
        String::from_utf8_lossy(&output.stderr)
    );

    fs::write(target, &output.stdout)
        .unwrap_or_else(|error| panic!("Could not write {}: {error}", target.display()));
    fs::write(&stamp, signature(&output.stdout))
        .unwrap_or_else(|error| panic!("Could not write {}: {error}", stamp.display()));
}
