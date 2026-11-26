//! Persistent ATA ability carried by the original registered entities.
use mod_api::*;
use std::{collections::hash_map::RandomState,hash::BuildHasher};
include!("ata_generated.rs");
#[path="ata_settings.rs"] pub(crate) mod settings;

static GENE:AttachmentType<String>=AttachmentType{
    namespace:"sgjourney",name:ATTACHMENT,default:||INITIAL.into(),copy_on_death:true,sync:false,
    codec:Some(AttachmentCodec{
        encode:|value|Ok(Compound::from([("value".into(),Tag::String(value.as_str().into()))])),
        decode:|nbt|Ok(match nbt.get(&"value".into()){
            Some(Tag::String(v))=>v.to_string_lossy(),_=>INITIAL.into()
        }),
    }),
};

pub(crate) fn gene(h:&mut dyn ServerHost,holder:Holder)->Option<String>{
    Some(GENE.get_existing(h.attachments(),holder).ok()?.unwrap_or_else(||INITIAL.into()))
}
fn set_gene(h:&mut dyn ServerHost,holder:Holder,kind:&str)->bool{
    GENE.set(h.attachments(),holder,kind.into()).is_ok()
}


pub(crate) fn register_commands(event: &mut RegisterCommandsEvent<'_>) {
    for &(usage, _, _, permission, _) in GENE_COMMANDS {
        event.commands.push(Command::op(usage, permission));
    }
}

pub(crate) fn run_command(host: &mut dyn ServerHost, event: &RunModCommandEvent<'_>) -> Flow {
    let Some(&(_, _, arg, _, gene)) = GENE_COMMANDS.iter().find(|row| {
        event.command.literals.iter().map(String::as_str).eq(row.1.iter().copied())
    }) else { return Flow::Continue };
    let Some(CommandArgumentValue::Entity(entity)) = event.command.argument(arg) else { return Flow::Cancel };
    if let Some(holder) = gene_holder(host, *entity) {
        set_gene(host, holder, gene);
    }
    Flow::Cancel
}

fn gene_holder(host: &mut dyn ServerHost, entity: EntityRef) -> Option<Holder> {
    let kind = entity.kind(host)?.id(host);
    if kind == PLAYER {
        return Some(Holder::Player(entity.uuid(host)?));
    }
    [VILLAGER,HUMAN].contains(&kind.as_str()).then(|| Holder::Entity(entity.id()))
}

fn uuid_hash(id:u128)->i32{
    ((id>>96)^(id>>64)^(id>>32)^id) as i32
}
fn uuid_text(id:u128)->String{
    let s=format!("{id:032x}");
    format!("{}-{}-{}-{}-{}",&s[..8],&s[8..12],&s[12..16],&s[16..20],&s[20..])
}
fn player_gene(name:&str,id:u128,seed:i64)->Option<&'static str>{
    let uuid=uuid_text(id);
    let (override_gene,chance)=settings::player(name,&uuid);
    if override_gene.is_some() {return override_gene}
    let mut rng=LegacyRandom::new(seed.wrapping_add(i64::from(uuid_hash(id))));
    inherited(&mut rng,chance)
}
fn inherited(rng:&mut LegacyRandom,chance:i32)->Option<&'static str>{
    let (lo,hi)=HEREDITY_ROLL;
    let roll=rng.next_int_between_inclusive(lo,hi).ok()?;
    Some(if inherits(roll,chance){INHERITED}else{NONE})
}
// Java creates an independent unseeded Random on each NPC join and use, separate from worldgen.
fn independent()->LegacyRandom{LegacyRandom::new(RandomState::new().hash_one(()) as i64)}

pub(crate) fn login(h:&mut dyn ServerHost,id:u128)->Option<()>{
    let holder=Holder::Player(id);
    if gene(h,holder.clone())?!=INITIAL{return Some(())}
    let p=h.player(id)?;
    let kind=player_gene(&p.name(h)?,id,p.level(h)?.seed(h)?)?;
    set_gene(h,holder,kind).then_some(())
}
pub(crate) fn cloned(h:&mut dyn ServerHost,e:&PlayerCloneEvent<'_>){
    if let Ok(value)=e.original.attachment(h,&GENE) && value!=INITIAL{
        let _=set_gene(h,Holder::Player(e.player),&value);
    }
}
pub(crate) fn join(h:&mut dyn ServerHost,e:&EntityJoinLevelEvent<'_>){
    let chance=match e.kind{VILLAGER=>settings::npc(false),HUMAN=>settings::npc(true),_=>return};
    let holder=Holder::Entity(e.entity);
    if gene(h,holder.clone()).as_deref()==Some(INITIAL)
        && let Some(value)=inherited(&mut independent(),chance){let _=set_gene(h,holder,value);}
}

