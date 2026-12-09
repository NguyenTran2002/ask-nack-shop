// A product's photo, fetched only when it is about to be seen, straight from the card's `image_url` (catalog photos
// are never stored with the app). It carries `data-loaded` once it has arrived, so a sheet can let it soak in rather
// than pop (answer.css does, for the tags). A missing URL, or one that fails, shows a paper placeholder instead: a
// block of washi with a small line-drawn frame (photo.css). A decorative photo (`alt=""`, its title beside it) leaves a
// silent placeholder; a described one says "Photo unavailable". Used by the answer's tags and by both sheets.
import { useState } from "react";
import "../styles/photo.css";

export interface ProductPhotoProps { url?: string | null; alt: string; className?: string }

export function ProductPhoto({ url, alt, className }: ProductPhotoProps) {
  // The URL that loaded or failed, not a flag: a new URL starts afresh.
  const [loaded, setLoaded] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  if (!url || failed === url) {
    const said = alt === "" ? { "aria-hidden": true } : { role: "img", "aria-label": "Photo unavailable" };
    return (
      <div className={className ? `photo-missing ${className}` : "photo-missing"} {...said}>
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round"
          strokeLinejoin="round" aria-hidden="true" focusable="false">
          <rect x="3.5" y="5" width="17" height="14" rx="1.2" />
          <circle cx="15.6" cy="9.6" r="1.5" />
          <path d="M4 17.2 9.2 12l3.6 3.6 2.2-2.2 4.6 4.4" />
        </svg>
      </div>
    );
  }
  return (
    <img
      className={className}
      src={url}
      alt={alt}
      loading="lazy"
      decoding="async"
      referrerPolicy="no-referrer"
      data-loaded={loaded === url || undefined}
      onLoad={() => setLoaded(url)}
      onError={() => setFailed(url)}
    />
  );
}
