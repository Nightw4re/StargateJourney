/// Horizon journals gate NBT, while regular block-state writes need to be
/// compensated explicitly if a later receiver refuses activation.
pub(super) fn activate(
    connected_before: &[bool],
    mut set: impl FnMut(usize, bool) -> bool,
) -> Result<(), Vec<usize>> {
    for (index, connected) in connected_before.iter().copied().enumerate() {
        if connected || set(index, true) {
            continue;
        }
        let failed = (0..=index).rev()
            .filter(|&previous| !connected_before[previous] && !set(previous, false))
            .collect();
        return Err(failed);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn failure_after_three_gates_restores_their_original_states() {
        let original = [false, true, false, false];
        let mut states = original;
        assert_eq!(activate(&original, |index, connected| {
            states[index] = connected;
            !(index == 3 && connected)
        }), Err(Vec::new()));
        assert_eq!(states, original);
    }

    #[test]
    fn a_refused_compensation_reports_the_exact_endpoint() {
        let mut state = [false, false, false];
        assert_eq!(activate(&[false; 3], |index, connected| {
            if (index == 2 && connected) || (index == 0 && !connected) {
                return false;
            }
            state[index] = connected;
            true
        }), Err(vec![0]));
        assert_eq!(state, [true, false, false]);
    }
}
