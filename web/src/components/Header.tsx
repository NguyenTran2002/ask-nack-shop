// The wordmark and tagline at the top left while a conversation is going. The stage's CSS fades it
// on the Start page and during the take-over, and removes it on the confirmation (base.css, `.top`);
// `visible` makes it inert whenever it is not shown.
import { BrandDot } from "./BrandDot";

export interface HeaderProps { visible: boolean }

export function Header({ visible }: HeaderProps) {
  return (
    <header className="top" inert={!visible}>
      <p className="wordmark">Flow<BrandDot /></p>
      <p className="tagline">The store where you simply ask</p>
    </header>
  );
}
