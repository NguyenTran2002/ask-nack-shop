import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import { Answer } from "./Answer";

afterEach(cleanup);

describe("Answer", () => {
  test("the answer renders Markdown but never a link, an image or raw HTML", () => {
    render(<Answer text={'**$33.81** see [here](https://www.amazon.com/dp/B01MYTOKV8) <img src=x onerror=alert(1)>'} />);
    expect(screen.getByText("$33.81").tagName).toBe("STRONG");
    expect(document.querySelector("a")).toBeNull();
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByText(/here/)).toBeTruthy();
  });

  test("a Markdown image, a bare URL and a block of HTML never reach the page as elements", () => {
    render(<Answer text={"![helmet](https://example.com/h.jpg)\n\nSee https://www.amazon.com/dp/B01MYTOKV8 today.\n\n<script>alert(1)</script>\n\n<b>bold</b>"} />);
    expect(document.querySelector("a, img, script, b")).toBeNull();
    // The bare URL stays as words on the page, not a link.
    expect(screen.getByText("https://www.amazon.com/dp/B01MYTOKV8").className).toBe("md-link");
    expect(screen.queryByText(/alert/)).toBeNull();
  });

  test("NACK's answer carries its label, and lists and tables keep their shape", () => {
    render(<Answer text={"Two fit:\n\n- the Zest Rubber\n- the All Black Rubber\n\n| Helmet | Price |\n| --- | --- |\n| Zest | $33.81 |"} />);
    const answer = document.querySelector(".answer") as HTMLElement;
    expect(within(answer).getByText("NACK")).toBeTruthy();
    expect(within(answer).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["the Zest Rubber", "the All Black Rubber"]);
    expect(within(answer).getByRole("table")).toBeTruthy();
    expect(within(answer).getByRole("cell", { name: "$33.81" })).toBeTruthy();
  });

  test("an ordered list that resumes after a paragraph keeps counting from where it left off", () => {
    render(<Answer text={"1. the Zest Rubber\n2. the All Black Rubber\n\nAnd for younger riders:\n\n3. the Mongoose Kids helmet"} />);
    const [first, second] = document.querySelectorAll(".answer ol");
    expect(second.getAttribute("start")).toBe("3");
    // The verdigris numerals count from the list's own start.
    expect((first as HTMLElement).style.counterReset).toBe("md-item 0");
    expect((second as HTMLElement).style.counterReset).toBe("md-item 2");
  });

  test("a price never parts from its listing year at a line break", () => {
    render(<Answer text={"The Mongoose is $22.99 (2020 listing), our 2023 range has the plush at $18.99 (2023 listing)."} />);
    const p = document.querySelector(".answer p") as HTMLElement;
    expect(p.textContent).toBe("The Mongoose is $22.99\u00a0(2020\u00a0listing), our 2023\u00a0range has the plush at $18.99\u00a0(2023\u00a0listing).");
  });
});
