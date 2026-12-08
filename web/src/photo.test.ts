import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { checkPhotoFile, fitWithin, PhotoError, preparePhoto } from "./photo";

test("checkPhotoFile accepts JPEG, PNG and WebP", () => {
  for (const type of ["image/jpeg", "image/png", "image/webp"]) expect(checkPhotoFile({ type, size: 2e6 })).toBeNull();
});

test("checkPhotoFile refuses other types and huge files", () => {
  expect(checkPhotoFile({ type: "image/heic", size: 1e6 })).toBe("Use a JPEG, PNG or WebP photo.");
  expect(checkPhotoFile({ type: "image/gif", size: 1e6 })).toBe("Use a JPEG, PNG or WebP photo.");
  expect(checkPhotoFile({ type: "", size: 1e6 })).toBe("Use a JPEG, PNG or WebP photo.");
  expect(checkPhotoFile({ type: "image/jpeg", size: 30 * 1024 * 1024 })).toBe("That photo is too large. Try one under 25 MB.");
});

test("fitWithin keeps the aspect ratio inside 1,024 px", () => {
  expect(fitWithin(3000, 2000)).toEqual({ width: 1024, height: 683 });
  expect(fitWithin(1000, 4000)).toEqual({ width: 256, height: 1024 });
  expect(fitWithin(800, 600)).toEqual({ width: 800, height: 600 });
});

test("fitWithin never upscales and never returns a zero side", () => {
  expect(fitWithin(1024, 1024)).toEqual({ width: 1024, height: 1024 });
  expect(fitWithin(1, 5000)).toEqual({ width: 1, height: 1024 });
});

// jsdom has no image decoding or canvas: stand in for the browser's parts.
let draw: ReturnType<typeof vi.fn>;
let fill: ReturnType<typeof vi.fn>;
let toBlob: ReturnType<typeof vi.fn>;
const close = vi.fn();

beforeEach(() => {
  draw = vi.fn();
  fill = vi.fn();
  toBlob = vi.fn((cb: (b: Blob | null) => void) => cb(new Blob(["jpeg-bytes"], { type: "image/jpeg" })));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation((() => ({ drawImage: draw, fillRect: fill, fillStyle: "" })) as never);
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(toBlob as never);
  close.mockClear();
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test("preparePhoto draws a downsized copy on white and returns a JPEG without the data: prefix", async () => {
  const create = vi.fn(async () => ({ width: 3000, height: 2000, close }));
  vi.stubGlobal("createImageBitmap", create);
  const file = new Blob(["png"], { type: "image/png" });
  const photo = await preparePhoto(file);
  expect(create).toHaveBeenCalledWith(file, { imageOrientation: "from-image" });
  expect(photo.width).toBe(1024);
  expect(photo.height).toBe(683);
  expect(fill).toHaveBeenCalledWith(0, 0, 1024, 683); // the white fill comes first, under any transparency
  expect(draw).toHaveBeenCalledWith(expect.anything(), 0, 0, 1024, 683);
  expect(toBlob).toHaveBeenCalledWith(expect.any(Function), "image/jpeg", 0.9);
  expect(photo.data).toBe(btoa("jpeg-bytes"));
  expect(photo.preview).toBe("blob:flow-test");
  expect(close).toHaveBeenCalled();
});

test("preparePhoto throws a PhotoError for a file the browser cannot decode", async () => {
  vi.stubGlobal("createImageBitmap", vi.fn(async () => { throw new DOMException("bad", "InvalidStateError"); }));
  const err = await preparePhoto(new Blob(["not an image"], { type: "image/png" })).catch((e) => e);
  expect(err).toBeInstanceOf(PhotoError);
  expect(err.message).toBe("That file couldn’t be read as a photo.");
});

test("preparePhoto throws a PhotoError when the canvas cannot encode", async () => {
  vi.stubGlobal("createImageBitmap", vi.fn(async () => ({ width: 10, height: 10, close })));
  toBlob.mockImplementation((cb: (b: Blob | null) => void) => cb(null));
  await expect(preparePhoto(new Blob(["x"], { type: "image/png" }))).rejects.toBeInstanceOf(PhotoError);
  expect(close).toHaveBeenCalled();
});
