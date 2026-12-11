// A conversation the server stopped (a `stopped` event): the same slip as a failed turn's note (ErrorNote), with the
// server's fixed message and one action, Start new chat, which is the same reset as the Demo menu's New conversation.
// The page's live region says the message once as the turn ends (state/announce.ts), so the note is not a second alert.
import { useEffect, useRef } from "react";
import { Paper } from "../paper/Paper";
import "../styles/answer.css";

export interface StoppedNoteProps { message: string; onStartNew: () => void }

export function StoppedNote({ message, onStartNew }: StoppedNoteProps) {
  // The message box has just been disabled, which would drop the shopper's focus on the page: Start new chat takes it.
  const action = useRef<HTMLButtonElement>(null);
  useEffect(() => action.current?.focus({ preventScroll: true }), []);
  return (
    <div className="failure" data-stopped="">
      <span className="who">NACK</span>
      <Paper className="note" seed={539}>
        <p className="note-text">{message}</p>
        <button type="button" className="note-action" ref={action} onClick={onStartNew}>Start new chat</button>
      </Paper>
    </div>
  );
}
