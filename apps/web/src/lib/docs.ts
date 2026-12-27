export const DOCS_BASE = process.env.NEXT_PUBLIC_DOCS_URL ?? "/docs";

export const docs = (path: string) =>
  `${DOCS_BASE.replace(/\/$/, "")}/${path.replace(/^\//, "")}`;

/**
 * Resolve a connector `docs_url` or troubleshooting `doc_link` against the
 * active docs base. Full external URLs (vendor manuals) are left untouched;
 * relative `/docs/...` paths have the leading `/docs/` stripped so they never
 * double up as `/docs/docs/...`.
 */
export const resolveDocsUrl = (url: string): string => {
  if (/^https?:\/\//i.test(url)) return url;
  if (url === "/docs" || url === "/docs/") return DOCS_BASE;
  if (url.startsWith("/docs/")) return docs(url.slice("/docs/".length));
  return docs(url);
};

