//! Route inserted energy through the loaded cables in Java ConduitNetworks traversal order.
use super::{BLOCK,CABLES};
use crate::common_config::{OptionSpec, Values};
use crate::milky_way::{Pos,property,power::{LONG_ENERGY,LongEnergyReceiver}};
use mod_api::{BlockSide,ConfigPath,Direction,EnergyHandler,ENERGY,Host,HostTransaction,LevelRef,Registrar,ServerHost,Transaction};
use std::collections::{BTreeMap,BTreeSet,VecDeque};
use std::sync::{Arc,LazyLock,Mutex,RwLock};
use std::cell::RefCell;

thread_local! {static ACTIVE:RefCell<BTreeSet<usize>>=const {RefCell::new(BTreeSet::new())};}
struct Active(usize);
impl Active {
    fn enter(net:&Arc<Network>)->Option<Self>{
        let id=Arc::as_ptr(net) as usize;
        ACTIVE.with_borrow_mut(|s|s.insert(id)).then(||Self(id))
    }
}
impl Drop for Active{fn drop(&mut self){ACTIVE.with_borrow_mut(|s|s.remove(&self.0));}}

#[derive(Clone,Copy)]
struct Spec{block:&'static str,entity:&'static str,limit:usize,zero_point:usize}
include!("conduits_generated.rs");

static SETTINGS: LazyLock<RwLock<Values>> = LazyLock::new(|| RwLock::new(Values::default()));

pub(super) fn load(host: &dyn Host) {
    *SETTINGS.write().unwrap() = Values::load(host, "stargatejourney_dev/conduit-common.tsv", OPTIONS);
    clear();
}

pub(super) fn setting(key: &str) -> Option<i64> {
    let option = OPTIONS.iter().find(|option| option.key == key)?;
    Some(SETTINGS.read().unwrap().value(option))
}

fn value(index: usize) -> i64 {
    SETTINGS.read().unwrap().value(&OPTIONS[index])
}

// Direction.values() uses the vanilla 3D data ordering.
const FACES:[(&str,Direction,Pos);6]=[
    ("down",Direction::Down,[0,-1,0]),("up",Direction::Up,[0,1,0]),
    ("north",Direction::North,[0,0,-1]),("south",Direction::South,[0,0,1]),
    ("west",Direction::West,[-1,0,0]),("east",Direction::East,[1,0,0]),
];

fn adjacent(pos:Pos,step:Pos)->Pos{std::array::from_fn(|i|pos[i].wrapping_add(step[i]))}

fn traverse(start:Pos,max_visits:usize,mut read:impl FnMut(Pos)->bool)->BTreeSet<Pos>{
    let mut visited=BTreeSet::new();
    let mut wires=BTreeSet::new();
    let mut queue=VecDeque::from([start]);
    for _ in 0..max_visits {
        let Some(pos)=queue.pop_front() else{break};
        visited.insert(pos);
        if read(pos) {
            wires.insert(pos);
            for (_,_,step) in FACES {
                let next=adjacent(pos,step);
                // Upstream marks positions on removal from the queue. Duplicate pending
                // positions consume its configured visit budget.
                if !visited.contains(&next){queue.push_back(next)}
            }
        }
    }
    wires
}

