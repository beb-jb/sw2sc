//! End references that name a sketch point or a reference plane.
//! The axial span is still checked against the saved solid by the normal search.

use std::collections::HashMap;

use super::planes::{data_start, dot, plane_record, ById};
use super::{Feature, Frame};
use crate::archive::Record;

fn u32_at(b: &[u8], p: usize) -> Option<u32> {
    Some(u32::from_le_bytes(b.get(p..p + 4)?.try_into().ok()?))
}

pub fn read_end_reference(
    b: &[u8],
    records: &[Record],
    k: usize,
    end: usize,
    by_id: &ById,
) -> (Option<Frame>, Option<(u32, u32)>) {
    let Some(start) = (k + 1..records.len())
        .find(|&i| records[i].offset < end && records[i].cls == "moEndSpec_c")
    else {
        return (None, None);
    };
    let inside: Vec<&Record> = records[start + 1..]
        .iter()
        .take_while(|r| r.offset < end && r.cls != "moEndSpec_c" && r.cls != "moFromEndSpec_c")
        .collect();
    for (i, r) in inside.iter().enumerate() {
        if r.cls == "moPlaneRef_w" {
            if let Some(p) = inside.get(i + 1).filter(|p| p.cls == "moCompRefPlane_c") {
                if let Some((id, _)) = plane_record(b, p.offset, p.new_class) {
                    if let Some(frame) = by_id.get(&id) {
                        return (Some(*frame), None);
                    }
                }
            }
        }
        if r.cls == "moPointRef_w" {
            let Some(comp) = inside
                .get(i + 1)
                .filter(|r| r.cls == "moCompSketchEntHandle_c")
            else {
                continue;
            };
            let Some(point) = inside
                .iter()
                .skip(i + 2)
                .take(3)
                .find(|r| r.cls == "sgPointHandle")
            else {
                continue;
            };
            let (p, q) = (data_start(b, comp), data_start(b, point));
            if b.get(p + 2..p + 4) != Some(&[2, 0])
                || b.get(q..q + 6) != Some(&[0, 0, 255, 255, 255, 255])
            {
                continue;
            }
            if let (Some(sid), Some(pid), Some(repeated)) =
                (u32_at(b, p + 81), u32_at(b, q + 10), u32_at(b, q + 14))
            {
                if sid > 0 && sid < 65536 && pid < 65536 && pid == repeated {
                    return (None, Some((sid, pid)));
                }
            }
        }
    }
    (None, None)
}

fn frame(f: &Feature, choices: &HashMap<String, usize>) -> Option<Frame> {
    let sk = f.sketch.as_ref()?;
    let i = choices
        .get(&f.name)
        .copied()
        .unwrap_or(0)
        .min(sk.planes.len().checked_sub(1)?);
    Some(sk.planes[i].0)
}

/// Candidate lengths to parallel faces for an up-to-next extrusion.
/// A face can lie outside the swept profile, so the caller verifies the solid.
pub fn next_spans(
    f: &Feature,
    feats: &[Feature],
    choices: &HashMap<String, usize>,
    faces: &[serde_json::Value],
) -> Vec<(&'static str, f64)> {
    if f.end_type != Some(2) {
        return Vec::new();
    }
    let Some(profile) = feats.iter().find(|x| Some(&x.name) == f.profile.as_ref()) else {
        return Vec::new();
    };
    let Some(([_, _, normal], origin)) = frame(profile, choices) else {
        return Vec::new();
    };
    let vector = |v: &serde_json::Value| -> Option<[f64; 3]> {
        Some([v[0].as_f64()?, v[1].as_f64()?, v[2].as_f64()?])
    };
    let mut out: Vec<(&str, f64)> = Vec::new();
    for face in faces {
        let (Some(n), Some(p)) = (vector(&face["plane_normal"]), vector(&face["point"])) else {
            continue;
        };
        let norm = dot(&n, &n).sqrt();
        if norm < 1e-12 || (dot(&n, &normal).abs() / norm - 1.0).abs() > 1e-8 {
            continue;
        }
        let signed = dot(&std::array::from_fn(|k| p[k] - origin[k] * 1000.0), &normal);
        if !signed.is_finite() || signed.abs() < 1e-6 {
            continue;
        }
        let direction = if signed > 0.0 { "positive" } else { "negative" };
        let span = signed.abs();
        if !out
            .iter()
            .any(|(d, v)| *d == direction && (v - span).abs() < 1e-6)
        {
            out.push((direction, span));
        }
    }
    out.sort_by(|a, b| a.1.total_cmp(&b.1));
    out
}

