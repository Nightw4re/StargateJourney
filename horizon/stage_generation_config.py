"""Read supported generation settings from the original NeoForge registrars."""
from __future__ import annotations

import re
from dataclasses import dataclass

from stage_mesh import source


@dataclass(frozen=True)
class Setting:
    key: str
    default: int | bool
    bounds: tuple[int, int] | None = None

    def validate(self, value):
        if self.bounds is None:
            if type(value) is not bool:
                raise ValueError(f"server.{self.key} must be a boolean")
        elif type(value) is not int or not self.bounds[0] <= value <= self.bounds[1]:
            raise ValueError(f"server.{self.key} must be an integer from {self.bounds[0]} to {self.bounds[1]}")
        return value


def original_settings(java):
    config = source(java / "config/CommonGenerationConfig.java")
    placement = source(java / "world/UniqueStructurePlacement.java")
    constants = {f"UniqueStructurePlacement.{key}": int(value.replace("_", ""))
                 for key, value in re.findall(r"public static final int (\w+)\s*=\s*([\d_]+);", placement)}

    def number(value):
        negative = value.startswith("-")
        token = value.removeprefix("-")
        result = constants[token] if token in constants else int(token.replace("_", ""))
        return -result if negative else result

    fields = {}
    integer = (r'\b(\w+)\s*=\s*server\b(?:(?!;).)*?\.defineInRange\("server\.([^"]+)",\s*(-?[\d_]+),'
               r'\s*(-?(?:[\d_]+|UniqueStructurePlacement\.\w+)),\s*(-?(?:[\d_]+|UniqueStructurePlacement\.\w+))\);')
    for name, key, default, low, high in re.findall(integer, config, re.S):
        fields[name] = Setting(key, number(default), (number(low), number(high)))
    switch = (r'\b(\w+)\s*=\s*new SGJourneyConfigValue\.BooleanValue\(\s*server,\s*"server\.([^"]+)",'
              r'\s*(true|false),')
    for name, key, default in re.findall(switch, config):
        fields[name] = Setting(key, default == "true")
    for field in fields.values():
        field.validate(field.default)
    return fields


@dataclass(frozen=True)
class GenerationSettings:
    fields: dict[str, Setting]
    overrides: dict[str, int | bool]

    def value(self, field):
        option = self.fields[field]
        return self.overrides.get(option.key, option.default)


def load_generation_settings(java, config_file=None):
    fields = original_settings(java)
    overrides = {}
    if config_file is not None:
        try:
            import tomllib as toml
        except ModuleNotFoundError:
            import tomli as toml
        with config_file.open("rb") as stream:
            server = toml.load(stream).get("server", {})
        if not isinstance(server, dict):
            raise ValueError("Expected a NeoForge [server] configuration table")
        overrides = {option.key: option.validate(server[option.key])
                     for option in fields.values() if option.key in server}
        if not overrides:
            raise ValueError("No supported CommonGenerationConfig settings found")
    return GenerationSettings(fields, overrides)


def stargate_axes(java, settings, buried=False):
    code = source(java / "world/UniqueStructurePlacement.java")
    surface = code.split("class Stargate extends UniqueStructurePlacement", 1)[1]
    parent, child = surface.split("class BuriedStargate extends Stargate", 1)

    def getter(class_body, name):
        pattern = rf"int {name}\(\)\s*\{{\s*return CommonGenerationConfig\.(\w+)\.get\(\);"
        value = re.search(pattern, class_body)
        if not value:
            raise ValueError(f"Unsupported Java {name} generation binding")
        return settings.value(value[1])

    axes = []
    for axis in "XZ":
        if not re.search(rf"int getChunkBoundMin{axis}\(\)\s*\{{\s*return 0;", parent):
            raise ValueError("Review Java Stargate lower chunk bounds")
        if buried and any(f"{name}{axis}()" in child for name in ("getChunkOffset", "getChunkBoundMin")):
            raise ValueError("Review Java buried Stargate axis overrides")
        axes.append([getter(parent, f"getChunkOffset{axis}"),
                     getter(child if buried else parent, f"getChunkBoundMax{axis}")])
    return axes
