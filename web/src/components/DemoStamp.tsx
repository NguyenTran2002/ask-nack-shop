// The scripted demo's mark (`?api=scripted`, demo/load.ts): a small verdigris stamp at the right end of the header band,
// on every stage, so a scripted turn is never taken for live NACK (styles/demo.css).
import "../styles/demo.css";

export function DemoStamp() {
  return <p className="demo-stamp">Scripted demo</p>;
}
