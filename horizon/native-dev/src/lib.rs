use mod_api::{
    self, BlockChangedEvent, ClientHost, ClientTickPostEvent, Command, CommandArgumentValue, Flow,
    Hooks, HostSide, LevelHost,
    LevelSaveEvent, LevelTickPostEvent, MenuClickedEvent, MenuClosedEvent, PlayerLoggedInEvent, RegisterCommandsEvent,
    Registrar, RegistrationContext, RightClickBlockEvent, RunModCommandEvent, ScreenKeyPressedPreEvent,
    ScreenMouseButtonPressedPreEvent, ScreenRenderPreEvent, ClientTickPreEvent, ServerHost,
    ServerStartedEvent, ServerStoppedEvent, TabCompleteEvent, Text,
};
use std::sync::atomic::{AtomicBool, Ordering};

#[allow(warnings)]
#[path = "address_rules.rs"]
mod generated;

#[allow(warnings)]
mod address_generation_rules;

#[allow(warnings)]
mod connection_rules;
#[allow(warnings)]
mod gate_variant_rules;
mod advancement_triggers_generated;
mod commands_generated;
mod cable_models;

#[allow(warnings)]
mod crystal_effect_rules;

#[allow(warnings)]
mod dhd_rules;

#[allow(dead_code)]
mod address;
mod crystal_memory;
mod cartouche_addresses;
mod crystal_computer;
mod crystal_computer_ui;
mod symbol_paper;
mod gravers;
mod crystal_programming_generated;
mod dhd;
mod dhd_crystals;
mod dhd_crystals_generated;
mod dhd_screen;
mod dhd_ui_generated;
mod dial_animation;
mod dimension_commands;
mod energy;
mod common_config;
mod crystal_settings;
mod creative_tabs;
mod energy_items;
mod gate_audio;
mod gate_break_protection;
mod gate_loading;
mod gate_preload;
mod gate_registry;
mod generated_gate_links;
mod generated_gate_structures;
mod machines;
mod matok;
mod milky_way;
mod milky_way_generated;
mod fire_pits;
mod unity_growth;
mod parent_gravity;
mod naquadah_generators;
mod secret_switches;
mod explosive_ores;
mod item_hints_generated;
mod kara_kesh;
mod trinium_arrow;
mod goauld_item;
mod personal_shield;
mod vial_display;
mod copper_tools;
mod pillar_lamps;
mod pillar_lamps_generated;
mod retaining_recipes;
#[allow(warnings)]
mod staff_weapon_rules;
mod transport_rings_generated;
mod ring_travel;
mod ring_route;
mod ring_energy;
mod ring_remote;
mod transporter;
mod travel_advancements;
#[allow(warnings)]
mod transporter_rules;
mod universe;
mod villager_professions;
mod treasure_maps;
mod gene_detector;
mod gate_lightning;
mod pda;
mod guidebook;
mod transceiver;
mod gdo;
mod notebook;
mod protected_explosions;
mod debug_command;
mod protected_commands;
mod gate_admin;
mod auto_dialer;
mod universe_chevron;
mod ata;
mod wormhole;
mod transit_entities;
mod worldgen_generated;
#[allow(warnings)]
mod wormhole_rules;

#[derive(Default)]
struct StargateJourneyDev {
    gates: milky_way::Cleanup,
    dialling: std::sync::Arc<dhd::Dialling>,
    dhd_screen: dhd_screen::DhdScreen,
    audio: gate_audio::GateAudio,
    lightning: gate_lightning::Strikes,
    space_locations_dirty: AtomicBool,
    server_ready: AtomicBool,
}

impl StargateJourneyDev {
    fn refresh_space_locations_on_tick(&self, phase: mod_api::ServerTickPhase, refresh: impl FnOnce()) {
        if matches!(phase, mod_api::ServerTickPhase::ServerTickStart { .. })
            && self.space_locations_dirty.swap(false, Ordering::AcqRel)
        {
            refresh();
        }
    }

    fn while_stopping_ready_server(&self, cleanup: impl FnOnce()) {
        if self.server_ready.swap(false, Ordering::AcqRel) {
            cleanup();
        }
    }
}

#[cfg(test)]
mod registration_tests {
    #[test]
    fn horizon_admits_all_native_parts() {
        use mod_api::{ModEntry, PackageInfo, PackageKind, Side};

        const MOD_ID: &str = "stargatejourney_dev";
        let packages = [PackageInfo::new(
            MOD_ID.into(),
            "0.0.0".into(),
            PackageKind::Code,
            Side::Both,
            vec![MOD_ID.into(), "sgjourney".into()],
            vec![],
        )];
        mod_api::__private::install_packages(&packages, &[]);
        let mods = [ModEntry::new(MOD_ID, Box::new(super::StargateJourneyDev::default()))];
        let rules = mod_api::__private::RuleSchema {
            category: &|_| false,
            position: &|_| None,
            rule_count: 0,
        };
        if let Err(refusals) = mod_api::__private::install_parts(&mods, &rules, |_| true) {
            panic!("Horizon refused StargateJourney parts:\n{}", refusals.join("\n"));
        }
    }
}

