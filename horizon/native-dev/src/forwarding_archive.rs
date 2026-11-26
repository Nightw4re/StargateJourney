//! Extra receiving endpoints in an active-connection archive. Pair rows stay unchanged.
#[derive(Debug, PartialEq, Eq)]
pub(super) struct Row<'a> {
    pub(super) sender: &'a str,
    pub(super) started_at: i64,
    pub(super) index: usize,
    pub(super) dimension: &'a str,
    pub(super) pos: &'a str,
    pub(super) address: &'a str,
    pub(super) pending: bool,
}

impl<'a> Row<'a> {
    pub(super) fn parse(line: &'a str) -> Option<Self> {
        let mut fields = line.split('\t');
        if fields.next()? != "receiver" {
            return None;
        }
        let row = Self {
            sender: fields.next()?,
            started_at: fields.next()?.parse().ok()?,
            index: fields.next()?.parse().ok()?,
            dimension: fields.next()?,
            pos: fields.next()?,
            address: fields.next()?,
            pending: fields.next()?.parse().ok()?,
        };
        (row.index >= 2 && row.started_at >= 0 && fields.next().is_none()).then_some(row)
    }

    pub(super) fn encode(&self) -> String {
        format!(
            "receiver\t{}\t{}\t{}\t{}\t{}\t{}\t{}",
            self.sender, self.started_at, self.index, self.dimension, self.pos, self.address, self.pending,
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn extra_receiver_preserves_order_and_activation_state() {
        for (index, pending) in [(2, true), (3, false), (12, true)] {
            let original = Row {
                sender: "1-2-3-4-5-6-7-8-0",
                started_at: 350,
                index,
                dimension: "sgjourney:abydos",
                pos: "-1,62,0",
                address: "8-7-6-5-4-3-2-1-0",
                pending,
            };
            assert_eq!(Row::parse(&original.encode()), Some(original));
        }
    }

    #[test]
    fn primary_and_sender_must_be_in_pair_rows() {
        for index in [0, 1] {
            assert_eq!(Row::parse(&format!("receiver\tsource\t10\t{index}\tdim\t0,1,2\ttarget\ttrue")), None);
        }
    }

    #[test]
    fn rejects_malformed_or_ambiguous_rows() {
        for line in [
            "receiver\tsource\t10\t2\tdim\t0,1,2\ttarget",
            "receiver\tsource\t10\t2\tdim\t0,1,2\ttarget\t0",
            "receiver\tsource\t-1\t2\tdim\t0,1,2\ttarget\ttrue",
            "receiver\tsource\t10\t2\tdim\t0,1,2\ttarget\tfalse\textra",
            "done\tsource\t10\t2\tdim\t0,1,2\ttarget\tfalse",
        ] {
            assert_eq!(Row::parse(line), None);
        }
    }
}
