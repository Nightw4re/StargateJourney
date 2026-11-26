//! Horizon worker adapter for the original one-piece Java Stargate pedestals.

use std::collections::BTreeMap;
use std::sync::Arc;

use mod_api::{
    BlockKey, BlockMetadata, BlockState, BoundingBox, Compound, FoundStructure, GenerationContext,
    HeightmapType, PieceBeardifier, PieceContext, Registrar, StateConstraint, StructureError,
    StructurePiece, StructureType, Tag, TerrainAdjustment,
};

#[path = "abydos_structure.rs"]
mod abydos;
#[path = "nether_gate_temple.rs"]
mod nether;
#[path = "cartouche_structure.rs"]
pub(crate) mod cartouche;
#[path = "structure_ring_fuel.rs"]
mod ring_fuel;
#[path = "gate_pedestals_generated.rs"]
mod generated;
#[allow(warnings)]
#[path = "unique_structure_placement_rules.rs"]
mod placement;

type Pos = [i32; 3];
type Properties = &'static [(&'static str, &'static str)];

const FACING: [&str; 4] = ["north", "east", "south", "west"];
// SinglePoolElement#getGroundLevelDelta; no other pool element codec is accepted by staging.
const GROUND_DELTA: i32 = 1;

#[derive(Debug)]
struct Pedestal {
    id: &'static str,
    size: Pos,
    start_height: i32,
    beard: bool,
    terrain_matching: bool,
    palette: &'static [(&'static str, Properties)],
    runs: &'static [(Pos, i32, usize)],
    block_entities: &'static [(Pos, fn() -> Compound)],
}

pub(crate) fn register(registrar: &mut dyn Registrar) {
    for (id, templates, pools, placement) in [
        ("single_gate_pedestal", generated::PEDESTALS, generated::POOLS, GatePlacement::Unique(generated::SALT, generated::AXIS_DEFAULTS)),
        ("buried_gate", generated::buried::PEDESTALS, generated::buried::POOLS, GatePlacement::Unique(generated::buried::SALT, generated::buried::AXIS_DEFAULTS)),
        ("unique_gate_site", generated::unique_sites::PEDESTALS, generated::unique_sites::POOLS, GatePlacement::Site(generated::unique_sites::SITES)),
        ("common_gate", generated::common::PEDESTALS, generated::common::POOLS, GatePlacement::Spread(generated::common::HEIGHTS)),
    ] {
        if !templates.is_empty() {
            let blocks = PedestalType::new(registrar, templates.iter());
            registrar.register_structure_type(id, SingleGateSet {blocks,templates,pools,placement});
        }
    }
    abydos::register(registrar);
    nether::register(registrar);
    cartouche::register(registrar);
}

pub(crate) fn chunk(seed: i64) -> Option<[i32; 2]> {
    chunk_for_salt(seed, generated::SALT)
}

fn chunk_for_salt(seed: i64, salt: i32) -> Option<[i32; 2]> {
    chunk_with_bounds(seed, salt, generated::AXIS_DEFAULTS)
}

fn chunk_with_bounds(seed: i64, salt: i32, bounds: [[i32; 2]; 2]) -> Option<[i32; 2]> {
    use placement::UniqueStructurePlacementRules;
    let [[x_offset, x_max], [z_offset, z_max]] = bounds;
    Some([
        UniqueStructurePlacementRules::axis_chunk(seed, 2, salt, x_offset, 0, x_max).ok()?,
        UniqueStructurePlacementRules::axis_chunk(seed, 3, salt, z_offset, 0, z_max).ok()?,
    ])
}

struct PedestalType {
    keys: BTreeMap<&'static str, BlockKey>,
    water: BlockKey,
}

#[derive(Debug)]
struct PlacedState {
    dry: BlockState,
    wet: Option<BlockState>,
}

#[derive(Debug)]
struct Piece {
    pedestal: &'static Pedestal,
    origin: Pos,
    turns: usize,
    ground_delta: i32,
    bounds: BoundingBox,
    palette: Vec<PlacedState>,
    water: BlockKey,
}

include!("structure_geometry.rs");

fn invalid(reason: impl Into<String>) -> StructureError {
    StructureError(reason.into())
}

