//! Rigid jigsaw pool elements from the upstream temples, adapted to Horizon's structure worker.

use std::sync::Arc;

use mod_api::{
    BlockMetadata, BoundingBox, Compound, FoundStructure, GenerationContext, HeightmapType, Registrar,
    StructureError, StructurePiece, StructureRandom, StructureType,
};

use super::{Pedestal, PedestalType, Pos, GROUND_DELTA, bounding_box, chunk_for_salt, rotate, translated};

#[path = "abydos_generated.rs"]
mod generated;

include!("rigid_jigsaw.rs");

impl LayoutContext for dyn GenerationContext + '_ {
    fn next_int_bound(&mut self, bound: i32) -> i32 {self.random().next_int_bound(bound)}
    fn surface(&mut self, x: i32, z: i32) -> i32 {self.base_height(x,z,HeightmapType::WorldSurfaceWg)}
}

struct AbydosType {
    temple: &'static Temple,
    blocks: PedestalType,
}

pub(super) fn register(registrar: &mut dyn Registrar) {
    if let Some(temple) = generated::ABYDOS.as_ref() {
        let blocks = PedestalType::new(registrar, temple.templates.iter().map(|template| &template.piece));
        registrar.register_structure_type("abydos_pyramid", AbydosType { temple, blocks });
    }
}

impl StructureType for AbydosType {
    fn find_generation_point(&self, context: &mut dyn GenerationContext) -> Option<FoundStructure> {
        let candidate = context.chunk();
        if [candidate.x, candidate.z] != chunk_for_salt(context.seed(), self.temple.salt)? {
            return None;
        }
        self.temple.found(context, &self.blocks, self.temple.turns)
    }

    fn load_piece(
        &self,
        metadata: &dyn BlockMetadata,
        tag: &Compound,
    ) -> Result<Arc<dyn StructurePiece>, StructureError> {
        self.blocks.load_template(metadata, tag, |id| {
            self.temple.templates.iter().map(|template| &template.piece).find(|piece| piece.id == id)
        })
    }
}

impl Temple {
    pub(super) fn found(&self, context: &mut dyn GenerationContext, blocks: &PedestalType, turns: usize) -> Option<FoundStructure> {
        let candidate = context.chunk();
        let selected = self.choose_root(context);
        let root = &self.templates[selected].piece;
        let mut anchor = [candidate.x * 16, 0, candidate.z * 16];
        let bounds = bounding_box(anchor, root.size, turns);
        let x = (bounds.min[0] + bounds.max[0]) / 2;
        let z = (bounds.min[2] + bounds.max[2]) / 2;
        let y = self.start_height + context.base_height(x, z, HeightmapType::WorldSurfaceWg);
        anchor[1] = y - GROUND_DELTA;
        let center = [x, y, z];
        let radius = self.radius;
        let container = BoundingBox::new(
            [x - radius, (y - radius).max(context.min_y()), z - radius],
            [x + radius, (y + radius).min(context.max_y()), z + radius],
        );
        let placements = self.layout(selected, anchor, container, turns, context);
        let pieces = placements.iter().map(|placement| {
            let piece = &self.templates[placement.template].piece;
            blocks.piece(context.metadata(), piece, placement.origin, placement.turns, placement.ground_delta)
                .map(|piece| Arc::new(piece) as Arc<dyn StructurePiece>)
                .map_err(|error| eprintln!("[StargateJourney] Could not generate {}: {error}", piece.id))
        }).collect::<Result<Vec<_>, _>>().ok()?;
        Some(FoundStructure { position: center, pieces })
    }
}


