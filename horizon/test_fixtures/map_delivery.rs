// Minimal server operations used by treasure_maps::open after the structure search.
#[derive(Clone,Debug,PartialEq)]
struct Stack { id: Option<i32>, name: Option<&'static str> }
impl Stack {fn copy_component_from(&mut self, from: &Self,_:&str){self.name=from.name;}}
fn data(stack:&Stack,_:&str)->Option<i32>{stack.id}
const MISSING_STRUCTURE:()=();const ITEM:()=();const SOUND:()=();
fn failure(_:(),_:Vec<()>) {}
enum SoundSource{Players} enum StatType{Used}
#[derive(PartialEq,Debug)]enum InteractionResult{Pass, SuccessServer}
#[derive(PartialEq,Copy,Clone)]enum Hand{Off,Main}
struct Event<'a>{stack:&'a Stack,hand:Hand,player:()}
#[derive(Copy,Clone)]struct Player;
struct Level;
#[derive(Default,Clone)]
struct Host {
    infinite:bool, full:bool, fail_insert:bool, held:Option<Stack>, spare:Option<Stack>, dropped:Option<Stack>,
    slot:Option<i32>, messages:usize, sound:usize, stats:usize, cooldown:i32,
}
impl Player {
    fn action_bar(self,h:&mut Host,_:()){h.messages+=1}
    fn set_item_cooldown(self,h:&mut Host,_:(),ticks:i32){h.cooldown=ticks}
    fn has_infinite_materials(self,h:&Host)->Option<bool>{Some(h.infinite)}
    fn selected_slot(self,_:&Host)->Option<usize>{Some(2)}
    fn inventory_slots(self,h:&Host)->Option<Vec<(u32,Stack)>>{
        Some((0..if h.full {36} else {3}).map(|slot|(slot,h.held.clone().unwrap())).collect())
    }
    fn drop_stack(self,h:&mut Host,s:Stack,_:bool)->Result<Option<Stack>,()>{h.dropped=Some(s);Ok(None)}
    fn award_stat(self,h:&mut Host,_:StatType,_:(),_:i32){h.stats+=1}
}
impl Level{fn play_sound(self,h:&mut Host,_:(),_:[f64;3],_:SoundSource,_:f32,_:f32){h.sound+=1}}
impl Host {
    fn transaction<T>(&mut self, f:impl FnOnce(&mut Self,&())->Result<T,()>)->Result<T,()>{
        let old=self.clone();let res=f(self,&());if res.is_err(){*self=old}res
    }
}
enum ItemPlace{PlayerSlot{player:(),slot:i32}}
struct ItemResource;
impl ItemResource{fn of(s:&Stack)->Stack{s.clone()}}
impl ItemPlace{
    fn extract(&self,h:&mut Host,_:&(),item:&Stack,count:u32)->u32{
        if count==1 && h.held.as_ref()==Some(item) {h.held=None;let Self::PlayerSlot{slot,..}=self;h.slot=Some(*slot);1}else{0}
    }
    fn insert(&self,h:&mut Host,_:&(),item:&Stack,count:u32)->u32{
        if h.infinite && !h.full {h.spare=Some(item.clone());return count}
        if h.fail_insert || h.held.is_some(){return 0}h.held=Some(item.clone());count
    }
}
fn finish(host:&mut Host,event:&Event,mut result:Vec<Stack>)->Option<InteractionResult>{
    let player=Player;let level=Level;let pos=[0.;3];
    PRODUCTION_DELIVERY
}
#[test]fn miss_leaves_both_hands_untouched(){
    let map=Stack{id:None,name:Some("Chappa'ai")};
    for result in [vec![],vec![map.clone()],vec![map.clone(),map.clone()]]{
        let mut h=Host{held:Some(map.clone()),..Host::default()};
        let e=Event{stack:&map,player:(),hand:Hand::Main};
        assert_eq!(finish(&mut h,&e,result),Some(InteractionResult::Pass));
        assert_eq!(h.held,Some(map.clone()));assert_eq!((h.messages,h.cooldown,h.stats,h.sound),(1,COOLDOWN,0,0));
    }
}
#[test]fn survival_exchange_is_atomic_in_both_hands(){
    let map=Stack{id:None,name:Some("Chappa'ai")};let filled=Stack{id:Some(44),name:None};
    for (hand,slot) in [(Hand::Main,2),(Hand::Off,-106)]{
        let e=Event{stack:&map,hand,player:()};
        for fail_insert in [true,false]{
            let mut h=Host{full:true,held:Some(map.clone()),fail_insert,..Host::default()};
            let result=finish(&mut h,&e,vec![filled.clone()]);
            if fail_insert{assert_eq!(result,None);assert_eq!(h.held,Some(map.clone()));assert_eq!((h.stats,h.sound),(0,0));}
            else{assert_eq!(result,Some(InteractionResult::SuccessServer));assert_eq!(h.held,Some(Stack{id:Some(44),name:map.name}));assert_eq!(h.slot,Some(slot));assert_eq!((h.stats,h.sound),(1,1));}
        }
    }
}
#[test]fn infinite_materials_keep_input_and_discard_only_a_full_inventory_remainder(){
    let map=Stack{id:None,name:Some("Chappa'ai")};let e=Event{stack:&map,player:(),hand:Hand::Off};
    for full in [true,false]{
        let mut h=Host{infinite:true,full,held:Some(map.clone()),..Host::default()};
        assert_eq!(finish(&mut h,&e,vec![Stack{id:Some(44),name:None}]),Some(InteractionResult::SuccessServer));
        assert_eq!(h.held,Some(map.clone()));assert!(h.dropped.is_none());
        assert_eq!(h.spare.is_some(),!full);if !full {assert_eq!(h.spare,Some(Stack{id:Some(44),name:map.name}));}
        assert_eq!((h.stats,h.sound),(1,1));
    }
}
