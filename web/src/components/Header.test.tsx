import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import { Header } from "./Header";

afterEach(cleanup);

describe("Header", () => {
  test("the header shows the wordmark and tagline, and the wordmark is not a link", () => {
    render(<Header visible />);
    const mark = screen.getByText("Flow");
    expect(mark.tagName).toBe("P");
    expect(mark.className).toBe("wordmark");
    expect(mark.closest("a")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("A store where you don’t lift a finger").className).toBe("tagline");
  });

  test("the header is inert while the stage hides it", () => {
    const { container, rerender } = render(<Header visible={false} />);
    const top = container.querySelector("header.top")!;
    expect(top.hasAttribute("inert")).toBe(true);
    rerender(<Header visible />);
    expect(top.hasAttribute("inert")).toBe(false);
  });
});
