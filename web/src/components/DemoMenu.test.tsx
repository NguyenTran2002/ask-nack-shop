import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";
import { duration, formatDuration, PHOTOS_TO_TRY } from "../demo";
import { SCRIPTED_TOUR } from "../demo/scripted";
import type { Recording } from "../demo/types";
import { DemoMenu } from "./DemoMenu";

afterEach(cleanup);

const SECOND: Recording = { id: "table", title: "Which kids’ table wipes clean?", requests: [
  { kind: "text", text: "Which kids’ table wipes clean?", events: [{ t: 65_000, event: { type: "done", cost_usd: 0 } }] },
] };

function setup(recordings: Recording[] = [SCRIPTED_TOUR], photos = PHOTOS_TO_TRY) {
  const props = { recordings, photos, onPick: vi.fn(), onNew: vi.fn(), onPhoto: vi.fn() };
  render(<DemoMenu {...props} />);
  return { props, user: userEvent.setup() };
}

const entry = () => screen.getByRole("button", { name: "Demo" });
const menu = () => screen.queryByRole("menu", { name: "Demo" });
/** Alt+Shift+D as macOS sends it: the key is Option's character, the code is still KeyD. */
const shortcut = () => fireEvent.keyDown(document.body, { key: "Î", code: "KeyD", altKey: true, shiftKey: true });

describe("DemoMenu", () => {
  test("the menu lists recordings with their durations and starts one", async () => {
    const { props, user } = setup([SCRIPTED_TOUR, SECOND]);
    expect(entry().getAttribute("aria-haspopup")).toBe("menu");
    expect(entry().getAttribute("aria-expanded")).toBe("false");
    expect(menu()).toBeNull();
    await user.click(entry());
    expect(entry().getAttribute("aria-expanded")).toBe("true");
    const items = within(menu()!).getAllByRole("menuitem");
    const tour = items[0];
    expect(tour.textContent).toBe(`${SCRIPTED_TOUR.title}${formatDuration(duration(SCRIPTED_TOUR))}`);
    expect(items[1].textContent).toBe("Which kids’ table wipes clean?1:05");
    expect(document.activeElement).toBe(tour); // the first item takes focus, as a menu button's menu does
    await user.click(tour);
    expect(props.onPick).toHaveBeenCalledWith(SCRIPTED_TOUR);
    expect(menu()).toBeNull();
    expect(entry().getAttribute("aria-expanded")).toBe("false");
  });

  test("the photos to try and New conversation come after the recordings", async () => {
    const { props, user } = setup();
    await user.click(entry());
    const names = within(menu()!).getAllByRole("menuitem").map((i) => i.textContent);
    expect(names).toEqual([
      `${SCRIPTED_TOUR.title}${formatDuration(duration(SCRIPTED_TOUR))}`, ...PHOTOS_TO_TRY.map((p) => p.label), "New conversation",
    ]);
    expect(within(menu()!).getByRole("group", { name: "Photos to try" })).toBeTruthy();
    await user.click(screen.getByRole("menuitem", { name: PHOTOS_TO_TRY[1].label }));
    expect(props.onPhoto).toHaveBeenCalledWith(PHOTOS_TO_TRY[1]);
    await user.click(entry());
    await user.click(screen.getByRole("menuitem", { name: "New conversation" }));
    expect(props.onNew).toHaveBeenCalledTimes(1);
    expect(menu()).toBeNull();
  });

  test("Alt+Shift+D opens the menu and Escape closes it", async () => {
    const { user } = setup();
    shortcut();
    expect(menu()).not.toBeNull();
    expect(document.activeElement).toBe(within(menu()!).getAllByRole("menuitem")[0]);
    // Escape is the menu's alone: a handler further out (the sheet's) never hears it.
    const outer = vi.fn();
    document.addEventListener("keydown", outer);
    await user.keyboard("{Escape}");
    document.removeEventListener("keydown", outer);
    expect(outer).not.toHaveBeenCalled();
    expect(menu()).toBeNull();
    expect(document.activeElement).toBe(entry());
    // The shortcut toggles: a second press closes it too.
    shortcut();
    expect(menu()).not.toBeNull();
    shortcut();
    expect(menu()).toBeNull();
    expect(document.activeElement).toBe(entry());
  });

  test("the arrow keys move through the items, wrapping", async () => {
    const { user } = setup();
    await user.click(entry());
    const items = within(menu()!).getAllByRole("menuitem");
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(items[1]);
    await user.keyboard("{ArrowUp}{ArrowUp}");
    expect(document.activeElement).toBe(items.at(-1));
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(items[0]);
    await user.keyboard("{End}");
    expect(document.activeElement).toBe(items.at(-1));
    await user.keyboard("{Home}");
    expect(document.activeElement).toBe(items[0]);
  });

  test("a click elsewhere closes the menu", async () => {
    const { props, user } = setup();
    await user.click(entry());
    await user.click(document.body);
    expect(menu()).toBeNull();
    expect(props.onPick).not.toHaveBeenCalled();
  });

  test("the Demo entry is hidden when there are no recordings", () => {
    setup([], []);
    expect(screen.queryByRole("button", { name: "Demo" })).toBeNull();
    shortcut();
    expect(menu()).toBeNull();
  });

  test("with no recordings, the photos to try and New conversation still make a menu", async () => {
    const { user } = setup([]);
    await user.click(entry());
    expect(within(menu()!).getAllByRole("menuitem").map((i) => i.textContent)).toEqual([...PHOTOS_TO_TRY.map((p) => p.label), "New conversation"]);
    expect(within(menu()!).queryByRole("group", { name: "Replays" })).toBeNull();
  });
});
