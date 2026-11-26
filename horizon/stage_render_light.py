"""Translate Minecraft LightTexture coordinates to Horizon block-entity draw coordinates."""


def from_java_light(value):
    sky_coordinate = (value >> 16) & 0xff
    block_coordinate = value & 0xff
    return sky_coordinate | (block_coordinate << 8)
