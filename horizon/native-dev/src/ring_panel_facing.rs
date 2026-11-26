type Pos = [i32; 3];
const FACES: [&str;4] = ["north", "south", "west", "east"];
const STEPS: [Pos;4] = [[0,0,-1],[0,0,1],[-1,0,0],[1,0,0]];

fn offset(p:Pos, d:Pos) -> Option<Pos> {
    Some([p[0].checked_add(d[0])?,p[1].checked_add(d[1])?,p[2].checked_add(d[2])?])
}

// Direction.orderedByNearest uses Minecraft's 65536-entry Mth.sin table.
// Filtering vertical directions leaves this ordering independent of pitch.
fn facing_order(yaw:f32, clicked:Pos, replace_clicked:bool) -> [usize;4] {
    let radians = -yaw * (std::f32::consts::PI / 180.0);
    let index = radians * 10430.378_f32;
    let sin = |offset:f32| {
        let i = ((index+offset) as i32 & 65535) as f64;
        (i*std::f64::consts::TAU/65536.0).sin() as f32
    };
    let (x,z) = (sin(0.0), sin(16384.0));
    // These are the outward-facing opposites of Java's look directions.
    let eastward = if x > 0.0 {2} else {3};
    let southward = if z > 0.0 {0} else {1};
    let (first,second) = if x.abs() > z.abs() {(eastward,southward)} else {(southward,eastward)};
    let mut order = [first,second,second^1,first^1];
    if !replace_clicked {
        if let Some(i) = order.iter().position(|&face| STEPS[face]==clicked) {
            order[..=i].rotate_right(1);
        }
    }
    order
}

fn select(yaw:f32, clicked:Pos, replace_clicked:bool, supported:[bool;4]) -> Option<&'static str> {
    facing_order(yaw,clicked,replace_clicked).into_iter().find(|&i|supported[i]).map(|i| FACES[i])
}