#[cfg(test)]
mod lifecycle_tests {
    use super::*;
    use mod_api::prelude::*;
    use mod_api::{Identifier, ItemKey, TagKey, Tags, TagsUpdateCause, TagsUpdatedEvent};
    use mod_api::ServerTickPhase::{ServerTickEnd, ServerTickStart};

    struct ReloadTables;

    impl Tags for ReloadTables {
        fn key(&self, _: &Identifier) -> Option<TagKey> { None }
    }

    impl TagsHost for ReloadTables {
        fn tags(&self) -> &dyn Tags { self }
    }

    impl ItemsHost for ReloadTables {
        fn item_key(&self, _: &Identifier) -> Option<ItemKey> { None }
    }

    // Unimplemented methods use the SDK's phase-aware defaults.
    macro_rules! unavailable_services {
        ($($service:ident),+ $(,)?) => { $(impl $service for ReloadTables {})+ };
    }

    unavailable_services!(
        BlockEntitiesHost, BlockStatesHost, ClientViewHost, ConfigHost, EntitiesHost, FluidsHost,
        ItemEntitiesHost, KeysHost, LevelsHost, LivingHost, MathHost, MobsHost, ModStateHost,
        PayloadTokensHost, PlayersHost, RecipePropertiesHost, RecipesHost, ResourcesHost, TextHost,
        AdvancementsServerHost, BlockEntitiesServerHost, BlockStatesServerHost, BossBarsServerHost,
        ConfigServerHost, DisplaysServerHost, EntitiesServerHost, ItemsServerHost, MenusServerHost,
        MerchantsServerHost, MinecartsServerHost, MobsServerHost, ModEnchantmentsServerHost,
        ModStateServerHost, NetworkServerHost, PlayersServerHost, ProjectilesServerHost,
        ServicesServerHost, WorldEditServerHost,
    );
    impl mod_api::Host for ReloadTables {}
    impl mod_api::ServerHost for ReloadTables {}

    #[test]
    fn reload_marks_locations_dirty_and_refreshes_once_at_server_tick_start() {
        let mod_state = StargateJourneyDev::default();
        let mut refreshed = 0;
        mod_state.refresh_space_locations_on_tick(ServerTickStart { world_running: true }, || {
            panic!("refresh without a tag update");
        });
        {
            use mod_vocab::__private::{ModPhase, PhaseOwner};

            mod_api::__private::initialize().expect("pinned SDK test backend");
            let _phase = PhaseOwner::scope(ModPhase::Reloading);
            let mut host = ReloadTables;
            let original = std::panic::catch_unwind(|| { host.levels(); })
                .expect_err("the previous hook cannot read levels during reload");
            let message = original.downcast_ref::<String>().map(String::as_str)
                .or_else(|| original.downcast_ref::<&str>().copied()).unwrap_or_default();
            assert!(message.contains("levels") && message.contains("Reloading"), "{message}");
            for reload in [false, true] {
                let mut event = TagsUpdatedEvent { cause: TagsUpdateCause::ServerDataLoad { reload } };
                mod_state.tags_updated(HostSide::Server(&mut host), &mut event);
            }
        }
        mod_state.refresh_space_locations_on_tick(ServerTickEnd { world_running: true }, || {
            panic!("refresh belongs before the levels tick");
        });
        mod_state.refresh_space_locations_on_tick(ServerTickStart { world_running: false }, || {
            refreshed += 1;
        });
        mod_state.refresh_space_locations_on_tick(ServerTickStart { world_running: true }, || {
            refreshed += 1;
        });
        assert_eq!(refreshed, 1);
    }

    #[test]
    fn failed_open_does_not_touch_the_world_and_normal_shutdown_cleans_it_once() {
        let mod_state = StargateJourneyDev::default();
        mod_state.while_stopping_ready_server(|| panic!("the failed opening has no world"));
        mod_state.server_ready.store(true, Ordering::Release);
        let mut cleanup_count = 0;
        mod_state.while_stopping_ready_server(|| cleanup_count += 1);
        mod_state.while_stopping_ready_server(|| cleanup_count += 1);
        assert_eq!(cleanup_count, 1);
    }
}

fn address_feedback(input: &str) -> String {
    match address::Address::parse(input) {
        Ok(address) if address.can_be_dialed() => {
            format!("StargateJourney Dev: {address} can be dialed.")
        }
        Ok(address) => format!("StargateJourney Dev: {address} cannot be dialed."),
        Err(error) => format!("StargateJourney Dev: invalid address: {error}"),
    }
}