struct Syringe;
pub(crate) fn register(r:&mut dyn Registrar){
    let key=r.item_key(ITEM);r.item_part(key,Syringe);
}
pub(crate) fn components(e:&mut ComponentTypesEvent<'_>){e.types.push(CONTENTS.into());}
pub(crate) fn creative_stack(host: &dyn Host, variant: &str) -> Option<ItemStack> {
    if !CREATIVE.contains(&variant) { return None; }
    let mut stack = ItemStack::new(host.item_key(&Identifier::parse(ITEM).ok()?)?,1)?;
    stack.apply_components(&Compound::from([(CONTENTS.into(),Tag::String(variant.into()))])).ok()?;
    Some(stack)
}
fn contents(s:&ItemStack)->String{
    match s.components().and_then(|p|p.as_nbt().get(&CONTENTS.into())){
        Some(Tag::String(v))=>v.to_string_lossy(),_=>EMPTY.to_owned()
    }
}

fn inject(h:&mut dyn ServerHost,e:&UseItemEvent<'_>)->Option<()>{
    let p=h.player(e.player)?;
    if !p.entity().is_shift_key_down(h)?{return None}
    let id=contents(e.stack);
    let chance=settings::therapy(&id)?;
    let holder=Holder::Player(e.player);
    let before=gene(h,holder.clone())?;
    let effect=if before==NONE{
        let (lo,hi)=THERAPY_ROLL;
        therapy(independent().next_int_between_inclusive(lo,hi).ok()?,chance).then_some(0)
    }else{Some(1)};
    let slot=if e.hand==Hand::Off{-106}else{i32::try_from(p.selected_slot(h)?).ok()?};
    let place=ItemPlace::PlayerSlot{player:e.player,slot};
    if place.resource(h)?.as_stack().item().id(h)!=ITEM{return None}
    let writer=ItemComponentHandler::new(place,ComponentId::new(CONTENTS)?);
    if effect==Some(0) && !set_gene(h,holder.clone(),ARTIFICIAL){return None}
    let commit:Result<(),()>=h.transaction(|h,tx|{
        writer.write(h,tx,Some(Tag::String(EMPTY.into()))).then_some(()).ok_or(())
    });
    if commit.is_err(){
        if effect==Some(0){let _=set_gene(h,holder,&before);}
        return None
    }
    if let Some(i)=effect{
        let (key,color)=MESSAGES[i];let mut message=Text::translate(key,vec![]);
        message.style.color=Some(color.into());let _=p.tell(h,message);
    }
    Some(())
}
#[mod_api::horizon_part]
impl ItemPart for Syringe{
    fn use_item(&self,side:HostSide<'_>,e:&mut UseItemEvent<'_>)->Option<InteractionResult>{
        if let HostSide::Server(h)=side{let _=inject(h,e);}
        Some(InteractionResult::Fail)
    }
    fn tooltip(&self,_:&dyn ClientHost,e:&mut TooltipEvent<'_>){
        let mut label=Text::translate(TOOLTIP,vec![]);
        label.children.push(Text::literal(": "));label.style.color=Some("gray".into());
        e.lines.push((label,0xffffffff));
        let contents=contents(e.stack);
        if let Some(&(_,tip,col,_))=VARIANTS.iter().find(|v|v.0==contents){
            let mut text=Text::translate(tip,vec![]);text.style.color=Some(col.into());
            e.lines.push((text,0xffffffff));
        }
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn uuid_hash_and_java_random_are_deterministic(){
        assert_eq!(uuid_hash(0x12345678_1234_5678_abcd_ef00_abcd_ef01),1);
        assert_eq!(uuid_text(1),"00000000-0000-0000-0000-000000000001");
        assert_eq!(player_gene("ordinary",0,0),Some(NONE)); // Random(0).nextInt(1,101) = 61
        assert_eq!(player_gene("ordinary",1,0),player_gene("ordinary",0,1));
        for &(identity,kind) in OVERRIDES{ assert_eq!(player_gene(identity,0,0),Some(kind)); }
    }
    #[test]fn original_contents_and_detector_thresholds(){
        assert_eq!(CREATIVE,&["prototype_ata","ata"]);
        assert_eq!(VARIANTS.iter().filter(|s|s.3.is_some()).count(),2);
        assert!(therapy(50,50));assert!(!therapy(51,50));
        assert!(inherits(30,30));assert!(!inherits(31,30));
        assert_eq!([NONE,ARTIFICIAL,INHERITED,ANCIENT,INITIAL].map(measurement),[0,1,2,3,0]);
    }
}

