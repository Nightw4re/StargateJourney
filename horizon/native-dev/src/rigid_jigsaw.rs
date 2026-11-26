pub(super) struct Temple {
    pub(super) salt: i32,
    pub(super) roots: &'static [usize],
    pub(super) turns: usize,
    pub(super) depth: usize,
    pub(super) radius: i32,
    pub(super) start_height: i32,
    pub(super) templates: &'static [Template],
}

pub(super) struct Template {
    pub(super) piece: Pedestal,
    pub(super) connectors: &'static [Connector],
}

#[derive(Clone, Copy)]
pub(super) struct Connector {
    pub(super) pos: Pos,
    pub(super) front: Pos,
    pub(super) name: &'static str,
    pub(super) target: &'static str,
    pub(super) pool: &'static [usize],
}

#[derive(Clone, Copy, Debug)]
struct Placement {
    template: usize,
    origin: Pos,
    turns: usize,
    depth: usize,
    ground_delta: i32,
    bounds: BoundingBox,
}

pub(super) trait LayoutContext {
    fn next_int_bound(&mut self, bound: i32) -> i32;
    fn surface(&mut self, x: i32, z: i32) -> i32;
}

// Java Util.shuffle, used by SinglePoolElement for its connectors and Rotation for its rotation list.
fn shuffle(values: &mut [impl Copy], random: &mut (impl LayoutContext + ?Sized)) {
    for remaining in (2..=values.len()).rev() {
        values.swap(remaining - 1, random.next_int_bound(remaining as i32) as usize);
    }
}

impl Temple {
    fn choose_root(&self, random: &mut (impl LayoutContext + ?Sized)) -> usize {
        self.roots[random.next_int_bound(self.roots.len() as i32) as usize]
    }

    fn layout(
        &self,
        root: usize,
        origin: Pos,
        container: BoundingBox,
        turns: usize,
        random: &mut (impl LayoutContext + ?Sized),
    ) -> Vec<Placement> {
        let mut placements = vec![Placement {
            template: root, origin, turns, depth: 0, ground_delta: GROUND_DELTA,
            bounds: bounding_box(origin, self.templates[root].piece.size, turns),
        }];
        // Staging verifies all queues have equal priority and external connectors.
        // Therefore Java's priority queue is FIFO and only one shared free volume is used.
        let mut index = 0;
        while let Some(source) = placements.get(index).copied() {
            index += 1;
            let mut connectors = self.templates[source.template].connectors.to_vec();
            shuffle(&mut connectors, random);
            if source.depth >= self.depth {
                continue;
            }
            'connectors: for connector in connectors {
                let mut candidates = connector.pool.to_vec();
                shuffle(&mut candidates, random);
                for child_index in candidates {
                    let child = &self.templates[child_index];
                    let source_pos = translated(connector.pos, source.origin, source.turns);
                    let front = rotate(connector.front, source.turns);
                    let target_pos: Pos = std::array::from_fn(|axis| source_pos[axis] + front[axis]);
                    let opposite = front.map(|value| -value);
                    let mut rotations = [0, 1, 2, 3];
                    shuffle(&mut rotations, random);
                    for turns in rotations {
                        let mut targets = child.connectors.to_vec();
                        shuffle(&mut targets, random);
                        for target in targets {
                            if target.name != connector.target || rotate(target.front, turns) != opposite {
                                continue;
                            }
                            let offset = rotate(target.pos, turns);
                            let mut origin = std::array::from_fn(|axis| target_pos[axis] - offset[axis]);
                            let parent_matches = self.templates[source.template].piece.terrain_matching;
                            if parent_matches || child.piece.terrain_matching {
                                origin[1] = random.surface(source_pos[0],source_pos[2]) - target.pos[1];
                            }
                            let bounds = bounding_box(origin, child.piece.size, turns);
                            if !container.is_inside(bounds.min) || !container.is_inside(bounds.max)
                                || placements.iter().any(|placed| placed.bounds.intersects(&bounds))
                            {
                                continue;
                            }
                            let ground_delta = if child.piece.terrain_matching {GROUND_DELTA}
                                else {source.ground_delta - (connector.pos[1] - target.pos[1] + front[1])};
                            placements.push(Placement {
                                template: child_index, origin, turns, depth: source.depth + 1, ground_delta, bounds,
                            });
                            continue 'connectors;
                        }
                    }
                }
            }
        }
        placements
    }
}

