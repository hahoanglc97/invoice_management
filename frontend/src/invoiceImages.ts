export const invoiceImageAccept = "image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif";

export function invoiceImageMime(file: File): string {
  if ((!file.type || file.type === "application/octet-stream") && /\.(heic|heif)$/i.test(file.name)) {
    return "image/heic";
  }
  return file.type;
}

export function isHeic(file: File): boolean {
  return ["image/heic", "image/heif"].includes(invoiceImageMime(file));
}

export function invoiceImagePreview(url: string): string {
  return url + "?preview=true";
}
