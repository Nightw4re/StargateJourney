//! The Java notebook uses the ordinary Screen backdrop and has no custom widgets.
use mod_api::{ClientHost, Hand, HostSide, IPayloadContext, InteractionResult, ItemPart,
              MenuBackgroundEvent, PayloadId, Registrar, ScreenRenderPostEvent, ToClient, UseItemEvent};
use std::sync::{OnceLock, atomic::{AtomicBool, Ordering}};

include!("notebook_generated.rs");

#[derive(mod_api::PayloadCodec)]
// The Java server always sends new CompoundTag(): unnamed TAG_Compound, then TAG_End.
struct View { main_hand:bool, tag_kind:u8, end:u8 }
impl View {
    fn empty(hand:Hand)->Self {Self{main_hand:hand==FLAG_HAND,tag_kind:10,end:0}}
}
static CHANNEL:OnceLock<ToClient<View>>=OnceLock::new();
static OPENED: AtomicBool = AtomicBool::new(false);
const OWNER: &str = "stargatejourney_dev";

pub(crate) fn register(registrar:&mut dyn Registrar) {
    let item=registrar.item_key(ITEM);
    registrar.item_part(item,Notebook);
    let open=registrar.payload_handlers().registrar("1")
        .play_to_client_typed(PayloadId(OPEN.into()),show);
    let _=CHANNEL.set(open);
}

struct Notebook;

#[mod_api::horizon_part]
impl ItemPart for Notebook {
    fn use_item(&self, side:HostSide<'_>,event:&mut UseItemEvent<'_>)->Option<InteractionResult> {
        if let HostSide::Server(host)=side
            && let Some(channel)=CHANNEL.get()
            && let Some(player)=host.player(event.player) {
            let _=channel.send(host,player,&View::empty(event.hand));
        }
        None
    }
}

fn show(view:View,context:&mut dyn IPayloadContext)->Result<(),String> {
    if (view.tag_kind,view.end)!=(10,0){return Err("Unsupported notebook payload".into())}
    let client=context.client_host().map_err(|e|format!("{e:?}"))?;
    if client.mod_screen_open(OWNER) {
        crate::guidebook::reset();
        crate::auto_dialer::reset();
        crate::gdo::reset();
        OPENED.store(true, Ordering::Relaxed);
    }
    Ok(())
}

pub(crate) fn reset() {
    OPENED.store(false, Ordering::Relaxed);
}

pub(crate) fn client_tick(host: &dyn ClientHost) {
    if host.mod_screen() != Some(OWNER) {
        reset();
    }
}

fn active(host: &dyn ClientHost) -> bool {
    OPENED.load(Ordering::Relaxed) && host.mod_screen() == Some(OWNER)
}

pub(crate) fn blur(host: &dyn ClientHost, event: &mut MenuBackgroundEvent<'_>) {
    if active(host) && event.radius.is_none() {
        let radius = host.menu_blur_radius();
        if radius >= 1.0 {
            *event.radius = Some(radius);
        }
    }
}

pub(crate) fn render(host: &dyn ClientHost, event: &mut ScreenRenderPostEvent<'_>) -> bool {
    if event.screen.id != "mod" || !active(host) {
        return false;
    }
    let [width, height] = event.draw.size();
    event.draw.draw_menu_background([0.0, 0.0, width, height], true);
    true
}
