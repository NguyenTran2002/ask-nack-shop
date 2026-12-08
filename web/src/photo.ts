// Shopper photos: checked before anything is sent, then downsized in the browser (1,024 px long
// edge, JPEG at quality 0.9, transparency flattened on white). Nothing is stored.
import type { TurnPhoto } from "./state/conversation";

export const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];
export const PHOTO_MAX_SIDE = 1024;
export const PHOTO_MAX_FILE_BYTES = 25 * 1024 * 1024;
const JPEG_QUALITY = 0.9;

export interface PreparedPhoto extends TurnPhoto { width: number; height: number }

export class PhotoError extends Error {
  constructor(message = "That file couldn’t be read as a photo.") {
    super(message);
    this.name = "PhotoError";
  }
}

/** A plain message for a file the composer should refuse, or null when it may be prepared. */
export function checkPhotoFile(file: { type: string; size: number }): string | null {
  if (!PHOTO_TYPES.includes(file.type)) return "Use a JPEG, PNG or WebP photo.";
  if (file.size > PHOTO_MAX_FILE_BYTES) return "That photo is too large. Try one under 25 MB.";
  return null;
}

/** The size that fits inside `max` on the long edge, keeping the aspect ratio; never upscales. */
export function fitWithin(width: number, height: number, max = PHOTO_MAX_SIDE): { width: number; height: number } {
  const scale = Math.min(1, max / Math.max(width, height));
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

const readBase64 = (blob: Blob): Promise<string> =>
  new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).replace(/^data:[^,]*,/, ""));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });

/** Decode, honour the EXIF orientation, downsize, flatten on white and encode as JPEG. Throws `PhotoError`. */
export async function preparePhoto(file: Blob): Promise<PreparedPhoto> {
  let bitmap: ImageBitmap | undefined;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    if (!bitmap.width || !bitmap.height) throw new PhotoError();
    const { width, height } = fitWithin(bitmap.width, bitmap.height);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new PhotoError();
    ctx.fillStyle = "#FFFFFF";
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(bitmap, 0, 0, width, height);
    const jpeg = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY));
    if (!jpeg) throw new PhotoError();
    const data = await readBase64(jpeg);
    return { data, preview: URL.createObjectURL(jpeg), width, height };
  } catch (e) {
    throw e instanceof PhotoError ? e : new PhotoError();
  } finally {
    bitmap?.close();
  }
}
