// The brand in the header: logo (or letters), name, and the brand's colours (T42, FR-33).
//
// The brand comes from GET /brand, which reads the gitignored brand.local.json. Until it
// arrives, or if the API is down, the neutral brand below is shown, so the header never breaks.
import { useEffect, useState } from "react";
import { useApi } from "../api";

const NEUTRAL = {
  name: "Stride Athletics",
  mark: "SA",
  tagline: "Where stock is lost, how, and where it will be lost next",
  logo: null,
  style: "default",
  colours: {},
};
const HEX = /^#[0-9a-fA-F]{6}$/; // the API checks this too; never put anything else in CSS

// Builds the CSS that swaps the dashboard's accent colours for the brand's. It overrides the
// same variables styles.css defines, once for light mode and once for dark mode. The "soft"
// accent (pale backgrounds) is mixed from the accent with color-mix, so it always matches.
function brandCss(colours) {
  const ok = (key) => (HEX.test(colours[key] ?? "") ? colours[key] : null);
  const block = (accent, accent2, surface) =>
    [
      accent && `--accent: ${accent};`,
      accent2 && `--accent-2: ${accent2};`,
      accent && `--accent-soft: color-mix(in srgb, ${accent} 12%, ${surface});`,
    ]
      .filter(Boolean)
      .join(" ");
  const light = block(ok("accent"), ok("accent_2"), "#ffffff");
  const dark = block(ok("accent_dark"), ok("accent_2_dark"), "#131625");
  return [
    light && `:root { ${light} }`,
    dark && `@media (prefers-color-scheme: dark) { :root { ${dark} } }`,
  ]
    .filter(Boolean)
    .join("\n");
}

// The brand for any component that needs it, such as the hero (T47); the neutral brand until
// it arrives.
export function useBrand() {
  const { data } = useApi("/brand");
  return data ?? NEUTRAL;
}

export default function BrandHeader() {
  const brand = useBrand();
  const [logoFailed, setLogoFailed] = useState(false);

  useEffect(() => {
    document.title = `${brand.name} · Shrink Detection`;
  }, [brand.name]);

  // The overall look ("default" or "athletic") goes on the <html> element as data-style, and
  // styles.css switches its rules on that attribute.
  useEffect(() => {
    document.documentElement.dataset.style = brand.style === "athletic" ? "athletic" : "default";
  }, [brand.style]);

  const showLogo = brand.logo && !logoFailed;
  return (
    <div className="brand">
      <style>{brandCss(brand.colours ?? {})}</style>
      {showLogo ? (
        <img
          className="brand-logo"
          src={`/${brand.logo}`}
          alt={`${brand.name} logo`}
          onError={() => setLogoFailed(true)} // no logo file yet: fall back to the letters
        />
      ) : (
        <div className="brand-mark" aria-hidden="true">
          {brand.mark}
        </div>
      )}
      <div>
        <p className="brand-name">{brand.name}</p>
        <h1>Shrink Detection</h1>
        <p>{brand.tagline}</p>
      </div>
    </div>
  );
}
