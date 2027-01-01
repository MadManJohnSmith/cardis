/* Canonical HTML escaping helper for the web viewer ES modules.
   Zero-dependency leaf module so lightweight consumers (e.g. url_loader.js,
   embed.js) can share escaping without pulling in assembly_ui.js or Three.js. */

/**
 * Escapes unsafe characters for HTML text and attribute embedding.
 *
 * @param {any} text
 * @returns {string}
 */
export function escapeHtml(text) {
  if (text === null || text === undefined) return "";
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}