struct Site {
    id: &'static str,
    salt: i32,
    axes: [(Option<i32>, i32, i32, i32); 2],
    height: [i32; 2],
    heightmap: Option<HeightmapType>,
}

impl Site {
    fn chunk(&self, seed: i64) -> Option<[i32; 2]> {
        let mut point = [0; 2];
        for (axis, &(fixed, offset, min, max)) in self.axes.iter().enumerate() {
            point[axis] = match fixed {
                Some(value) => value,
                None => placement::UniqueStructurePlacementRules::axis_chunk(seed, axis as i32 + 2, self.salt, offset, min, max).ok()?,
            };
        }
        Some(point)
    }
}

enum GatePlacement {
    Site(&'static [Site]),
    Unique(i32, [[i32;2];2]),
    Spread(&'static [(&'static str,i32,i32,Option<HeightmapType>,bool)]),
}
struct SingleGateSet {
    blocks: PedestalType,
    templates: &'static [Pedestal],
    pools: &'static [(&'static str, Option<usize>, &'static [(&'static str,i32)])],
    placement: GatePlacement,
}
impl SingleGateSet {
    fn template(&self,id:&str) -> Option<&'static Pedestal> {
        self.templates.iter().find(|p|p.id == id)
    }
}

impl PedestalType {
    fn new(
        registrar: &mut dyn Registrar,
        templates: impl Iterator<Item = &'static Pedestal>,
    ) -> Self {
        let mut keys = BTreeMap::new();
        for template in templates {
            for &(block, _) in template.palette {
                keys.entry(block).or_insert_with(|| registrar.block_key(block));
            }
        }
        Self { keys, water: registrar.block_key("minecraft:water") }
    }

    fn piece(
        &self,
        metadata: &dyn BlockMetadata,
        pedestal: &'static Pedestal,
        origin: Pos,
        turns: usize,
        ground_delta: i32,
    ) -> Result<Piece, StructureError> {
        let palette = pedestal.palette.iter().map(|&(id, properties)| {
            let key = *self.keys.get(id).ok_or_else(|| invalid(format!("Unknown pedestal block {id}")))?;
            let properties: Vec<_> = properties.iter().map(|&(key, value)| {
                let key = rotate_facing(key, turns).unwrap_or(key);
                let value = if key == "facing" {
                    rotate_facing(value, turns).unwrap_or(value)
                } else if key == "orientation" && value.contains('_') {
                    // ChevronBlock.rotate applies the Y rotation to both FrontAndTop directions.
                    const GROUPS: [[&str;4];3] = [
                        ["north_up","east_up","south_up","west_up"],
                        ["up_north","up_east","up_south","up_west"],
                        ["down_north","down_east","down_south","down_west"],
                    ];
                    GROUPS.iter().find_map(|group|group.iter().position(|x|*x==value)
                        .map(|n|group[(n+turns)%4])).unwrap_or(value)
                } else if key == "rotation" {
                    const STEPS: [&str;16] = ["0","1","2","3","4","5","6","7","8","9","10","11","12","13","14","15"];
                    STEPS.iter().position(|n|*n == value).map(|n|STEPS[(n+4*turns)%16]).unwrap_or(value)
                } else if key == "axis" && turns % 2 == 1 {
                    match value { "x" => "z", "z" => "x", _ => value }
                } else {
                    value
                };
                StateConstraint::new(key, value)
            }).collect();
            let dry = metadata.of(key, &properties)
                .map_err(|error| invalid(format!("Invalid pedestal block state {id}: {error:?}")))?;
            let wet = if metadata.property(dry, "waterlogged").ok().flatten() == Some("false") {
                let waterlogged = metadata.with(dry, "waterlogged", "true")
                    .map_err(|error| invalid(format!("Invalid waterlogged pedestal block state {id}: {error:?}")))?;
                Some(waterlogged)
            } else {
                None
            };
            Ok(PlacedState { dry: dry.into(), wet: wet.map(Into::into) })
        }).collect::<Result<_, StructureError>>()?;
        Ok(Piece {
            pedestal, origin, turns, ground_delta, palette, water: self.water,
            bounds: bounding_box(origin, pedestal.size, turns),
        })
    }

