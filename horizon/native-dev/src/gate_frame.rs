use super::{Pos, property};

mod generated {
    include!("gate_frames_generated.rs");
}
use generated::{CENTER_CELL, CENTER_OFFSET, DESTINATION_SIGN, FRAMES, PITCH_LIMITS};

#[derive(Clone, Copy, Eq, Ord, PartialEq, PartialOrd)]
pub(crate) struct Facing(usize);

impl Facing {
    fn lookup(facing: &str, orientation: &str) -> Option<Self> {
        FRAMES.iter().position(|f| f.0 == facing && f.1 == orientation).map(Self)
    }

    pub(crate) fn from_state(state: &str) -> Option<Self> {
        Self::lookup(property(state, "facing")?, property(state, "orientation").unwrap_or("regular"))
    }

    pub(crate) fn placement(yaw: f32, pitch: f32) -> Self {
        let index = ((yaw / 90. + 0.5).floor() as i32).rem_euclid(4) as usize;
        let orientation = if pitch > PITCH_LIMITS[1] { "upward" }
            else if pitch < PITCH_LIMITS[0] { "downward" } else { "regular" };
        Self::lookup(["north","east","south","west"][index], orientation).expect("generated Java placement frame")
    }

    pub(crate) fn name(self) -> &'static str { FRAMES[self.0].0 }
    pub(crate) fn orientation(self) -> &'static str { FRAMES[self.0].1 }
    fn axes(self) -> [[i32;3];3] { FRAMES[self.0].2 }
    pub(crate) fn at(self, base: Pos, width: i32, height: i32) -> Pos {
        let [across, up, _] = self.axes();
        std::array::from_fn(|i| base[i] + across[i]*width + up[i]*height)
    }
    pub(crate) fn center(self, base: Pos) -> [f64;3] {
        self.center_with(base, CENTER_OFFSET)
    }

    pub(super) fn center_with(self, base: Pos, offsets: [f64;2]) -> [f64;3] {
        let [x,y,z] = self.at(base, 0, CENTER_CELL).map(f64::from);
        [x+0.5, y+offsets[usize::from(self.orientation() != "regular")], z+0.5]
    }
    pub(crate) fn forward(self) -> [f64;3] { self.axes()[2].map(f64::from) }
    pub(crate) fn up(self) -> [f64;3] { self.axes()[1].map(f64::from) }
    pub(crate) fn across(self) -> [f64;3] { self.axes()[0].map(f64::from) }

    pub(crate) fn map_vector(self, target: Self, vector: [f64;3]) -> [f64;3] {
        let projection = |axis:[f64;3]| (0..3).map(|i| vector[i]*axis[i]).sum::<f64>();
        let side = DESTINATION_SIGN[0]*projection(self.across());
        let up = DESTINATION_SIGN[1]*projection(self.up());
        let front = DESTINATION_SIGN[2]*projection(self.forward());
        std::array::from_fn(|i| side*target.across()[i] + up*target.up()[i] + front*target.forward()[i])
    }

    pub(super) fn model_rotation(self) -> f32 {
        match self.name() { "north" => 180., "east" => 90., "west" => -90., _ => 0. }
    }
    pub(super) fn tilt(self) -> f32 {
        match self.orientation() { "upward" => -90., "downward" => 90., _ => 0. }
    }
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pitch_thresholds_and_base_recovery_cover_all_twelve_poses() {
        for f in 0..4 {
            for (pitch, expected) in [(66., "upward"),(65., "regular"),(-65., "regular"),(-66., "downward")] {
                let pose = Facing::placement(f as f32 * 90., pitch);
                assert_eq!(pose.orientation(), expected);
                for width in -3..=3 {
                    for height in 0..=6 {
                        let base = [19,73,-5];
                        assert_eq!(pose.at(pose.at(base,width,height),-width,-height), base);
                    }
                }
            }
        }
    }

    #[test]
    fn all_pose_pairs_map_inward_to_outward_and_roundtrip() {
        for a in 0..FRAMES.len() {
            for b in 0..FRAMES.len() {
                let (start, end) = (Facing(a),Facing(b));
                assert_eq!(start.map_vector(end,start.forward().map(|x|-x)),end.forward());
                let motion = [0.25,-0.5,1.0];
                assert_eq!(end.map_vector(start,start.map_vector(end,motion)),motion);
                assert_eq!(start.map_vector(end,start.up()),end.up());
            }
        }
        let north_up = Facing::lookup("north","upward").unwrap();
        assert_eq!(north_up.center([2,64,8]),[2.5,64.+9./32.,11.5]);
    }
}
