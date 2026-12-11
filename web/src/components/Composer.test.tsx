import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";
import { DetailContext, type DetailTarget } from "../state/detail";
import { Composer, type ComposerProps } from "./Composer";

afterEach(cleanup);

function setup(over: Partial<ComposerProps> = {}) {
  const props: ComposerProps = {
    draft: "", onDraft: vi.fn(), onSend: vi.fn(),
    photo: null, photoError: null, onPhoto: vi.fn(), onRemovePhoto: vi.fn(),
    partnersOn: false, nudgePartners: false, showCheckout: false, sheetTab: null,
    busy: false, onPartners: vi.fn(), onCheckout: vi.fn(),
    replay: null, inputRef: { current: null }, partnersReady: true, preparing: false,
    ...over,
  };
  const open = vi.fn<(t: DetailTarget) => void>();
  const view = render(<DetailContext value={open}><Composer {...props} /></DetailContext>);
  return { props, view, open, user: userEvent.setup(), box: () => screen.getByRole("textbox", { name: "Message NACK" }) as HTMLInputElement };
}

const pill = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
const PHOTO = { preview: "blob:flow-chip", data: "DATA", width: 800, height: 600 };

describe("Composer", () => {
  test("Enter submits the draft", async () => {
    const { props, user, box } = setup({ draft: "A wooden train set under $40" });
    await user.type(box(), "{Enter}");
    expect(props.onSend).toHaveBeenCalledTimes(1);
  });

  test("busy blocks sending and marks the pills aria-disabled", async () => {
    const { props, user, box } = setup({ draft: "And in blue?", busy: true, showCheckout: true });
    await user.type(box(), "{Enter}");
    expect(props.onSend).not.toHaveBeenCalled();
    for (const name of ["Partners", "Checkout"]) expect(pill(name).getAttribute("aria-disabled")).toBe("true");
    await user.click(pill("Partners"));
    await user.click(pill("Checkout"));
    expect(props.onPartners).not.toHaveBeenCalled();
    expect(props.onCheckout).not.toHaveBeenCalled();
  });

  test("a stopped conversation locks the box, the photo button and the pills, and Enter sends nothing", async () => {
    const { props, user, box } = setup({ draft: "One more thing", locked: true, showCheckout: true });
    expect(box().disabled).toBe(true);
    expect(box().getAttribute("aria-disabled")).toBe("true");
    const photo = screen.getByRole("button", { name: "Add a photo" }) as HTMLButtonElement;
    expect(photo.disabled).toBe(true);
    expect(photo.getAttribute("aria-disabled")).toBe("true");
    for (const name of ["Partners", "Checkout"]) expect(pill(name).getAttribute("aria-disabled")).toBe("true");
    await user.type(box(), "{Enter}");
    fireEvent.submit(box().closest("form")!); // a submit by any other route is refused too
    await user.click(photo);
    await user.click(pill("Partners"));
    await user.click(pill("Checkout"));
    expect(props.onSend).not.toHaveBeenCalled();
    expect(props.onPartners).not.toHaveBeenCalled();
    expect(props.onCheckout).not.toHaveBeenCalled();
    expect(props.onDraft).not.toHaveBeenCalled();
  });

  test("an unlocked composer is enabled", () => {
    const { box } = setup();
    expect(box().disabled).toBe(false);
    expect((screen.getByRole("button", { name: "Add a photo" }) as HTMLButtonElement).disabled).toBe(false);
    expect(box().hasAttribute("aria-disabled")).toBe(false);
  });

  test("Enter does nothing while a photo is being prepared", async () => {
    const { props, user, box } = setup({ draft: "Is this a good price?", preparing: true });
    await user.type(box(), "{Enter}");
    expect(props.onSend).not.toHaveBeenCalled();
  });

  test("Partners shows its on state", () => {
    setup({ partnersOn: true });
    // A description, not part of the name: the pill is still called "Partners".
    const partners = screen.getByRole("button", { name: "Partners", description: "Partners are on" });
    expect(partners.hasAttribute("data-on")).toBe(true);
    expect(partners.textContent).toBe("Partners");
  });

  test("Partners stays visible but disabled, with its reason, until a typed question was answered", () => {
    setup({ partnersReady: false });
    const partners = screen.getByRole("button", { name: "Partners", description: "Ask NACK something first" }) as HTMLButtonElement;
    expect(partners.disabled).toBe(true);
  });

  test("the Partners nudge plays when suggested, never while NACK is working", () => {
    const { view, props } = setup({ nudgePartners: true });
    expect(pill("Partners").hasAttribute("data-nudge")).toBe(true);
    view.rerender(<Composer {...props} busy />);
    expect(pill("Partners").hasAttribute("data-nudge")).toBe(false);
  });

  test("Checkout is absent until showCheckout", async () => {
    const { view, props, user } = setup();
    expect(screen.queryByRole("button", { name: "Checkout" })).toBeNull();
    view.rerender(<Composer {...props} showCheckout />);
    await user.click(pill("Checkout"));
    expect(props.onCheckout).toHaveBeenCalledTimes(1);
  });

  test("the camera button opens the photo picker, and a chosen photo reaches onPhoto", async () => {
    const { props, user, view } = setup();
    const picker = view.container.querySelector('input[type="file"]') as HTMLInputElement;
    expect(picker.accept).toBe("image/jpeg,image/png,image/webp");
    const opened = vi.fn();
    picker.addEventListener("click", opened);
    await user.click(pill("Add a photo"));
    expect(opened).toHaveBeenCalledTimes(1);
    const file = new File(["x"], "cubby.png", { type: "image/png" });
    await user.upload(picker, file);
    expect(props.onPhoto).toHaveBeenCalledWith(file);
  });

  test("the photo chip shows the preview and a Remove photo button", async () => {
    const { props, user } = setup({ photo: PHOTO });
    expect((screen.getByRole("img", { name: "Your photo" }) as HTMLImageElement).src).toBe("blob:flow-chip");
    await user.click(pill("Remove photo"));
    expect(props.onRemovePhoto).toHaveBeenCalledTimes(1);
  });

  test("a counter appears from 1,800 characters", () => {
    const { view, props } = setup({ draft: "a".repeat(1799) });
    expect(screen.queryByText(/\/ 2,000/)).toBeNull();
    view.rerender(<Composer {...props} draft={"a".repeat(1950)} />);
    expect(screen.getByText("1,950 / 2,000")).toBeTruthy();
  });

  test("a photo error shows in plain words", () => {
    setup({ photoError: "Use a JPEG, PNG or WebP photo." });
    expect(screen.getByRole("alert").textContent).toBe("Use a JPEG, PNG or WebP photo.");
  });

  test("a replay shows its hint read-only and lets only the next step through", async () => {
    const { props, user, box, view } = setup({ showCheckout: true, replay: { hint: "Next: press Partners", next: "partners" } });
    expect(box().readOnly).toBe(true);
    expect(box().value).toBe("Next: press Partners");
    expect(pill("Partners").hasAttribute("data-cue")).toBe(true);
    expect(pill("Checkout").getAttribute("aria-disabled")).toBe("true");
    await user.type(box(), "{Enter}");
    await user.click(pill("Checkout"));
    expect(props.onSend).not.toHaveBeenCalled();
    expect(props.onCheckout).not.toHaveBeenCalled();
    await user.click(pill("Partners"));
    expect(props.onPartners).toHaveBeenCalledTimes(1);

    view.rerender(<Composer {...props} replay={{ hint: "Which of those suits a three-year-old best?", next: "text" }} />);
    expect(pill("Partners").getAttribute("aria-disabled")).toBe("true");
    await user.type(box(), "{Enter}");
    expect(props.onSend).toHaveBeenCalledTimes(1);
  });

  test("in a replay, a pill that would only reopen its sheet works whatever comes next", async () => {
    const { props, user } = setup({ showCheckout: true, replay: { hint: "End of the replay. Place order, or open Demo for another.", next: null, reopens: ["checkout"] } });
    expect(pill("Checkout").getAttribute("aria-disabled")).toBeNull();
    expect(pill("Partners").getAttribute("aria-disabled")).toBe("true");
    await user.click(pill("Checkout"));
    await user.click(pill("Partners"));
    expect(props.onCheckout).toHaveBeenCalledTimes(1);
    expect(props.onPartners).not.toHaveBeenCalled();
  });

  test("in a replay, the recorded photo can't be swapped or taken off", async () => {
    const { props, user } = setup({ photo: PHOTO, replay: { hint: "Which is cheaper?", next: "text" } });
    expect(pill("Add a photo").getAttribute("aria-disabled")).toBe("true");
    expect(screen.queryByRole("button", { name: "Remove photo" })).toBeNull();
    await user.click(pill("Add a photo"));
    expect(props.onPhoto).not.toHaveBeenCalled();
  });

  test("in a replay, an instruction (which pill to press, the end) reads as one, not as the shopper's words", () => {
    const { props, view, box } = setup({ replay: { hint: "Next: press Partners", next: "partners" } });
    expect(box().hasAttribute("data-instruction")).toBe(true);
    view.rerender(<Composer {...props} replay={{ hint: "End of the replay. Place order, or open Demo for another.", next: null }} />);
    expect(box().hasAttribute("data-instruction")).toBe(true);
    view.rerender(<Composer {...props} replay={{ hint: "Make it two of the Zest one", next: "text" }} />);
    expect(box().hasAttribute("data-instruction")).toBe(false);
    view.rerender(<Composer {...props} replay={null} />);
    expect(box().hasAttribute("data-instruction")).toBe(false);
  });

  test("the attached photo is a print that opens full size; while it is prepared, the empty mount is no control", async () => {
    const { open, user, view } = setup({ photo: PHOTO });
    const print = screen.getByRole("button", { name: "Your photo, open full size" });
    expect(print.className).toBe("c-chip-mount");
    await user.click(print);
    expect(open).toHaveBeenCalledWith({ kind: "photo", src: "blob:flow-chip" });
    view.unmount();
    setup({ photo: null, preparing: true });
    expect(screen.queryByRole("button", { name: "Your photo, open full size" })).toBeNull();
    expect(document.querySelector("span.c-chip-mount")).not.toBeNull();
  });
});