/// Distinct analytic curved-face picks for an explicit surface or offset end.
/// The normal rebuild comparison verifies each candidate against the reference.
pub fn curved_face_points(f: &Feature, faces: &[serde_json::Value]) -> Vec<serde_json::Value> {
    if !matches!(f.end_type, Some(4 | 5)) {
        return Vec::new();
    }
    let mut points = Vec::new();
    let mut seen = std::collections::HashSet::new();
    for face in faces {
        if !matches!(face["surface_type"].as_str(), Some("cylinder" | "cone" | "sphere" | "torus")) {
            continue;
        }
        let Some(p) = face["point"].as_array().filter(|p| p.len() == 3) else { continue; };
        let Some(values) = p.iter().map(|x| x.as_f64().filter(|v| v.is_finite())).collect::<Option<Vec<_>>>() else { continue; };
        let key: Vec<u64> = values.iter().map(|v| {
            let rounded = (v * 1e9).round();
            if rounded == 0.0 { 0 } else { rounded.to_bits() }
        }).collect();
        if !seen.insert(key) { continue; }
        points.push(face["point"].clone());
        if points.len() == 8 { break; }
    }
    points
}

/// Positive lengths along either direction of the selected sketch normal.
pub fn target_spans(
    f: &Feature,
    feats: &[Feature],
    choices: &HashMap<String, usize>,
) -> Vec<(&'static str, f64)> {
    if !matches!(f.end_type, Some(3..=5)) {
        return Vec::new();
    }
    let Some(profile) = feats.iter().find(|x| Some(&x.name) == f.profile.as_ref()) else {
        return Vec::new();
    };
    let Some(([_, _, normal], origin)) = frame(profile, choices) else {
        return Vec::new();
    };
    let mut targets = Vec::new();
    if let Some((sid, pid)) = f.end_point {
        if let Some(source) = feats.iter().find(|x| x.fid == sid && x.sketch.is_some()) {
            if let (Some(([sx, sy, _], so)), Some(&(x, y))) = (
                frame(source, choices),
                source.sketch.as_ref().and_then(|s| s.points.get(&pid)),
            ) {
                targets.push(std::array::from_fn(|k| so[k] + x * sx[k] + y * sy[k]));
            }
        }
    }
    if let Some(([px, py, pn], t)) = f.end_plane {
        if (dot(&pn, &normal).abs() - 1.0).abs() < 1e-8 {
            // Some plane records store translation in the plane frame.
            // Try both interpretations and let the solid comparison decide.
            targets.push(t);
            targets.push(std::array::from_fn(|k| {
                t[0] * px[k] + t[1] * py[k] + t[2] * pn[k]
            }));
        }
    }
    let mut out: Vec<(&str, f64)> = Vec::new();
    for target in targets {
        let signed = dot(&std::array::from_fn(|k| target[k] - origin[k]), &normal) * 1000.0;
        if !signed.is_finite() || signed.abs() < 1e-6 {
            continue;
        }
        let direction = if signed > 0.0 { "positive" } else { "negative" };
        let offsets = if f.end_type == Some(5) {
            vec![-f.depth_mm.unwrap_or(0.0), f.depth_mm.unwrap_or(0.0)]
        } else {
            vec![0.0]
        };
        for offset in offsets {
            let span = signed.abs() + offset;
            if span > 1e-6
                && !out
                    .iter()
                    .any(|(d, v)| *d == direction && (v - span).abs() < 1e-6)
            {
                out.push((direction, span));
            }
        }
    }
    out
}
