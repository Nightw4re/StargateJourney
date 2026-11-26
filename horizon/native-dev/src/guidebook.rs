//! Read the resource-defined Stargate Journey guide through Horizon's client screen.
use mod_api::{ClientHost,Compound,DrawContext,Flow,Host,HostSide,Identifier,InteractionResult,ItemKey,ItemStack,RightClickItemEvent,Scene,SceneBlock,SceneView,ScreenMouseButtonPressedPreEvent,ScreenKeyPressedPreEvent,ScreenRenderPostEvent,Tag,Text};
use std::sync::Mutex;
type Rect=[f32;4];
const OWNER:&str="stargatejourney_dev";
const BOOK_TAG:&str="sgjourney:guide_book";
struct Book {id:&'static str,language:&'static str,tab:&'static str,title:&'static str,intro:&'static str,categories:&'static [Category]}
struct Category{name:&'static str,description:&'static str,icon:&'static str,entries:&'static [Entry]}
struct Entry{name:&'static str,icon:&'static str,pages:&'static [Page]}
struct Page{title:&'static str,text:&'static str,kind:Kind}
enum Kind{Text,Images(&'static [(&'static str,u32,u32)]),Craft([&'static str;9],&'static str,i32),Structure(&'static [( [i32;3],&'static str)]),Unsupported(&'static str)}
include!("guidebooks_generated.rs");

#[derive(Clone,Copy,PartialEq,Debug)]
enum PageAt{Home(usize),Category(usize,usize),Entry(usize,usize,usize)}
#[derive(Clone,Copy)]
struct Link{rect:Rect,target:PageAt}
struct Reader{book:&'static Book,page:PageAt,links:Vec<Link>,prev:Option<PageAt>,next:Option<PageAt>,back:Option<PageAt>}
static READER:Mutex<Option<Reader>>=Mutex::new(None);
pub(crate) fn reset(){*READER.lock().unwrap()=None;}
fn book(id:&str,lang:&str)->Option<&'static Book>{
    BOOKS.iter().find(|b|b.id==id&&b.language==lang)
        .or_else(||BOOKS.iter().find(|b|b.id==id&&b.language=="en_us"))
}
fn item(host:&dyn Host,id:&str)->Option<ItemKey>{host.item_key(&Identifier::parse(id).ok()?)}
pub(crate) fn creative(host:&dyn ClientHost,event:&mut mod_api::BuildCreativeModeTabContentsEvent<'_>){
    for default in BOOKS.iter().filter(|b|b.language=="en_us"&&b.tab==event.tab){
        let b=book(default.id,&host.client_session().client_language().unwrap_or_default()).unwrap_or(default);
        let Some(mut stack)=item(host,"minecraft:book").and_then(|k|ItemStack::new(k,1))else{continue};
        let data=Compound::from([(BOOK_TAG.into(),Tag::String(b.id.into()))]);
        if stack.apply_components(&Compound::from([
            ("minecraft:custom_data".into(),Tag::Compound(data)),("minecraft:item_name".into(),Tag::String(b.title.into())),
        ])).is_ok(){event.items.push(stack);}
    }
}
fn marked(stack:&ItemStack)->Option<String>{
    let Tag::Compound(data)=stack.components()?.as_nbt().get(&"minecraft:custom_data".into())? else{return None};
    let Tag::String(key)=data.get(&BOOK_TAG.into())? else{return None};Some(key.to_string_lossy())
}
pub(crate) fn open(side:HostSide<'_>,event:&mut RightClickItemEvent<'_>)->Flow {
    let Some(id)=marked(event.click.stack)else{return Flow::Continue};
    match side{
        HostSide::Client(host)=>{
            if event.click.stack.item().id(host)!="minecraft:book"{return Flow::Continue}
            let Some(book)=book(&id,&host.client_session().client_language().unwrap_or_default())else{return Flow::Continue};
            if !host.mod_screen_open(OWNER){return Flow::Continue}
            crate::notebook::reset();
            crate::gdo::reset();crate::auto_dialer::reset();
            *READER.lock().unwrap()=Some(Reader{book,page:PageAt::Home(0),links:Vec::new(),prev:None,next:None,back:None});
        }
        HostSide::Server(host)=>{
            if event.click.stack.item().id(host)!="minecraft:book"||book(&id,"en_us").is_none(){return Flow::Continue}
        }
    }
    *event.cancellation_result=InteractionResult::Success;
    Flow::Cancel
}
fn active(host:&dyn ClientHost,screen:&str)->bool{screen=="mod" && host.mod_screen()==Some(OWNER)}
fn inside([x,y,w,h]:Rect,[u,v]:[f32;2])->bool{u>=x&&u<x+w&&v>=y&&v<y+h}
fn turn(reader:&mut Reader,target:PageAt){reader.page=target;reader.links.clear();reader.next=None;reader.prev=None;reader.back=None;}
pub(crate) fn mouse(host:&dyn ClientHost,e:&mut ScreenMouseButtonPressedPreEvent<'_>)->Flow{
    if !active(host,e.screen.id){return Flow::Continue}
    let mut state=READER.lock().unwrap();let Some(r)=state.as_mut()else{return Flow::Continue};
    if e.button==0 && let Some(link)=r.links.iter().find(|l|inside(l.rect,e.screen.mouse)).copied(){turn(r,link.target);}
    Flow::Cancel
}
pub(crate) fn key(host:&dyn ClientHost,e:&mut ScreenKeyPressedPreEvent<'_>)->Flow{
    if !active(host,e.screen.id){return Flow::Continue}
    let mut state=READER.lock().unwrap();let Some(r)=state.as_mut()else{return Flow::Continue};
    let target=match e.key{
        "key.keyboard.left"|"key.keyboard.page.up"=>r.prev,
        "key.keyboard.right"|"key.keyboard.page.down"=>r.next,
        "key.keyboard.backspace"=>r.back,_=>return Flow::Continue
    };
    if let Some(target)=target{turn(r,target);}
    Flow::Cancel
}
fn wrapped(text:&str,width:f32,measure:impl Fn(&str)->f32)->Vec<String>{
    let mut out=Vec::new();
    for paragraph in text.lines(){
        let mut line=String::new();
        for word in paragraph.split_whitespace(){
            if !line.is_empty(){
                if measure(&format!("{line} {word}"))>width{out.push(std::mem::take(&mut line));}
                else{line.push(' ');}
            }
            line.push_str(word);
        }
        out.push(line);
    }
    out
}
const INK:u32=0xff34281c;
fn text(draw:&mut dyn DrawContext,s:&str,x:f32,y:f32,width:f32)->f32{
    let mut y=y;
    for line in wrapped(s,width,|s|draw.text_width(s)){draw.text(&line,[x,y],INK,false);y+=11.;}
    y
}
fn button(r:&mut Reader,d:&mut dyn DrawContext,mouse:[f32;2],rect:Rect,label:&str,at:PageAt){
    let _=d.widget_button(rect,&Text::literal(label),true,inside(rect,mouse));
    r.links.push(Link{rect,target:at});
}
fn list(r:&mut Reader,d:&mut dyn DrawContext,h:&dyn ClientHost,mouse:[f32;2],bounds:Rect,
    objects:Vec<(&str,&str,PageAt)>,offset:usize,location:impl Fn(usize)->PageAt){
    let [x,y,w,height]=bounds;
    let count=(height/21.).floor().max(1.) as usize;
    let first=offset.min(objects.len().saturating_sub(1));
    if first>0{r.prev=Some(location(first.saturating_sub(count)));}
    if first+count<objects.len(){r.next=Some(location(first+count));}
    for (i,(label,icon,target)) in objects.into_iter().skip(first).take(count).enumerate(){
        let row=y+i as f32*21.;
        button(r,d,mouse,[x+21.,row,w-21.,19.],label,target);
        if let Some(k)=item(h,icon){d.item(k,[x+1.,row+1.],1.);}
    }
}
fn ingredient(h:&dyn ClientHost,id:&str,step:usize)->Option<ItemKey>{
    if let Some(tag)=id.strip_prefix('#'){
        let tags=h.tags();let members=tags.items(tags.key(&Identifier::parse(tag).ok()?)?)?;
        members.get(step.checked_rem(members.len())?).copied()
    }else{item(h,id)}
}
fn icon(h:&dyn ClientHost,d:&mut dyn DrawContext,id:&str,x:f32,y:f32,step:usize,mouse:[f32;2],tooltip:&mut Option<String>){
    d.fill([x,y,18.,18.],0xffb9a785);
    if !id.is_empty(){
        if let Some(k)=ingredient(h,id,step){d.item(k,[x+1.,y+1.],1.);}
        if inside([x,y,18.,18.],mouse){*tooltip=Some(id.into());}
    }
}
fn content(h:&dyn ClientHost,d:&mut dyn DrawContext,page:&Page,bounds:Rect,mouse:[f32;2])->Option<String>{
    let [x,y,w,height]=bounds;
    let step=h.local_player().and_then(|p|p.level(h)).and_then(|l|l.game_time(h)).unwrap_or(0).max(0) as usize/20;
    let lines=wrapped(page.text,w,|s|d.text_width(s));
    let art=(height-lines.len() as f32*11.-4.).max(0.);
    let mut below=y;
    let mut tip=None;
    match &page.kind{
        Kind::Text=>{},
        Kind::Images(images)=>{
            if let Some(&(texture,width,height))=images.get(step.checked_rem(images.len()).unwrap_or(0)){
                let scale=(w/width as f32).min(art/height as f32).min(1.);
                let iw=width as f32*scale;let ih=height as f32*scale;
                d.sprite(texture,[0.,0.,width as f32,height as f32],[x+(w-iw)/2.,y,iw,ih],None);
                below+=ih+4.;
            }
        },
        Kind::Craft(cells,result,count)=>{
            let grid=x+(w-110.)/2.;
            for (i,id) in cells.iter().enumerate(){icon(h,d,id,grid+(i%3) as f32*19.,y+(i/3) as f32*19.,step,mouse,&mut tip);}
            d.text("→",[grid+65.,y+23.],INK,false);
            icon(h,d,result,grid+86.,y+19.,step,mouse,&mut tip);
            if *count>1{d.text(&count.to_string(),[grid+97.,y+29.],0xffffffff,true);}
            below+=61.;
        },
        Kind::Structure(blocks)=>{
            let mut model=Vec::new();
            let mut min=[i32::MAX;3];let mut max=[i32::MIN;3];
            for &(pos,state) in *blocks{
                if let Some(state)=h.block_state_id(state){
                    model.push(SceneBlock::new(pos,state,None));
                    for i in 0..3{min[i]=min[i].min(pos[i]);max[i]=max[i].max(pos[i]);}
                }
            }
            if !model.is_empty(){
                let center=std::array::from_fn(|i|(min[i] as f32+max[i] as f32+1.)/2.);
                let span=(0..3).map(|i|max[i]-min[i]+1).max().unwrap_or(1) as f32;
                let _=d.draw_scene([x,y,w,art],&Scene::new(model),SceneView::new(center,-20.,12.,(w.min(art)/(span+2.)).max(1.)));
            }
            below+=art+3.;
        },
        Kind::Unsupported(ty)=>{below=text(d,ty,x,y,w)+4.;}
    }
    for line in lines{d.text(&line,[x,below],INK,false);below+=11.;}
    tip
}
pub(crate) fn render(host:&dyn ClientHost,e:&mut ScreenRenderPostEvent<'_>){
    if !active(host,e.screen.id){return}
    let mut state=READER.lock().unwrap();let Some(r)=state.as_mut()else{return};
    r.links.clear();r.prev=None;r.next=None;r.back=None;
    let d=&mut *e.draw;let [sw,sh]=d.size();let width=(sw-8.).min(340.);let height=(sh-8.).min(238.);
    if width<110. || height<90.{return}
    let (left,top)=((sw-width)/2.,(sh-height)/2.);let x=left+10.;let y=top+9.;let w=width-20.;
    let bottom=top+height-25.;let mouse=e.screen.mouse;let b=r.book;
    d.fill([left,top,width,height],0xff523e2e);d.fill([left+2.,top+2.,width-4.,height-4.],0xffe4d5af);
    let mut tip=None;
    match r.page{
        PageAt::Home(offset)=>{
            let body=text(d,b.title,x,y,w)+4.;
            let start=text(d,b.intro,x,body,w)+6.;
            let items=b.categories.iter().enumerate().map(|(i,c)|(c.name,c.icon,PageAt::Category(i,0))).collect();
            list(r,d,host,mouse,[x,start,w,bottom-start-2.],items,offset,PageAt::Home);
        },
        PageAt::Category(c,offset)=>{
            let Some(cat)=b.categories.get(c)else{return};
            r.back=Some(PageAt::Home(0));
            let body=text(d,cat.name,x,y,w)+4.;
            let start=text(d,cat.description,x,body,w)+6.;
            let items=cat.entries.iter().enumerate().map(|(i,e)|(e.name,e.icon,PageAt::Entry(c,i,0))).collect();
            list(r,d,host,mouse,[x,start,w,bottom-start-2.],items,offset,|offset|PageAt::Category(c,offset));
        },
        PageAt::Entry(c,i,p)=>{
            let Some(entry)=b.categories.get(c).and_then(|cat|cat.entries.get(i))else{return};
            r.back=Some(PageAt::Category(c,0));
            let Some(page)=entry.pages.get(p)else{return};
            if p>0{r.prev=Some(PageAt::Entry(c,i,p-1));}
            if p+1<entry.pages.len(){r.next=Some(PageAt::Entry(c,i,p+1));}
            let name=if page.title.is_empty(){entry.name}else{page.title};
            let start=text(d,name,x,y,w)+6.;
            tip=content(host,d,page,[x,start,w,bottom-start-3.],mouse);
            if entry.pages.len()>1{
                let s=format!("{}/{}",p+1,entry.pages.len());d.text(&s,[x+(w-d.text_width(&s))/2.,bottom+5.],INK,false);
            }
        }
    }
    if let Some(target)=r.back{button(r,d,mouse,[x,bottom,56.,18.],"Back",target);}
    if let Some(target)=r.prev{button(r,d,mouse,[x+w-54.,bottom,25.,18.],"‹",target);}
    if let Some(target)=r.next{button(r,d,mouse,[x+w-25.,bottom,25.,18.],"›",target);}
    if let Some(tip)=tip{let _=d.gui_tooltip(&[Text::literal(tip)],mouse);}
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn english_fallback_and_paragraph_breaks_are_retained(){
        let b=book("sgjourney:stargate_journey","cs_cz").unwrap();
        assert!(b.categories.iter().any(|c|!c.entries.is_empty()));
        assert_eq!(wrapped("First page\n\nSecond",6.,|s|s.len() as f32),vec!["First","page","","Second"]);
    }
}