#[mod_api::horizon_mod]
impl Hooks for StargateJourneyDev {
    fn lightning_strike(&self, host: &mut dyn ServerHost, event: &mut mod_api::LightningStrikeEvent<'_>) -> Flow {
        self.lightning.starting(host, event);
        Flow::Continue
    }

    fn vanilla_game_event(&self, host: &mut dyn ServerHost, event: &mut mod_api::VanillaGameEventEvent<'_>) -> Flow {
        self.lightning.confirmed(host, event);
        Flow::Continue
    }

    fn entity_tick_listened(&self, host: &mut dyn ServerHost, event: &mut mod_api::EntityTickListenedEvent) {
        if parent_gravity::active(host.dimension()) { event.listened = true; }
    }

    fn entity_tick_pre(&self, host: &mut dyn ServerHost, event: &mut mod_api::EntityTickPreEvent<'_>) -> Flow {
        parent_gravity::entity(host, event);
        Flow::Continue
    }

    fn player_tick_pre(&self, host: HostSide<'_>, event: &mut mod_api::PlayerTickPreEvent) {
        if let HostSide::Server(host) = host { parent_gravity::player(host, event.player); }
    }

    fn hears_projectile_impacts(&self, _: &dyn mod_api::Host, event: &mut mod_api::HearsProjectileImpactsEvent) {
        event.hears = true;
    }

    fn projectile_impact(&self, host: &mut dyn ServerHost, event: &mut mod_api::ProjectileImpactEvent<'_>) -> Flow {
        if event.entity.is_none() { return trinium_arrow::impact(host,event); }
        personal_shield::impact(host, event)
    }

    fn item_tooltip(&self, host: &dyn ClientHost, event: &mut mod_api::ItemTooltipEvent<'_>) {
        naquadah_generators::tooltip(host,event);
        item_hints_generated::gate_address_tooltip(host, event);
        for &(key, color, italic, timer) in item_hints_generated::rows(&event.stack.item().id(host)) {
            let mut line = Text::translate(key, vec![]);
            line.style.italic = Some(italic);
            if let Some((separator, ticks)) = timer {
                let duration = milky_way::iris::screen::time(i64::from(ticks));
                line.children.push(Text::literal(format!("{separator}{duration}")));
            }
            event.lines.push((line, color));
        }
    }

    fn standalone_models(&self, _: &RegistrationContext, event: &mut mod_api::StandaloneModelsEvent<'_>) {
        matok::plasma::standalone_models(event);
        milky_way::client_views::standalone(event);
    }

    fn model_baking_completed(&self, host: &mut dyn ClientHost, _: &mut mod_api::ModelBakingCompletedEvent) {
        matok::plasma::model_baking_completed(host);
        milky_way::client_views::baked(host);
    }

    fn submit_custom_geometry(&self, host: &dyn ClientHost, event: &mut mod_api::SubmitCustomGeometryEvent<'_>) {
        matok::plasma::submit_custom_geometry(host, event);
    }

    fn component_types(&self, _: &RegistrationContext, event: &mut mod_api::ComponentTypesEvent<'_>) {
        event.types.push(dhd_crystals_generated::FREQUENCY_COMPONENT.to_owned());
        event.types.push(crystal_memory::COMPONENT.to_owned());
        event.types.extend([milky_way::iris::source::IRIS_DURABILITY.to_owned(),milky_way::iris::source::IRIS_TEXTURE.to_owned()]);
        event.types.push(ring_remote::original::INDEX.to_owned());
        event.types.extend([symbol_paper::original::ORIGIN.to_owned(), symbol_paper::original::SYMBOLS.to_owned()]);
        energy_items::component_types(event);
        machines::component_types(event);
        naquadah_generators::components(event);
        matok::component_types(event);
        kara_kesh::components(event);
        gdo::components(event);
        auto_dialer::components(event);
        ata::components(event);
        goauld_item::components(event);
        treasure_maps::components(event);
        retaining_recipes::component_types(event);
    }

    fn build_creative_mode_tab_contents(
        &self,
        host: &mut dyn ClientHost,
        event: &mut mod_api::BuildCreativeModeTabContentsEvent<'_>,
    ) {
        creative_tabs::build(host, event);
        guidebook::creative(host,event);
    }

    fn add_client_reload_listeners(&self,_:&dyn mod_api::ClientHost,event:&mut mod_api::AddClientReloadListenersEvent<'_>){
        milky_way::variants::reload::register(event);
        symbol_paper::origin_pack::register(event);
        symbol_paper::symbols_pack::register(event);
    }

    fn add_server_reload_listeners(&self,_:&dyn mod_api::Host,event:&mut mod_api::AddServerReloadListenersEvent<'_>){
        gravers::engraving::generation::reload::register(event);
        unity_growth::register_reload(event);
    }

