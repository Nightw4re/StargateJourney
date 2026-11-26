fn rotate([x, y, z]: Pos, turns: usize) -> Pos {
    match turns {
        0 => [x, y, z],
        1 => [-z, y, x],
        2 => [-x, y, -z],
        _ => [z, y, -x],
    }
}

fn translated(local: Pos, origin: Pos, turns: usize) -> Pos {
    let rotated = rotate(local, turns);
    std::array::from_fn(|axis| origin[axis] + rotated[axis])
}

fn ground_aligned_y(first_free_height: i32, template_y: i32) -> i32 {
    // StructureTemplatePool.Projection.TERRAIN_MATCHING's GravityProcessor offset.
    first_free_height - 1 + template_y
}

fn bounding_box(origin: Pos, size: Pos, turns: usize) -> BoundingBox {
    let corner = translated(size.map(|extent| extent - 1), origin, turns);
    BoundingBox::new(
        std::array::from_fn(|axis| origin[axis].min(corner[axis])),
        std::array::from_fn(|axis| origin[axis].max(corner[axis])),
    )
}


