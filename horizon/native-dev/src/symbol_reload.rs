//! Immutable registry snapshot prepared from the effective server data packs.
use super::{Choice,CLIENT_ORIGIN_FIELD,ORIGIN_DIR,ORIGIN_TABLE_DIR,SYMBOL_TABLE_DIR,SYMBOL_WEIGHT,ORIGIN_WEIGHT,MAX_SYMBOL,weighted_ref};
use mod_api::{AddServerReloadListenersEvent,FileToIdConverter,Identifier,ReloadApply,ReloadResourceError,ServerHost,ServerReloadContext,ServerReloadListener};
use mod_api::serde_json::{self,Value};
use std::{collections::{BTreeMap,BTreeSet},io,sync::{Arc,RwLock}};

#[derive(Clone,Debug,PartialEq)] enum OwnedChoice { Origin(String), Number(Option<String>,i32,i32) }
#[derive(Default)] pub(super) struct Tables{
    origins:BTreeMap<String,Vec<(String,i32)>>,
    symbols:BTreeMap<String,Vec<(OwnedChoice,i32)>>,
}
impl Tables{
    pub(super) fn origin(&self,key:&str,draw:impl FnMut()->f32)->Option<&str>{
        Some(weighted_ref(self.origins.get(key)?,draw)?.as_str())
    }
    pub(super) fn symbol(&self,key:&str,draw:impl FnMut()->f32)->Option<Choice<'_>>{
        Some(match weighted_ref(self.symbols.get(key)?,draw)? {
            OwnedChoice::Origin(s)=>Choice::Origin(s),
            OwnedChoice::Number(s,min,max)=>Choice::Number(s.as_deref(),*min,*max),
        })
    }
}
type Failure=io::Error;
fn invalid(m:&str)->Failure{io::Error::new(io::ErrorKind::InvalidData,m.to_owned())}
fn id(v:&Value)->Result<String,Failure>{
    Identifier::parse(v.as_str().ok_or_else(||invalid("expected resource identifier"))?).map(|id|id.to_string()).map_err(|_|invalid("invalid resource identifier"))
}
fn weight(v:&Value,default:i32)->Result<i32,Failure>{
    match v.get("weight"){None=>Ok(default),Some(w)=>w.as_i64().and_then(|n|i32::try_from(n).ok()).filter(|n|*n>0).ok_or_else(||invalid("invalid positive int weight"))}
}
fn rows<'a>(v:&'a Value,key:&str)->Result<&'a Vec<Value>,Failure>{v.get(key).and_then(Value::as_array).ok_or_else(||invalid(key))}
type OriginRows=Vec<(String,i32)>;
#[derive(Default)]struct Source{
    tables:BTreeMap<String,(OriginRows,Option<String>)>,
    members:Vec<(String,String,i32)>,
    order:Vec<String>,
    symbols:BTreeMap<String,Vec<(OwnedChoice,i32)>>,
}
impl Source{
    fn add(&mut self,directory:&str,key:String,bytes:&[u8])->Result<(),Failure>{
        let v:Value=serde_json::from_slice(bytes)?;
        if directory==ORIGIN_DIR{
            id(&v[CLIENT_ORIGIN_FIELD])?;
            if let Some(m)=v.get("point_of_origin_tables"){
                for row in m.as_array().ok_or_else(||invalid("point_of_origin_tables"))?{
                    if row.get("weight").is_none(){return Err(invalid("point-of-origin membership requires weight"))}
                    self.members.push((id(&row["table"])?,key.clone(),weight(row,ORIGIN_WEIGHT)?));
                }
            }
        }else if directory==ORIGIN_TABLE_DIR{
            let mut out=vec![];
            for row in rows(&v,"points_of_origin")?{out.push((id(&row["point_of_origin"])?,weight(row,ORIGIN_WEIGHT)?));}
            self.order.push(key.clone());
            self.tables.insert(key,(out,v.get("copy_from").map(id).transpose()?));
        }else{
            let mut out=vec![];
            for row in rows(&v,"symbols")?{
                let choice=&row["symbol"];
                let target=if choice.is_string(){OwnedChoice::Origin(id(choice)?)}else{
                    let number=|s:&str|choice[s].as_i64().and_then(|n|i32::try_from(n).ok()).filter(|n|(1..=MAX_SYMBOL).contains(n)).ok_or_else(||invalid(s));
                    let (min,max)=(number("min_symbol")?,number("max_symbol")?);
                    if min>max{return Err(invalid("inverted symbol range"))}
                    OwnedChoice::Number(choice.get("symbols").map(id).transpose()?,min,max)
                };
                out.push((target,weight(row,SYMBOL_WEIGHT)?));
            }
            self.symbols.insert(key,out);
        }
        Ok(())
    }
    fn finish(mut self)->Result<Tables,Failure>{
        for (table,origin,w) in self.members{
            if let Some((list,_))=self.tables.get_mut(&table){list.push((origin,w));}
        }
        // Java visits each root and appends the effective parent list in place during unwinding.
        for root in &self.order{
            let mut visiting=BTreeSet::new();let mut chain=Vec::new();let mut at=root.clone();
            while let Some((_,parent))=self.tables.get(&at){
                if !visiting.insert(at.clone()){return Err(invalid(&format!("recursive point-of-origin table {at}")));}
                chain.push(at.clone());
                let Some(next)=parent else{break};at=next.clone();
            }
            for pair in chain.windows(2).rev(){
                let inherited=self.tables[&pair[1]].0.clone();
                self.tables.get_mut(&pair[0]).unwrap().0.extend(inherited);
            }
        }
        Ok(Tables{origins:self.tables.into_iter().map(|(id,(entries,_))|(id,entries)).collect(),symbols:self.symbols})
    }
}
#[derive(Default)]struct Reload(RwLock<Option<Arc<Tables>>>);
struct Reader(Arc<Reload>);
fn key()->Identifier{Identifier::parse("sgjourney:engraving_tables").expect("valid listener ID")}
impl ServerReloadListener for Reader{
    fn prepare(&self,ctx:&ServerReloadContext)->Result<Box<dyn ReloadApply>,ReloadResourceError>{
        let mut source=Source::default();
        for entry in ctx.list(){
            let text=entry.to_string();
            let Some((namespace,path))=text.split_once(':')else{continue};
            let Some((dir,name))=path.split_once('/')else{continue};
            if ![ORIGIN_DIR,ORIGIN_TABLE_DIR,SYMBOL_TABLE_DIR].contains(&dir){continue}
            let data=ctx.read(entry).ok_or_else(||ReloadResourceError::new(entry.clone(),invalid("resource unavailable")))?;
            source.add(dir,format!("{namespace}:{name}"),data).map_err(|e|ReloadResourceError::new(entry.clone(),e))?;
        }
        let tables=Arc::new(source.finish().map_err(|e|ReloadResourceError::new(key(),e))?);
        let store=self.0.clone();
        Ok(<dyn ReloadApply>::new(move||*store.0.write().unwrap()=Some(tables)))
    }
}
pub(crate) fn register(event:&mut AddServerReloadListenersEvent<'_>){
    let store=Arc::new(Reload::default());
    let converter=FileToIdConverter::json("sgjourney").expect("valid data registry path");
    if let Err(e)=event.listeners.add_retained(key(),converter,Arc::new(Reader(store.clone())),store){eprintln!("Engraving table listener: {e:?}");}
}
pub(super) fn active(h:&dyn ServerHost)->Option<Arc<Tables>>{
    let store=h.reload_resources().retained(&key())?.downcast::<Reload>().ok()?;
    store.0.read().ok()?.clone()
}

