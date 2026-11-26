"""Read the Java local axes used by a regular, upward or downward gate."""
from functools import lru_cache
import re

from stage_mesh import methods, source


DIRECTIONS = {"north": (0, 0, -1), "east": (1, 0, 0), "south": (0, 0, 1), "west": (-1, 0, 0),
              "up": (0, 1, 0), "down": (0, -1, 0)}


@lru_cache
def axes(java_blocks):
    orientation = source(java_blocks / "Orientation.java")
    part = source(java_blocks / "StargatePart.java")
    ring = next(methods(part, "getRingPos", "BlockPos"))
    if not all(expr in ring for expr in ("newDirection = direction.getClockWise()",
                                         "centerDirection = Orientation.getCenterDirection(direction, orientation)",
                                         "return pos.relative(newDirection, this.width).relative(centerDirection, this.height)")):
        raise ValueError("Unsupported Java gate part transform")
    names = re.findall(r'\b(\w+)\("(\w+)",\s*\d+,\s*-?\d+\)',orientation)
    result = {}
    def vector(expr, facing):
        if expr == "facingDirection":
            return DIRECTIONS[facing]
        if expr == "facingDirection.getOpposite()":
            return tuple(-x for x in DIRECTIONS[facing])
        if expr.startswith("Direction."):
            return DIRECTIONS[expr.split(".")[1].lower()]
        raise ValueError(f"Unsupported orientation direction {expr}")
    selectors = []
    for name in ("getCenterDirection","getForwardDirection"):
        method = next(methods(orientation,name,"Direction"))
        cases = dict(re.findall(r"case (\w+):\s*return ([^;]+);", method))
        default, = re.findall(r"}\s*return ([^;]+);\s*$", method)
        selectors.append((cases,default))
    for facing in ("north","east","south","west"):
        x, _, z = DIRECTIONS[facing]
        for label, serialized in names:
            across = (-z, 0, x)
            up, front = (vector(cases.get(label, default), facing) for cases,default in selectors)
            result[(facing,serialized)] = (across, up, front)
    return result


def original_layout(blocks, palette, base, source_root, ring_id="sgjourney:milky_way_ring"):
    props = palette[int(base["state"])]["Properties"]
    facing, orientation = str(props["facing"]), str(props["orientation"])
    java_blocks = source_root.parents[1] / "java/net/povstalec/sgjourney/common/blockstates"
    across, up, front = axes(java_blocks)[(facing,orientation)]
    parts = {name: (int(width),int(height)) for name,width,height in re.findall(
        r'[A-Z0-9_]+\("([a-z0-9_]+)",\s*(-?\d+),\s*(-?\d+)\)', source(java_blocks/"StargatePart.java"))}
    labels = set()
    for block in blocks:
        state = palette[int(block["state"])]
        if state["Name"] != ring_id:
            continue
        ring = state["Properties"]
        label = str(ring["stargate_part"])
        width, height = parts[label]
        expected = [int(base["pos"][i]) + across[i]*width + up[i]*height for i in range(3)]
        if (ring["orientation"] != orientation or ring["facing"] != facing or label in labels
                or ring["waterlogged"] != "false" or list(map(int,block["pos"])) != expected):
            raise ValueError(f"Original ring {label} does not match its Java basis")
        labels.add(label)
    if len(labels) != 23:
        raise ValueError(f"Expected 23 original ring segments, got {len(labels)}")
    return {"orientation":orientation, "facing":facing, "width_axis":across,
            "height_axis":up, "forward_axis":front, "ring_cells":len(labels)}


def native_frames(java):
    import json
    from stage_mesh import expression
    root = java / "common/blockstates"
    settings = source(root/"Orientation.java")
    pitch = next(methods(settings,"getOrientationFromXRot","Orientation"))
    up, down = map(float,re.search(r"rotation > ([\d.]+)F.*?return UPWARD;.*?rotation < (-?[\d.]+)F.*?return DOWNWARD;",pitch,re.S).groups())
    entity = source(java/"common/block_entities/stargate/AbstractStargateEntity.java")
    center = int(re.search(r"centerPosition = mainBlockPos\.relative\(centerDirection, (\d+)\)",entity)[1])
    values = {}
    for name, expr in re.findall(r"static final float (STANDARD_THICKNESS|(?:VERTICAL|HORIZONTAL)_CENTER_STANDARD_HEIGHT) = ([^;]+);",entity):
        values[name]=expression(expr,values)
    poses = axes(root)
    stargate = source(java/"api/stargate/Stargate.java")
    transform = re.search(r"return mirror \? CoordinateHelper\.Relative\.toOrthogonalBasis\(vector, ([^;]+?)\) :",stargate)
    if not transform:
        raise ValueError("Unknown Java destination wormhole basis")
    terms = [s.strip() for s in transform[1].split(",")]
    signs = []
    for name in ("Right","Up","Forward"):
        if f"get{name}()" in terms:
            signs.append(1.0)
        elif f"CoordinateHelper.Relative.mirrorVector(get{name}())" in terms:
            signs.append(-1.0)
        else:
            raise ValueError("Unsupported Java destination basis projection")
    result = ["pub(super) const FRAMES: &[(&str, &str, [[i32; 3]; 3])] = &["]
    for (facing, orientation), axes3 in poses.items():
        result.append(f"    ({json.dumps(facing)}, {json.dumps(orientation)}, {json.dumps(axes3)}),")
    result += ["];",
               f"pub(super) const PITCH_LIMITS: [f32; 2] = [{down}, {up}];",
               f"pub(super) const CENTER_CELL:i32 = {center};",
               f"pub(super) const CENTER_OFFSET:[f64;2] = [{values['VERTICAL_CENTER_STANDARD_HEIGHT']},{values['HORIZONTAL_CENTER_STANDARD_HEIGHT']}];"]
    result.append(f"pub(super) const DESTINATION_SIGN:[f64;3] = {signs};")
    return "\n".join(result)+"\n"
