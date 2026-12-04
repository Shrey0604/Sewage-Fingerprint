// Adds the build id to /data and /basemap URLs. An earlier deploy served those files as
// "immutable" for a year, so browsers that saw it never re-ask; a new URL per build bypasses that copy.
export const asset = (path: string) => `${path}${path.includes("?") ? "&" : "?"}v=${__BUILD_ID__}`;
