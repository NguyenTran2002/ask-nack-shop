// The start page's example slips: a question, and sometimes a photo that travels with it.
export interface Example { text: string; photo?: string } // photo: a public path relative to the page, e.g. "examples/horse.jpg"

export const EXAMPLES: Example[] = [
  { text: "Do you carry this?", photo: "examples/horse.jpg" },
  { text: "What’s a fair price for a Triple Eight Sweatsaver helmet?" },
  { text: "A 1000-piece puzzle under $20" },
];
