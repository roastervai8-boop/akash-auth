/**
 * Single source of truth for the deployed website version.
 *
 * Convention: bump this on EVERY site update â€”
 *   major (x.0.0) = redesign / breaking layout change
 *   minor (x.y.0) = new features or sections
 *   patch (x.y.z) = fixes and small tweaks
 *
 * Displayed in the header chip, footer, login hero badge, and dashboard hero.
 * Keep it in sync with the commit that ships the update.
 */
export const SITE_VERSION = "2.17.19";
export const SITE_VERSION_LABEL = `v${SITE_VERSION}`;
