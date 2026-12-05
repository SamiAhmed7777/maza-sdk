/** Encode one URL path segment, including the special dot segments. */
export function encodePathSegment(value: string | number): string {
  const encoded = encodeURIComponent(String(value));
  if (encoded === "." || encoded === "..") {
    return encoded.replace(/\./g, "%2E");
  }
  return encoded;
}
