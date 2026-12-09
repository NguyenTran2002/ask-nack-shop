// A turn that failed: under NACK's quiet label, where the answer would be, a slip of washi saying what happened in plain
// words (state/errors.ts), with the one thing to do about it, a pill like the confirmation's Continue chatting. The words
// alone are the alert, so they are read out as they land, without the button. A button shows only when its handler is
// given: TurnView gives them to the latest turn alone (R2).
import type { UiErrorCode } from "../api/types";
import { Paper } from "../paper/Paper";
import { errorCopy, type ErrorAction } from "../state/errors";
import "../styles/answer.css";

const LABEL: Record<Exclude<ErrorAction, null>, string> = { retry: "Retry", edit: "Edit message", restart: "Start over" };
const FALLBACK = "Something went wrong while answering.";

export interface ErrorNoteProps {
  code: UiErrorCode; message: string;
  onRetry?: () => void; onEdit?: () => void; onRestart?: () => void;
}

export function ErrorNote({ code, message, onRetry, onEdit, onRestart }: ErrorNoteProps) {
  const { text, action } = errorCopy(code, message);
  const handler = action === "retry" ? onRetry : action === "edit" ? onEdit : action === "restart" ? onRestart : undefined;
  return (
    <div className="failure">
      <span className="who">NACK</span>
      <Paper className="note" seed={539}>
        <p className="note-text" role="alert">{text.trim() || FALLBACK}</p>
        {action && handler && <button type="button" className="note-action" onClick={handler}>{LABEL[action]}</button>}
      </Paper>
    </div>
  );
}
