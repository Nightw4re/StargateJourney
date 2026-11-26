"""Stage the Java-derived pocket computer before packaging the native mod."""
import argparse
from pathlib import Path

import stage_crystal_computer_ui
import stage_crystal_programming
import stage_crystal_memory
import stage_crystal_memory_ui
import stage_memory_presentation
import stage_dhd_memory
from stage_assets import read_json, write_json


def convert(project, stage, report):
    programming = stage_crystal_programming.stage(project, stage)
    screen = stage_crystal_computer_ui.stage(project, stage)
    screens = project / "src/main/java/net/povstalec/sgjourney/client/screens/crystal_computer"
    memory_ui = stage_crystal_memory_ui.stage(project, stage)
    converted = {"PocketCrystalComputerScreen", "PocketCrystalComputerMainScreen", *memory_ui["convertedScreens"]}
    report["dhd_memory_history"] = stage_dhd_memory.stage(project, stage)
    report["pocket_crystal_computer"] = {
        "deferred_java_screens": sorted(
            path.relative_to(project).as_posix() for path in screens.glob("*.java") if path.stem not in converted
        ),
        "programming": programming,
        "screen": screen,
        "memory": stage_crystal_memory.stage(project, stage),
        "memory_ui": memory_ui,
        "memory_presentation": stage_memory_presentation.stage(project, stage),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = read_json(args.report)
    convert(Path(__file__).resolve().parents[1], args.stage, report)
    write_json(args.report, report)


if __name__ == "__main__":
    main()
