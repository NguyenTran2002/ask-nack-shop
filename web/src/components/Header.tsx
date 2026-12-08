// The brand and Start over, shown while a conversation is going. Minimal body: the look comes later.
export interface HeaderProps { visible: boolean; onRestart: () => void }

export function Header({ visible, onRestart }: HeaderProps) {
  return (
    <header className="top" inert={!visible}>
      <span className="brand">Flow</span>
      <button type="button" className="restart" onClick={onRestart}>Start over</button>
    </header>
  );
}
