//! Platform-independent Stargate Journey address library.

#[allow(warnings)]
mod generated {
    include!(concat!(env!("OUT_DIR"), "/address_rules.rs"));
}

#[allow(warnings)]
mod address_generation_rules {
    include!(concat!(env!("OUT_DIR"), "/address_generation_rules.rs"));
}

mod address;
pub use address::*;
