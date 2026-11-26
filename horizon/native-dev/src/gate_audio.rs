use std::collections::BTreeMap;
use std::sync::{Arc, Mutex};

use mod_api::{BlockEntityRef, ClientHost, Compound, SoundPlay, SoundRef, SoundSource};

use crate::dial_animation::{DialAnimation, Disconnect};
use crate::milky_way::Pos;
use crate::milky_way_generated::{
    CHEVRON_INCOMING_SOUND, CHEVRON_INCOMING_VOLUME, CHEVRON_LOCK_SOUND, CHEVRON_VOLUME,
    RING_FADE_TICKS, RING_LOOP_SOUND, RING_LOOP_VOLUME, RING_START_SOUND, RING_START_VOLUME,
    RING_STOP_SOUND, RING_STOP_VOLUME, WORMHOLE_CLOSE_SOUND, WORMHOLE_CLOSE_VOLUME,
    WORMHOLE_IDLE_FADE_TICKS, WORMHOLE_IDLE_SOUND, WORMHOLE_IDLE_VOLUME, WORMHOLE_OPEN_SOUND,
    WORMHOLE_OPEN_VOLUME,
};

// Allow a small clock correction or a late first update without replaying old cues.
#[path="universe_sound.rs"] pub(crate) mod universe_sound;
const CUE_LOOKBACK: i64 = 3;
pub(crate) const CLOSE_CUE_WINDOW:usize=CUE_LOOKBACK as usize+1;

#[derive(Clone, Default)]
pub(crate) struct GateAudio(Arc<Mutex<BTreeMap<Pos, Playing>>>);

struct Playing {
    entity: BlockEntityRef,
    started_at: i64,
    last_tick: i64,
    ring_loop: Option<(usize, SoundRef)>,
    opening: Option<SoundRef>,
    idle: Option<SoundRef>,
    closing: Option<(i64, Option<SoundRef>)>,
}

impl Playing {
    fn new(entity: BlockEntityRef, started_at: i64, last_tick: i64) -> Self {
        Self {
            entity, started_at, last_tick, ring_loop: None, opening: None, idle: None, closing: None,
        }
    }

    fn stop_loop(&mut self, host: &dyn ClientHost) {
        if let Some((_, sound)) = self.ring_loop.take() {
            let _ = sound.stop(host);
        }
    }

    fn cancel(&mut self, host: &dyn ClientHost) {
        self.stop_loop(host);
        if let Some(sound) = self.opening.take() {
            let _ = sound.stop(host);
        }
        if let Some(sound) = self.idle.take() {
            let _ = sound.stop(host);
        }
        if let Some((_, Some(sound))) = self.closing.take() {
            let _ = sound.stop(host);
        }
    }
}