    fn load_template(
        &self,
        metadata: &dyn BlockMetadata,
        tag: &Compound,
        lookup: impl FnOnce(&str) -> Option<&'static Pedestal>,
    ) -> Result<Arc<dyn StructurePiece>, StructureError> {
        let Some(Tag::String(id)) = tag.get(&"pedestal".into()) else {
            return Err(invalid("Saved Stargate piece has no template"));
        };
        let id = id.to_string().map_err(|error| invalid(error.to_string()))?;
        let pedestal = lookup(&id).ok_or_else(|| invalid(format!("Unknown saved Stargate piece {id}")))?;
        let origin = match tag.get(&"origin".into()) {
            Some(Tag::IntArray(values)) => values.as_slice().try_into()
                .map_err(|_| invalid("Invalid saved Stargate piece origin"))?,
            _ => return Err(invalid("Missing saved Stargate piece origin")),
        };
        let turns = match tag.get(&"turns".into()) {
            Some(Tag::Int(turns @ 0..=3)) => *turns as usize,
            _ => return Err(invalid("Invalid saved Stargate piece rotation")),
        };
        let ground_delta = match tag.get(&"ground_delta".into()) {
            Some(Tag::Int(value)) => *value,
            None => GROUND_DELTA,
            _ => return Err(invalid("Invalid saved Stargate piece ground level")),
        };
        Ok(Arc::new(self.piece(metadata, pedestal, origin, turns, ground_delta)?))
    }
}

fn rotate_facing(name: &str, turns: usize) -> Option<&'static str> {
    FACING.iter().position(|&facing| facing == name).map(|index| FACING[(index + turns) % 4])
}

impl StructureType for SingleGateSet {
    fn find_generation_point(&self, context: &mut dyn GenerationContext) -> Option<FoundStructure> {
        let candidate = context.chunk();
        if let GatePlacement::Unique(salt,bounds) = self.placement {
            if [candidate.x, candidate.z] != chunk_with_bounds(context.seed(), salt, bounds)? {return None}
        }
        let config = context.config();
        let Tag::Compound(config) = config.as_ref() else { return None };
        let Tag::String(id) = config.get(&"pedestal".into())? else { return None };
        let name = id.to_string().ok()?;
        let settings = match self.placement {
            GatePlacement::Site(sites) => {
                let site = sites.iter().find(|site| site.id == name)?;
                if site.chunk(context.seed())? != [candidate.x, candidate.z] { return None; }
                Some((site.height[0], site.height[1], site.heightmap, false))
            }
            GatePlacement::Spread(settings) => settings.iter().find(|row|row.0==name)
                .map(|&(_,lo,hi,projected,corner)| (lo,hi,projected,corner)),
            GatePlacement::Unique(..) => None,
        };
        let common_height = if let Some((lo,hi,projected,check_corner)) = settings {
            if check_corner {
                let (x,z) = (candidate.x*16,candidate.z*16);
                let y = context.base_height(x,z,HeightmapType::WorldSurface)-1;
                if matches!(context.noise_column(x,z).get(y),mod_api::NoiseBlock::Air) {return None}
            }
            let sample = if lo==hi {lo} else {lo + context.random().next_int_bound(hi-lo+1)};
            Some((sample,projected))
        } else {None};
        let &(_, rotation, entries) = self.pools.iter().find(|(key, _, _)| *key == name)?;
        // Java JigsawPlacement selects the root from the weighted pool after drawing its rotation.
        let turns = rotation.unwrap_or_else(|| context.random().next_int_bound(4) as usize);
        let total = entries.iter().map(|&(_, weight)| weight).sum();
        let mut ticket = context.random().next_int_bound(total);
        let &(piece, _) = entries.iter().find(|&&(_, weight)| {
            ticket -= weight;
            ticket < 0
        })?;
        let pedestal = self.template(piece)?;
        let mut origin = [candidate.x * 16, 0, candidate.z * 16];
        let bounds = bounding_box(origin, pedestal.size, turns);
        let x = (bounds.min[0] + bounds.max[0]) / 2;
        let z = (bounds.min[2] + bounds.max[2]) / 2;
        if !context.column_has_valid_biome(x, z, context.min_y(), context.max_y()) {
            return None;
        }
        let (offset,heightmap) = common_height.unwrap_or((pedestal.start_height,Some(HeightmapType::OceanFloorWg)));
        let ground = offset + heightmap.map_or(0, |kind|context.base_height(x,z,kind));
        origin[1] = ground - GROUND_DELTA;
        let piece = self.blocks.piece(context.metadata(), pedestal, origin, turns, GROUND_DELTA).map_err(|error| {
            eprintln!("[StargateJourney] Could not generate {}: {error}", pedestal.id);
        }).ok()?;
        Some(FoundStructure { position: [x, ground, z], pieces: vec![Arc::new(piece)] })
    }