    fn add_pack_finders(&self, _: HostSide<'_>, event: &mut mod_api::AddPackFindersEvent<'_>) {
        let kind = mod_api::PackType::ServerData;
        if event.packs.pack_type() != kind {
            return;
        }
        let location = mod_api::Identifier::parse("stargatejourney_dev:assets/sgjourney/datapacks/worldgen")
            .expect("valid bundled Stargate Journey data pack location");
        let mut pack = mod_api::PackRegistration::new(location, kind, Text::literal("Stargate Journey World Generation"));
        pack.always_active = true;
        pack.position = mod_api::PackPosition::Bottom;
        if let Err(error) = event.packs.add_pack_finders(pack) {
            eprintln!("Stargate Journey world generation pack could not be registered: {error}");
        }
    }

    fn validate_tickets(&self, _: &mut dyn ServerHost, event: &mut mod_api::ValidateTicketsEvent<'_>) {
        ring_route::loading::validate(event);
        gate_loading::validate(event);
        gate_preload::validate(event);
        transceiver::validate(event);
        ring_remote::discovery::validate(event);
    }

    fn register(&self, registrar: &mut dyn Registrar, _: &RegistrationContext) {
        ring_route::loading::register(registrar);
        gate_loading::register(registrar);
        gate_admin::register_types(registrar);
        gate_preload::register(registrar);
        milky_way::register(
            registrar, self.dialling.connections.clone(), self.audio.clone(), self.dialling.registry.clone(),
        );
        crystal_computer::register(registrar);
        symbol_paper::register(registrar);
        gene_detector::register(registrar);
        pda::register(registrar,self.dialling.clone());
        milky_way::iris::register(registrar,self.dialling.clone());
        gravers::register(registrar, self.dialling.registry.clone());
        ring_remote::register(registrar);
        item_hints_generated::register_gate_address_setting(registrar);
        dhd_crystals::register(registrar);
        generated_gate_structures::register(registrar);
        energy_items::register(registrar);
        energy::world::register(registrar);
        crystal_settings::register(registrar);
        personal_shield::register(registrar);
        machines::register(registrar);
        naquadah_generators::register(registrar);
        matok::register(registrar);
        kara_kesh::register(registrar);
        goauld_item::register(registrar);
        treasure_maps::register(registrar);
        retaining_recipes::register(registrar);
        fire_pits::register(registrar);
        unity_growth::register(registrar);
        secret_switches::register(registrar);
        explosive_ores::register(registrar);
        pillar_lamps::register(registrar);
        copper_tools::register(registrar);
        cable_models::register(registrar);
        transit_entities::register_stats(registrar);
        transporter::register(registrar);
        transceiver::register(registrar);
        gdo::register(registrar);
        notebook::register(registrar);
        auto_dialer::register(registrar);
        universe_chevron::register(registrar);
        ata::register(registrar);
    }

    fn tags_updated(&self, host: HostSide<'_>, event: &mut mod_api::TagsUpdatedEvent) {
        if event.cause.should_update_static_data() && matches!(&host, HostSide::Server(_)) {
            machines::invalidate_recipes();
            // Horizon dispatches this notice in Reloading, where levels() is unavailable.
            self.space_locations_dirty.store(true, Ordering::Release);
        }
        retaining_recipes::tags_updated(host, event);
    }

    fn client_tick_post(&self, host: &mut dyn ClientHost, _: &mut ClientTickPostEvent) {
        self.audio.remove_unloaded(host);
        transporter::panel::client_tick(host);
        notebook::client_tick(host);
        if host.local_player().is_none() {
            energy::world::clear_client();
            energy_items::zpm_settings::clear_client();
            crystal_settings::clear_client();
            creative_tabs::clear_client();
            personal_shield::clear_client();
            naquadah_generators::settings::clear_client();
            machines::battery::settings::clear_client();
            dhd::gate_policy::clear_client();
        }
    }

    fn client_tick_pre(&self, host: &mut dyn ClientHost, _: &mut ClientTickPreEvent) {
        milky_way::iris::screen::tick(host);
        gravers::engraving::ui::tick(host);
        crystal_computer_ui::tick(host);
        transceiver::client_tick(host);
        gdo::client_tick(host);
        auto_dialer::tick(host);
        self.dhd_screen.tick(host);
    }

    fn screen_render_pre(&self, host: &dyn ClientHost, event: &mut ScreenRenderPreEvent<'_>) -> Flow {
        if matches!(gravers::engraving::ui::render(host,event), Flow::Cancel) {return Flow::Cancel}
        if matches!(symbol_paper::render(host, event), Flow::Cancel) {return Flow::Cancel}
        if matches!(crystal_computer_ui::render(host, event), Flow::Cancel) { return Flow::Cancel; }
        self.dhd_screen.render(host, event)
    }

