// Line icons in one hand: round caps and joins, `currentColor` strokes, no fill. The camera and the
// close cross are the mockup's own; the storefront and the paper bag are the narrow layout's pill icons;
// the small arrow marks a partner offer's link to its merchant, which opens in a new tab.
// Icons are decoration: the control that holds one carries the accessible name.
import type { ReactNode, SVGProps } from "react";

export type IconProps = Omit<SVGProps<SVGSVGElement>, "children"> & { size?: number };

function Icon({ size, box, strokeWidth, children, ...rest }: IconProps & { size: number; box: number; children: ReactNode }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${box} ${box}`}
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {children}
    </svg>
  );
}

/** Add a photo (mockup line 416). */
export function CameraIcon({ size = 20, strokeWidth = 1.6, ...rest }: IconProps) {
  return (
    <Icon size={size} box={24} strokeWidth={strokeWidth} {...rest}>
      <path d="M3.5 8.5A1.5 1.5 0 0 1 5 7h2.2l1.5-2.2h6.6L16.8 7H19a1.5 1.5 0 0 1 1.5 1.5v9A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z" />
      <circle cx="12" cy="12.8" r="3.4" />
    </Icon>
  );
}

/** Close or remove (mockup line 428). */
export function CloseIcon({ size = 16, strokeWidth = 1.5, ...rest }: IconProps) {
  return (
    <Icon size={size} box={16} strokeWidth={strokeWidth} {...rest}>
      <path d="M3.5 3.5l9 9M12.5 3.5l-9 9" />
    </Icon>
  );
}

/** Partners: a small storefront under a scalloped awning. */
export function PartnersIcon({ size = 20, strokeWidth = 1.6, ...rest }: IconProps) {
  return (
    <Icon size={size} box={24} strokeWidth={strokeWidth} {...rest}>
      <path d="M5.2 4.5h13.6L21 9H3z" />
      <path d="M3 9a2.25 2.25 0 0 0 4.5 0 2.25 2.25 0 0 0 4.5 0 2.25 2.25 0 0 0 4.5 0 2.25 2.25 0 0 0 4.5 0" />
      <path d="M5 12.2V19.5h14v-7.3" />
      <path d="M10 19.5v-4.3h4v4.3" />
    </Icon>
  );
}

/** Checkout: a paper shopping bag with its handle. */
export function CheckoutIcon({ size = 20, strokeWidth = 1.6, ...rest }: IconProps) {
  return (
    <Icon size={size} box={24} strokeWidth={strokeWidth} {...rest}>
      <path d="M5.2 8h13.6l-.95 11.6a1 1 0 0 1-1 .9H7.15a1 1 0 0 1-1-.9z" />
      <path d="M9 10.5V7a3 3 0 0 1 6 0v3.5" />
    </Icon>
  );
}

/** Opens elsewhere: a small arrow leaving up and to the right (a partner offer's link to its merchant). */
export function ExternalIcon({ size = 10, strokeWidth = 1.4, ...rest }: IconProps) {
  return (
    <Icon size={size} box={10} strokeWidth={strokeWidth} {...rest}>
      <path d="M2.5 7.5l5-5M3.6 2.5h3.9v3.9" />
    </Icon>
  );
}
