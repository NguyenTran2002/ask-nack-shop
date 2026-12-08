// The conversation so far, one TurnView per turn. Minimal body: the look comes later.
import type { Turn } from "../state/conversation";
import { TurnView } from "./TurnView";

export interface ThreadProps {
  turns: Turn[]; partnersOn: boolean; stepsOpen?: boolean;
  onRetry: (id: string) => void; onEdit: (id: string) => void; onRestart: () => void; onSearchPartners: () => void;
}

export function Thread({ turns, ...rest }: ThreadProps) {
  return (
    <section className="thread" aria-label="Conversation">
      {turns.map((turn, index) => (
        <TurnView key={turn.id} turn={turn} index={index} latest={index === turns.length - 1} {...rest} />
      ))}
    </section>
  );
}
