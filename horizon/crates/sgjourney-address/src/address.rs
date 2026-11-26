//! Platform-independent Stargate Journey address logic.
//!
//! First, intentionally small porting slice: parsing, validation, formatting,
//! chevron classification and dialability. This module is shared with the
//! Horizon development mod and uses only the standard library and generated rules.
//!
//! Behavioural reference:
//! `src/main/java/net/povstalec/sgjourney/common/sgjourney/Address.java`
//! from the Stargate Journey project (CC BY-NC-SA 4.0).
//!
//! Important: the original Java implementation has unusual equality semantics
//! (missing positions read as zero). They are intentionally preserved here,
//! including their difference from lexicographic comparison. Unlike the Java
//! constructor, which logs some validation errors and leaves an empty address,
//! this module returns explicit errors. See `horizon/CODEX_HANDOFF.md`.

use std::cell::RefCell;
use std::cmp::Ordering;
use std::error::Error;
use std::fmt;
use std::hash::{Hash, Hasher};
use std::rc::Rc;
use std::str::FromStr;

use super::address_generation_rules::AddressGenerationRules;
use super::generated::AddressRules;

pub const MIN_DIALED_ADDRESS_LENGTH: usize = AddressRules::MIN_DIALED_ADDRESS_LENGTH as usize;
pub const MAX_ADDRESS_LENGTH: usize = AddressRules::MAX_ADDRESS_LENGTH as usize;
pub const POINT_OF_ORIGIN: u8 = AddressRules::POINT_OF_ORIGIN as u8;
pub const TOTAL_SYMBOLS: u8 = AddressRules::TOTAL_SYMBOLS as u8;
pub const MAX_SYMBOL: u8 = TOTAL_SYMBOLS - 1;
pub const ADDRESS_GENERATION_SYMBOLS: u8 = 36;

/// The type inferred from an address's *effective* chevron count.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AddressKind {
    Invalid,
    SevenChevron,
    EightChevron,
    NineChevron,
}

impl AddressKind {
    fn from_chevrons(length: usize) -> Self {
        match length {
            7 => Self::SevenChevron,
            8 => Self::EightChevron,
            9 => Self::NineChevron,
            _ => Self::Invalid,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum AddressError {
    TooLong { length: usize },
    DuplicateSymbol { symbol: i32 },
    SymbolOutOfRange { symbol: i32 },
    PointOfOriginNotLast,
    InvalidCharacter { character: char },
    InvalidNumber { fragment: String },
}

impl fmt::Display for AddressError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::TooLong { length } => {
                write!(f, "address contains {length} symbols; maximum is {MAX_ADDRESS_LENGTH}")
            }
            Self::DuplicateSymbol { symbol } => write!(f, "duplicate symbol: {symbol}"),
            Self::SymbolOutOfRange { symbol } => {
                write!(f, "symbol {symbol} is outside 0..={MAX_SYMBOL}")
            }
            Self::PointOfOriginNotLast => write!(f, "point of origin (0) must be last"),
            Self::InvalidCharacter { character } => {
                write!(f, "invalid character in address: {character:?}")
            }
            Self::InvalidNumber { fragment } => {
                write!(f, "invalid numeric address component: {fragment:?}")
            }
        }
    }
}

impl Error for AddressError {}

/// A validated address, consisting of 0 to 9 symbols numbered 0 to 47.
///
/// Symbol 0 is the point of origin and can only appear at the end. An empty
/// address is valid but cannot be dialed.
#[derive(Debug, Clone)]
pub struct Address {
    symbols: Vec<u8>,
}

impl Address {
    /// Draw distinct symbols from Java's seeded address sampler.
    pub fn random(prefix: i32, size: usize, symbol_limit: u8, seed: i64) -> Option<Self> {
        if size > MAX_ADDRESS_LENGTH
            || symbol_limit > TOTAL_SYMBOLS
            || (size != 0 && size >= usize::from(symbol_limit))
        {
            return None;
        }
        let generated =
            AddressGenerationRules::generate(prefix, size as i32, i32::from(symbol_limit), seed)
                .ok()?;
        Self::from_symbols(&generated.borrow()).ok()
    }

