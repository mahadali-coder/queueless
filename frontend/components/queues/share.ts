// What a person sends to a friend: the status of a place and the address of its own page.
export function placeUrl(id: number): string {
  return `${globalThis.location.origin}/queues/place/${id}`;
}

// The device's share sheet when there is one, else the text goes to the clipboard.
export async function sharePlace(text: string, url: string): Promise<"shared" | "copied" | "none"> {
  try {
    if (typeof navigator.share === "function") {
      await navigator.share({ title: "QueueLess", text, url });
      return "shared";
    }
    await navigator.clipboard.writeText(`${text} ${url}`);
    return "copied";
  } catch {
    return "none"; // the person closed the share sheet, or the device allows neither
  }
}
