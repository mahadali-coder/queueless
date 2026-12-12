import type { MetadataRoute } from "next";

// What a phone needs to add QueueLess to its home screen.
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "QueueLess",
    short_name: "QueueLess",
    description: "How busy is campus right now? Report in one tap, find the least busy place.",
    start_url: "/queues",
    display: "standalone",
    background_color: "#eef3f8",
    theme_color: "#1f3a5f",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
  };
}
