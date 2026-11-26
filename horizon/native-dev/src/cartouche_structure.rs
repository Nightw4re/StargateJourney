//! Original cartouche monuments at the Java random-spread candidates.
use std::sync::Arc;
use mod_api::{BlockMetadata, Compound, FoundStructure, GenerationContext, HeightmapType, Registrar,
              StructureError, StructurePiece, StructureType, Tag};
use super::{bounding_box, chunk_for_salt, Pedestal, PedestalType, GROUND_DELTA};

#[derive(Clone, Copy)]
pub(crate) enum Choice {
    Dimension(&'static str, Option<&'static str>, i8),
    Fixed(&'static [i32]),
}

#[path = "cartouches_generated.rs"]
pub(crate) mod generated;

#[path = "goauld_temples_generated.rs"]
mod goauld;

pub(super) fn register(registrar: &mut dyn Registrar) {
    for (id, key, pieces, graphs, exclusion, dry_ground) in [
        ("cartouche_monument", "cartouche", generated::PIECES, &[][..], Some(generated::EXCLUSION), false),
        ("common_cartouche", "cartouche", generated::COMMON_PIECES, &[][..], None, false),
        ("goauld_temple", "monument", goauld::PIECES, goauld::GRAPHS, Some(goauld::EXCLUSION), true),
        ("jaffa_house", "monument", goauld::JAFFA_PIECES, goauld::JAFFA_GRAPHS, None, true),
        ("city", "monument", goauld::CITY_PIECES, goauld::CITY_GRAPHS, Some(goauld::CITY_EXCLUSION), true),
    ] {
        if !pieces.is_empty() || !graphs.is_empty() {
            let templates = graphs.iter().flat_map(|(_,g)|g.templates.iter().map(|t|&t.piece));
            let blocks = PedestalType::new(registrar, pieces.iter().chain(templates));
            registrar.register_structure_type(id, Monuments {blocks,key,pieces,graphs,exclusion,dry_ground});
        }
    }
}

struct Monuments {
    blocks: PedestalType,
    key: &'static str,
    pieces: &'static [Pedestal],
    graphs: &'static [(&'static str, super::abydos::Temple)],
    exclusion: Option<(i32,i32)>,
    dry_ground: bool,
}

impl Monuments {
    fn piece(&self, id:&str) -> Option<&'static Pedestal> {
        self.pieces.iter().chain(self.graphs.iter().flat_map(|(_, g)|g.templates.iter().map(|t|&t.piece)))
            .find(|template| template.id == id)
    }
}

impl StructureType for Monuments {
    fn find_generation_point(&self, ctx: &mut dyn GenerationContext) -> Option<FoundStructure> {
        let chunk = ctx.chunk();
        if let Some((salt,distance)) = self.exclusion {
            let temple = chunk_for_salt(ctx.seed(), salt)?;
            if chunk.x.abs_diff(temple[0]) <= distance as u32 && chunk.z.abs_diff(temple[1]) <= distance as u32 {
                return None;
            }
        }
        if self.dry_ground {
            let (x,z) = (chunk.x * 16, chunk.z * 16);
            let y = ctx.base_height(x,z,HeightmapType::WorldSurface) - 1;
            // NoiseBlock::Other cannot distinguish a custom fluid from a dry state.
            if !matches!(ctx.noise_column(x,z).get(y), mod_api::NoiseBlock::Air | mod_api::NoiseBlock::Solid) {
                return None;
            }
        }
        let config = ctx.config();
        let Tag::Compound(config) = config.as_ref() else {return None};
        let Tag::String(id) = config.get(&self.key.into())? else {return None};
        let name = id.to_string().ok()?;
        let turns = ctx.random().next_int_bound(4) as usize;
        if let Some((_, graph)) = self.graphs.iter().find(|(id, _)| *id == name) {
            return graph.found(ctx, &self.blocks, turns);
        }
        let template = self.piece(&name)?;
        let _ = ctx.random().next_int_bound(1);
        let mut origin = [chunk.x * 16, 0, chunk.z * 16];
        let bounds = bounding_box(origin, template.size, turns);
        let x = (bounds.min[0] + bounds.max[0]) / 2;
        let z = (bounds.min[2] + bounds.max[2]) / 2;
        let y = ctx.base_height(x,z,if self.dry_ground {HeightmapType::WorldSurfaceWg} else {HeightmapType::OceanFloorWg}) + template.start_height;
        origin[1] = y - GROUND_DELTA;
        let result = self.blocks.piece(ctx.metadata(), template, origin, turns, GROUND_DELTA)
            .map_err(|err| eprintln!("[StargateJourney] Could not generate {}: {err}", template.id)).ok()?;
        Some(FoundStructure {position:[x,y,z], pieces:vec![Arc::new(result)]})
    }

    fn load_piece(&self, metadata: &dyn BlockMetadata, tag: &Compound) -> Result<Arc<dyn StructurePiece>, StructureError> {
        self.blocks.load_template(metadata, tag, |id| self.piece(id))
    }
}

