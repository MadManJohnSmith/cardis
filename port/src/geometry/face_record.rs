//! The body of one CAT3DFaceGP face record — port of
//! ``src/catpart/geometry/face_record.py``, which states the layout.

pub const FLAG_PLANAR: u8 = 0x51;
pub const FLAG_CURVED: u8 = 0x50;

/// The references of the triangles of one record, its strips and fans
/// together, and the references of each.
const MAX_STREAM: u64 = 1_000_000;
/// The zero byte and the graphic attribute that end a face record.
const TAIL_BYTES: usize = 9;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FaceBody {
    pub corners: Vec<u32>,
    pub strips: Vec<Vec<u32>>,
    pub fans: Vec<Vec<u32>>,
    /// Where the next record starts.
    pub end: usize,
    /// The attribute is where the counts say.
    pub closed: bool,
    pub rgb: [u8; 3],
}

/// Takes ``n`` references of ``width`` bytes and moves ``at`` after them;
/// ``None`` when they do not fit. ``n`` comes from the file, so nothing is
/// allocated before the check.
fn take(data: &[u8], at: &mut usize, width: usize, n: u64) -> Option<Vec<u32>> {
    let bytes = usize::try_from(n.checked_mul(width as u64)?).ok()?;
    let stop = at.checked_add(bytes)?;
    let raw = data.get(*at..stop)?;
    *at = stop;
    Some(if width == 1 {
        raw.iter().map(|&byte| u32::from(byte)).collect()
    } else {
        raw.as_chunks::<2>()
            .0
            .iter()
            .map(|&pair| u32::from(u16::from_be_bytes(pair)))
            .collect()
    })
}

/// The body at ``at``, ``None`` when its counts do not fit before ``end``,
/// and where the reading stopped.
#[must_use]
pub fn read_body(
    data: &[u8],
    mut at: usize,
    end: usize,
    width: usize,
    counts: [u32; 3],
) -> (Option<FaceBody>, usize) {
    let data = &data[..end.min(data.len())];
    let body = body_at(data, &mut at, width, counts);
    (body, at)
}

fn body_at(data: &[u8], at: &mut usize, width: usize, counts: [u32; 3]) -> Option<FaceBody> {
    let [n_tris, n_strips, n_fans] = counts;
    let n_corners = 3 * u64::from(n_tris);
    if n_corners.max(u64::from(n_strips) + u64::from(n_fans)) > MAX_STREAM {
        return None;
    }
    let corners = take(data, at, width, n_corners)?;
    let mut loops = |n: u32| -> Option<Vec<Vec<u32>>> {
        let counts = take(data, at, width, u64::from(n))?;
        let total: u64 = counts.iter().map(|&count| u64::from(count)).sum();
        if total > MAX_STREAM {
            return None;
        }
        let values = take(data, at, width, total)?;
        let mut rest = values.as_slice();
        Some(
            counts
                .iter()
                .map(|&count| {
                    let (run, after) = rest.split_at(count as usize);
                    rest = after;
                    run.to_vec()
                })
                .collect(),
        )
    };
    let strips = loops(n_strips)?;
    let fans = loops(n_fans)?;
    let tail = data.get(*at..*at + TAIL_BYTES)?;
    let known = match tail[1] {
        0x20 | 0x30 => tail[5] == 0xff,
        flag => flag == 0xb0,
    };
    Some(FaceBody {
        corners,
        strips,
        fans,
        end: *at + TAIL_BYTES,
        closed: tail[0] == 0 && tail[4] == 0xff && known,
        rgb: [tail[8], tail[7], tail[6]],
    })
}

/// An i16 normal of length 32767.
#[must_use]
pub fn unit_normal(normal: [i16; 3]) -> bool {
    let squares: f64 = normal.iter().map(|&value| f64::from(value).powi(2)).sum();
    (squares.sqrt() - 32767.0).abs() <= 40.0
}