    fn screen_mouse_button_pressed_pre(
        &self, host: &dyn ClientHost, event: &mut ScreenMouseButtonPressedPreEvent<'_>,
    ) -> Flow {
        if matches!(auto_dialer::mouse(host,event),Flow::Cancel){return Flow::Cancel}
        if matches!(gdo::mouse(host,event),Flow::Cancel){return Flow::Cancel}
        if matches!(guidebook::mouse(host,event),Flow::Cancel){return Flow::Cancel}
        if matches!(milky_way::iris::screen::mouse(host,event),Flow::Cancel){return Flow::Cancel}
        if matches!(gravers::engraving::ui::mouse(host,event), Flow::Cancel) {return Flow::Cancel}
        if symbol_paper::active(host,event.screen.id) {return Flow::Cancel}
        if matches!(crystal_computer_ui::mouse_pressed(host, event), Flow::Cancel) { return Flow::Cancel; }
        self.dhd_screen.mouse_pressed(host, event)
    }

    fn screen_key_pressed_pre(&self, host: &dyn ClientHost, event: &mut ScreenKeyPressedPreEvent<'_>) -> Flow {
        if matches!(auto_dialer::key(host,event),Flow::Cancel){return Flow::Cancel}
        if matches!(gdo::key(host,event),Flow::Cancel){return Flow::Cancel}
        if matches!(guidebook::key(host,event),Flow::Cancel){return Flow::Cancel}
        if matches!(transceiver::key(host,event),Flow::Cancel){return Flow::Cancel}
        if matches!(milky_way::iris::screen::key(host,event),Flow::Cancel){return Flow::Cancel}
        if matches!(gravers::engraving::ui::key(host,event), Flow::Cancel) {return Flow::Cancel}
        if matches!(crystal_computer_ui::key_pressed(host, event), Flow::Cancel) { return Flow::Cancel; }
        self.dhd_screen.key_pressed(host, event)
    }

    fn screen_char_typed_pre(&self, host: &dyn ClientHost, event: &mut mod_api::ScreenCharTypedPreEvent<'_>) -> Flow {
        if matches!(auto_dialer::character(host,event),Flow::Cancel){return Flow::Cancel}
        if matches!(milky_way::iris::screen::character(host,event),Flow::Cancel){return Flow::Cancel}
        if matches!(gravers::engraving::ui::character(host,event), Flow::Cancel) {return Flow::Cancel}
        crystal_computer_ui::char_typed(host, event)
    }

    fn item_stacked_on_other(&self, _: &dyn mod_api::LoopContext, event: &mut mod_api::ItemStackedOnOtherEvent<'_, '_>) -> Flow {
        crystal_computer::stacked(event)
    }

    fn player_destroyed_block(&self, host: &mut dyn ServerHost, event: &mut mod_api::PlayerDestroyedBlockEvent) {
        milky_way::families::harvested(host,event);
        milky_way::recovery::removed(host, event);
        milky_way::iris::harvest(host,event);
    }

    fn block_drops(&self, level: &dyn LevelHost, event: &mut mod_api::BlockDropsEvent<'_>) -> Flow {
        milky_way::families::drops(level,event);
        machines::harvest::drops(level, event);
        gravers::engraving::blocks::drops(level, event);
        milky_way::recovery::drops(level, event)
    }

    fn block_changed(&self, level: &dyn LevelHost, event: &mut BlockChangedEvent) {
        transporter::panel::changed(level,event);
        milky_way::families::changed(level,event,&self.dialling.registry);
        self.gates.changed(level, event, &self.dialling.registry);
        universe_chevron::changed(level,event);
        milky_way::iris::changed(level,event);
        gravers::engraving::blocks::changed(level, event);
    }

    fn player_break_speed(&self, host: HostSide<'_>, event: &mut mod_api::PlayerBreakSpeedEvent) -> Flow {
        gate_break_protection::speed(host, event)
    }

    fn level_tick_post(&self, host: HostSide<'_>, event: &mut LevelTickPostEvent) {
        if let HostSide::Server(host) = host {
            explosive_ores::flush(host,event.level);
            universe_chevron::tick(host,event.level);
            milky_way::families::tick(host,event.level,&self.dialling.registry);
            self.gates.tick(host, event.level);
            milky_way::iris::cleanup(host,event.level);
            self.dialling.registry.reconcile(host, event.level);
            dhd_crystals::tick(host, event.level, &self.dialling.registry);
            self.dialling.tick(host, event.level);
            ring_travel::tick(host,event.level,&self.dialling.travel.advancements);
            cable_models::tick(host,event.level);
            machines::tick(host, event.level);
            transceiver::tick(host, event.level);
            gene_detector::tick(host,event.level);
            gravers::engraving::blocks::tick(host, event.level);
            matok::plasma::tick(host, event.level);
        }
    }