struct Network{ faces:Vec<(Pos,Direction)>, chunks:Vec<(Pos,bool)> }
type DimensionCache=BTreeMap<Pos,Arc<Network>>;
static NETWORKS:Mutex<BTreeMap<&'static str,DimensionCache>>=Mutex::new(BTreeMap::new());
type RodPair=(&'static str,Pos,Pos);
static POWERED:Mutex<BTreeSet<RodPair>>=Mutex::new(BTreeSet::new());
static PENDING:Mutex<Vec<(&'static str,Pos)>>=Mutex::new(Vec::new());
pub(super) fn clear(){NETWORKS.lock().unwrap().clear();POWERED.lock().unwrap().clear();PENDING.lock().unwrap().clear();}
pub(super) fn track_rod(dim:&'static str,cable:Pos,rod:Pos,neighbor:&str){
    let id=neighbor.split('[').next().unwrap_or("");
    let hot=id.starts_with("minecraft:") && id.ends_with("lightning_rod") && property(neighbor,"powered")==Some("true");
    let key=(dim,cable,rod);
    if hot {
        if POWERED.lock().unwrap().insert(key){PENDING.lock().unwrap().push((dim,cable));}
    }else{POWERED.lock().unwrap().remove(&key);}
}
pub(super) fn flush_lightning(h:&mut dyn ServerHost,level:LevelRef){
    let mut work=Vec::new();
    PENDING.lock().unwrap().retain(|&(dim,pos)|{
        if dim==level.dimension_id(){work.push(pos);false}else{true}
    });
    for pos in work{
        let Some(text)=state(h,level,pos)else{continue};
        let Some(&spec)=DEVICES.iter().find(|s|text.split('[').next()==Some(s.block))else{continue};
        if is_edge(&text){
            let port=Port{spec,side:BlockSide{level,pos,side:None}};
            let _=port.transfer(h,value(LIGHTNING),false,true);
        }
    }
}
pub(crate) fn debug_rows(host: &dyn ServerHost) -> Vec<String> {
    let Ok(cache) = NETWORKS.lock() else { return vec!["Native cable cache unavailable".into()] };
    let index = cache.clone();
    drop(cache);
    let mut rows = Vec::new();
    for (dim, wires) in &index {
        let Some(level) = host.level(dim) else { continue };
        let mut groups = BTreeMap::new();
        for (&pos, graph) in wires {
            // Arc identity groups aliases only within this snapshot. Never publish it as a saved ID.
            groups.entry(Arc::as_ptr(graph)).or_insert_with(|| (Vec::new(), graph)).0.push(pos);
        }
        let mut ordered: Vec<_> = groups.into_values().collect();
        ordered.sort_by_key(|(nodes, _)| nodes[0]);
        for (nodes, graph) in ordered {
            if graph.chunks.iter().all(|(pos, loaded)| level.is_loaded(host, *pos) == *loaded) {
                rows.push(format!("- {dim} wires={nodes:?} outputs={:?}", graph.faces));
            }
        }
    }
    rows
}

type SavedJavaConduits = BTreeMap<i32, BTreeSet<Pos>>;
const JAVA_SNAPSHOT_FORMAT: &str = "java-conduit-snapshot-v1";

fn parse_java_snapshot(text: &str) -> Option<SavedJavaConduits> {
    let mut lines = text.lines();
    if lines.next()? != JAVA_SNAPSHOT_FORMAT {
        return None;
    }
    let mut networks = BTreeMap::new();
    for line in lines {
        let mut fields = line.split('\t');
        let id = fields.next()?.parse().ok()?;
        let mut outputs = BTreeSet::new();
        for field in fields {
            let mut coordinates = field.split(',').map(str::parse::<i32>);
            let position = [
                coordinates.next()?.ok()?,
                coordinates.next()?.ok()?,
                coordinates.next()?.ok()?,
            ];
            if coordinates.next().is_some() || !outputs.insert(position) {
                return None;
            }
        }
        if networks.insert(id, outputs).is_some() {
            return None;
        }
    }
    Some(networks)
}

pub(crate) fn java_debug_rows(host: &dyn ServerHost) -> Vec<String> {
    let path = ConfigPath::new("java-conduits.tsv").expect("fixed Java conduit snapshot path");
    let Ok(data) = host.world_data_files().read(&path) else { return Vec::new() };
    let Some(networks) = std::str::from_utf8(&data).ok().and_then(parse_java_snapshot) else {
        return vec!["Archived Java cable snapshot has an invalid format.".into()];
    };
    let mut rows = vec!["Archived Java cable snapshot (saved output positions, without dimensions):".into()];
    for (id, outputs) in networks {
        let positions: Vec<_> = outputs.into_iter().collect();
        rows.push(format!("{id} {positions:?}"));
    }
    rows
}

pub(super) fn changed(dim:&'static str){NETWORKS.lock().unwrap().remove(dim);}

fn state(h:&dyn Host,level:LevelRef,pos:Pos)->Option<String>{h.block_state_string(level.block_state(h,pos)?)}
fn is_edge(state:&str)->bool{FACES.iter().any(|(name,_,_)|property(state,name)==Some(BLOCK))}

fn network(h:&dyn ServerHost,level:LevelRef,start:Pos,spec:Spec)->Arc<Network>{
    let dim=level.dimension_id();
    let cached=NETWORKS.lock().unwrap().get(dim).and_then(|map|map.get(&start)).cloned();
    if let Some(net)=cached && net.chunks.iter().all(|(pos,loaded)|level.is_loaded(h,*pos)==*loaded){return net}
    let mut chunks=BTreeMap::new();
    let mut outputs=BTreeSet::new();
    let wires=traverse(start,value(VISITS) as usize,|pos|{
        let loaded=*chunks.entry((pos[0].div_euclid(16),pos[2].div_euclid(16))).or_insert_with(||(pos,level.is_loaded(h,pos)));
        if !loaded.1{return false}
        let Some(text)=state(h,level,pos) else{return false};
        if text.split('[').next()!=Some(spec.block){return false}
        if is_edge(&text){outputs.insert(pos);}
        true
    });
    let mut faces=Vec::new();
    for pos in outputs{
        let Some(text)=state(h,level,pos)else{continue};
        for (name,direction,step) in FACES {
            if property(&text,name)!=Some(BLOCK){continue}
            let target=adjacent(pos,step);
            // A stale connector state during placement must not feed another cable recursively.
            if state(h,level,target).is_some_and(|state|!CABLES.contains(&state.split('[').next().unwrap_or(""))){
                faces.push((target,direction.opposite()));
            }
        }
    }
    let net=Arc::new(Network{faces,chunks:chunks.into_values().collect()});
    let mut cache=NETWORKS.lock().unwrap();
    let cache=cache.entry(dim).or_default();
    for pos in wires{cache.insert(pos,net.clone());}
    net
}

fn split(offered:i64,valid:usize)->i64{crate::energy::EnergyRules::conduit_share(offered,i32::try_from(valid).unwrap_or(i32::MAX)).unwrap_or(0)}
fn regular_limit(n:i64)->u32{n.clamp(0,i64::from(i32::MAX)) as u32}

struct Port{spec:Spec,side:BlockSide}
impl Port{
    fn transfer(&self,h:&mut dyn ServerHost,n:i64,zero:bool,bypass_limit:bool)->Result<i64,()>{
        if n<=0 || (zero && value(self.spec.zero_point) == 0){return Ok(0)}
        let level=self.side.level;
        let net=network(h,level,self.side.pos,self.spec);
        let Some(_active)=Active::enter(&net)else{return Ok(0)};
        let offered=if bypass_limit{n}else{n.min(value(self.spec.limit))};
        let mut valid=0;
        for &(pos,side) in &net.faces {
            let Some(dst)=level.capability(h,&ENERGY,pos,Some(side))else{continue};
            let mut accepts=false;
            let _:Result<(),()>=h.transaction(|h,tx|{
                accepts=dst.insert(h,tx,i32::MAX as u32)>0;
                Err(())
            });
            if accepts{valid+=1}
        }
        let share=split(offered,valid);
        if share<=0{return Ok(0)}
        h.transaction(|h,tx|{
            let mut sum=0i64;
            for &(pos,side) in &net.faces {
                let moved=if let Some(dst)=level.capability(h,&LONG_ENERGY,pos,Some(side)){
                    dst.insert(h,share,zero)?
                }else if !zero || value(EXTERNAL_ZPM) != 0{
                    level.capability(h,&ENERGY,pos,Some(side)).map_or(0,|dst|i64::from(dst.insert(h,tx,regular_limit(share))))
                }else{0};
                if !(0..=share).contains(&moved){return Err(())}
                sum=sum.checked_add(moved).filter(|total|*total<=offered).ok_or(())?;
            }
            Ok(sum)
        })
    }
}
impl EnergyHandler for Port {
    fn capacity(&self,_:&mut dyn ServerHost)->u32{regular_limit(value(self.spec.limit))}
    fn amount(&self,_:&mut dyn ServerHost)->u32{0}
    fn extract(&self,_:&mut dyn ServerHost,_:&Transaction,_:u32)->u32{0}
    fn insert(&self,h:&mut dyn ServerHost,_:&Transaction,n:u32)->u32{
        self.transfer(h,i64::from(n.min(i32::MAX as u32)),false,false).map_or(0,regular_limit)
    }
}
impl LongEnergyReceiver for Port{
    fn insert(&self,h:&mut dyn ServerHost,n:i64,zero:bool)->Result<i64,()>{self.transfer(h,n,zero,false)}
}

pub(super) fn register(r:&mut dyn Registrar){
    for &spec in DEVICES{
        let kind=r.block_entity_type(spec.entity).blocks(&[spec.block]).build();
        r.block_entity_capability(&ENERGY,&kind,move|h,side|{
            is_edge(&state(h,side.level,side.pos)?).then(||Box::new(Port{spec,side}) as Box<dyn EnergyHandler>)
        });
        r.block_entity_capability(&LONG_ENERGY,&kind,move|h,side|{
            is_edge(&state(h,side.level,side.pos)?).then(||Box::new(Port{spec,side}) as Box<dyn LongEnergyReceiver>)
        });
    }
}
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn saved_java_ids_and_positions_keep_their_signed_32_bit_range() {
        let saved = parse_java_snapshot(&format!("{JAVA_SNAPSHOT_FORMAT}\r\n-2147483648\t0,64,-1\t2147483647,-2147483648,2\r\n2147483647\r\n")).unwrap();
        assert_eq!(saved[&i32::MIN], BTreeSet::from([[0, 64, -1], [i32::MAX, i32::MIN, 2]]));
        assert!(saved[&i32::MAX].is_empty());
        assert_eq!(parse_java_snapshot(JAVA_SNAPSHOT_FORMAT), Some(BTreeMap::new()));
    }

    #[test]
    fn rejects_invalid_java_snapshots_as_a_whole() {
        assert!(parse_java_snapshot("wrong\n-5\t0,64,-1\n").is_none());
        for rows in ["5\n5\n", "5\t0,64,-1\t0,64,-1\n", "2147483648\n", "5\t1,2\n", "5\t1,2,3,4\n", "5\t1,2,invalid\n"] {
            assert!(parse_java_snapshot(&format!("{JAVA_SNAPSHOT_FORMAT}\n{rows}")).is_none(), "{rows}");
        }
    }
    #[test]
    fn imported_options_preserve_the_full_java_range_and_default_siblings() {
        let values = Values::decode(OPTIONS,
            "lightning_strike_energy\t9223372036854775807\nmax_cables_in_network\t47\nnaquadah_wire_transfers_zero_point_energy\ttrue\n").unwrap();
        let wire = DEVICES.iter().find(|spec| spec.block == "sgjourney:naquadah_wire").unwrap();
        assert_eq!(values.value(&OPTIONS[LIGHTNING]), i64::MAX);
        assert_eq!(values.value(&OPTIONS[VISITS]), 47);
        assert_eq!(values.value(&OPTIONS[wire.zero_point]), 1);
        assert_eq!(values.value(&OPTIONS[wire.limit]), OPTIONS[wire.limit].default);
        assert!(Values::decode(OPTIONS, "max_cables_in_network\t0\n").is_none());
    }

    #[test]fn cable_family_and_java_queue_budget_limit_the_walk(){
        let wires=BTreeSet::from([[0,0,0],[1,0,0],[2,0,0],[3,0,0]]);
        assert_eq!(traverse([0,0,0],1,|p|wires.contains(&p)),BTreeSet::from([[0,0,0]]));
        assert_eq!(traverse([0,0,0],6,|p|wires.contains(&p)),BTreeSet::from([[0,0,0]]));
        assert_eq!(traverse([0,0,0],7,|p|wires.contains(&p)),BTreeSet::from([[0,0,0],[1,0,0]]));
        assert_eq!(traverse([0,0,0],64,|p|wires.contains(&p)),wires);
    }
    #[test]fn cable_does_not_redistribute_remainder_or_transfer_from_an_empty_grid(){
        assert_eq!(split(101,3),33);
        assert_eq!(split(1,2),0);
        assert_eq!(split(i64::MAX,0),0);
        assert_eq!(regular_limit(i64::MAX),i32::MAX as u32);
    }
}