impl GateAudio {
    pub(crate) fn tick(
        &self,
        host: &dyn ClientHost,
        entity: BlockEntityRef,
        pos: Pos,
        nbt: &Compound,
        connected: bool,
        at: [f64; 3],
        family: Option<(&[&str;5],&[Option<&str>;3],usize,Option<&universe_sound::Profile>)>,
    ) {
        let [startup,rotating,stop]=family.map_or([Some(RING_START_SOUND),Some(RING_LOOP_SOUND),Some(RING_STOP_SOUND)], |(_,cues,_,_)|*cues);
        let [open,idle,close,lock,incoming]=family.map(|(sounds,_,_,_)|*sounds).unwrap_or([
            WORMHOLE_OPEN_SOUND,WORMHOLE_IDLE_SOUND,WORMHOLE_CLOSE_SOUND,CHEVRON_LOCK_SOUND,CHEVRON_INCOMING_SOUND,
        ]);
        let Ok(mut active) = self.0.lock() else { return };
        let Some(now) = entity.level(host).and_then(|level| level.game_time(host)) else { return };
        let own_sound=family.and_then(|(_,cues,_,specific)|specific.map(|spec|(spec,cues)));
        universe_sound::tick(host,entity,pos,at,nbt,own_sound.map(|(s,_)|s),&[startup,rotating,stop],now);
        if active.get(&pos).is_some_and(|playing| playing.entity != entity)
            && let Some(mut previous) = active.remove(&pos)
        {
            previous.cancel(host);
        }
        if !connected {
            if let Some(closing) = Disconnect::from_nbt(nbt) {
                if family.map_or_else(|| closing.active_at(now), |(_,_,ticks,_)| usize::try_from(now.saturating_sub(closing.started)).is_ok_and(|t|t<ticks)) {
                    let was_present = active.contains_key(&pos);
                    let playing = active.entry(pos).or_insert_with(|| Playing::new(entity, now, now));
                    if !playing.closing.is_some_and(|(started, _)| started == closing.started) {
                        playing.stop_loop(host);
                        if let Some(sound) = playing.opening.take() {
                            let _ = sound.stop(host);
                        }
                        if let Some(idle) = playing.idle {
                            let _ = idle.fade(host, 0., WORMHOLE_IDLE_FADE_TICKS);
                        }
                        let cue = if was_present || now.saturating_sub(closing.started) <= CUE_LOOKBACK {
                            one_shot(host, close, at, WORMHOLE_CLOSE_VOLUME)
                        } else {
                            None
                        };
                        playing.closing = Some((closing.started, cue));
                    }
                    return;
                }
                if now < closing.started {
                    return;
                }
                if let Some(playing) = active.get_mut(&pos) {
                    // At the natural end, let the closing sample finish.
                    playing.closing = None;
                }
            }
            if let Some(mut playing) = active.remove(&pos) {
                playing.cancel(host);
            }
            return;
        }
        let Some(animation) = DialAnimation::from_nbt(nbt) else {
            if let Some(mut playing) = active.remove(&pos) {
                playing.cancel(host);
            }
            return;
        };
        let started_at = animation.started_at();
        if active.get(&pos).is_some_and(|p| p.started_at != started_at || p.closing.is_some()) {
            if let Some(mut previous) = active.remove(&pos) {
                previous.cancel(host);
            }
        }
        let floor = now.saturating_sub(CUE_LOOKBACK);
        let playing = active.entry(pos).or_insert_with(|| Playing::new(entity, started_at, floor));
        if now >= animation.ready_at() {
            playing.stop_loop(host);
            if playing.idle.is_none() {
                playing.idle = start_loop(host, idle, at, WORMHOLE_IDLE_VOLUME, WORMHOLE_IDLE_FADE_TICKS);
            }
            playing.last_tick = now;
            return;
        }
        if now <= playing.last_tick {
            return;
        }
        let previous_tick = playing.last_tick.max(floor);
        let mut previous = animation.audio_frame(previous_tick);
        let mut current = animation.audio_frame(now);
        if own_sound.is_some(){previous.spin=None;current.spin=None;}
        if rotating.is_some() && current.spin.is_none() && animation.audio_frame(playing.last_tick).spin.is_some() {
            if let Some((_, sound)) = playing.ring_loop {
                let _ = sound.fade(host, 0., RING_FADE_TICKS);
            }
        }
        if previous.spin != current.spin {
            if previous.spin.is_some() && let Some(id)=stop {
                let _ = one_shot(host, id, at, RING_STOP_VOLUME);
            }
            if current.spin.is_some() && let Some(id)=startup {
                let _ = one_shot(host, id, at, RING_START_VOLUME);
            }
        }
        if let Some(id)=rotating && let Some(step) = current.spin {
            if playing.ring_loop.is_none_or(|(loop_step, _)| loop_step != step) {
                playing.stop_loop(host);
                if let Some(sound) = start_loop(host, id, at, RING_LOOP_VOLUME, RING_FADE_TICKS) {
                    playing.ring_loop = Some((step, sound));
                }
            }
        }
        if current.locks > previous.locks && own_sound.is_none() && !animation.instant_outgoing() {
            let (id, volume) = if animation.outgoing() {
                (lock, CHEVRON_VOLUME)
            } else {
                (incoming, CHEVRON_INCOMING_VOLUME)
            };
            let chevron=crate::milky_way_generated::CHEVRON_ORDERS[animation.symbols().len()-7].get(current.locks as usize-1);
            let film=crate::milky_way::family_portal::milky_body(nbt);
            let id=film.zip(chevron).map_or(id,|(b,i)|b.film.cues[usize::from(!animation.outgoing())][*i]);
            let _ = one_shot(host, id, at, volume);
        }
        let opening_at = animation.opening_sound_at();
        if previous_tick < opening_at && opening_at <= now {
            playing.opening = one_shot(host, open, at, WORMHOLE_OPEN_VOLUME);
        }
        playing.last_tick = now;
    }

    pub(crate) fn remove_unloaded(&self, host: &dyn ClientHost) {
        universe_sound::prune(host);
        crate::milky_way::stability::prune(host);
        if let Ok(mut active) = self.0.lock() {
            active.retain(|_, playing| {
                if playing.entity.position(host).is_some() {
                    return true;
                }
                playing.cancel(host);
                false
            });
        }
    }
}

fn one_shot(host: &dyn ClientHost, id: &str, at: [f64; 3], volume: f32) -> Option<SoundRef> {
    host.play_local_sound(&SoundPlay::at(id, SoundSource::Blocks, at).with_volume(volume), 0)
}

fn start_loop(
    host: &dyn ClientHost, id: &str, at: [f64; 3], volume: f32, fade_ticks: u32,
) -> Option<SoundRef> {
    let request = SoundPlay::at(id, SoundSource::Blocks, at).with_volume(0.).looping(0);
    let sound = host.play_local_sound(&request, 0)?;
    let _ = sound.fade(host, volume, fade_ticks);
    Some(sound)
}
