//! Decode original client Symbol definitions into packed RGB and light flags.
use super::{ACTIVE,CHANNELS,COLOR_KEY,DEFAULT_GLOW,DEFINITIONS,GLYPHS,GLOW_KEY,STYLE_FALLBACKS,STYLE_LAYOUTS,Value};
use std::{collections::BTreeMap,sync::Arc};

pub(crate) type Style=(u32,bool,bool);
pub(crate) fn current(server:&str)->Option<Arc<[Style]>>{
    ACTIVE.read().unwrap_or_else(|e|e.into_inner()).get(server)?.styles.clone()
}

fn channels(color:&Value,names:[&str;4],float:bool)->Option<[u8;4]> {
    let mut bytes=[255u8;4];
    for (index,key) in names.into_iter().enumerate(){
        let Some(channel)=color.get(key) else {if index==3 {break} else{return None}};
        bytes[index]=if float{
            let f=channel.as_f64()?;
            if !(0.0..=1.0).contains(&f) || index==3 && f!=0. && f!=1. {return None}
            ((f as f32)*255.) as u8
        }else{
            u8::try_from(channel.as_i64()?).ok()?
        }
    }
    Some(bytes)
}
fn decode(value:&Value)->Result<Style,&'static str> {
    let color=value.get(COLOR_KEY).ok_or("missing symbol color")?;
    let [r,g,b,a]=channels(color,CHANNELS[0],false).or_else(||channels(color,CHANNELS[1],true))
        .ok_or("invalid symbol color or unsupported vertex alpha")?;
    if a!=0 && a!=255{return Err("the native block-entity quad has RGB tint only")}
    let glow=match value.get(GLOW_KEY){Some(v)=>v.as_bool().ok_or("invalid symbol glow")?,None=>DEFAULT_GLOW};
    Ok((u32::from_be_bytes([0,r,g,b]),glow,a!=0))
}
fn extract(profile:&mut Value,order:&[&str])->Result<Vec<Style>,&'static str>{
    let fields=profile.get_mut(GLYPHS).and_then(Value::as_object_mut).ok_or("missing glyph object")?;
    let mut named=BTreeMap::new();
    for &key in order.iter().chain(STYLE_FALLBACKS.iter().flat_map(|(a,b)|[a,b])){
        if let Some(v)=fields.remove(key){named.insert(key,decode(&v)?);}
    }
    for &(key,predecessor) in STYLE_FALLBACKS{
        if !named.contains_key(key) {
            let style=*named.get(predecessor).ok_or("missing required base glyph style")?;
            named.insert(key,style);
        }
    }
    order.iter().map(|key|named.get(key).copied().ok_or("missing glyph style")).collect()
}
pub(super) fn change(server:&str,expected:&mut Value,winning:&mut Value)->Result<Option<Arc<[Style]>>,&'static str>{
    let family=DEFINITIONS.iter().find(|row|row.0==server).and_then(|row|row.1.split_once(':'))
        .and_then(|(_,path)|path.split_once('/')).map(|(family,_)|family).ok_or("unregistered variant")?;
    let order=STYLE_LAYOUTS.iter().find(|(id,_)|*id==family).ok_or("missing generated glyph layout")?.1;
    change_for(order,expected,winning)
}
pub(super) fn change_for(order:&[&str],expected:&mut Value,winning:&mut Value)->Result<Option<Arc<[Style]>>,&'static str>{
    let old=extract(expected,order)?;
    let new=extract(winning,order)?;
    Ok((old!=new).then(||Arc::from(new)))
}

#[cfg(test)]
mod tests{
    use super::*;
    use mod_api::serde_json::{self,json};
    #[test]fn codec_respects_integer_float_precedence_glow_default_and_alpha_boundary(){
        assert_eq!(decode(&json!({"color":{"r":1,"g":2,"b":3,"red":1.,"green":1.,"blue":1.}})),Ok((0x010203,false,true)));
        assert_eq!(decode(&json!({"color":{"red":1.,"green":0.5,"blue":0.,"alpha":0.},"glow":true})),Ok((0xff7f00,true,false)));
        assert!(decode(&json!({"color":{"r":3,"g":2,"b":1,"a":240}})).is_err());
    }
    #[test]fn incoming_and_encoded_glyphs_inherit_the_source_idle_style_in_all_families(){
        for &(server,_,text) in DEFINITIONS{
            let mut value:Value=serde_json::from_str(text).unwrap();
            let symbols=value[GLYPHS].as_object_mut().unwrap();
            for &(key,_) in STYLE_FALLBACKS{symbols.remove(key);}
            symbols.insert("idle_symbols".to_owned(),json!({"color":{"r":51,"g":76,"b":255},"glow":true}));
            let result=super::super::difference(server,text,&serde_json::to_vec(&value).unwrap()).unwrap().unwrap();
            let styles=result.styles.unwrap();assert!(styles.len()>=7);
            assert!(styles.iter().all(|s|*s==(0x334cff,true,true)));
            assert_eq!(result.surface,None);assert_eq!(result.bindings,None);
        }
    }
}