    /// Construct from integer symbols. Errors are explicit, unlike the
    /// upstream Java constructor's log-and-fallback behaviour.
    pub fn from_symbols(symbols: &[i32]) -> Result<Self, AddressError> {
        if symbols.len() > MAX_ADDRESS_LENGTH {
            return Err(AddressError::TooLong {
                length: symbols.len(),
            });
        }

        // Upstream validates duplicates before checking bounds or the origin.
        for (index, &value) in symbols.iter().enumerate() {
            if symbols[..index].contains(&value) {
                return Err(AddressError::DuplicateSymbol { symbol: value });
            }
        }

        for (index, &value) in symbols.iter().enumerate() {
            if !AddressRules::is_symbol_in_range(value) {
                return Err(AddressError::SymbolOutOfRange { symbol: value });
            }
            if value == i32::from(POINT_OF_ORIGIN) && index + 1 != symbols.len() {
                return Err(AddressError::PointOfOriginNotLast);
            }
        }

        Ok(Self {
            // Conversion is safe after the range check above.
            symbols: symbols.iter().map(|&symbol| symbol as u8).collect(),
        })
    }

    /// Parse both the canonical `-1-2-0-` and compact `1-2-0` forms.
    ///
    /// Like the Java string parser, consecutive '-' separators are ignored.
    /// Unlike Java's fallback-to-empty behaviour, malformed input is rejected.
    /// This parser accepts ASCII digits only; Java also accepts some Unicode
    /// digits, which are out of scope for the first portable slice.
    pub fn parse(value: &str) -> Result<Self, AddressError> {
        if let Some(character) = value.chars().find(|c| *c != '-' && !c.is_ascii_digit()) {
            return Err(AddressError::InvalidCharacter { character });
        }

        let symbols: Result<Vec<i32>, AddressError> = value
            .split('-')
            .filter(|part| !part.is_empty())
            .map(|part| {
                part.parse::<i32>().map_err(|_| AddressError::InvalidNumber {
                    fragment: part.to_owned(),
                })
            })
            .collect();

        Self::from_symbols(&symbols?)
    }

    pub fn symbols(&self) -> &[u8] {
        &self.symbols
    }

    pub fn is_empty(&self) -> bool {
        self.symbols.is_empty()
    }

    /// Match the Java `symbolAt` behaviour: missing symbols read as 0.
    pub fn symbol_at(&self, index: usize) -> u8 {
        self.symbols.get(index).copied().unwrap_or(0)
    }

    pub fn has_point_of_origin(&self) -> bool {
        let last_symbol = i32::from(self.symbols.last().copied().unwrap_or(POINT_OF_ORIGIN));
        AddressRules::has_point_of_origin(self.symbols.len() as i32, last_symbol)
    }

    pub fn regular_symbol_count(&self) -> usize {
        AddressRules::regular_symbol_count(self.symbols.len() as i32, self.has_point_of_origin())
            as usize
    }

    /// Mirrors Java's `getType`, which counts an implicit point of origin
    /// unless there are already 9 symbols or the origin is explicit.
    pub fn kind(&self) -> AddressKind {
        let effective = AddressRules::effective_chevron_count(
            self.symbols.len() as i32,
            self.has_point_of_origin(),
        );
        AddressKind::from_chevrons(effective as usize)
    }

    /// Mirrors Java's `canBeDialed`: at least 7 symbols if the final one is
    /// the point of origin, or exactly 9 symbols otherwise.
    pub fn can_be_dialed(&self) -> bool {
        let length = self.symbols.len() as i32;
        let has_origin = self.has_point_of_origin();
        AddressRules::can_be_dialed(
            length,
            has_origin,
            has_origin && AddressRules::has_min_valid_length(length),
        )
    }

    pub fn has_point_of_origin_or_max_length(&self) -> bool {
        AddressRules::has_point_of_origin_or_max_length(
            self.symbols.len() as i32,
            self.has_point_of_origin(),
        )
    }

    pub fn can_grow(&self) -> bool {
        AddressRules::can_grow(self.symbols.len() as i32, self.has_point_of_origin())
    }

    /// Match `Address.Immutable.extendWithPointOfOrigin`.
    pub fn with_point_of_origin(&self) -> Self {
        if !AddressRules::should_append_point_of_origin(
            self.symbols.len() as i32,
            self.has_point_of_origin(),
        ) {
            return self.clone();
        }
        let mut copy = self.clone();
        copy.symbols.push(POINT_OF_ORIGIN);
        copy
    }

