// The start page's example slips: a question, and sometimes a photo that travels with it.
export interface Example { text: string; photo?: string } // photo: a public path relative to the page, e.g. "examples/cubby.jpg"

export const EXAMPLES: Example[] = [
  { text: "Is this cubby a good price?", photo: "examples/cubby.jpg" },
  { text: "A wooden train set under $40" },
  { text: "Which kids’ table wipes clean?" },
];
