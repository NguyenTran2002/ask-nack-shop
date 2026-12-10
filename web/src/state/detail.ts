// What the product detail view (components/ProductDetail.tsx) is asked to show, and how anything on the page asks for
// it: every product the shopper sees opens it (an answer's tag, a step's product, a cart line, a partner record or one
// of its offers), and so does the shopper's own photo, full size. App holds the one open target and provides `open`.
import { createContext, useContext } from "react";
import type { PartnerProduct, ProductCard } from "../api/types";

export type DetailTarget =
  /** A product as a card: a store product (its detail is fetched) or a partner product (read from the partner report the
   *  page holds, else from the card alone). */
  | { kind: "card"; card: ProductCard }
  /** A partner report's record; `offer` is the offer the shopper clicked, by its place in the record. */
  | { kind: "partner"; record: PartnerProduct; offer?: number }
  /** The shopper's photo (an object URL or a public path), full size. */
  | { kind: "photo"; src: string };

export type OpenDetail = (target: DetailTarget) => void;

/** Outside App (a component tested alone) opening does nothing. */
export const DetailContext = createContext<OpenDetail>(() => {});

export const useOpenDetail = (): OpenDetail => useContext(DetailContext);