    fn explosion_start(&self,host:&mut dyn ServerHost,e:&mut mod_api::ExplosionStartEvent<'_>)->Flow{
        explosive_ores::start(host,e);Flow::Continue
    }
    fn explosion_detonate(&self,host:&mut dyn ServerHost,e:&mut mod_api::ExplosionDetonateEvent<'_>){
        explosive_ores::detonate(host,e);
    }

    fn loot_function(&self, event: &mut mod_api::LootFunctionEvent<'_>) {
        treasure_maps::stamp(event);
    }
    fn register_villager_professions(&self,_:&RegistrationContext,event:&mut mod_api::RegisterVillagerProfessionsEvent<'_>){
        villager_professions::register(event);
    }

    fn level_load(&self,host:&mut dyn ServerHost,event:&mut mod_api::LevelLoadEvent<'_>){
        gate_preload::enqueue(host, event.dimension);
        unity_growth::update(host, event.dimension);
    }
    fn level_unload(&self,host:&mut dyn ServerHost,event:&mut mod_api::LevelUnloadEvent<'_>){
        self.dialling.clear_searches(host,Some(event.dimension));
        gate_preload::unload(host,event.dimension);
        transceiver::unload(host,event.dimension);
        universe_chevron::unload(event.dimension);
        ring_remote::discovery::unload(host,Some(event.dimension));
        ring_route::coordinates::unload(host,event.dimension);
    }
    fn server_tick(&self,host:&mut dyn ServerHost,event:&mut mod_api::ServerTickEvent<'_>){
        self.refresh_space_locations_on_tick(event.phase, || unity_growth::refresh(host));
        self.dialling.observe_server_tick(event.context.tick);
        if matches!(event.phase,mod_api::ServerTickPhase::ServerTickEnd{world_running:true}){
            gate_preload::tick(host,&self.dialling.registry);
            transceiver::server_tick(host,&self.dialling);
            ring_remote::discovery::tick(host);
        }
    }

    fn server_started(&self, host: &mut dyn ServerHost, _: &mut ServerStartedEvent) {
        universe::load(host);
        dhd::load_config(host);
        energy::world::load(host);
        energy_items::zpm_settings::load(host);
        cable_models::load_config(host);
        crystal_settings::load(host);
        transceiver::load_config(host);
        personal_shield::load(host);
        pda::hosts::load(host);
        protected_explosions::load(host);
        ata::settings::load(host);
        naquadah_generators::settings::load(host);
        machines::battery::settings::load(host);
        self.space_locations_dirty.store(false, Ordering::Release);
        unity_growth::refresh(host);
        self.dialling.registry.load(host);
        self.dialling.connections.load_active(host,&self.dialling.registry);
        gate_preload::startup(host);
        ring_route::identity::load(host);
        self.server_ready.store(true, Ordering::Release);
    }

    fn level_save(&self, host: &mut dyn ServerHost, _: &mut LevelSaveEvent) {
        self.dialling.registry.save(host);
        self.dialling.connections.save_active(host);
        ring_route::identity::save(host);
    }

    fn server_stopping(&self, host: &mut dyn ServerHost, _: &mut mod_api::ServerStoppingEvent) {
        // A failed opening can reach this hook before server_started.
        self.while_stopping_ready_server(|| {
            self.dialling.connections.save_active(host);
            self.dialling.clear_searches(host, None);
            ring_remote::discovery::unload(host, None);
            gate_loading::shutdown(host);
            transceiver::release_tickets(host);
        });
    }

    fn server_stopped(&self, _: &mut dyn ServerHost, _: &mut ServerStoppedEvent) {
        self.server_ready.store(false, Ordering::Release);
        self.space_locations_dirty.store(false, Ordering::Release);
        gene_detector::stopped();
        ring_remote::discovery::clear();
        milky_way::iris::comparator::clear();
        milky_way::iris::screen::clear();
        explosive_ores::clear();
        gravers::engraving::clear();
        gravers::engraving::blocks::clear();
        cable_models::clear();
        crystal_computer::clear();
        milky_way::families::clear();
        self.gates.clear();
        self.dialling.clear();
        gate_loading::clear();
        gate_preload::shutdown();
        transceiver::clear();
        universe::clear();
        energy::world::stop();
        energy_items::zpm_settings::stop();
        naquadah_generators::settings::stop();
        machines::battery::settings::stop();
        unity_growth::clear();
        self.dialling.registry.clear();
        ring_route::clear();
        ring_travel::clear();
        dhd_crystals::clear();
        machines::clear();
        matok::plasma::clear();
    }

