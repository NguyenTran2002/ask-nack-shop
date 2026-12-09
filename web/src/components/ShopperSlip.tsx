// The shopper's question as a slip of washi at the column's right, under a quiet "You": the photo (if one was
// sent) in a white mount, then the text. It settles onto the page as it is sent (thread.css, `.q-slip`).
import { Paper } from "../paper/Paper";
import type { TurnPhoto } from "../state/conversation";

export interface ShopperSlipProps { text: string; photo?: TurnPhoto; seed: number }

export function ShopperSlip({ text, photo, seed }: ShopperSlipProps) {
  return (
    <div className="q q-slip">
      <span className="who">You</span>
      <Paper className="q-body" seed={seed}>
        {photo && <img className="q-photo" src={photo.preview} alt="Your photo" />}
        {text && <p className="q-text">{text}</p>}
      </Paper>
    </div>
  );
}