    fn load_piece(
        &self,
        metadata: &dyn BlockMetadata,
        tag: &Compound,
    ) -> Result<Arc<dyn StructurePiece>, StructureError> {
        self.blocks.load_template(metadata, tag, |id|self.template(id))
    }
}

impl StructurePiece for Piece {
    fn bounding_box(&self) -> BoundingBox {
        self.bounds
    }

    fn beardifier(&self) -> Option<PieceBeardifier> {
        self.pedestal.beard.then(|| PieceBeardifier::new(self.bounds, TerrainAdjustment::BeardThin, self.ground_delta))
    }

    fn post_process(&self, context: &mut dyn PieceContext) -> Result<(), StructureError> {
        let chunk_box = context.chunk_box();
        let mut heights = BTreeMap::new();
        if self.pedestal.terrain_matching {
            // StructureTemplate processes its complete block list before any writes.
            for x in self.bounds.min[0].max(chunk_box.min[0])..=self.bounds.max[0].min(chunk_box.max[0]) {
                for z in self.bounds.min[2].max(chunk_box.min[2])..=self.bounds.max[2].min(chunk_box.max[2]) {
                    let height = context.height(HeightmapType::WorldSurfaceWg, x,z)
                        .ok_or_else(|| invalid(format!("Unavailable terrain at {x},{z} for {}", self.pedestal.id)))?;
                    heights.insert((x,z),height);
                }
            }
        }
        for (local, index) in self.pedestal.runs.iter().flat_map(|&([x, y, start_z], end_z, index)| {
            (start_z..=end_z).map(move |z| ([x, y, z], index))
        }) {
            let mut pos = translated(local, self.origin, self.turns);
            if self.pedestal.terrain_matching {
                let Some(height) = heights.get(&(pos[0],pos[2])) else {continue};
                pos[1] = ground_aligned_y(*height, local[1]);
            }
            if !chunk_box.is_inside(pos) {
                continue;
            }
            let state = &self.palette[index];
            let mut placed = state.dry;
            if let Some(wet) = state.wet {
                if context.block(pos).is_some_and(|block| block.block() == self.water
                    || context.metadata().property((&block).into(), "waterlogged").ok().flatten() == Some("true"))
                {
                    placed = wet;
                }
            }
            if context.set_block(pos, placed) {
                if let Some((_, nbt)) = self.pedestal.block_entities.iter().find(|&&(other, _)| other == local) {
                    let mut data = nbt();
                    let id = self.pedestal.palette[index].0;
                    ring_fuel::initialize(id, &mut data);
                    if id == "sgjourney:universe_stargate" {
                        crate::gate_registry::prepare_site_address(id, &mut data, || context.random().next_long());
                    }
                    if matches!(data.get(&"LootTable".into()), Some(Tag::String(_))) {
                        data.insert("LootTableSeed".into(), Tag::Long(context.random().next_long()));
                    }
                    context.block_entity(pos, data);
                }
            }
        }
        Ok(())
    }

    fn add_additional_save_data(&self, tag: &mut Compound) {
        tag.insert("pedestal".into(), Tag::String(self.pedestal.id.into()));
        tag.insert("origin".into(), Tag::IntArray(self.origin.to_vec()));
        tag.insert("turns".into(), Tag::Int(self.turns as i32));
        tag.insert("ground_delta".into(), Tag::Int(self.ground_delta));
    }
}