    fn entity_place(&self, host: &mut dyn ServerHost, event: &mut mod_api::EntityPlaceEvent) -> Flow {
        if !transporter::panel::physical::permits(host,event) { return Flow::Cancel }
        if !universe_chevron::permits(host,event){return Flow::Cancel}
        if !fire_pits::permits_placement(host, event) { return Flow::Cancel }
        if matches!(gravers::engraving::blocks::preflight(host, event), Flow::Cancel) {
            return Flow::Cancel;
        }
        if matches!(milky_way::families::preflight(host,event),Flow::Cancel){return Flow::Cancel}
        milky_way::preflight(host, event)
    }

    fn right_click_item(&self, host:HostSide<'_>, event:&mut mod_api::RightClickItemEvent<'_>)->Flow{
        guidebook::open(host,event)
    }

    fn screen_render_post(&self,host:&dyn ClientHost,event:&mut mod_api::ScreenRenderPostEvent<'_>){
        if !notebook::render(host,event) && !auto_dialer::render(host,event) && !gdo::render(host,event){
            guidebook::render(host,event);
        }
    }

    fn menu_background(&self, host: &dyn ClientHost, event: &mut mod_api::MenuBackgroundEvent<'_>) {
        notebook::blur(host, event);
    }

    fn right_click_block(&self, host: HostSide<'_>, event: &mut RightClickBlockEvent<'_>) -> Flow {
        self.dialling.right_click(host, event)
    }

    fn left_click_block(&self, host: &mut dyn ServerHost, _: &mut mod_api::LeftClickBlockEvent) -> Flow {
        if matches!(kara_kesh::left_click(host),Flow::Cancel) { return Flow::Cancel; }
        matok::left_click_block(host)
    }

    fn register_range_select_item_model_property(&self,_:&RegistrationContext, event:&mut mod_api::RegisterRangeSelectItemModelPropertyEvent<'_>) {
        vial_display::register(event);
    }
    fn item_model_range_property(&self,host:&dyn ClientHost, event:&mut mod_api::ItemModelRangePropertyEvent<'_>) {
        vial_display::value(host,event);
    }

    fn item_model_property(&self, host: &dyn ClientHost, event: &mut mod_api::ItemModelPropertyEvent<'_>) {
        matok::item_model_property(host, event);
    }

    fn item_attribute_modifier(&self, event: &mut mod_api::ItemAttributeModifierEvent<'_>) {
        matok::item_attribute_modifier(event.stack, event.modifiers);
    }

    fn menu_clicked(&self, _: &mut dyn ServerHost, event: &mut MenuClickedEvent) {
        self.dialling.clicked(event);
    }

    fn player_container_close(&self, _: &mut dyn ServerHost, event: &mut mod_api::PlayerContainerCloseEvent<'_>) {
        milky_way::iris::screen::closed(event.player,event.menu);
        if event.menu == "sgjourney:goauld_ring_panel" {
            transporter::panel::closed(event.player);
        }
    }

    fn menu_closed(&self, _: &mut dyn ServerHost, event: &mut MenuClosedEvent) {
        gravers::engraving::closed(event);
        crystal_computer::closed(event);
        self.dialling.closed(event);
    }

    fn entity_join_level(&self, host:&mut dyn ServerHost, event:&mut mod_api::EntityJoinLevelEvent<'_>)->Flow {
        ata::join(host,event);
        Flow::Continue
    }

    fn player_clone(&self, host:&mut dyn ServerHost,event:&mut mod_api::PlayerCloneEvent<'_>){
        ata::cloned(host,event);
    }

    fn player_logged_in(&self, host: &mut dyn ServerHost, event: &mut PlayerLoggedInEvent<'_>) {
        let _=ata::login(host,event.player);
        if let Some(player) = host.player(event.player) {
            energy::world::sync(host, player);
            energy_items::zpm_settings::sync(host, player);
            crystal_settings::sync(host, player);
            personal_shield::sync(host, player);
            naquadah_generators::settings::sync(host, player);
            dhd::gate_policy::sync(host, player);
            let _ = player.tell(host, Text::literal(address_feedback("-1-2-3-4-5-6-0-")));
        }
    }

    fn player_changed_dimension(&self, host: &mut dyn ServerHost, event: &mut mod_api::PlayerChangedDimensionEvent<'_>) {
        self.dialling.travel.advancements.arrived(host, event);
    }

    fn register_commands(&self, _: &mut dyn ServerHost, event: &mut RegisterCommandsEvent<'_>) {
        event.commands.push(Command::new("sgjourney address <address:text>"));
        for command in commands_generated::DIMENSION_COMMANDS {
            event.commands.push(Command::op(command.usage, command.permission));
        }
        for &(usage,permission,_) in commands_generated::NETWORK_SETTINGS {
            event.commands.push(Command::op(usage,permission));
        }
        for &(usage, permission, ..) in commands_generated::NETWORK_VERSIONS {
            event.commands.push(Command::op(usage, permission));
        }
        debug_command::register(event);
        protected_commands::register(event);
        gate_admin::register(event);
        ata::register_commands(event);
        event.commands.push(Command::new(transporter::ID_COMMAND));
    }

