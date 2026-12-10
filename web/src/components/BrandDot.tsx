// The verdigris dot after Flow's wordmark ("Flow" plus the dot), as the talk's slides and the ad's end card set it.
// A brand mark, drawn, never a typed full stop (taglines carry none, F81): an empty, hidden span, so the wordmark
// still reads "Flow". Sized in em to the wordmark's own letters (base.css, `.brand-dot`).
export function BrandDot() {
  return <span className="brand-dot" aria-hidden="true" />;
}
