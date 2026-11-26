"""Lower the generator's Java FrontAndTop access checks and output traversal separately."""
import json
import re

from stage_machine_harvest import method


HORIZONTAL = ("north", "east", "south", "west")
OPPOSITE = {"up": "down", "down": "up", **{face: HORIZONTAL[(i+2) % 4] for i, face in enumerate(HORIZONTAL)}}


def rotated(face, operation):
    if operation == "getOpposite":
        return OPPOSITE[face]
    if not operation:
        return face
    if face not in HORIZONTAL:
        raise ValueError(f"Java {operation} cannot rotate the vertical generator direction {face}")
    step = {"getClockWise": 1, "getCounterClockWise": -1}[operation]
    return HORIZONTAL[(HORIZONTAL.index(face) + step) % len(HORIZONTAL)]


def table(entity, states):
    direction = method(entity, "getDirection")
    choice = re.search(r"if\(orientation\.(top|front)\(\)==Direction\.(\w+)\)"
                       r"returnorientation\.(top|front)\(\);elsereturnorientation\.(top|front)\(\);", direction)
    bottom = re.search(r"returnorientation\.(top|front)\(\)(?:\.(getOpposite)\(\))?;", method(entity, "getBottomDirection"))
    permitted = re.fullmatch(r"Directiondirection=getDirection\(\);Directionbottom=getBottomDirection\(\);"
                             r"if\(direction!=null&&bottom!=null\)return(.+);returnfalse;",
                             method(entity, "isCorrectEnergySide"))
    sequence = re.search(r"if\(direction!=null\)\{((?:generator\.outputEnergy\([^;]+;)+)\}", method(entity, "tick"))
    if not (choice and bottom and permitted and sequence):
        raise ValueError("Review changed Java generator energy direction or output traversal")
    sides = [re.fullmatch(r"side==(bottom|direction)(?:\.(getOpposite|getClockWise|getCounterClockWise)\(\))?", part)
             for part in permitted[1].split("||")]
    outgoing = [re.fullmatch(r"(bottom|direction)(?:\.(getOpposite|getClockWise|getCounterClockWise)\(\))?", arg)
                for arg in re.findall(r"generator\.outputEnergy\((.*?)\);", sequence[1].replace("generator.getBottomDirection()", "bottom"))]
    if not all(sides + outgoing) or not outgoing:
        raise ValueError("Review generator FE face expressions")
    rows = {}
    for state in sorted(states):
        front, top = state.lower().split("_")
        orientation = {"front": front, "top": top}
        direction = orientation[choice[3]] if orientation[choice[1]] == choice[2].lower() else orientation[choice[4]]
        faces = {"direction": direction, "bottom": rotated(orientation[bottom[1]], bottom[2])}
        def resolve(terms):
            return [rotated(faces[token[1]], token[2]) for token in terms]
        rows[state.lower()] = (resolve(outgoing), resolve(sides))
    operation_names = {"getOpposite": "opposite", "getClockWise": "clockwise", "getCounterClockWise": "counterclockwise"}
    order = [operation_names[token[2]] if token[2] else token[1] for token in outgoing]
    return rows, order


def rust(rows):
    lines = ["const GENERATOR_PORTS: &[(&str, &[Direction], &[Direction])] = &["]
    for state, (send, expose) in rows.items():
        def directions(entries):
            return ", ".join("Direction::" + face.title() for face in entries)
        lines.append(f"    ({json.dumps(state)}, &[{directions(send)}], &[{directions(expose)}]),")
    return "\n".join(lines + ["];"])