    fn tab_complete(&self, host: &mut dyn ServerHost, event: &mut TabCompleteEvent<'_>) {
        dimension_commands::complete(host, event, &self.dialling.registry);
    }

    fn run_mod_command(&self, host: &mut dyn ServerHost, event: &mut RunModCommandEvent<'_>) -> Flow {
        if matches!(ata::run_command(host,event),Flow::Cancel) { return Flow::Cancel; }
        if matches!(debug_command::run(host,event,&self.dialling),Flow::Cancel) { return Flow::Cancel; }
        if matches!(protected_commands::run(host,event),Flow::Cancel){ return Flow::Cancel; }
        if matches!(gate_admin::run(host,event,&self.dialling),Flow::Cancel){ return Flow::Cancel; }
        if let Some(&(_, _, version, label, prefix, color)) = commands_generated::NETWORK_VERSIONS.iter().find(|row| {
            event.command.literals.iter().map(String::as_str).eq(row.0.split_whitespace())
        }) {
            let mut text = Text::translate(label, vec![]);
            text.children.push(Text::literal(format!("{prefix}{version}")));
            text.style.color = Some(color.into());
            let _ = host.commands().feedback(text);
            return Flow::Cancel;
        }
        if let Some((_,_,action))=commands_generated::NETWORK_SETTINGS.iter().find(|(usage,_,_)|{
            event.command.literals.iter().map(String::as_str).eq(usage.split_whitespace())
        }){
            if !universe::settings_available(){
                let _=host.commands().feedback(Text::literal("Stargate Journey: this world's saved network settings are unreadable."));
                return Flow::Cancel
            }
            if let Some((key,value))=*action {
                let mut text=if universe::change_setting(host,key,value){
                    Text::translate(commands_generated::SETTINGS_CHANGED,vec![])
                }else{Text::literal("Stargate Journey: could not save this world's network settings.")};
                text.style.color=Some("yellow".into());
                let _=host.commands().feedback(text);
            }else{
                let settings=universe::settings();
                let values=[settings.randomize_addresses,settings.generate_random_address_regions,
                    settings.random_addresses_from_seed,settings.primary_stargate];
                for (label,value) in commands_generated::SETTING_LABELS.iter().zip(values){
                    let mut text=Text::translate(*label,vec![]);
                    text.children.push(Text::literal(format!(": {value}")));
                    text.style.color=Some("gold".into());
                    let _=host.commands().feedback(text);
                }
            }
            return Flow::Cancel
        }
        if let Some(command) = commands_generated::DIMENSION_COMMANDS.iter().find(|command| {
            event.command.literals.iter().map(String::as_str).eq(command.path)
        })
        {
            let Some(CommandArgumentValue::String(dimension)) =
                event.command.argument(command.argument)
            else { return Flow::Continue };
            let available = dimension_commands::is_known(host, dimension)
                || (matches!(command.handler, commands_generated::Handler::ListGates)
                    && self.dialling.registry.list(dimension).is_some_and(|gates| !gates.is_empty()));
            if !available {
                let _ = host.commands().feedback(Text::literal(format!("Stargate Journey: unknown dimension {dimension}.")));
            } else {
                match command.handler {
                    commands_generated::Handler::ListTransporters => dimension_commands::list_transporters(host, dimension),
                    commands_generated::Handler::ListGates => self.dialling.list_gates(host, dimension),
                    commands_generated::Handler::GalacticAddress | commands_generated::Handler::ExtragalacticAddress => {
                        let extragalactic = matches!(command.handler, commands_generated::Handler::ExtragalacticAddress);
                        for line in universe::describe_address_templates(host.dimension(), dimension, extragalactic) {
                            let _ = host.commands().feedback(Text::literal(line));
                        }
                    }
                }
            }
            return Flow::Cancel;
        }
        let [root, action] = event.command.literals.as_slice() else { return Flow::Continue };
        if root != "sgjourney" {
            return Flow::Continue;
        }
        let feedback = match action.as_str() {
            "address" => match event.command.argument("address") {
                Some(CommandArgumentValue::String(input)) => address_feedback(input),
                _ => return Flow::Continue,
            },
            "transporter-id" => match event.command.argument("id") {
                Some(CommandArgumentValue::String(input)) => transporter::id_feedback(input),
                _ => return Flow::Continue,
            },
            _ => return Flow::Continue,
        };
        let _ = host.commands().feedback(Text::literal(feedback));
        Flow::Cancel
    }
}
