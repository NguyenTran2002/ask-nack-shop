import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import { ProductPhoto } from "./ProductPhoto";

afterEach(cleanup);

describe("ProductPhoto", () => {
  test("a decorative photo that is missing leaves a quiet placeholder screen readers skip", () => {
    const { container } = render(<ProductPhoto url={null} alt="" />);
    const missing = container.querySelector(".photo-missing") as HTMLElement;
    expect(missing.getAttribute("aria-hidden")).toBe("true");
    expect(missing.hasAttribute("role")).toBe(false);
    expect(screen.queryByRole("img", { name: "Photo unavailable" })).toBeNull();
  });

  test("a described photo that fails says it is unavailable", () => {
    const { container } = render(<ProductPhoto url="https://shop.example/a.jpg" alt="A blue helmet" />);
    fireEvent.error(container.querySelector("img")!);
    expect(screen.getByRole("img", { name: "Photo unavailable" })).toBeTruthy();
  });
});
