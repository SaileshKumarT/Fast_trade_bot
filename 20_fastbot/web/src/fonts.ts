// Self-hosted variable fonts, Latin subset only (the UI has no other scripts). Loaded via the FontFace API so the
// files are same-origin build assets: the CSP allows `font-src 'self'` and nothing else.
import interUrl from "@fontsource-variable/inter/files/inter-latin-wght-normal.woff2?url";
import monoUrl from "@fontsource-variable/jetbrains-mono/files/jetbrains-mono-latin-wght-normal.woff2?url";

export function loadFonts(): void {
  if (typeof FontFace === "undefined") return;
  const faces = [
    new FontFace("Inter Variable", `url(${interUrl}) format("woff2")`, { weight: "100 900", display: "swap" }),
    new FontFace("JetBrains Mono Variable", `url(${monoUrl}) format("woff2")`, { weight: "100 800", display: "swap" }),
  ];
  for (const f of faces) {
    document.fonts.add(f);
    f.load().catch(() => undefined); // system fonts are a fine fallback
  }
}