    /// Java's `compareTo` compares the actual arrays lexicographically.
    /// Deliberately NOT an `Ord` implementation: Java's equality treats
    /// trailing zero padding differently from its comparison.
    pub fn compare_symbol_arrays(&self, other: &Self) -> Ordering {
        self.symbols.cmp(&other.symbols)
    }
}

impl fmt::Display for Address {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("-")?;
        for &symbol in &self.symbols {
            write!(f, "{symbol}-")?;
        }
        Ok(())
    }
}

impl FromStr for Address {
    type Err = AddressError;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        Self::parse(s)
    }
}

// Upstream Address.equals() compares symbolAt() up to the greater length;
// symbolAt() yields zero for missing positions. Preserve that unusual rule.
impl PartialEq for Address {
    fn eq(&self, other: &Self) -> bool {
        let as_java_array = |address: &Self| {
            Rc::new(RefCell::new(
                address.symbols.iter().copied().map(i32::from).collect(),
            ))
        };
        AddressRules::addresses_match(&as_java_array(self), &as_java_array(other))
            .expect("address comparison indexes only within each array")
    }
}
impl Eq for Address {}

// Hash normalized positions, not the Vec's raw bytes, to agree with Eq.
impl Hash for Address {
    fn hash<H: Hasher>(&self, state: &mut H) {
        for index in 0..MAX_ADDRESS_LENGTH {
            self.symbol_at(index).hash(state);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::hash_map::DefaultHasher;

    fn address(symbols: &[i32]) -> Address {
        Address::from_symbols(symbols).expect("valid sample address")
    }

    #[test]
    fn seeded_addresses_match_the_java_random_sampler() {
        // Expected vectors from Address.randomAddressArray before extracting its rules.
        for (prefix, limit, seed, symbols) in [
            (0, 36, 0, &[6, 24, 5, 3, 26, 29, 17, 2][..]),
            (1, 36, -1, &[1, 28, 24, 11, 7, 34, 13][..]),
            (0, 9, 0, &[1, 5, 8, 4, 2, 6][..]),
        ] {
            let generated = Address::random(prefix, symbols.len(), limit, seed).unwrap();
            assert_eq!(generated.symbols(), symbols);
        }
        assert!(Address::random(0, 9, 9, 0).is_none());
    }

    #[test]
    fn transporter_ids_match_the_original_java_random_sampler() {
        // Java 21 Random(seed).nextInt(1, 9), called independently for each glyph.
        for (seed, expected) in [
            (0, [1, 1, 3, 7, 7, 3, 8]),
            (42, [6, 8, 2, 1, 5, 4, 4]),
            (-1, [4, 4, 8, 7, 2, 5, 3]),
        ] {
            let actual = AddressGenerationRules::sample(0, 7, 9, seed, false).unwrap();
            assert_eq!(actual.borrow().as_slice(), expected);
        }
    }

    #[test]
    fn empty_address_is_valid_but_not_dialable() {
        let empty = address(&[]);
        assert!(empty.is_empty());
        assert!(!empty.has_point_of_origin());
        assert!(!empty.can_be_dialed());
        assert_eq!(empty.to_string(), "-");
    }

    #[test]
    fn accepts_symbol_limits_and_origin_at_end() {
        assert_eq!(address(&[47, 1, 0]).symbols(), &[47, 1, 0]);
        assert_eq!(address(&[0]).symbols(), &[0]);
    }

    #[test]
    fn rejects_out_of_range_symbols() {
        assert_eq!(
            Address::from_symbols(&[-1]).unwrap_err(),
            AddressError::SymbolOutOfRange { symbol: -1 }
        );
        assert_eq!(
            Address::from_symbols(&[48]).unwrap_err(),
            AddressError::SymbolOutOfRange { symbol: 48 }
        );
    }

    #[test]
    fn rejects_duplicates_even_without_point_of_origin() {
        assert_eq!(
            Address::from_symbols(&[1, 3, 1]).unwrap_err(),
            AddressError::DuplicateSymbol { symbol: 1 }
        );
    }

    #[test]
    fn rejects_origin_before_last() {
        assert_eq!(
            Address::from_symbols(&[1, 0, 2]).unwrap_err(),
            AddressError::PointOfOriginNotLast
        );
    }

    #[test]
    fn rejects_more_than_nine_symbols() {
        assert_eq!(
            Address::from_symbols(&[1, 2, 3, 4, 5, 6, 7, 8, 9, 10]).unwrap_err(),
            AddressError::TooLong { length: 10 }
        );
    }

    #[test]
    fn canonical_format_matches_java() {
        let value = address(&[1, 47, 0]);
        assert_eq!(value.to_string(), "-1-47-0-");
        assert_eq!(Address::parse("-1-47-0-").unwrap(), value);
        assert_eq!(Address::parse("1-47-0").unwrap(), value);
    }

    #[test]
    fn extra_separators_are_ignored() {
        assert_eq!(Address::parse("--1---2-0--").unwrap(), address(&[1, 2, 0]));
        assert_eq!(Address::parse("").unwrap(), address(&[]));
        assert_eq!(Address::parse("-").unwrap(), address(&[]));
    }

    #[test]
    fn malformed_input_produces_an_error() {
        assert_eq!(
            Address::parse("1-X").unwrap_err(),
            AddressError::InvalidCharacter { character: 'X' }
        );
        assert!(matches!(
            Address::parse("999999999999999999999999"),
            Err(AddressError::InvalidNumber { .. })
        ));
    }

    #[test]
    fn regular_symbols_exclude_origin() {
        assert_eq!(address(&[1, 2, 0]).regular_symbol_count(), 2);
        assert_eq!(address(&[1, 2]).regular_symbol_count(), 2);
    }

    #[test]
    fn seven_symbols_with_origin_are_dialable() {
        assert!(address(&[1, 2, 3, 4, 5, 6, 0]).can_be_dialed());
        assert!(!address(&[1, 2, 3, 4, 5, 0]).can_be_dialed());
    }

    #[test]
    fn nine_symbols_without_origin_are_dialable() {
        assert!(address(&[1, 2, 3, 4, 5, 6, 7, 8, 9]).can_be_dialed());
        assert!(!address(&[1, 2, 3, 4, 5, 6, 7, 8]).can_be_dialed());
    }

    #[test]
    fn address_types_match_effective_chevron_counts() {
        assert_eq!(address(&[1, 2, 3, 4, 5, 6, 0]).kind(), AddressKind::SevenChevron);
        assert_eq!(address(&[1, 2, 3, 4, 5, 6]).kind(), AddressKind::SevenChevron);
        assert_eq!(address(&[1, 2, 3, 4, 5, 6, 7, 0]).kind(), AddressKind::EightChevron);
        assert_eq!(address(&[1, 2, 3, 4, 5, 6, 7, 8, 0]).kind(), AddressKind::NineChevron);
        assert_eq!(address(&[1, 2, 3, 4, 5, 0]).kind(), AddressKind::Invalid);
    }

    #[test]
    fn extend_with_point_of_origin_only_when_possible() {
        assert_eq!(
            address(&[1, 2, 3]).with_point_of_origin().symbols(),
            &[1, 2, 3, 0]
        );
        assert!(address(&[]).with_point_of_origin().symbols().is_empty());
        assert_eq!(address(&[1, 0]).with_point_of_origin().symbols(), &[1, 0]);
        assert_eq!(
            address(&[1, 2, 3, 4, 5, 6, 7, 8, 9])
                .with_point_of_origin()
                .symbols(),
            &[1, 2, 3, 4, 5, 6, 7, 8, 9]
        );
    }

    #[test]
    fn missing_symbols_read_as_zero() {
        assert_eq!(address(&[1, 2]).symbol_at(5), 0);
    }

    #[test]
    fn java_style_equality_is_zero_padded() {
        let empty = address(&[]);
        let origin = address(&[0]);
        assert_eq!(empty, origin);
        assert_ne!(empty.symbols(), origin.symbols());
        assert_eq!(empty.compare_symbol_arrays(&origin), Ordering::Less);
    }

    #[test]
    fn hash_is_consistent_with_padded_equality() {
        fn hash_of(value: &Address) -> u64 {
            let mut hasher = DefaultHasher::new();
            value.hash(&mut hasher);
            hasher.finish()
        }
        assert_eq!(hash_of(&address(&[])), hash_of(&address(&[0])));
    }

    #[test]
    fn completeness_predicate_matches_java() {
        assert!(address(&[1, 0]).has_point_of_origin_or_max_length());
        assert!(address(&[1, 2, 3, 4, 5, 6, 7, 8, 9]).has_point_of_origin_or_max_length());
        assert!(!address(&[1, 2, 3]).has_point_of_origin_or_max_length());
    }
}