#[cfg(test)]
mod tests{
    use super::*;
    fn add(source:&mut Source,dir:&str,key:&str,json:&str){source.add(dir,key.to_owned(),json.as_bytes()).unwrap();}
    #[test]fn explicit_then_membership_then_inheritance_keep_weights_and_default(){
        let mut src=Source::default();
        add(&mut src,ORIGIN_TABLE_DIR,"test:child",r#"{"points_of_origin":[{"point_of_origin":"test:first","weight":3}],"copy_from":"test:parent"}"#);
        add(&mut src,ORIGIN_TABLE_DIR,"test:parent",r#"{"points_of_origin":[{"point_of_origin":"test:inherited","weight":2}]}"#);
        add(&mut src,ORIGIN_DIR,"test:member",r#"{"client_point_of_origin":"test:member","point_of_origin_tables":[{"table":"test:child","weight":1}]}"#);
        let data=src.finish().unwrap();
        assert_eq!(data.origins["test:child"],[("test:first".into(),3),("test:member".into(),ORIGIN_WEIGHT),("test:inherited".into(),2)]);
        let mut draws=[0.,0.8,0.1].into_iter();
        assert_eq!(data.origin("test:child",||draws.next().unwrap()),Some("test:inherited"));
        assert_eq!(draws.next(),None);
        assert_eq!(data.origin("test:missing",||panic!("missing table consumed randomness")),None);
    }
    #[test]fn new_namespaces_can_supply_origin_and_number_choices(){
        let mut src=Source::default();
        add(&mut src,SYMBOL_TABLE_DIR,"extra:table",r#"{"symbols":[{"symbol":"extra:origin"},{"symbol":{"symbols":"extra:signs","min_symbol":3,"max_symbol":5},"weight":2}]}"#);
        let tables=src.finish().unwrap();let mut draws=[0.5,0.5].into_iter();
        assert!(matches!(tables.symbol("extra:table",||draws.next().unwrap()),Some(Choice::Number(Some("extra:signs"),3,5))));
        assert!(matches!(tables.symbol("extra:table",||1.),Some(Choice::Origin("extra:origin"))));
    }
    #[test]fn cyclic_pack_and_invalid_ranges_are_rejected_before_publication(){
        let mut src=Source::default();
        add(&mut src,ORIGIN_TABLE_DIR,"a:loop",r#"{"points_of_origin":[],"copy_from":"a:loop"}"#);
        assert!(src.finish().is_err());
        let mut src=Source::default();
        assert!(src.add(SYMBOL_TABLE_DIR,"a:table".into(),br#"{"symbols":[{"symbol":{"min_symbol":6,"max_symbol":2}}]}"#).is_err());
    }
}

