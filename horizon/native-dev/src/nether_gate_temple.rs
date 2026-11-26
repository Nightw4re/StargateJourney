//! Non-projected, one-piece Nether gate temple from the Java structure set.
use std::sync::Arc;
use mod_api::{BlockMetadata, Compound, FoundStructure, GenerationContext, Registrar, StructureError,
              StructurePiece, StructureType, Tag};
use super::{bounding_box, chunk_for_salt, Pedestal, PedestalType, GROUND_DELTA};
#[path = "nether_temple_generated.rs"]
mod generated;

struct Temple {
    min_y: i32,
    max_y: i32,
    salt: i32,
    active: usize,
    pieces: [Pedestal; 2],
}

struct TempleType {
    definition: &'static Temple,
    blocks: PedestalType,
}

pub(super) fn register(registrar: &mut dyn Registrar) {
    if let Some(definition) = generated::TEMPLE.as_ref() {
        let blocks = PedestalType::new(registrar, definition.pieces.iter());
        registrar.register_structure_type("nether_gate_temple", TempleType { definition, blocks });
    }
}

impl StructureType for TempleType {
    fn find_generation_point(&self, ctx: &mut dyn GenerationContext) -> Option<FoundStructure> {
        let chunk = ctx.chunk();
        let def = self.definition;
        let piece = &def.pieces[def.active];
        if [chunk.x, chunk.z] != chunk_for_salt(ctx.seed(), def.salt)? {
            return None;
        }
        // SGJourneyStructure samples its HeightProvider first. Vanilla JigsawPlacement
        // then draws root rotation and template, including the one-member pool draw.
        let y = def.min_y + ctx.random().next_int_bound(def.max_y - def.min_y + 1);
        let turns = ctx.random().next_int_bound(4) as usize;
        let _ = ctx.random().next_int_bound(1);
        let origin = [chunk.x * 16, y - GROUND_DELTA, chunk.z * 16];
        let bounds = bounding_box(origin, piece.size, turns);
        let position = [(bounds.min[0] + bounds.max[0]) / 2, y, (bounds.min[2] + bounds.max[2]) / 2];
        let piece = self.blocks.piece(ctx.metadata(), piece, origin, turns, GROUND_DELTA)
            .map_err(|err| eprintln!("[StargateJourney] Could not generate {}: {err}", piece.id)).ok()?;
        Some(FoundStructure { position, pieces: vec![Arc::new(piece)] })
    }

    fn load_piece(&self, metadata: &dyn BlockMetadata, tag: &Compound)
        -> Result<Arc<dyn StructurePiece>, StructureError> {
        self.blocks.load_template(metadata, tag, |id| self.definition.pieces.iter().find(|piece| piece.id == id))
    }
}

