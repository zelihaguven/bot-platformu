// Fotoğrafı küçültür ve yazısını okutur. Ekranı bilmez.

const LONGEST_EDGE = 1568;
const QUALITY = 0.85;

export class NotAPhoto extends Error {}

// Yeniden çizilen resimde konum, saat ve cihaz bilgisi kalmaz.
async function shrink(file: File): Promise<Blob | null> {
  const photo = await createImageBitmap(file).catch(() => {
    throw new NotAPhoto();
  });
  const scale = Math.min(1, LONGEST_EDGE / Math.max(photo.width, photo.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(photo.width * scale);
  canvas.height = Math.round(photo.height * scale);
  const pen = canvas.getContext("2d")!;
  pen.fillStyle = "#fff"; // JPEG'de saydamlık yoktur; dolgusuz kalan yer siyah olurdu.
  pen.fillRect(0, 0, canvas.width, canvas.height);
  pen.drawImage(photo, 0, 0, canvas.width, canvas.height);
  photo.close();
  return new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", QUALITY));
}

export async function readPhoto(file: File): Promise<string> {
  const response = await fetch("/read-photo", { method: "POST", body: await shrink(file) });
  if (!response.ok) throw new Error();
  return (await response.json()).text;
}
