/* Browser-side entry points for the TR-1700 S42 mesh preview.
   The source CATIA files stay on the user's machine. This is deliberately a
   mesh collection view: it does not claim CATProduct occurrence fidelity. */

export const S42_ROOT_STEM = "Submarine-Tr-1700-S42";
export const S42_SOURCE_PART_COUNT = 757;
export const S42_RENDERED_PART_COUNT = 756;

const UNREACHABLE_PART_STEMS = new Set(["st-hull-pink-blue-stern"]);

export function isS42Catalog(catalog) {
  return Boolean(catalog?.getProducts?.().some(
    (product) => String(product.stem || "").toLowerCase() === S42_ROOT_STEM.toLowerCase(),
  ));
}

export function buildS42FlatManifest(catalog) {
  const products = catalog?.getProducts?.() || [];
  const root = products.find(
    (product) => String(product.stem || "").toLowerCase() === S42_ROOT_STEM.toLowerCase(),
  );
  if (!root) {
    throw new Error(`Select the ${S42_ROOT_STEM}.CATProduct file with its CATPart folder.`);
  }

  const sourceParts = catalog.getParts();
  if (sourceParts.length !== S42_SOURCE_PART_COUNT) {
    throw new Error(
      `This S42 view expects ${S42_SOURCE_PART_COUNT} CATPart files; found ${sourceParts.length}. ` +
      `Choose the complete Submarine-Tr-1700-S42-Catia folder.`,
    );
  }

  const parts = sourceParts
    .filter((part) => !UNREACHABLE_PART_STEMS.has(String(part.stem || "").toLowerCase()))
    .sort((a, b) => a.stem.localeCompare(b.stem, "en", { sensitivity: "base" }));
  if (parts.length !== S42_RENDERED_PART_COUNT) {
    throw new Error(
      `Expected ${S42_RENDERED_PART_COUNT} reachable S42 part meshes after filtering the known ` +
      `unreferenced stern duplicate; found ${parts.length}.`,
    );
  }

  const seen = new Set();
  const instances = parts.map((part) => {
    const partNumber = String(part.stem || "").trim();
    const key = partNumber.toLowerCase();
    if (!partNumber || seen.has(key)) {
      throw new Error(`The S42 folder has an empty or duplicate part name: ${partNumber || "(empty)"}.`);
    }
    seen.add(key);
    return {
      instance_name: partNumber,
      part_number: partNumber,
      placement_status: "identity",
      transform: [0, 0, 0, 1, 0, 0, 0],
    };
  });

  return {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Submarine TR-1700 S42 — 756 unique CATPart meshes",
    coordinate_frame: "mesh-assembly-world",
    source_product: root.name,
    source_part_count: S42_SOURCE_PART_COUNT,
    excluded_parts: ["ST-hull-pink-blue-stern"],
    instances,
  };
}
