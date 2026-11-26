//! Scalar values mapped to the original common configuration registrations.
use std::collections::HashMap;
use mod_api::{ConfigFileError, ConfigPath, Host};

pub(crate) struct OptionSpec {
    pub(crate) key: &'static str,
    pub(crate) boolean: bool,
    pub(crate) default: i64,
    pub(crate) min: i64,
    pub(crate) max: i64,
}

#[derive(Clone,Default)]
pub(crate) struct Values(HashMap<&'static str,i64>);
impl Values {
    pub(crate) fn decode(options:&[OptionSpec], text:&str)->Option<Self> {
        let mut values=HashMap::new();
        for line in text.lines() {
            let (key,literal)=line.split_once('\t')?;
            let spec=options.iter().find(|spec|spec.key==key)?;
            let value=if spec.boolean {i64::from(literal.parse::<bool>().ok()?)} else {literal.parse().ok()?};
            if !(spec.min..=spec.max).contains(&value) || values.insert(spec.key,value).is_some() {
                return None;
            }
        }
        Some(Self(values))
    }
    pub(crate) fn load(host:&dyn Host, path:&str, options:&[OptionSpec])->Self {
        let path=ConfigPath::new(path).expect("mod-owned config path");
        let parsed=match host.config_files().read(&path) {
            Ok(bytes)=>std::str::from_utf8(&bytes).ok().and_then(|text|Self::decode(options,text)),
            Err(ConfigFileError::NotFound)=>return Self::default(),
            Err(_)=>None,
        };
        parsed.unwrap_or_else(|| {
            eprintln!("Stargate Journey could not read its Common settings at {path:?}; using Java defaults.");
            Self::default()
        })
    }
    pub(crate) fn get(&self,spec:&OptionSpec)->Option<i64> {
        self.0.get(spec.key).copied()
    }
    pub(crate) fn value(&self, spec:&OptionSpec)->i64 {
        self.get(spec).unwrap_or(spec.default)
    }
    pub(crate) fn encode(&self,options:&[OptionSpec])->String {
        let mut rows=String::new();
        for spec in options {
            let value=self.value(spec);
            let literal=if spec.boolean {(value!=0).to_string()} else {value.to_string()};
            rows.push_str(spec.key);
            rows.push('\t');
            rows.push_str(&literal);
            rows.push('\n');
        }
        rows
    }
}
