// The shopper's question as a slip of washi at the column's right, under a quiet "You": the photo (if one was sent) as
// a print in a white mount, large enough to see what it shows (up to 184 px on its long side, its own shape kept), then
// the text. The print opens the photo full size. It settles onto the page as it is sent (thread.css, `.q-slip`).
import { Paper } from "../paper/Paper";
import type { TurnPhoto } from "../state/conversation";
import { useOpenDetail } from "../state/detail";

export interface ShopperSlipProps { text: string; photo?: TurnPhoto; seed: number }

export function ShopperSlip({ text, photo, seed }: ShopperSlipProps) {
  const open = useOpenDetail();
  return (
    <div className="q q-slip">
      <span className="who">You</span>
      <Paper className="q-body" seed={seed}>
        {photo && (
          <button type="button" className="q-print" aria-label="Your photo, open full size" aria-haspopup="dialog"
            onClick={() => open({ kind: "photo", src: photo.preview })}>
            <img className="q-photo" src={photo.preview} alt="Your photo" />
          </button>
        )}
        {text && <p className="q-text">{text}</p>}
      </Paper>
    </div>
  );
}
